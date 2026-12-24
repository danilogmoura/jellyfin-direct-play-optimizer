"""Cria clipes curtos (stream-copy) de videos reais para testes rapidos do otimizador.

Em vez de copiar filmes inteiros (GB), corta ~Ns de cada fonte com -ss/-t + `-c copy`,
preservando codec/perfil/legenda originais. Cada clipe representa um caso (AV1, MPEG2,
DTS, FLAC, Opus, PGS isolado, canais exoticos) e codifica em segundos no teste real.

Uso:
    python scripts/make_test_clips.py CASOS.json --dest PASTA [--duration 90]

CASOS.json = lista de objetos: {"label": "...", "src": "/caminho.mkv", "start": 600}
Tambem aceita leitura interativa minima via --demo que gera exemplos conhecidos desta maquina.

Requer ffmpeg no PATH. Read-only nas fontes (so le); escreve apenas na pasta destino.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path


def make_clip(src: str, dst: Path, start: int, duration: int) -> tuple[bool, float, str]:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        return (True, dst.stat().st_size / 1e6, "exists")
    # Stream-copy num ponto arbitrario pode gerar clipes INDECODIFICAVEIS para codecs com
    # forte dependencia de frame (AV1/HEVC): o ffmpeg reporta rc=0 mas nao produz frames de
    # video ("No filtered frames"), e o otimizador rejeita a saida vazia corretamente.
    # Para esses codecs, re-encodamos o video do clipe (rapido, curto) mantendo audio/subs copy.
    risky = _has_risky_video_codec(src)
    if risky:
        cmd = [
            "ffmpeg", "-hide_banner", "-nostdin", "-y", "-v", "error",
            "-ss", str(start), "-t", str(duration), "-i", src,
            "-map", "0", "-c:v", "libaom-av1" if risky == "av1" else "libx265",
            "-crf", "20", "-cpu-used", "8", "-c:a", "copy", "-c:s", "copy", str(dst),
        ]
    else:
        cmd = [
            "ffmpeg", "-hide_banner", "-nostdin", "-y", "-v", "error",
            "-ss", str(start), "-t", str(duration), "-i", src,
            "-map", "0", "-c", "copy", str(dst),
        ]
    r = subprocess.run(cmd, capture_output=True, text=True)
    ok = r.returncode == 0 and dst.exists()
    size = dst.stat().st_size / 1e6 if dst.exists() else 0.0
    return (ok, size, "" if ok else r.stderr[-200:])


def _has_risky_video_codec(src: str) -> str | None:
    """Retorna 'av1'/'hevc' se o video do fonte e um codec que nao tolera corte por copy."""
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=codec_name", "-of", "csv=p=0", src],
            capture_output=True, text=True,
        ).stdout.strip().lower()
    except OSError:
        return None
    if out == "av1":
        return "av1"
    if out == "hevc":
        return "hevc"
    return None



# Casos conhecidos nesta maquina (usados por --demo). Os nomes tem caracteres que
# quebram o shell; aqui viram string Python pura, sem expansao de history.
DEMO_CASES = [
    {"label": "av1_opus_dvdsub", "src": "/mnt/f/media/movies/Event Horizon (1997)/Event Horizon (1997) [Bluray-1080p Proper] [AV1].mkv", "start": 600},
    {"label": "mpeg2_ac3", "src": "/mnt/f/media/movies/Thank You for Smoking (2005)/Thank You for Smoking (2005) [Bluray-1080p] [MPEG2].mkv", "start": 300},
    {"label": "dts_pgs", "src": "/mnt/f/media/movies/Palm Springs (2020)/Palm Springs (2020) [Blu" + "ray-1080p] [x264].mkv", "start": 400},
    {"label": "flac_mono", "src": "/mnt/f/media/movies/Videodrome (1983)/Videodrome (1983) [Blu" + "ray-1080p Proper] [x264].mkv", "start": 200},
    {"label": "hevc8_opus", "src": "/mnt/d/Videos/tvshows/Scooby-Doo and Guess Who/Season 01/Scooby-Doo and Guess Who" + "! - S01E20 - Too Many Dummies" + "!" + " WEBRip-1080p.mkv", "start": 100},
    {"label": "pgs_only_reencode", "src": "/mnt/d/Videos/tvshows/The New Scooby-Doo Movies/Season 01/The New Scooby-Doo Movies - S01E09 - The Spooky Fog Bluray-1080p.mkv", "start": 150},
    {"label": "ac3_mono", "src": "/mnt/f/media/movies/My Dinner with Andre (1981)/My Dinner with Andre (1981) [Blu" + "ray-1080p] [x264].mkv", "start": 500},
]


def main() -> int:
    parser = argparse.ArgumentParser(description="Gera clipes de teste via stream-copy.")
    parser.add_argument("cases", nargs="?", help="JSON com lista de {label,src,start}")
    parser.add_argument("--dest", required=True, help="Pasta destino dos clipes")
    parser.add_argument("--duration", type=int, default=90, help="Duracao do clipe em s (default 90)")
    parser.add_argument("--demo", action="store_true", help="Usa os casos conhecidos desta maquina")
    args = parser.parse_args()

    if args.demo:
        cases = DEMO_CASES
    elif args.cases:
        cases = json.loads(Path(args.cases).read_text(encoding="utf-8"))
    else:
        parser.error("informe CASOS.json ou use --demo")
        return 2

    dest = Path(args.dest)
    failures = 0
    for case in cases:
        label = case["label"]
        src = case["src"]
        start = int(case.get("start", 0))
        out = dest / label / f"{label}.mkv"
        ok, size, err = make_clip(src, out, start, args.duration)
        status = "ok" if ok else "ERRO"
        print(f"[{status}] {label}: {size:.1f}MB {err}")
        if not ok:
            failures += 1
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
