"""Valida saidas do otimizador e gera relatorio datado (Direct Play + legenda imagem).

Percorre uma arvore DirectPlay/ (gerada pelo jellyfin_direct_play_optimizer.py), faz ffprobe
em cada MP4 e confere o perfil alvo: H.264, yuv420p, level <= 41, audio AAC <= 2 canais,
e NENHUMA legenda embutida (PGS/DVD devem virar sidecar .srt, nunca stream no MP4).
Escreve um relatorio .txt com data/hora na pasta --out.

Uso:
    python scripts/verify_outputs.py PASTA_COM_DirectPlay [--out DIR_RELATORIOS]

Exemplo:
    python scripts/verify_outputs.py E:\\directplay-project\\clips_win

Requer ffprobe no PATH (use o do Windows). Read-only nas midias; so escreve o relatorio.
"""
from __future__ import annotations

import argparse
import subprocess
from datetime import datetime
from pathlib import Path


def probe(out: Path) -> tuple[bool, str]:
    import json
    data = subprocess.run(["ffprobe", "-v", "error",
        "-show_entries", "stream=codec_type,codec_name,profile,pix_fmt,level,channels,sample_rate",
        "-of", "json", str(out)], capture_output=True, text=True)
    try:
        streams = json.loads(data.stdout).get("streams", [])
    except json.JSONDecodeError:
        return False, "ffprobe falhou"
    videos = [s for s in streams if s.get("codec_type") == "video"]
    audios = [s for s in streams if s.get("codec_type") == "audio"]
    subs = [s for s in streams if s.get("codec_type") == "subtitle"]
    v = videos[0] if videos else {}
    a = audios[0] if audios else {}
    codec = str(v.get("codec_name", "")).lower()
    pixfmt = str(v.get("pix_fmt", ""))
    try:
        level = int(v.get("level", 0) or 0)
    except ValueError:
        level = 0
    ach = int(a.get("channels", 0) or 0)
    acodec = str(a.get("codec_name", "")).lower()
    ok = ("h264" in codec) and ("yuv420p" in pixfmt) and (level <= 41) \
         and ("aac" in acodec) and (ach <= 2) and (len(subs) == 0)
    detail = (f"video={codec}/{v.get('profile','?')}/{pixfmt}/L{level} | "
              f"audio={acodec}/{ach}ch/{a.get('sample_rate','?')}Hz | subs_embutidas={len(subs)}")
    return ok, detail


def main() -> int:
    parser = argparse.ArgumentParser(description="Valida saidas Direct Play e gera relatorio datado.")
    parser.add_argument("root", help="Pasta raiz que contem DirectPlay/ (ou a propria DirectPlay/)")
    parser.add_argument("--out", default=None, help="Diretorio dos relatorios (default: root/artifacts)")
    args = parser.parse_args()

    root = Path(args.root)
    dp = root / "DirectPlay" if (root / "DirectPlay").exists() else root
    mp4s = sorted(dp.rglob("*.mp4"))
    if not mp4s:
        print(f"Nenhum MP4 encontrado em {dp}")
        return 1

    out_dir = Path(args.out) if args.out else root / "artifacts"
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    report = out_dir / f"relatorio_validacao_{ts}.txt"

    lines = [
        "=" * 72,
        "VALIDACAO DE SAIDAS - perfil Direct Play",
        f"Gerado: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"Raiz: {dp}",
        "=" * 72, "",
    ]
    passed = 0
    for out in mp4s:
        ok, detail = probe(out)
        passed += ok
        lines.append(f"[{'PASS' if ok else 'CHECK'}] {out.relative_to(dp)}")
        lines.append(f"   {detail}")
        lines.append("")
    lines += ["=" * 72, f"RESULTADO: {passed}/{len(mp4s)} conformes ao perfil alvo.", "=" * 72]
    report.write_text("\n".join(lines), encoding="utf-8")
    print(report)
    print(f"{passed}/{len(mp4s)} conformes")
    return 0 if passed == len(mp4s) else 2


if __name__ == "__main__":
    raise SystemExit(main())
