from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Any


VIDEO_EXTENSIONS = {".mkv", ".avi", ".mp4", ".mov", ".wmv", ".ts"}
TEXT_SUBTITLE_CODECS = {"subrip", "srt", "mov_text", "ass", "ssa", "webvtt", "tx3g"}
PORTUGUESE_LANGUAGES = {"pt", "pt-br", "pt_pt", "pt-pt", "por", "pob", "portuguese"}
ENGLISH_LANGUAGES = {"en", "en-us", "en-gb", "eng", "english"}
# Ordem de preferência entre variantes PT quando há várias trilhas no arquivo.
PORTUGUESE_PRIORITY = ("pt-br", "pob", "pt-pt", "pt_pt", "pt", "por", "portuguese")
COMMENTARY_TERMS = {"commentary", "comentario", "comentários", "descriptive", "audiodescription", "audio description"}
LANGUAGE_CODES = {
    "pt": "pt",
    "pt-br": "pt",
    "pt-pt": "pt",
    "pt_pt": "pt",
    "por": "pt",
    "pob": "pt",
    "portuguese": "pt",
    "en": "en",
    "en-us": "en",
    "en-gb": "en",
    "eng": "en",
    "english": "en",
}
# Códigos ISO 639-2/B (ou variantes) → código ISO 639-1 de 2 letras, que o Jellyfin
# reconhece em sufixos de sidecar via ExternalPathParser/FindLanguageInfo.
ISO_LANGUAGE_CODES = {
    "aar": "aa", "abk": "ab", "afr": "af", "aka": "ak", "amh": "am", "ara": "ar",
    "arg": "an", "asm": "as", "ava": "av", "ave": "ie", "aym": "ay", "aze": "az",
    "bak": "ba", "bam": "bm", "bel": "be", "ben": "bn", "bih": "bh", "bis": "bi",
    "bod": "bo", "tib": "bo", "bos": "bs", "bre": "br", "bul": "bg", "cat": "ca",
    "ces": "cs", "cze": "cs", "cha": "ch", "che": "ce", "chu": "cu", "chv": "cv",
    "cor": "kw", "cos": "co", "cre": "cr", "cym": "cy", "wel": "cy", "dan": "da",
    "deu": "de", "ger": "de", "div": "dv", "dzo": "dz", "ell": "el", "gre": "el",
    "epo": "eo", "est": "et", "ewe": "ee", "fao": "fo", "fas": "fa", "per": "fa",
    "fij": "fj", "fin": "fi", "fra": "fr", "fre": "fr", "ful": "ff", "gla": "gd",
    "gle": "ga", "glg": "gl", "glv": "gv", "grn": "gn", "guj": "gu", "hat": "ht",
    "hau": "ha", "her": "hz", "hin": "hi", "hmo": "ho", "hrv": "hr", "hun": "hu",
    "hye": "hy", "arm": "hy", "ibo": "ig", "ido": "io", "iii": "ii", "iku": "iu",
    "ina": "ia", "ind": "id", "ipk": "ik", "isl": "is", "ice": "is", "ita": "it",
    "jav": "jv", "jpn": "ja", "kal": "kl", "kan": "kn", "kas": "ks", "kat": "ka",
    "geo": "ka", "kau": "kr", "kaz": "kk", "khm": "km", "kik": "ki", "kin": "rw",
    "kir": "ky", "kom": "kv", "kon": "kg", "kor": "ko", "kua": "kj", "kur": "ku",
    "lat": "la", "lav": "lv", "lim": "li", "lin": "ln", "lit": "lt", "ltz": "lb",
    "lub": "lu", "lug": "lg", "mah": "mh", "mal": "ml", "mar": "mr", "mkd": "mk",
    "mac": "mk", "mlg": "mg", "mlt": "mt", "mon": "mn", "mri": "mi", "mao": "mi",
    "msa": "ms", "may": "ms", "mya": "my", "bur": "my", "nau": "na", "nav": "nv",
    "nbl": "nr", "nde": "nd", "ndo": "ng", "nep": "ne", "nld": "nl", "dut": "nl",
    "nno": "nn", "nob": "nb", "nor": "no", "nya": "ny", "oci": "oc", "oji": "oj",
    "ori": "or", "orm": "om", "oss": "os", "pan": "pa", "pli": "pi", "pol": "pl",
    "pus": "ps", "que": "qu", "roh": "rm", "ron": "ro", "rum": "ro", "run": "rn",
    "rus": "ru", "sag": "sg", "san": "sa", "sin": "si", "slk": "sk", "slo": "sk",
    "slv": "sl", "smo": "sm", "sna": "sn", "snd": "sd", "som": "so", "sot": "st",
    "spa": "es", "sqi": "sq", "alb": "sq", "ssw": "ss", "sun": "su", "swa": "sw", "tah": "ty",
    "tam": "ta", "tat": "tt", "tel": "te", "tgk": "tg", "tgl": "tl", "tha": "th",
    "tir": "ti", "ton": "to", "tsn": "tn", "tso": "ts", "tuk": "tk", "tur": "tr",
    "twi": "tw", "uig": "ug", "ukr": "uk", "urd": "ur", "uzb": "uz", "ven": "ve",
    "vie": "vi", "vol": "vo", "wln": "wa", "wol": "wo", "xho": "xh", "yid": "yi",
    "yor": "yo", "zha": "za", "zho": "zh", "chi": "zh", "zul": "zu",
}


DIRECT_PLAY_VIDEO_PROFILES = {"baseline", "constrained baseline", "main", "high"}
RETRYABLE_OUTCOMES = {"failed", "rejected"}
DIRECT_PLAY_AUDIO_PROFILES = {"lc", ""}
# O servidor entrega a mídia por um link físico de ~100 Mbps (~95 Mbps úteis). Acima deste
# teto, o navegador pede downmix/downscale e o Jellyfin transcodifica em CPU ARM sem aceleração.
# Default conservador: 12 Mbps (ajustável com --max-bitrate-mbps). A preparação pode demorar
# quanto precisar no host — a regra é o servidor nunca processar vídeo.
MAX_DIRECT_PLAY_BITRATE_BPS = 12_000_000
IMAGE_SUBTITLE_CODECS = {"hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle", "xsub"}
AUDIT_CONDITION_LABELS = {
    "container": "container outside MP4 (a remux solves it)",
    "video_codec": "video is not H.264",
    "video_profile": "video profile outside the accepted set",
    "video_level": "video level above 4.1",
    "video_pix_fmt": "pixel format other than yuv420p",
    "video_resolution": "resolution above 1080p",
    "video_fps": "frame rate above 30 fps",
    "video_vfr": "variable frame rate (VFR)",
    "video_interlaced": "interlaced video",
    "video_hdr": "HDR / Dolby Vision",
    "video_anamorphic": "anamorphic video (SAR other than 1:1)",
    "audio_codec": "audio is not AAC",
    "audio_channels": "audio with more than 2 channels",
    "audio_sample_rate": "audio sample rate other than 48 kHz",
    "audio_profile": "HE-AAC audio (profile other than LC)",
    "image_subtitles": "image-based subtitles (PGS/VobSub)",
    "high_bitrate": "bitrate above the delivery link ceiling (re-encode caps it)",
}
AUDIT_MAX_EXAMPLES = 10


def run_probe(source: Path) -> dict[str, Any] | None:
    command = [
        "ffprobe",
        "-v",
        "error",
        "-show_format",
        "-show_streams",
        "-of",
        "json",
        str(source),
    ]
    result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode != 0 or not result.stdout.strip():
        print(f"Failed to probe: {source}", file=sys.stderr)
        if result.stderr.strip():
            print(result.stderr.strip(), file=sys.stderr)
        return None

    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError as error:
        print(f"Invalid ffprobe JSON for {source}: {error}", file=sys.stderr)
        return None


def parse_duration(value: Any) -> float:
    try:
        duration = float(value)
        return duration if duration > 0 else 0.0
    except (TypeError, ValueError):
        return 0.0


# Serializa writes no log raiz, contadores compartilhados e a saida do console
# quando o lote roda em paralelo. RLock (reentrante) evita deadlock caso um caminho
# protegido chame write_log enquanto ja segura o lock. Os logs por-arquivo (video_log)
# tem caminho unico por arquivo; o lock aqui e defensivo contra intercalacao de linhas.
_PRINT_LOCK = threading.RLock()


def write_log(log_file: Path, message: str) -> None:
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{timestamp}] {message}\n"
    # Lock barato: garante que linhas concorrentes nunca se intercalem no mesmo fd.
    with _PRINT_LOCK:
        with log_file.open("a", encoding="utf-8") as handle:
            handle.write(line)


def format_seconds(value: str) -> str:
    try:
        total = max(0, int(float(value)))
    except (TypeError, ValueError):
        return "--:--:--"
    hours, remainder = divmod(total, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}"


def validate_input(source: Path, probe: dict[str, Any]) -> tuple[bool, list[str]]:
    problems: list[str] = []
    format_duration = parse_duration(probe.get("format", {}).get("duration"))
    if format_duration <= 0:
        problems.append("missing or invalid duration")

    video = first_video_stream(probe)
    if video is None:
        problems.append("no valid video stream")
    else:
        video_duration = parse_duration(video.get("duration"))
        if video_duration > 0 and format_duration > 0:
            difference = abs(format_duration - video_duration)
            if difference > max(2.0, format_duration * 0.05):
                problems.append("video duration differs significantly from the container")

    if problems:
        return False, problems

    streams_to_check = [(video, "video")]
    streams_to_check.extend(
        (stream, "audio")
        for stream in probe.get("streams", [])
        if stream.get("codec_type") == "audio"
    )
    for stream, label in streams_to_check:
        tail_check = [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-sseof",
            "-5",
            "-i",
            str(source),
            "-map",
            f"0:{stream['index']}",
            "-t",
            "5",
            "-f",
            "null",
            "-",
        ]
        result = subprocess.run(tail_check, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if result.returncode != 0:
            problems.append(f"failed to read the end of the {label} stream")
            if result.stderr.strip():
                print(f"  -> Diagnostics: {result.stderr.strip()}", file=sys.stderr)
    return not problems, problems


def first_video_stream(probe: dict[str, Any]) -> dict[str, Any] | None:
    return next(
        (
            stream
            for stream in probe.get("streams", [])
            if stream.get("codec_type") == "video" and stream.get("codec_name") != "mjpeg"
        ),
        None,
    )


def is_hdr(video: dict[str, Any]) -> bool:
    transfer = str(video.get("color_transfer", "")).lower()
    side_data = json.dumps(video.get("side_data_list", []), ensure_ascii=False).lower()
    hdr_side_data = (
        "dolby vision" in side_data
        or "dovi" in side_data
        or "hdr10+" in side_data
        or "dynamic hdr" in side_data
        or "mastering display" in side_data
        or "content light level" in side_data
    )
    return (
        transfer in {"smpte2084", "arib-std-b67"}
        or hdr_side_data
    )


def is_full_range(video: dict[str, Any]) -> bool:
    return str(video.get("color_range", "")).lower() in {"pc", "jpeg", "full"}


def is_interlaced(video: dict[str, Any]) -> bool:
    return str(video.get("field_order", "")).lower() in {"tt", "bb", "tb", "bt"}


def parse_frame_rate(video: dict[str, Any], field: str = "r_frame_rate") -> float:
    value = video.get(field, "")
    try:
        numerator, denominator = str(value).split("/", 1)
        return float(numerator) / float(denominator) if float(denominator) else 0.0
    except (ValueError, ZeroDivisionError):
        return 0.0


def is_variable_frame_rate(video: dict[str, Any]) -> bool:
    nominal = parse_frame_rate(video, "r_frame_rate")
    average = parse_frame_rate(video, "avg_frame_rate")
    if nominal <= 0 or average <= 0:
        return False
    return abs(nominal - average) > max(0.1, average * 0.02)


def target_frame_rate(video: dict[str, Any]) -> str | None:
    nominal = parse_frame_rate(video, "r_frame_rate")
    average = parse_frame_rate(video, "avg_frame_rate")
    if is_variable_frame_rate(video) and average > 0:
        return f"{min(30.0, average):.6f}".rstrip("0").rstrip(".")
    if nominal > 30:
        return "30"
    return None


def validate_output(output: Path) -> tuple[bool, list[str]]:
    probe = run_probe(output)
    if probe is None:
        return False, ["ffprobe could not read the output"]

    problems: list[str] = []
    structure_check = subprocess.run(
        ["ffprobe", "-v", "warning", "-show_entries", "format=format_name", "-of", "json", str(output)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if "chapter track not found" in structure_check.stderr.lower():
        problems.append("dangling chapter track reference")

    format_name = str(probe.get("format", {}).get("format_name", "")).lower()
    if "mp4" not in format_name:
        problems.append(f"invalid container: {format_name or 'unknown'}")

    videos = [stream for stream in probe.get("streams", []) if stream.get("codec_type") == "video"]
    if len(videos) != 1:
        problems.append(f"invalid video stream count: {len(videos)}")
    else:
        video = videos[0]
        if str(video.get("codec_name", "")).lower() != "h264":
            problems.append(f"invalid video codec: {video.get('codec_name', 'unknown')}")
        if str(video.get("profile", "")).lower() not in DIRECT_PLAY_VIDEO_PROFILES:
            problems.append(f"invalid video profile: {video.get('profile', 'unknown')}")
        if int(video.get("level", 0) or 0) > 41:
            problems.append(f"video level above the limit: {video.get('level', 'unknown')}")
        if str(video.get("codec_tag_string", "")).lower() != "avc1":
            problems.append(f"invalid video codec tag: {video.get('codec_tag_string', 'unknown')}")
        if str(video.get("pix_fmt", "")).lower() != "yuv420p":
            problems.append(f"invalid pixel format: {video.get('pix_fmt', 'unknown')}")
        if int(video.get("width", 0)) > 1920 or int(video.get("height", 0)) > 1080:
            problems.append(f"resolution above the limit: {video.get('width')}x{video.get('height')}")
        if parse_frame_rate(video) > 30.001 or parse_frame_rate(video, "avg_frame_rate") > 30.001:
            problems.append("frame rate above 30 fps")
        if is_hdr(video):
            problems.append("output still carries HDR metadata")
        if str(video.get("field_order", "progressive")).lower() not in {"progressive", "unknown", ""}:
            problems.append("output is still interlaced")

    for stream in probe.get("streams", []):
        if stream.get("codec_type") != "audio":
            continue
        if str(stream.get("codec_name", "")).lower() != "aac":
            problems.append(f"invalid audio codec: {stream.get('codec_name', 'unknown')}")
        if str(stream.get("profile") or "").lower() not in DIRECT_PLAY_AUDIO_PROFILES:
            problems.append(f"invalid audio profile: {stream.get('profile') or 'unknown'}")
        if int(stream.get("channels", 0)) > 2:
            problems.append("audio with more than two channels")
        if str(stream.get("sample_rate", "")) != "48000":
            problems.append(f"invalid audio sample rate: {stream.get('sample_rate', 'unknown')}")

    return not problems, problems


def estimate_bitrate_bps(probe: dict[str, Any]) -> float:
    format_info = probe.get("format", {})
    try:
        declared = float(format_info.get("bit_rate", 0) or 0)
    except (TypeError, ValueError):
        declared = 0.0
    if declared > 0:
        return declared
    try:
        size = float(format_info.get("size", 0) or 0)
        duration = parse_duration(format_info.get("duration"))
    except (TypeError, ValueError):
        return 0.0
    return size * 8 / duration if duration > 0 else 0.0


def is_remux_compatible(probe: dict[str, Any], video: dict[str, Any], audio_streams: list[dict[str, Any]]) -> bool:
    format_name = str(probe.get("format", {}).get("format_name", "")).lower()
    if "mp4" not in format_name or not is_video_copy_compatible(video):
        return False
    if estimate_bitrate_bps(probe) > MAX_DIRECT_PLAY_BITRATE_BPS:
        return False
    return all(
        str(stream.get("codec_name", "")).lower() == "aac"
        and int(stream.get("channels", 0)) <= 2
        and str(stream.get("sample_rate", "")) == "48000"
        and str(stream.get("profile") or "").lower() in DIRECT_PLAY_AUDIO_PROFILES
        for stream in audio_streams
    )


def is_video_copy_compatible(video: dict[str, Any], probe: dict[str, Any] | None = None) -> bool:
    profile = str(video.get("profile", "")).lower()
    level = int(video.get("level", 0) or 0)
    try:
        video_bitrate = float(video.get("bit_rate", 0) or 0)
    except (TypeError, ValueError):
        video_bitrate = 0.0
    if not video_bitrate and probe is not None:
        video_bitrate = estimate_bitrate_bps(probe)
    return (
        str(video.get("codec_name", "")).lower() == "h264"
        and profile in DIRECT_PLAY_VIDEO_PROFILES
        and level <= 41
        and str(video.get("pix_fmt", "")).lower() == "yuv420p"
        and int(video.get("width", 0)) <= 1920
        and int(video.get("height", 0)) <= 1080
        and video_bitrate <= MAX_DIRECT_PLAY_BITRATE_BPS
        and not is_hdr(video)
        and not is_interlaced(video)
        and not is_variable_frame_rate(video)
        and parse_frame_rate(video) <= 30.001
        and parse_frame_rate(video, "avg_frame_rate") <= 30.001
    )


def stream_language(stream: dict[str, Any]) -> str:
    language = str(stream.get("tags", {}).get("language", "und")).lower().replace("_", "-")
    return language or "und"


def normalized_language(stream: dict[str, Any]) -> str:
    language = stream_language(stream)
    if language in LANGUAGE_CODES:
        return LANGUAGE_CODES[language]
    for part in language.split("-"):
        mapped = ISO_LANGUAGE_CODES.get(part)
        if mapped:
            return mapped
    if re.fullmatch(r"[a-z]{2}", language):
        return language
    if re.fullmatch(r"[a-z]{3}", language):
        return language
    return "und"


def is_portuguese(stream: dict[str, Any]) -> bool:
    return stream_language(stream) in PORTUGUESE_LANGUAGES


def is_english(stream: dict[str, Any]) -> bool:
    return stream_language(stream) in ENGLISH_LANGUAGES


def stream_title(stream: dict[str, Any]) -> str:
    title = str(stream.get("tags", {}).get("title", ""))
    return re.sub(r"\s+", " ", title).strip()


def is_commentary(stream: dict[str, Any]) -> bool:
    title = stream_title(stream).lower()
    return any(term in title for term in COMMENTARY_TERMS)


def is_forced(stream: dict[str, Any]) -> bool:
    title = stream_title(stream).lower()
    return stream.get("disposition", {}).get("forced") == 1 or "forced" in title or "forçada" in title


def is_default(stream: dict[str, Any]) -> bool:
    return stream.get("disposition", {}).get("default") == 1


def subtitle_suffix(stream: dict[str, Any], *, mark_default: bool = False) -> str:
    language = normalized_language(stream)
    suffix = f".{language}"
    if is_forced(stream):
        suffix += ".forced"
    elif mark_default:
        # Convenção do Jellyfin (ExternalPathParser): nome.<lang>.default.srt marca
        # IsDefault=true, que desempata a seleção automática de legenda.
        suffix += ".default"
    return suffix


def select_portuguese_stream(streams: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Escolhe UMA trilha PT pela ordem PORTUGUESE_PRIORITY; empate → primeira no arquivo."""
    for variant in PORTUGUESE_PRIORITY:
        for stream in streams:
            if stream_language(stream) == variant:
                return stream
    return None


# Termos que marcam uma legenda como variante acessivel (nao a principal).
ACCESSIBILITY_TERMS = ("sdh", "cc", "captions", "hohe", "hi ", "hearing", "vostfr")


def is_sdh(stream: dict[str, Any]) -> bool:
    title = stream_title(stream).lower()
    if any(term in title for term in ACCESSIBILITY_TERMS):
        return True
    return stream.get("disposition", {}).get("captions") == 1


def select_main_stream(streams: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Escolhe UMA trilha 'principal' entre varias do mesmo idioma.

    Ordem de preferencia:
      1. nao-SDH (a legenda padrao vence a variante de acessibilidade);
      2. marcada como default no container (disposition.default == 1);
      3. primeira no arquivo (desempate estavel).
    Retorna None se a lista estiver vazia.
    """
    if not streams:
        return None
    non_sdh = [s for s in streams if not is_sdh(s)]
    pool = non_sdh or streams
    default = next((s for s in pool if is_default(s)), None)
    return default or pool[0]


SIDECAR_FLAGS = {"forced", "forcada", "forçada", "foreign", "default", "sdh", "cc", "hi"}


def _escape_glob(text: str) -> str:
    return text.replace("[", "[[]").replace("*", "[*]").replace("?", "[?]")


def parse_sidecar_name(name: str, base_name: str) -> tuple[str | None, bool] | None:
    """Interpreta o sufixo de um sidecar .srt.

    Política (apenas PT importa como legenda principal): retorna ("pt"|None, é_forced)
    ou None se o nome não pertence ao vídeo. Qualquer outro idioma explícito (en, ja,
    es…) é ignorado — None. Um arquivo apenas <base>.srt (sem idioma) NÃO é assumido
    como PT: releases costumam trazer um .srt inglês solto, então idioma ignoto é
    descartado. Varian­tes regionais após o idioma (pt-BR.hi) são tratadas como
    título/acessibilidade, não como idioma novo.
    """
    if not is_allowed_subtitle_name(name, base_name):
        return None
    # Normaliza variante regional com underscore (pt_br -> pt-br) ANTES de tokenizar,
    # senao o split por [._] separaria "pt" de "br" e a variante nao seria reconhecida.
    relative = Path(name).stem[len(base_name):].strip("._- ").lower().replace("_", "-")
    tokens = [token for token in re.split(r"[._]", relative) if token]
    forced = False
    language: str | None = None
    for token in reversed(tokens):
        if token in {"forced", "forcada", "forçada", "foreign"}:
            forced = True
            continue
        if token in {"default", "sdh", "cc", "hi"} or re.fullmatch(r"\d+", token):
            continue
        # Primeiro token que parece idioma define PT; qualquer outro idioma -> None.
        mapped = LANGUAGE_CODES.get(token) or LANGUAGE_CODES.get(token.replace("-", "_"))
        language = "pt" if mapped == "pt" else None
        break
    if not tokens:
        language = None  # <base>.srt sem idioma = ignoto -> descarta (nao e PT garantido)
    return language, forced


def sidecar_priority_token(name: str, base_name: str) -> int:
    """Rank de variantes PT de um sidecar (menor = melhor); -1 quando não é PT."""
    parsed = parse_sidecar_name(name, base_name)
    if parsed is None:
        return -1
    # Mesma normalizacao de underscore->hifen do parse_sidecar_name para manter pt_br inteiro.
    stem_relative = Path(name).stem[len(base_name):].strip("._- ").lower().replace("_", "-")
    for token in reversed([token for token in re.split(r"[._]", stem_relative) if token]):
        if token in SIDECAR_FLAGS or re.fullmatch(r"\d+", token):
            continue
        variant = token.replace("_", "-")
        if variant in PORTUGUESE_PRIORITY:
            return PORTUGUESE_PRIORITY.index(variant)
        base_variant = variant.split("-")[0]
        if "-" in variant and base_variant == "pt":
            return PORTUGUESE_PRIORITY.index(variant) if variant in PORTUGUESE_PRIORITY else 4
        return -1
    return -1


def _srt_is_valid(path: Path) -> bool:
    """Um .srt so conta como extraido se tiver pelo menos uma cue com '-->'.

    Impede que saida vazia/lixo do ffmpeg (ex.: codec de imagem convertido as pressas)
    marque um idioma como coberto e suprima sidecars bons da origem.
    """
    try:
        return "-->" in path.read_text(encoding="utf-8-sig", errors="ignore")[:65536]
    except OSError:
        return False


def extract_subtitles(
    source: Path,
    destination: Path,
    base_name: str,
    streams: list[dict[str, Any]],
) -> set[str]:
    """Extrai as trilhas de texto PT/forced para o destino.

    Politica: APENAS legenda PT (uma principal, preferindo a nao-SDH; variante segue
    PORTUGUESE_PRIORITY). Trilhas de qualquer outro idioma sao ignoradas, EXCETO as
    FORCED, que sao sempre extraidas a mais (utilidade propria). Retorna os idiomas
    cobertos por extracao BEM-SUCEDIDA (arquivo valido lido do disco), que tem
    precedencia sobre sidecars do disco no mesmo idioma. A sincronizacao NAO acontece
    aqui - ela e feita uma unica vez sobre todos os sidecars do destino
    (sync_destination_subtitles).
    """
    text_streams = [
        stream
        for stream in streams
        if str(stream.get("codec_name", "")).lower() in TEXT_SUBTITLE_CODECS
        and (is_portuguese(stream) or is_forced(stream))
    ]
    # Forcadas sao sempre extraidas; o filtro de idioma vale so para as nao-forcadas.
    forced_streams = [stream for stream in text_streams if is_forced(stream)]
    main_pool = [stream for stream in text_streams if not is_forced(stream)]

    # Mantem UMA trilha principal PT (nao-SDH, pela PORTUGUESE_PRIORITY). Qualquer outra
    # trilha nao-forcada (outro idioma ou variante PT duplicada) fica de fora.
    chosen: list[dict[str, Any]] = []
    pt_candidates = [stream for stream in main_pool if is_portuguese(stream)]
    if pt_candidates:
        non_sdh_pt = [stream for stream in pt_candidates if not is_sdh(stream)]
        pool = non_sdh_pt or pt_candidates
        chosen.append(select_portuguese_stream(pool) or pool[0])
    # Trilhas sem idioma PT que nao sejam forcadas: descarta.
    selected = chosen + forced_streams

    # A trilha PT nao-forcada recebe a flag .default (receita do guia de legendas PT-BR).
    pt_main = next(
        (stream for stream in chosen if is_portuguese(stream)),
        None,
    )
    covered_languages: set[str] = set()
    for index, stream in enumerate(selected):
        suffix = subtitle_suffix(stream, mark_default=stream is pt_main)
        target = destination / f"{base_name}{suffix}.srt"
        if target.exists():
            target = destination / f"{base_name}{suffix}.{index}.srt"

        language = stream_language(stream)
        title = stream_title(stream)
        print(f"  -> Extracting subtitle ({language}): {title} -> {target}")
        command = [
            "ffmpeg",
            "-nostdin",
            "-y",
            "-v",
            "error",
            "-i",
            str(source),
            "-map",
            f"0:{stream['index']}",
            "-c:s",
            "srt",
            str(target),
        ]
        result = subprocess.run(command, capture_output=True, text=True, check=False)
        if result.returncode != 0 or not target.is_file() or not _srt_is_valid(target):
            reason = (result.stderr or result.stdout or "").strip().splitlines()
            detail = reason[-1] if reason else f"no usable output for {stream['index']}"
            print(f"  -> Subtitle extraction FAILED ({language}): {detail}")
            if target.exists():
                target.unlink(missing_ok=True)
            continue
        if not is_forced(stream):
            normalized = normalized_language(stream)
            if normalized == "pt":
                covered_languages.add(normalized)
    return covered_languages


def copy_external_subtitles(
    source: Path,
    destination: Path,
    base_name: str,
    covered_languages: set[str],
) -> None:
    """Copia para o destino UM sidecar PT (se existir e o embed não cobriu), renomeando
    para o padrão Jellyfin (<base>.pt.default.srt).

    Politica: apenas PT como legenda principal; sidecars de qualquer outro idioma sao
    ignorados. Precedência: trilha embutida PT extraída com sucesso vence sidecar PT.
    Entre sidecars PT vale a ordem de variantes (pt-br > pt-pt > pt > por > portuguese).
    Forçadas (de qualquer idioma) são sempre copiadas com o nome original.
    A pasta fonte permanece intacta.
    """
    candidates: list[tuple[int, Path]] = []
    forced_files: list[Path] = []
    for subtitle in sorted(source.parent.glob(_escape_glob(base_name) + "*.srt")):
        parsed = parse_sidecar_name(subtitle.name, base_name)
        if parsed is None:
            continue
        language, forced = parsed
        if forced:
            forced_files.append(subtitle)
        elif language == "pt":
            priority = sidecar_priority_token(subtitle.name, base_name)
            candidates.append((-1 if priority < 0 else priority, subtitle))
        # Qualquer outro idioma (inclusive EN explicito ou .srt sem idioma): ignorado.

    if "pt" in covered_languages:
        if candidates:
            print("  -> Keeping embedded PT subtitle over sidecars")
    elif candidates:
        candidates.sort(key=lambda item: (item[0], str(item[1])))
        _, winner = candidates[0]
        target = destination / f"{base_name}.pt.default.srt"
        if not target.exists():
            shutil.copy2(winner, target)
            print(f"  -> Copied external subtitle: {winner.name} -> {target.name}")
        for _, loser in candidates[1:]:
            print(f"  -> Skipped duplicate {loser.name} (kept {winner.name})")

    for subtitle in forced_files:
        target = destination / subtitle.name
        if not target.exists():
            shutil.copy2(subtitle, target)
            print(f"  -> Copied external subtitle: {subtitle.name}")


def sync_destination_subtitles(
    destination: Path,
    base_name: str,
    source: Path,
    sync_tool: list[str] | None,
    video_log: Path | None = None,
    root_log: Path | None = None,
) -> tuple[list[str], list[str]]:
    """Sincroniza TODO sidecar pousado no destino (extraído ou movido), contra o vídeo-fonte.

    Retorna (sincronizadas, falhas) e grava o resultado nos logs para auditoria posterior.
    """
    if sync_tool is None:
        return [], []
    import sync_subtitles as subtitle_sync

    synced: list[str] = []
    failed: list[str] = []
    for sidecar in sorted(destination.glob(_escape_glob(base_name) + "*.srt")):
        if not sidecar.is_file() or sidecar.stat().st_size == 0:
            continue
        snapshot = sidecar.read_bytes()  # pré-sync, para auditar a transformação
        # CLI do ffsubsync: -i <srt> [flags] <referência-posicional> (vídeo). Não existe -s.
        command = [*sync_tool, "-i", str(sidecar), "--overwrite-input", str(source)]
        result = subprocess.run(command, capture_output=True, text=True, check=False)
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "").strip().splitlines()
            reason = detail[-1] if detail else "unknown error"
            print(f"  -> Subtitle sync failed for {sidecar.name} (kept unsynced): {reason}")
            failed.append(sidecar.name)
            if video_log is not None:
                write_log(video_log, f"Subtitle sync FAILED (kept unsynced): {sidecar.name}: {reason}")
            continue
        import tempfile as _tempfile
        with _tempfile.NamedTemporaryFile("wb", suffix=".before.srt", delete=False) as handle:
            handle.write(snapshot)
            before_path = Path(handle.name)
        try:
            ok, info = subtitle_sync.verify_sync_transform(before_path, sidecar)
        finally:
            before_path.unlink(missing_ok=True)
        if not ok:
            sidecar.write_bytes(snapshot)  # transformação anormal -> reverter
            print(f"  -> Subtitle sync REJECTED for {sidecar.name} (reverted): {info}")
            failed.append(sidecar.name)
            if video_log is not None:
                write_log(video_log, f"Subtitle sync REJECTED (not a pure transform, reverted): {sidecar.name}: {info}")
            continue
        print(f"  -> Subtitle synchronized with ffsubsync: {sidecar.name} ({info})")
        synced.append(sidecar.name)
        if video_log is not None:
            write_log(video_log, f"Subtitle synchronized: {sidecar.name} ({info})")
    # Sem backups no pipeline: o sync é in-place e verificado; remove .synced.* antigos do destino.
    for leftover in sorted(destination.glob(_escape_glob(base_name) + "*.synced.*.srt")):
        leftover.unlink(missing_ok=True)
        if video_log is not None:
            write_log(video_log, f"Removed stale subtitle backup: {leftover.name}")
    if video_log is not None and (synced or failed):
        write_log(video_log, f"Subtitle sync summary: {len(synced)} ok, {len(failed)} failed")
    if root_log is not None and failed:
        write_log(root_log, f"Subtitle sync failures: {source} -> {', '.join(failed)}")
    return synced, failed


def is_allowed_subtitle_name(name: str, base_name: str) -> bool:
    if not name.lower().startswith(base_name.lower()):
        return False
    relative_name = name[len(base_name):]
    if relative_name.lower() == ".srt":
        return True  # <base>.srt puro = PT por convenção do projeto
    if relative_name and relative_name[0] not in "._- ":
        return False
    lowered_name = relative_name.lower()
    # Grafias de "forçada" aceitas: forced / forcada (sem cedilha) / forçada (com ç).
    # O parser interno usa o mesmo conjunto {forced, forcada, forçada, foreign}.
    if re.search(r"(?i)(^|[._-])(?:forced|forcada|forçada)(?=$|[._-])", lowered_name):
        return True
    # Sidecars já conformes ao padrão (<nome>.pt.default.srt) devem ser preservados.
    if re.search(r"(?i)(^|[._-])(?:default)(?=$|[._-])", lowered_name):
        return True
    # Apenas PT interessa como legenda principal; qualquer outro idioma é ignorado.
    pt_tokens = re.compile(r"(?<![a-z])(?:pt(?:[-_][a-z]{2})?|por|pob|portuguese)(?![a-z])")
    return bool(pt_tokens.search(lowered_name))


def build_video_args(video: dict[str, Any], crf: int, encoder: str = "libx264", animation: bool = False) -> list[str]:
    filter_prefix = ""
    if is_interlaced(video):
        print("  -> Video: interlaced source detected; applying deinterlacing...")
        filter_prefix = "yadif=mode=0:parity=auto:deint=all,"

    if is_hdr(video):
        print("  -> Video: HDR to SDR with tone mapping...")
        filter_value = (
            filter_prefix +
            "zscale=transfer=linear:npl=100,format=gbrpf32le,"
            "tonemap=mobius,zscale=transfer=bt709:matrix=bt709:primaries=bt709,"
            "scale=w='min(1920,iw)':h='min(1080,ih)':force_original_aspect_ratio=decrease,"
            "format=yuv420p"
        )
    else:
        print("  -> Video: H.264 SDR compatible...")
        range_filter = ",scale=in_range=full:out_range=limited" if is_full_range(video) else ""
        filter_value = (
            filter_prefix +
            "scale=w='min(1920,iw)':h='min(1080,ih)':force_original_aspect_ratio=decrease,"
            f"format=yuv420p{range_filter}"
        )

    common_tail = [
        "-profile:v",
        "high",
        "-level:v",
        "4.1",
        "-pix_fmt",
        "yuv420p",
        "-color_range",
        "1",
        "-colorspace",
        "1",
        "-color_primaries",
        "1",
        "-color_trc",
        "1",
        "-fps_mode",
        "cfr",
    ]

    if encoder == "nvenc":
        print("  -> Video: using NVENC (GPU)...")
        args = [
            "-vf",
            filter_value,
            "-c:v",
            "h264_nvenc",
            "-preset",
            "p5",
            "-tune",
            "hq",
            "-rc",
            "vbr",
            "-cq",
            str(crf),
            "-b:v",
            "0",
            *common_tail,
        ]
        # Nota: nao ha tuning NVENC especifico de animacao que pague o custo. Medido
        # (Be Cool, 1080p): -spatial-aq/-temporal-aq/-aq-strength gastaram +38% de bitrate
        # com SSIM ligeiramente MENOR (0.9919 vs 0.9922). Entao --animation so afeta libx264;
        # no NVENC os argumentos sao identicos com ou sem a flag.
    else:
        args = [
            "-vf",
            filter_value,
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-tune",
            "animation" if animation else "film",
            "-crf",
            str(crf),
            *common_tail,
        ]
    output_frame_rate = target_frame_rate(video)
    if is_variable_frame_rate(video):
        print(f"  -> Video: VFR detected; normalizing to {output_frame_rate} fps...")
    if output_frame_rate:
        args.extend(["-r", output_frame_rate])
    return args


def select_audio_streams(audio_streams: list[dict[str, Any]]) -> list[dict[str, Any]]:
    def sort_key(stream: dict[str, Any]) -> tuple[int, int, int, int]:
        original_index = int(stream.get("index", 0))
        return (
            1 if is_commentary(stream) else 0,
            0 if is_portuguese(stream) else 1,
            0 if is_default(stream) else 1,
            original_index,
        )

    return sorted(audio_streams, key=sort_key)


def build_audio_args(audio_streams: list[dict[str, Any]]) -> tuple[list[str], list[str], list[str]]:
    maps: list[str] = []
    codecs: list[str] = []
    metadata: list[str] = []
    selected_audio = select_audio_streams(audio_streams)
    if selected_audio:
        selected = selected_audio[0]
        print(f"  -> Default audio: {stream_language(selected)} - {stream_title(selected) or 'main track'}")

    for audio_index, stream in enumerate(selected_audio):
        maps.extend(["-map", f"0:{stream['index']}"])

        codec_name = str(stream.get("codec_name", "")).lower()
        channels = int(stream.get("channels", 0) or 0)
        sample_rate = str(stream.get("sample_rate", ""))
        audio_profile = str(stream.get("profile") or "").lower()

        if codec_name == "aac" and channels <= 2 and sample_rate == "48000" and audio_profile in DIRECT_PLAY_AUDIO_PROFILES:
            print(f"  -> Audio {audio_index}: already compatible, copying without re-encoding")
            codecs.extend(
                [
                    f"-c:a:{audio_index}",
                    "copy",
                    f"-disposition:a:{audio_index}",
                    "default" if audio_index == 0 else "0",
                ]
            )
        else:
            profile_note = ""
            if codec_name == "aac" and audio_profile not in DIRECT_PLAY_AUDIO_PROFILES:
                profile_note = f" (profile {stream.get('profile') or 'unknown'} is not accepted by the clients)"
            print(f"  -> Audio {audio_index}: converting to AAC stereo 48 kHz{profile_note}")
            codecs.extend(
                [
                    f"-c:a:{audio_index}",
                    "aac",
                    f"-profile:a:{audio_index}",
                    "aac_low",
                    f"-b:a:{audio_index}",
                    "160k",
                    f"-ac:a:{audio_index}",
                    "2",
                    f"-ar:a:{audio_index}",
                    "48000",
                    f"-disposition:a:{audio_index}",
                    "default" if audio_index == 0 else "0",
                ]
            )

        metadata.extend([f"-metadata:s:a:{audio_index}", f"language={normalized_language(stream)}"])
        metadata.extend([f"-metadata:s:a:{audio_index}", f"title={stream_title(stream)}"])
    return maps, codecs, metadata


NVENC_ERROR_HINTS = (
    (
        ("cuda_error_no_device", "no cuda-capable device", "no cuda capable device", "cuinit(0) failed"),
        "no CUDA-capable device detected (check that the GPU is visible to the process)",
    ),
    (("cannot load nvcuda", "nvcuda.dll", "cannot load libcuda", "libcuda"), "NVIDIA driver/CUDA not available"),
    (
        ("no nvenc capable devices", "no capable devices found", "openencodesessionex"),
        "no NVENC capable device available",
    ),
    (
        ("driver does not support", "minimum required nvidia driver"),
        "NVIDIA driver too old for this ffmpeg version",
    ),
    (
        ("unknown encoder", "encoder not found", "no such encoder"),
        "this ffmpeg build does not include the h264_nvenc encoder",
    ),
    (
        ("error setting option preset", "error setting option tune", "error setting option rc", "error setting option cq"),
        "NVENC options not supported by this ffmpeg version",
    ),
    (("error while opening encoder", "initialize encoder failed"), "failed to initialize the NVENC encoder"),
)


def detect_nvenc_error(video_log: Path) -> str | None:
    if not video_log.exists():
        return None
    text = video_log.read_text(encoding="utf-8", errors="replace")
    command_marker = text.rfind("Command:")
    if command_marker != -1:
        command_end = text.find("\n", command_marker)
        if command_end != -1:
            text = text[command_end + 1:]
    lowered = text.lower()
    for patterns, hint in NVENC_ERROR_HINTS:
        if any(pattern in lowered for pattern in patterns):
            return hint
    return None


def process_file(
    source: Path,
    root: Path,
    crf: int,
    root_log: Path,
    force_full: bool = False,
    analyze_only: bool = False,
    analysis_results: list[tuple[Path, str]] | None = None,
    decision_counts: dict[str, int] | None = None,
    overwrite: bool = False,
    encoder: str = "libx264",
    sync_tool: list[str] | None = None,
    animation: bool = False,
    threads: int = 0,
) -> str:
    relative_parent = source.parent.relative_to(root)
    destination = root / "DirectPlay" / relative_parent
    log_directory = root / "Logs" / relative_parent
    log_directory.mkdir(parents=True, exist_ok=True)

    base_name = source.stem
    temporary = destination / f"{base_name}.tmp.mp4"
    output = destination / f"{base_name}.mp4"
    video_log = log_directory / f"{base_name}.log"
    progress_file = log_directory / f"{base_name}.progress"
    write_log(video_log, f"Starting: {source}")
    write_log(root_log, f"Starting: {source}")
    if output.exists() and not analyze_only and not overwrite:
        # Pula apenas se o output for pelo menos tao recente quanto a fonte. Se a fonte
        # foi editada/recriada apos a conversao (mtime mais novo), reprocessa em vez de
        # servir video desatualizado. Sem indice separado: usa o proprio filesystem.
        try:
            stale = source.stat().st_mtime > output.stat().st_mtime
        except OSError:
            stale = False
        if stale:
            print(f"Source newer than output, reprocessing: {source}")
            write_log(video_log, "Reprocessing: source modified after previous output")
            write_log(root_log, f"Reprocessing (source newer): {source}")
        else:
            print(f"Skipping (already exists): {source}")
            write_log(video_log, "Skipped: output already exists")
            write_log(root_log, f"Skipped: output already exists - {source}")
            return "skipped"
    if temporary.exists():
        temporary.unlink()
    if progress_file.exists():
        progress_file.unlink()

    if not analyze_only:
        print(f"\n----------------------------------------\nProcessing: {source}")
    probe = run_probe(source)
    if probe is None:
        write_log(video_log, "Failure: ffprobe could not parse the input")
        write_log(root_log, f"ffprobe failure: {source}")
        return "failed"

    valid_input, input_problems = validate_input(source, probe)
    if not valid_input:
        print(f"Input rejected in validation: {source}", file=sys.stderr)
        for problem in input_problems:
            print(f"  - {problem}", file=sys.stderr)
            write_log(video_log, f"Input rejected: {problem}")
        write_log(root_log, f"Input rejected: {source}")
        return "rejected"

    video = first_video_stream(probe)
    if video is None:
        print(f"No video stream found: {source}", file=sys.stderr)
        return "failed"

    streams = probe.get("streams", [])
    subtitles = [stream for stream in streams if stream.get("codec_type") == "subtitle"]
    audio = [stream for stream in streams if stream.get("codec_type") == "audio"]

    if force_full:
        mode = "full re-encode"
    elif is_remux_compatible(probe, video, audio):
        mode = "remux"
    elif is_video_copy_compatible(video, probe):
        mode = "copy video + convert audio"
    else:
        mode = "full re-encode"

    if analyze_only and analysis_results is not None:
        with _PRINT_LOCK:
            analysis_results.append((source.relative_to(root), mode))
    else:
        print(f"  -> Decision: {mode}")
    if decision_counts is not None:
        with _PRINT_LOCK:
            decision_counts[mode] = decision_counts.get(mode, 0) + 1
    write_log(video_log, f"Decision: {mode}")
    write_log(root_log, f"Decision: {source} -> {mode}")
    if analyze_only:
        return "analyzed"

    destination.mkdir(parents=True, exist_ok=True)
    covered_languages = extract_subtitles(source, destination, base_name, subtitles)
    copy_external_subtitles(source, destination, base_name, covered_languages)

    if mode == "remux":
        print("  -> Video/audio already compatible; doing a fast REMUX...")
        write_log(video_log, "Mode: remux without re-encoding")
        audio_maps, _, metadata_args = build_audio_args(audio)
        disposition_args: list[str] = []
        for audio_index in range(len(audio)):
            disposition_args.extend([
                f"-disposition:a:{audio_index}",
                "default" if audio_index == 0 else "0",
            ])
        codec_args = ["-c", "copy", *disposition_args]
    elif mode == "copy video + convert audio":
        print("  -> Video compatible; copying video and converting audio only...")
        write_log(video_log, "Mode: video copy with audio conversion")
        audio_maps, audio_args, metadata_args = build_audio_args(audio)
        codec_args = ["-c:v", "copy"] + audio_args
    else:
        audio_maps, audio_args, metadata_args = build_audio_args(audio)
        codec_args = build_video_args(video, crf, encoder, animation=animation) + audio_args
        write_log(video_log, "Mode: full re-encode" + (" (nvenc)" if encoder == "nvenc" else ""))
    thread_args = ["-threads", str(threads)] if threads > 0 else []
    command = [
        "ffmpeg",
        "-nostdin",
        "-y",
        *thread_args,
        "-i",
        str(source),
        "-map",
        f"0:{video['index']}",
        *audio_maps,
        *codec_args,
        *metadata_args,
        "-sn",
        "-map_chapters",
        "0",
        "-map_metadata",
        "0",
        "-metadata",
        "title=",
        "-metadata:s:v:0",
        "title=",
        "-movflags",
        "+faststart",
        "-progress",
        str(progress_file),
        "-stats_period",
        "1",
        str(temporary),
    ]

    write_log(video_log, "Command: " + " ".join(command))
    start_time = datetime.now()
    with video_log.open("a", encoding="utf-8") as log_handle:
        process = subprocess.Popen(
            command,
            stdout=log_handle,
            stderr=log_handle,
        )
        last_progress = ""
        while process.poll() is None:
            if progress_file.exists():
                progress_data = {}
                for progress_line in progress_file.read_text(encoding="utf-8", errors="replace").splitlines():
                    if "=" in progress_line:
                        key, value = progress_line.split("=", 1)
                        progress_data[key] = value
                out_time_ms = progress_data.get("out_time_ms", "")
                try:
                    out_seconds = float(out_time_ms) / 1_000_000
                except (TypeError, ValueError):
                    out_seconds = 0.0
                duration = parse_duration(probe.get("format", {}).get("duration"))
                percent = min(100.0, out_seconds / duration * 100) if duration else 0.0
                status = (
                    f"  -> [{base_name}] {percent:6.2f}% | time {format_seconds(str(out_seconds))} | "
                    f"speed {progress_data.get('speed', '?')} | "
                    f"dup {progress_data.get('dup_frames', '0')} | "
                    f"drop {progress_data.get('drop_frames', '0')}"
                )
                if status != last_progress:
                    with _PRINT_LOCK:
                        print(status, end="\r", flush=True)
                    last_progress = status
            time.sleep(1)
        result_code = process.wait()
    if progress_file.exists():
        progress_file.unlink()
    with _PRINT_LOCK:
        print()
    write_log(video_log, f"Conversion finished in {datetime.now() - start_time}")

    if result_code != 0 or not temporary.exists():
        temporary.unlink(missing_ok=True)
        print(f"Failed to convert: {source}", file=sys.stderr)
        write_log(video_log, f"Conversion failed: code {result_code}")
        if encoder == "nvenc":
            nvenc_error = detect_nvenc_error(video_log)
            detail = f": {nvenc_error}" if nvenc_error else ""
            print(f"  -> NVENC encoder failure{detail}.", file=sys.stderr)
            print("  -> No automatic fallback to CPU will be performed.", file=sys.stderr)
            print("  -> To process with CPU, run again with: --encoder libx264", file=sys.stderr)
            write_log(video_log, f"NVENC failed{detail}; no automatic fallback to CPU")
            write_log(root_log, f"NVENC failure (no CPU fallback): {source}")
            return "failed"
        write_log(root_log, f"Conversion failed: {source}")
        return "failed"

    if temporary.stat().st_size <= 1024 * 1024:
        temporary.unlink(missing_ok=True)
        print(f"Output discarded for being smaller than 1 MiB: {source}")
        write_log(video_log, "Output discarded: smaller than 1 MiB")
        write_log(root_log, f"Output discarded by size: {source}")
        return "rejected"

    valid, problems = validate_output(temporary)
    if not valid:
        temporary.unlink(missing_ok=True)
        print(f"Output rejected in validation: {source}", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
            write_log(video_log, f"Output rejected: {problem}")
        write_log(root_log, f"Output rejected in validation: {source}")
        return "rejected"

    temporary.replace(output)
    # Toda legenda que pousou no destino (extraída do vídeo ou movida do disco) é
    # sincronizada aqui, uma única vez, contra o vídeo-fonte.
    sync_destination_subtitles(destination, base_name, source, sync_tool, video_log=video_log, root_log=root_log)
    output_probe = run_probe(output)
    # Bloco de sucesso + tabela sob lock: em modo paralelo a tabela tem varias linhas
    # e nao pode intercalar com saida de outros arquivos.
    with _PRINT_LOCK:
        print(f"Success -> {output}")
        if output_probe is not None:
            try:
                print_comparison_table(probe, source.stat().st_size, output, output_probe)
            except Exception as error:  # nunca derrubar o lote por causa do relatório
                write_log(video_log, f"Comparison table skipped: {error}")
    write_log(video_log, f"Success: {output}")
    write_log(root_log, f"Success: {output}")
    return "success"


def _stream_summary(streams: list[dict[str, Any]], size_bytes: int, duration: float) -> dict[str, str]:
    video = first_video_stream({"streams": streams}) or {}
    audios = [stream for stream in streams if stream.get("codec_type") == "audio"]
    subs = [stream for stream in streams if stream.get("codec_type") == "subtitle"]
    channels = sum(int(stream.get("channels", 0) or 0) for stream in audios)
    audio_desc = "/".join(
        f"{str(stream.get('codec_name', '?')).upper()} {int(stream.get('channels', 0) or 0)}ch"
        for stream in audios
    ) or "-"
    bitrate_mbps = size_bytes * 8 / duration / 1_000_000 if duration > 0 else 0.0
    return {
        "video": (
            f"{str(video.get('codec_name', '?')).upper()} "
            f"{video.get('profile', '?')} L{video.get('level', '?')} "
            f"{video.get('pix_fmt', '?')}"
        ),
        "res": f"{video.get('width', '?')}x{video.get('height', '?')}",
        "fps": f"{parse_frame_rate(video):.3f}" if parse_frame_rate(video) else "?",
        "audio": audio_desc,
        "subs": str(len(subs)),
        "size": f"{size_bytes / 1_000_000_000:.2f} GB ({bitrate_mbps:.1f} Mbps)",
    }


def print_comparison_table(source_probe: dict[str, Any], source_size: int, output: Path, output_probe: dict[str, Any]) -> None:
    """Tabela terminal original vs convertido, impressa após cada sucesso."""
    duration = parse_duration(source_probe.get("format", {}).get("duration"))
    before = _stream_summary(source_probe.get("streams", []), source_size, duration)
    after = _stream_summary(output_probe.get("streams", []), output.stat().st_size, duration)
    rows = [
        ("", "before", "after"),
        ("video", before["video"], after["video"]),
        ("res/fps", f"{before['res']} @{before['fps']}", f"{after['res']} @{after['fps']}"),
        ("audio", before["audio"], after["audio"]),
        ("subs(embed)", before["subs"], after["subs"]),
        ("size", before["size"], after["size"]),
    ]
    width = max(len(value) for row in rows for value in row[1:]) + 2
    label_width = max(len(row[0]) for row in rows) + 1
    print("  ┌" + "─" * (label_width + 1) + "┬" + "─" * width + "┬" + "─" * width + "┐")
    for label, left, right in rows:
        print(f"  │ {label:<{label_width}}│ {left:<{width - 1}}│ {right:<{width - 1}}│")
    print("  └" + "─" * (label_width + 1) + "┴" + "─" * width + "┴" + "─" * width + "┘")


def is_anamorphic(video: dict[str, Any]) -> bool:
    sample_aspect_ratio = str(video.get("sample_aspect_ratio", "") or "").strip()
    return sample_aspect_ratio not in {"", "N/A", "0:1", "1:1"}


def audit_conditions(
    probe: dict[str, Any],
    video: dict[str, Any],
    audio_streams: list[dict[str, Any]],
    subtitle_streams: list[dict[str, Any]],
) -> list[str]:
    conditions: list[str] = []

    format_name = str(probe.get("format", {}).get("format_name", "")).lower()
    if "mp4" not in format_name:
        conditions.append("container")

    if str(video.get("codec_name", "")).lower() != "h264":
        conditions.append("video_codec")
    else:
        if str(video.get("profile", "")).lower() not in DIRECT_PLAY_VIDEO_PROFILES:
            conditions.append("video_profile")
        if int(video.get("level", 0) or 0) > 41:
            conditions.append("video_level")
    if str(video.get("pix_fmt", "")).lower() != "yuv420p":
        conditions.append("video_pix_fmt")
    if int(video.get("width", 0)) > 1920 or int(video.get("height", 0)) > 1080:
        conditions.append("video_resolution")
    if parse_frame_rate(video) > 30.001 or parse_frame_rate(video, "avg_frame_rate") > 30.001:
        conditions.append("video_fps")
    if is_variable_frame_rate(video):
        conditions.append("video_vfr")
    if is_interlaced(video):
        conditions.append("video_interlaced")
    if is_hdr(video):
        conditions.append("video_hdr")
    if is_anamorphic(video):
        conditions.append("video_anamorphic")

    for stream in audio_streams:
        if str(stream.get("codec_name", "")).lower() != "aac":
            conditions.append("audio_codec")
        if int(stream.get("channels", 0) or 0) > 2:
            conditions.append("audio_channels")
        if str(stream.get("sample_rate", "")) != "48000":
            conditions.append("audio_sample_rate")
        if str(stream.get("profile") or "").lower() not in DIRECT_PLAY_AUDIO_PROFILES:
            conditions.append("audio_profile")

    if any(str(stream.get("codec_name", "")).lower() in IMAGE_SUBTITLE_CODECS for stream in subtitle_streams):
        conditions.append("image_subtitles")

    if estimate_bitrate_bps(probe) > MAX_DIRECT_PLAY_BITRATE_BPS:
        conditions.append("high_bitrate")

    unique: list[str] = []
    for condition in conditions:
        if condition not in unique:
            unique.append(condition)
    return unique


def audit_decision(probe: dict[str, Any], video: dict[str, Any], audio_streams: list[dict[str, Any]]) -> str:
    if is_remux_compatible(probe, video, audio_streams):
        return "nothing (already compatible)"
    if is_video_copy_compatible(video, probe):
        return "copy video + convert audio"
    return "full re-encode"


def audit_library(sources: list[Path], root: Path, audit_log: Path, root_log: Path) -> int:
    decision_counts: dict[str, int] = {}
    condition_counts: dict[str, int] = {}
    condition_examples: dict[str, list[Path]] = {}
    unreadable: list[Path] = []

    print(f"Auditing {len(sources)} file(s). Nothing will be converted.\n")
    for index, source in enumerate(sources, start=1):
        probe = run_probe(source)
        video = first_video_stream(probe) if probe else None
        if probe is None or video is None:
            unreadable.append(source.relative_to(root))
            continue

        streams = probe.get("streams", [])
        audio = [stream for stream in streams if stream.get("codec_type") == "audio"]
        subtitles = [stream for stream in streams if stream.get("codec_type") == "subtitle"]

        decision = audit_decision(probe, video, audio)
        decision_counts[decision] = decision_counts.get(decision, 0) + 1

        relative = source.relative_to(root)
        for condition in audit_conditions(probe, video, audio, subtitles):
            condition_counts[condition] = condition_counts.get(condition, 0) + 1
            condition_examples.setdefault(condition, []).append(relative)

        if index % 100 == 0:
            print(f"  ... {index} file(s) audited")

    print(f"\nAudit finished: {len(sources)} file(s).\n")

    print("What the script would do:")
    for decision in ("nothing (already compatible)", "copy video + convert audio", "full re-encode"):
        count = decision_counts.get(decision, 0)
        if count:
            print(f"  {decision}: {count}")

    print("\nConditions found in the sources:")
    if not condition_counts:
        print("  none")
    for condition, label in AUDIT_CONDITION_LABELS.items():
        count = condition_counts.get(condition, 0)
        if not count:
            continue
        print(f"  {label}: {count}")
        for example in condition_examples.get(condition, [])[:AUDIT_MAX_EXAMPLES]:
            print(f"      - {example}")
        remaining = count - AUDIT_MAX_EXAMPLES
        if remaining > 0:
            print(f"      ... and {remaining} more file(s)")

    if unreadable:
        print(f"\nCould not be probed ({len(unreadable)}):")
        for relative in unreadable[:AUDIT_MAX_EXAMPLES]:
            print(f"  - {relative}")
        if len(unreadable) > AUDIT_MAX_EXAMPLES:
            print(f"  ... and {len(unreadable) - AUDIT_MAX_EXAMPLES} more file(s)")

    lines = [f"Direct Play audit - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}", f"Root: {root}", ""]
    lines.append("== What the script would do ==")
    for decision, count in sorted(decision_counts.items()):
        lines.append(f"{decision}: {count}")
    lines.append("")
    lines.append("== Risk conditions (not mutually exclusive) ==")
    for condition, label in AUDIT_CONDITION_LABELS.items():
        count = condition_counts.get(condition, 0)
        if not count:
            continue
        lines.append(f"[{condition}] {label}: {count}")
        for example in condition_examples.get(condition, []):
            lines.append(f"  - {example}")
    if unreadable:
        lines.append("")
        lines.append("== Could not be probed ==")
        for relative in unreadable:
            lines.append(f"  - {relative}")
    audit_log.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"\nDetailed report: {audit_log}")
    write_log(root_log, f"Audit finished: {len(sources)} file(s)")
    for condition, count in sorted(condition_counts.items()):
        write_log(root_log, f"  {condition}: {count}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Converts videos to Jellyfin Direct Play MP4.")
    parser.add_argument("path", nargs="?", default=".", help="Root input directory")
    parser.add_argument("--crf", type=int, default=20, help="H.264 CRF, from 0 to 51 (default: 20)")
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument("--analyze", action="store_true", help="Only analyze and show the decision, without converting")
    mode_group.add_argument("--full", action="store_true", help="Force full re-encode of the video")
    mode_group.add_argument(
        "--audit",
        action="store_true",
        help="Only list the risk conditions of the sources, without converting (fast scan)",
    )
    parser.add_argument("--overwrite", action="store_true", help="Reprocess files that already have output")
    parser.add_argument(
        "--retry-failed",
        action="store_true",
        help="Reprocess only the files that failed in the previous run",
    )
    parser.add_argument(
        "--encoder",
        choices=["libx264", "nvenc"],
        default="libx264",
        help="Video encoder: libx264 (CPU, default) or nvenc (GPU)",
    )
    parser.add_argument(
        "--sync-subtitles",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="After extracting sidecar subtitles, align them with ffsubsync against the "
             "source video (default: on). Tool is located via FFSUBSYNC_PATH / FFSUBSYNC_DIR "
             "/ PATH; if not found, extraction continues without synchronization. "
             "Use --no-sync-subtitles to skip it entirely.",
    )
    parser.add_argument(
        "--max-bitrate-mbps",
        type=float,
        default=12.0,
        help="Bitrate ceiling in Mbps for the copy/remux path (default: 12). Files above it are "
             "re-encoded on the preparation host so the server never transcodes for bandwidth.",
    )
    parser.add_argument(
        "--jobs",
        "-j",
        type=int,
        default=1,
        help="Number of files to process concurrently (default: 1, sequential). Each file is an "
             "independent ffmpeg job; raise this to use more cores on a batch. Remux/copy jobs are "
             "I/O-bound and parallelize well; full re-encodes already use many threads per file, so "
             "values above the physical core count rarely help.",
    )
    parser.add_argument(
        "--animation",
        action="store_true",
        help="Treat every file in this run as animation/cartoon. There is NO filename heuristic: "
             "enable this explicitly when the folder holds cartoons/anime. Applies -tune animation "
             "on the CPU encoder (libx264). It has no effect on --encoder nvenc (measured: NVENC AQ "
             "tuning costs bitrate without improving quality). Omit it for live-action.",
    )
    parser.add_argument(
        "--threads",
        type=int,
        default=0,
        help="Max CPU threads per ffmpeg process (default: 0 = let ffmpeg decide, which usually "
             "means ALL cores). Use this to keep the machine usable while converting: with "
             "--jobs J and --threads T, total CPU use is about J*T threads. Example: on an 8-core "
             "box, '-j 2 --threads 3' leaves headroom. This actually limits CPU; Windows 'low "
             "priority' does not.",
    )
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs must be at least 1")
    if args.max_bitrate_mbps > 0:
        global MAX_DIRECT_PLAY_BITRATE_BPS
        MAX_DIRECT_PLAY_BITRATE_BPS = int(args.max_bitrate_mbps * 1_000_000)
    if not 0 <= args.crf <= 51:
        parser.error("--crf must be between 0 and 51")

    root = Path(args.path).resolve()
    if not root.is_dir():
        parser.error(f"Directory does not exist: {root}")

    output_root = root / "DirectPlay"
    root_log = root / "directplay_optimizer.log"
    write_log(root_log, "=" * 60)
    write_log(root_log, f"Processing start: {root}")
    if args.analyze:
        print("Analyze mode: no file will be converted.")
    elif args.audit:
        print("Audit mode: no file will be converted; only risk conditions will be listed.")
    elif args.full:
        print("Full re-encode mode enabled.")
    else:
        print("Hybrid mode enabled: remux, video copy or re-encode according to the analysis.")
    print("Starting MP4 Direct Play processing (Python)...")
    print(f"Search root folder: {root}")
    if not args.audit:
        print(f"Destination root folder: {output_root}")
    if args.encoder == "nvenc":
        print("Video encoder: nvenc (GPU)")
    if args.animation:
        print("Animation mode: ON (all files treated as cartoon/anime)")
    if args.threads > 0:
        print(f"CPU threads per ffmpeg job: {args.threads} (with -j {args.jobs} ~ {args.threads * args.jobs} total)")

    sync_tool: list[str] | None = None
    if args.sync_subtitles:
        import sync_subtitles as subtitle_sync

        sync_tool = subtitle_sync.find_ffsubsync()
        if sync_tool is None:
            print(
                "WARNING: subtitle synchronization is on by default but ffsubsync was not "
                "found (checked FFSUBSYNC_PATH, FFSUBSYNC_DIR, PATH and the Python module). "
                "Subtitles will be extracted without synchronization. "
                "Install it or pass --no-sync-subtitles to silence this."
            )
        else:
            print(f"Subtitle synchronization enabled via: {' '.join(sync_tool)}")
    print()

    failure_log = root / "directplay_failures.txt"
    legacy_failure_log = root / "directplay_falhas.txt"
    if args.retry_failed:
        if failure_log.exists():
            failure_source = failure_log
        elif legacy_failure_log.exists():
            failure_source = legacy_failure_log
        else:
            parser.error(f"No failure list found: {failure_log}")
        listed = [
            line.strip()
            for line in failure_source.read_text(encoding="utf-8", errors="replace").splitlines()
            if line.strip()
        ]
        existing = [root / entry for entry in listed if (root / entry).is_file()]
        if len(existing) != len(listed):
            print(f"{len(listed) - len(existing)} file(s) from the list no longer exist and will be ignored.")
        sources = existing
        print(f"Reprocessing {len(sources)} file(s) from the failure list.")
    else:
        sources = [
            source
            for source in root.rglob("*")
            if source.is_file()
            and source.suffix.lower() in VIDEO_EXTENSIONS
            and output_root not in source.parents
            and not source.name.lower().endswith((".tmp.mp4", ".tmp.mkv"))
        ]

    if args.audit:
        return audit_library(sources, root, root / "directplay_audit.txt", root_log)

    analysis_results: list[tuple[Path, str]] = []
    decision_counts: dict[str, int] = {}
    outcome_counts: dict[str, int] = {}
    failures: list[Path] = []

    def record_outcome(source: Path, outcome: str) -> None:
        with _PRINT_LOCK:
            outcome_counts[outcome] = outcome_counts.get(outcome, 0) + 1
            if outcome in RETRYABLE_OUTCOMES:
                failures.append(source.relative_to(root))

    def run_one(source: Path) -> None:
        outcome = process_file(
            source,
            root,
            args.crf,
            root_log,
            force_full=args.full,
            analyze_only=args.analyze,
            analysis_results=analysis_results,
            decision_counts=decision_counts,
            overwrite=args.overwrite,
            encoder=args.encoder,
            sync_tool=sync_tool,
            animation=args.animation,
            threads=args.threads,
        )
        record_outcome(source, outcome)

    if args.jobs == 1 or len(sources) <= 1:
        for source in sources:
            run_one(source)
    else:
        print(f"Processing {len(sources)} file(s) with {args.jobs} concurrent job(s).")
        # As mutacoes compartilhadas (analysis_results, decision_counts, outcome_counts,
        # root_log, stdout) sao protegidas por lock; cada ffmpeg roda em subprocess proprio.
        with ThreadPoolExecutor(max_workers=args.jobs) as executor:
            futures = [executor.submit(run_one, source) for source in sources]
            for future in as_completed(futures):
                future.result()

    if args.analyze:
        if len(analysis_results) == 1:
            relative_source, mode = analysis_results[0]
            source = root / relative_source
            print("\nFile analysis:")
            print(f"  file: {source}")
            print(f"  decision: {mode}")
        elif len(analysis_results) > 1:
            print("\nAnalysis summary by directory:")
            grouped: dict[Path, dict[str, int]] = {}
            for relative_source, mode in analysis_results:
                directory = relative_source.parent
                directory_modes = grouped.setdefault(directory, {})
                directory_modes[mode] = directory_modes.get(mode, 0) + 1
            for directory in sorted(grouped):
                label = "." if str(directory) == "." else str(directory)
                print(f"\n[{label}]")
                total = sum(grouped[directory].values())
                print(f"  files: {total}")
                for mode, count in sorted(grouped[directory].items()):
                    print(f"  {mode}: {count}")
        else:
            print("\nNo video found to analyze.")
    if decision_counts:
        write_log(root_log, "Decision summary:")
        for mode, count in sorted(decision_counts.items()):
            write_log(root_log, f"  {mode}: {count}")

    labels = {
        "success": "converted",
        "skipped": "skipped (output already existed)",
        "analyzed": "analyzed",
        "rejected": "rejected in validation",
        "failed": "failed",
    }
    print(f"\nSummary ({len(sources)} file(s)):")
    for outcome in labels:
        count = outcome_counts.get(outcome, 0)
        if count:
            print(f"  {labels[outcome]}: {count}")
    for outcome, count in sorted(outcome_counts.items()):
        if outcome not in labels:
            print(f"  {outcome}: {count}")
    write_log(root_log, "Outcome summary:")
    for outcome, count in sorted(outcome_counts.items()):
        write_log(root_log, f"  {outcome}: {count}")

    if failures:
        print(f"\nFailures ({len(failures)}):")
        for relative_source in failures[:20]:
            print(f"  - {relative_source}")
        if len(failures) > 20:
            print(f"  ... and {len(failures) - 20} more file(s)")
        failure_log.write_text("\n".join(str(path) for path in failures) + "\n", encoding="utf-8")
        print(f"List saved to: {failure_log}")
        print("To retry: --retry-failed")
        write_log(root_log, f"Failures written to {failure_log}")
    elif not args.analyze:
        failure_log.unlink(missing_ok=True)
        legacy_failure_log.unlink(missing_ok=True)

    write_log(root_log, "Processing finished")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())