"""Exchange rates into your home currency (e.g. PKR), kept with their date.

A payment is converted at the rate of the day it arrived (the closest earlier rate Margin has); money still
expected is converted at the latest rate. Rates come from you (Settings / Money) or, when you ask, from
open.er-api.com, a free service that needs no key and is sent nothing but the currency code.
"""

from __future__ import annotations

import json
import logging
import urllib.request
from datetime import datetime

from .db import Store, now_ts

log = logging.getLogger("margin.fx")
FETCH_URL = "https://open.er-api.com/v6/latest/{home}"


def _day(ts: int | None = None) -> str:
    return (datetime.fromtimestamp(ts) if ts else datetime.now()).date().isoformat()


def set_rate(store: Store, base: str, quote: str, rate: float, day: str | None = None, source: str = "manual") -> None:
    """1 base = rate quote (e.g. 1 USD = 280.5 PKR) on that day."""
    base, quote = base.upper().strip(), quote.upper().strip()
    if not base or not quote or base == quote or not rate or rate <= 0:
        raise ValueError("A rate needs two different currencies and a positive number")
    store.x("""INSERT INTO fx_rates(day, base, quote, rate, source, created_at) VALUES(?,?,?,?,?,?)
               ON CONFLICT(day, base, quote) DO UPDATE SET rate=excluded.rate, source=excluded.source,
               created_at=excluded.created_at""", (day or _day(), base, quote, float(rate), source, now_ts()))


def rate(store: Store, base: str, quote: str, ts: int | None = None) -> float | None:
    """How many `quote` one `base` was worth on that day: the closest rate on or before it, else the
    earliest one after. None if Margin has never had a rate for this pair."""
    base, quote = (base or "").upper(), (quote or "").upper()
    if base == quote:
        return 1.0
    day = _day(ts)
    row = store.one("SELECT rate FROM fx_rates WHERE base=? AND quote=? AND day<=? ORDER BY day DESC LIMIT 1", (base, quote, day))
    if not row:
        row = store.one("SELECT rate FROM fx_rates WHERE base=? AND quote=? ORDER BY day LIMIT 1", (base, quote))
    return float(row["rate"]) if row else None


def latest(store: Store, home: str) -> list[dict]:
    """The newest rate into `home` for every currency Margin has a rate for."""
    return store.q("""SELECT f.base, f.quote, f.rate, f.day, f.source FROM fx_rates f
                      JOIN (SELECT base, MAX(day) AS d FROM fx_rates WHERE quote=? GROUP BY base) m
                      ON m.base=f.base AND m.d=f.day WHERE f.quote=? ORDER BY f.base""", (home.upper(), home.upper()))


def fetch(store: Store, home: str, currencies: list[str]) -> dict:
    """Today's rates for `currencies` into `home` from open.er-api.com. Returns {currency: rate}."""
    home = home.upper()
    req = urllib.request.Request(FETCH_URL.format(home=home), headers={"User-Agent": "margin-desk"})
    with urllib.request.urlopen(req, timeout=10) as r:
        data = json.loads(r.read().decode("utf-8"))
    if data.get("result") != "success":
        raise ValueError(data.get("error-type") or "the rate service said no")
    day = datetime.fromtimestamp(int(data.get("time_last_update_unix") or now_ts())).date().isoformat()
    got = {}
    for cur in {c.upper() for c in currencies if c and c.upper() != home}:
        per_home = (data.get("rates") or {}).get(cur)
        if per_home:  # 1 home = per_home cur, so 1 cur = 1/per_home home
            got[cur] = round(1 / float(per_home), 6)
            set_rate(store, cur, home, got[cur], day=day, source="open.er-api.com")
    return got


def convert(store: Store, amounts: dict[str, float], home: str, ts: int | None = None) -> tuple[float, list[str]]:
    """Sum {currency: amount} in `home` at the rate of that day. Returns (total, currencies with no rate)."""
    total, missing = 0.0, []
    for cur, amt in amounts.items():
        if not amt:
            continue
        r = rate(store, cur, home, ts)
        if r is None:
            missing.append(cur)
            continue
        total += amt * r
    return round(total, 2), missing


def payments_in_home(store: Store, home: str, start: int, end: int) -> tuple[float, list[str]]:
    """Money received between start and end, each payment at the rate of its own day."""
    total, missing = 0.0, set()
    for p in store.q("SELECT amount, currency, ts FROM payments WHERE deleted_at IS NULL AND ts>=? AND ts<?", (start, end)):
        r = rate(store, p["currency"] or "USD", home, p["ts"])
        if r is None:
            missing.add((p["currency"] or "USD").upper())
            continue
        total += float(p["amount"] or 0) * r
    return round(total, 2), sorted(missing)


