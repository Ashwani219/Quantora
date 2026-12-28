# Multi-Timeframe Lab

From the repository root, run `python -m quantforge.dashboard` and open **Multi-Timeframe Lab** from the dashboard. It runs locally and does not connect to a broker or place orders.

## Try the Silver example

Load the bundled Silver sample and run the strategy. The five SuperTrend rules use 5m, 10m, 15m, 30m and 1H candles with a threshold of three. With three BUY votes and two SELL votes, the result is BUY. Three SELL votes and two BUY votes produce SELL. Change the SuperTrend period or multiplier per rule, or add a rule using an EMA or SMA comparison.

A valid BUY opens a long position; a valid SELL opens a short position. When the signal opposes the current position, the backtest closes and reverses at the next available source candle open. The two reversal fills are listed separately. Repeated same-side signals do not add lots. NEUTRAL leaves any existing position unchanged. Positions can stay open overnight and at the end of the file. The sample's lot size and prices are synthetic, not MCX contract specifications. The sample enters short on Jan 5, 2026 at 11:30 IST, holds overnight, and reverses long on Jan 6 at 09:30 IST. It ends with one closed trade, an open long and ₹3,150 gross P&L at the sample size (₹630 realized and ₹2,520 unrealized). Regenerate the file with `python examples/generate_silver_mtf.py > examples/silver_mtf_synthetic.csv`.

Use the decision-time selector to see the individual votes that produced a result. Download settings as JSON to reuse the rules and session settings. Upload the candles separately; the settings file does not contain market data.

## Use your own CSV

- Required columns: `timestamp,open,high,low,close`; `volume` is optional. A separate `date,time` pair works too. Use a single instrument and increasing, unique timestamps. For intraday data timestamps label candle **opens**, not closes. Naive timestamps are interpreted in the configured session timezone.
- Rule timeframes: **1m, 2m, 3m, 5m, 10m, 15m, 30m, 1H, 2H, 4H, daily, weekly**. The source interval must be no larger than an intraday rule interval and must divide it exactly. A daily source can feed daily and weekly rules and accepts date-only ISO labels at the configured session open. Dashboard requests are capped at 2 MiB.
- Set the session hours to match your data. Intraday buckets start at the session open; a shortened last bucket may close at the known session end. Daily bars require the full session, and weekly bars require all configured sessions. Missing constituent bars are never invented. The default is Monday to Friday; this lab does not infer market holidays. Particularly for weekly tests, inspect holiday weeks or use full weeks in the test range.
- Only completed target bars can vote. The lab assumes the uploaded historical source rows are closed; do not upload a still-forming live candle. A signal at a close can fill at the next source candle's open, never at the signal candle's own open. A final signal without a following open is not filled. If a gap causes the supporting votes to expire before the next open, the pending order is skipped.
- **AND** requires all rules to agree. **OR** accepts one or more votes on a side if none vote the other way. **Majority** requires the configured minimum on one side only. If both sides qualify, the result is neutral. Conflicting eligible outcomes and insufficient confirmations are neutral. Indicators without enough completed bars cannot vote. A vote remains usable until its next scheduled candle close; if that bucket is missing, the old vote expires.

P&L is gross, before fees, taxes, spread and slippage. Configure units per lot for the instrument and date you are testing. The example demonstrates timing and rule behavior, not trading performance.
