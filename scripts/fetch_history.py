#!/usr/bin/env python3
"""Weekly closing prices for the chart of portfolio value over time.

Writes history.json: {"updated", "d": [week dates], "s": {SYMBOL: [close or null, ...]}, "fx": [USD->ILS ...]}.
Every series is aligned to the same weekly dates (SPY's). Closes are split-adjusted (not dividend-adjusted),
like the Yahoo Finance export the portfolio was imported from, so old quantities and prices line up with them.
Only US symbols from symbols.txt are included, plus SPY for the S&P 500 comparison.
Also "ye": the exact last daily close of each finished calendar year, {SYMBOL: {"2021": close, ...}},
so yearly returns don't depend on where the weekly bars fall.
Also "hi3": the highest weekly high of each symbol in the last 3 years, {"p": price, "d": week}.
Also "div": per-share dividend facts for each symbol (last 12 months, last payment, payments a year,
next ex-dividend date when Yahoo has one, 5-year growth of the yearly dividend).
And "sec": the sector of each stock, or for a fund its split by sector (plus its bond and cash share).
And "spl": stock splits and reverse splits since START, {SYMBOL: [["YYYY-MM-DD", ratio], ...]}, ratio = new shares
per old share (2 for a 2-for-1 split, 0.05 for a 1-for-20 reverse split). The site uses it to fix trades typed before one.
"""
import json, os, sys, time
from datetime import datetime, timezone

START = "2015-01-01"


def weekly(symbol, highs=None, ye=None, spl=None):
    import yfinance as yf
    import pandas as pd
    t = yf.Ticker(symbol)
    h = t.history(start=START, interval="1wk", auto_adjust=False)
    if highs is not None:  # highest weekly high in the last 3 years, and the week it happened
        hh = h["High"].dropna()
        hh.index = hh.index.tz_localize(None).normalize()
        hh = hh[hh.index >= pd.Timestamp.now() - pd.Timedelta(days=3 * 365)]
        if len(hh):
            highs[symbol] = {"p": round(float(hh.max()), 4), "d": hh.idxmax().strftime("%Y-%m-%d")}
    if spl is not None:
        try:
            sp = t.splits
            if sp is not None and not sp.empty:
                sp.index = sp.index.tz_localize(None)
                ev = [[d.strftime("%Y-%m-%d"), round(float(r), 6)] for d, r in sp.items() if r and float(r) > 0 and d >= pd.Timestamp(START)]
                if ev:
                    spl[symbol] = ev
        except Exception as e:
            print(f"splits {symbol}: {e}", file=sys.stderr)
    close = h["Close"].dropna()
    if close.empty:
        raise RuntimeError("no data")
    if ye is not None:  # last daily close of each finished year
        try:
            dd = t.history(start=START, interval="1d", auto_adjust=False)["Close"].dropna()
            dd.index = dd.index.tz_localize(None)
            cur = pd.Timestamp.now().year
            last = dd.groupby(dd.index.year).last()
            ye[symbol] = {str(y): round(float(v), 4) for y, v in last.items() if y < cur}
        except Exception as e:
            print(f"year-end {symbol}: {e}", file=sys.stderr)
    close.index = close.index.tz_localize(None).normalize()
    return close


def divinfo(symbol):
    import yfinance as yf
    import pandas as pd
    t = yf.Ticker(symbol)
    d = t.dividends
    if d is None or d.empty:
        return None
    d.index = d.index.tz_localize(None)
    now = pd.Timestamp.now()
    last12 = d[d.index > now - pd.Timedelta(days=365)]
    # payments a year from the usual gap between recent payments (a 365-day window can catch 5 quarterly ones)
    n = int(len(last12))
    if len(d) >= 2:
        gaps = pd.Series(d.index[-6:]).diff().dropna().dt.days
        if len(gaps):
            gap = float(gaps.median())
            n = min((12, 4, 2, 1), key=lambda f: abs(365 / f - gap))
    if not len(last12):
        n = 0  # stopped paying
    out = {"ttm": round(float(last12.sum()), 4), "n": n,
           "last": round(float(d.iloc[-1]), 4), "lastDate": d.index[-1].strftime("%Y-%m-%d")}
    old = d[(d.index > now - pd.Timedelta(days=5 * 365 + 365)) & (d.index <= now - pd.Timedelta(days=5 * 365))]
    if len(old) and old.sum() > 0 and out["ttm"] > 0:
        out["g5"] = round((out["ttm"] / float(old.sum())) ** (1 / 5) - 1, 4)
    try:
        ex = (t.get_info() or {}).get("exDividendDate")
        if ex:
            exd = pd.Timestamp(int(ex), unit="s")
            if exd > now - pd.Timedelta(days=1):
                out["ex"] = exd.strftime("%Y-%m-%d")
    except Exception:
        pass
    return out


SECTOR_KEYS = {"technology": "technology", "financial services": "financial_services", "financial": "financial_services",
               "healthcare": "healthcare", "consumer cyclical": "consumer_cyclical", "consumer defensive": "consumer_defensive",
               "communication services": "communication_services", "industrials": "industrials", "energy": "energy",
               "basic materials": "basic_materials", "real estate": "realestate", "utilities": "utilities"}


def secinfo(symbol):
    import yfinance as yf
    t = yf.Ticker(symbol)
    info = t.get_info() or {}
    if info.get("quoteType") in ("ETF", "MUTUALFUND"):
        fd = t.funds_data
        w = {k: float(v) for k, v in (fd.sector_weightings or {}).items() if v}
        ac = {}
        try:
            ac = {k: float(v) for k, v in (fd.asset_classes or {}).items() if v}
        except Exception:
            pass
        stock = ac.get("stockPosition")
        tot = sum(w.values())
        out = {}
        if tot > 0:
            share = stock if stock is not None else 1.0
            out = {k: round(v / tot * share, 4) for k, v in w.items()}
        for src, key in (("bondPosition", "bonds"), ("cashPosition", "cash"), ("preferredPosition", "bonds")):
            if ac.get(src, 0) > 0.005:
                out[key] = round(out.get(key, 0) + ac[src], 4)
        return {"w": out, "etf": 1} if out else None
    sec = (info.get("sector") or "").strip().lower()
    return {"w": {SECTOR_KEYS.get(sec, "other"): 1.0}} if sec else None


def main(src, dst, universe=None):
    with open(src, encoding="utf-8") as f:
        symbols = sorted({ln.split("#")[0].strip().upper() for ln in f} - {""})
    symbols = [s for s in symbols if not s.endswith(".TA")]
    # a few common funds, so the compare panel has something to measure against
    symbols = sorted(set(symbols) | {"QQQ", "VOO", "VTI", "VT", "SCHD", "VYM", "DIA", "IWM", "VXUS", "BND", "GLD"})
    old = {}
    try:  # the previous history.json (downloaded to dst by the workflow): sectors are kept, they rarely change
        with open(dst, encoding="utf-8") as f:
            old = json.load(f)
    except Exception:
        pass
    highs, yends, splits = {}, {}, {}
    spy = weekly("SPY", highs, yends, splits)
    dates = spy.index
    out = {"updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "d": [d.strftime("%Y-%m-%d") for d in dates], "s": {}, "failed": []}

    def aligned(series):
        s = series[~series.index.duplicated(keep="last")].reindex(dates, method="ffill", tolerance="6D")
        return [None if v != v else round(float(v), 4) for v in s.tolist()]

    out["s"]["SPY"] = aligned(spy)
    for sym in symbols:
        if sym == "SPY":
            continue
        try:
            out["s"][sym] = aligned(weekly(sym, highs, yends, splits))
        except Exception as e:
            out["failed"].append(sym)
            print(f"failed {sym}: {e}", file=sys.stderr)
        time.sleep(0.4)
    out["hi3"] = highs
    out["ye"] = yends
    out["spl"] = splits
    out["div"] = {}
    for sym in ["SPY"] + [x for x in symbols if x != "SPY"]:
        try:
            info = divinfo(sym)
            if info:
                out["div"][sym] = info
        except Exception as e:
            print(f"dividends {sym}: {e}", file=sys.stderr)
        time.sleep(0.3)
    out["sec"] = {}
    # when Yahoo gives no sector (its info endpoint fails at times), keep the last known one:
    # the previous history.json, else sectors.json in the repo (a saved copy for the held symbols)
    known = {}
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sectors.json"), encoding="utf-8") as f:
            known = json.load(f)
    except Exception:
        pass
    known.update(old.get("sec") or {})
    for sym in symbols:
        try:
            info = secinfo(sym)
            if info:
                out["sec"][sym] = info
        except Exception as e:
            print(f"sector {sym}: {e}", file=sys.stderr)
        if sym not in out["sec"] and sym in known:
            out["sec"][sym] = known[sym]
        time.sleep(0.3)
    # universe.txt: dividends daily, sectors only for symbols that don't have one yet (at most 150 a run)
    extra = []
    if universe:
        try:
            with open(universe, encoding="utf-8") as f:
                extra = sorted({w.upper() for ln in f for w in ln.split("#")[0].split()} - set(symbols) - {"SPY"})
        except FileNotFoundError:
            pass
    old_div, old_sec, new_sec = old.get("div") or {}, old.get("sec") or {}, 0
    for sym in extra:
        try:
            info = divinfo(sym)
            if info:
                out["div"][sym] = info
        except Exception as e:
            if sym in old_div:
                out["div"][sym] = old_div[sym]
            print(f"dividends {sym}: {e}", file=sys.stderr)
        if sym in old_sec:
            out["sec"][sym] = old_sec[sym]
        elif new_sec < 150:
            new_sec += 1
            try:
                info = secinfo(sym)
                if info:
                    out["sec"][sym] = info
            except Exception as e:
                print(f"sector {sym}: {e}", file=sys.stderr)
        time.sleep(0.15)
    try:
        out["fx"] = aligned(weekly("ILS=X"))
    except Exception as e:
        print(f"failed fx: {e}", file=sys.stderr)
    with open(dst, "w", encoding="utf-8") as f:
        json.dump(out, f, separators=(",", ":"))
    print(f"{len(out['s'])} series, {len(dates)} weeks, {len(out['failed'])} failed")


if __name__ == "__main__":
    main(*sys.argv[1:4])
