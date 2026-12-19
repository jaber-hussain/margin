import io
import json
from datetime import datetime

from margin import billing, fx, insights
from margin.db import Store


def ts(day):
    return int(datetime.strptime(day, "%Y-%m-%d").replace(hour=12).timestamp())


def test_rate_of_the_day_and_fallbacks():
    s = Store(":memory:")
    fx.set_rate(s, "usd", "pkr", 280, day="2026-12-01")
    fx.set_rate(s, "USD", "PKR", 285, day="2026-12-15")
    assert fx.rate(s, "USD", "PKR", ts("2026-12-10")) == 280
    assert fx.rate(s, "USD", "PKR", ts("2026-12-20")) == 285
    assert fx.rate(s, "USD", "PKR", ts("2026-11-01")) == 280  # before any rate: the earliest one
    assert fx.rate(s, "EUR", "PKR") is None and fx.rate(s, "PKR", "PKR") == 1.0
    fx.set_rate(s, "USD", "PKR", 286, day="2026-12-15")  # same day again: replaced
    assert fx.rate(s, "USD", "PKR", ts("2026-12-15")) == 286


def test_salary_retainer_and_upwork_add_up_in_pkr():
    s = Store(":memory:")
    job = s.insert("clients", {"name": "Bilal", "company": "RemoteCo", "stage": "won", "billing": "salary",
                               "monthly_amount": 1000, "currency": "USD", "billing_day": 1})
    ret = s.insert("clients", {"name": "AJ", "company": "Pumpkindeal", "stage": "won", "billing": "monthly",
                               "monthly_amount": 750, "currency": "USD"})
    up = s.insert("clients", {"name": "Sara", "company": "ClinicCo", "stage": "won", "billing": "upwork_hourly",
                              "rate": 25, "fee_pct": 10, "currency": "USD"})
    ms, me = billing.month_bounds()
    p1 = billing.log_salary(s, job["id"])                      # 1000
    p2 = billing.log_platform_payment(s, ret["id"], 750, "Dec")  # 750
    p3 = billing.log_platform_payment(s, up["id"], 200, "Week")  # 180 after the 10% fee
    early, late = ms + 86400, ms + 2 * 86400
    s.x("UPDATE payments SET ts=? WHERE id IN (?,?)", (early, p1["id"], p2["id"]))
    s.x("UPDATE payments SET ts=? WHERE id=?", (late, p3["id"]))
    fx.set_rate(s, "USD", "PKR", 280, day=datetime.fromtimestamp(early).date().isoformat())
    fx.set_rate(s, "USD", "PKR", 290, day=datetime.fromtimestamp(late).date().isoformat())
    total, missing = fx.payments_in_home(s, "PKR", ms, me)
    assert (total, missing) == ((1000 + 750) * 280 + 180 * 290, [])

    facts = insights.business_facts(s, home="PKR")
    assert facts["home"]["received"] == total
    assert "in your home currency (PKR), converted by Margin: received this month PKR 542,200" in \
        insights.business_context("how much did I earn in total?", facts)


def test_missing_rate_is_reported_not_guessed():
    s = Store(":memory:")
    total, missing = fx.convert(s, {"USD": 100, "EUR": 50, "PKR": 1000}, "PKR")
    assert total == 1000 and sorted(missing) == ["EUR", "USD"]


def test_fetch_reads_rates_relative_to_home(monkeypatch):
    s = Store(":memory:")
    body = json.dumps({"result": "success", "time_last_update_unix": ts("2026-12-19"),
                       "rates": {"PKR": 1, "USD": 0.0035714, "EUR": 0.0033}}).encode()

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(fx.urllib.request, "urlopen", lambda req, timeout=10: Resp(body))
    got = fx.fetch(s, "PKR", ["USD", "usd", "PKR"])
    assert got == {"USD": round(1 / 0.0035714, 6)}
    assert round(fx.rate(s, "USD", "PKR"), 1) == 280.0
