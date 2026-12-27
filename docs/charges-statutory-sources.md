# Indian charges: official sources and coverage

Rates are decimal fractions, with inclusive dates. The bundled rule pack covers
verified parts of 2021–2026 through 27 December 2026; it does not extrapolate to
later sessions. Normal option orders use **premium × units** as turnover, not
the underlying contract notional. Cash equity means ordinary shares, not ETF
units or other products with different STT.

- **STT (NSE):** [2023 circular](https://nsearchives.nseindia.com/content/circulars/FATAX56235.pdf),
  [2024 circular](https://nsearchives.nseindia.com/content/circulars/FATAX63809.pdf),
  and [NSE's April 2026 update](https://betanseapi.nseindia.com/static/invest/first-time-investor-sebi-turnover-fees-stt-other-levies).
  Equity intraday STT is sell-side; equity share delivery STT is both sides.
  Derivative sell rates change on 1 April 2023, 1 October 2024 and 1 April 2026.
  Cash-settled option exercise STT is purchaser-side on intrinsic value, separately from premium STT. Physical stock F&O delivery has additional delivery levies ([NSE Clearing](https://www.nseclearing.in/clearing-settlement/equity-derivatives/securities-transaction-tax)) and is not covered by the simple exercise row.
- **Exchange/IPFT (NSE):** [October 2024 flat fees](https://nsearchives.nseindia.com/content/circulars/FA64232.pdf);
  [March 2026 exchange/IPFT reallocation](https://nsearchives.nseindia.com/content/circulars/FA73061.pdf);
  [April 2023 IPFT revision](https://nsearchives.nseindia.com/content/circulars/FA56129.pdf).
  The model separates exchange and IPFT, even when a broker displays them as
  a combined line. Pre-October 2024 fees used member monthly tiers / minimums
  ([April 2024 circular](https://nsearchives.nseindia.com/content/circulars/FA61137.pdf));
  a per-order rate for those dates requires a broker-specific override.
- **Stamp duty:** [NSE](https://betanseapi.nseindia.com/static/invest/first-time-investor-stamp-duty-charges-taxes)
  and [MCX clearing](https://www.mcxccl.com/clearing-settlement/stamp-duty).
  Applies to purchases on ordinary trades. MCX options use premium turnover.
- **MCX exchange and CTT:** [MCX circular 631/2024, filed with BSE](https://www.bseindia.com/xml-data/corpfiling/AttachHis/c4a7c1d1-37c0-4c00-82c3-66ebf482d383.pdf#page=2)
  supplies flat fees from October 2024; earlier effective fees depended on
  member schedules. [MCX clearing CTT guidance](https://www.mcxccl.com/clearing-settlement/commodities-transaction-tax)
  defines the rate, side and base. Options on commodity futures are modeled;
  options directly on goods and their different settlement treatments are not.
  Agricultural futures CTT is not guessed: check the applicable exempt commodity
  list on the execution date and supply an override. There is no verified
  separate MCX retail IPFT pass-through in this rule pack.
- **SEBI:** [SEBI stock broker fees](https://www.sebi.gov.in/sebi_data/attachdocs/jan-2026/1767852346757.pdf)
  and [MCX clearing operations](https://www.mcxccl.com/clearing-settlement/faq)
  document the agricultural/non-agricultural rates and notional turnover for
  exercised/assigned options. MCX on-futures exercise CTT instead uses its
  settlement-price base. Supply exercise inputs separately; do not infer them
  from an ordinary closing fill.
- **GST:** NSE lists 18% for brokerage services.
  [CBIC's financial-sector FAQ, no. 77](https://cbic-gst.gov.in/sectoral-faq.html)
  explains the exclusion of statutory STT and stamp when the pure-agent
  conditions are met. The simulator's services base models the usual brokerage,
  exchange, regulatory, IPFT and pre-GST DP charges. Check your contract
  note for the broker's collection and aggregation rules.

This is an estimator, not a tax determination. Contract notes may aggregate,
allocate or round charges differently; adding simulated expenses to prices
already adjusted for them would double count. Missing rates are not zero.
