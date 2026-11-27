"""모바일 체험과 Unity 이벤트를 제공하는 로컬 전시 서버."""
from __future__ import annotations

import argparse
import json
import mimetypes
import re
import secrets
import socket
import threading
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import IPv4Address, ip_address
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

if __package__:
    from .birth import analyze_birth
    from .logic import CONTENT, category_event, final_event, question_preview
    from .media import MediaService
else:
    from birth import analyze_birth
    from logic import CONTENT, category_event, final_event, question_preview
    from media import MediaService

STATIC = Path(__file__).resolve().parent / "static"
MAX_BODY = 64 * 1024
MEDIA_ROUTES = {"/api/media/image", "/api/media/video"}
SESSION_PATTERN = re.compile(r"[A-Za-z0-9_-]{8,128}\Z")
CATEGORY_LAST_QUESTION = {cat["id"]: cat["questions"][-1]["id"] for cat in CONTENT["categories"]}


class RequestError(ValueError):
    def __init__(self, status, message):
        self.status = status
        super().__init__(message)


class Exhibit:
    def __init__(self, village_placement_site=None):
        self.sessions = {}
        self.events = []
        self.preview_session_id = None
        self.village_placement_site = village_placement_site
        self.lock = threading.Lock()

    def start(self, payload):
        analysis = analyze_birth(payload)
        session_id = payload.get("sessionId")
        identity = {key: analysis[key] for key in ("characterElement", "houseElement", "villageId")}
        with self.lock:
            if "sessionId" in payload:
                if not isinstance(session_id, str) or not session_id:
                    raise ValueError("유효한 체험 번호를 보내 주세요.")
                session = self.sessions.get(session_id)
                if session is None:
                    raise RequestError(404, "체험 정보를 찾을 수 없어요. 처음부터 다시 시작해 주세요.")
                if session["complete"]:
                    raise RequestError(409, "이미 마을에 등록된 집이에요. 새 체험을 시작해 주세요.")
                if session["identity"] != identity:
                    session.update(identity=identity, latest=None, lastProgress=None, answers=None, preview=None)
            else:
                session_id = secrets.token_urlsafe(18)
                self.sessions[session_id] = {"identity": identity, "latest": None,
                                             "lastProgress": None, "answers": None, "complete": False,
                                             "preview": None}
        return {"sessionId": session_id, **analysis}

    def latest_preview(self):
        with self.lock:
            session = self.sessions.get(self.preview_session_id)
            return {"preview": session["preview"] if session is not None else None}

    def publish_preview(self, session_id, session, preview):
        session["preview"] = preview
        self.preview_session_id = session_id
        return preview

    def submit(self, payload, final=False, preview_only=False):
        session_id = payload.get("sessionId")
        answers = payload.get("answers")
        if not isinstance(session_id, str) or not session_id:
            raise ValueError("sessionId가 필요합니다.")
        if not isinstance(answers, dict):
            raise ValueError("answers에는 문항별 답변을 넣어 주세요.")
        with self.lock:
            session = self.sessions.get(session_id)
            if session is None:
                raise RequestError(404, "체험 정보를 찾을 수 없어요. 처음부터 다시 시작해 주세요.")
            if session["complete"]:
                if final and session["answers"] == answers:
                    return session["latest"]
                previous = session["lastProgress"]
                if (not final and previous and session["answers"] == answers
                        and previous["categoryId"] == payload.get("categoryId")
                        and previous["categoryIndex"] == previous["categoryCount"]):
                    return previous
                raise RequestError(409, "이미 마을에 등록된 집이에요. 새 체험을 시작해 주세요.")
            if preview_only:
                question_id = payload.get("questionId")
                if not isinstance(question_id, str) or not question_id:
                    raise ValueError("questionId가 필요합니다.")
                include_answer = payload.get("includeAnswer", True)
                if not isinstance(include_answer, bool):
                    raise ValueError("includeAnswer는 true 또는 false여야 합니다.")
                preview = question_preview(session["identity"], question_id, answers, include_answer)
                return self.publish_preview(session_id, session, {**preview, "sessionId": session_id})
            if final:
                event = final_event(session["identity"], answers)
                if session["answers"] != answers:
                    session["lastProgress"] = None
            else:
                category = payload.get("categoryId")
                if not isinstance(category, str) or not category:
                    raise ValueError("categoryId가 필요합니다.")
                event = category_event(session["identity"], category, answers)
                latest = session["latest"]
                if latest and latest.get("categoryId") == category and session["answers"] == answers:
                    self.publish_preview(session_id, session, {**latest, "questionId": CATEGORY_LAST_QUESTION[category]})
                    return latest
            event = {**event, "sessionId": session_id, "sequence": len(self.events) + 1}
            self.events.append(event)
            session.update(latest=event, answers=answers, complete=final)
            if not final:
                session["lastProgress"] = event
            self.publish_preview(session_id, session, event if final else {
                **event, "questionId": CATEGORY_LAST_QUESTION[event["categoryId"]],
            })
            return event

    def poll(self, query):
        try:
            after = int(query.get("after", ["0"])[0])
            if after < 0:
                raise ValueError
        except ValueError:
            raise ValueError("after에는 마지막으로 읽은 이벤트 번호(0 이상)를 넣어 주세요.") from None
        session_id = query.get("sessionId", [None])[0]
        with self.lock:
            cursor = len(self.events)
            if after > cursor:
                raise RequestError(409, "이벤트 번호가 초기화됐어요. after=0부터 다시 요청해 주세요.")
            events = self.events[after:cursor]
            if session_id is not None:
                events = [event for event in events if event["sessionId"] == session_id]
            if self.village_placement_site:
                events = [
                    {**event, "site": self.village_placement_site}
                    if event["type"] == "house_completed" else event
                    for event in events
                ]
            return {"events": events, "nextAfter": cursor}


class ExhibitServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, media=None, *, village_placement_site=None):
        self.exhibit = Exhibit(village_placement_site)
        self.media = media if media is not None else MediaService()
        super().__init__(address, Handler)

    def server_close(self):
        try:
            self.media.close()
        finally:
            super().server_close()


class Handler(BaseHTTPRequestHandler):
    def send_bytes(self, body, content_type, status=200):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.end_headers()
        if self.command != "HEAD":
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def json_reply(self, obj, status=200):
        self.send_bytes(json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                        "application/json; charset=utf-8", status)

    @staticmethod
    def media_session(value):
        if not isinstance(value, str) or not SESSION_PATTERN.fullmatch(value):
            raise RequestError(400, "체험 번호를 확인해 주세요.")
        return value

    def has_exhibit_session(self, session_id):
        with self.server.exhibit.lock:
            return session_id in self.server.exhibit.sessions

    def saved_media_session(self, session_id):
        return self.server.media.has_session(session_id)

    def check_media_origin(self):
        """Only this exhibition page or direct local integrations may start a job."""
        host = self.headers.get("Host", "")
        try:
            hostname = urlsplit("//" + host).hostname
            if hostname != "localhost":
                ip_address(hostname or "")
        except ValueError:
            raise RequestError(403, "서버 PC의 IP 주소 또는 localhost로 체험 페이지를 열어 주세요.") from None
        if self.headers.get("Sec-Fetch-Site", "").lower() == "cross-site":
            raise RequestError(403, "체험 페이지에서 다시 요청해 주세요.")
        origin = self.headers.get("Origin")
        if origin is None:
            return
        parsed = urlsplit(origin)
        if (parsed.scheme not in {"http", "https"} or parsed.netloc.lower() != host.lower()
                or parsed.path not in {"", "/"} or parsed.query or parsed.fragment
                or parsed.username is not None or parsed.password is not None):
            raise RequestError(403, "체험 페이지에서 다시 요청해 주세요.")

    def send_media_file(self, path, download=False):
        """Stream saved media, including byte ranges used by mobile video players."""
        size = path.stat().st_size
        start, end, status = 0, size - 1, 200
        requested = self.headers.get("Range")
        if requested:
            match = re.fullmatch(r"bytes=(\d*)-(\d*)", requested.strip())
            valid = match is not None and bool(match.group(1) or match.group(2))
            if valid:
                left, right = match.groups()
                if left:
                    start = int(left)
                    end = min(int(right), size - 1) if right else size - 1
                else:
                    suffix = int(right)
                    start, end = max(0, size - suffix), size - 1
                    valid = suffix > 0
                valid = valid and 0 <= start <= end < size
            if not valid:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                return
            status = 206
        mime = "image/png" if path.suffix == ".png" else "video/mp4"
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "private, no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header("Content-Disposition", ('attachment' if download else 'inline')
                         + '; filename="my-house-' + path.name + '"')
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        if self.command == "HEAD":
            return
        try:
            with path.open("rb") as source:
                source.seek(start)
                remaining = end - start + 1
                while remaining:
                    chunk = source.read(min(64 * 1024, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == "/api/media/config":
            return self.json_reply(self.server.media.status())
        if url.path == "/api/media" or url.path.startswith("/api/media/file/"):
            try:
                if url.path == "/api/media":
                    query = parse_qs(url.query, keep_blank_values=True)
                    session_id = self.media_session(query.get("sessionId", [None])[0])
                    if not self.has_exhibit_session(session_id) and not self.saved_media_session(session_id):
                        raise RequestError(404, "이 체험의 저장된 결과를 찾을 수 없어요. 새 체험을 시작해 주세요.")
                    return self.json_reply(self.server.media.get_state(session_id))
                parts = url.path.split("/")
                if len(parts) != 6:
                    raise RequestError(404, "저장된 파일을 찾을 수 없어요.")
                session_id = self.media_session(parts[4])
                filename = parts[5]
                if not re.fullmatch(r"[A-Za-z0-9_-]{8,128}\.(png|mp4)", filename):
                    raise RequestError(404, "저장된 파일을 찾을 수 없어요.")
                path = self.server.media.get_file(session_id, filename)
                download = parse_qs(url.query).get("download", ["0"])[0] == "1"
                return self.send_media_file(path, download)
            except ValueError as exc:
                return self.json_reply({"error": str(exc)}, getattr(exc, "status", 400))
            except OSError:
                return self.json_reply({"error": "저장된 파일을 읽지 못했어요. 다시 만들어 주세요."}, 404)
        if url.path == "/api/config":
            return self.json_reply(CONTENT)
        if url.path == "/api/preview":
            return self.json_reply(self.server.exhibit.latest_preview())
        if url.path == "/api/events":
            try:
                return self.json_reply(self.server.exhibit.poll(parse_qs(url.query, keep_blank_values=True)))
            except ValueError as exc:
                return self.json_reply({"error": str(exc)}, getattr(exc, "status", 400))
        name = "index.html" if url.path == "/" else url.path[1:]
        if not name or "/" in name or "\\" in name or ":" in name or name.startswith("."):
            return self.json_reply({"error": "페이지를 찾을 수 없어요."}, 404)
        asset = STATIC / name
        if not asset.is_file():
            return self.json_reply({"error": "페이지를 찾을 수 없어요."}, 404)
        mime = {".js": "text/javascript", ".css": "text/css"}.get(asset.suffix)
        mime = mime or mimetypes.guess_type(asset.name)[0] or "application/octet-stream"
        self.send_bytes(asset.read_bytes(), mime + ("; charset=utf-8" if mime.startswith("text/") else ""))

    def do_POST(self):
        route = urlsplit(self.path).path
        if route not in {"/api/birth", "/api/preview", "/api/progress", "/api/complete"} | MEDIA_ROUTES:
            return self.json_reply({"error": "요청 주소를 확인해 주세요."}, 404)
        if self.headers.get_content_type() != "application/json":
            return self.json_reply({"error": "application/json 본문이 필요합니다."}, 415)
        try:
            if route in MEDIA_ROUTES:
                self.check_media_origin()
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= MAX_BODY:
                raise RequestError(413 if size > MAX_BODY else 400, "요청 본문 크기를 확인해 주세요.")
            obj = json.loads(self.rfile.read(size).decode("utf-8"))
            if not isinstance(obj, dict):
                raise ValueError("JSON 객체를 보내 주세요.")
            if route in MEDIA_ROUTES:
                if set(obj) != {"sessionId", "requestId"}:
                    raise ValueError("체험 번호와 요청 번호를 보내 주세요.")
                session_id = self.media_session(obj.get("sessionId"))
                request_id = obj.get("requestId")
                if not isinstance(request_id, str) or not SESSION_PATTERN.fullmatch(request_id):
                    raise ValueError("요청 번호를 확인해 주세요.")
                if route == "/api/media/image":
                    with self.server.exhibit.lock:
                        session = self.server.exhibit.sessions.get(session_id)
                        if session is not None and not session["complete"]:
                            raise RequestError(409, "집을 먼저 완성해 주세요.")
                        final = dict(session["latest"]) if session is not None else None
                    if final is None:
                        final = self.server.media.get_result(session_id)
                    if final is None:
                        raise RequestError(404, "체험 정보를 찾을 수 없어요. 새 체험을 시작해 주세요.")
                    result = self.server.media.start_image(session_id, final, request_id)
                else:
                    if not self.has_exhibit_session(session_id) and not self.saved_media_session(session_id):
                        raise RequestError(404, "체험 정보를 찾을 수 없어요. 새 체험을 시작해 주세요.")
                    result = self.server.media.start_video(session_id, request_id)
                return self.json_reply(result, 202)
            if route == "/api/birth":
                result = self.server.exhibit.start(obj)
            else:
                result = self.server.exhibit.submit(obj, final=(route == "/api/complete"),
                                                    preview_only=(route == "/api/preview"))
            self.json_reply(result)
        except (json.JSONDecodeError, UnicodeDecodeError):
            self.json_reply({"error": "UTF-8 JSON 본문을 확인해 주세요."}, 400)
        except ValueError as exc:
            self.json_reply({"error": str(exc)}, getattr(exc, "status", HTTPStatus.BAD_REQUEST))
        except OSError:
            self.json_reply({"error": "결과 파일을 저장할 수 없어요. 저장 공간과 폴더 권한을 확인해 주세요."}, 500)

    def log_message(self, fmt, *args):
        pass


def question_page_instructions(host, port):
    address = IPv4Address(host)
    if address.is_loopback:
        return f"이 PC에서 질문 페이지 미리보기  http://{address}:{port}/"
    if address.is_unspecified:
        try:
            local = {IPv4Address(ip) for ip in socket.gethostbyname_ex(socket.gethostname())[2]}
        except OSError:
            local = set()
        candidates = [ip for ip in local if not (ip.is_loopback or ip.is_unspecified or ip.is_link_local)]
        if len(candidates) != 1:
            return (
                "관람객 휴대폰용 질문 페이지\n"
                "서버 PC에서 ipconfig를 실행해 휴대폰과 같은 네트워크의 IPv4 주소를 확인하세요.\n"
                f"휴대폰 브라우저에 http://<확인한 IPv4 주소>:{port}/ 를 입력하세요."
            )
        address = candidates[0]
    return (f"관람객 휴대폰용 질문 페이지  http://{address}:{port}/\n"
            "서버 PC와 같은 Wi-Fi에서 이 주소를 여세요.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1", help="같은 Wi-Fi의 휴대폰에서 열려면 0.0.0.0")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--open-browser", action="store_true", help="서버 PC의 체험 페이지를 자동으로 열기")
    parser.add_argument("--village-placement-site", help="집을 배치할 마을 빌드의 공용 집터 태그")
    args = parser.parse_args()
    with ExhibitServer((args.host, args.port), village_placement_site=args.village_placement_site) as server:
        print(question_page_instructions(*server.server_address), flush=True)
        print("전시장 메인 화면과 마을 화면은 Unity에서 실행합니다.", flush=True)
        media_status = server.media.status()
        print("AI 이미지: " + media_status["imageMessage"], flush=True)
        print("동영상 저장: " + media_status["videoMessage"], flush=True)
        if args.open_browser:
            browser = threading.Timer(0.5, webbrowser.open,
                                      args=(f"http://127.0.0.1:{server.server_port}/",))
            browser.daemon = True
            browser.start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
