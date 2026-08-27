from nfstream import NFStreamer

from networkman.config import OUTPUT_DIR, OUTPUT_FILENAME

SOURCE: str = "enp34s0"
print(f"Capturing flows from '{SOURCE}'")

# https://www.nfstream.org/docs/api#nfstreamer
my_streamer = NFStreamer(
    source=SOURCE,
    promiscuous_mode=False,
    n_dissections=20,
    n_meters=1,
    max_nflows=50,
    active_timeout=30,
    idle_timeout=5,
)

capture_list: list[pl.DataFrame] = []

# Save the DataFrame to a CSV file
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
df.to_csv(OUTPUT_FILENAME, index=False, sep=";")
