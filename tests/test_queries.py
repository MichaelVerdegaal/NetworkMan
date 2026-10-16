import unittest
from datetime import UTC, datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from networkman.db.models import Address, Base, Device, DeviceAddress, Flow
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
                ),
                self._flow(
                    "203.0.113.5",
                    "192.168.1.20",
                    self.start + timedelta(minutes=20),
                    src_mac="aa",
                    dst_mac="bb",
                ),
                self._flow(
                    "203.0.113.5",
                    "192.168.1.99",
                    self.start + timedelta(minutes=30),
                    src_mac="aa",
                    dst_mac="bb",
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
    ) -> Flow:
        return Flow(
            src_ip=src_ip,
            src_port=5000,
            src_mac=src_mac,
            dst_ip=dst_ip,
            dst_port=443,
            dst_mac=dst_mac,
            protocol="TCP",
            first_seen=first_seen,
            last_seen=first_seen + timedelta(seconds=30),
        )


if __name__ == "__main__":
    unittest.main()
