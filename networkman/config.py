from pathlib import Path

ROOT_DIR: Path = Path(__file__).parent.parent

OUTPUT_DIR: Path = ROOT_DIR / "output"
OUTPUT_FILEPATH: str = str(OUTPUT_DIR / "flows.parquet")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

DB_PATH = OUTPUT_DIR / "networkman.db"
QUERIES_PATH: Path = ROOT_DIR / "networkman" / "db" / "queries"
