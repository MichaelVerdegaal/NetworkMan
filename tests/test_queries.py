import unittest
from datetime import UTC, datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from networkman.backend.main import get_flows_activity
from networkman.db.models import Address, Base, CaptureRun, Device, DeviceAddress, Flow
from networkman.db.queries import query_get_flows


class QueryGetFlowsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.session = Session(self.engine)
        self.start = datetime(2026, 1, 1, tzinfo=UTC)
        self.end = self.start + timedelta(days=1)
        self.capture_run: CaptureRun = CaptureRun(
            interface="test0",
            status="stopped",
            started_at=self.start,
            settings="{}",
        )
        self.session.add(self.capture_run)
        self.session.flush()

        self.session.add_all(
            [
                Device(mac_address="aa", first_seen=self.start, last_seen=self.end),
                Device(mac_address="bb", first_seen=self.start, last_seen=self.end),
                Address(ip_address="192.168.1.10", ip_version=4, scope="lan"),
                Address(ip_address="192.168.1.20", ip_version=4, scope="lan"),
                Address(ip_address="192.168.1.99", ip_version=4, scope="lan"),
                Address(ip_address="203.0.113.5", ip_version=4, scope="remote"),
                DeviceAddress(
                    mac_address="aa",
                    ip_address="192.168.1.10",
                    first_seen=self.start,
                    last_seen=self.end,
                ),
                DeviceAddress(
                    mac_address="bb",
                    ip_address="192.168.1.20",
                    first_seen=self.start,
                    last_seen=self.end,
                ),
                self._flow(
                    "192.168.1.10",
                    "203.0.113.5",
                    self.start + timedelta(minutes=10),
                    src_mac="aa",
                    dst_mac="aa",
                    nfstream_id=0,
                ),
                self._flow(
                    "203.0.113.5",
                    "192.168.1.20",
                    self.start + timedelta(minutes=20),
                    src_mac="aa",
                    dst_mac="bb",
                    nfstream_id=1,
                ),
                self._flow(
                    "203.0.113.5",
                    "192.168.1.99",
                    self.start + timedelta(minutes=30),
                    src_mac="aa",
                    dst_mac="bb",
                    nfstream_id=2,
                ),
            ]
        )
        self.session.commit()

    def tearDown(self) -> None:
        self.session.close()
        self.engine.dispose()

    def test_resolves_only_lan_device_owners(self) -> None:
        flows = query_get_flows(self.session)

        self.assertEqual(
            [(flow.src_ip, src_mac, dst_mac) for flow, src_mac, dst_mac in flows],
            [
                ("203.0.113.5", None, None),
                ("203.0.113.5", None, "bb"),
                ("192.168.1.10", "aa", None),
            ],
        )

    def test_mac_filter_matches_either_flow_endpoint(self) -> None:
        source_matches = query_get_flows(self.session, mac="aa")
        destination_matches = query_get_flows(self.session, mac="bb")

        self.assertEqual(len(source_matches), 1)
        self.assertEqual(source_matches[0][0].src_ip, "192.168.1.10")
        self.assertEqual(len(destination_matches), 1)
        self.assertEqual(destination_matches[0][0].dst_ip, "192.168.1.20")

    def test_mac_filter_composes_with_date_bounds(self) -> None:
        flows = query_get_flows(
            self.session,
            start=self.start + timedelta(minutes=15),
            end=self.start + timedelta(minutes=25),
            mac="bb",
        )

        self.assertEqual(len(flows), 1)
        self.assertEqual(flows[0][0].dst_ip, "192.168.1.20")

    def test_flows_activity_returns_watermark_for_empty_window(self) -> None:
        activity = get_flows_activity(self.session, minutes=1)

        self.assertEqual(activity["counts"], [0])
        self.assertEqual(activity["last_id"], 3)

    def test_flows_activity_counts_recent_flow_and_returns_watermark(self) -> None:
        recent_flow = self._flow(
            "192.168.1.10",
            "203.0.113.5",
            datetime.now(UTC),
            src_mac="aa",
            dst_mac="aa",
            nfstream_id=3,
        )
        self.session.add(recent_flow)
        self.session.commit()

        activity = get_flows_activity(self.session, minutes=1)

        self.assertEqual(activity["counts"], [1])
        self.assertEqual(activity["last_id"], 4)

    def test_unassociated_lan_and_remote_mac_values_do_not_match(self) -> None:
        aa_flows = query_get_flows(self.session, mac="aa")
        bb_flows = query_get_flows(self.session, mac="bb")

        self.assertEqual(aa_flows[0][0].dst_ip, "203.0.113.5")
        self.assertEqual(bb_flows[0][0].src_ip, "203.0.113.5")

    def test_ambiguous_ownership_is_not_resolved_or_filtered(self) -> None:
        self.session.add(
            Device(mac_address="cc", first_seen=self.start, last_seen=self.end)
        )
        self.session.add(
            DeviceAddress(
                mac_address="cc",
                ip_address="192.168.1.10",
                first_seen=self.start,
                last_seen=self.end,
            )
        )
        self.session.commit()

        all_flows = query_get_flows(self.session)
        filtered_flows = query_get_flows(self.session, mac="aa")

        self.assertIsNone(all_flows[-1][1])
        self.assertEqual(filtered_flows, [])

    def _flow(
        self,
        src_ip: str,
        dst_ip: str,
        first_seen: datetime,
        src_mac: str,
        dst_mac: str,
        nfstream_id: int,
    ) -> Flow:
        return Flow(
            capture_run_id=self.capture_run.id,
            nfstream_id=nfstream_id,
            recorded_at=first_seen,
            src_ip=src_ip,
            src_port=5000,
            src_mac=src_mac,
            dst_ip=dst_ip,
            dst_port=443,
            dst_mac=dst_mac,
            protocol="TCP",
            first_seen=first_seen,
            last_seen=first_seen + timedelta(seconds=30),
            ip_version=4,
            bidirectional_duration_ms=30_000,
            bidirectional_packets=2,
            bidirectional_bytes=120,
            src2dst_packets=1,
            src2dst_bytes=60,
            dst2src_packets=1,
            dst2src_bytes=60,
            application_name="Unknown",
            application_category_name="Unknown",
            application_is_guessed=False,
            application_confidence="UNKNOWN",
            requested_server_name=None,
            client_fingerprint=None,
            server_fingerprint=None,
            user_agent=None,
            content_type=None,
            system_process_name=None,
            system_process_pid=None,
        )


if __name__ == "__main__":
    unittest.main()
