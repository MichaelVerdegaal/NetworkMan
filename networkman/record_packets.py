from nfstream import NFStreamer

from .config import INTERFACE, OUTPUT_DIR, OUTPUT_FILENAME

print(f"Capturing flows on interface '{INTERFACE}'")

# https://www.nfstream.org/docs/api#nfstreamer
my_streamer = NFStreamer(
    source=INTERFACE,
    promiscuous_mode=False,
    n_dissections=20,
    n_meters=1,
    max_nflows=50,
    active_timeout=30,
    idle_timeout=5,
)
df = my_streamer.to_pandas()

# Save the DataFrame to a CSV file
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
df.to_csv(OUTPUT_FILENAME, index=False, sep=";")
