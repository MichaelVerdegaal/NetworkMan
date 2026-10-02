import os
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT_DIR: Path = Path(__file__).parent.parent

OUTPUT_DIR: Path = ROOT_DIR / "output"
OUTPUT_FILEPATH: str = str(OUTPUT_DIR / "flows.parquet")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

DB_PATH = OUTPUT_DIR / "networkman.db"

DISPLAY_TIMEZONE_ENV: str = "NETWORKMAN_TIMEZONE"
DEFAULT_DISPLAY_TIMEZONE: str = "Europe/Amsterdam"
DISPLAY_TIMEZONE_NAME: str = os.getenv(
    DISPLAY_TIMEZONE_ENV,
    DEFAULT_DISPLAY_TIMEZONE,
)
DISPLAY_TIMEZONE: ZoneInfo = ZoneInfo(DISPLAY_TIMEZONE_NAME)
