"""Pronunciation aliases and local recording invalidation."""
from types import SimpleNamespace
import unittest
from libraries.audio.arby_recordings import speech_text, recording_path


class PronunciationTests(unittest.TestCase):
    def test_brand_aliases_preserve_other_names(self):
        self.assertEqual(speech_text("Soy Arby, creado por INGE-LEAN y Arbilito Frutal."),
                         "Soy Árbi, creado por injelín y Arbilito Frutal.")
        for brand in ("INGELEAN", "Inge-Lean", "INGE LEAN"):
            self.assertEqual(speech_text(brand), "injelín")

    def test_cache_uses_spoken_text(self):
        config = SimpleNamespace(voice="voice", rate="+0%", pitch="+0Hz", volume="+0%")
        self.assertEqual(recording_path(config, "INGE-LEAN"), recording_path(config, "injelín"))


if __name__ == "__main__":
    unittest.main()
