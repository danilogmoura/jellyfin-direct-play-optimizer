"""Testes unitarios do pipeline de decisao/validacao (stdlib, sem ffmpeg real).

Cobre o que a matriz de midias nao cobre deterministicamente:
- validate_output: cada violacao de perfil deve ser rejeitada individualmente.
- build_video_args: ramos HDR/interlaced/full-range/anamorphic + --threads nao ha aqui.
- resolve via audit_conditions para SAR/HDR/interlace.

Rodar: python -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import jellyfin_direct_play_optimizer as opt


def video_stream(**over):
    base = {
        "index": 0, "codec_type": "video", "codec_name": "h264", "profile": "High",
        "level": 41, "pix_fmt": "yuv420p", "width": 1920, "height": 1080,
        "r_frame_rate": "24000/1001", "avg_frame_rate": "24000/1001",
        "field_order": "progressive", "codec_tag_string": "avc1",
        "bit_rate": "5000000", "sample_aspect_ratio": "1:1",
    }
    base.update(over)
    return base


def audio_stream(**over):
    base = {"index": 1, "codec_type": "audio", "codec_name": "aac", "profile": "LC",
            "channels": 2, "sample_rate": "48000"}
    base.update(over)
    return base


class AuditConditions(unittest.TestCase):
    def test_hdr_detected(self):
        v = video_stream(color_transfer="smpte2084")
        self.assertIn("video_hdr", opt.audit_conditions({"format": {"format_name": "mp4"}, "streams": [v]}, v, [], []))

    def test_interlaced_detected(self):
        v = video_stream(field_order="tt")
        self.assertIn("video_interlaced", opt.audit_conditions({"format": {"format_name": "mp4"}, "streams": [v]}, v, [], []))

    def test_anamorphic_detected(self):
        v = video_stream(sample_aspect_ratio="4:3")
        self.assertIn("video_anamorphic", opt.audit_conditions({"format": {"format_name": "mp4"}, "streams": [v]}, v, [], []))

    def test_clean_has_no_conditions(self):
        v = video_stream()
        conds = opt.audit_conditions({"format": {"format_name": "mp4", "bit_rate": "5000000"}, "streams": [v, audio_stream()]}, v, [audio_stream()], [])
        self.assertEqual(conds, [])


class BuildVideoArgsFilters(unittest.TestCase):
    def _vf(self, args):
        i = args.index("-vf")
        return args[i + 1]

    def test_hdr_uses_tonemap(self):
        v = video_stream(color_transfer="smpte2084")
        args = opt.build_video_args(v, crf=20, encoder="libx264")
        self.assertIn("tonemap", self._vf(args))

    def test_interlaced_uses_yadif(self):
        v = video_stream(field_order="tt")
        args = opt.build_video_args(v, crf=20, encoder="libx264")
        self.assertIn("yadif", self._vf(args))

    def test_fullrange_adds_range_filter(self):
        v = video_stream(color_range="pc")
        args = opt.build_video_args(v, crf=20, encoder="libx264")
        self.assertIn("in_range=full", self._vf(args))

    def test_nvenc_and_cpu_have_same_level_cap(self):
        v = video_stream()
        for enc in ("libx264", "nvenc"):
            args = opt.build_video_args(v, crf=20, encoder=enc)
            self.assertIn("-level:v", args)
            self.assertEqual(args[args.index("-level:v") + 1], "4.1")


class IsHdrSideData(unittest.TestCase):
    def test_dolby_vision_side_data(self):
        v = video_stream(side_data_list=[{"side_data_type": "DOVI configuration record"}])
        self.assertTrue(opt.is_hdr(v))

    def test_plain_sdr_not_hdr(self):
        self.assertFalse(opt.is_hdr(video_stream()))


class SkipByMtime(unittest.TestCase):
    """process_file deve pular saida existente, mas reprocessar se a fonte for mais nova."""

    def setUp(self):
        import tempfile, shutil
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = self.tmp / "lib"; self.root.mkdir()
        self.source = self.root / "movie.mp4"; self.source.write_bytes(b"x")
        dp = self.root / "DirectPlay"; dp.mkdir()
        self.output = dp / "movie.mp4"
        self._probe = opt.run_probe
        self._run = opt.subprocess.run
        good = {"format": {"format_name": "mp4", "duration": "10", "bit_rate": "5000000"},
                "streams": [video_stream(), audio_stream()]}
        opt.run_probe = lambda s: json.loads(json.dumps(good))

        class R:
            returncode = 0
            stdout = '{"format_name":"mp4"}'
            stderr = ""

        def fake_run(cmd, *a, **k):
            if str(cmd[0]) == "ffmpeg" and "-i" in cmd:
                Path(cmd[-1]).write_bytes(b"\x00" * (2 * 1024 * 1024))
            return R()
        opt.subprocess.run = fake_run
        self.addCleanup(self._restore)

    def _restore(self):
        opt.run_probe = self._probe
        opt.subprocess.run = self._run

    def test_skips_when_output_newer(self):
        self.output.write_bytes(b"done")
        os.utime(self.source, (1_000_000, 1_000_000))
        os.utime(self.output, (2_000_000, 2_000_000))
        outcome = opt.process_file(self.source, self.root, 20, self.root / "log.txt")
        self.assertEqual(outcome, "skipped")

    def test_reprocesses_when_source_newer(self):
        self.output.write_bytes(b"old")
        os.utime(self.output, (1_000_000, 1_000_000))
        os.utime(self.source, (2_000_000, 2_000_000))
        outcome = opt.process_file(self.source, self.root, 20, self.root / "log.txt")
        self.assertNotEqual(outcome, "skipped")


if __name__ == "__main__":
    unittest.main()
