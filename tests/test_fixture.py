import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from nfstream import NFStreamer

from tests.data.make_fixture import (
    DEFAULT_FIXTURE,
    DEFAULT_SOURCES,
    PcapRecord,
    anonymize,
    collect_tokens,
    merge_pcaps,
    read_pcap,
    text_leaks,
    write_pcap,
)

type FlowKey = tuple[int, int, int, int, int, int, int]


def read_flows(path: Path) -> list[tuple[FlowKey, str]]:
    """Return each flow's timing, ports and size with its application name.

    IPs are left out of the key: they are exactly what the fixture changes.
    """
    flows = [
        (
            (
                flow.bidirectional_first_seen_ms,
                flow.bidirectional_last_seen_ms,
                flow.src_port,
                flow.dst_port,
                flow.protocol,
                flow.bidirectional_packets,
                flow.bidirectional_bytes,
            ),
            flow.application_name,
        )
        for flow in NFStreamer(
            source=path.as_posix(), n_dissections=20, system_visibility_mode=0
        )
    ]
    return sorted(flows)


@unittest.skipUnless(
    all(path.exists() for path in DEFAULT_SOURCES),
    "the original captures are not in output/",
)
class FixtureTests(unittest.TestCase):
    originals: list[PcapRecord]
    fixture: list[PcapRecord]

    @classmethod
    def setUpClass(cls) -> None:
        cls.originals = merge_pcaps(DEFAULT_SOURCES)
        cls.fixture = read_pcap(DEFAULT_FIXTURE)

    def test_no_original_values_left(self) -> None:
        original_tokens = collect_tokens(frame for _, _, frame in self.originals)
        fixture_tokens = collect_tokens(frame for _, _, frame in self.fixture)

        overlap = original_tokens.overlap(fixture_tokens)
        leaks = text_leaks((frame for _, _, frame in self.fixture), original_tokens)

        self.assertEqual(overlap, dict.fromkeys(overlap, 0))
        self.assertEqual(leaks, {})

    def test_same_flows(self) -> None:
        with TemporaryDirectory() as temp_dir:
            merged_path = Path(temp_dir) / "merged.pcap"
            write_pcap(merged_path, self.originals)
            original_flows = read_flows(merged_path)
        fixture_flows = read_flows(DEFAULT_FIXTURE)

        self.assertEqual(
            [key for key, _ in fixture_flows], [key for key, _ in original_flows]
        )
        # A name-based label such as TLS.Google may fall back to TLS, but the
        # protocol before the dot must stay.
        self.assertEqual(
            [name.split(".")[0] for _, name in fixture_flows],
            [name.split(".")[0] for _, name in original_flows],
        )

    def test_fixture_is_current_and_stable(self) -> None:
        self.assertEqual(anonymize(self.originals), self.fixture)


if __name__ == "__main__":
    unittest.main()
