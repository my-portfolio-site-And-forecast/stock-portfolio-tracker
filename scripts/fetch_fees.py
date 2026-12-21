#!/usr/bin/env python3
"""Yearly management fees (expense ratios) of the funds/ETFs in symbols.txt, from Yahoo Finance.

Writes fees.json: {"updated": ISO time, "f": {SYMBOL: {"er": percent a year, "t": "YYYY-MM-DD"}}}
  er = net expense ratio in percent (0.03 means 0.03% a year), null when Yahoo has none. Plain stocks have no management fee and get {"er": 0, "stk": 1}.
Each entry is refreshed about once a week; the previous file is passed in and kept for the rest,
so a run where everything is fresh does no network calls.

Usage: fetch_fees.py symbols.txt fees.json [history.json]
"""
import json, os, sys, time
from datetime import datetime, timezone, timedelta

MAX_AGE_D = 6      # refresh entries older than this (the workflow runs often, so this means weekly)
LIMIT = 40         # symbols fetched per run at most


def read_symbols(path):
    try:
        with open(path, encoding="utf-8") as f:
            return {w.upper() for ln in f for w in ln.split("#")[0].split()}
    except (FileNotFoundError, TypeError):
        return set()


def num(v):
    return float(v) if isinstance(v, (int, float)) and v == v else None


def fetch(symbol):
    import yfinance as yf
    t = yf.Ticker(symbol)
    info = t.get_info() or {}
    if info.get("quoteType") not in ("ETF", "MUTUALFUND"):
        return {"er": 0, "stk": 1} if info.get("quoteType") == "EQUITY" else None
    er = num(info.get("netExpenseRatio"))                 # already in percent
    if er is None and num(info.get("annualReportExpenseRatio")) is not None:
        er = num(info.get("annualReportExpenseRatio")) * 100  # a fraction
    if er is None:
        try:  # fund operations table: "Annual Report Expense Ratio" as a fraction
            ops = t.funds_data.fund_operations
            row = next(i for i in ops.index if "Expense Ratio" in str(i))
            er = num(ops.loc[row].iloc[0])
            er = er * 100 if er is not None else None
        except Exception:
            pass
    return {"er": round(er, 4)} if er is not None and 0 <= er < 10 else None


def main(src, dst, history=None):
    syms = sorted(s for s in read_symbols(src) if "." not in s and "=" not in s and "^" not in s)  # US symbols
    sec = {}  # sector info per symbol, funds marked with "etf": sectors.json in the repo, then history.json
    for path in (os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sectors.json"), history):
        try:
            with open(path, encoding="utf-8") as fh:
                d = json.load(fh)
                sec.update(d.get("sec", d) if path == history else d)
        except Exception:
            pass
    old = {}
    try:
        with open(dst, encoding="utf-8") as f:
            old = json.load(f).get("f") or {}
    except Exception:
        pass
    now = datetime.now(timezone.utc)
    today = now.strftime("%Y-%m-%d")
    fresh_after = (now - timedelta(days=MAX_AGE_D)).strftime("%Y-%m-%d")
    f = {s: old[s] for s in syms if s in old}
    for s in syms:  # stocks known from history.json need no call
        if s not in f and s in sec and not sec[s].get("etf"):
            f[s] = {"er": 0, "stk": 1, "t": today}
    todo = sorted((s for s in syms if s not in f or (f[s].get("t", "") < fresh_after and not f[s].get("stk"))),
                  key=lambda s: f.get(s, {}).get("t", ""))[:LIMIT]
    done = 0
    for s in todo:
        try:
            got = fetch(s)
        except Exception as e:
            got = None
            print(f"fees {s}: {e}", file=sys.stderr)
        if not got:  # no figure from Yahoo: keep the last one, and try again next week rather than every run
            got = {k: v for k, v in f.get(s, {"er": None}).items() if k != "t"}
        got["t"] = today
        f[s] = got
        done += got.get("er") is not None
        time.sleep(0.4)
    with open(dst, "w", encoding="utf-8") as fh:
        json.dump({"updated": now.isoformat(timespec="seconds"), "f": f}, fh, separators=(",", ":"))
    print(f"fees: refreshed {done}/{len(todo)}, {len(f)} symbols in file")


if __name__ == "__main__":
    main(*sys.argv[1:4])
