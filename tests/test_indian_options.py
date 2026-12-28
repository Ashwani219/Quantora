import csv
from datetime import datetime, timezone
import io
from pathlib import Path
import unittest

from quantforge.india import IST
from quantforge.indian_options import TEMPLATES, run_options


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
UNDERLYING = (EXAMPLES / "nifty_options_underlying.csv").read_text()
OPTIONS = (EXAMPLES / "nifty_option_premiums.csv").read_text()
CONFIG = {"symbol": "NIFTY", "interval": 50, "lot_size": 25, "offset_points": 75}


def transform(text, edit):
    input_rows = csv.DictReader(io.StringIO(text))
    out = io.StringIO()
    writer = csv.DictWriter(out, input_rows.fieldnames)
    writer.writeheader()
    for row in input_rows:
        if edit(row) is not False:
            writer.writerow(row)
    return out.getvalue()


def stamp(row, clock):
    return row["timestamp"][11:16] == clock


def edit_price(row, *, op=None, close=None):
    if op is not None:
        row["open"] = str(op)
    if close is not None:
        row["close"] = str(close)
    row["low"] = str(min(float(row[k]) for k in ("low", "open", "close")))
    row["high"] = str(max(float(row[k]) for k in ("high", "open", "close")))


class IndianOptionsTests(unittest.TestCase):
    def run_case(self, underlying=UNDERLYING, quotes=OPTIONS, **settings):
        return run_options(underlying, quotes, CONFIG | settings)

    def test_straddle_and_result_reconciliation(self):
        r = self.run_case()
        self.assertEqual([x["pnl"] for x in r["cycles"]], [-625, 1375])
        self.assertEqual([x["strike"] for x in r["trades"]], [25400, 25400, 25500, 25500])
        self.assertEqual(r["metrics"]["net_pnl"], 750)
        self.assertEqual(sum(row["pnl"] for row in r["by_leg"]), 750)
        self.assertEqual(r["metrics"]["profit_factor"], 2.2)
        self.assertEqual(r["metrics"]["win_rate"], 50)
        self.assertEqual(r["metrics"]["max_drawdown"], 675)
        self.assertEqual(r["daily"], [{"period": "2025-01-06", "pnl": 750, "trades": 2}])
        self.assertEqual(r["monthly"][0]["pnl"], 750)
        self.assertEqual(r["equity"][-1]["pnl"], 750)
        self.assertEqual(len(list(csv.DictReader(io.StringIO(r["trade_csv"])))), 4)
        a, = r["adjustments"]
        self.assertEqual(a["signal_time"][11:16], "09:31")
        self.assertEqual(a["timestamp"][11:16], "09:32")

    def test_reentry_cannot_use_trigger_bar_close_for_fill(self):
        def mutate(row):
            if stamp(row, "09:31"):
                edit_price(row, op=5, close=5)
        r = self.run_case(quotes=transform(OPTIONS, mutate))
        self.assertEqual([x["pnl"] for x in r["cycles"]], [-625, 1375])
        self.assertEqual(r["adjustments"][0]["timestamp"][11:16], "09:32")

    def test_fresh_atm_does_not_see_execution_bar_close(self):
        def mutate(row):
            if stamp(row, "09:32"):
                edit_price(row, close=25640)
        r = self.run_case(underlying=transform(UNDERLYING, mutate))
        self.assertEqual([x["strike"] for x in r["trades"]], [25400, 25400, 25500, 25500])

    def test_atomically_skip_adjustment_if_replacement_is_missing(self):
        def mutate(row):
            return not (stamp(row, "09:32") and row["strike"] == "25500" and
                        row["right"] == "PE" and row["expiry"] == "2025-01-09")
        r = self.run_case(quotes=transform(OPTIONS, mutate))
        self.assertFalse(r["adjustments"])
        self.assertEqual(len(r["trades"]), 2)
        self.assertTrue(all(t["reason"] == "square_off" and t["strike"] == 25400 for t in r["trades"]))
        self.assertTrue(any("Pending order deferred" in w for w in r["warnings"]))

    def test_missing_square_off_is_partial_never_an_invented_fill(self):
        def mutate(row):
            return not (stamp(row, "15:20") and row["strike"] == "25500" and
                        row["right"] == "PE" and row["expiry"] == "2025-01-09")
        r = self.run_case(quotes=transform(OPTIONS, mutate))
        self.assertFalse(r["metrics"]["complete"])
        self.assertEqual(len(r["open_legs"]), 2)
        self.assertEqual(r["metrics"]["net_pnl"], -625)
        self.assertEqual(len(r["trades"]), 2)

    def test_missing_underlying_at_square_off_can_still_exit(self):
        under = transform(UNDERLYING, lambda r: not stamp(r, "15:20"))
        self.assertEqual(self.run_case(underlying=under)["metrics"]["net_pnl"], 750)

    def test_expiry_is_sorted_historically_and_filters_selected_date(self):
        for mode, expiry in (
            ("current_weekly", "2025-01-09"), ("next_weekly", "2025-01-16"),
            ("current_monthly", "2025-01-30"), ("next_monthly", "2025-02-27"),
        ):
            with self.subTest(mode=mode):
                r = self.run_case(expiry_mode=mode, max_reentries=0)
                self.assertEqual({x["expiry"] for x in r["trades"]}, {expiry})
        self.assertEqual(self.run_case(expiry_mode="custom", expiry="2025-01-16", min_dte=10,
                                       max_dte=10)["trades"][0]["expiry"], "2025-01-16")
        self.assertFalse(self.run_case(expiry_mode="current_weekly", min_dte=5)["trades"])

    def test_future_expiry_rows_cannot_change_earlier_selection(self):
        def mutate(row):
            if row["expiry"] == "2025-01-09":
                if not stamp(row, "15:20"):
                    return False
                row["expiry"] = "2025-01-07"
        r = self.run_case(quotes=transform(OPTIONS, mutate), max_reentries=0)
        self.assertEqual({t["expiry"] for t in r["trades"]}, {"2025-01-16"})

    def test_offset_timestamp_normalizes_to_ist(self):
        def convert(row):
            t = datetime.fromisoformat(row["timestamp"])
            row["timestamp"] = t.replace(tzinfo=t.tzinfo or IST).astimezone(timezone.utc).isoformat()
        r = self.run_case(quotes=transform(OPTIONS, convert))
        self.assertEqual(r["metrics"]["net_pnl"], 750)
        self.assertEqual(sum(row["pnl"] for row in r["by_leg"]), 750)

    def test_reference_futures_is_filtered(self):
        r = self.run_case(reference="futures")
        self.assertEqual([t["strike"] for t in r["trades"]], [25450, 25450, 25500, 25500])
        under = transform(UNDERLYING, lambda row: row["reference"] == "futures")
        with self.assertRaisesRegex(ValueError, "No underlying"):
            self.run_case(underlying=under)

    def test_template_and_put_moneyness(self):
        for template in TEMPLATES:
            with self.subTest(template=template):
                r = self.run_case(template=template, max_reentries=0)
                self.assertEqual(len(r["trades"]), len(TEMPLATES[template]))
        rows = self.run_case(template="short_strangle", max_reentries=0)["trades"]
        self.assertEqual([(t["right"], t["strike"]) for t in rows], [("CE", 25450), ("PE", 25350)])
        legs = [{"right": "PE", "side": "buy", "selection": "ITM", "steps": 2},
                {"right": "CE", "side": "sell", "selection": "FIXED", "strike": 25450, "quantity": 2}]
        rows = self.run_case(template="custom", legs=legs, max_reentries=0)["trades"]
        self.assertEqual([(t["strike"], t["quantity"]) for t in rows], [(25500, 25), (25450, 50)])

    def test_nearest_premium_uses_open_not_close(self):
        def mutate(row):
            if stamp(row, "09:30") and row["expiry"] == "2025-01-09" and row["right"] == "CE":
                op, cl = (99, 200) if row["strike"] == "25450" else (160, 99)
                edit_price(row, op=op, close=cl)
        legs = [{"right": "CE", "side": "buy", "selection": "PREMIUM", "premium": 100}]
        r = self.run_case(quotes=transform(OPTIONS, mutate), template="custom", legs=legs,
                          max_reentries=0)
        self.assertEqual((r["trades"][0]["strike"], r["trades"][0]["entry_price"]), (25450, 99))

    def test_leg_stop_fills_independently_next_open(self):
        def mutate(row):
            if stamp(row, "09:31") and row["expiry"] == "2025-01-09" and row["strike"] == "25400":
                edit_price(row, close=120 if row["right"] == "CE" else 99)
        r = self.run_case(quotes=transform(OPTIONS, mutate), max_reentries=0, legs=[
            {"right": "CE", "side": "sell", "stop": 10},
            {"right": "PE", "side": "sell", "stop": 10},
        ])
        ce, pe = r["trades"]
        self.assertEqual((ce["reason"], ce["exit_price"], ce["exit_time"][11:16]), ("leg_stop", 130, "09:32"))
        self.assertEqual((pe["reason"], pe["exit_time"][11:16]), ("square_off", "15:20"))

    def test_strategy_risk_has_priority_over_offset(self):
        for risk, value, expected in (
            ("loss_limit", 100, "strategy_loss"), ("premium_stop", 5, "combined_stop")
        ):
            with self.subTest(risk=risk):
                r = self.run_case(**{risk: value})
                self.assertEqual([t["reason"] for t in r["trades"]], [expected, expected])
                self.assertEqual({t["exit_time"][11:16] for t in r["trades"]}, {"09:32"})
                self.assertFalse(r["adjustments"])

    def test_trailing_and_breakeven_use_earlier_mark(self):
        def mutate(row):
            if row["expiry"] == "2025-01-09" and row["strike"] == "25400":
                if stamp(row, "09:30"):
                    edit_price(row, close=92)
                if stamp(row, "09:31"):
                    edit_price(row, close=100)
        for risk, reason in (("trailing_stop", "trailing_stop"), ("breakeven", "breakeven")):
            with self.subTest(risk=risk):
                r = self.run_case(quotes=transform(OPTIONS, mutate), **{risk: 250})
                self.assertEqual({x["reason"] for x in r["trades"]}, {reason})
                self.assertEqual({x["exit_time"][11:16] for x in r["trades"]}, {"09:32"})

    def test_reentry_cap_and_dedupe(self):
        r = self.run_case(max_reentries=0)
        self.assertFalse(r["adjustments"])
        duplicate = OPTIONS + OPTIONS.splitlines()[1] + "\n"
        with self.assertRaisesRegex(ValueError, "Duplicate premium"):
            self.run_case(quotes=duplicate)


if __name__ == "__main__":
    unittest.main()
