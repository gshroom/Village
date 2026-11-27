"""Exercise the same HTTP routes used by the mobile site and the Unity feed."""

import json
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path
from threading import Thread

PROJECT = Path(__file__).resolve().parents[1]
SAMPLES = PROJECT.parent / "unity_samples"
sys.path.insert(0, str(PROJECT))
from server import ExhibitServer


STAGES = [
    ("identity_site", ["Q2"]),
    ("exterior", ["Q3", "Q4", "Q5"]),
    ("living", ["Q6", "Q6-1", "Q7"]),
    ("interior", ["Q8", "Q9"]),
    ("scene", ["Q10"]),
]
FIRST = {
    "Q2": "silver_rock_clearing", "Q3": "loft", "Q4": "gable", "Q5": "patio",
    "Q6": "cooking", "Q6-1": "baking", "Q7": "living", "Q8": "natural",
    "Q9": "wood", "Q10": "주말 아침, 거실에서 갓 구운 빵을 나누고 싶어요.",
}
SECOND = {
    "Q2": "silver_rock_clearing", "Q3": "single", "Q4": "flat", "Q5": "garden",
    "Q6": "reading", "Q6-1": "armchair", "Q7": "hobby", "Q8": "vintage",
    "Q9": "fabric", "Q10": "비 오는 저녁, 안락의자에서 책을 한 권 끝까지 읽고 싶어요.",
}


def sample(filename):
    return json.loads((SAMPLES / filename).read_text(encoding="utf-8"))


class ExhibitionHttpTests(unittest.TestCase):
    def setUp(self):
        self.server = ExhibitServer(("127.0.0.1", 0))
        self.worker = Thread(
            target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        self.worker.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.worker.join()

    def request(self, path, data=None, *, expect=200):
        conn = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        try:
            if data is None:
                conn.request("GET", path)
            else:
                conn.request("POST", path, json.dumps(data), {"Content-Type": "application/json"})
            response = conn.getresponse()
            body = response.read()
            self.assertEqual(response.status, expect, f"{path} {body[:300]!r}")
            return json.loads(body) if "json" in response.getheader("Content-Type", "") else body
        finally:
            conn.close()

    def start(self):
        result = self.request("/api/birth", {"calendar": "solar", "date": "2000-04-05", "time": None})
        self.assertEqual((result["characterElement"], result["houseElement"], result["villageId"]),
                         ("earth", "metal", "metal"))
        return result["sessionId"]

    def test_question_previews_replace_draft_and_preserve_event_feed(self):
        self.assertEqual(self.request("/api/preview"), {"preview": None})
        session_id = self.start()
        birth = self.request("/api/preview")["preview"]
        self.assertEqual((birth["questionId"], birth["villageId"]), ("Q1", "metal"))
        answers = {}

        def preview(question, changes):
            answers.update(changes)
            payload = {"sessionId": session_id, "questionId": question, "answers": answers}
            reply = self.request("/api/preview", payload)
            state = self.request("/api/preview")["preview"]
            self.assertEqual(state["revision"], reply["revision"])
            self.assertEqual(state["questionId"], question)
            self.assertEqual(self.request("/api/preview", payload), reply)
            return state

        fields = {"Q2": "site", "Q3": "floors", "Q4": "roof", "Q5": "yard",
                  "Q6": "hobby_group", "Q6-1": "hobby_activity", "Q7": "space_priority",
                  "Q8": "style", "Q9": "material", "Q10": "scene_text"}
        revision = birth["revision"]
        for question, field in fields.items():
            current = preview(question, {question: FIRST[question]})
            self.assertEqual(current[field], FIRST[question])
            self.assertGreater(current["revision"], revision)
            revision = current["revision"]
        self.assertEqual(current["resultKey"], "metal_natural")
        self.assertEqual(current["hobby_feature"], "baking_station")
        del answers["Q6-1"]
        changed = preview("Q6", {"Q6": "reading"})
        self.assertNotIn("hobby_feature", changed)
        self.assertEqual(preview("Q6-1", {"Q6-1": "armchair"})["hobby_feature"], "reading_chair")
        self.assertEqual(preview("Q10", {"Q10": ""})["scene_text"], "")
        self.assertEqual(self.request("/api/events?after=0"), {"events": [], "nextAfter": 0})

        final = self.request("/api/complete", {"sessionId": session_id, "answers": FIRST})
        current = self.request("/api/preview")["preview"]
        self.assertEqual((current["type"], current["scene_text"], current["sequence"]),
                         ("house_completed", FIRST["Q10"], final["sequence"]))
        self.request("/api/preview", {"sessionId": session_id, "questionId": "Q3", "answers": answers}, expect=409)
        self.assertEqual(self.request("/api/preview")["preview"], current)

    def test_both_sample_visitors_and_replay(self):
        session_aliases = {}
        for index, (answers, filename) in enumerate([
            (FIRST, "01_first_visitor.json"), (SECOND, "02_same_site.json"),
        ]):
            sid = self.start()
            self.assertNotIn(sid, session_aliases)
            recorded = sample(filename)
            recorded_id = recorded["events"][0]["sessionId"]
            self.assertTrue(recorded_id)
            self.assertNotIn(recorded_id, session_aliases.values())
            session_aliases[sid] = recorded_id
            partial = {}
            for stage, questions in STAGES:
                partial.update({qid: answers[qid] for qid in questions})
                payload = {"sessionId": sid, "categoryId": stage, "answers": partial}
                reply = self.request("/api/progress", payload)
                self.assertEqual(reply, self.request("/api/progress", payload))
            complete = {"sessionId": sid, "answers": answers}
            # Two overlapping retries must give the same event without adding a third house.
            with ThreadPoolExecutor(max_workers=2) as pool:
                replies = list(pool.map(lambda _: self.request("/api/complete", complete), range(2)))
            self.assertEqual(replies[0], replies[1])
            feed = self.request(f"/api/events?after={index * 6}")
            for event in feed["events"]:
                self.assertEqual(event["sessionId"], sid)
                event["sessionId"] = session_aliases[sid]
            self.assertEqual(feed, recorded)

        replay = self.request("/api/events?after=11")
        replay["events"][0]["sessionId"] = session_aliases[replay["events"][0]["sessionId"]]
        self.assertEqual(replay, sample("03_replay.json"))
        self.assertEqual(self.request("/api/events?after=12"), {"events": [], "nextAfter": 12})
        houses = [event for event in self.request("/api/events?after=0")["events"]
                  if event["type"] == "house_completed"]
        self.assertEqual(len(houses), 2)
        self.assertEqual({(e["villageId"], e["site"]) for e in houses}, {("metal", "silver_rock_clearing")})
        self.assertEqual(len({e["sessionId"] for e in houses}), 2)

    def test_validation_and_hobby_revision(self):
        sid = self.start()
        invalid = [
            {**FIRST, "Q2": "forest_lane"},
            {**FIRST, "Q6": "reading"},
            {**FIRST, "Q6-1": {"value": "baking", "text": "악기"}},
            {**FIRST, "Q6": "other", "Q6-1": {"value": "custom", "text": "꿈" * 21}},
            {**FIRST, "Q6": "other", "Q6-1": {"value": "custom", "text": "  "}},
            {**FIRST, "Q10": "별" * 51},
            {**FIRST, "Q13": "이전 질문"},
        ]
        for answers in invalid:
            with self.subTest(answers=answers):
                self.request("/api/complete", {"sessionId": sid, "answers": answers}, expect=400)
        self.assertEqual(self.request("/api/events?after=0"), {"events": [], "nextAfter": 0})
        living = {qid: FIRST[qid] for _, questions in STAGES[:3] for qid in questions}
        for group, activity, feature in [
            ("other", "custom", "custom_hobby_space"),
            ("music", "custom_instrument", "custom_music_space"),
        ]:
            custom = {**living, "Q6": group, "Q6-1": {"value": activity, "text": "별" * 20}}
            reply = self.request("/api/progress", {"sessionId": sid, "categoryId": "living",
                                                   "answers": custom})
            self.assertEqual((reply["hobby_feature"], reply["hobby_text"]), (feature, "별" * 20))
        reading = {**living, "Q6": "reading", "Q6-1": "armchair"}
        reply = self.request("/api/progress", {"sessionId": sid, "categoryId": "living",
                                               "answers": reading})
        self.assertEqual((reply["hobby_activity"], reply["hobby_feature"]), ("armchair", "reading_chair"))
        self.assertNotIn("hobby_text", reply)
        self.assertNotIn("scene_text", reply)
        final = self.request("/api/complete", {"sessionId": sid, "answers": {**FIRST, "Q10": "별" * 50}})
        self.assertEqual(final["scene_text"], "별" * 50)

    def test_birth_edit_keeps_session_and_moves_site_to_new_village(self):
        sid = self.start()
        other = self.start()
        site = {"sessionId": sid, "categoryId": "identity_site", "answers": {"Q2": "market_lane"}}
        old_stage = self.request("/api/progress", site)
        self.assertEqual((old_stage["villageId"], old_stage["site"]), ("metal", "market_lane"))

        birth = {"calendar": "solar", "date": "2000-02-26", "time": None, "sessionId": sid}
        updated = self.request("/api/birth", birth)
        self.assertEqual((updated["sessionId"], updated["characterElement"], updated["villageId"]),
                         (sid, "wood", "fire"))
        self.request("/api/progress", site, expect=400)
        revised = self.request("/api/progress", {**site, "answers": {"Q2": "lantern_lane"}})
        self.assertEqual((revised["sessionId"], revised["villageId"], revised["site"]),
                         (sid, "fire", "lantern_lane"))
        complete = self.request("/api/complete", {"sessionId": sid, "answers": {**FIRST, "Q2": "lantern_lane"}})
        self.assertEqual((complete["type"], complete["resultKey"]), ("house_completed", "fire_natural"))
        query = "/api/events?after=" + str(old_stage["sequence"]) + "&sessionId="
        changed = self.request(query + sid)["events"]
        self.assertIn(revised, changed)
        self.assertEqual(changed[-1], complete)
        self.assertEqual(self.request(query + other)["events"], [])
        self.request("/api/birth", birth, expect=409)
        self.request("/api/birth", {**birth, "sessionId": "unknown-session"}, expect=404)

    def test_config_and_browser_entry(self):
        cfg = self.request("/api/config")
        reference = json.loads((PROJECT.parent / "question_tags.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg, {**reference, "customTextLimit": 20})
        self.assertEqual([c["id"] for c in cfg["categories"]], [name for name, _ in STAGES])
        self.assertEqual([q["id"] for c in cfg["categories"] for q in c["questions"]],
                         ["Q1"] + [qid for _, questions in STAGES for qid in questions])
        page = self.request("/").decode("utf-8")
        self.assertIn("app.js", page)
        self.assertIn("styles.css", page)
        self.assertGreater(len(self.request("/app.js")), 0)
        self.assertGreater(len(self.request("/styles.css")), 0)


if __name__ == "__main__":
    unittest.main()
