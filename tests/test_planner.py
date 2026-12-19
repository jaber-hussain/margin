from margin import app as app_mod
from margin.config import Config
from margin.db import Store


def make():
    cfg = Config()
    cfg.save = lambda: None
    return app_mod.Margin(cfg, Store(":memory:"), headless=True)


def test_plan_a_day_in_order_and_unplan():
    m = make()
    a, b, c = (m.store.add_task(t)["id"] for t in ("Write proposal", "Fix login", "Email Sara"))
    m.edit_task(b, {"estimate_min": 90})
    m.plan_day({"day": "2026-12-21", "ids": [b, a]})
    planned = m.store.q("SELECT id, plan_order, estimate_min FROM tasks WHERE planned_day='2026-12-21' ORDER BY plan_order")
    assert [(r["id"], r["plan_order"]) for r in planned] == [(b, 0), (a, 1)] and planned[0]["estimate_min"] == 90
    m.plan_day({"day": "2026-12-21", "ids": [a, c]})  # b taken off, c added
    assert m.store.get_task(b)["planned_day"] is None
    assert [r["id"] for r in m.store.q("SELECT id FROM tasks WHERE planned_day='2026-12-21' ORDER BY plan_order")] == [a, c]


def test_board_columns():
    m = make()
    t = m.store.add_task("Build the RAG demo")["id"]
    assert m.board_move(t, "doing")["doing"] == 1
    done = m.board_move(t, "done")
    assert done["done_at"] and done["doing"] == 0
    back = m.board_move(t, "todo")
    assert back["done_at"] is None and back["doing"] == 0
    try:
        m.board_move(t, "someday")
        raise AssertionError("bad column accepted")
    except app_mod.ApiError:
        pass
