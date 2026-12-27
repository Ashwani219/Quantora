import unittest

from quantforge.indian_charges import calculate_charges


SEGMENT = "nse_options"
DAY = "2025-01-06"
PLAN = dict(name="Synthetic", brokerage={"all": {"fixed": "0"}}, dp_fixed="10")


def execution(id="a", **changes):
    return dict(id=id, timestamp=DAY + "T09:30:00+05:30",
                segment=SEGMENT, symbol="NIFTY", side="buy", price="100",
                quantity=25, gross_pnl="0") | changes


class IndianChargesTests(unittest.TestCase):
    def case(self, rows=None, plan=PLAN, **payload):
        if rows is None:
            rows = [execution()]
        p = dict(executions=rows, plans=[plan]) | payload
        return calculate_charges(p)["plans"][0]

    def test_capped_brokerage_and_partial_fill_allocation(self):
        plan = dict(name="Cap", brokerage={"all": {"rate": ".10", "cap": "20"}})
        rows = [execution(order_id="order"), execution("b", order_id="order")]
        r = self.case(rows, plan)
        self.assertTrue(r["complete"])
        self.assertEqual([x["brokerage"] for x in r["executions"]], ["10.00", "10.00"])
        self.assertEqual(r["totals"]["brokerage"], "20.00")
        separate = self.case([execution(), execution("b")], plan)
        self.assertEqual(separate["totals"]["brokerage"], "40.00")

    def test_sides_and_actual_premium_turnover(self):
        r = self.case([execution(), execution("b", side="sell", gross_pnl="750")])
        a, b = r["executions"]
        self.assertEqual(a["turnover"], "2500")
        self.assertEqual(a["stt"], "0")
        self.assertEqual(b["stt"], "2.50")
        self.assertGreater(float(a["stamp"]), 0)
        self.assertEqual(b["stamp"], "0")
        self.assertEqual(r["totals"]["gross_pnl"], "750.00")
        from decimal import Decimal as D
        self.assertEqual(D(r["totals"]["net_pnl"]), D("750") - D(r["totals"]["expenses"]))

    def test_gst_only_service_base(self):
        keys = {"start": DAY, "end": DAY, "segments": [SEGMENT], "side": "both"}
        rates = [dict(keys, charge=c, rate=v, base="services" if c=="gst" else "turnover")
                 for c, v in dict(stt=".2", exchange=".004", sebi=".002", stamp=".01",
                                  ipft=".002", gst=".18").items()]
        p = dict(name="Fixed", brokerage={"all": {"fixed": "20"}})
        row = self.case(plan=p, rate_overrides=rates)["executions"][0]
        self.assertEqual(row["exchange"], "10.00")
        self.assertEqual(row["gst"], "7.20")

    def test_dated_stt_rate_change(self):
        rows = [execution(side="sell", timestamp=d + "T09:30:00") for d in ("2024-09-30", "2024-10-01")]
        rows[1]["id"] = "b"
        a,b = self.case(rows)["executions"]
        self.assertEqual((a["stt"], b["stt"]), ("1.56", "2.50"))

    def test_slippage_is_adverse_and_not_double_counted(self):
        r = self.case([execution(tick_size=".05"), execution("b", side="sell", tick_size=".05"),
                       execution("c", slippage_applied=True)],
                      slippage=dict(model="ticks", value=2))
        self.assertEqual([x["effective_price"] for x in r["executions"]], ["100.10","99.90","100"])
        self.assertEqual(r["totals"]["slippage"], "5.00")
        self.assertEqual(self.case([execution(spread="2")], slippage=dict(model="spread"))["totals"]["slippage"], "25.00")

    def test_missing_history_does_not_invent_net(self):
        r = self.case([execution(timestamp="2020-01-01T09:30:00")])
        self.assertFalse(r["complete"])
        self.assertIsNone(r["totals"]["net_pnl"])
        self.assertIsNone(r["totals"]["expenses"])
        self.assertTrue(r["warnings"])

    def test_exercise_bases_are_distinct(self):
        p = dict(name="Explicit", brokerage={"nse_options_exercise": {"fixed": 0}})
        r = self.case([execution(event="exercise", price="0", settlement_type="cash", exercise_value="100", notional_value="25000")], p)
        row, = r["executions"]
        self.assertEqual(row["turnover"], "0")
        self.assertEqual(row["stt"], "3.13")
        self.assertEqual(row["sebi"], "0.63")
        self.assertFalse(self.case([execution(event="exercise", settlement_type="cash", exercise_value="100")], p)["complete"])

    def test_assigned_options_writer_does_not_pay_purchaser_exercise_tax(self):
        p = dict(name="Explicit", brokerage={"nse_options_assignment": {"fixed": 0}})
        row = execution(event="exercise", side="sell", settlement_type="cash",
                        price="0", notional_value="25000")
        r = self.case([row], p)
        self.assertEqual(r["executions"][0]["stt"], "0")
        self.assertEqual(r["executions"][0]["sebi"], "0.63")
        self.assertTrue(r["complete"])
        with self.assertRaisesRegex(ValueError, "requires settlement_type"):
            self.case([{**row, "settlement_type": None}], p)

    def test_dp_charged_only_once_by_delivery_instrument(self):
        rows = [execution(k, side="sell", segment="nse_equity_delivery") for k in "ab"]
        self.assertEqual(self.case(rows)["totals"]["dp"], "10.00")
        r = self.case(rows, PLAN | {"dp_grouping": "order"})
        self.assertEqual(r["totals"]["dp"], "20.00")

    def test_missing_gross_only_limits_net(self):
        r = self.case([execution(), execution("b", gross_pnl=None)])
        self.assertTrue(r["complete"])
        self.assertIsNone(r["totals"]["gross_pnl"])
        self.assertIsNone(r["totals"]["net_pnl"])

    def test_broker_snapshot_requires_opt_in_and_preserves_statutory_dates(self):
        historical = [execution(side="sell")]
        automatic = self.case(historical, "Zerodha")
        self.assertFalse(automatic["complete"])
        hypothetical = self.case(historical, "Zerodha", broker_snapshot_date="2026-12-27")
        self.assertTrue(hypothetical["complete"])
        self.assertEqual(hypothetical["totals"]["brokerage"], "20.00")
        self.assertEqual(hypothetical["totals"]["stt"], automatic["totals"]["stt"])
        self.assertTrue(any("What-if" in w for w in hypothetical["warnings"]))
        self.assertIn("what-if", hypothetical["executions"][0]["sources"]["brokerage"])
        custom = self.case(historical, PLAN, broker_snapshot_date="2026-12-27")
        self.assertEqual(custom["totals"]["brokerage"], "0.00")
        self.assertFalse(any("What-if" in w for w in custom["warnings"]))

    def test_invalid_duplicates_and_negative_prices(self):
        with self.assertRaisesRegex(ValueError, "Duplicate execution"):
            self.case([execution(), execution()])
        for bad in ("NaN", "-1", True):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "Invalid fill price"):
                self.case([execution(price=bad)])


if __name__ == "__main__":
    unittest.main()
