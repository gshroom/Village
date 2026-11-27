"""Rebuild the offline 12 solar-term boundaries. Development only: astronomy-engine==2.1.19."""

import csv
from datetime import timedelta
from pathlib import Path

from astronomy import SearchSunLongitude, Time


def main():
    destination = Path(__file__).resolve().parents[1] / "data" / "solar_terms_kst.csv"
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(["year", "소한", "입춘", "경칩", "청명", "입하", "망종",
                         "소서", "입추", "백로", "한로", "입동", "대설"])
        for year in range(1900, 2051):
            terms = []
            for month in range(1, 13):
                target = (285 + 30 * (month - 1)) % 360
                start = Time.Make(year, month, 1, 0, 0, 0)
                instant = SearchSunLongitude(target, start, 12)
                if instant is None:
                    raise RuntimeError(f"Could not locate solar term in {year}-{month:02}")
                # Local almanacs publish minute precision; round before formatting.
                rounded = instant.Utc() + timedelta(hours=9, seconds=30)
                terms.append(rounded.strftime("%dT%H:%M"))
            writer.writerow([year, *terms])


if __name__ == "__main__":
    main()
