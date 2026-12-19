import json
from pathlib import Path

import numpy as np

from margin import meetings, recorder
from margin.db import Store


def test_merge_labels_sides_and_drops_echo():
    you = [{"start": 0.5, "end": 3, "text": "I can send the quote by Friday"}]
    them = [{"start": 1.0, "end": 3, "text": "I can send the quote by Friday"},  # echo of my mic in the speakers
            {"start": 4.0, "end": 6, "text": "Great, and add the RAG demo"}]
    lines = meetings.merge(you, them)
    assert [(x["who"], x["text"]) for x in lines] == [("You", "I can send the quote by Friday"), ("Them", "Great, and add the RAG demo")]
    assert meetings.as_text(lines).splitlines()[1] == "[00:04] Them: Great, and add the RAG demo"


class FakeVoice:
    def __init__(self, by_name):
        self.by_name = by_name

    def transcribe(self, wav, language="auto"):
        return self.by_name[Path(wav).name]


def test_process_makes_notes_and_tasks_for_the_right_client(tmp_path, monkeypatch):
    s = Store(":memory:")
    aj = s.insert("clients", {"name": "AJ", "company": "Pumpkindeal", "stage": "won", "match": "tellajob"})
    row = meetings.start_row(s, "")
    s.update("meeting_notes", row["id"], {"end_ts": row["start_ts"] + 1800})
    you, them = tmp_path / "you.wav", tmp_path / "them.wav"
    recorder.write_wav(you, np.zeros(16000, dtype=np.int16))
    recorder.write_wav(them, np.zeros(16000, dtype=np.int16))
    voice = FakeVoice({"you.wav": [{"start": 1, "end": 2, "text": "I'll send the Pumpkindeal quote tomorrow"}],
                       "them.wav": [{"start": 3, "end": 4, "text": "Thanks, we will review the API docs"}]})
    from margin import brain
    monkeypatch.setattr(brain, "meeting_notes", lambda ai, text, title="": {
        "summary": "Quote and docs review.", "decisions": ["Go ahead with phase 1"],
        "actions": [{"title": "Send the quote", "owner": "me", "due": "tomorrow"},
                    {"title": "Review the API docs", "owner": "them", "due": ""}]})
    note = meetings.process(s, voice, None, row["id"], you, them)
    assert note["status"] == "done" and note["client_id"] == aj["id"]
    assert not you.exists() and not them.exists()  # audio deleted after transcribing
    lines = json.loads(note["transcript"])
    assert [x["who"] for x in lines] == ["You", "Them"]
    acts = json.loads(note["actions"])
    task = s.get_task(acts[0]["task_id"])
    assert task["title"] == "Send the quote" and task["client_id"] == aj["id"] and "tomorrow" in task["notes"]
    assert "task_id" not in acts[1]  # their action isn't my task


def test_silent_recording_and_no_ai(tmp_path):
    s = Store(":memory:")
    row = meetings.start_row(s, "Standup")
    you = recorder.write_wav(tmp_path / "you.wav", np.zeros(16000, dtype=np.int16))
    note = meetings.process(s, FakeVoice({"you.wav": []}), None, row["id"], you, None, ai_ready=False)
    assert note["status"] == "done" and "Nothing was heard" in note["error"]


def _stream(chunks, rate=16000):
    st = recorder._Stream.__new__(recorder._Stream)
    st.rate, st.channels, st.lock = rate, 1, __import__("threading").Lock()
    st.chunks = chunks
    return st


def test_recorder_keeps_real_pauses():
    tone = (np.ones(16000, dtype=np.int16) * 1000).tobytes()
    st = _stream([(10.0, tone), (12.0, tone)])  # a 1-second pause between two 1-second chunks
    a = st.samples(10.0, 13.0)
    assert a.size == 48000 and a[:16000].min() > 0 and a[16000:32000].max() == 0 and a[32000:].min() > 0


def test_recorder_ignores_clock_jitter():
    """Callback times wobble by milliseconds; every sample must still be there, in order, once."""
    rng = np.random.default_rng(0)
    chunks, pieces, t = [], [], 0.0
    for i in range(100):
        a = (np.arange(320) + i * 320).astype(np.int16)  # a ramp (0..31999): any overlap or gap breaks it
        pieces.append(a)
        chunks.append((t + rng.uniform(-0.006, 0.006), a.tobytes()))
        t += 320 / 16000
    st = _stream(chunks)
    out = st.samples(0.0, t)
    ramp = np.concatenate(pieces).astype(np.float32)
    got = out[: ramp.size].astype(np.float32)
    assert np.all(np.diff(got) > 0)  # strictly rising: nothing overwritten, no zeros inserted


def test_resampling_keeps_speech_and_removes_high_hiss():
    t = np.arange(48000) / 48000
    voice_band = np.sin(2 * np.pi * 1000 * t) * 3000
    hiss = np.sin(2 * np.pi * 13000 * t) * 3000  # too high for 16 kHz audio; unfiltered it would fold to 3 kHz
    out = recorder.to_16k((voice_band + hiss).astype(np.float32), 48000).astype(np.float32)[2000:-2000]
    spec = np.abs(np.fft.rfft(out))
    f = np.fft.rfftfreq(out.size, 1 / 16000)
    at = lambda hz: spec[np.argmin(np.abs(f - hz))]  # noqa: E731
    assert at(1000) > 100 * at(3000)


def test_speech_check():
    rng = np.random.default_rng(1)
    hiss = (rng.normal(0, 30, 16000 * 3)).astype(np.int16)  # quiet room noise
    assert not recorder.has_speech(hiss)
    talk = hiss.copy()
    t = np.arange(16000) / 16000
    talk[16000:32000] += (np.sin(2 * np.pi * 220 * t) * 6000).astype(np.int16)  # one second of "voice"
    assert recorder.has_speech(talk)


def test_nothing_heard_when_no_side_has_speech():
    s = Store(":memory:")
    row = meetings.start_row(s, "")
    note = meetings.process(s, FakeVoice({}), None, row["id"], None, None)
    assert "Nothing was heard" in note["error"]


def test_urdu_sides_are_rewritten(tmp_path):
    s = Store(":memory:")
    row = meetings.start_row(s, "")

    class UrduVoice(FakeVoice):
        last_language = "hi"

    you = recorder.write_wav(tmp_path / "you.wav", np.zeros(16000, dtype=np.int16))
    v = UrduVoice({"you.wav": [{"start": 0, "end": 2, "text": "मुझे कल रिमाइंड कर देना"}]})
    note = meetings.process(s, v, None, row["id"], you, None, ai_ready=False,
                            rewrite=lambda lines: ["mujhe kal remind kar dena" for _ in lines])
    assert json.loads(note["transcript"])[0]["text"] == "mujhe kal remind kar dena"
