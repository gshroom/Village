"""Gemini image-to-video generation and fixed-layout MP4 compositing.

Only explicit video requests call the paid API. An existing interaction ID or
download checkpoint is reused; POST requests are never automatically repeated.
"""
from __future__ import annotations

import base64
import binascii
import io
import json
import os
import re
import secrets
import struct
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


DEFAULT_VIDEO_MODEL = "gemini-omni-1.2-flash"
API_ROOT = "https://generativelanguage.googleapis.com/v1beta"
VIDEO_SECONDS = 8
VIDEO_FPS = 24
INPUT_WIDTH, INPUT_HEIGHT = 1280, 720
MAX_IMAGE_BYTES = 25 * 1024 * 1024
MAX_VIDEO_BYTES = 64 * 1024 * 1024
MAX_JSON_BYTES = 100 * 1024 * 1024
MAX_IMAGE_PIXELS = 33554432
MAX_WAIT_SECONDS = 15 * 60
POLL_SECONDS = 5
BACKGROUND_COLOR = (244, 233, 215)
EXTERIOR_WIDTH = 0.452
EXTERIOR_HEIGHT = 0.625
TRANSIENT_HTTP = {408, 429, 500, 502, 503, 504}

VIDEO_PROMPT = (
    "Animate the supplied image as the first frame of one quiet, living architectural illustration. "
    "Preserve the exact image placement inside its plain beige padding; keep the padding absolutely static. "
    "The camera is locked on a tripod for the entire shot. Preserve the house, architecture, roof, walls, "
    "windows, perspective, composition, colors, illustration style and lighting without any redesign. "
    "Only animate environmental details already visible inside the picture: a gentle breeze moves leaf "
    "tips and small branches by a very small amount. If autumn foliage is present, let a few existing "
    "leaves drift slowly down. If water is visible, add subtle ripples. If the scene already has snow, "
    "a few light snowflakes may drift slowly. Do not add any of these elements when absent. "
    "Keep all motion restrained, localized and natural. Keep buildings and solid ground still. "
    "No camera pan, zoom, dolly, orbit, handheld shake, whole-picture oscillation, scene change, "
    "cuts, transitions, new objects, people, text, moving borders, melting or geometric distortion. "
    "This is the same illustration gently coming to life, not a new scene. No speech or music."
)


class LivingVideoError(ValueError):
    def __init__(self, status, message, *, remote_terminal=False):
        self.status = status
        self.remote_terminal = bool(remote_terminal)
        super().__init__(message)


@dataclass
class PreparedImage:
    image: object
    png_bytes: bytes
    content_box: tuple
    panel_box: tuple


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _check_cancelled(is_cancelled):
    if is_cancelled is not None and is_cancelled():
        raise LivingVideoError(409, "영상 처리를 멈췄어요. 서버를 다시 연 뒤 같은 영상 저장 요청을 이어갈 수 있어요.")


def _remaining(deadline, is_cancelled=None):
    _check_cancelled(is_cancelled)
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise LivingVideoError(504, "AI 영상 확인 시간이 초과됐어요. 영상 저장을 다시 누르면 기존 요청을 이어서 확인해요.")
    return seconds


def _pause(deadline, is_cancelled=None, seconds=POLL_SECONDS):
    end = min(deadline, time.monotonic() + seconds)
    while time.monotonic() < end:
        remaining = _remaining(deadline, is_cancelled)
        time.sleep(min(0.5, remaining, max(0, end - time.monotonic())))
    _remaining(deadline, is_cancelled)


def _progress(callback, message):
    if callback is not None:
        callback(message)


def _http_error(code):
    messages = {
        400: "Gemini가 영상 요청을 처리하지 못했어요. GEMINI_VIDEO_MODEL 설정과 입력 사진을 확인해 주세요.",
        401: "Gemini API 키를 확인해 주세요. 기존 이미지 생성에 사용하는 키로 영상도 연결해요.",
        402: "Gemini 영상 생성에 사용할 결제 잔액이 부족해요. Google AI Studio 결제를 확인해 주세요.",
        403: "이 API 키로 영상 모델을 사용할 수 없어요. Google AI Studio의 모델 권한과 결제 연결을 확인해 주세요.",
        404: "영상 모델 또는 저장된 영상 요청을 찾지 못했어요. GEMINI_VIDEO_MODEL 설정과 API 연결을 확인해 주세요.",
        429: "Gemini 영상 생성 요청 한도에 도달했어요. 잠시 후 같은 영상 저장 요청을 다시 확인해 주세요.",
    }
    return LivingVideoError(502, messages.get(code, "Gemini 영상 서비스에 연결하지 못했어요. 잠시 후 같은 요청을 다시 확인해 주세요."))


def _request_json(url, api_key, *, body=None, deadline, is_cancelled=None):
    """POST once; retry only read-only GET requests within the shared deadline."""
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or parsed.netloc != "generativelanguage.googleapis.com"
            or not parsed.path.startswith("/v1beta/") or parsed.fragment):
        raise LivingVideoError(502, "영상 요청 주소를 확인하지 못했어요.")
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    method = "GET" if body is None else "POST"
    while True:
        timeout = min(60, _remaining(deadline, is_cancelled))
        request = Request(url, data=data, method=method, headers={
            "x-goog-api-key": api_key, "Content-Type": "application/json",
            "Accept": "application/json", "User-Agent": "VillageExhibit/LivingVideo",
        })
        try:
            with build_opener(_NoRedirects()).open(request, timeout=timeout) as response:
                raw = response.read(MAX_JSON_BYTES + 1)
            if len(raw) > MAX_JSON_BYTES:
                raise LivingVideoError(502, "AI 영상 응답이 너무 커서 읽지 못했어요.")
            result = json.loads(raw)
            if not isinstance(result, dict):
                raise LivingVideoError(502, "AI 영상 응답 형식을 확인하지 못했어요.")
            return result
        except HTTPError as exc:
            code = exc.code
            exc.close()
            if method == "GET" and code in TRANSIENT_HTTP:
                _pause(deadline, is_cancelled)
                continue
            raise _http_error(code) from None
        except (URLError, TimeoutError, ConnectionError, OSError):
            if method == "GET":
                _pause(deadline, is_cancelled)
                continue
            raise LivingVideoError(504, "영상 요청의 접수 여부를 확인하지 못했어요. 비용 중복을 막기 위해 자동으로 다시 생성하지 않았어요. Google AI Studio에서 요청 내역을 확인해 주세요.") from None
        except (json.JSONDecodeError, UnicodeError):
            raise LivingVideoError(502, "AI 영상 응답을 읽지 못했어요. 같은 요청을 다시 확인해 주세요.") from None


def _prepare_source(source_path, board_layout=False):
    try:
        from PIL import Image, ImageOps, UnidentifiedImageError
    except ImportError:
        raise LivingVideoError(503, "영상 준비에 필요한 Pillow 도구가 없어요. setup_gemini.cmd를 실행해 주세요.") from None
    try:
        with Path(source_path).open("rb") as source:
            raw = source.read(MAX_IMAGE_BYTES + 1)
    except OSError:
        raise LivingVideoError(404, "영상으로 만들 집 사진을 읽지 못했어요. 먼저 사진을 저장해 주세요.") from None
    if not raw or len(raw) > MAX_IMAGE_BYTES:
        raise LivingVideoError(400, "집 사진은 25MB 이하의 이미지여야 해요.")
    try:
        with Image.open(io.BytesIO(raw)) as source:
            width, height = source.size
            if (source.format not in {"PNG", "JPEG"} or min(width, height) < 1
                    or max(width, height) > 8192 or width * height > MAX_IMAGE_PIXELS):
                raise LivingVideoError(400, "집 사진의 형식이나 크기를 확인해 주세요.")
            source.load()
            if "A" in source.getbands():
                rgba = source.convert("RGBA")
                base = Image.new("RGB", source.size, BACKGROUND_COLOR)
                base.paste(rgba, mask=rgba.getchannel("A"))
                rgba.close()
            else:
                base = source.convert("RGB")
    except LivingVideoError:
        raise
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError, SyntaxError):
        raise LivingVideoError(400, "집 사진이 손상되었거나 읽을 수 없는 이미지예요.") from None
    panel_box = (0, 0, max(1, round(width * EXTERIOR_WIDTH)), max(1, round(height * EXTERIOR_HEIGHT))) if board_layout else (0, 0, width, height)
    with base.crop(panel_box) as panel:
        contained = ImageOps.contain(panel, (INPUT_WIDTH, INPUT_HEIGHT), method=Image.Resampling.LANCZOS)
    with contained:
        left = (INPUT_WIDTH - contained.width) // 2
        top = (INPUT_HEIGHT - contained.height) // 2
        content_box = (left, top, left + contained.width, top + contained.height)
        with Image.new("RGB", (INPUT_WIDTH, INPUT_HEIGHT), BACKGROUND_COLOR) as canvas:
            canvas.paste(contained, (left, top))
            output = io.BytesIO()
            canvas.save(output, format="PNG")
    return PreparedImage(base, output.getvalue(), content_box, panel_box)


def _interaction_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_.~-]{1,2048}", value):
        raise LivingVideoError(502, "AI 영상 요청 번호를 확인하지 못했어요.")
    return value


def _await_interaction(response, api_key, *, deadline, is_cancelled=None, on_progress=None):
    remote_id = _interaction_id(response.get("id"))
    while True:
        status = response.get("status")
        if status == "completed":
            return response
        if status in {"failed", "cancelled", "incomplete"}:
            raise LivingVideoError(502, "Gemini가 영상 생성을 완료하지 못했어요. 영상 저장을 다시 누르면 새 생성 요청을 시작해요.", remote_terminal=True)
        if status != "in_progress":
            raise LivingVideoError(502, "AI 영상 요청이 예상과 다른 상태예요. Google AI Studio에서 요청 상태를 확인해 주세요.")
        _progress(on_progress, "나뭇잎과 주변 풍경이 움직이는 AI 영상을 만들고 있어요.")
        _pause(deadline, is_cancelled)
        response = _request_json(API_ROOT + "/interactions/" + quote(remote_id, safe=""), api_key,
                                 deadline=deadline, is_cancelled=is_cancelled)


def _video_part(response):
    steps = response.get("steps")
    if isinstance(steps, list):
        for step in reversed(steps):
            if not isinstance(step, dict) or step.get("type") != "model_output":
                continue
            content = step.get("content")
            if isinstance(content, list):
                for part in reversed(content):
                    if isinstance(part, dict) and part.get("type") == "video":
                        return part
    raise LivingVideoError(502, "Gemini 응답에 완성된 영상이 없어요. 영상 저장을 다시 눌러 새로 생성할 수 있어요.", remote_terminal=True)


def _validate_mp4(data):
    if (not isinstance(data, bytes) or not 24 <= len(data) <= MAX_VIDEO_BYTES
            or data[4:8] != b"ftyp" or not 16 <= struct.unpack(">I", data[:4])[0] <= len(data)):
        raise LivingVideoError(502, "생성된 영상을 정상적인 MP4 파일로 읽지 못했어요. 같은 요청을 다시 확인해 주세요.")
    return data


def _file_id(uri):
    if not isinstance(uri, str) or len(uri) > 8192:
        raise LivingVideoError(502, "영상 다운로드 주소를 확인하지 못했어요.")
    try:
        parsed = urlsplit(uri)
        match = re.fullmatch(r"/v1beta/files/([A-Za-z0-9_-]{1,256})(?::download)?", parsed.path)
        valid_query = parse_qs(parsed.query, keep_blank_values=True) in ({}, {"alt": ["media"]})
        valid = (parsed.scheme == "https" and parsed.hostname == "generativelanguage.googleapis.com"
                 and parsed.port in {None, 443} and not parsed.username and not parsed.password
                 and not parsed.fragment and match and valid_query)
    except ValueError:
        valid = False
    if not valid:
        raise LivingVideoError(502, "Gemini의 공식 영상 다운로드 주소가 아니어서 요청을 중단했어요.")
    return match.group(1)


def _allowed_download_url(url):
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ""
        return (parsed.scheme == "https" and parsed.port in {None, 443}
                and not parsed.username and not parsed.password and not parsed.fragment
                and (host in {"generativelanguage.googleapis.com", "storage.googleapis.com"}
                     or host.endswith(".storage.googleapis.com") or host.endswith(".googleusercontent.com")))
    except ValueError:
        return False


def _download_mp4(url, api_key, *, deadline, is_cancelled=None):
    original = url
    redirects = 0
    while True:
        timeout = min(60, _remaining(deadline, is_cancelled))
        if not _allowed_download_url(url):
            raise LivingVideoError(502, "영상 다운로드가 허용되지 않은 주소로 연결되어 중단했어요.")
        headers = {"Accept": "video/mp4", "User-Agent": "VillageExhibit/LivingVideo"}
        if urlsplit(url).hostname == "generativelanguage.googleapis.com":
            headers["x-goog-api-key"] = api_key
        request = Request(url, headers=headers, method="GET")
        try:
            with build_opener(_NoRedirects()).open(request, timeout=timeout) as response:
                data = response.read(MAX_VIDEO_BYTES + 1)
            return _validate_mp4(data)
        except HTTPError as exc:
            code, location = exc.code, exc.headers.get("Location", "") if exc.headers else ""
            exc.close()
            if code in {301, 302, 303, 307, 308} and location and redirects < 4:
                redirected = urljoin(url, location)
                if api_key and api_key in redirected:
                    raise LivingVideoError(502, "영상 다운로드 주소의 인증 정보를 안전하게 처리하지 못했어요.")
                url, redirects = redirected, redirects + 1
                continue
            if code in TRANSIENT_HTTP:
                _pause(deadline, is_cancelled)
                url, redirects = original, 0
                continue
            raise _http_error(code) from None
        except (URLError, TimeoutError, ConnectionError, OSError):
            _pause(deadline, is_cancelled)
            url, redirects = original, 0


def _get_video_bytes(part, api_key, *, deadline, is_cancelled=None):
    if part.get("mime_type") not in {None, "video/mp4"}:
        raise LivingVideoError(502, "Gemini가 지원하지 않는 영상 형식을 반환했어요.")
    encoded = part.get("data")
    if isinstance(encoded, str) and encoded:
        if len(encoded) > 4 * ((MAX_VIDEO_BYTES + 2) // 3):
            raise LivingVideoError(502, "생성된 영상 파일이 너무 커서 저장하지 못했어요.")
        try:
            return _validate_mp4(base64.b64decode(encoded, validate=True))
        except (ValueError, binascii.Error) as exc:
            if isinstance(exc, LivingVideoError):
                raise
            raise LivingVideoError(502, "AI 영상 데이터를 읽지 못했어요. 같은 요청을 다시 확인해 주세요.") from None
    file_id = _file_id(part.get("uri"))
    while True:
        metadata = _request_json(API_ROOT + "/files/" + file_id, api_key, deadline=deadline, is_cancelled=is_cancelled)
        if metadata.get("state") == "ACTIVE":
            return _download_mp4(API_ROOT + "/files/" + file_id + ":download?alt=media", api_key,
                                 deadline=deadline, is_cancelled=is_cancelled)
        if metadata.get("state") == "FAILED":
            raise LivingVideoError(502, "Gemini의 영상 파일 처리가 완료되지 못했어요. 새 영상 생성이 필요해요.", remote_terminal=True)
        if metadata.get("state") not in {"PROCESSING", "STATE_UNSPECIFIED"}:
            raise LivingVideoError(502, "생성된 영상 파일의 상태를 확인하지 못했어요.")
        _pause(deadline, is_cancelled)


def _atomic_bytes(path, data):
    path = Path(path)
    temporary = path.with_name(path.name + "." + secrets.token_hex(4) + ".tmp")
    try:
        with temporary.open("xb") as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        temporary.replace(path)
    except OSError:
        raise LivingVideoError(500, "생성된 영상 파일을 저장하지 못했어요. 저장 공간을 확인한 뒤 같은 요청을 다시 실행해 주세요.") from None
    finally:
        temporary.unlink(missing_ok=True)


def _compose_video(prepared, video_path, dest_path, ffmpeg_path, is_cancelled=None):
    """Animate only the original exterior rectangle; no camera-motion filters."""
    from PIL import Image
    dest_path = Path(dest_path)
    width, height = prepared.image.size
    scale = min(1, 1536 / width, 1536 / height)
    display_w, display_h = max(1, round(width * scale)), max(1, round(height * scale))
    out_w, out_h = display_w + display_w % 2, display_h + display_h % 2
    pl, pt, pr, pb = prepared.panel_box
    x, y = round(pl * display_w / width), round(pt * display_h / height)
    patch_w = max(1, round(pr * display_w / width) - x)
    patch_h = max(1, round(pb * display_h / height) - y)
    left, top, right, bottom = prepared.content_box
    color = "0x%02x%02x%02x" % BACKGROUND_COLOR
    filters = (
        f"[0:v]fps={VIDEO_FPS},setpts=PTS-STARTPTS[base];"
        f"[1:v]setpts=PTS-STARTPTS,fps={VIDEO_FPS},format=rgba,"
        f"crop=iw*{right-left}/{INPUT_WIDTH}:ih*{bottom-top}/{INPUT_HEIGHT}:"
        f"iw*{left}/{INPUT_WIDTH}:ih*{top}/{INPUT_HEIGHT}:exact=1,"
        f"scale={patch_w}:{patch_h}:force_original_aspect_ratio=decrease:flags=lanczos,"
        f"pad={patch_w}:{patch_h}:(ow-iw)/2:(oh-ih)/2:color={color},setsar=1,"
        f"tpad=stop_mode=clone:stop_duration={VIDEO_SECONDS}[alive];"
        f"[base][alive]overlay={x}:{y}:shortest=1:format=auto,format=yuv420p[out]"
    )
    try:
        with tempfile.TemporaryDirectory(prefix=".living_", dir=str(dest_path.parent)) as directory:
            directory = Path(directory)
            base_path, output_path = directory / "base.png", directory / "finished.mp4"
            with Image.new("RGB", (out_w, out_h), BACKGROUND_COLOR) as canvas:
                with prepared.image.resize((display_w, display_h), Image.Resampling.LANCZOS) as resized:
                    canvas.paste(resized, (0, 0))
                canvas.save(base_path, format="PNG")
            command = [str(ffmpeg_path), "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                       "-loop", "1", "-framerate", str(VIDEO_FPS), "-i", str(base_path), "-i", str(video_path),
                       "-filter_complex", filters, "-map", "[out]", "-t", str(VIDEO_SECONDS),
                       "-frames:v", str(VIDEO_SECONDS * VIDEO_FPS), "-an", "-c:v", "libx264",
                       "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                       "-threads", "2", "-filter_complex_threads", "1", str(output_path)]
            _check_cancelled(is_cancelled)
            process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            deadline = time.monotonic() + 180
            try:
                while True:
                    _check_cancelled(is_cancelled)
                    if time.monotonic() >= deadline:
                        raise LivingVideoError(504, "영상 파일 조립 시간이 초과됐어요. 다시 누르면 생성된 원본 영상으로 저장을 이어가요.")
                    try:
                        process.communicate(timeout=0.5)
                        break
                    except subprocess.TimeoutExpired:
                        pass
            finally:
                if process.poll() is None:
                    process.kill()
                    process.communicate()
            if process.returncode:
                raise LivingVideoError(500, "AI 영상은 생성됐지만 저장용 영상으로 조립하지 못했어요. setup_gemini.cmd와 저장 공간을 확인한 뒤 다시 눌러 주세요.")
            with output_path.open("rb") as output:
                _validate_mp4(output.read(MAX_VIDEO_BYTES + 1))
            _check_cancelled(is_cancelled)
            output_path.replace(dest_path)
    except LivingVideoError:
        raise
    except OSError:
        raise LivingVideoError(503, "영상 저장 도구를 실행하거나 파일을 저장하지 못했어요. setup_gemini.cmd와 저장 공간을 확인해 주세요.") from None


def render_living_video(source_path, dest_path, ffmpeg_path, *, api_key,
                        model=DEFAULT_VIDEO_MODEL, board_layout=False, remote_id=None,
                        on_remote_id=None, on_progress=None, is_cancelled=None):
    """Produce an 8-second silent MP4, safely resuming an existing AI request."""
    if not isinstance(api_key, str) or not api_key.strip() or any(c.isspace() for c in api_key):
        raise LivingVideoError(503, "Gemini API 키를 먼저 설정해 주세요.")
    if not isinstance(model, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,96}", model):
        raise LivingVideoError(400, "GEMINI_VIDEO_MODEL 설정을 확인해 주세요.")
    _check_cancelled(is_cancelled)
    dest_path = Path(dest_path)
    try:
        dest_path.parent.mkdir(parents=True, exist_ok=True)
    except OSError:
        raise LivingVideoError(500, "영상을 저장할 폴더를 만들지 못했어요.") from None
    prepared = _prepare_source(source_path, board_layout)
    checkpoint = dest_path.with_suffix(".source.mp4")
    try:
        cached = False
        if checkpoint.is_file():
            try:
                with checkpoint.open("rb") as saved:
                    _validate_mp4(saved.read(MAX_VIDEO_BYTES + 1))
                cached = True
            except (OSError, LivingVideoError):
                pass
        if not cached:
            deadline = time.monotonic() + MAX_WAIT_SECONDS
            if remote_id is not None:
                remote_id = _interaction_id(remote_id)
                _progress(on_progress, "이전에 요청한 AI 영상의 진행 상황을 이어서 확인하고 있어요.")
                response = _request_json(API_ROOT + "/interactions/" + quote(remote_id, safe=""), api_key,
                                         deadline=deadline, is_cancelled=is_cancelled)
            else:
                _progress(on_progress, "집 사진에 자연스러운 움직임을 더하는 AI 영상을 요청하고 있어요.")
                body = {
                    "model": model,
                    "input": [
                        {"type": "image", "mime_type": "image/png", "data": base64.b64encode(prepared.png_bytes).decode("ascii")},
                        {"type": "text", "text": VIDEO_PROMPT},
                    ],
                    "response_format": {"type": "video", "duration": "8s", "resolution": "720p",
                                        "aspect_ratio": "16:9", "delivery": "uri"},
                    "background": True, "store": True,
                }
                response = _request_json(API_ROOT + "/interactions", api_key, body=body,
                                         deadline=deadline, is_cancelled=is_cancelled)
                remote_id = _interaction_id(response.get("id"))
                # Persist before cancellation checks, polling, or downloading.
                if on_remote_id is not None:
                    try:
                        on_remote_id(remote_id)
                    except Exception:
                        raise LivingVideoError(500, "영상 요청 번호를 저장하지 못했어요. 중복 생성을 피하려면 Google AI Studio에서 요청 내역을 확인해 주세요.") from None
            response = _await_interaction(response, api_key, deadline=deadline,
                                           is_cancelled=is_cancelled, on_progress=on_progress)
            _progress(on_progress, "완성된 AI 영상을 받아 저장하고 있어요.")
            video = _get_video_bytes(_video_part(response), api_key, deadline=deadline, is_cancelled=is_cancelled)
            _atomic_bytes(checkpoint, video)
        _progress(on_progress, "사진의 구도를 유지하며 저장용 영상을 완성하고 있어요.")
        _compose_video(prepared, checkpoint, dest_path, ffmpeg_path, is_cancelled)
    finally:
        prepared.image.close()
