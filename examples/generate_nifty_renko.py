"""Generate the fictional 3-minute NIFTY Renko options example."""

import csv
from datetime import datetime, timedelta
from pathlib import Path


def generate(directory):
    start = datetime(2026, 1, 5, 9, 15)
    strikes = (25350, 25400, 25450)
    expiries = ("2026-01-06", "2026-01-13")
    with (
        (directory / "nifty_renko_underlying.csv").open("w", newline="", encoding="utf-8") as spot,
        (directory / "nifty_renko_premiums.csv").open("w", newline="", encoding="utf-8") as premiums,
    ):
        u = csv.writer(spot, lineterminator="\n")
        p = csv.writer(premiums, lineterminator="\n")
        u.writerow(("timestamp", "open", "high", "low", "close", "volume"))
        p.writerow(("timestamp", "symbol", "expiry", "expiry_type", "strike", "right",
                    "open", "high", "low", "close"))
        price = 25400
        for i in range(121):
            stamp = start + timedelta(minutes=3 * i)
            timestamp = stamp.isoformat(sep=" ", timespec="minutes")
            close = {1: 25432, 2: 25372}.get(i, price)
            u.writerow((timestamp, price, max(price, close) + 1, min(price, close) - 1, close, 100))
            price = close
            for j, expiry in enumerate(expiries):
                for k, strike in enumerate(strikes):
                    for right in ("CE", "PE"):
                        quote = 90 + 25 * j + (k - 1) * (7 if right == "PE" else -7)
                        if j == 0:
                            quote = {
                                (2, 25450, "CE"): 82,
                                (3, 25450, "CE"): 73,
                                (3, 25350, "PE"): 109,
                                (120, 25350, "PE"): 133,
                            }.get((i, strike, right), quote)
                        p.writerow((timestamp, "NIFTY", expiry, "weekly", strike,
                                    right, quote, quote + 5, quote - 1, quote + 4))


if __name__ == "__main__":
    generate(Path(__file__).resolve().parent)
