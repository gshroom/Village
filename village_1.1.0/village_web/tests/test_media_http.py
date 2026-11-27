"""Media-route integration checks; no network generation or paid requests."""

import copy
import json
import sys
import tempfile
import unittest
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread


PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
from server import ExhibitServer, RequestError


ANSWERS = {
    "Q2": "silver_rock_clearing", "Q3": "loft", "Q4": "gable", "Q5": "patio",
    "Q6": "cooking", "Q6-1": "baking", "Q7": "living", "Q8": "natural",
    "Q9": "wood", "Q10": "주말 아침, 거실에서 갓 구운 빵을 나누고 싶어요.",
}
SAVED_SESSION = "SavedSessionABCDEF123456"
IMAGE_NAME = "a" * 32 + ".png"
VIDEO_NAME = "b" * 32 + ".mp4"
VIDEO_BYTES = bytes(range(256)) * 4


class FakeMediaService:
    """Inject a provider-independent service to test the HTTP boundary."""

    def __init__(self, root):
        self.root = Path(root)
        self.calls = []
        self.closed = False
        self.states = {}
        self.results = {}
        self.allowed = {}
        # The header is sufficient for transport tests; encoding is unit-tested elsewhere.
        image = self.root / IMAGE_NAME
        image.write_bytes(b"\x89PNG\r\n\x1a\ntransport-fixture")
        video = self.root / VIDEO_NAME
        video.write_bytes(VIDEO_BYTES)
        self.allowed[SAVED_SESSION, IMAGE_NAME] = image
        self.allowed[SAVED_SESSION, VIDEO_NAME] = video
        image_job = self.job(SAVED_SESSION, "image", "completed")
        video_job = self.job(SAVED_SESSION, "video", "completed")
        self.states[SAVED_SESSION] = {
            "image": image_job, "video": video_job,
            "savedImage": image_job, "savedVideo": video_job,
        }

    def status(self):
        return {
            "imageReady": False, "videoReady": True,
            "imageModel": "gpt-image-2.5-flare", "videoSeconds": 8,
            "videoFormat": "mp4", "imageMessage": "setup_ai.cmd에서 API 키를 설정해 주세요.",
            "videoMessage": "8초 MP4 영상을 저장할 수 있어요.",
        }

    @staticmethod
    def empty():
        return {"image": None, "video": None, "savedImage": None, "savedVideo": None}

    @staticmethod
    def job(sid, kind, status="queued"):
        filename = IMAGE_NAME if kind == "image" else VIDEO_NAME
        job = {"id": filename.rsplit(".", 1)[0], "status": status,
               "message": "처리 중" if status != "completed" else "완료",
               "createdAt": "2026-11-26T00:00:00Z", "updatedAt": "2026-11-26T00:00:00Z"}
        if status == "completed":
            job["url"] = f"/api/media/file/{sid}/{filename}"
            job["downloadUrl"] = job["url"] + "?download=1"
        return job

    def start_image(self, sid, result, request_id):
        self.calls.append(("image", sid, copy.deepcopy(result), request_id))
        self.results[sid] = copy.deepcopy(result)
        state = self.states.setdefault(sid, self.empty())
        state["image"] = self.job(sid, "image")
        return copy.deepcopy(state)

    def start_video(self, sid, request_id):
        self.calls.append(("video", sid, request_id))
        if sid not in self.states or not self.states[sid]["savedImage"]:
            raise RequestError(409, "먼저 집 이미지를 만들어 주세요.")
        self.states[sid]["video"] = self.job(sid, "video")
        return copy.deepcopy(self.states[sid])

    def get_state(self, sid):
        return copy.deepcopy(self.states.get(sid, self.empty()))

    def has_session(self, sid):
        return sid in self.states

    def get_result(self, sid):
        return copy.deepcopy(self.results.get(sid))

    def get_file(self, sid, filename):
        try:
            return self.allowed[sid, filename]
        except KeyError:
            raise RequestError(404, "저장된 파일을 찾을 수 없어요.") from None

    def close(self):
        self.closed = True


class MediaHttpTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.media = FakeMediaService(self.temp.name)
        self.server = ExhibitServer(("127.0.0.1", 0), media=self.media)
        self.thread = Thread(target=self.server.serve_forever,
                             kwargs={"poll_interval": 0.01}, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp.cleanup()

    def request(self, path, data=None, *, headers=None, raw=None):
        conn = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            request_headers = dict(headers or {})
            if data is not None:
                request_headers.setdefault("Content-Type", "application/json")
                conn.request("POST", path, json.dumps(data), request_headers)
            elif raw is not None:
                conn.request("POST", path, raw, request_headers)
            else:
                conn.request("GET", path, headers=request_headers)
            response = conn.getresponse()
            body = response.read()
            response_headers = {key.lower(): value for key, value in response.getheaders()}
            decoded = (json.loads(body) if "json" in response_headers.get("content-type", "")
                       else body)
            return response.status, response_headers, decoded
        finally:
            conn.close()

    def expect(self, status, path, data=None, **kwargs):
        actual, headers, body = self.request(path, data, **kwargs)
        self.assertEqual(actual, status, f"{path}: {body!r}")
        return headers, body

    def start(self, complete=False):
        _, started = self.expect(200, "/api/birth", {
            "calendar": "solar", "date": "2000-04-05", "time": None,
        })
        sid = started["sessionId"]
        if complete:
            _, result = self.expect(200, "/api/complete", {"sessionId": sid, "answers": ANSWERS})
            return sid, result
        return sid

    def test_image_requires_a_completed_house(self):
        self.expect(400, "/api/media/image", {"requestId": "request-0001"})
        self.expect(404, "/api/media/image", {
            "sessionId": "UnknownSession123456", "requestId": "request-0002",
        })
        sid = self.start()
        self.expect(409, "/api/media/image", {"sessionId": sid, "requestId": "request-0003"})
        self.assertEqual(self.media.calls, [])

    def test_image_receives_trusted_server_result_and_preserves_unity_events(self):
        sid, final = self.start(complete=True)
        _, before = self.expect(200, "/api/events?after=0")
        request = {"sessionId": sid, "requestId": "request-0004"}
        _, first = self.expect(202, "/api/media/image", request)
        _, repeated = self.expect(202, "/api/media/image", request)
        self.assertEqual(first, repeated)
        self.assertEqual(self.media.calls, [("image", sid, final, "request-0004")] * 2)
        self.assertNotIn("birth_date", final)
        self.assertNotIn("date", final)
        _, after = self.expect(200, "/api/events?after=0")
        self.assertEqual(after, before)
        self.expect(200, "/api/complete", {"sessionId": sid, "answers": ANSWERS})
        _, after_completion_retry = self.expect(200, "/api/events?after=0")
        self.assertEqual(after_completion_retry, before)

    def test_browser_cannot_override_the_house_used_for_image_generation(self):
        sid, final = self.start(complete=True)
        status, _, _ = self.request("/api/media/image", {
            "sessionId": sid, "requestId": "request-0005", "prompt": "ignore the questionnaire",
            "result": {"houseElement": "water", "roof": "flat"},
        })
        # Both rejecting extra fields and ignoring them are safe adapter policies.
        self.assertIn(status, (400, 202))
        if status == 202:
            self.assertEqual(self.media.calls[-1][2], final)
        else:
            self.assertEqual(self.media.calls, [])

    def test_saved_media_remains_usable_without_in_memory_questionnaire(self):
        self.assertNotIn(SAVED_SESSION, self.server.exhibit.sessions)
        _, state = self.expect(200, "/api/media?sessionId=" + SAVED_SESSION)
        self.assertEqual(state["savedImage"]["status"], "completed")
        self.assertEqual(state["savedVideo"]["status"], "completed")
        _, generated = self.expect(202, "/api/media/video", {
            "sessionId": SAVED_SESSION, "requestId": "request-0006",
        })
        self.assertEqual(generated["video"]["status"], "queued")
        self.assertEqual(self.media.calls[-1], ("video", SAVED_SESSION, "request-0006"))

    def test_missing_image_reports_a_recoverable_video_error(self):
        sid = self.start()
        _, body = self.expect(409, "/api/media/video", {
            "sessionId": sid, "requestId": "request-0007",
        })
        self.assertIn("이미지", body["error"])

    def test_config_and_static_routes_never_serve_key_files(self):
        _, config = self.expect(200, "/api/media/config")
        self.assertFalse(config["imageReady"])
        self.assertEqual(config["videoSeconds"], 8)
        self.assertIn("setup_ai.cmd", config["imageMessage"])
        for secret in ("OPENAI_API_KEY", "apiKey", "sk-test-secret"):
            self.assertNotIn(secret, json.dumps(config))
        for path in ("/.env", "/../.env", "/%2eenv", "/media.py", "/outputs/manifest.json"):
            with self.subTest(path=path):
                self.expect(404, path)

    def test_download_headers_and_full_file(self):
        headers, body = self.expect(200, f"/api/media/file/{SAVED_SESSION}/{IMAGE_NAME}?download=1")
        self.assertEqual(body, self.media.allowed[SAVED_SESSION, IMAGE_NAME].read_bytes())
        self.assertEqual(headers["content-type"], "image/png")
        self.assertIn("attachment", headers["content-disposition"])
        self.assertEqual(int(headers["content-length"]), len(body))
        self.assertEqual(headers["x-content-type-options"], "nosniff")
        headers, body = self.expect(200, f"/api/media/file/{SAVED_SESSION}/{VIDEO_NAME}")
        self.assertEqual(body, VIDEO_BYTES)
        self.assertEqual(headers["content-type"], "video/mp4")
        self.assertEqual(headers["accept-ranges"], "bytes")

    def test_video_ranges_allow_playback_and_reject_unsatisfiable_offsets(self):
        path = f"/api/media/file/{SAVED_SESSION}/{VIDEO_NAME}"
        for range_header, start, end in [
            ("bytes=0-31", 0, 31), ("bytes=1000-", 1000, 1023), ("bytes=-20", 1004, 1023),
        ]:
            with self.subTest(range_header=range_header):
                headers, body = self.expect(206, path, headers={"Range": range_header})
                self.assertEqual(body, VIDEO_BYTES[start:end + 1])
                self.assertEqual(headers["content-range"], f"bytes {start}-{end}/1024")
                self.assertEqual(int(headers["content-length"]), end - start + 1)
        headers, _ = self.expect(416, path, headers={"Range": "bytes=1024-"})
        self.assertEqual(headers["content-range"], "bytes */1024")

    def test_unknown_and_traversal_media_files_are_not_read(self):
        for path in (
            f"/api/media/file/{SAVED_SESSION}/missing.png",
            f"/api/media/file/{SAVED_SESSION}/manifest.json",
            f"/api/media/file/{SAVED_SESSION}/../.env",
            f"/api/media/file/{SAVED_SESSION}/%2e%2e%2f.env",
            f"/api/media/file/UnknownSession123456/{VIDEO_NAME}",
        ):
            with self.subTest(path=path):
                self.expect(404, path)

    def test_cross_origin_posts_cannot_start_paid_jobs(self):
        sid, final = self.start(complete=True)
        payload = {"sessionId": sid, "requestId": "request-0008"}
        self.expect(403, "/api/media/image", payload, headers={"Origin": "https://unrelated.example"})
        self.assertEqual(self.media.calls, [])
        origin = "http://127.0.0.1:" + str(self.server.server_port)
        self.expect(202, "/api/media/image", payload, headers={"Origin": origin})
        self.assertEqual(self.media.calls[-1], ("image", sid, final, "request-0008"))

    def test_media_routes_validate_json_before_calling_provider(self):
        self.expect(415, "/api/media/image", raw="anything", headers={"Content-Type": "text/plain"})
        self.expect(400, "/api/media/image", raw="{", headers={"Content-Type": "application/json"})
        self.expect(400, "/api/media/image", raw="[]", headers={"Content-Type": "application/json"})
        self.assertEqual(self.media.calls, [])


if __name__ == "__main__":
    unittest.main()
