# Advanced Charts Lab

Run `python -m quantforge.dashboard` and open **Advanced Charts Lab**. Load a single-instrument underlying CSV with `timestamp,open,high,low,close` and optional `volume`. Identify the source interval and session. Timestamps label candle opens; supply completed historical rows, not a still-forming live candle. Select a chart interval and, optionally, a different interval for each indicator. Aggregation uses the [Part 1 session rules](multi-timeframe.md): no fabricated missing bars and no forward-looking higher-timeframe values. Use Save/Load to share just the settings, not your market data.

| Chart | Construction |
| --- | --- |
| Candles | Completed underlying OHLC bars. |
| Traditional Renko | Fixed brick size, confirmed from source closes only. The first completed close anchors the grid without emitting a brick. A reversal requires two brick widths. |
| ATR Renko | Uses the average true range of the preceding completed source bars times the multiplier. The resulting size is held fixed while processing that source bar. |
| Heikin Ashi | Recursive Heikin Ashi from completed candle OHLC. |
| Range bars | Close-based bars: one full range width can emit a bar in either direction. Not a tick-by-tick range chart. |

One source close can emit several bricks. They all share its confirmation timestamp and do not imply execution at each brick. Renko and range bars do not assign synthetic volume. The indicator controls include Chandelier Exit, Anchored VWAP, classic Pivot Points, Ichimoku Cloud, Keltner Channel, Williams %R, CCI, Money Flow Index, OBV, HMA, DEMA and TEMA. Indicators are calculated on real completed time candles, even on synthetic charts; the result appears only from that candle's close onward. Volume indicators require volume in the underlying data. An Anchored VWAP timestamp should include its offset, such as `2026-01-05T09:15:00+05:30`. Ichimoku displays the forward-shifted cloud at its causal plot time; it does not backfill Chikou from future closes.

## NIFTY Renko Options replay

1. Load the synthetic NIFTY sample. For your own replay, upload NIFTY spot candles, not the option premium chart or another instrument. The preset uses **3m**, **traditional Renko**, **8 points**, **one lot**, and permits both independent CE and PE entries. The preset's quantity and example prices are fictional, not exchange lot specifications or evidence of profitability.
2. The replay starts a fresh grid each session at 09:15 IST and waits for a completed brick. Green targets a long CE; red targets a long PE. When direction flips, the old leg must close before the opposite leg can enter. You can disable either side's entries without disabling reversal exits. It does not stack same-side positions, and has no stop or target.
3. Fill only at the synchronized observed open on the signal-close boundary; if that open is absent, skip the signal. Price the trade using the option CSV's **premium open** for the exact contract. Choose fresh ATM using the observed underlying open and the configured strike interval. Supply historical weekly expiry dates for the period; the engine uses the first scheduled expiry on or after the session and accepts only premiums marked `weekly` or `both` for a new position. It does not assume today's expiry weekday or substitute another expiry.
4. No new entries at 15:15. Close the held contract at its observed 15:15 premium open. Missing execution data is reported; an unresolved close does not create realized P&L. In the sample, the 09:21 CE buy pays ₹82, the 09:24 reversal sells it at ₹73 and buys the fresh ATM PE at ₹109, and the 15:15 exit sells the PE at ₹133. The total is ₹15 per unit before costs.

The premium CSV schema matches the Options Lab: `timestamp,symbol,expiry,expiry_type,strike,right,open,high,low,close`. Times label opens; the NIFTY replay uses IST by default. Quote timestamps and strike/expiry/right must match exactly. Regenerate the synthetic files with `python examples/generate_nifty_renko.py`. This lab does not place orders, estimate fills from brick prices, or include spreads, fees or taxes.
