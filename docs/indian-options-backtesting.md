# Indian options backtesting

The local Quantora dashboard can replay historical NSE option premiums for NIFTY, BANKNIFTY, FINNIFTY and MIDCPNIFTY against either a spot or a futures reference. It models trades for research, not live execution. It does not fetch market data or place orders.

## Try the NIFTY 75-point straddle

1. From the project directory, run `python -m quantforge.dashboard` (or `py -m quantforge.dashboard` on Windows). Open <http://127.0.0.1:8766>.
2. In **Indian options**, load [the synthetic underlying CSV](../examples/nifty_options_underlying.csv) and [the synthetic option premiums CSV](../examples/nifty_option_premiums.csv).
3. Use NIFTY, spot reference, strike interval 50, current weekly expiry, and **Short Straddle**. Set one lot per leg and 25 units per lot for this fixture. Set entry to 09:30, square-off to 15:20, and re-entry distance to 75 points. Leave SL and targets off.
4. Run the backtest. The trade log should show four closed leg rows across two straddle cycles:

| IST open | Action | Strike | CE | PE | Cycle P&L |
| --- | --- | ---: | ---: | ---: | ---: |
| 09:30 | Sell both | 25,400 | 100 | 100 | |
| 09:32 | Buy back both | 25,400 | 130 | 95 | −₹625 |
| 09:32 | Sell fresh ATM | 25,500 | 105 | 110 | |
| 15:20 | Buy back both | 25,500 | 75 | 85 | +₹1,375 |

The 09:31 underlying candle closes at 25,475, exactly 75 points above the previous entry reference. The adjustment fills at the next bar's open; its 25,480 reference selects 25,500 as fresh ATM. **Expected net P&L: ₹750**, with one adjustment, 50% cycle win rate and profit factor 2.2. The data is synthetic and intentionally sparse; the large midday gap is not representative of live execution or risk monitoring.

## Prepare historical CSVs

Use matching bar sizes in the two files (up to 200,000 data rows each). A naive timestamp is interpreted as IST; timestamps with offsets can also represent the same instant. Timestamp denotes **bar open**, and open and close are distinct prices.

| File | Required columns in the examples |
| --- | --- |
| Underlying | `timestamp,symbol,reference,open,high,low,close` |
| Option premiums | `timestamp,symbol,expiry,expiry_type,strike,right,open,high,low,close` |

Use `spot` or `futures` for reference and `CE` or `PE` for option right. Provide listed expiry dates as `YYYY-MM-DD`, with the historical designation `weekly`, `monthly` or `both` (if a date is eligible for both selections). The expiry selector uses dates already observed at the entry timestamp, not a fixed weekday or a future row. DTE limits apply after selecting the requested expiry. Supply a full enough contract calendar and premium chain for the expiry and strike rules you plan to test; missing dates or strikes can change the result. A custom date and optional calendar days-to-expiry limits let you narrow the selection.

Set a finite positive lot size from your historical source. A quantity of two with lot size 25 represents 50 units. If historical lot sizes differ across your dataset, split the run at the change and set the appropriate lot size in each run. The example's 25 is a synthetic input, not a current market specification. P&L is in INR before brokerage, taxes and execution costs.

## Strategy and fill rules

- Pick a straddle, strangle, iron condor, iron butterfly, bull call spread, bear put spread or custom legs. Configure each leg's buy/sell side, right, lots, strike rule, and optional stop/target in premium points. CE and PE move in opposite directions for ITM/OTM strike selection. Premium selection targets the nearest available quote; fixed selection requires the specified strike.
- Initial entry uses the first eligible underlying open at or after the entry clock. Re-entry and risk decisions use completed candles; orders fill at a subsequent synchronized open, never at the close used to decide. After a 75-point move, both old legs and both replacement legs must be fillable at the execution timestamp before performing the adjustment.
- Leg and combined premium stops/targets operate in premium points; strategy profit/loss limits, trailing stop and breakeven triggers use INR. Strategy limits include realized and open P&L for the session; trailing and breakeven track the active cycle. These are close-based rules, not simulations of intrabar stop orders. Square-off is attempted at the configured time's open. Missing premiums are not carried forward. Read the warnings and incomplete-position results rather than treating an unfilled exit as zero P&L.
- Review leg P&L, strategy cycles, daily/monthly results, equity and drawdown, alongside the adjustment log. Win rate and profit factor use completed strategy cycles. Download the trade CSV to reconcile individual fills.

Use only data you are authorized to test. Do not paste employer or client data into a public issue.
