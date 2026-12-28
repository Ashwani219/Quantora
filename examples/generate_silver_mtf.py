"""Write the two-session synthetic Silver CSV used by the dashboard."""
import csv
import sys
from datetime import datetime, timedelta


def main():
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(("timestamp", "open", "high", "low", "close", "volume"))
    for day in range(2):
        start = datetime(2026, 1, 5 + day, 9)
        for minute in range(870):
            opening = 94000 - minute if day == 0 else 93130 + 3 * minute
            closing = opening - 1 if day == 0 else opening + 3
            stamp = (start + timedelta(minutes=minute)).isoformat(sep=" ", timespec="minutes")
            writer.writerow((stamp, opening, max(opening, closing) + 1,
                             min(opening, closing) - 1, closing, 1))


if __name__ == "__main__":
    main()
