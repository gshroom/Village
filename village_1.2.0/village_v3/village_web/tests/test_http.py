"""Run the same HTTP endpoints as a visitor and a Unity event reader."""
import json
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import ExhibitServer


BIRTH = {"calendar": "solar", "date": "2000-04-05", "time": None}
ANSWERS = {"Q2": "flat", "Q3": "recommended", "Q4": "vintage", "Q5": "potted_plant"}


class HttpTests(unittest.TestCase):
    def setUp(self):
        self.server = ExhibitServer(("127.0.0.1", 0))
        self.worker = Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        self.worker.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.worker.join()

    def request(self, path, payload=None, expect=200):
        connection = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            if payload is None:
                connection.request("GET", path)
            else:
                connection.request("POST", path, json.dumps(payload), {"Content-Type": "application/json"})
            response = connection.getresponse()
            body = response.read()
            self.assertEqual(response.status, expect, f"{path} {body[:250]!r}")
            if "json" in response.getheader("Content-Type", ""):
                return json.loads(body)
            return body
        finally:
            connection.close()

    def progress(self, sid, qid, answers, expect=200):
        return self.request("/api/progress", {"sessionId": sid, "questionId": qid, "answers": answers}, expect)

    def test_entry_config_and_two_visitors_completing_the_same_house(self):
        config = self.request("/api/config")
        self.assertEqual(config["schemaVersion"], 3)
        self.assertEqual([q["id"] for c in config["categories"] for q in c["questions"]],
                         ["Q1", *ANSWERS])
        self.assertIn(b"app.js", self.request("/"))
        self.assertTrue(self.request("/app.js"))
        self.assertTrue(self.request("/styles.css"))
        cursor, sessions = 0, set()
        for _ in range(2):
            start = self.request("/api/birth", BIRTH)
            self.assertEqual((start["representativeColor"], start["complementColor"]), ("ochre", "teal"))
            sid = start["sessionId"]
            sessions.add(sid)
            partial = {}
            for qid, val in ANSWERS.items():
                partial[qid] = val
                event = self.progress(sid, qid, partial)
                self.assertEqual(self.progress(sid, qid, partial), event)
            payload = {"sessionId": sid, "answers": ANSWERS}
            with ThreadPoolExecutor(max_workers=2) as pool:
                first, replay = list(pool.map(lambda _: self.request("/api/complete", payload), range(2)))
            self.assertEqual(first, replay)
            self.request("/api/complete", {**payload, "answers": {**ANSWERS, "Q4": "modern"}}, 409)
            feed = self.request(f"/api/events?after={cursor}")
            events = feed["events"]
            self.assertEqual([e["sequence"] for e in events], list(range(cursor+1, cursor+7)))
            self.assertEqual([e["type"] for e in events], ["question_answered"]*5 + ["house_completed"])
            self.assertEqual([e["questionIndex"] for e in events[:-1]], [1, 2, 3, 4, 5])
            self.assertEqual([e["questionId"] for e in events[:-1]], ["Q1", *ANSWERS])
            for e in events:
                self.assertEqual((e["sessionId"], e["questionCount"], e["schemaVersion"]), (sid, 5, 3))
                self.assertFalse({"date", "time", "solarDate", "calendar", "pillars", "counts",
                                  "site", "floors", "scene_text", "hobby_group"}.intersection(e))
            self.assertEqual(events[-1], first)
            self.assertEqual(first["mainSceneKey"], "wood.complete.house")
            cursor = feed["nextAfter"]
        self.assertEqual(len(sessions), 2)
        self.assertEqual(self.request(f"/api/events?after={cursor}"), {"events": [], "nextAfter": cursor})
        self.assertEqual(len(self.request(f"/api/events?sessionId={sid}")["events"]), 6)
        self.assertEqual(self.request(f"/api/events?after={cursor-1}")["events"], [first])
        self.request("/api/events?after=-1", expect=400)
        self.request("/api/events?after=999", expect=409)

    def test_backtrack_and_switch_birth_after_all_five_answers(self):
        start = self.request("/api/birth", BIRTH)
        sid = start["sessionId"]
        self.progress(sid, "Q5", ANSWERS)
        earlier = self.progress(sid, "Q2", {"Q2": "gable"})
        self.assertNotIn("base_color", earlier)
        self.assertNotIn("element_object", earlier)
        self.progress(sid, "Q5", ANSWERS)
        revised = self.request("/api/birth", {**BIRTH, "date": "2000-01-01", "sessionId": sid})
        self.assertEqual((revised["sessionId"], revised["complementElement"]), (sid, "metal"))
        reset = self.request(f"/api/events?sessionId={sid}")["events"][-1]
        self.assertEqual(reset["questionId"], "Q1")
        self.assertFalse({"roof", "base_color", "style", "element_object"}.intersection(reset))
        self.progress(sid, "Q5", ANSWERS, 400)
        valid = {**ANSWERS, "Q3": "red_purple", "Q5": "silver_frame"}
        final = self.request("/api/complete", {"sessionId": sid, "answers": valid})
        self.assertEqual((final["resolvedBaseColor"], final["element_object"]), ("red_purple", "silver_frame"))
        self.assertEqual([e["type"] for e in self.request("/api/events")["events"][-2:]],
                         ["question_answered", "house_completed"])
        self.request("/api/birth", {**BIRTH, "sessionId": sid}, 409)

    def test_rejects_out_of_sequence_fields_and_foreign_objects(self):
        sid = self.request("/api/birth", BIRTH)["sessionId"]
        for q, values in [
            ("Q6", ANSWERS), ("Q5", {**ANSWERS, "Q7": "reading"}), ("Q2", {"Q2": "wood_open_hill"}),
            ("Q3", {"Q3": "recommended"}), ("Q2", {"Q2": "flat", "Q3": "white_ivory"}),
            ("Q5", {**ANSWERS, "Q5": "silver_frame"}),
            ("Q4", {"Q2": "flat", "Q3": "white_ivory", "Q4": "loft"}),
            ("Q2", {"Q2": {"value": "flat", "text": "직접 입력"}}), ("Q1", {}),
        ]:
            with self.subTest(q=q, values=values):
                self.progress(sid, q, values, 400)
        self.request("/api/complete", {"sessionId": sid, "answers": {"Q2": "flat"}}, 400)
        self.request("/api/complete", {"sessionId": "missing", "answers": ANSWERS}, 404)
        self.assertEqual(self.request("/api/events")["nextAfter"], 1)

    def test_click_previews_then_back_restore_confirmed_prefix_without_completing(self):
        sid = self.request("/api/birth", BIRTH)["sessionId"]

        def preview(qid, **kwargs):
            return self.request("/api/preview", {"sessionId": sid, "questionId": qid, **kwargs})

        self.assertEqual(preview("Q2", answers={"Q2": "gable"})["roof"], "gable")
        self.assertEqual(preview("Q2", answers={"Q2": "shed"})["roof"], "shed")
        self.assertNotIn("roof", preview("Q1", restore=True))
        prefix = {}
        for qid, answer in list(ANSWERS.items())[:-1]:
            prefix[qid] = answer
            self.progress(sid, qid, prefix)

        picked = preview("Q5", answers=ANSWERS)
        self.assertTrue(picked["preview"])
        self.assertEqual(picked["element_object"], "potted_plant")
        self.assertEqual(preview("Q5", answers={**ANSWERS, "Q5": "botanical_print"})["element_object"],
                         "botanical_print")
        self.assertEqual(self.server.exhibit.sessions[sid]["answers"], prefix)
        self.assertNotIn("element_object", preview("Q4", restore=True))
        self.assertNotIn("style", preview("Q3", restore=True))
        self.assertNotIn("resolvedBaseColor", preview("Q2", restore=True))
        self.assertNotIn("roof", preview("Q1", restore=True))
        self.assertTrue(all(event["type"] == "question_answered" for event in
                            self.request(f"/api/events?sessionId={sid}")["events"]))
        final = self.request("/api/complete", {"sessionId": sid, "answers": ANSWERS})
        self.assertEqual(final["type"], "house_completed")
        self.request("/api/preview", {"sessionId": sid, "questionId": "Q1", "restore": True}, 409)

    def test_restart_clears_preview_but_preserves_completed_event(self):
        sid = self.request("/api/birth", BIRTH)["sessionId"]
        final_payload = {"sessionId": sid, "answers": ANSWERS}
        completed = self.request("/api/complete", final_payload)
        reset = self.request("/api/reset", {"sessionId": sid})
        self.assertEqual((reset["type"], reset["questionId"]), ("question_answered", "Q1"))
        self.assertFalse({"roof", "base_color", "resolvedBaseColor", "style", "element_object"}.intersection(reset))
        self.assertEqual(self.request("/api/reset", {"sessionId": sid}), reset)
        self.assertEqual(self.request("/api/complete", final_payload), completed)
        events = self.request("/api/events")["events"]
        self.assertEqual(events[-2:], [completed, reset])

    def test_reset_blocks_stale_draft_updates_and_allows_a_new_experience(self):
        sid = self.request("/api/birth", BIRTH)["sessionId"]
        preview = {"sessionId": sid, "questionId": "Q2", "answers": {"Q2": "flat"}}
        self.request("/api/preview", preview)
        self.request("/api/reset", {"sessionId": sid})
        self.request("/api/preview", preview, 409)
        self.request("/api/progress", preview, 409)
        self.request("/api/birth", {**BIRTH, "sessionId": sid}, 409)
        self.request("/api/complete", {"sessionId": sid, "answers": ANSWERS}, 409)
        fresh = self.request("/api/birth", BIRTH)["sessionId"]
        self.assertNotEqual(fresh, sid)
        self.assertEqual(self.request("/api/reset", {"sessionId": "old-server-session"}), {"reset": True})
        self.assertEqual(self.request("/api/events")["events"][-1]["sessionId"], fresh)


if __name__ == "__main__":
    unittest.main()
