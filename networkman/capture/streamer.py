from nfstream import NFStreamer


def init_streamer(
    capture_source: str,
    n_dissections: int = 20,
    idle_timeout: int = 10,
    active_timeout: int = 60,
    n_meters: int = 1,
    system_visibility_mode: bool = True,
) -> NFStreamer:
    """
    Initialize an NFStreamer instance with the given parameters.

    See https://www.nfstream.org/docs/api#nfstreamer for more details.

    Args:
        capture_source: Network interface to capture.
        n_dissections: Maximum number of packets dissected per flow.
        idle_timeout: Idle timeout in seconds.
        active_timeout: Active timeout in seconds.
        n_meters: Number of meters.
        system_visibility_mode: Enable system visibility mode.

    Returns:
        NFStreamer: Initialized NFStreamer instance.
    """
    my_streamer: NFStreamer = NFStreamer(
        source=capture_source,
        n_dissections=n_dissections,
        n_meters=n_meters,
        max_nflows=0,
        active_timeout=active_timeout,
        idle_timeout=idle_timeout,
        system_visibility_mode=1 if system_visibility_mode else 0,
    )
    return my_streamer
