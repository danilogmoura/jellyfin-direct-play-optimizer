"""Subtitle synchronization with ffsubsync for the Jellyfin library.

Runs ffsubsync against sidecar .srt subtitles so their timestamps match the video
(a timestamped backup of the original is kept next to it). The optimizer calls this
automatically during processing; it can also be run standalone over a library folder.

No fixed paths: the ffsubsync executable is discovered in this order:
  1. FFSUBSYNC_PATH environment variable (full path to the binary);
  2. FFSUBSYNC_DIR environment variable (directory containing ffsubsync.exe / ffs.exe);
  3. ffsubsync or ffs on PATH;
  4. Python module 'python -m ffsubsync' (pip install ffsubsync).
The portable release build works too: download windows-x86_64.zip from
https://github.com/smacke/ffsubsync/releases, unzip anywhere and set FFSUBSYNC_PATH.

Standalone usage:
    python sync_subtitles.py <media-root> --dry-run
    python sync_subtitles.py <media-root> --langs pt,en --workers 2

Exit codes: 0 ok, 1 fatal error, 2 finished with per-file failures (see report).
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path


VIDEO_EXTENSIONS = {".mkv", ".mp4", ".avi", ".mov", ".wmv", ".ts", ".m4v", ".webm"}
SUBTITLE_EXTENSION = ".srt"
# Sidecar pattern: <video basename>.<lang>[.<flag>...].srt (Jellyfin ExternalPathParser).
SIDECAR_SUFFIX_RE = re.compile(r"^\..*\.srt$", re.IGNORECASE)
BACKUP_SUFFIX_RE = re.compile(r"\.synced\.\d{8}_\d{6}(?:\.|$)", re.IGNORECASE)

_print_lock = threading.Lock()


def log(message: str) -> None:
    with _print_lock:
        print(message, flush=True)


def find_ffsubsync() -> list[str] | None:
    """Return the command prefix for ffsubsync, or None if unavailable.

    Environment-driven only — no hardcoded locations: FFSUBSYNC_PATH (exact binary),
    FFSUBSYNC_DIR (folder to search), then PATH, then the installed Python module.
    """
    candidates: list[list[str]] = []
    env_path = os.environ.get("FFSUBSYNC_PATH", "").strip()
    if env_path:
        candidates.append([env_path])
    env_dir = os.environ.get("FFSUBSYNC_DIR", "").strip()
    if env_dir:
        directory = Path(env_dir)
        for name in ("ffsubsync.exe", "ffs.exe", "ffsubsync", "ffs"):
            executable = directory / name
            if executable.is_file():
                candidates.append([str(executable)])
    for name in ("ffsubsync", "ffs"):
        found = shutil.which(name)
        if found:
            candidates.append([found])
    candidates.append([sys.executable, "-m", "ffsubsync"])
    for command in candidates:
        probe = subprocess.run(command + ["--version"], capture_output=True, check=False)
        if probe.returncode == 0:
            return command
    return None


def parse_sidecar_language(name_without_ext: str) -> str | None:
    """Extract the language token from a sidecar stem like 'Movie (2025).pt.default'.

    Scans tokens right-to-left, skipping flags and numeric dedup suffixes; stops at any
    token that looks like part of the file name (digits/spaces) instead of a language.
    """
    parts = [part for part in name_without_ext.split(".") if part]
    for part in reversed(parts):
        lowered = part.lower()
        if lowered in {"forced", "default", "foreign", "sdh", "cc", "hi"}:
            continue
        if re.fullmatch(r"\d+", lowered):  # numeric dedup suffix (.7)
            continue
        if re.fullmatch(r"[a-z]{2,3}(-[a-z]{2})?", lowered):
            three_to_two = {"eng": "en", "por": "pt", "pob": "pt", "ptb": "pt"}
            base = lowered.split("-")[0]
            if base in three_to_two and "-" not in lowered:
                return three_to_two[lowered] if lowered in three_to_two else base
            return lowered
        return None  # title/name fragment — no reliable language token
    return None


def collect_pairs(root: Path, langs: set[str] | None) -> list[tuple[Path, list[Path]]]:
    """Map each video to its sidecar subtitle files under root."""
    pairs: list[tuple[Path, list[Path]]] = []
    for video in sorted(root.rglob("*")):
        if not video.is_file() or video.suffix.lower() not in VIDEO_EXTENSIONS:
            continue
        escaped_stem = video.stem.replace("[", "[[]").replace("*", "[*]").replace("?", "[?]")
        candidates = list(video.parent.glob(escaped_stem + ".*" + SUBTITLE_EXTENSION))
        plain = video.with_suffix(SUBTITLE_EXTENSION)
        if plain.is_file():
            candidates.append(plain)
        sidecars: list[Path] = []
        for candidate in candidates:
            relative = candidate.name[len(video.stem):]
            if not (SIDECAR_SUFFIX_RE.match(relative) or relative.lower() == SUBTITLE_EXTENSION):
                continue
            if BACKUP_SUFFIX_RE.search(candidate.stem):
                continue  # skip our own backups
            language = parse_sidecar_language(candidate.stem[len(video.stem):].strip("."))
            if langs is not None:
                base = (language or "").split("-")[0]
                if base not in langs:
                    continue
            sidecars.append(candidate)
        standardized = [_standardize_sidecar_name(candidate, video.stem) for candidate in sidecars]
        if standardized:
            pairs.append((video, standardized))
    return pairs


def _standardize_sidecar_name(sidecar: Path, video_stem: str) -> Path:
    """Renomeia sidecar no destino do vídeo para o padrão Jellyfin (<base>.<lang>[.<flag>].srt).

    Ex.: filme [x265].pt-BR.srt -> filme [x265].pt.default.srt; .eng/.en-US -> .en.
    Arquivos já conformes, forçados ou de idioma não-PT/EN ficam como estão.
    """
    relative = sidecar.stem[len(video_stem):].strip("._- ").lower()
    tokens = [token for token in re.split(r"[._]", relative) if token]
    forced = any(token in {"forced", "forcada", "forçada", "foreign"} for token in tokens)
    lang_token = next((token for token in reversed(tokens) if re.fullmatch(r"[a-z]{2}(?:-[a-z]{2})?|[a-z]{3}", token) and token not in {"sdh", "cc", "hi", "default"}), None)
    if lang_token is None:
        return sidecar  # sem idioma reconhecível: mantém (bare .srt é tratado como PT pelo parser)
    normalized = {"pt": "pt", "por": "pt", "pob": "pt", "pt-br": "pt", "pt-pt": "pt", "pt_pt": "pt", "portuguese": "pt",
                  "en": "en", "eng": "en", "en-us": "en", "en-gb": "en", "english": "en"}.get(lang_token)
    if normalized is None or forced:
        return sidecar
    suffix = ".pt.default" if normalized == "pt" else f".{normalized}"
    target = sidecar.with_name(f"{video_stem}{suffix}.srt")
    if target != sidecar and not target.exists():
        sidecar.rename(target)
        return target
    return sidecar


TIMING_RE = re.compile(r"(\d{2}:\d{2}:\d{2},\d{3}) --> (\d{2}:\d{2}:\d{2},\d{3})")


def _parse_time(value: str) -> float:
    hours, minutes, rest = value.split(":")
    seconds, millis = rest.split(",")
    return int(hours) * 3600 + int(minutes) * 60 + int(seconds) + int(millis) / 1000.0


def read_timings(path: Path) -> list[tuple[float, float]]:
    text = path.read_text(encoding="utf-8", errors="replace")
    return [(_parse_time(match.group(1)), _parse_time(match.group(2))) for match in TIMING_RE.finditer(text)]


def verify_sync_transform(original: Path, synced: Path) -> tuple[bool, str]:
    """Confere que o sync foi uma transformação pura dos horários.

    Regras: mesma contagem de entradas; cada par (início,fim) deve ser deslocado por um
    offset global OU por uma escala linear (offset+framerate), com resíduo ≤ 50 ms — é o
    que o ffsubsync produz. Divergência estrutural indica sync errado/arquivado corrompido.
    """
    before = read_timings(original)
    after = read_timings(synced)
    if not before or not after:
        return False, "sem timestamps legíveis em um dos arquivos"
    if len(before) != len(after):
        return False, f"contagem de entradas mudou: {len(before)} -> {len(after)}"
    # Ajuste linear início: after = scale*before + offset (mínimos quadrados em 2 pontos extremos).
    starts_b = [pair[0] for pair in before]
    starts_a = [pair[0] for pair in after]
    first_b, last_b = starts_b[0], starts_b[-1]
    first_a, last_a = starts_a[0], starts_a[-1]
    if abs(last_b - first_b) < 1.0:
        scale = 1.0
        offset = first_a - first_b
    else:
        scale = (last_a - first_a) / (last_b - first_b)
        offset = first_a - scale * first_b
    worst = 0.0
    for (b_start, b_end), (a_start, a_end) in zip(zip(starts_b, [p[1] for p in before]), zip(starts_a, [p[1] for p in after])):
        worst = max(worst, abs(a_start - (scale * b_start + offset)), abs(a_end - (scale * b_end + offset)))
    if worst > 0.05:
        return False, f"resíduo máximo {worst*1000:.0f} ms acima de 50 ms — não é transformação pura"
    return True, f"offset {offset:+.3f}s, escala {scale:.5f}, resíduo {worst*1000:.0f}ms"


def sync_one(ffs: list[str], video: Path, subtitle: Path, *, dry_run: bool, extra_args: list[str], keep_backup: bool = False) -> tuple[Path, Path, str, str]:
    label = f"{subtitle.name}"
    if dry_run:
        return video, subtitle, "would-sync", ""
    # ffsubsync infere o formato pela extensão do -o: temporário PRECISA acabar em .srt.
    temp = subtitle.with_name(subtitle.stem + ".ffstmp.srt")
    # ffsubsync CLI: -i <srt> -o <out> <referência-posicional (vídeo)>. Não existe -s.
    command = [*ffs, "-i", str(subtitle), "-o", str(temp), str(video), *extra_args]
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    if result.returncode != 0 or not temp.is_file() or temp.stat().st_size == 0:
        temp.unlink(missing_ok=True)
        detail = (result.stderr or result.stdout or "").strip().splitlines()
        return video, subtitle, "failed", detail[-1] if detail else f"exit {result.returncode}"
    ok, info = verify_sync_transform(subtitle, temp)
    if not ok:
        temp.unlink(missing_ok=True)
        return video, subtitle, "failed", f"sync não é transformação pura: {info}"
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = subtitle.with_name(f"{subtitle.stem}.synced.{stamp}{subtitle.suffix}")
    subtitle.replace(backup)
    temp.replace(subtitle)
    if keep_backup:
        return video, subtitle, "synced", f"{backup.name} ({info})"
    # Verificação de transformação pura aprovada -> mantém apenas a versão sincronizada.
    backup.unlink(missing_ok=True)
    return video, subtitle, "synced", info


def main() -> int:
    parser = argparse.ArgumentParser(description="Synchronize sidecar .srt subtitles with ffsubsync.")
    parser.add_argument("path", help="Root directory of the media library")
    parser.add_argument("--langs", default="", help="Comma-separated language filter (e.g. pt,en). Default: all sidecars.")
    parser.add_argument("--dry-run", action="store_true", help="List what would be synchronized without running ffsubsync")
    parser.add_argument("--workers", type=int, default=1, help="Parallel videos to process (default 1)")
    parser.add_argument("--max-offset-seconds", type=int, default=0, help="Pass --max-offset-seconds N to ffsubsync (0 = tool default 60)")
    parser.add_argument("--no-fix-framerate", action="store_true", help="Assume identical video/subtitle framerates")
    parser.add_argument("--gss", action="store_true", help="Golden-section search for the framerate ratio")
    parser.add_argument("--split-penalty", nargs="?", const="", default=None, metavar="SECONDS", help="Enable piecewise sync for mid-file breaks (optional overlap seconds, ~4-20 typical)")
    parser.add_argument("--keep-backups", action="store_true",
                        help="Keep the pre-sync file as <nome>.synced.<timestamp>.srt (default: delete it when the pure-transform check passes)")
    args = parser.parse_args()

    root = Path(args.path).resolve()
    if not root.is_dir():
        parser.error(f"Directory does not exist: {root}")

    langs: set[str] | None = None
    if args.langs:
        langs = {token.strip().lower() for token in args.langs.split(",") if token.strip()}

    extra: list[str] = []
    if args.max_offset_seconds > 0:
        extra += ["--max-offset-seconds", str(args.max_offset_seconds)]
    if args.no_fix_framerate:
        extra.append("--no-fix-framerate")
    if args.gss:
        extra.append("--gss")
    if args.split_penalty is not None:
        extra.append("--split-penalty")
        if args.split_penalty != "":
            extra.append(args.split_penalty)

    ffs: list[str] | None = None
    if not args.dry_run:
        ffs = find_ffsubsync()
        if ffs is None:
            log("ffsubsync not found. Install it with: pip install ffsubsync")
            log("(it also requires ffmpeg on PATH)")
            return 1
        log(f"Using ffsubsync: {' '.join(ffs)}")

    pairs = collect_pairs(root, langs)
    total_subs = sum(len(sidecars) for _, sidecars in pairs)
    if not pairs:
        log(f"No video with sidecar subtitles found under: {root}")
        return 0
    log(f"Found {len(pairs)} video(s) with {total_subs} sidecar subtitle(s) under {root}")
    if args.dry_run:
        log("Dry-run mode: nothing will be changed.")

    synced = failed = skipped = 0
    failures: list[Path] = []
    report_lines: list[str] = [f"# Subtitle sync report - {dt.datetime.now():%Y-%m-%d %H:%M:%S}", f"Root: {root}", ""]

    def handle(result: tuple[Path, Path, str, str]) -> None:
        nonlocal synced, failed, skipped
        video, subtitle, status, detail = result
        line = f"[{status}] {subtitle}"
        if detail:
            line += f"  ({detail})"
        log(line)
        report_lines.append(line)
        if status == "synced":
            synced += 1
        elif status == "failed":
            failed += 1
            failures.append(subtitle)
        else:
            skipped += 1

    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = []
        for video, sidecars in pairs:
            for subtitle in sidecars:
                assert ffs is not None or args.dry_run
                futures.append(pool.submit(sync_one, ffs or [], video, subtitle, dry_run=args.dry_run, extra_args=extra, keep_backup=args.keep_backups))
        for future in concurrent.futures.as_completed(futures):
            handle(future.result())

    report_path = root / "subtitle_sync_report.txt"
    report_lines += ["", f"synced: {synced}  failed: {failed}  listed(dry-run): {skipped}"]
    report_path.write_text("\n".join(report_lines) + "\n", encoding="utf-8")
    log(f"\nReport written to: {report_path}")
    if failures:
        log("Failed subtitles (re-run after fixing, originals are untouched):")
        for path in failures[:20]:
            log(f"  - {path}")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
