from pathlib import Path

ROOT_DIR: Path = Path(__file__).parent.parent
OUTPUT_DIR: Path = ROOT_DIR / "output"
OUTPUT_FILENAME: str = str(OUTPUT_DIR / "flows.csv")
INTERFACE: str = "enp34s0"
