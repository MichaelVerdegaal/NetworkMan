import unittest
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from networkman.backend.main import (
    get_device_activity,
    get_flow_filter_options,
    get_flows,
    get_flows_activity,
)
from networkman.db.models import Address, Base, CaptureRun, Device, DeviceAddress, Flow
from networkman.db.queries import TopEntry, query_get_device_activity, query_get_flows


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

    def test_filters_keep_matching_categories_protocols_and_ip_versions(
        self,
    ) -> None:
        self._set_kinds(("Web", "TCP", 4), ("Network", "UDP", 4), ("Web", "UDP", 6))

        def nfstream_ids(**filters: list[str] | list[int]) -> list[int]:
            return [
                flow.nfstream_id
                for flow, _, _ in query_get_flows(self.session, **filters)
            ]

        self.assertEqual(nfstream_ids(), [2, 1, 0])
        self.assertEqual(nfstream_ids(categories=["Web"]), [2, 0])
        self.assertEqual(nfstream_ids(categories=["Web", "Network"]), [2, 1, 0])
        self.assertEqual(nfstream_ids(protocols=["UDP"]), [2, 1])
        self.assertEqual(nfstream_ids(ip_versions=[6]), [2])
        # Filters on different fields must all match.
        self.assertEqual(nfstream_ids(categories=["Web"], protocols=["TCP"]), [0])

        rows = get_flows(self.session, category=["Network"], ip_version=[4])["flows"]

        self.assertEqual([row.nfstream_id for row in rows], [1])

    def test_filter_options_list_each_category_and_protocol_once(self) -> None:
        self._set_kinds((None, "UDP", 4), ("Web", "TCP", 4), ("Network", "TCP", 6))

        options = get_flow_filter_options(self.session)

        # Sorted by name, without the flow that has no category.
        self.assertEqual(options.categories, ["Network", "Web"])
        self.assertEqual(options.protocols, ["TCP", "UDP"])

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

    def test_get_flows_puts_the_lan_endpoint_on_the_local_side(self) -> None:
        self.session.get_one(Device, "aa").name = "Desktop"
        self.session.commit()

        rows = get_flows(self.session)["flows"]

        self.assertEqual(
            [
                (
                    row.local_ip,
                    row.local_device_mac,
                    row.local_device_name,
                    row.remote_ip,
                )
                for row in rows
            ],
            [
                # Remote source: the LAN destination is the local side.
                ("192.168.1.99", None, None, "203.0.113.5"),
                ("192.168.1.20", "bb", None, "203.0.113.5"),
                ("192.168.1.10", "aa", "Desktop", "203.0.113.5"),
            ],
        )
        self.assertEqual(rows[2].src_device_name, "Desktop")
        # An internet endpoint is not a device.
        self.assertEqual([row.remote_device_mac for row in rows], [None, None, None])

    def test_get_flows_never_makes_a_group_address_the_local_side(self) -> None:
        self.session.add_all(
            [
                Address(ip_address="0.0.0.0", ip_version=4, scope="remote"),
                Address(ip_address="255.255.255.255", ip_version=4, scope="lan"),
                self._flow(
                    "0.0.0.0",
                    "255.255.255.255",
                    self.start + timedelta(minutes=40),
                    src_mac="aa",
                    dst_mac="ff:ff:ff:ff:ff:ff",
                    nfstream_id=3,
                ),
            ]
        )
        self.session.commit()

        row = get_flows(self.session)["flows"][0]

        self.assertEqual(row.local_ip, "0.0.0.0")
        self.assertEqual(row.remote_ip, "255.255.255.255")

    def test_get_flows_names_a_remote_lan_device(self) -> None:
        self.session.get_one(Device, "bb").name = "Server"
        lan_flow = self._flow(
            "192.168.1.10",
            "192.168.1.20",
            self.start + timedelta(minutes=40),
            src_mac="aa",
            dst_mac="bb",
            nfstream_id=3,
        )
        self.session.add(lan_flow)
        self.session.commit()

        row = get_flows(self.session)["flows"][0]

        self.assertEqual(row.local_device_mac, "aa")
        self.assertEqual(row.remote_ip, "192.168.1.20")
        self.assertEqual(row.remote_device_mac, "bb")
        self.assertEqual(row.remote_device_name, "Server")

        # Filtered on the destination device, that device becomes the local side.
        filtered_row = get_flows(self.session, mac="bb")["flows"][0]

        self.assertEqual(filtered_row.local_device_mac, "bb")
        self.assertEqual(filtered_row.local_device_name, "Server")
        self.assertEqual(filtered_row.remote_ip, "192.168.1.10")
        self.assertEqual(filtered_row.remote_device_mac, "aa")

    def test_device_activity_ranks_domains_apps_and_processes(self) -> None:
        self.session.add_all(
            [
                self._activity_flow(
                    3, "203.0.113.5", "video.example", ("YouTube", "Media"), "firefox"
                ),
                self._activity_flow(
                    4, "203.0.113.5", "example.org", ("TLS", "Web"), "firefox"
                ),
                self._activity_flow(
                    5, "203.0.113.5", "example.org", ("TLS", "Web"), "curl"
                ),
                # A LAN destination: not an internet domain.
                self._activity_flow(
                    6, "192.168.1.20", "printer.local", ("HTTP", "Web"), None
                ),
                # A lookup at an internet resolver: the domain counts once, above.
                self._activity_flow(
                    8, "203.0.113.5", "example.org", ("DNS.Google", "Network"), None
                ),
                # Started by the remote side: the device did not ask for the name.
                self._activity_flow(
                    7,
                    "192.168.1.10",
                    "inbound.example",
                    ("TLS", "Web"),
                    None,
                    src_ip="203.0.113.5",
                ),
            ]
        )
        self.session.commit()

        activity = query_get_device_activity(self.session, "aa")

        self.assertEqual(activity.flow_count, 7)
        self.assertEqual(activity.total_bytes, 120 + 300 + 400 + 500 + 600 + 700 + 800)
        self.assertEqual(activity.first_seen, self.start + timedelta(minutes=10))
        self.assertEqual(
            activity.last_seen, self.start + timedelta(minutes=48, seconds=30)
        )
        self.assertEqual(
            activity.top_domains,
            [TopEntry("example.org", 2, 900), TopEntry("video.example", 1, 300)],
        )
        self.assertEqual(
            activity.top_apps,
            [
                TopEntry("TLS", 3, 1600, "Web"),
                TopEntry("DNS.Google", 1, 800, "Network"),
                TopEntry("HTTP", 1, 600, "Web"),
                TopEntry("YouTube", 1, 300, "Media"),
                TopEntry("Unknown", 1, 120, "Unknown"),
            ],
        )
        self.assertEqual(
            activity.top_processes,
            [TopEntry("firefox", 2, 700), TopEntry("curl", 1, 500)],
        )

        bounded = query_get_device_activity(
            self.session,
            "aa",
            start=self.start + timedelta(minutes=43),
            end=self.start + timedelta(minutes=45),
        )

        self.assertEqual(bounded.flow_count, 2)
        self.assertEqual(
            bounded.top_domains,
            [TopEntry("example.org", 1, 400), TopEntry("video.example", 1, 300)],
        )

    def test_device_activity_of_an_unknown_device_is_not_found(self) -> None:
        with self.assertRaises(HTTPException) as raised:
            get_device_activity("zz", self.session)

        self.assertEqual(raised.exception.status_code, 404)

    def _set_kinds(self, *kinds: tuple[str | None, str, int]) -> None:
        """Give the setUp flows, by NFStream ID, a category, protocol and IP version."""
        flows = self.session.scalars(select(Flow).order_by(Flow.nfstream_id)).all()
        for flow, (category, protocol, ip_version) in zip(flows, kinds, strict=True):
            flow.application_category_name = category
            flow.protocol = protocol
            flow.ip_version = ip_version
        self.session.commit()

    def _activity_flow(
        self,
        nfstream_id: int,
        dst_ip: str,
        server_name: str,
        app: tuple[str, str],
        process: str | None,
        src_ip: str = "192.168.1.10",
    ) -> Flow:
        """A flow of device aa, 40 minutes in or later, with 100 bytes per id."""
        flow = self._flow(
            src_ip,
            dst_ip,
            self.start + timedelta(minutes=40 + nfstream_id),
            src_mac="aa",
            dst_mac="bb",
            nfstream_id=nfstream_id,
        )
        flow.bidirectional_bytes = 100 * nfstream_id
        flow.requested_server_name = server_name
        flow.application_name, flow.application_category_name = app
        flow.system_process_name = process
        return flow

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
