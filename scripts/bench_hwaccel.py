"""Benchmark decode GPU (-hwaccel cuda / hevc_cuvid) vs CPU no pipeline NVENC.

Responde: vale adicionar hwaccel de decodificacao ao otimizador? Roda cada variante 2x
e compara apenas a AMOSTRA ESTAVEL (a 2a), porque a 1a sofre de warmup de clocks da GPU
(ja nos enganou antes: 4.7% -> 0.1%). So considere sinal se >5-10% consistente nas duas.

Uso:
    python scripts/bench_hwaccel.py VIDEO [--duration 60] [--out-dir C:\\nvenc_bench]

Requer ffmpeg com h264_nvenc no PATH. Nao toca na fonte; escreve so no out-dir.
"""
from __future__ import annotations

import argparse
import subprocess
import time
from pathlib import Path


def encode(src: str, out: str, pre: list[str], duration: str, vf: str) -> tuple[float, bool]:
    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-y", "-v", "error",
           *pre, "-t", duration, "-i", src,
           "-vf", vf,
           "-c:v", "h264_nvenc", "-preset", "p5", "-tune", "hq",
           "-rc", "vbr", "-cq", "22", "-b:v", "0", "-an", "-sn", out]
    t0 = time.perf_counter()
    r = subprocess.run(cmd, capture_output=True, text=True)
    dt = time.perf_counter() - t0
    if r.returncode != 0:
        print("ERRO:", r.stderr[-300:])
    return dt, r.returncode == 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Mede ganho de decode por GPU vs CPU.")
    parser.add_argument("video", help="Arquivo de video para testar (HEVC recomendado)")
    parser.add_argument("--duration", default="60", help="Segundos a codificar (default 60)")
    parser.add_argument("--out-dir", default=r"C:\nvenc_bench", help="Pasta p/ saidas temporarias")
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    vf = "scale=w='min(1920,iw)':h='min(1080,ih)':force_original_aspect_ratio=decrease,format=yuv420p"
    cpu_out = str(out_dir / "bench_cpu.mp4")
    gpu_out = str(out_dir / "bench_gpu.mp4")

    results = {}
    for label, pre in [("CPU", []), ("GPU-cuda", ["-hwaccel", "cuda"])]:
        out = cpu_out if label == "CPU" else gpu_out
        s1, ok1 = encode(args.video, out, pre, args.duration, vf)
        s2, ok2 = encode(args.video, out, pre, args.duration, vf)
        results[label] = (s1, s2, ok1 and ok2)
        print(f"{label:9}: amostra1 {s1:.2f}s | estavel {s2:.2f}s")

    if all(r[2] for r in results.values()):
        cpu = results["CPU"][1]
        gpu = results["GPU-cuda"][1]
        gain = (cpu - gpu) / cpu * 100 if cpu else 0.0
        print(f"\nganho GPU (amostra estavel): {gain:+.1f}%")
        print("limiar: so implementar hwaccel se >5-10% CONSISTENTE (verificar 2a corrida).")
    for f in (cpu_out, gpu_out):
        Path(f).unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
