#!/usr/bin/env python3
"""Analyst consensus from Yahoo Finance for the stocks in symbols.txt and universe.txt.

Writes analysts.json: {"updated": ISO time, "a": {SYMBOL: {...}}} where each entry has
  m  = average analyst rating (1 = strong buy ... 5 = sell), k = Yahoo's label (buy, strong_buy, hold...),
  n  = number of analysts, tp = average 12-month price target, hi / lo = highest / lowest target,
  px = price when fetched, tr = average rating now, 1, 2 and 3 months ago (same 1-5 scale), nm = company name, t = when fetched (YYYY-MM-DDTHH, UTC).
Funds have no analyst ratings and are skipped (history.json "sec" marks them with "etf").
Each run refreshes only the stalest entries (at most LIMIT), so a full pass takes about a day of
15-minute runs and no single run gets slow. The previous file is passed in and kept for the rest.

Usage: fetch_analysts.py symbols.txt analysts.json [universe.txt] [history.json]
"""
import json, sys, time
from datetime import datetime, timezone, timedelta

LIMIT = 40          # symbols refreshed per run
MAX_AGE_H = 20      # an entry younger than this is not refreshed


def read_symbols(path):
    try:
        with open(path, encoding="utf-8") as f:
            return {w.upper() for ln in f for w in ln.split("#")[0].split()}
    except (FileNotFoundError, TypeError):
        return set()


def fetch(symbol):
    import yfinance as yf
    t = yf.Ticker(symbol)
    info = t.get_info() or {}
    if info.get("quoteType") in ("ETF", "MUTUALFUND"):
        return {"etf": 1}
    num = lambda k: float(info[k]) if isinstance(info.get(k), (int, float)) else None
    out = {"m": num("recommendationMean"), "k": info.get("recommendationKey") or None,
           "n": int(info.get("numberOfAnalystOpinions") or 0), "tp": num("targetMeanPrice"),
           "hi": num("targetHighPrice"), "lo": num("targetLowPrice"),
           "px": num("currentPrice") or num("regularMarketPrice"),
           "nm": info.get("shortName") or info.get("longName") or ""}
    try:  # monthly counts of strong buy ... strong sell, newest first (periods 0m, -1m, -2m, -3m)
        rec = t.recommendations
        tr = []
        for _, r in rec.iterrows():
            c = [float(r.get(k) or 0) for k in ("strongBuy", "buy", "hold", "sell", "strongSell")]
            tr.append(round(sum((i + 1) * x for i, x in enumerate(c)) / sum(c), 2) if sum(c) else None)
        if any(x is not None for x in tr):
            out["tr"] = tr[:4]
    except Exception:
        pass
    return {k: (round(v, 2) if isinstance(v, float) else v) for k, v in out.items() if v not in (None, "")}


def main(src, dst, universe=None, history=None):
    syms = read_symbols(src) | read_symbols(universe)
    syms = sorted(s for s in syms if "." not in s and "=" not in s and "^" not in s)  # US stocks only
    etf = set()
    try:
        with open(history, encoding="utf-8") as f:
            etf = {k for k, v in (json.load(f).get("sec") or {}).items() if v.get("etf")}
    except Exception:
        pass
    old = {}
    try:
        with open(dst, encoding="utf-8") as f:
            old = json.load(f).get("a") or {}
    except Exception:
        pass
    now = datetime.now(timezone.utc)
    today = now.strftime("%Y-%m-%dT%H")
    fresh_after = (now - timedelta(hours=MAX_AGE_H)).strftime("%Y-%m-%dT%H")
    a = {s: old[s] for s in syms if s in old and s not in etf}
    # stalest first; symbols never fetched come first of all
    todo = sorted((s for s in syms if s not in etf and (s not in a or a[s].get("t", "") < fresh_after)),
                  key=lambda s: a.get(s, {}).get("t", ""))[:LIMIT]
    done = 0
    for s in todo:
        try:
            got = fetch(s)
            if got.get("etf"):
                a.pop(s, None)
            else:
                got["t"] = today
                a[s] = got
                done += 1
        except Exception as e:
            print(f"analysts {s}: {e}", file=sys.stderr)
        time.sleep(0.4)
    out = {"updated": now.isoformat(timespec="seconds"), "a": a}
    with open(dst, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    print(f"analysts: refreshed {done}/{len(todo)}, {len(a)} stocks in file")


if __name__ == "__main__":
    main(*sys.argv[1:5])
