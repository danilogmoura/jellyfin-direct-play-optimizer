"""Varre pastas de video, classifica cada arquivo pelo caminho que o otimizador escolheria
(remux / copy_audio / reencode) e agrupa por assinatura de formato. Reporta o MENOR arquivo
de cada grupo -> matriz de casos reais para teste.

Reaproveita a logica real do modulo (is_remux_compatible / is_video_copy_compatible),
entao nunca diverge do comportamento do jellyfin_direct_play_optimizer.py.

Uso:
    python scripts/scan_formats.py RAIZ [RAIZ ...] [--ignore CAMINHO ...] [--top N]

Exemplo (biblioteca local, ignorando Downloads):
    python scripts/scan_formats.py D:/Videos F:/media --ignore F:/media/Downloads

Requer ffprobe no PATH. Somente leitura: nao move, renomeia nem converte nada.
"""
from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

# Torna o modulo do otimizador importavel independentemente do diretorio atual.
_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

import jellyfin_direct_play_optimizer as opt  # noqa: E402


def classify(probe: dict[str, Any]) -> tuple[str, tuple]:
    """Retorna (decisao, assinatura) usando os preditores reais do otimizador."""
    video = opt.first_video_stream(probe)
    if video is None:
        return ("no-video", ("no-video",))
    audio = [s for s in probe.get("streams", []) if s.get("codec_type") == "audio"]
    fmt = str(probe.get("format", {}).get("format_name", "")).lower()
    if opt.is_remux_compatible(probe, video, audio):
        decision = "remux"
    elif opt.is_video_copy_compatible(video, probe):
        decision = "copy_audio"
    else:
        decision = "reencode"
    vtag = f"{str(video.get('codec_name', '?')).upper()}/{video.get('profile', '?')}/{video.get('pix_fmt', '?')}"
    ach = max((int(s.get("channels", 0) or 0) for s in audio), default=0)
    acodec = ",".join(sorted({str(s.get("codec_name", "?")).lower() for s in audio})) or "-"
    subs = ",".join(sorted({
        str(s.get("codec_name", "?")).lower()
        for s in probe.get("streams", [])
        if s.get("codec_type") == "subtitle"
    }))
    container = "mp4" if "mp4" in fmt else ("mkv" if "matroska" in fmt else fmt.split(",")[0])
    signature = (decision, vtag, acodec, str(ach), container, subs)
    return (decision, signature)


def main() -> int:
    parser = argparse.ArgumentParser(description="Classifica videos por caso de Direct Play.")
    parser.add_argument("roots", nargs="+", help="Pastas raiz para varrer recursivamente")
    parser.add_argument("--ignore", action="append", default=[],
                        help="Subpastas a ignorar (repetivel). Ex.: --ignore F:/media/Downloads")
    parser.add_argument("--top", type=int, default=0,
                        help="Mostra apenas os N grupos cujo menor arquivo e o mais pequeno (0 = todos)")
    args = parser.parse_args()

    ignore = [Path(p).resolve() for p in args.ignore]
    groups: dict[tuple, list[tuple[int, Path]]] = defaultdict(list)
    total = 0
    for root in (Path(r).resolve() for r in args.roots):
        if not root.exists():
            print(f"[aviso] nao existe: {root}", file=sys.stderr)
            continue
        for path in root.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in opt.VIDEO_EXTENSIONS:
                continue
            if any(str(path).lower().startswith(str(i).lower()) for i in ignore):
                continue
            # Ignora saidas do proprio otimizador (pasta DirectPlay/ gerada por ele),
            # nao qualquer caminho que contenha a palavra.
            if "directplay" in path.parent.name.lower():
                continue
            total += 1
            probe = opt.run_probe(path)
            if probe is None:
                groups[("probe-fail",)].append((path.stat().st_size, path))
                continue
            _, signature = classify(probe)
            groups[signature].append((path.stat().st_size, path))

    order = {"remux": 0, "copy_audio": 1, "reencode": 2, "no-video": 3, "probe-fail": 4}
    rows = []
    for signature, items in groups.items():
        items.sort(key=lambda x: x[0])
        smallest_size, smallest_path = items[0]
        decision = signature[0]
        rows.append((order.get(decision, 9), smallest_size, signature, len(items), smallest_path))
    rows.sort(key=lambda r: (r[0], r[1]))
    if args.top > 0:
        rows = rows[:args.top]

    print(f"\n=== {total} videos analisados; {len(groups)} assinaturas distintas ===\n")
    for _, size, signature, count, path in rows:
        if signature[0] == "probe-fail":
            print(f"[probe-fail] n={count} menor={size/1e6:.1f}MB -> {path}")
            continue
        decision, vtag, acodec, ach, container, subs = signature
        print(f"[{decision:10}] n={count:3} menor={size/1e6:7.1f}MB  "
              f"{container}/v={vtag}/a={acodec}/{ach}ch/subs={subs}")
        print(f"             -> {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
