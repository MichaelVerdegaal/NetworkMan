from pathlib import Path

from nfstream import NFStreamer

OUTPUT_DIR: Path = Path(__file__).parent / "output"
OUTPUT_FILE: str = str(OUTPUT_DIR / "flows.csv")
INTERFACE: str = "enp34s0"
print(f"Using interface {INTERFACE=}")

# We display all streamer parameters with their default values.
# See documentation for detailed information about each parameter.
# https://www.nfstream.org/docs/api#nfstreamer
my_streamer = NFStreamer(
    source=INTERFACE,
    promiscuous_mode=False,
    n_dissections=20,
    n_meters=1,
    max_nflows=10,
    active_timeout=30,
    idle_timeout=5,
)
print(f"my_streamer={my_streamer.__dict__}")
n = my_streamer.to_csv(path=OUTPUT_FILE, flows_per_file=10, rotate_files=5)
