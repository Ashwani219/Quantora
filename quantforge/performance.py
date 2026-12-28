"""Close-marked account analytics for the local dashboard."""
from itertools import groupby
from math import sqrt
from statistics import fmean, stdev


def performance(result, bars, capital):
    pnl = [t["pnl"] for t in result["trades"]]
    wins = [p for p in pnl if p > 0]
    losses = [-p for p in pnl if p < 0]
    streak = {True: 0, False: 0}
    for sign, group in groupby(pnl, lambda p: (p > 0) - (p < 0)):
        if sign:
            streak[sign > 0] = max(streak[sign > 0], len(list(group)))
    closes = {}
    for bar, value in zip(bars, result["equity"]):
        closes[bar.time.date().isoformat()] = value
    daily, monthly, returns = {}, {}, []
    previous = month_start = capital
    for date, value in closes.items():
        if date[:7] not in monthly:
            month_start = previous
        monthly[date[:7]] = 100 * (value / month_start - 1) if month_start > 0 else None
        daily[date] = value - previous
        if previous > 0:
            returns.append((value - previous) / previous)
        previous = value
    sharpe = sortino = None
    if len(returns) == len(daily) and len(returns) >= 2:
        excess = fmean(returns) * sqrt(252)
        deviation = stdev(returns)
        downside = sqrt(fmean(min(r, 0)**2 for r in returns))
        sharpe = excess / deviation if deviation else None
        sortino = excess / downside if downside else None
    metrics = {
        "Win rate (%)": 100 * len(wins) / len(pnl) if pnl else None,
        "Profit factor": sum(wins) / sum(losses) if losses else None,
        "Expectancy": fmean(pnl) if pnl else None,
        "Sharpe": sharpe, "Sortino": sortino,
        "Avg reward / risk": fmean(wins) / fmean(losses) if wins and losses else None,
        "Longest win streak": streak[True], "Longest loss streak": streak[False],
    }
    episodes = underwater(result["equity"], bars, capital)
    net = previous - capital
    max_loss = max((e["depth_pct"] for e in episodes), default=0)
    metrics.update({
        "Total return (%)": 100 * net / capital,
        "Annualized volatility (%)": 100 * sqrt(252) * stdev(returns)
        if len(returns) == len(daily) and len(returns) >= 2 else None,
        "Average win": fmean(wins) if wins else None,
        "Average loss": -fmean(losses) if losses else None,
        "Best day": max(daily.values(), default=None),
        "Worst day": min(daily.values(), default=None),
        "Longest underwater (bars)": max((e["bars"] for e in episodes), default=0),
        "Return / max drawdown": (100 * net / capital) / max_loss if max_loss else None,
    })
    trades = result["trades"]
    return dict(metrics=metrics, daily=daily, monthly=monthly, episodes=episodes,
                directions=attribution(trades, lambda t: {1: "Long", -1: "Short"}.get(t.get("side"), "Other")),
                exits=attribution(trades, lambda t: t.get("reason", "Other")))


def attribution(trades, key):
    """Summarize closed outcomes without counting flat trades as wins."""
    buckets = {}
    for trade in trades:
        buckets.setdefault(key(trade), []).append(trade["pnl"])
    return [
        dict(group=name, count=len(values), pnl=sum(values),
             win_pct=100 * sum(v > 0 for v in values) / len(values),
             average=fmean(values), best=max(values), worst=min(values))
        for name, values in buckets.items()
    ]


def underwater(equity, bars, capital):
    """Count peak-to-recovery intervals using only observed bar closes."""
    peak = capital
    start = None
    episodes = []
    for i, value in enumerate(equity):
        if value >= peak:
            if start is not None:
                episodes[-1].update(recovered=bars[i].time.isoformat(), bars=i-start)
                start = None
            peak = value
            continue
        if start is None:
            start = i
            episodes.append(dict(start=bars[i].time.isoformat(), depth_pct=0, recovered=None))
        episode = episodes[-1]
        episode["bars"] = i-start+1
        depth = 100 * (peak-value) / peak
        if depth > episode["depth_pct"]:
            episode.update(depth_pct=depth, trough=bars[i].time.isoformat())
    return sorted(episodes, key=lambda e: -e["depth_pct"])
