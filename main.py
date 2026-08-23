from nfstream import NFStreamer

INTERFACE: str = "enp34s0"
print(f"{INTERFACE=}")

# We display all streamer parameters with their default values.
# See documentation for detailed information about each parameter.
# https://www.nfstream.org/docs/api#nfstreamer
my_streamer = NFStreamer(
    source=INTERFACE,
    promiscuous_mode=False,
    n_dissections=0,
    n_meters=1,
    max_nflows=10,
    active_timeout=30,
    idle_timeout=5,
)
print(f"my_streamer={my_streamer.__dict__}")

for flow in my_streamer:
    print(flow)  # print it.
