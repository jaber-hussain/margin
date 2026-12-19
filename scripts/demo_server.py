"""Run Margin on sample data (data-demo/) with the clock set to a fixed working afternoon, for screenshots.

    .venv\\Scripts\\python.exe scripts\\demo_server.py [port]

Your real data is never touched. Needs the test-only package time-machine.
"""

import os
import sys
from datetime import datetime
from pathlib import Path

import time_machine

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "data-demo"
DEMO.mkdir(exist_ok=True)
os.environ["MARGIN_DATA_DIR"] = str(DEMO)
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

NOW = datetime(2026, 12, 17, 16, 20).astimezone()  # a Thursday afternoon
traveller = time_machine.travel(NOW, tick=True)
traveller.start()

from margin import app as app_mod  # noqa: E402

_init = app_mod.Margin.__init__


def _init_and_seed(self, *a, **kw):
    _init(self, *a, **kw)
    import demo_data
    demo_data.seed(self)


app_mod.Margin.__init__ = _init_and_seed
app_mod.main(["--server-only", "--port", sys.argv[1] if len(sys.argv) > 1 else "47823"])
