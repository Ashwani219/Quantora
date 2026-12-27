# Indian brokerage and tax calculator

Use **Charges & Brokerage** in the local dashboard to estimate the cost of historical executions. Run `python -m quantforge.dashboard` from the project directory and open <http://127.0.0.1:8766>. On Windows, `py -m quantforge.dashboard` also works.

This is a **simulation**, not a broker's contract note, an invoice or tax advice. Use a broker's actual contract note to reconcile a live trade. No orders are placed; CSV processing is local. The standalone calculator can price executions in segments for which Quantora does not simulate strategy entries and exits.

## Pick a schedule and check coverage

Choose the relevant market segment and brokerage plan, then review the reported effective dates, sources and warnings. The supported segment categories are NSE equity intraday, NSE equity delivery, NSE futures, NSE options, MCX commodity futures and MCX commodity options. Category support does not imply that a complete schedule is available for every instrument, broker, or date.

- Use each execution's trade date, not today's date. The optional broker-tariff what-if explicitly applies the dated broker snapshot while keeping statutory rates tied to the original execution dates. An unverified period or missing charge is **unknown**, not zero. In particular, do not assume complete 2021–2026 coverage.
- Broker plans may change or depend on subscription, account, product, or transaction type. Consult the [broker sources](charges-broker-sources.md) and [statutory sources](charges-statutory-sources.md) for coverage and provenance. Supply documented overrides when appropriate. A rate override describes your scenario and does not certify what a broker charged.
- Keep **premium turnover** (option premium × units) separate from **underlying contract value**. Do not enter the strike or underlying level as the premium price. Exercise or assignment requires explicit `event=exercise` and `settlement_type=cash` for NSE or `settlement_type=futures` for MCX. Use the side of the option position (buy for the holder; sell for the writer), not the underlying settlement direction. The exercise STT/CTT applies only to the purchaser; do not treat an unfilled close or missing premium as an exercise.
- Delivery DP charges and other broker adjustments may depend on details not present in a basic fill export. Missing account-specific inputs, instrument exceptions, netting, and broker rounding can prevent an exact contract-note match.

## Import strategy fills

In **Indian Options Lab**, run a complete backtest and select the action to price its fills in **Charges & Brokerage**. Both sides of every filled leg transfer as separate orders, with four orders for a two-leg replacement. The transfer refuses missing square-off fills instead of inventing an exit. An ordinary close never becomes an exercise just because it occurs on expiry day.

From **Backtest Lab**, run an Indian market backtest with the legacy fee and slippage settings set to zero, then import its fills and confirm the correct segment. These fills already reflect any historical contract tick rounding. Costs are applied after the strategy run; the gross versus net chart tracks realized results on the original executions and does not re-run stop or re-entry decisions.

## Avoid double-counting

Choose one way to account for slippage. Use zero modeled slippage when the source fills already include it. Otherwise select the adverse price adjustment appropriate for your data, such as fixed points, a percentage, configured ticks, or half of a supplied spread. Applying a second adjustment to an already adjusted fill changes both simulated P&L and the price used for charges.

Include fill quantities in **units**. Use the same executed-order identifier only for multiple fills of that same order; a separate entry, close, re-entry or partial-exit order needs its own identifier. Enter explicit closing executions so costs are attributable to the right day and order. Broker comparison reuses the same executions, so it does not model a change to trade decisions caused by lower or higher costs.

## Reproduce the 75-point NIFTY straddle charges

Click **Load illustrative straddle costs**, then **Calculate and compare**. The button loads the bundled [execution CSV](../examples/nifty_option_charges_executions.csv) and [pricing configuration](../examples/nifty_option_charges_config.json). They reuse the [Options Lab sample](indian-options-backtesting.md) and include **eight distinct orders**: two on initial entry, four on the adjustment (close both legs and open both fresh strikes), and two on square-off. Each fill is 25 units. The closed-leg P&L is placed on the exit execution; entry rows have zero gross P&L.

Use the **illustrative** plan to check your setup, not to represent a real broker or statutory rate. This test turns off other levies, models ₹20 brokerage per order, applies an illustrative 10% GST to brokerage only, and uses 0.50 points adverse slippage per fill. It does not imply those are rates for January 2025.

| Line item | Calculation | Amount |
| --- | --- | ---: |
| Gross P&L | −₹625 initial straddle + ₹1,375 replacement | ₹750.00 |
| Brokerage | 8 × ₹20 | ₹160.00 |
| Illustrative GST | 10% × ₹160 | ₹16.00 |
| Modeled slippage | 8 × 25 × ₹0.50 | ₹100.00 |
| Total expenses | ₹160 + ₹16 + ₹100 | ₹276.00 |
| Net P&L | ₹750 − ₹276 | **₹474.00** |
| Gross profit consumed | ₹276 ÷ ₹750 | 36.80% |

For a separate check using the bundled January 2025 statutory rates, remove the illustrative rate overrides, keep custom brokerage at ₹20 per order, and disable slippage. The per-fill estimate is ₹207.85 in costs and ₹542.15 net, not a broker quote.

To reproduce the original illustrative calculation directly from the repository root:

```python
from csv import DictReader
from json import loads
from pathlib import Path
from quantforge.indian_charges import calculate_charges

sample = Path("examples")
payload = loads((sample / "nifty_option_charges_config.json").read_text(encoding="utf-8"))
with (sample / "nifty_option_charges_executions.csv").open(encoding="utf-8", newline="") as csv_file:
    payload["executions"] = list(DictReader(csv_file))
result = calculate_charges(payload)
print(result["plans"][0]["totals"]["net_pnl"])  # 474.00
```

## Use your own historical override

Under **Advanced: custom historical rates**, paste a JSON array. Each object names `segments` (such as `["nse_options"]`), `charge`, inclusive `start` and `end` dates, `side` (`buy`, `sell`, `both`, or `exercise`), applicable `base`, decimal-fraction `rate`, and a readable `source`. For example, 0.05% is written as `"0.0005"` for a rate override, but as `0.05` in the percentage slippage input. Use the special `services` base for GST. Copy the structure of the illustrative JSON, not its rates. Enter nonoverlapping ranges for each segment, charge and execution side, and use dated documentation for your account.

## Execution CSV reference

The example uses `id,order_id,timestamp,segment,symbol,side,quantity,price,gross_pnl`. Give each fill a unique `id`, and use a full instrument identifier in `symbol`, including expiry, strike and option right when applicable. Use an IST timestamp or supply the correct offset. Set side to `buy` or `sell`, and enter a positive quantity in units. Use optional `dp_eligible=false` for a delivery sale known not to incur a DP debit; do not assume a stock is DP-exempt without checking. Prices are per unit and `gross_pnl` is INR for the entire row, before any **new** modeled charges; leave gross P&L unknown rather than entering zero for an unknown fill. If you do not supply gross P&L, the calculator can still show available charges, but it cannot state net P&L.

To inspect your result, compare gross and net equity, look at the fee breakdown and monthly expenses, and download execution, daily, monthly, broker comparison and summary reports. The simulated cost statement is explicitly labeled unofficial. For incomplete coverage, compare the known fees and review warnings rather than ranking incomplete plans by a fictitious net result.
