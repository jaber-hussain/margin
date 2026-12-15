from datetime import datetime, timedelta, timezone

import pytest

from margin.capture import guess
from margin.timeparse import next_occurrence, parse

TZ = timezone(timedelta(hours=5))
NOW = datetime(2026, 12, 15, 10, 0, tzinfo=TZ)  # Tuesday 10:00


def at(y, mo, d, h=9, mi=0):
    return datetime(y, mo, d, h, mi, tzinfo=TZ)


@pytest.mark.parametrize(
    "text,when,title",
    [
        ("call Ahmed about the quote friday 4pm", at(2026, 12, 18, 16), "call Ahmed about the quote"),
        ("remind me to send invoice tomorrow", at(2026, 12, 16, 9), "send invoice"),
        ("standup in 20 min", NOW + timedelta(minutes=20), "standup"),
        ("stretch in an hour", NOW + timedelta(hours=1), "stretch"),
        ("tea in half an hour", NOW + timedelta(minutes=30), "tea"),
        ("pay rent on 1/1", at(2027, 1, 1), "pay rent"),
        ("demo call 18 dec at 3pm", at(2026, 12, 18, 15), "demo call"),
        ("demo call dec 18th 3:30pm", at(2026, 12, 18, 15, 30), "demo call"),
        ("ship v1 2026-12-20", at(2026, 12, 20), "ship v1"),
        ("gym at 6", at(2026, 12, 15, 18), "gym"),
        ("check server 17:45", at(2026, 12, 15, 17, 45), "check server"),
        ("water plants 8am", at(2026, 12, 16, 8), "water plants"),  # 8am already passed today
        ("watch talk tonight", at(2026, 12, 15, 20), "watch talk"),
        ("watch talk tonight at 9pm", at(2026, 12, 15, 21), "watch talk"),
        ("review PR tomorrow morning", at(2026, 12, 16, 9), "review PR"),
        ("plan week next monday", at(2026, 12, 21), "plan week"),
        ("lunch with Sara thu noon", at(2026, 12, 17, 12), "lunch with Sara"),
        ("follow up with Sara in 3 days at 11am", at(2026, 12, 18, 11), "follow up with Sara"),
        ("taxes day after tomorrow", at(2026, 12, 17), "taxes"),
        ("tuesday 9am thing", at(2026, 12, 22, 9), "thing"),  # today is Tuesday but 9am passed
        ("tuesday 4pm thing", at(2026, 12, 15, 16), "thing"),
    ],
)
def test_parse_when_and_title(text, when, title):
    p = parse(text, NOW)
    assert p.when == when, text
    assert p.title == title, text


@pytest.mark.parametrize("text", ["buy milk", "send 3 invoices", "read the RAG paper", "fix bug #42"])
def test_no_time(text):
    p = parse(text, NOW)
    assert p.when is None
    assert p.title == text


def test_repeat_weekly():
    p = parse("send weekly report every monday 10am", NOW)
    assert p.repeat == "weekly:0"
    assert p.when == at(2026, 12, 21, 10)
    assert p.title == "send weekly report"


def test_repeat_daily_time_passed():
    p = parse("drink water every day at 9am", NOW)
    assert p.repeat == "daily"
    assert p.when == at(2026, 12, 16, 9)


def test_repeat_weekdays_and_morning():
    p = parse("check job boards weekdays 11am", NOW)
    assert p.repeat == "weekdays" and p.when == at(2026, 12, 15, 11)
    p = parse("journal every evening", NOW)
    assert p.repeat == "daily" and p.when == at(2026, 12, 15, 18)


def test_next_occurrence():
    fri = at(2026, 12, 18, 9)
    assert next_occurrence("weekdays", fri, fri) == at(2026, 12, 21, 9)
    assert next_occurrence("monthly", at(2026, 1, 31), at(2026, 1, 31)) == at(2026, 2, 28)
    assert next_occurrence("monthly", at(2026, 12, 5), at(2026, 12, 5)) == at(2027, 1, 5)


def test_capture_kinds():
    assert guess("idea: RAG demo for real-estate agents", NOW).kind == "note"
    assert guess("buy milk", NOW).kind == "note"
    assert guess("todo: buy milk", NOW).kind == "task"
    g = guess("call Ahmed friday 4pm", NOW)
    assert g.kind == "reminder" and g.title == "call Ahmed"
    g = guess("todo: send proposal tomorrow", NOW)
    assert g.kind == "reminder" and g.title == "send proposal"
    assert guess("line one\nline two at 5pm", NOW).kind == "note"
    assert guess("buy milk", NOW, force="task").kind == "task"
    assert guess("remind me to stretch", NOW).when is None
