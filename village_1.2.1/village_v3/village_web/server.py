"""모바일 체험과 Unity 이벤트를 제공하는 로컬 전시 서버."""
from __future__ import annotations

import argparse
import json
import mimetypes
import secrets
import socket
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import IPv4Address
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

if __package__:
    from .birth import analyze_birth
    from .logic import CONTENT, ELEMENT_RULES, LAST_QUESTION, QUESTION_IDS, final_event, identity_colors, question_event
else:
    from birth import analyze_birth
    from logic import CONTENT, ELEMENT_RULES, LAST_QUESTION, QUESTION_IDS, final_event, identity_colors, question_event

STATIC = Path(__file__).resolve().parent / "static"
MAX_BODY = 64 * 1024
CAMERA_DIRECTIONS = ("left", "right", "up", "down")
CAMERA_MOVEMENTS = (*CAMERA_DIRECTIONS, "reset")
CAMERA_HOLD_TIMEOUT = 0.45
DEFAULT_VILLAGE_HOUR = 18.75
VILLAGE_HOURS_PER_SECOND = 1 / 120
PLACEMENT_READY_MARKER = b"village-v3-house-placement-1"
VILLAGE_READY_MARKER = b"village-v3-village-tour-1"
HOUSE_FIELDS = ("houseId", "nickname", "villageId", "villageDirection", "complementElement", "roof",
                "base_color", "resolvedBaseColor", "style", "element_object")


class RequestError(ValueError):
    def __init__(self, status, message):
        self.status = status
        super().__init__(message)


class Exhibit:
    def __init__(self, catalog_path=None):
        self.sessions = {}
        self.events = []
        self.catalog_path = catalog_path
        self.houses = {}
        self.stream = secrets.token_urlsafe(12)
        self.camera_holds = {}
        self.visible_session_id = None
        self.lock = threading.Lock()
        if catalog_path is not None and catalog_path.exists():
            for house in json.loads(catalog_path.read_text(encoding="utf-8")):
                self.houses[house["houseId"]] = house
                self.append_event(house)

    def append_event(self, event):
        event = {**event, "sequence": len(self.events) + 1}
        self.events.append(event)
        return event

    def save_houses(self, houses):
        if self.catalog_path is not None:
            temporary = self.catalog_path.with_suffix(".tmp")
            try:
                temporary.write_text(json.dumps(list(houses.values()), ensure_ascii=False), encoding="utf-8")
                temporary.replace(self.catalog_path)
            except OSError as error:
                raise RequestError(500, "마을의 집 목록을 저장할 수 없어요.") from error
        self.houses = houses

    def district(self, query):
        village = query.get("district", [None])[0]
        if village not in ELEMENT_RULES["villageDirections"]:
            raise ValueError("오행 구역을 확인해 주세요.")
        with self.lock:
            return {"houses": [{field: house.get(field, "") for field in HOUSE_FIELDS}
                               for house in self.houses.values() if house["villageId"] == village]}

    def visit(self, payload):
        sid, house_id = payload.get("sessionId"), payload.get("houseId")
        if not isinstance(sid, str) or (house_id is not None and not isinstance(house_id, str)):
            raise ValueError("체험 번호와 집을 확인해 주세요.")
        with self.lock:
            session = self.sessions.get(sid)
            if not session or not session["completedEvent"] or session["resetEvent"]:
                raise RequestError(409, "집을 마을에 보낸 뒤 둘러볼 수 있어요.")
            if house_id is None:
                session["visiting"] = None
                if self.visible_session_id == sid:
                    self.publish(sid, question_event(session["identity"], "Q1", {}))
                return {"visiting": False}
            house = self.houses.get(house_id)
            if not house:
                raise RequestError(410, "이 집은 마을에 없어요. 구역을 다시 선택해 주세요.")
            session["visiting"] = house_id
            self.publish(sid, {**house, "type": "question_answered"})
            session["reviewing"] = True
            self.publish(sid, {"type": "camera_view", "cameraView": "exterior"})
            return {**{field: house.get(field, "") for field in HOUSE_FIELDS},
                    "villageClock": self.clock_snapshot(sid, session, time.monotonic())}

    def remove_house(self, payload):
        house_id = payload.get("houseId")
        if not isinstance(house_id, str) or not house_id:
            raise ValueError("제거할 집을 선택해 주세요.")
        with self.lock:
            house = self.houses.get(house_id)
            if house is not None:
                self.save_houses({key: item for key, item in self.houses.items() if key != house_id})
                for sid, session in self.sessions.items():
                    if session.get("visiting") == house_id:
                        session["visiting"] = None
                        if self.visible_session_id == sid:
                            self.publish(sid, question_event(session["identity"], "Q1", {}))
            return self.append_event({"type": "house_removed", "houseId": house_id})

    def clear_village(self):
        with self.lock:
            self.save_houses({})
            for sid, session in self.sessions.items():
                if session.get("visiting") and self.visible_session_id == sid:
                    self.publish(sid, question_event(session["identity"], "Q1", {}))
                session["visiting"] = None
            return self.append_event({"type": "village_cleared"})

    @staticmethod
    def clock_snapshot(session_id, session, now):
        started = session["clock_started"]
        elapsed = max(0, now - started) if started is not None else 0
        return {
            "sessionId": session_id,
            "hour": (session["clock_hour"] + elapsed * VILLAGE_HOURS_PER_SECOND) % 24,
            "locked": session["clock_locked"],
            "hoursPerSecond": VILLAGE_HOURS_PER_SECOND if started is not None else 0,
        }

    def publish(self, session_id, event):
        # All callers hold the exhibit lock, including when assigning the cursor.
        session = self.sessions[session_id]
        if event["type"] == "question_answered":
            now = time.monotonic()
            self.visible_session_id = session_id
            if event["questionId"] == "Q1":
                session.update(clock_hour=DEFAULT_VILLAGE_HOUR, clock_started=None, clock_locked=False)
            elif event.get("roof") and session["clock_started"] is None and not session["clock_locked"]:
                session["clock_started"] = now
            event = {**event, "villageClock": self.clock_snapshot(session_id, session, now)}
        event = self.append_event({**event, "sessionId": session_id})
        self.camera_holds.pop(session_id, None)
        if event["type"] == "question_answered":
            self.sessions[session_id]["lastView"] = event
            self.sessions[session_id]["reviewing"] = False
        return event

    def start(self, payload):
        nickname = payload.get("nickname", "")
        if not isinstance(nickname, str) or ("nickname" in payload and (
                not 1 <= len(nickname.strip()) <= 20 or any(not char.isprintable() for char in nickname.strip()))):
            raise ValueError("닉네임을 1~20자로 입력해 주세요.")
        nickname = nickname.strip()
        analysis = analyze_birth(payload)
        session_id = payload.get("sessionId")
        identity = {key: analysis[key] for key in ("characterElement", "complementElement", "houseElement", "villageId")}
        with self.lock:
            if "sessionId" in payload:
                if not isinstance(session_id, str) or not session_id:
                    raise ValueError("유효한 체험 번호를 보내 주세요.")
                session = self.sessions.get(session_id)
                if session is None:
                    raise RequestError(404, "체험 정보를 찾을 수 없어요. 처음부터 다시 시작해 주세요.")
                if session["resetEvent"]:
                    raise RequestError(409, "종료된 체험이에요. 처음부터 다시 시작해 주세요.")
                if session["completedEvent"]:
                    raise RequestError(409, "이미 마을에 등록된 집이에요. 새 체험을 시작해 주세요.")
            else:
                session_id = secrets.token_urlsafe(18)
                session = {"identity": None, "lastProgress": None, "lastView": None, "answers": {},
                           "completedEvent": None, "resetEvent": None, "reviewing": False,
                           "clock_hour": DEFAULT_VILLAGE_HOUR, "clock_started": None, "clock_locked": False}
                self.sessions[session_id] = session
            previous = session["lastProgress"]
            if "nickname" in payload or "nickname" not in session:
                session["nickname"] = nickname
            if (session["identity"] != identity or not previous or previous["questionId"] != "Q1"
                    or session["lastView"]["questionId"] != "Q1"):
                event = self.publish(session_id, question_event(identity, "Q1", {}))
                session.update(identity=identity, lastProgress=event, answers={})
        return {"sessionId": session_id, "schemaVersion": CONTENT["schemaVersion"],
                **analysis, **identity_colors(identity)}

    def preview(self, payload):
        session_id = payload.get("sessionId")
        question = payload.get("questionId")
        restore = payload.get("restore", False)
        if not isinstance(session_id, str) or not session_id:
            raise ValueError("sessionId가 필요합니다.")
        if question not in QUESTION_IDS or not isinstance(restore, bool):
            raise ValueError("미리보기 문항을 확인해 주세요.")
        if question == "Q1" and not restore:
            raise ValueError("출생 정보는 먼저 확인해 주세요.")

        with self.lock:
            session = self.sessions.get(session_id)
            if session is None:
                raise RequestError(404, "체험 정보를 찾을 수 없어요. 처음부터 다시 시작해 주세요.")
            if session["resetEvent"]:
                raise RequestError(409, "종료된 체험이에요. 처음부터 다시 시작해 주세요.")
            if session["completedEvent"]:
                raise RequestError(409, "이미 마을에 등록된 집이에요. 새 체험을 시작해 주세요.")
            if restore:
                # Restore only the confirmed prefix ending at the screen reached by Back.
                prefix = QUESTION_IDS[1:QUESTION_IDS.index(question) + 1]
                answers = {key: session["answers"][key] for key in prefix if key in session["answers"]}
            else:
                answers = payload.get("answers")
            event = question_event(session["identity"], question, answers)
            return self.publish(session_id, {**event, "preview": True})

    def camera(self, payload):
        session_id = payload.get("sessionId")
        action = payload.get("action")
        if not isinstance(session_id, str) or not session_id:
            raise ValueError("sessionId가 필요합니다.")
        if action not in (*CAMERA_MOVEMENTS, "hold", "stop", "clock", "exterior", "interior",
                          "enter_interior", "show_review", "resume"):
            raise ValueError("카메라 명령을 확인해 주세요.")
        with self.lock:
            session = self.sessions.get(session_id)
            if session is None:
                raise RequestError(404, "체험 정보를 찾을 수 없어요. 처음부터 다시 시작해 주세요.")
            if session["resetEvent"] or (session["completedEvent"] and not session.get("visiting")):
                raise RequestError(409, "종료된 체험이에요. 처음부터 다시 시작해 주세요.")
            if action == "stop":
                self.camera_holds.pop(session_id, None)
                return {"cameraHeld": False}
            view = session["lastView"]
            progress = session["lastProgress"]
            if not view.get("roof"):
                raise ValueError("집 외관을 먼저 골라 주세요.")
            if action == "clock":
                now = time.monotonic()
                current = self.clock_snapshot(session_id, session, now)
                hour = payload.get("hour", current["hour"])
                locked = payload.get("locked", current["locked"])
                if type(hour) not in (int, float) or not 0 <= hour < 24 or not isinstance(locked, bool):
                    raise ValueError("시각과 시간 고정 설정을 확인해 주세요.")
                session.update(clock_hour=hour, clock_started=None if locked else now, clock_locked=locked)
                return {"villageClock": self.clock_snapshot(session_id, session, now)}
            if action == "hold":
                direction = payload.get("direction")
                if direction not in CAMERA_DIRECTIONS:
                    raise ValueError("카메라 방향을 확인해 주세요.")
                self.camera_holds[session_id] = (direction, time.monotonic() + CAMERA_HOLD_TIMEOUT)
                return {"cameraHeld": True}

            if action == "enter_interior":
                if progress["questionId"] != "Q3":
                    raise ValueError("Q3의 집 색을 먼저 확정해 주세요.")
                if view.get("openingInterior"):
                    return view
                if view != progress:
                    raise ValueError("Q3에서 다음을 눌러 실내로 들어가 주세요.")
                event = {**view, "questionId": "Q4", "questionIndex": view["questionIndex"] + 1,
                         "selectedValue": None, "sceneKey": f"{view['villageId']}.Q4.interior",
                         "openingInterior": True, "preview": True}
                return self.publish(session_id, event)

            if action in CAMERA_MOVEMENTS:
                return self.publish(session_id, {"type": "camera_move", "cameraDirection": action})

            if action == "show_review":
                if progress["questionId"] != LAST_QUESTION or view != progress:
                    raise ValueError("마지막 답변을 먼저 확정해 주세요.")
                session["reviewing"] = True
                action = "exterior"
            elif not session["reviewing"]:
                if action == "resume" and view == progress and progress["questionId"] == LAST_QUESTION:
                    return self.publish(session_id, {"type": "camera_view", "cameraView": "interior"})
                raise ValueError("집을 완성한 뒤 외관과 내부를 전환할 수 있어요.")
            elif action == "resume":
                session["reviewing"] = False
                action = "interior"
            return self.publish(session_id, {"type": "camera_view", "cameraView": action})

    def reset(self, payload):
        session_id = payload.get("sessionId")
        if not isinstance(session_id, str) or not session_id:
            raise ValueError("sessionId가 필요합니다.")
        with self.lock:
            session = self.sessions.get(session_id)
            if session is None:
                return {"reset": True}
            if not session["resetEvent"]:
                event = question_event(session["identity"], "Q1", {})
                session["resetEvent"] = self.publish(session_id, {**event, "preview": True})
            return session["resetEvent"]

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
            completed = session["completedEvent"]
            if session["resetEvent"]:
                if completed and final and session["answers"] == answers:
                    return completed
                raise RequestError(409, "종료된 체험이에요. 처음부터 다시 시작해 주세요.")
            if completed:
                if final and session["answers"] == answers:
                    return completed
                previous = session["lastProgress"]
                if (not final and previous and session["answers"] == answers
                        and previous["questionId"] == payload.get("questionId") == LAST_QUESTION):
                    return previous
                raise RequestError(409, "이미 마을에 등록된 집이에요. 새 체험을 시작해 주세요.")
            if final:
                house = {**final_event(session["identity"], answers), "sessionId": session_id,
                         "houseId": secrets.token_urlsafe(12), "nickname": session["nickname"]}
                self.save_houses({**self.houses, house["houseId"]: house})
                if (session["answers"] != answers or session["lastProgress"]["questionId"] != LAST_QUESTION
                        or session["lastView"] != session["lastProgress"]):
                    # A direct completion still publishes the chosen object before the final house.
                    progress = question_event(session["identity"], LAST_QUESTION, answers)
                    session["lastProgress"] = self.publish(session_id, progress)
                event = self.publish(session_id, house)
                session["completedEvent"] = event
            else:
                question = payload.get("questionId")
                if not isinstance(question, str) or question == "Q1":
                    raise ValueError("출생 정보 다음에 진행할 questionId가 필요합니다.")
                event = question_event(session["identity"], question, answers)
                previous = session["lastProgress"]
                if (previous["questionId"] == question and session["answers"] == answers
                        and session["lastView"] == previous):
                    return previous
                event = self.publish(session_id, event)
                session["lastProgress"] = event
            session["answers"] = answers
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
            stream = query.get("stream", [None])[0]
            if after > cursor or (stream and stream != self.stream):
                raise RequestError(409, "이벤트 번호가 초기화됐어요. after=0부터 다시 요청해 주세요.")
            events = self.events[after:cursor]
            if session_id is not None:
                events = [event for event in events if event.get("sessionId") == session_id]
            result = {"events": events, "nextAfter": cursor}
            if stream is not None:
                result["stream"] = self.stream
                if not stream:
                    result["houseIds"] = list(self.houses)
            now = time.monotonic()
            active = []
            for sid, (direction, deadline) in list(self.camera_holds.items()):
                if deadline <= now:
                    del self.camera_holds[sid]
                elif session_id is None or sid == session_id:
                    active.append({"sessionId": sid, "direction": direction, "secondsLeft": deadline - now})
            if active:
                result["cameraHolds"] = active
            clock_id = session_id if session_id is not None else self.visible_session_id
            clock_session = self.sessions.get(clock_id)
            if clock_session and not clock_session["resetEvent"] and (not clock_session["completedEvent"] or clock_session.get("visiting")):
                if clock_session["lastView"].get("roof"):
                    result["villageClock"] = self.clock_snapshot(clock_id, clock_session, now)
            return result


class ExhibitServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, catalog_path=None):
        self.exhibit = Exhibit(catalog_path)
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
        if url.path == "/api/launcher-ready":
            feature = parse_qs(url.query).get("feature")
            marker = {"village-tour": VILLAGE_READY_MARKER, "house-placement": PLACEMENT_READY_MARKER}.get(
                feature[0] if feature else None, b"village-v3-smooth-camera-hold-1")
            return self.send_bytes(marker, "text/plain; charset=utf-8")
        if url.path == "/api/config":
            return self.json_reply(CONTENT)
        if url.path in {"/api/events", "/api/village"}:
            try:
                query = parse_qs(url.query, keep_blank_values=True)
                reader = self.server.exhibit.poll if url.path == "/api/events" else self.server.exhibit.district
                return self.json_reply(reader(query))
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
        if route not in {"/api/birth", "/api/preview", "/api/progress", "/api/complete", "/api/reset", "/api/camera", "/api/visit", "/api/village/clear", "/api/village/remove"}:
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
                result = self.server.exhibit.preview(obj)
            elif route == "/api/reset":
                result = self.server.exhibit.reset(obj)
            elif route == "/api/camera":
                result = self.server.exhibit.camera(obj)
            elif route == "/api/visit":
                result = self.server.exhibit.visit(obj)
            elif route in {"/api/village/clear", "/api/village/remove"}:
                if not IPv4Address(self.client_address[0]).is_loopback or self.headers.get("Origin"):
                    raise RequestError(403, "마을을 실행하는 PC에서만 관리할 수 있어요.")
                result = self.server.exhibit.clear_village() if route.endswith("/clear") else self.server.exhibit.remove_house(obj)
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
    with ExhibitServer((args.host, args.port), Path(__file__).with_name("placed_houses.json")) as server:
        print(question_page_instructions(*server.server_address), flush=True)
        print("전시장 메인 화면과 마을 화면은 Unity에서 실행합니다.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
