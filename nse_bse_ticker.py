"""Indian equity identity and provenance checks. No network or guessed tickers."""
import datetime as dt
import json
import os
import re
from urllib.parse import urlparse

IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
EXCHANGES = {"NSE": ("nseindia.com", "nseindia.in"), "BSE": ("bseindia.com",)}

def today():
    return dt.datetime.now(IST).date()

def source_url(url, official=None):
    p = urlparse(str(url))
    host = (p.hostname or "").lower()
    if p.scheme != "https" or not host or p.username or p.password:
        raise ValueError("a public HTTPS source URL is required")
    if official and not any(host == d or host.endswith("." + d) for d in official):
        raise ValueError("source must be an official exchange URL")
    return str(url)

def listings(path=None):
    path = path or os.environ.get("INDIA_LISTINGS", "trader/listings.json")
    try:
        with open(path, encoding="utf-8") as f: doc = json.load(f)
    except (OSError, ValueError) as e:
        raise ValueError("Need verified NSE/BSE stock listings at %s: %s" % (path, e))
    date = dt.date.fromisoformat(doc["as_of"])
    if not 0 <= (today() - date).days <= 7:
        raise ValueError("refresh listings from the exchanges; snapshot must be within 7 days")
    out = {}
    for row in doc["securities"]:
        ex = row.get("exchange")
        if ex not in EXCHANGES: raise ValueError("listing exchange must be NSE or BSE")
        source_url(row.get("source_url"), EXCHANGES[ex])
        symbol = str(row.get("symbol", "")).upper()
        pattern = r"[A-Z0-9&-]+" if ex == "NSE" else r"[0-9]{6}"
        if not re.fullmatch(pattern, symbol): raise ValueError("invalid exchange symbol")
        if (row.get("instrument_type") != "stock" or row.get("status") != "active"
                or not re.fullmatch(r"IN[A-Z0-9]{10}", row.get("isin", ""))):
            continue
        key = ex + ":" + symbol
        if key in out: raise ValueError("duplicate listing: " + key)
        out[key] = row
    return out

def resolve(ticker, registry=None):
    t = str(ticker).strip().upper()
    reg = listings() if registry is None else registry
    if t.endswith(".NS"): t = "NSE:" + t[:-3]
    if t.endswith(".BO"): t = "BSE:" + t[:-3]
    if ":" not in t:
        matches = [k for k in reg if k.split(":", 1)[1] == t]
        if len(matches) != 1:
            raise ValueError("unverified or ambiguous Indian stock: " + t)
        t = matches[0]
    if t not in reg: raise ValueError("not an active verified NSE/BSE Indian stock: " + t)
    return t

def require_stock(ticker):
    canonical = resolve(ticker)
    if canonical != ticker:
        raise ValueError("use canonical exchange identity " + canonical)
    return canonical

def is_valid_ticker(ticker):
    try: require_stock(ticker); return True
    except (ValueError, KeyError, TypeError): return False

def validate_symbols(symbols):
    reg = listings()
    for t in symbols:
        if resolve(t, reg) != t: raise ValueError("use canonical exchange identity " + resolve(t, reg))

def evidence(row):
    source_url(row.get("source_url"))
    dt.date.fromisoformat(row["as_of"])
    if row.get("currency", "INR") != "INR": raise ValueError("Indian edition requires INR")
    return row
