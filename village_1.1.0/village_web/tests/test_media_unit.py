"""Paid-request deduplication, result recovery and real local MP4 validation."""
import base64
import io
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
import zlib

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
import media
from media import MediaError, MediaService, build_house_prompt

SID = "test-session-123456789012"
RESULT = json.loads((PROJECT.parent / "unity_samples" / "01_first_visitor.json").read_text())["events"][-1]


def png(width=96, height=64):
    def chunk(kind, payload):
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload) & 0xffffffff)
    # Asymmetric colors make horizontal motion and zoom observable in encoded
    # video frames instead of allowing a static flat-color export to pass.
    rows = bytearray()
    for y in range(height):
        rows.append(0)
        for x in range(width):
            if width // 5 <= x < width // 2 and height // 4 <= y < 3 * height // 4:
                color = (205, 55, 35)
            elif x >= 3 * width // 4:
                color = (45, 75, 185)
            else:
                color = (55 + 65 * x // width, 105 + 45 * y // height, 65)
            rows.extend(color)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


class MediaUnitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.service = MediaService(output_dir=Path(self.tmp.name) / "outputs",
                                    environ={"OPENAI_API_KEY": "sk-test-key-not-real"})

    def tearDown(self):
        self.service.close()
        self.tmp.cleanup()

    def wait(self, kind="image", service=None):
        service = service or self.service
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            state = service.get_state(SID)
            if state[kind] and state[kind]["status"] in {"completed", "failed"}:
                return state
            time.sleep(0.01)
        self.fail("Media job did not settle")

    def make_image(self, request_id="request-first-123"):
        with patch.object(self.service, "_generate_image", return_value=png()):
            self.service.start_image(SID, RESULT, request_id)
            result = self.wait()
        self.assertEqual(result["image"]["status"], "completed")
        return result

    def test_new_request_during_active_job_is_deduplicated_after_completion_and_restart(self):
        started, release = threading.Event(), threading.Event()
        def provider(*args):
            started.set()
            if not release.wait(3):
                raise RuntimeError("test timed out")
            return png()
        with patch.object(self.service, "_generate_image", side_effect=provider) as request:
            first = self.service.start_image(SID, RESULT, "request-first-123")
            self.assertTrue(started.wait(2))
            second = self.service.start_image(SID, RESULT, "request-second-456")
            self.assertEqual(first["image"]["id"], second["image"]["id"])
            release.set()
            completed = self.wait()
            retried = self.service.start_image(SID, RESULT, "request-second-456")
            self.assertEqual(completed, retried)
            self.assertEqual(request.call_count, 1)
        restored = MediaService(self.service.output_dir, environ={})
        try:
            # A network retry must not need credentials or issue a second charge.
            self.assertEqual(restored.start_image(SID, RESULT, "request-second-456"), completed)
            self.assertTrue(restored.get_file(SID, Path(completed["image"]["url"]).name).is_file())
        finally:
            restored.close()

    def test_failed_replacement_keeps_previous_image_and_limits_attempts(self):
        self.service._environ["AI_MAX_IMAGES_PER_SESSION"] = "2"
        first = self.make_image()
        with patch.object(self.service, "_generate_image", side_effect=MediaError(502, "연결 오류")):
            self.service.start_image(SID, RESULT, "request-second-456")
            failed = self.wait()
        self.assertEqual(failed["image"]["status"], "failed")
        self.assertEqual(failed["savedImage"], first["image"])
        self.assertEqual(failed["imageRemaining"], 0)
        with self.assertRaises(MediaError) as error:
            self.service.start_image(SID, RESULT, "request-third-789")
        self.assertEqual(error.exception.status, 429)
        self.assertEqual(self.service.start_image(SID, RESULT, "request-second-456"), failed)

    def test_prompt_uses_selections_without_birth_data_and_public_state_hides_private_data(self):
        untrusted_extra = {**RESULT, "birth_date": "1999-05-17", "api_key": "SECRET"}
        prompt = build_house_prompt(untrusted_extra)
        self.assertIn("복층집", prompt)
        self.assertIn("세모지붕", prompt)
        self.assertIn("반죽하고 빵 굽기", prompt)
        self.assertIn(RESULT["scene_text"], prompt)
        self.assertNotIn("1999-05-17", prompt)
        self.assertNotIn("SECRET", prompt)
        state = self.make_image()
        public = json.dumps(state)
        self.assertNotIn("prompt", public)
        self.assertNotIn("sk-test", public)
        with self.assertRaises(MediaError):
            self.service.get_file(SID, "../media.json")
        with self.assertRaises(MediaError):
            self.service.get_file(SID, "media.json")
        with self.assertRaises(MediaError):
            self.service.get_file("../../private", "image_" + "x" * 24 + ".png")

    def test_interrupted_jobs_fail_on_restart_instead_of_resubmitting(self):
        job_id = "image_" + "a" * 24
        directory = self.service.output_dir / SID
        directory.mkdir(parents=True)
        record = {"version": 1, "sessionId": SID, "jobs": {job_id: {
            "id": job_id, "kind": "image", "status": "running", "createdAt": "2026-01-01T00:00:00Z"}},
            "requests": {"image:request-first-123": job_id}, "latestImage": job_id}
        (directory / "media.json").write_text(json.dumps(record))
        recovered = self.service.get_state(SID)
        self.assertEqual(recovered["image"]["status"], "failed")
        self.assertIn("서버가 종료", recovered["image"]["error"])
        self.assertEqual(self.service.start_image(SID, RESULT, "request-first-123"), recovered)

    def test_settings_reload_and_environment_override(self):
        root = Path(self.tmp.name)
        self.service._environ = {}
        with patch.object(media, "ROOT", root):
            self.assertFalse(self.service.status()["imageReady"])
            (root / ".env").write_text("OPENAI_API_KEY=sk-local-test\nOPENAI_IMAGE_MODEL=gpt-image-2.5-flare\n")
            self.assertTrue(self.service.status()["imageReady"])
            self.service._environ["OPENAI_API_KEY"] = ""
            self.assertFalse(self.service.status()["imageReady"])

    def test_provider_payload_and_error_redaction(self):
        response = io.BytesIO(json.dumps({"data": [{"b64_json": base64.b64encode(png()).decode()}]}).encode())
        with patch.object(media, "build_opener") as opener:
            opener.return_value.open.return_value = response
            result = self.service._generate_image("a house", "sk-PRIVATE-test", "gpt-image-2.5-flare")
            self.assertEqual(result, png())
            request = opener.return_value.open.call_args.args[0]
            payload = json.loads(request.data)
            self.assertEqual((payload["model"], payload["output_format"], payload["n"]),
                             ("gpt-image-2.5-flare", "png", 1))
            self.assertEqual(request.full_url, "https://api.openai.com/v1/images/generations")
        with patch.object(media, "build_opener") as opener:
            opener.return_value.open.side_effect = HTTPError("https://api.openai.com", 401,
                                                             "secret sk-PRIVATE-test", {}, None)
            with self.assertRaises(MediaError) as caught:
                self.service._generate_image("a house", "sk-PRIVATE-test", "gpt-image-2.5-flare")
            self.assertNotIn("PRIVATE", str(caught.exception))
            self.assertIn("키가 올바르지", str(caught.exception))

    def test_old_motion_video_stays_downloadable_but_new_saves_use_current_motion(self):
        image = self.make_image()
        directory = self.service.output_dir / SID
        record_path = directory / "media.json"
        record = json.loads(record_path.read_text(encoding="utf-8"))
        old_id = "video_" + "z" * 24
        old_path = directory / (old_id + ".mp4")
        old_path.write_bytes(b"previous-export-fixture" + bytes(2048))
        old_url = f"/api/media/file/{SID}/{old_path.name}"
        record["jobs"][old_id] = {
            "id": old_id, "kind": "video", "status": "completed",
            "createdAt": "2026-01-01T00:00:00Z", "updatedAt": "2026-01-01T00:00:01Z",
            "message": "이전 영상", "sourceImageId": image["image"]["id"],
            "url": old_url, "downloadUrl": old_url + "?download=1",
            # Older installations did not record a motionVersion.
        }
        record.update(latestVideo=old_id, savedVideo=old_id)
        record["requests"]["video:old-video-request-123"] = old_id
        record_path.write_text(json.dumps(record), encoding="utf-8")
        self.service.close()
        self.service = MediaService(directory.parent, environ={})
        restored = self.service.get_state(SID)
        self.assertIsNone(restored["video"])
        self.assertIsNone(restored["savedVideo"])
        self.assertEqual(self.service.get_file(SID, old_path.name), old_path)

        def render_fixture(source, destination, ffmpeg):
            destination.write_bytes(b"current-export-fixture" + bytes(2048))

        with patch.object(self.service, "_ffmpeg", return_value="fixture-ffmpeg"), \
                patch.object(self.service, "_render_video", side_effect=render_fixture) as renderer:
            # A pending browser request retained across an app upgrade must not
            # become an inert empty state; this is only local video rendering.
            self.service.start_video(SID, "old-video-request-123")
            current = self.wait("video")
            self.assertEqual(current["video"]["status"], "completed")
            self.assertNotEqual(current["video"]["id"], old_id)
            self.assertEqual(current["video"]["motionVersion"], "gentle-loop-v2")
            repeated = self.service.start_video(SID, "current-video-request-456")
            self.assertEqual(repeated["video"]["id"], current["video"]["id"])
            self.assertEqual(renderer.call_count, 1)
        self.assertTrue(old_path.is_file())

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "requires local FFmpeg")
    def test_real_video_has_eight_seconds_h264_and_persists_after_restart(self):
        image = self.make_image()
        self.service.start_video(SID, "video-request-123")
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline:
            state = self.service.get_state(SID)
            if state["video"]["status"] in {"completed", "failed"}:
                break
            time.sleep(.05)
        self.assertEqual(state["video"]["status"], "completed", state)
        self.assertEqual(state["video"]["sourceImageId"], image["image"]["id"])
        video = self.service.get_file(SID, Path(state["video"]["url"]).name)
        inspected = subprocess.run([shutil.which("ffprobe"), "-v", "error", "-show_entries",
                                    "stream=codec_name,width,height,pix_fmt,nb_frames:format=duration",
                                    "-of", "json", str(video)], capture_output=True, check=True, text=True)
        metadata = json.loads(inspected.stdout)
        stream = metadata["streams"][0]
        self.assertEqual((stream["codec_name"], stream["width"], stream["height"], stream["pix_fmt"]),
                         ("h264", 1280, 720, "yuv420p"))
        self.assertAlmostEqual(float(metadata["format"]["duration"]), 8, places=1)
        self.assertEqual(int(stream["nb_frames"]), 240)
        self.assertEqual(state["video"]["motionVersion"], "gentle-loop-v2")

        # Compare the actual decoded result, not filter text or implementation
        # formulas: there must be visible motion and a gentle return to the start.
        decoded = subprocess.run([
            shutil.which("ffmpeg"), "-v", "error", "-i", str(video), "-vf",
            "select='eq(n,0)+eq(n,60)+eq(n,120)+eq(n,180)+eq(n,239)',scale=320:180",
            "-fps_mode", "passthrough", "-pix_fmt", "rgb24", "-f", "rawvideo", "-",
        ], capture_output=True, check=True)
        frame_size = 320 * 180 * 3
        self.assertEqual(len(decoded.stdout), frame_size * 5)
        frames = [decoded.stdout[index * frame_size:(index + 1) * frame_size] for index in range(5)]
        def difference(left, right):
            return sum(abs(a - b) for a, b in zip(left, right)) / frame_size
        mid_motion = difference(frames[0], frames[2])
        loop_gap = difference(frames[0], frames[4])
        self.assertGreater(mid_motion, 1.0, "The exported image did not visibly move/zoom")
        self.assertGreater(difference(frames[1], frames[3]), .5,
                           "Opposite sides of the loop should have a small horizontal drift")
        self.assertLess(loop_gap, mid_motion * .5,
                        "The final frame should return close to the initial composition")
        for frame in frames:
            # The image and its corners stay within the light canvas throughout.
            for pixel in (0, 319, 320 * 179, 320 * 180 - 1):
                actual = frame[pixel * 3:pixel * 3 + 3]
                self.assertLess(sum(abs(a - b) for a, b in zip(actual, (248, 246, 238))), 18)
        restored = MediaService(self.service.output_dir, environ={})
        try:
            self.assertEqual(restored.get_state(SID)["savedVideo"], state["video"])
        finally:
            restored.close()


if __name__ == "__main__":
    unittest.main()
