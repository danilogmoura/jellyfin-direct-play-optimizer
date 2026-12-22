"""Testes do sync_subtitles.py (pareamento vídeo↔sidecar, parser de idioma, CLI ffsubsync)."""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import sync_subtitles as ss


class CollectPairsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def _mk(self, rel: str, content: str = "x") -> Path:
        path = self.tmp / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def test_bracket_names_pair_video_and_sidecars(self):
        # Regressão: colchetes em nomes scene-release ([x265]) quebravam o glob.
        self._mk("Movie (1999) [Bluray-1080p] [x265]/Movie (1999) [Bluray-1080p] [x265].mp4")
        self._mk("Movie (1999) [Bluray-1080p] [x265]/Movie (1999) [Bluray-1080p] [x265].pt.default.srt", "PT")
        self._mk("Movie (1999) [Bluray-1080p] [x265]/Movie (1999) [Bluray-1080p] [x265].en.srt", "EN")
        pairs = ss.collect_pairs(self.tmp, None)
        self.assertEqual(len(pairs), 1)
        video, sidecars = pairs[0]
        self.assertTrue(video.name.endswith(".mp4"))
        self.assertEqual(sorted(s.name for s in sidecars), [
            "Movie (1999) [Bluray-1080p] [x265].en.srt",
            "Movie (1999) [Bluray-1080p] [x265].pt.default.srt",
        ])

    def test_star_question_names_also_safe(self):
        # Colchetes avulsos e chaves literais não devem quebrar o pareamento.
        self._mk("Solo [720p].mp4")
        self._mk("Solo [720p].pt.srt")
        pairs = ss.collect_pairs(self.tmp, {"pt"})
        self.assertEqual([v.name for v, _ in pairs], ["Solo [720p].mp4"])

    def test_lang_filter_applies(self):
        self._mk("Show S01E01.mp4")
        self._mk("Show S01E01.pt.srt")
        self._mk("Show S01E01.ja.forced.srt")
        pairs_pt = ss.collect_pairs(self.tmp, {"pt"})
        self.assertEqual([s.name for _, subs in pairs_pt for s in subs], ["Show S01E01.pt.default.srt"])
        pairs_all = ss.collect_pairs(self.tmp, None)
        self.assertEqual(len([s for _, subs in pairs_all for s in subs]), 2)

    def test_bare_srt_paired(self):
        self._mk("filme.mp4")
        self._mk("filme.srt")
        pairs = ss.collect_pairs(self.tmp, None)
        self.assertEqual([s.name for _, subs in pairs for s in subs], ["filme.srt"])

    def test_own_backups_ignored(self):
        self._mk("movie.mp4")
        self._mk("movie.pt.default.srt")
        self._mk("movie.synced.20260101_000000.pt.srt")
        pairs = ss.collect_pairs(self.tmp, None)
        names = sorted(s.name for _, subs in pairs for s in subs)
        self.assertEqual(names, ["movie.pt.default.srt"])

    def test_sidecar_names_standardized_to_jellyfin_pattern(self):
        # Regressão: .pt-BR no destino deve virar .pt.default (padrão Jellyfin).
        self._mk("Movie [x265].mp4")
        self._mk("Movie [x265].pt-BR.srt", "BR")
        self._mk("Movie [x265].eng.srt", "EN")
        pairs = ss.collect_pairs(self.tmp, {"pt", "en"})
        names = sorted(s.name for _, subs in pairs for s in subs)
        self.assertEqual(names, ["Movie [x265].en.srt", "Movie [x265].pt.default.srt"])
        # o arquivo renomeado existe em disco com o novo nome e conteúdo preservado
        self.assertEqual((self.tmp / "Movie [x265].pt.default.srt").read_text(encoding="utf-8"), "BR")
        self.assertFalse((self.tmp / "Movie [x265].pt-BR.srt").exists())

    def test_video_without_sidecars_not_listed(self):
        self._mk("semlegenda.mp4")
        self.assertEqual(ss.collect_pairs(self.tmp, None), [])


class ParseSidecarLanguageTests(unittest.TestCase):
    def test_flags_and_numbers_skipped(self):
        cases = {
            "Movie (2025).pt.default": "pt",
            "Movie (2025).ja.forced": "ja",
            "film.pt-BR.hi": "pt-br",
            "film.pt.7": "pt",
            "Movie (2025)": None,
            "film.Portuguese Commentary": None,
        }
        for stem, expected in cases.items():
            with self.subTest(stem=stem):
                self.assertEqual(ss.parse_sidecar_language(stem), expected)


class SyncOneCommandTests(unittest.TestCase):
    def test_ffsubsync_reference_is_positional_not_dash_s(self):
        # Regressão: a CLI do ffsubsync usa referência posicional; -s quebra toda sync.
        calls = []

        class FakeCompleted:
            returncode = 0
            stdout = ""
            stderr = ""

        def fake_run(command, **kwargs):
            calls.append(list(command))
            out = Path(command[command.index("-o") + 1])
            # ffsubsync real recusa saída sem extensão .srt (NotImplementedError: format)
            self.assertEqual(out.suffix.lower(), ".srt", "temp output must end in .srt")
            # transformação PURA (offset +2s) — passa na verificação de sync_one
            out.write_text("1\n00:00:03,000 --> 00:00:05,000\nsynced\n", encoding="utf-8")
            return FakeCompleted()

        orig = ss.subprocess.run
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        try:
            ss.subprocess.run = fake_run
            video = tmp / "movie [x265].mp4"
            video.write_bytes(b"x")
            subtitle = tmp / "movie [x265].pt.default.srt"
            subtitle.write_text("1\n00:00:01,000 --> 00:00:03,000\noriginal\n", encoding="utf-8")
            result = ss.sync_one(["ffsubsync"], video, subtitle, dry_run=False, extra_args=[])
            command = calls[0]
            self.assertNotIn("-s", command)
            self.assertEqual(command[-1], str(video))  # referência posicional no fim
            self.assertIn("-i", command)
            self.assertIn("-o", command)
            status = result[2]
            self.assertEqual(status, "synced")
            self.assertEqual(subtitle.read_text(encoding="utf-8"), "1\n00:00:03,000 --> 00:00:05,000\nsynced\n")
        finally:
            ss.subprocess.run = orig

    def test_failure_keeps_original(self):
        class FakeCompleted:
            returncode = 1
            stdout = ""
            stderr = "boom\nalignment failed"

        orig = ss.subprocess.run
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        try:
            ss.subprocess.run = lambda command, **kw: FakeCompleted()
            video = tmp / "m.mp4"
            video.write_bytes(b"x")
            subtitle = tmp / "m.pt.srt"
            subtitle.write_text("keepme", encoding="utf-8")
            _, _, status, detail = ss.sync_one(["ffsubsync"], video, subtitle, dry_run=False, extra_args=[])
            self.assertEqual(status, "failed")
            self.assertEqual(detail, "alignment failed")
            self.assertEqual(subtitle.read_text(encoding="utf-8"), "keepme")
            self.assertFalse(any(tmp.iterdir().__iter__() and p.name.endswith(".ffstmp") for p in tmp.iterdir()))
        finally:
            ss.subprocess.run = orig


    def test_verified_sync_deletes_backup_by_default(self):
        def fake_run(command, **kwargs):
            out = Path(command[command.index("-o") + 1])
            out.write_text("1\n00:00:03,000 --> 00:00:05,000\nsynced\n", encoding="utf-8")
            return type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})()

        orig = ss.subprocess.run
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        try:
            ss.subprocess.run = fake_run
            video = tmp / "m.mp4"
            video.write_bytes(b"x")
            subtitle = tmp / "m.pt.default.srt"
            subtitle.write_text("1\n00:00:01,000 --> 00:00:03,000\noriginal\n", encoding="utf-8")
            _, _, status, _ = ss.sync_one(["ffsubsync"], video, subtitle, dry_run=False, extra_args=[])
            self.assertEqual(status, "synced")
            self.assertFalse(any(p.name.endswith(".srt") and ".synced." in p.name for p in tmp.iterdir()))
            self.assertEqual(subtitle.read_text(encoding="utf-8"), "1\n00:00:03,000 --> 00:00:05,000\nsynced\n")
        finally:
            ss.subprocess.run = orig

    def test_keep_backups_preserves_original(self):
        def fake_run(command, **kwargs):
            out = Path(command[command.index("-o") + 1])
            out.write_text("1\n00:00:03,000 --> 00:00:05,000\nsynced\n", encoding="utf-8")
            return type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})()

        orig = ss.subprocess.run
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        try:
            ss.subprocess.run = fake_run
            video = tmp / "m.mp4"
            video.write_bytes(b"x")
            subtitle = tmp / "m.pt.default.srt"
            subtitle.write_text("1\n00:00:01,000 --> 00:00:03,000\noriginal\n", encoding="utf-8")
            _, _, status, detail = ss.sync_one(["ffsubsync"], video, subtitle, dry_run=False, extra_args=[], keep_backup=True)
            self.assertEqual(status, "synced")
            backups = [p for p in tmp.iterdir() if ".synced." in p.name]
            self.assertEqual(len(backups), 1)
            self.assertIn("original", backups[0].read_text(encoding="utf-8"))
            self.assertIn(detail.split(" (")[0], backups[0].name)
        finally:
            ss.subprocess.run = orig


class VerifySyncTransformTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def _srt(self, name: str, pairs: list[tuple[float, float]]) -> Path:
        lines = []
        for index, (start, end) in enumerate(pairs, start=1):
            def stamp(value: float) -> str:
                millis = round(value * 1000)
                return "%02d:%02d:%02d,%03d" % (millis // 3_600_000, millis // 60_000 % 60, millis // 1000 % 60, millis % 1000)
            lines.append(f"{index}\n{stamp(start)} --> {stamp(end)}\ntexto {index}\n")
        path = self.tmp / name
        path.write_text("\n".join(lines), encoding="utf-8")
        return path

    def test_pure_offset_passes(self):
        base = [(1.0, 3.0), (10.0, 12.0), (60.0, 62.0)]
        shifted = [(s + 0.5, e + 0.5) for s, e in base]
        ok, info = ss.verify_sync_transform(self._srt("a.srt", base), self._srt("b.srt", shifted))
        self.assertTrue(ok, info)
        self.assertIn("+0.500", info)

    def test_linear_scale_passes(self):
        base = [(10.0, 12.0), (100.0, 102.0), (1000.0, 1002.0)]
        scaled = [(s * 1.0417, e * 1.0417) for s, e in base]
        ok, info = ss.verify_sync_transform(self._srt("a.srt", base), self._srt("b.srt", scaled))
        self.assertTrue(ok, info)

    def test_count_change_fails(self):
        base = [(1.0, 3.0), (10.0, 12.0)]
        broken = [(1.0, 3.0)]
        ok, info = ss.verify_sync_transform(self._srt("a.srt", base), self._srt("b.srt", broken))
        self.assertFalse(ok)
        self.assertIn("contagem", info)

    def test_nonlinear_scramble_fails(self):
        base = [(1.0, 3.0), (10.0, 12.0), (60.0, 62.0), (120.0, 122.0)]
        scrambled = [(1.0, 3.0), (30.0, 12.0), (60.0, 62.0), (900.0, 122.0)]
        ok, _ = ss.verify_sync_transform(self._srt("a.srt", base), self._srt("b.srt", scrambled))
        self.assertFalse(ok)


class SyncOneVerificationTests(unittest.TestCase):
    def test_sync_one_rejects_non_pure_transform(self):        # ffsubsync fake que embaralha horários -> sync_one deve falhar e manter original.
        def fake_run(command, **kwargs):
            out = Path(command[command.index("-o") + 1])
            out.write_text(
                "1\n00:00:01,000 --> 00:00:02,000\ntexto 1\n\n"
                "2\n00:09:31,000 --> 00:00:02,000\ntexto 2\n\n"
                "3\n00:01:00,000 --> 00:01:02,000\ntexto 3\n",
                encoding="utf-8",
            )
            return type("R", (), {"returncode": 0, "stdout": "", "stderr": ""})()

        orig = ss.subprocess.run
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        try:
            ss.subprocess.run = fake_run
            video = tmp / "m.mp4"
            video.write_bytes(b"x")
            subtitle = tmp / "m.pt.default.srt"
            subtitle.write_text(
                "1\n00:00:01,000 --> 00:00:03,000\ntexto 1\n\n"
                "2\n00:00:10,000 --> 00:00:12,000\ntexto 2\n\n"
                "3\n00:01:00,000 --> 00:01:02,000\ntexto 3\n",
                encoding="utf-8",
            )
            _, _, status, detail = ss.sync_one(["ffsubsync"], video, subtitle, dry_run=False, extra_args=[])
            self.assertEqual(status, "failed")
            self.assertIn("transformação pura", detail)
            self.assertIn("00:00:10,000", subtitle.read_text(encoding="utf-8"))  # original intacto
        finally:
            ss.subprocess.run = orig


if __name__ == "__main__":
    unittest.main(verbosity=2)
