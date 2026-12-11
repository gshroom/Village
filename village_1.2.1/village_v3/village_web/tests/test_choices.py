"""The five-question proposal must reach Unity with the same choices and meanings."""
import sys
import unittest
from itertools import product
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import CONTENT
from server import Exhibit


ROOFS = {"gable": "세모지붕 집", "flat": "반듯한 네모 집", "shed": "한쪽으로 기운 지붕 집"}
COLORS = {
    "recommended": "추천색을 기본색으로 사용", "white_ivory": "흰색·아이보리",
    "gray_black": "회색·검정", "beige_brown": "베이지·갈색",
    "blue_green": "청색·녹색", "red_purple": "붉은색·보라색",
}
STYLES = {"modern": "모던", "vintage": "빈티지", "natural": "내추럴", "future": "미래도시"}
THEMES = {
    "wood": ("2000-04-05", "teal", {"potted_plant": "화분", "wood_ornament": "목재 장식품", "botanical_print": "식물 그림"}),
    "fire": ("2000-02-11", "vermilion", {"red_lamp": "붉은 조명", "candle": "캔들", "sun_print": "태양 그림"}),
    "earth": ("2001-02-06", "ochre", {"pottery": "도자기", "ochre_vase": "황토색 화병", "stone_ornament": "돌 장식품"}),
    "metal": ("2000-01-01", "silver_gray", {"metal_clock": "금속 시계", "silver_frame": "은색 액자", "metal_sculpture": "금속 조형물"}),
    "water": ("2000-01-13", "ink_navy", {"small_fountain": "작은 분수", "aquarium": "어항", "wave_print": "물결 그림"}),
}


class ChoiceTests(unittest.TestCase):
    def test_pdf_choices_and_unity_values(self):
        qs = [q for category in CONTENT["categories"] for q in category["questions"]]
        self.assertEqual([q["id"] for q in qs], ["Q1", "Q2", "Q3", "Q4", "Q5"])
        self.assertEqual([q["field"] for q in qs[1:]], ["roof", "base_color", "style", "element_object"])
        self.assertEqual(qs[0]["type"], "birth")
        for q, expected in zip(qs[1:4], (ROOFS, COLORS, STYLES)):
            self.assertEqual([(o["value"], o["label"]) for o in q["options"]], list(expected.items()))
        by_theme = qs[4]["optionsByElement"]
        self.assertEqual(by_theme.keys(), THEMES.keys())
        for theme, (_, _, expected) in THEMES.items():
            self.assertEqual([(o["value"], o["label"]) for o in by_theme[theme]], list(expected.items()))

    def test_all_1080_houses(self):
        for theme, (day, theme_color, objects) in THEMES.items():
            for roof, base, style, item in product(ROOFS, COLORS, STYLES, objects):
                with self.subTest(theme=theme, roof=roof, base=base, style=style, item=item):
                    show = Exhibit()
                    visitor = show.start({"calendar": "solar", "date": day, "time": None})
                    answers = {"Q2": roof, "Q3": base, "Q4": style, "Q5": item}
                    final = show.submit({"sessionId": visitor["sessionId"], "answers": answers}, final=True)
                    self.assertEqual(final["complementElement"], theme)
                    self.assertEqual(final["complementColor"], theme_color)
                    self.assertEqual(final["representativeColor"], THEMES[final["characterElement"]][1])
                    expected = final["recommendedColor"] if base == "recommended" else base
                    self.assertEqual(final["resolvedBaseColor"], expected)
                    self.assertEqual((final["roof"], final["base_color"], final["style"], final["element_object"]),
                                     (roof, base, style, item))
                    self.assertEqual(final["resultKey"], f"{theme}_{style}")
                    self.assertEqual(final["type"], "house_completed")

    def test_recommendation_source_only_changes_the_suggested_color(self):
        for basis, expected in [("representative", "ochre"), ("complement", "teal")]:
            with self.subTest(basis=basis), patch.dict(CONTENT, recommendationBasis=basis):
                show = Exhibit()
                profile = show.start({"calendar": "solar", "date": "2000-04-05", "time": None})
                self.assertEqual(profile["recommendedColor"], expected)
                self.assertEqual(profile["recommendationBasis"], basis)
                for choice in ("recommended", "white_ivory"):
                    event = show.submit({"sessionId": profile["sessionId"], "questionId": "Q3",
                                         "answers": {"Q2": "gable", "Q3": choice}})
                    self.assertEqual(event["resolvedBaseColor"], expected if choice == "recommended" else choice)
                    self.assertEqual((event["representativeColor"], event["complementColor"]), ("ochre", "teal"))


if __name__ == "__main__":
    unittest.main()
