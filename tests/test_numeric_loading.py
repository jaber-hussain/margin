"""Use fresh interpreters because audio tests already import NumPy."""

import os
import subprocess
import sys
from pathlib import Path

import pytest


@pytest.mark.parametrize("first", ["search", "audio"])
def test_numeric_features_load_on_demand(first, tmp_path):
    env = dict(os.environ, MARGIN_DATA_DIR=str(tmp_path))
    if first == "audio":
        env["OPENBLAS_NUM_THREADS"] = "2"
    else:
        env.pop("OPENBLAS_NUM_THREADS", None)
    subprocess.run([sys.executable, "-c", """
import os, sys
from margin import recorder, search
from margin.db import Store

class LocalVectors:
    def embed(self, texts, model):
        return [[1, 0] if 'clinic' in text else [0, 1] for text in texts]

store = Store(':memory:')
index = search.Index(store, LocalVectors())
assert not index.search('clinic')
assert 'numpy' not in sys.modules
threads = os.getenv('OPENBLAS_NUM_THREADS')

def find():
    store.add_note('clinic appointment')
    store.add_note('unrelated')
    assert index.update() == 2
    # Reopen from saved vectors, exercising both normalization and ranking.
    hits = search.Index(store, LocalVectors()).search('clinic')
    assert [hit['label'] for hit in hits] == ['clinic appointment']

def audio():
    assert len(recorder._lowpass_kernel(48000)) == 255

for operation in ([find, audio] if sys.argv[1] == 'search' else [audio, find]):
    operation()
    assert 'numpy' in sys.modules
    assert os.getenv('OPENBLAS_NUM_THREADS') == threads
store.close()
""", first], cwd=Path(__file__).resolve().parents[1], env=env, check=True)
