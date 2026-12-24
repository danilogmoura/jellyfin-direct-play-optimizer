"""Testes da politica de animacao do optimizer (stdlib unittest).

Decisao do projeto: nao ha heuristica por nome/pasta. Animacao e controlada apenas pela
flag explicita --animation. Cobre: ausencia das funcoes de heuristica, efeito no libx264
(-tune animation) e ausencia de efeito no NVENC (medido como piora).
Rodar:  python -m unittest discover -s tests -v
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import jellyfin_direct_play_optimizer as opt


VIDEO_SDR = {
    "index": 0,
    "codec_name": "hevc",
    "codec_type": "video",
    "profile": "Main",
    "level": 120,
    "pix_fmt": "yuv420p",
    "width": 1920,
    "height": 1080,
    "r_frame_rate": "24000/1001",
    "avg_frame_rate": "24000/1001",
    "field_order": "progressive",
}


class AnimationIsConfigOnly(unittest.TestCase):
    def test_no_filename_heuristic_left(self):
        # A heuristica foi removida de proposito; nada deve re-cria-la.
        self.assertFalse(hasattr(opt, "is_animation"))
        self.assertFalse(hasattr(opt, "resolve_animation"))
        self.assertFalse(hasattr(opt, "ANIMATION_TERMS"))


class BuildVideoArgsAnimation(unittest.TestCase):
    def _join(self, args):
        return " ".join(args)

    def test_cpu_animation_uses_tune_animation(self):
        args = opt.build_video_args(VIDEO_SDR, crf=20, encoder="libx264", animation=True)
        joined = self._join(args)
        self.assertIn("-c:v libx264", joined)
        self.assertIn("-tune animation", joined)

    def test_cpu_default_is_film(self):
        args = opt.build_video_args(VIDEO_SDR, crf=20, encoder="libx264")
        joined = self._join(args)
        self.assertIn("-tune film", joined)
        self.assertNotIn("animation", joined)

    def test_nvenc_animation_does_not_change_encoder_args(self):
        # Medido: AQ de animacao no NVENC gastou +38% bitrate com SSIM menor -> nao se aplica.
        base = self._join(opt.build_video_args(VIDEO_SDR, crf=22, encoder="nvenc", animation=False))
        anim = self._join(opt.build_video_args(VIDEO_SDR, crf=22, encoder="nvenc", animation=True))
        self.assertEqual(base, anim)
        self.assertNotIn("spatial-aq", anim)
        self.assertNotIn("temporal-aq", anim)
        self.assertIn("-c:v h264_nvenc", anim)


if __name__ == "__main__":
    unittest.main()
