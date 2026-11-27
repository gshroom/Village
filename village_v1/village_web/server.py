"""모바일 체험과 Unity 이벤트를 제공하는 로컬 전시 서버."""
from __future__ import annotations

import argparse
import json
import mimetypes
import secrets
import socket
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import IPv4Address
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

if __package__:
    from .birth import analyze_birth
    from .logic import CONTENT, category_event, final_event, question_preview
else:
    from birth import analyze_birth
    from logic import CONTENT, category_event, final_event, question_preview

STATIC = Path(__file__).resolve().parent / "static"
MAX_BODY = 64 * 1024


class RequestError(ValueError):
    def __init__(self, status, message):
        self.status = status
        super().__init__(message)


class Exhibit:
    def __init__(self):
        self.sessions = {}
        self.events = []
        self.preview = None
        self.preview_revision = 0
        self.lock = threading.Lock()

    def publish_preview(self, session_id, data):
        candidate = {**data, "sessionId": session_id}
        if self.preview and candidate == {k: v for k, v in self.preview.items() if k != "revision"}:
            return
        self.preview_revision += 1
        self.preview = {**candidate, "revision": self.preview_revision}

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
                    session.update(identity=identity, latest=None, lastProgress=None, answers=None)
            else:
                session_id = secrets.token_urlsafe(18)
                self.sessions[session_id] = {"identity": identity, "latest": None,
                                             "lastProgress": None, "answers": None, "complete": False}
            self.publish_preview(session_id, {"type": "question_preview", "questionId": "Q1", **identity})
            self.preview = None
        return {"sessionId": session_id, **analysis}

    def preview_question(self, payload):
        session_id = payload.get("sessionId")
        question_id = payload.get("questionId")
        answers = payload.get("answers")
        if not isinstance(session_id, str) or not isinstance(question_id, str) or not isinstance(answers, dict):
            raise ValueError("미리보기 요청을 확인해 주세요.")
        with self.lock:
            session = self.sessions.get(session_id)
            if session is None:
                raise RequestError(404, "체험 정보를 찾을 수 없어요.")
            if session["complete"]:
                raise RequestError(409, "이미 완성된 집이에요.")
            self.publish_preview(session_id, question_preview(session["identity"], question_id, answers))
            return {"revision": self.preview_revision}

    def get_preview(self):
        with self.lock:
            return {"preview": self.preview}

    def set_preview(self, payload):
        session_id = payload.get("sessionId")
        floors = payload.get("floors")

        question_id = payload.get("questionId")
        roof = payload.get("roof")

        if question_id not in ("Q1", "Q2", "Q3", "Q4", "Q5"):
            raise ValueError("미리보기 문항을 확인해 주세요.")

        if floors not in (None, "single", "loft", "two_story"):
            raise ValueError("유효한 층 구성을 골라 주세요.")
        yard = payload.get("yard")
        if yard not in (None, "garden", "patio", "none"):
            raise ValueError("유효한 마당을 골라 주세요.")

        if not isinstance(session_id, str) or not session_id:
            raise ValueError("체험 번호가 필요해요.")
        if floors not in ("single", "loft", "two_story"):
            raise ValueError("유효한 층 구성을 골라 주세요.")

        with self.lock:
            session = self.sessions.get(session_id)
            if session is None:
                raise RequestError(404, "체험 정보를 찾을 수 없어요.")
            if session["complete"]:
                raise RequestError(409, "이미 완료된 체험이에요.")

            self.preview = {
                "questionId": question_id,
                "floors": floors,
                "roof": roof,
                "yard": yard,
            }
            return {"preview": self.preview}

    def get_preview(self):
        with self.lock:
            return {"preview": self.preview}

    def submit(self, payload, final=False):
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
                    return latest
            event = {**event, "sessionId": session_id, "sequence": len(self.events) + 1}
            self.events.append(event)
            session.update(latest=event, answers=answers, complete=final)
            if not final:
                session["lastProgress"] = event
            else:
                self.publish_preview(session_id, {**event, "questionId": "Q10"})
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
            return {"events": events, "nextAfter": cursor}


class ExhibitServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address):
        self.exhibit = Exhibit()
        super().__init__(address, Handler)


class Handler(BaseHTTPRequestHandler):
    def send_bytes(self, body, content_type, status=200):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def json_reply(self, obj, status=200):
        self.send_bytes(json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                        "application/json; charset=utf-8", status)

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path == "/api/config":
            return self.json_reply(CONTENT)
        if url.path == "/api/preview":
            return self.json_reply(self.server.exhibit.get_preview())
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
        if route not in {"/api/birth", "/api/preview", "/api/progress", "/api/complete"}:
            return self.json_reply({"error": "요청 주소를 확인해 주세요."}, 404)
        if self.headers.get_content_type() != "application/json":
            return self.json_reply({"error": "application/json 본문이 필요합니다."}, 415)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= MAX_BODY:
                raise RequestError(413 if size > MAX_BODY else 400, "요청 본문 크기를 확인해 주세요.")
            obj = json.loads(self.rfile.read(size).decode("utf-8"))
            if not isinstance(obj, dict):
                raise ValueError("JSON 객체를 보내 주세요.")
            if route == "/api/birth":
                result = self.server.exhibit.start(obj)
            elif route == "/api/preview":
                result = self.server.exhibit.preview_question(obj)
            else:
                result = self.server.exhibit.submit(obj, final=(route == "/api/complete"))
            self.json_reply(result)
        except (json.JSONDecodeError, UnicodeDecodeError):
            self.json_reply({"error": "UTF-8 JSON 본문을 확인해 주세요."}, 400)
        except ValueError as exc:
            self.json_reply({"error": str(exc)}, getattr(exc, "status", HTTPStatus.BAD_REQUEST))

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
    args = parser.parse_args()
    with ExhibitServer((args.host, args.port)) as server:
        print(question_page_instructions(*server.server_address), flush=True)
        print("전시장 메인 화면과 마을 화면은 Unity에서 실행합니다.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
