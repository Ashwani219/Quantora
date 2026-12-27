"""Validate replay fills, independent of broker and statutory rates."""

from datetime import datetime
from decimal import Decimal
from pathlib import Path
import unittest

from quantforge import Bar, backtest
from quantforge.charges_integration import backtest_executions, options_executions
from quantforge.india import IST
from quantforge.indian_charges import calculate_charges
from quantforge.indian_options import run_options


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


class ChargesIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.underlying = (EXAMPLES / "nifty_options_underlying.csv").read_text()
        self.premiums = (EXAMPLES / "nifty_option_premiums.csv").read_text()

    def options(self, premiums=None):
        return run_options(self.underlying, premiums or self.premiums,
                           {"lot_size": 25, "offset_points": 75})

    def test_every_fill_charged_once_and_roll_closes_first(self):
        executions = options_executions(self.options())
        self.assertEqual(len(executions), 8)
        self.assertEqual(len({row["order_id"] for row in executions}), 8)
        self.assertEqual(sum(Decimal(row["gross_pnl"]) for row in executions), Decimal("750"))
        roll = [row for row in executions if "T09:32" in row["timestamp"]]
        self.assertEqual([row["side"] for row in roll], ["buy", "buy", "sell", "sell"])
        self.assertTrue(all(":25400:" in row["symbol"] for row in roll[:2]))
        self.assertTrue(all(":25500:" in row["symbol"] for row in roll[2:]))
        self.assertEqual({row["segment"] for row in executions}, {"nse_options"})

    def test_real_dated_levies_with_custom_brokerage_reconcile(self):
        executions = options_executions(self.options())
        result = calculate_charges({
            "executions": executions,
            "plans": [{"name": "₹20 custom plan", "brokerage": {"nse_options": {"fixed": 20}}}],
        })["plans"][0]
        self.assertTrue(result["complete"])
        # Independently sum eight per-fill paise-rounded amounts for Jan 2025.
        expected = {"gross_pnl": "750.00", "brokerage": "160.00", "stt": "10.38",
                    "exchange": "7.01", "stamp": "0.29", "ipft": "0.09", "sebi": "0.00",
                    "gst": "30.08", "expenses": "207.85", "net_pnl": "542.15"}
        self.assertEqual({key: result["totals"][key] for key in expected}, expected)

    def test_partial_input_refused_instead_of_inventing_missing_fill(self):
        premiums = "\n".join(line for line in self.premiums.splitlines() if not (
            "15:20" in line and ",25500,PE," in line
        ))
        output = self.options(premiums)
        self.assertFalse(output["metrics"]["complete"])
        with self.assertRaisesRegex(ValueError, "Unresolved option legs"):
            options_executions(output)

    def test_duplicate_trade_rejected(self):
        result = self.options()
        result["trades"].append(dict(result["trades"][0]))
        with self.assertRaisesRegex(ValueError, "Duplicate option leg"):
            options_executions(result)

    def test_futures_ledger_does_not_alter_original_backtest(self):
        bars = [Bar(datetime(2025, 1, 6, 9, i, tzinfo=IST), p, p+1, p-1, p)
                for i, p in ((15, 100), (16, 101), (17, 102), (18, 105))]
        terms = [(20, 0.5)] * len(bars)
        options = dict(contract_terms=terms, lots=2, forced_exits={3: "square-off"})
        standard = backtest(bars, [1, 1, 1, 1], **options)
        audited = backtest(bars, [1, 1, 1, 1], include_executions=True, **options)
        self.assertEqual({k: v for k, v in audited.items() if k != "charge_executions"}, standard)
        audited.update(charge_exchange="NSE", charge_symbol="NIFTY")
        legs = backtest_executions(audited, "nse_futures", "NIFTY")
        self.assertEqual([x["side"] for x in legs], ["buy", "sell"])
        self.assertEqual({Decimal(x["quantity"]) for x in legs}, {40})
        self.assertEqual(Decimal(legs[1]["gross_pnl"]), Decimal(str(standard["net"])))
        with self.assertRaisesRegex(ValueError, "matches the source exchange"):
            backtest_executions(audited, "mcx_futures", "NIFTY")
        with self.assertRaisesRegex(ValueError, "legacy fees"):
            backtest(bars, [1, 1, 1, 1], include_executions=True, fee=1, **options)
