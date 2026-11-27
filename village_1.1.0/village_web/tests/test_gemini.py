"""Gemini's real wire contract and provider routing, without any paid calls."""
import base64
import io
import json
from pathlib import Path
import struct
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError
import zlib

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))
import media
from media import MediaError, MediaService

SID = "gemini-session-1234567890"
RESULT = json.loads((PROJECT.parent / "unity_samples" / "01_first_visitor.json").read_text())["events"][-1]
KEY = "AIza-fake-PRIVATE-gemini-test-key"


def png():
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 96, 64, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress((b"\0" + b"\x33\x88\x44" * 96) * 64)) + chunk(b"IEND", b""))


def interaction(image=None, mime_type="image/png"):
    return {"status": "completed", "steps": [
        {"type": "thought", "content": [{"type": "text", "text": "private thought"}]},
        {"type": "model_output", "content": [
            {"type": "text", "text": "private provider text"},
            {"type": "image", "mime_type": mime_type,
             "data": base64.b64encode(png() if image is None else image).decode()}]}]}


def jpeg():
    from PIL import Image
    output = io.BytesIO()
    with Image.new("RGB", (96, 64), (51, 136, 68)) as image:
        image.save(output, format="JPEG")
    return output.getvalue()


class GeminiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.root_patch = patch.object(media, "ROOT", self.root)
        self.root_patch.start()
        self.service = MediaService(self.root / "outputs", environ={"GEMINI_API_KEY": KEY})

    def tearDown(self):
        self.service.close()
        self.root_patch.stop()
        self.tmp.cleanup()

    def wait(self):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            state = self.service.get_state(SID)
            if state["image"] and state["image"]["status"] in {"completed", "failed"}:
                return state
            time.sleep(.01)
        self.fail("Image job did not settle")

    def response(self, body):
        return io.BytesIO(json.dumps(body).encode())

    def test_default_inference_and_explicit_provider_preserve_existing_openai(self):
        cases = [
            ({}, "gemini", False, "setup_gemini.cmd", "gemini-nano-banana-2.1"),
            ({"GEMINI_API_KEY": KEY}, "gemini", True, "setup_gemini.cmd", "gemini-nano-banana-2.1"),
            ({"GOOGLE_API_KEY": KEY}, "gemini", True, "setup_gemini.cmd", "gemini-nano-banana-2.1"),
            ({"OPENAI_API_KEY": "sk-test"}, "openai", True, "setup_ai.cmd", "gpt-image-2.5-flare"),
            ({"GEMINI_API_KEY": KEY, "OPENAI_API_KEY": "sk-test"}, "gemini", True,
             "setup_gemini.cmd", "gemini-nano-banana-2.1"),
            ({"AI_IMAGE_PROVIDER": "openai", "GEMINI_API_KEY": KEY, "OPENAI_API_KEY": "sk-test"},
             "openai", True, "setup_ai.cmd", "gpt-image-2.5-flare"),
            ({"AI_IMAGE_PROVIDER": "gemini", "OPENAI_API_KEY": "sk-test"}, "gemini", False,
             "setup_gemini.cmd", "gemini-nano-banana-2.1"),
        ]
        for env, provider, ready, command, model in cases:
            with self.subTest(env_keys=tuple(env), provider=provider):
                self.service._environ = env
                status = self.service.status()
                self.assertEqual((status["imageProvider"], status["imageReady"], status["setupCommand"],
                                  status["imageModel"]), (provider, ready, command, model))
                self.assertNotIn(KEY, json.dumps(status))
                if not ready:
                    self.assertIn(command, status["imageMessage"])

    def test_invalid_provider_is_actionable_and_never_falls_back(self):
        self.service._environ = {"AI_IMAGE_PROVIDER": "accidental-PRIVATE-value", "GEMINI_API_KEY": KEY,
                                 "OPENAI_API_KEY": "sk-test"}
        status = self.service.status()
        self.assertFalse(status["imageReady"])
        self.assertEqual(status["imageProvider"], "")
        self.assertIn("AI_IMAGE_PROVIDER", status["imageMessage"])
        self.assertNotIn("PRIVATE", json.dumps(status))
        with patch.object(self.service, "_generate_image") as openai, \
                patch.object(self.service, "_generate_gemini_image") as gemini:
            with self.assertRaises(MediaError) as caught:
                self.service.start_image(SID, RESULT, "invalid-config-request")
            self.assertEqual(caught.exception.status, 400)
            openai.assert_not_called()
            gemini.assert_not_called()

    def test_gemini_settings_reload_alias_and_explicit_empty_override(self):
        self.service._environ = {}
        (self.root / ".env").write_text("AI_IMAGE_PROVIDER=gemini\nGOOGLE_API_KEY=" + KEY +
                                        "\nGEMINI_IMAGE_MODEL=gemini-3.1-flash-image\n", encoding="utf-8")
        self.assertEqual(self.service._settings(), ("gemini", KEY, "gemini-3.1-flash-image"))
        self.service._environ["GEMINI_API_KEY"] = ""
        self.assertFalse(self.service.status()["imageReady"])
        for bad_key in ("YOUR_API_KEY", "your_gemini_key", "bad key\nvalue"):
            self.service._environ["GEMINI_API_KEY"] = bad_key
            self.assertFalse(self.service.status()["imageReady"])

    def test_current_interactions_request_and_steps_response(self):
        with patch.object(media, "build_opener") as opener:
            opener.return_value.open.return_value = self.response(interaction())
            generated = self.service._generate_gemini_image("우리 집", KEY, media.DEFAULT_GEMINI_MODEL)
            self.assertEqual(generated, png())
            request = opener.return_value.open.call_args.args[0]
            self.assertEqual(request.full_url, "https://generativelanguage.googleapis.com/v1beta/interactions")
            self.assertEqual(request.method, "POST")
            self.assertEqual(request.get_header("X-goog-api-key"), KEY)
            self.assertEqual(request.get_header("Api-revision"), "2026-05-20")
            self.assertIsNone(request.get_header("Authorization"))
            self.assertEqual(json.loads(request.data), {
                "model": "gemini-nano-banana-2.1", "input": [{"type": "text", "text": "우리 집"}],
                "response_format": {"type": "image", "mime_type": "image/jpeg", "delivery": "inline",
                                    "aspect_ratio": "3:2", "image_size": "1K"}})
            self.assertEqual(opener.return_value.open.call_args.kwargs["timeout"], 180)
            self.assertIsInstance(opener.call_args.args[0], media._NoRedirects)
            self.assertIsNone(opener.call_args.args[0].redirect_request(request, None, 302, "", {},
                                                                       "https://untrusted.example/"))

    def test_jpeg_response_becomes_actual_valid_png(self):
        from PIL import Image
        with patch.object(media, "build_opener") as opener:
            opener.return_value.open.return_value = self.response(interaction(jpeg(), "image/jpeg"))
            result = self.service._generate_gemini_image("a house", KEY, media.DEFAULT_GEMINI_MODEL)
        self.assertTrue(result.startswith(b"\x89PNG\r\n\x1a\n"))
        with Image.open(io.BytesIO(result)) as image:
            image.load()
            self.assertEqual((image.format, image.size, image.mode), ("PNG", (96, 64), "RGB"))
            self.assertTrue(all(abs(a - b) < 3 for a, b in zip(image.getpixel((0, 0)), (51, 136, 68))))

    def test_missing_pillow_is_actionable_and_png_path_still_works(self):
        data = jpeg()
        with patch.dict(sys.modules, {"PIL": None}):
            self.assertEqual(self.service._normalize_gemini_image(png(), "image/png"), png())
            with self.assertRaises(MediaError) as caught:
                self.service._normalize_gemini_image(data, "image/jpeg")
            self.assertEqual(caught.exception.status, 503)
            self.assertIn("setup_gemini.cmd", str(caught.exception))
            with patch.object(media, "build_opener") as opener:
                with self.assertRaises(MediaError):
                    self.service._generate_gemini_image("a house", KEY, media.DEFAULT_GEMINI_MODEL)
                opener.assert_not_called()

    def test_jpeg_dimensions_are_checked_before_decoding_pixels(self):
        from PIL import Image
        with patch.object(Image, "open") as opener:
            source = opener.return_value.__enter__.return_value
            source.format = "JPEG"
            source.size = (8193, 64)
            with self.assertRaises(MediaError) as caught:
                self.service._normalize_gemini_image(b"bounded jpeg input", "image/jpeg")
            self.assertIn("다른 크기", str(caught.exception))
            source.convert.assert_not_called()

    def test_image_byte_limit_and_jpeg_mime_mismatch_are_rejected(self):
        with patch.object(media, "MAX_IMAGE_BYTES", 100):
            with self.assertRaises(MediaError) as caught:
                self.service._normalize_gemini_image(b"x" * 101, "image/jpeg")
            self.assertIn("너무 커요", str(caught.exception))
        with self.assertRaises(MediaError) as caught:
            self.service._normalize_gemini_image(png(), "image/jpeg")
        self.assertIn("형식과 파일 내용이 달라요", str(caught.exception))

    def test_provider_and_credentials_are_captured_before_worker_starts(self):
        # Fill worker slots so .env changes happen after enqueue, before any paid request.
        self.service._workers.acquire()
        self.service._workers.acquire()
        released = False
        try:
            with patch.object(self.service, "_generate_gemini_image", return_value=png()) as gemini, \
                    patch.object(self.service, "_generate_image", return_value=png()) as openai:
                started = self.service.start_image(SID, RESULT, "snapshot-request-1234")
                self.service._environ.clear()
                self.service._environ.update({"AI_IMAGE_PROVIDER": "openai", "OPENAI_API_KEY": "sk-new-account",
                                              "GEMINI_API_KEY": "changed-key", "GEMINI_IMAGE_MODEL": "changed-model"})
                self.service._workers.release()
                self.service._workers.release()
                released = True
                completed = self.wait()
                self.assertEqual(completed["image"]["status"], "completed", completed)
                self.assertEqual(gemini.call_count, 1)
                self.assertEqual(gemini.call_args.args[1:], (KEY, "gemini-nano-banana-2.1"))
                openai.assert_not_called()
            path = self.root / "outputs" / SID / "media.json"
            persisted = json.loads(path.read_text(encoding="utf-8"))
            job = persisted["jobs"][started["image"]["id"]]
            self.assertEqual((job["provider"], job["model"]), ("gemini", "gemini-nano-banana-2.1"))
            self.assertNotIn(KEY, path.read_text(encoding="utf-8"))
            self.assertNotIn("prompt", json.dumps(completed))
            self.assertNotIn("provider", json.dumps(completed))
            self.assertNotIn(KEY, json.dumps(completed))
        finally:
            if not released:
                self.service._workers.release()
                self.service._workers.release()

    def test_gemini_failure_does_not_fall_back_to_paid_openai(self):
        self.service._environ["OPENAI_API_KEY"] = "sk-other-account"
        with patch.object(self.service, "_generate_gemini_image", side_effect=MediaError(502, "제미나이 사용 한도")) as gemini, \
                patch.object(self.service, "_generate_image") as openai:
            self.service.start_image(SID, RESULT, "quota-failure-request")
            state = self.wait()
            self.assertEqual(state["image"]["status"], "failed")
            self.assertEqual(gemini.call_count, 1)
            openai.assert_not_called()
            self.assertEqual(self.service.start_image(SID, RESULT, "quota-failure-request"), state)
            self.assertEqual(gemini.call_count, 1)

    def test_http_errors_are_actionable_and_never_echo_provider_body(self):
        for code, reason, expected in [
            (400, "API_KEY_INVALID", "API 키가 올바르지"),
            (400, "API_KEY_EXPIRED", "만료"),
            (400, "INVALID_ARGUMENT", "GEMINI_IMAGE_MODEL"),
            (401, "UNAUTHENTICATED", "setup_gemini.cmd"),
            (403, "PERMISSION_DENIED", "결제"),
            (404, "NOT_FOUND", "GEMINI_IMAGE_MODEL"),
            (429, "RESOURCE_EXHAUSTED", "사용 한도"),
            (500, "INTERNAL", "서비스에서 오류"),
        ]:
            with self.subTest(code=code, reason=reason):
                body = self.response({"error": {"message": "PRIVATE prompt " + KEY,
                                                "details": [{"reason": reason}]}})
                error = HTTPError("https://generativelanguage.googleapis.com/", code, "PRIVATE " + KEY, {}, body)
                with patch.object(media, "build_opener") as opener:
                    opener.return_value.open.side_effect = error
                    with self.assertRaises(MediaError) as caught:
                        self.service._generate_gemini_image("private prompt", KEY, media.DEFAULT_GEMINI_MODEL)
                    self.assertEqual(caught.exception.status, 502)
                    self.assertIn(expected, str(caught.exception))
                    self.assertNotIn("PRIVATE", str(caught.exception))
                    self.assertNotIn(KEY, str(caught.exception))
                    self.assertEqual(opener.return_value.open.call_count, 1)

    def test_invalid_key_message_without_details_is_recognized(self):
        body = self.response({"error": {"message": "API key not valid. PRIVATE " + KEY}})
        error = HTTPError("https://generativelanguage.googleapis.com/", 400, "bad", {}, body)
        self.assertIn("API 키가 올바르지", self.service._gemini_http_error(error))

    def test_interactions_string_error_codes_explain_the_required_recovery(self):
        for status, code, expected in [
            (429, "rate_limit_exceeded", "짧은 시간당"),
            (429, "too_many_requests", "짧은 시간당"),
            (429, "quota_exceeded", "하루 사용 한도"),
            (402, "payment_required", "선불 크레딧"),
            (402, "unknown_future_code", "선불 크레딧"),
            (400, "failed_precondition", "결제 또는 계정 조건"),
        ]:
            with self.subTest(status=status, code=code), patch.object(media, "build_opener") as opener:
                body = self.response({"error": {"code": code, "message": "PRIVATE prompt " + KEY}})
                opener.return_value.open.side_effect = HTTPError("https://generativelanguage.googleapis.com/", status, "secret", {}, body)
                with self.assertRaises(MediaError) as caught:
                    self.service._generate_gemini_image("private prompt", KEY, media.DEFAULT_GEMINI_MODEL)
                self.assertEqual(caught.exception.status, 502)
                self.assertIn(expected, str(caught.exception))
                self.assertNotIn("PRIVATE", str(caught.exception))
                self.assertNotIn(KEY, str(caught.exception))
                self.assertEqual(opener.return_value.open.call_count, 1)

    def test_legacy_zero_quota_is_explicit_and_takes_precedence_over_waiting(self):
        for violation, zero_expected in [
            ({"quotaValue": 0}, True),
            ({"quotaValue": "0"}, True),
            ({}, False),
            ({"quotaValue": 5}, False),
            ({"quotaValue": "5"}, False),
            ({"quotaValue": False}, False),
            ({"quotaValue": None}, False),
        ]:
            with self.subTest(violation=violation):
                body = self.response({"error": {"message": "PRIVATE " + KEY, "details": [
                    {"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [
                        {"quotaId": "GenerateRequestsPerModelPerMinute", **violation}]},
                    {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "20s"},
                ]}})
                error = HTTPError("https://generativelanguage.googleapis.com/", 429, "secret", {}, body)
                message = self.service._gemini_http_error(error)
                self.assertIn("한도를 0" if zero_expected else "짧은 시간당", message)
                if zero_expected:
                    self.assertNotIn("20초", message)
                self.assertNotIn("PRIVATE", message)
                self.assertNotIn(KEY, message)

    def test_legacy_quota_names_distinguish_daily_and_short_period_limits(self):
        for violations, expected in [
            ([{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}], "하루 사용 한도"),
            ([{"quotaMetric": "generativelanguage.googleapis.com/input_tokens_per_minute"}], "짧은 시간당"),
            ([{"quotaId": "GenerateRequestsPerSecond"}], "짧은 시간당"),
            ([{"quotaId": "RequestsPerMinute"}, {"quotaId": "RequestsPerDay"}], "하루 사용 한도"),
        ]:
            with self.subTest(violations=violations):
                body = self.response({"error": {"details": [
                    {"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": violations}]}})
                error = HTTPError("https://generativelanguage.googleapis.com/", 429, "secret", {}, body)
                self.assertIn(expected, self.service._gemini_http_error(error))

    def test_retry_delay_is_numeric_bounded_and_rounded_up(self):
        for delay, expected_seconds in [
            ("40.152753394s", 41), ("20s", 20), ("0.1s", 1),
            ("0s", None), ("-1s", None), ("999999s", None),
            ("NaNs", None), ("20s PRIVATE " + KEY, None),
            ({"seconds": 20}, None),
        ]:
            with self.subTest(delay=delay):
                body = self.response({"error": {"code": "rate_limit_exceeded", "details": [
                    {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": delay}]}})
                error = HTTPError("https://generativelanguage.googleapis.com/", 429, "secret", {}, body)
                message = self.service._gemini_http_error(error)
                self.assertIn("짧은 시간당", message)
                if expected_seconds is None:
                    self.assertNotIn("최소", message)
                else:
                    self.assertIn(f"최소 {expected_seconds}초", message)
                self.assertNotIn("PRIVATE", message)
                self.assertNotIn(KEY, message)

    def test_legacy_limit_zero_and_spending_cap_have_narrow_message_fallbacks(self):
        for provider_message, expected in [
            ("Quota exceeded for metric: requests, limit: 0, model: PRIVATE", "한도를 0"),
            ("Quota exceeded, limit: 0.0, model: PRIVATE", "한도를 0"),
            ("Quota exceeded, limit: 0.5, model: PRIVATE", "사용 한도 또는 요청 제한"),
            ("Quota exceeded, limit: 10, model: PRIVATE", "사용 한도 또는 요청 제한"),
            ("Your billing account has exceeded its monthly spending cap.", "지출 한도"),
            ("Your project has reached its spend cap.", "지출 한도"),
        ]:
            with self.subTest(provider_message=provider_message):
                body = self.response({"error": {"message": provider_message + " PRIVATE " + KEY}})
                error = HTTPError("https://generativelanguage.googleapis.com/", 429, "secret", {}, body)
                message = self.service._gemini_http_error(error)
                self.assertIn(expected, message)
                self.assertNotIn("PRIVATE", message)
                self.assertNotIn(KEY, message)

    def test_unknown_and_malformed_error_details_remain_generic_and_private(self):
        for payload in [
            {"error": {"code": "unknown_future_code", "message": "PRIVATE " + KEY}},
            {"error": {"code": {"PRIVATE": KEY}, "message": [KEY], "details": {"PRIVATE": KEY}}},
            {"error": {"details": [None, KEY, {"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": None}]}},
            {"error": ["PRIVATE", KEY]}, ["PRIVATE", KEY], None,
        ]:
            with self.subTest(payload_type=type(payload).__name__):
                error = HTTPError("https://generativelanguage.googleapis.com/", 429, "secret", {}, self.response(payload))
                message = self.service._gemini_http_error(error)
                self.assertIn("사용 한도 또는 요청 제한", message)
                self.assertNotIn("PRIVATE", message)
                self.assertNotIn(KEY, message)

    def test_http_error_body_is_read_with_a_limit(self):
        class RecordingBody(io.BytesIO):
            requested = None

            def read(self, n=-1):
                self.requested = n
                return super().read(n)

        body = RecordingBody(b"PRIVATE" * 20000)
        error = HTTPError("https://generativelanguage.googleapis.com/", 403, "secret", {}, body)
        message = self.service._gemini_http_error(error)
        self.assertEqual(body.requested, 65537)
        self.assertNotIn("PRIVATE", message)

    def test_timeouts_are_not_retried_and_do_not_echo_credentials(self):
        for error in (TimeoutError(KEY), URLError("PRIVATE " + KEY)):
            with self.subTest(error_type=type(error).__name__), patch.object(media, "build_opener") as opener:
                opener.return_value.open.side_effect = error
                with self.assertRaises(MediaError) as caught:
                    self.service._generate_gemini_image("private prompt", KEY, media.DEFAULT_GEMINI_MODEL)
                self.assertEqual(caught.exception.status, 504)
                self.assertIn("자동 재시도하지", str(caught.exception))
                self.assertNotIn(KEY, str(caught.exception))
                self.assertEqual(opener.return_value.open.call_count, 1)

    def test_missing_image_failed_interaction_and_malformed_data_fail_safely(self):
        invalid_base64 = interaction()
        invalid_base64["steps"][1]["content"][1]["data"] = "not-base64!PRIVATE"
        for body, expected in [
            ({"status": "completed", "steps": [{"type": "model_output", "content": [
                {"type": "text", "text": "PRIVATE refusal " + KEY}]}]}, "집 이미지가 없어요"),
            ({"status": "failed", "error": {"message": "PRIVATE " + KEY}}, "완료되지"),
            (invalid_base64, "이미지를 읽지 못했어요"),
            (interaction(b"not png PRIVATE " + KEY.encode()), "PNG"),
            (interaction(b"fake jpeg", "image/jpeg"), "JPEG"),
            (interaction(b"fake webp", "image/webp"), "지원하지 않는 이미지 형식"),
            (["PRIVATE", KEY], "이미지를 읽지 못했어요"),
        ]:
            with self.subTest(expected=expected), patch.object(media, "build_opener") as opener:
                opener.return_value.open.return_value = self.response(body)
                with self.assertRaises(MediaError) as caught:
                    self.service._generate_gemini_image("private prompt", KEY, media.DEFAULT_GEMINI_MODEL)
                self.assertIn(expected, str(caught.exception))
                self.assertNotIn("PRIVATE", str(caught.exception))
                self.assertNotIn(KEY, str(caught.exception))

    def test_response_byte_limit_is_enforced_before_json_parsing(self):
        with patch.object(media, "MAX_RESPONSE_BYTES", 512), patch.object(media, "build_opener") as opener:
            opener.return_value.open.return_value = io.BytesIO(b"x" * 1024)
            with self.assertRaises(MediaError) as caught:
                self.service._generate_gemini_image("private prompt", KEY, media.DEFAULT_GEMINI_MODEL)
            self.assertIn("응답이 너무 커요", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
