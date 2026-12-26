from pathlib import Path

import app.config as config

ROOT = Path(__file__).resolve().parents[1]
config.CONFIG_DIR = ROOT / "config"
config.DATA_ROOT = ROOT / "data"
