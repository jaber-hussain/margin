import time

from margin.db import Store
from margin.reminders import Engine


class FakePhone:
    def __init__(self):
        self.published = {}  # seq -> at_ts
        self.cancelled = []

    def publish(self, seq, title, message, at_ts=None, **kw):
        self.published[seq] = at_ts
        return {}

    def cancel(self, seq):
        self.cancelled.append(seq)
        self.published.pop(seq, None)


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


def make(phone_on=True):
    store = Store(":memory:")
    phone = FakePhone()
    clock = Clock(1_800_000_000)
    alerts = []
    factory = (lambda: phone) if phone_on else (lambda: None)
    factory.raw = lambda: phone
    eng = Engine(store, factory, on_alert=alerts.extend, clock=clock)
    return store, phone, clock, eng, alerts


def test_fire_and_missed():
    store, phone, clock, eng, alerts = make()
    store.add_task("soon", remind_at=int(clock.t) + 60)
    store.add_task("long ago", remind_at=int(clock.t) - 3600)  # PC was off
    eng.tick()
    assert [a["title"] for a in alerts] == ["long ago"]
    assert alerts[0]["missed"] == 1
    clock.t += 61
    eng.tick()
    assert alerts[-1]["title"] == "soon" and alerts[-1]["missed"] == 0
    assert len(store.open_alerts()) == 2


def test_phone_scheduled_updated_and_cancelled():
    store, phone, clock, eng, alerts = make()
    t = store.add_task("call Sara", remind_at=int(clock.t) + 3600)
    far = store.add_task("far away", remind_at=int(clock.t) + 10 * 86400)
    eng.sync_phone(force=True)
    seq1 = f"margin-t{t['id']}-{t['remind_at']}"
    assert phone.published == {seq1: t["remind_at"]}  # far one is beyond 3 days
    # edit time -> new push, old one cancelled
    store.update_task(t["id"], remind_at=int(clock.t) + 7200)
    eng.mark_changed()
    eng.sync_phone()
    assert seq1 in phone.cancelled
    assert len(phone.published) == 1
    # done -> cancelled
    store.set_done(t["id"], True)
    eng.mark_changed()
    eng.sync_phone()
    assert phone.published == {}
    assert store.get_task(far["id"])["phone_seq"] is None


def test_repeat_rolls_forward():
    store, phone, clock, eng, alerts = make()
    t = store.add_task("standup", remind_at=int(clock.t) + 10, repeat="daily")
    clock.t += 30
    eng.tick()
    row = store.get_task(t["id"])
    assert row["remind_state"] == "pending"
    assert row["remind_at"] == t["remind_at"] + 86400
    assert len(alerts) == 1


def test_phone_disabled_cancels_future_pushes():
    store, phone, clock, eng, alerts = make()
    store.add_task("x", remind_at=int(clock.t) + 3600)
    store.add_task("y", remind_at=int(clock.t) + 7200)
    eng.sync_phone(force=True)
    assert len(phone.published) == 2
    eng.phone_factory = lambda: None
    eng.phone_factory.raw = lambda: phone
    eng.sync_phone(force=True)
    assert phone.published == {}


def test_notes_crud():
    store = Store(":memory:")
    n = store.add_note("hello", color="blue")
    store.update_note(n["id"], body="hello world", pinned=1)
    assert store.list_notes()[0]["body"] == "hello world"
    store.delete_note(n["id"])
    assert store.list_notes() == []
    store.restore_note(n["id"])
    assert len(store.list_notes()) == 1
