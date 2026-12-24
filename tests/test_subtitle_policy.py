"""Testes da política de legendas do optimizer (stdlib unittest, sem dependências).

Oráculo determinístico: cobre normalização ISO, prioridade PT, sufixos (.default/.forced),
precedência embed > sidecar, cópia de sidecars e sincronização centralizada no destino.
Rodar:  python -m unittest discover -s tests -v
"""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import jellyfin_direct_play_optimizer as opt


def make_stream(index: int, codec_name: str, language: str = "", title: str = "", forced: bool = False) -> dict:
    tags: dict[str, str] = {}
    if language:
        tags["language"] = language
    if title:
        tags["title"] = title
    return {
        "index": index,
        "codec_name": codec_name,
        "codec_type": "subtitle",
        "tags": tags,
        "disposition": {"forced": 1 if forced else 0, "default": 0},
    }


class Recorder:
    """Substitui subprocess.run registrando os comandos; ffmpeg fake cria o arquivo de saída."""

    def __init__(self) -> None:
        self.commands: list[list[str]] = []

    def __call__(self, command, check=False, **kwargs):
        self.commands.append(list(command))
        if str(command[0]) == "ffmpeg":
            out = Path(command[-1])
            out.write_text("1\n00:00:01,000 --> 00:00:02,000\nfake\n", encoding="utf-8")
        elif str(command[0]).endswith(("ffsubsync", "ffs")) or command[:2] == [sys.executable, "-m"]:
            pass  # sync fake: considera sucesso sem alterar o arquivo
        return type("Result", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    def synced_files(self) -> list[str]:
        names = []
        for command in self.commands:
            if "-i" in command and str(command[0]) != "ffmpeg":
                names.append(Path(command[command.index("-i") + 1]).name)
        return sorted(names)


class NormalizedLanguageTests(unittest.TestCase):
    def test_iso_three_to_two(self):
        cases = {"jpn": "ja", "kor": "ko", "chi": "zh", "zho": "zh", "fre": "fr", "ger": "de", "spa": "es"}
        for code, expected in cases.items():
            with self.subTest(code=code):
                self.assertEqual(opt.normalized_language(make_stream(0, "subrip", code)), expected)

    def test_portuguese_variants_all_map_to_pt(self):
        for code in ("pt", "pt-br", "pt-pt", "pt_pt", "por", "pob", "portuguese"):
            with self.subTest(code=code):
                self.assertEqual(opt.normalized_language(make_stream(0, "subrip", code)), "pt")

    def test_two_letter_and_unknown(self):
        self.assertEqual(opt.normalized_language(make_stream(0, "subrip", "ja")), "ja")
        self.assertEqual(opt.normalized_language(make_stream(0, "subrip", "xxx")), "xxx")
        self.assertEqual(opt.normalized_language(make_stream(0, "subrip", "und")), "und")
        self.assertEqual(opt.normalized_language(make_stream(0, "subrip", "")), "und")


class SubtitleSuffixTests(unittest.TestCase):
    def test_forced_wins_over_default(self):
        stream = make_stream(0, "subrip", "por", forced=True)
        self.assertEqual(opt.subtitle_suffix(stream, mark_default=True), ".pt.forced")

    def test_default_flag_emitted(self):
        stream = make_stream(0, "subrip", "por")
        self.assertEqual(opt.subtitle_suffix(stream, mark_default=True), ".pt.default")

    def test_plain_language(self):
        stream = make_stream(0, "subrip", "jpn", forced=True)
        self.assertEqual(opt.subtitle_suffix(stream), ".ja.forced")


class PortuguesePriorityTests(unittest.TestCase):
    def test_priority_order(self):
        pt_generic = make_stream(1, "subrip", "por")
        pt_br = make_stream(2, "subrip", "pt-br")
        chosen = opt.select_portuguese_stream([pt_generic, pt_br])
        self.assertIs(chosen, pt_br)

    def test_tie_keeps_container_order(self):
        first = make_stream(1, "subrip", "pt-br")
        second = make_stream(2, "subrip", "pt-br")
        self.assertIs(opt.select_portuguese_stream([first, second]), first)


class ExtractSubtitlesTests(unittest.TestCase):
    def setUp(self):
        self._orig_run = opt.subprocess.run
        self.recorder = Recorder()
        opt.subprocess.run = self.recorder
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.source = self.tmp / "movie.mkv"
        self.source.write_bytes(b"x")
        self.dest = self.tmp / "out"
        self.dest.mkdir()

    def tearDown(self):
        opt.subprocess.run = self._orig_run

    def test_full_selection_policy(self):
        streams = [
            make_stream(1, "subrip", "por"),
            make_stream(2, "subrip", "pt-br"),          # vence a PT genérica
            make_stream(3, "ass", "spa"),               # não PT/EN/forced -> fora
            make_stream(4, "subrip", "eng"),
            make_stream(5, "subrip", "jpn", forced=True),
            make_stream(6, "hdmv_pgs_subtitle", "eng"), # imagem -> nunca
        ]
        covered = opt.extract_subtitles(self.source, self.dest, "movie", streams)
        self.assertEqual(covered, {"pt", "en"})
        produced = sorted(p.name for p in self.dest.iterdir())
        self.assertEqual(produced, ["movie.en.srt", "movie.ja.forced.srt", "movie.pt.default.srt"])

    def test_image_track_does_not_cover_language(self):
        streams = [make_stream(1, "hdmv_pgs_subtitle", "por")]
        covered = opt.extract_subtitles(self.source, self.dest, "movie", streams)
        self.assertEqual(covered, set())
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_only_one_english_kept_prefers_non_sdh(self):
        # Duas trilhas EN: 'English' e 'English [SDH]'. Deve sair SO a nao-SDH.
        streams = [
            make_stream(1, "subrip", "eng", title="English [SDH]"),
            make_stream(2, "subrip", "eng", title="English"),
        ]
        opt.extract_subtitles(self.source, self.dest, "movie", streams)
        produced = sorted(p.name for p in self.dest.iterdir())
        self.assertEqual(produced, ["movie.en.srt"])

    def test_forced_still_extracted_beside_main_per_language(self):
        # Uma principal EN + uma forced EN: ambas saem (forced e independente do limite).
        streams = [
            make_stream(1, "subrip", "eng", title="English"),
            make_stream(2, "subrip", "eng", title="Forced", forced=True),
        ]
        opt.extract_subtitles(self.source, self.dest, "movie", streams)
        produced = sorted(p.name for p in self.dest.iterdir())
        self.assertIn("movie.en.srt", produced)
        self.assertTrue(any(".forced." in name for name in produced))


class CopyExternalSubtitlesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.source = self.tmp / "movie.mkv"
        self.source.write_bytes(b"x")
        self.dest = self.tmp / "out"
        self.dest.mkdir()

    def _sidecar(self, name: str, content: str = "x") -> Path:
        path = self.tmp / name
        path.write_text(content, encoding="utf-8")
        return path

    def test_embedded_wins_and_sidecar_stays_in_source(self):
        sidecar = self._sidecar("movie.pt.srt")
        (self.dest / "movie.pt.default.srt").write_text("embedded", encoding="utf-8")
        opt.copy_external_subtitles(self.source, self.dest, "movie", {"pt"})
        self.assertFalse((self.dest / "movie.pt.srt").exists())
        self.assertTrue(sidecar.exists())  # origem intacta

    def test_uncovered_language_is_copied(self):
        sidecar = self._sidecar("movie.en.srt")
        opt.copy_external_subtitles(self.source, self.dest, "movie", {"pt"})
        self.assertTrue((self.dest / "movie.en.srt").is_file())
        self.assertTrue(sidecar.exists())  # copia, nao move

    def test_forced_sidecar_always_copied_even_when_covered(self):
        self._sidecar("movie.pt.forced.srt")
        opt.copy_external_subtitles(self.source, self.dest, "movie", {"pt"})
        self.assertTrue((self.dest / "movie.pt.forced.srt").is_file())

    def test_disallowed_names_ignored(self):
        self._sidecar("movie.otherlang.srt")
        opt.copy_external_subtitles(self.source, self.dest, "movie", set())
        self.assertEqual(list(self.dest.iterdir()), [])

    def test_office_space_scenario_two_pt_sidecars_no_embed(self):
        # Caso real: sem PT embutida (só PGS eng), dois sidecars PT com colchetes no nome.
        self._sidecar("movie [x265].pt-BR.srt", "BR")
        self._sidecar("movie [x265].pt.srt", "PT")
        base = "movie [x265]"
        video = self.tmp / f"{base}.mkv"
        video.write_bytes(b"x")
        opt.copy_external_subtitles(video, self.dest, base, set())
        produced = sorted(p.name for p in self.dest.iterdir())
        self.assertEqual(produced, [f"{base}.pt.default.srt"])  # pt-br vence e é renomeado
        winner = self.dest / f"{base}.pt.default.srt"
        self.assertEqual(winner.read_text(encoding="utf-8"), "BR")  # conteúdo do .pt-BR

    def test_en_sidecar_copied_and_renamed_standard(self):
        self._sidecar("movie.eng.srt")
        opt.copy_external_subtitles(self.source, self.dest, "movie", {"pt"})
        self.assertTrue((self.dest / "movie.en.srt").is_file())

    def test_embedded_en_blocks_en_sidecars_only(self):
        self._sidecar("movie.en.srt")
        self._sidecar("movie.pt.srt")
        opt.copy_external_subtitles(self.source, self.dest, "movie", {"en"})
        self.assertFalse((self.dest / "movie.en.srt").exists())
        self.assertTrue((self.dest / "movie.pt.default.srt").is_file())

    def test_two_en_sidecars_keeps_only_one(self):
        # Paridade com o caminho embutido: dois sidecars EN -> so UM .en.srt no destino.
        self._sidecar("movie.en.srt", "A")
        self._sidecar("movie.en-US.srt", "B")
        opt.copy_external_subtitles(self.source, self.dest, "movie", set())
        produced = sorted(p.name for p in self.dest.iterdir())
        self.assertEqual(produced, ["movie.en.srt"])

    def test_multiple_forced_sidecars_all_copied(self):
        # Forced nao obedece ao limite de 1/idioma: todas as forcadas devem ser copiadas.
        self._sidecar("movie.en.forced.srt", "f1")
        self._sidecar("movie.pt.forced.srt", "f2")
        opt.copy_external_subtitles(self.source, self.dest, "movie", set())
        produced = sorted(p.name for p in self.dest.iterdir())
        self.assertIn("movie.en.forced.srt", produced)
        self.assertIn("movie.pt.forced.srt", produced)


class ParseSidecarNameTests(unittest.TestCase):
    def test_variants(self):
        cases = {
            "movie.srt": ("pt", False),          # sem idioma = PT por convenção
            "movie.pt.srt": ("pt", False),
            "movie.pt-BR.srt": ("pt", False),
            "movie.pob.srt": ("pt", False),
            "movie.eng.srt": ("en", False),
            "movie.en-US.srt": ("en", False),
            "movie.pt.forced.srt": ("pt", True),
            "movie.pt-BR.hi.srt": ("pt", False),  # hi após idioma = SDH, não Hindi
        }
        for name, expected in cases.items():
            with self.subTest(name=name):
                self.assertEqual(opt.parse_sidecar_name(name, "movie"), expected)

    def test_other_languages_rejected(self):
        for name in ("movie.ja.srt", "movie.es.srt", "movie.otherlang.srt"):
            with self.subTest(name=name):
                self.assertIsNone(opt.parse_sidecar_name(name, "movie"))
        # forçada de idioma estrangeiro ainda é aceita como forced (sem idioma útil)
        self.assertEqual(opt.parse_sidecar_name("movie.ja.forced.srt", "movie"), (None, True))

    def test_priority_token(self):
        self.assertEqual(opt.sidecar_priority_token("movie.pt-BR.srt", "movie"), 0)
        self.assertEqual(opt.sidecar_priority_token("movie.pt.srt", "movie"), 4)
        self.assertEqual(opt.sidecar_priority_token("movie.en.srt", "movie"), -1)


class SyncDestinationSubtitlesTests(unittest.TestCase):
    def setUp(self):
        self._orig_run = opt.subprocess.run
        self.recorder = Recorder()
        opt.subprocess.run = self.recorder
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.video = self.tmp / "movie.mkv"
        self.video.write_bytes(b"x")
        self.dest = self.tmp / "out"
        self.dest.mkdir()

    def tearDown(self):
        opt.subprocess.run = self._orig_run

    def test_syncs_every_sidecar_in_destination(self):
        (self.dest / "movie.pt.default.srt").write_text("a", encoding="utf-8")
        (self.dest / "movie.en.srt").write_text("b", encoding="utf-8")
        (self.dest / "movie.synced.20260101_000000.srt").write_text("c", encoding="utf-8")  # ainda casa no glob
        opt.sync_destination_subtitles(self.dest, "movie", self.video, ["ffsubsync"])
        synced = self.recorder.synced_files()
        self.assertIn("movie.pt.default.srt", synced)
        self.assertIn("movie.en.srt", synced)

    def test_no_tool_means_no_commands(self):
        (self.dest / "movie.pt.srt").write_text("a", encoding="utf-8")
        opt.sync_destination_subtitles(self.dest, "movie", self.video, None)
        self.assertEqual(self.recorder.commands, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
