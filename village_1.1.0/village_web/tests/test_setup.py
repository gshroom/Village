"""Local API setup: provider switching preserves unrelated credentials and settings."""
import contextlib
import importlib.util
import io
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch


PROJECT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("village_local_setup", PROJECT / "setup_ai.py")
setup = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(setup)


def environment_lines(text):
    """Return assignments including duplicates, so stale exported keys cannot hide."""
    entries = []
    for line in text.splitlines():
        name, separator, value = line.partition("=")
        if not separator or name.strip().startswith("#"):
            continue
        name = name.strip()
        if name.startswith("export "):
            name = name[7:].strip()
        entries.append((name, value))
    return entries


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.target = self.root / ".env"
        self.fake_ffmpeg = self.root / "test-ffmpeg"
        self.fake_ffmpeg.write_text("local test fixture", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def run_setup(self, provider, key=None, error=None):
        output = io.StringIO()
        ffmpeg = types.ModuleType("imageio_ffmpeg")
        ffmpeg.get_ffmpeg_exe = lambda: str(self.fake_ffmpeg)
        with patch.object(setup, "ROOT", self.root), \
             patch.object(setup.getpass, "getpass", return_value=key, side_effect=error), \
             patch.object(sys, "argv", ["setup_ai.py", "--provider", provider]), \
             patch.dict(sys.modules, {"imageio_ffmpeg": ffmpeg}), \
             contextlib.redirect_stdout(output):
            result = setup.main()
        return result, output.getvalue()

    def test_gemini_setup_writes_default_image_model_without_printing_key(self):
        key = "AIza-test-placeholder-not-a-real-secret"
        result, output = self.run_setup("gemini", key)
        self.assertEqual(result, 0)
        assignments = dict(environment_lines(self.target.read_text(encoding="utf-8")))
        self.assertEqual(assignments["AI_IMAGE_PROVIDER"], "gemini")
        self.assertEqual(assignments["GEMINI_API_KEY"], key)
        self.assertEqual(assignments["GEMINI_IMAGE_MODEL"], "gemini-nano-banana-2.1")
        self.assertNotIn(key, output)

    def test_gemini_update_preserves_openai_and_custom_model_removes_stale_key(self):
        existing = ("# Keep this deployment configuration\n"
                    "AI_IMAGE_PROVIDER=openai\n"
                    "OPENAI_API_KEY=sk-test-placeholder-keep-me\n"
                    "OPENAI_IMAGE_MODEL=custom-openai-model\n"
                    "GEMINI_IMAGE_MODEL=custom-gemini-model\n"
                    "GEMINI_API_KEY=old-test-key-first\n"
                    "export GEMINI_API_KEY=old-test-key-second\n"
                    "AI_MAX_IMAGES_PER_SESSION=7\n")
        self.target.write_text(existing, encoding="utf-8")
        key = "AIza-new-test-placeholder-not-a-secret"
        result, output = self.run_setup("gemini", key)
        self.assertEqual(result, 0)
        saved = self.target.read_text(encoding="utf-8")
        entries = environment_lines(saved)
        assignments = dict(entries)
        self.assertEqual(assignments["AI_IMAGE_PROVIDER"], "gemini")
        self.assertEqual([value for name, value in entries if name == "GEMINI_API_KEY"], [key])
        self.assertEqual([value for name, value in entries if name == "AI_IMAGE_PROVIDER"], ["gemini"])
        self.assertEqual(assignments["OPENAI_API_KEY"], "sk-test-placeholder-keep-me")
        self.assertEqual(assignments["OPENAI_IMAGE_MODEL"], "custom-openai-model")
        self.assertEqual(assignments["GEMINI_IMAGE_MODEL"], "custom-gemini-model")
        self.assertEqual(assignments["AI_MAX_IMAGES_PER_SESSION"], "7")
        self.assertIn("# Keep this deployment configuration", saved)
        self.assertNotIn(key, output)

    def test_openai_mode_remains_available_and_preserves_gemini(self):
        self.target.write_text("AI_IMAGE_PROVIDER=gemini\n"
                               "GEMINI_API_KEY=AIza-test-placeholder-keep-me\n"
                               "GEMINI_IMAGE_MODEL=custom-gemini-model\n", encoding="utf-8")
        key = "sk-openai-test-placeholder-not-a-secret"
        result, output = self.run_setup("openai", key)
        self.assertEqual(result, 0)
        assignments = dict(environment_lines(self.target.read_text(encoding="utf-8")))
        self.assertEqual(assignments["AI_IMAGE_PROVIDER"], "openai")
        self.assertEqual(assignments["OPENAI_API_KEY"], key)
        self.assertTrue(assignments["OPENAI_IMAGE_MODEL"])
        self.assertEqual(assignments["GEMINI_API_KEY"], "AIza-test-placeholder-keep-me")
        self.assertEqual(assignments["GEMINI_IMAGE_MODEL"], "custom-gemini-model")
        self.assertNotIn(key, output)

    def test_empty_or_cancelled_key_does_not_change_existing_configuration(self):
        original = b"# Existing settings\r\nAI_IMAGE_PROVIDER=openai\r\nOPENAI_API_KEY=sk-existing-test-placeholder\r\n"
        for key, error in [("", None), ("   ", None), (None, EOFError), (None, KeyboardInterrupt)]:
            with self.subTest(key=key, error=error):
                self.target.write_bytes(original)
                result, _ = self.run_setup("gemini", key, error)
                self.assertEqual(result, 0)
                self.assertEqual(self.target.read_bytes(), original)

    def test_invalid_key_does_not_modify_or_expose_existing_configuration(self):
        original = "GEMINI_API_KEY=AIza-existing-test-placeholder\nGEMINI_IMAGE_MODEL=custom-model\n"
        for key in ["short", "AIza-test-invalid white-space", "AIza-test-invalid\nnew-line", "한글은-API키가-아닙니다"]:
            with self.subTest(key=key):
                self.target.write_text(original, encoding="utf-8")
                result, output = self.run_setup("gemini", key)
                self.assertNotEqual(result, 0)
                self.assertEqual(self.target.read_text(encoding="utf-8"), original)
                self.assertNotIn(key, output)
                self.assertNotIn("AIza-existing-test-placeholder", output)


if __name__ == "__main__":
    unittest.main()
