import unittest

from quantforge.dashboard import run_backtest


class BuilderTests(unittest.TestCase):
    def setUp(self):
        self.rules = {name: dict(mode="all", rows=[]) for name in
                      ("long", "short", "exit_long", "exit_short")}
        self.rules.update(cooldown=0, repeat=False)
        self.rules["long"]["rows"] = [["close", ">", 100]]

    def trades(self, prices, **settings):
        rows = ["time,open,high,low,close"]
        for i, p in enumerate(prices):
            rows.append(f"2026-01-01T09:{15+i}:00,{p},{p+2},{p-2},{p}")
        return run_backtest(dict(csv="\n".join(rows), strategy="builder",
                                 rules=self.rules, **settings))["trades"]

    def test_exit_and_next_open(self):
        self.rules["exit_long"]["rows"] = [["close", "down", 100]]
        trade, = self.trades([99, 101, 104, 98, 95, 97])
        self.assertEqual((trade["start"], trade["end"], trade["exit"]), (2, 4, 95))

    def test_group_completion_and_logic(self):
        self.rules["long"]["rows"].append(["close", "<", 50])
        self.assertFalse(self.trades([103]*6, factor=2))
        self.rules["long"]["mode"] = "any"
        self.assertEqual(self.trades([103]*6, factor=2)[0]["start"], 2)

    def test_stop_requires_new_signal_or_repeat(self):
        self.assertEqual(len(self.trades([103]*7, stop=1)), 1)
        self.rules.update(repeat=True, cooldown=2)
        self.assertEqual([t["start"] for t in self.trades([103]*7, stop=1)], [1, 4])

    def test_conflict_and_reversal(self):
        self.rules["short"]["rows"] = [["close", ">", 99]]
        self.assertFalse(self.trades([103]*7))
        self.rules["short"]["rows"] = [["close", "<", 99]]
        self.assertEqual([t["side"] for t in self.trades([103, 104, 98, 97, 97])], [1, -1])

    def test_invalid_rules(self):
        for row in (["future", ">", 0], ["close", "eval", 1], ["close", ">", None]):
            self.rules["long"]["rows"] = [row]
            with self.assertRaises(ValueError):
                self.trades([103]*7)
