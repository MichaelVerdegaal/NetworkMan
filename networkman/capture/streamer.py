from nfstream import NFStreamer


def init_streamer(
    capture_source: str,
    max_nflows: int = 100,
    n_meters: int = 1,
    n_dissections: int = 1,
    active_timeout: int = 60,
    idle_timeout: int = 5,
    system_visibility_mode: bool = False,
) -> NFStreamer:
    """
    Initialize an NFStreamer instance with the given parameters.

    See https://www.nfstream.org/docs/api#nfstreamer for more details.

    Args:
        capture_source (str): Network interface or pcap file
        max_nflows (int, optional): Maximum number of flows to capture, set to 0 for unlimited.
        n_meters (int, optional): Number of meters
        n_dissections (int, optional): Number of dissections
        active_timeout (int, optional): Active timeout in seconds
        idle_timeout (int, optional): Idle timeout in seconds
        system_visibility_mode (bool, optional): Enable system visibility mode

    Returns:
        NFStreamer: Initialized NFStreamer instance.
    """
    live_capture: bool = not capture_source.endswith(".pcap")
    my_streamer: NFStreamer = NFStreamer(
        source=capture_source,
        n_dissections=n_dissections,
        n_meters=n_meters,
        max_nflows=max_nflows if live_capture else 0,
        active_timeout=active_timeout,
        idle_timeout=idle_timeout,
        system_visibility_mode=1 if system_visibility_mode else 0,
    )
    return my_streamer
