"""Run the pad UI in a normal browser against a separate dev database (data-dev/).

Phone push is turned off for dev data so test reminders never leave the PC.
"""

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEV = ROOT / "data-dev"
DEV.mkdir(exist_ok=True)
cfg_file = DEV / "config.json"
cfg = json.loads(cfg_file.read_text(encoding="utf-8-sig")) if cfg_file.exists() else {}
cfg.update(phone_enabled=False, backup_dir=str(DEV / "backups"))
cfg_file.write_text(json.dumps(cfg, indent=2))

os.environ["MARGIN_DATA_DIR"] = str(DEV)
sys.path.insert(0, str(ROOT))

from margin.app import main  # noqa: E402

main(["--server-only", "--port", sys.argv[1] if len(sys.argv) > 1 else "47822"])
