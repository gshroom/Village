import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from birth import _solar_terms, analyze_birth


def calculate(day, clock=None, calendar="solar", leap=False):
    return analyze_birth({"calendar": calendar, "date": day, "leapMonth": leap, "time": clock})


class BirthTests(unittest.TestCase):
    def test_korean_lunar_calendar_examples(self):
        # Official 2024 and 2025 almanacs; the last two are the library author's examples.
        fixtures = [
            ("2024-01-01", False, "2024-02-10"),
            ("2024-02-30", False, "2024-04-08"),
            ("2025-06-01", False, "2025-06-25"),
            ("2025-06-01", True, "2025-07-25"),
            ("2017-05-01", True, "2017-06-24"),
            ("1956-01-21", False, "1956-03-03"),
        ]
        for lunar, leap, solar in fixtures:
            with self.subTest(lunar=lunar, leap=leap):
                result = calculate(lunar, "08:15", "lunar", leap)
                self.assertEqual(result["solarDate"], solar)
                self.assertEqual(result, calculate(solar, "08:15"))

    def test_unknown_time_counts_and_tie_break(self):
        result = calculate("2024-02-10")
        self.assertEqual(result["pillars"], {"year":"갑진", "month":"병인", "day":"갑진", "hour":None})
        self.assertEqual(result["counts"], {"wood":3, "fire":1, "earth":2, "metal":0, "water":0})
        self.assertEqual(result["characterElement"], "wood")
        self.assertEqual(result["leastElements"], ["metal", "water"])
        self.assertEqual(result["houseElement"], "metal")
        self.assertFalse(result["timeKnown"])
        tied = calculate("2000-04-05")
        self.assertEqual(tied["counts"], {"wood":0, "fire":1, "earth":2, "metal":2, "water":1})
        self.assertEqual((tied["characterElement"], tied["houseElement"], tied["villageId"]),
                         ("earth", "wood", "wood"))

    def test_all_five_complements_route_to_matching_village(self):
        for day, character, house in [
            ("1990-01-01", "fire", "metal"), ("1990-01-03", "earth", "wood"),
            ("1990-01-19", "earth", "water"), ("1990-02-06", "wood", "fire"),
            ("1990-06-06", "wood", "earth"),
        ]:
            with self.subTest(day=day):
                result = calculate(day, "08:00")
                self.assertEqual((result["characterElement"], result["houseElement"], result["villageId"]),
                                 (character, house, house))
                self.assertEqual(result["complementElement"], house)
                self.assertEqual(result["counts"][house], min(result["counts"].values()))

    def test_known_hour_adds_two_elements(self):
        result = calculate("2024-02-10", "12:00")
        self.assertEqual(result["pillars"]["hour"], "경오")
        self.assertEqual(result["counts"], {"wood":3, "fire":2, "earth":2, "metal":1, "water":0})
        self.assertEqual(result["houseElement"], "water")
        self.assertTrue(result["timeKnown"])
        tied = calculate("2024-01-01", "22:59")
        self.assertEqual(tied["counts"]["wood"], tied["counts"]["water"])
        self.assertEqual(tied["characterElement"], "wood")

    def test_term_minute_boundary_and_noon_fallback(self):
        previous = calculate("2024-02-04", "17:26")["pillars"]
        entered = calculate("2024-02-04", "17:27")["pillars"]
        self.assertEqual((previous["year"], previous["month"]), ("계묘", "을축"))
        self.assertEqual((entered["year"], entered["month"]), ("갑진", "병인"))
        self.assertEqual(previous["day"], entered["day"])
        unknown = calculate("2024-02-04")
        self.assertTrue(unknown["termDayTimeUnknown"])
        self.assertEqual(unknown["pillars"]["year"], previous["year"])

    def test_twelve_month_boundaries_against_kasi_2024(self):
        # KASI 2024 almanac publishes rounded minutes. Ephemerides may differ by 1 min.
        reference = ["06T05:49", "04T17:27", "05T11:23", "04T16:02", "05T09:10", "05T13:10",
                     "06T23:20", "07T09:09", "07T12:11", "08T04:00", "07T07:20", "07T00:17"]
        self.assertEqual(len(_solar_terms()[2024]), 12)
        for month, (observed, expected) in enumerate(zip(_solar_terms()[2024], reference), 1):
            parse = lambda s: datetime.fromisoformat(f"2024-{month:02}-{s}")
            self.assertLessEqual(abs((parse(observed) - parse(expected)).total_seconds()), 60)

    def test_zishi_rolls_over_at_23(self):
        before = calculate("2024-01-01", "22:59")["pillars"]
        after = calculate("2024-01-01", "23:00")["pillars"]
        self.assertEqual((before["day"], before["hour"]), ("갑자", "을해"))
        self.assertEqual((after["day"], after["hour"]), ("을축", "병자"))
        self.assertEqual(after, calculate("2024-01-02", "00:00")["pillars"])
        self.assertEqual(calculate("2024-01-02", "01:00")["pillars"]["hour"], "정축")

    def test_invalid_input(self):
        for day, clock, calendar, leap in [
            ("2024-04-01", None, "lunar", True),  # nonexistent leap month
            ("2025-06-30", None, "lunar", True),  # 29 days in leap June
            ("2024-02-30", None, "solar", False),
            ("2024-02-20", "24:00", "solar", False),
            ("2024-02-20", "07:65", "solar", False),
            ("2024-02-20", None, "other", False),
            ("2024-02-20", None, "solar", True),
            ("2024-02-20", None, "lunar", "false"),
            ("2024-1-3", None, "solar", False),
            ("1899-12-31", None, "solar", False),
            ("2099-01-01", None, "solar", False),
        ]:
            with self.subTest(day=day, clock=clock, calendar=calendar, leap=leap):
                with self.assertRaises(ValueError):
                    calculate(day, clock, calendar, leap)


if __name__ == "__main__":
    unittest.main()
