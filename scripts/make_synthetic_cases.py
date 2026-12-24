"""Gera midias sinteticas que forcam cada ramo de filtro do otimizador.

Cada arquivo carrega a propriedade que ativa um branch especifico de build_video_args /
audit_conditions, permitindo testar caminhos raros (HDR, interlaced, full-range, anamorfico)
sem depender de ter esses arquivos na biblioteca real:

- hdr:        color_transfer=smpte2084 -> ram o tonemap mobius (is_hdr True)
- interlaced: field_order tt             -> yadif (is_interlaced True)
- fullrange:  color_range pc             -> scale in_range=full:out_range=limited
- anamorphic: sample_aspect_ratio !=1:1  -> audit video_anamorphic

Usa ruido (geq random) p/ as saidas nao colapsarem abaixo do limiar de 1 MiB do otimizador.

Uso:
    python scripts/make_synthetic_cases.py --dest PASTA [--duration 30] [--width 1280] [--height 720]

Requer ffmpeg no PATH (recomendado o do Windows). Read-only; so escreve em --dest.
"""
from __future__ import annotations

import argparse
import subprocess
from pathlib import Path


def run(cmd: list[str]) -> tuple[bool, str]:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-v", "error", "-y", *cmd],
                       capture_output=True, text=True)
    return r.returncode == 0, r.stderr[-200:]


def generate(out_dir: Path, w: int, h: int, dur: int) -> dict[str, bool]:
    out_dir.mkdir(parents=True, exist_ok=True)
    noise_src = f"nullsrc=size={w}x{h}:rate=24:duration={dur},geq=random(1)*255:128:128"
    # Duas entradas: video de ruido + trilha de audio (sine) p/ o caso ser representativo
    # (o otimizador sempre produz saida com audio AAC; sem audio na fonte o perfil fica incompleto).
    base = ["-f", "lavfi", "-i", noise_src, "-f", "lavfi", "-i", f"sine=frequency=440:duration={dur}"]
    results: dict[str, bool] = {}

    results["hdr"], _ = run([*base, "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-pix_fmt", "yuv420p10le",
        "-c:a", "aac", "-ac", "2", "-ar", "48000",
        "-x264-params", "colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc",
        str(out_dir / "hdr.mkv")])
    results["interlaced"], _ = run(
        ["-f", "lavfi", "-i", f"nullsrc=size={w}x{h}:rate=50:duration={dur},geq=random(1)*255:128:128",
         "-f", "lavfi", "-i", f"sine=frequency=440:duration={dur}",
         "-map", "0:v", "-map", "1:a",
         "-vf", "fieldorder=tff", "-c:v", "libx264", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-ac", "2", "-ar", "48000",
         "-field_order", "tt", "-flags", "+ilme", "-g", "1", str(out_dir / "interlaced.mkv")])
    results["fullrange"], _ = run([*base, "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-ac", "2", "-ar", "48000",
        "-color_range", "pc", "-color_primaries", "bt709", "-color_trc", "bt709",
        "-colorspace", "bt709", str(out_dir / "fullrange.mkv")])
    results["anamorphic"], _ = run([*base, "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-ac", "2", "-ar", "48000", "-aspect", "16:9", str(out_dir / "anamorphic.mkv")])
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Gera casos sinteticos de filtro.")
    parser.add_argument("--dest", required=True, help="Pasta destino dos .mkv")
    parser.add_argument("--duration", type=int, default=30)
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=720)
    args = parser.parse_args()

    results = generate(Path(args.dest), args.width, args.height, args.duration)
    for name, ok in results.items():
        print(f"{name}: {'OK' if ok else 'FALHOU'}")
    return 0 if all(results.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
