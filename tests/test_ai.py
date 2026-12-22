import pytest

from margin import toolkit
from margin.ai import AIError, LocalAI


def fake(monkeypatch, reason="stop"):
    ai, sent = LocalAI(), []
    monkeypatch.setattr(ai, "pick_model", lambda: "m")
    monkeypatch.setattr(ai, "_req", lambda method, path, body=None, timeout=0: sent.append(body) or {"message": {"content": "hi"}, "done_reason": reason})
    return ai, sent


def test_prompt_run_leaves_the_rest_of_the_window_for_the_answer(monkeypatch):
    ai, sent = fake(monkeypatch)
    assert toolkit.run_prompt(ai, "Plan this: {{input}}", "a web tool")["cut"] is False
    assert sent[0]["options"]["num_ctx"] == 8192 and sent[0]["options"]["num_predict"] > 7000
    toolkit.run_prompt(ai, "Summarise", "x" * 18000)
    o = sent[1]["options"]
    assert o["num_ctx"] == 16384 and 1000 <= o["num_predict"] < 16384 - 6000


def test_prompt_run_says_when_the_answer_was_cut(monkeypatch):
    ai, _ = fake(monkeypatch, "length")
    assert toolkit.run_prompt(ai, "Go", "")["cut"] is True


def test_a_prompt_too_long_for_the_model_is_refused(monkeypatch):
    ai, sent = fake(monkeypatch)
    with pytest.raises(AIError):
        toolkit.run_prompt(ai, "Go", "x" * 60000)
    assert not sent
