"""Check the exhibition's published tag mappings against completed visitor events."""

import sys
import unittest
from itertools import product
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import CONTENT
from server import Exhibit


# The expected tags come from the team's question sheet. Dates use the solar calendar
# and an unknown birth time so each case enters its intended village through Q1.
VILLAGES = {
    "wood": ("2000-06-13", ("forest_lane", "pine_clearing", "treetop_hill")),
    "fire": ("2000-02-26", ("lantern_lane", "brick_square", "sunset_ridge")),
    "earth": ("2000-06-16", ("field_lane", "stone_wall_plot", "terrace_hill")),
    "metal": ("2000-04-05", ("market_lane", "silver_rock_clearing", "village_hill")),
    "water": ("2000-01-03", ("bridge_lane", "reed_bank", "lake_hill")),
}
STYLES = ("modern", "vintage", "natural", "future")
ACTIVITIES = {
    "music": {"piano": "keyboard_setup", "strings": "string_setup",
              "drums": "drum_setup", "custom_instrument": "custom_music_space"},
    "cooking": {"recipe": "prep_counter", "baking": "baking_station", "hosting": "dining_setup"},
    "art": {"drawing": "drawing_desk", "easel": "easel_corner", "craft": "craft_table"},
    "reading": {"notes": "reading_desk", "armchair": "reading_chair", "lying_down": "reading_daybed"},
    "gaming": {"pc": "pc_desk", "console": "console_setup", "board": "game_table"},
    "media": {"headphones": "headphone_corner", "speakers": "listening_setup", "movie": "movie_setup"},
    "other": {"custom": "custom_hobby_space"},
}
ANSWERS = {
    "Q2": "silver_rock_clearing", "Q3": "loft", "Q4": "gable", "Q5": "patio",
    "Q6": "cooking", "Q6-1": "baking", "Q7": "living",
    "Q8": "natural", "Q9": "wood", "Q10": "함께 빵을 나누는 아침",
}


class ExhibitionCombinationTests(unittest.TestCase):
    def setUp(self):
        self.exhibit = Exhibit()
        self.questions = {q["id"]: q for c in CONTENT["categories"] for q in c["questions"]}

    def complete(self, day, answers):
        visitor = self.exhibit.start({"calendar": "solar", "date": day, "time": None})
        return self.exhibit.submit({"sessionId": visitor["sessionId"], "answers": answers}, final=True)

    def test_village_sites_and_interior_keys(self):
        site_options = self.questions["Q2"]["optionsByVillage"]
        self.assertEqual(site_options.keys(), VILLAGES.keys())
        self.assertCountEqual([o["value"] for o in self.questions["Q8"]["options"]], STYLES)
        for village, (day, sites) in VILLAGES.items():
            self.assertCountEqual([o["value"] for o in site_options[village]], sites)
            for site, style in product(sites, STYLES):
                with self.subTest(village=village, site=site, style=style):
                    event = self.complete(day, {**ANSWERS, "Q2": site, "Q8": style})
                    self.assertEqual((event["houseElement"], event["villageId"], event["site"]),
                                     (village, village, site))
                    self.assertEqual((event["style"], event["resultKey"]), (style, f"{village}_{style}"))

    def test_hobby_activity_features(self):
        activity_options = self.questions["Q6-1"]["optionsByHobby"]
        self.assertCountEqual([o["value"] for o in self.questions["Q6"]["options"]], ACTIVITIES.keys())
        self.assertEqual(activity_options.keys(), ACTIVITIES.keys())
        for group, activities in ACTIVITIES.items():
            self.assertCountEqual([o["value"] for o in activity_options[group]], activities.keys())
            for activity, feature in activities.items():
                with self.subTest(group=group, activity=activity):
                    text = {"custom": "뜨개질", "custom_instrument": "칼림바"}.get(activity)
                    answer = {"value": activity, "text": text} if text else activity
                    event = self.complete("2000-04-05", {**ANSWERS, "Q6": group, "Q6-1": answer})
                    self.assertEqual((event["hobby_group"], event["hobby_activity"], event["hobby_feature"]),
                                     (group, activity, feature))
                    if text:
                        self.assertEqual(event["hobby_text"], text)
                    else:
                        self.assertNotIn("hobby_text", event)


if __name__ == "__main__":
    unittest.main()
