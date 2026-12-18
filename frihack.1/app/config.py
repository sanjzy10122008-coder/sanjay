import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

DB_PATH = Path(os.getenv("INDUSTRYX_DB_PATH", str(DATA_DIR / "industryx.db")))
SECRET_KEY = os.getenv("INDUSTRYX_SECRET_KEY", "industryx-enterprise-ops-secret-key-2026")
TOKEN_TTL_SECONDS = int(os.getenv("INDUSTRYX_TOKEN_TTL", str(60 * 60 * 24 * 7)))
APP_NAME = "INDUSTRYX"
APP_VERSION = "1.0.0"
