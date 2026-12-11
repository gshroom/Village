"""Birth date → four pillars and house element for the village prototype (KST)."""

from __future__ import annotations

import csv
import re
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from pathlib import Path

if __package__:
    from .config import ELEMENT_RULES
    from .vendor.korean_lunar_calendar import KoreanLunarCalendar
else:
    from config import ELEMENT_RULES
    from vendor.korean_lunar_calendar import KoreanLunarCalendar


ELEMENT_ORDER = tuple(ELEMENT_RULES["tiePriority"])
STEMS = "갑을병정무기경신임계"
BRANCHES = "자축인묘진사오미신유술해"
STEM_ELEMENTS = ("wood", "wood", "fire", "fire", "earth", "earth",
                 "metal", "metal", "water", "water")
BRANCH_ELEMENTS = ("water", "earth", "wood", "wood", "earth", "fire",
                   "fire", "earth", "metal", "metal", "earth", "water")
KST = timezone(timedelta(hours=9))
FIRST_DATE = date(1900, 1, 1)
LAST_DATE = date(2050, 12, 31)
TERMS_PATH = Path(__file__).resolve().parent / "data" / "solar_terms_kst.csv"


@lru_cache(maxsize=1)
def _solar_terms():
    with TERMS_PATH.open(encoding="utf-8", newline="") as file:
        rows = csv.reader(file)
        next(rows)
        return {int(year): terms for year, *terms in rows}


def _solar_birth(birth: dict) -> date:
    calendar = birth.get("calendar")
    if calendar not in ("solar", "lunar"):
        raise ValueError("양력 또는 음력을 선택해 주세요.")
    leap = birth.get("leapMonth", False)
    if not isinstance(leap, bool) or (calendar == "solar" and leap):
        raise ValueError("윤달은 음력 날짜에만 선택할 수 있어요.")
    value = birth.get("date")
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("생년월일을 YYYY-MM-DD 형식으로 입력해 주세요.")
    year, month, day = map(int, value.split("-"))
    if calendar == "lunar":
        lunar = KoreanLunarCalendar()
        if not lunar.setLunarDate(year, month, day, leap):
            raise ValueError("한국 음력 달력에서 해당 날짜를 찾을 수 없어요. 연·월·일과 윤달을 확인해 주세요.")
        # Version 0.3.1 may accept a nonexistent leap month and use its ordinary month.
        if lunar.isIntercalation != leap:
            raise ValueError("입력한 해의 해당 월에는 윤달이 없어요.")
        solar = date(lunar.solarYear, lunar.solarMonth, lunar.solarDay)
    else:
        try:
            solar = date(year, month, day)
        except ValueError:
            raise ValueError("존재하는 양력 날짜를 입력해 주세요.") from None
    if not FIRST_DATE <= solar <= LAST_DATE:
        raise ValueError("양력으로 환산한 1900년 1월 1일~2050년 12월 31일 범위를 지원해요.")
    if solar > datetime.now(KST).date():
        raise ValueError("생년월일은 오늘까지 입력할 수 있어요.")
    return solar


def _birth_time(value) -> time | None:
    if value is None:
        return None
    if not isinstance(value, str) or not re.fullmatch(r"([01][0-9]|2[0-3]):[0-5][0-9]", value):
        raise ValueError("태어난 시각을 24시간제 HH:MM으로 입력하거나 ‘모름’을 선택해 주세요.")
    return time.fromisoformat(value)


def analyze_birth(birth: dict) -> dict:
    """Interpret a Korean civil wall-clock birth; unknown time uses noon only for solar terms."""
    if not isinstance(birth, dict):
        raise ValueError("출생 정보를 입력해 주세요.")
    solar = _solar_birth(birth)
    clock = _birth_time(birth.get("time"))
    local_time = datetime.combine(solar, clock or time(12))
    term = _solar_terms()[solar.year][solar.month - 1]
    # One month-changing solar term per Gregorian month; February's is Ipchun.
    passed_term = local_time.strftime("%dT%H:%M") >= term
    count = solar.month - 1 + int(passed_term)
    cycle_year = solar.year if count >= 2 else solar.year - 1
    month_index = (count - 2) % 12
    year_stem = (cycle_year - 4) % 10

    # Same sexagenary epoch and month derivation as the earlier matcher.
    day_for_pillar = solar + timedelta(days=1) if clock and clock.hour == 23 else solar
    day_index = ((day_for_pillar - date(2000, 1, 1)).days + 54) % 60
    indices = {
        "year": (year_stem, (cycle_year - 4) % 12),
        "month": ((year_stem % 5 * 2 + 2 + month_index) % 10, (2 + month_index) % 12),
        "day": (day_index % 10, day_index % 12),
    }
    if clock is not None:
        hour_branch = ((clock.hour + 1) // 2) % 12
        indices["hour"] = ((day_index % 5 * 2 + hour_branch) % 10, hour_branch)

    counts = dict.fromkeys(ELEMENT_ORDER, 0)
    pillars = {"hour": None}
    for key, (stem, branch) in indices.items():
        pillars[key] = STEMS[stem] + BRANCHES[branch]
        counts[STEM_ELEMENTS[stem]] += 1
        counts[BRANCH_ELEMENTS[branch]] += 1
    low, high = min(counts.values()), max(counts.values())
    least = [element for element in ELEMENT_ORDER if counts[element] == low]
    most = [element for element in ELEMENT_ORDER if counts[element] == high]
    character = most[0]
    complement = least[0]
    return {
        "solarDate": solar.isoformat(),
        "timeKnown": clock is not None,
        "termDayTimeUnknown": clock is None and solar.day == int(term[:2]),
        "pillars": pillars,
        "counts": counts,
        "leastElements": least,
        "dominantElements": most,
        "characterElement": character,
        "complementElement": complement,
        "houseElement": complement,
        "villageId": complement,
        "dominantElement": character,
    }
