from margin.voice import MODELS, Voice, vocabulary


def big(path, mb=120):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.truncate(mb * 1024 * 1024)


def test_prefers_the_accurate_model_and_ignores_partial_downloads(tmp_path):
    v = Voice(tmp_path)
    assert v.model() is None
    big(v.dir / MODELS["fast"][0])
    assert v.model_key() == "fast"
    big(v.dir / (MODELS["best"][0] + ".part"))  # still downloading
    assert v.model_key() == "fast"
    big(v.dir / MODELS["best"][0])
    assert v.model_key() == "best" and v.status()["model_label"].startswith("large-v3 (most")


def test_vocabulary_lists_clients_first_once():
    w = vocabulary(["Pumpkindeal", "pumpkindeal", "AJ", "", "Tellajob"])
    assert w.startswith("Pumpkindeal, Tellajob. RAG, LLM")
