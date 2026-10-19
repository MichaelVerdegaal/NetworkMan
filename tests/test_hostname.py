import socket
import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from networkman.db.models import Address, Base, Device, DeviceAddress
from networkman.db.queries import query_get_hostname_targets
from networkman.enrich import hostname
from networkman.enrich.hostname import (
    HOSTNAME_LOOKUP_WINDOW,
    refresh_hostnames,
    reverse_lookup,
)


class ReverseLookupTests(unittest.TestCase):
    def test_returns_the_resolved_name(self) -> None:
        with patch.object(
            hostname.socket, "getnameinfo", return_value=("desktop.lan", "0")
        ):
            self.assertEqual(reverse_lookup("192.168.8.185"), "desktop.lan")

    def test_returns_none_when_the_address_has_no_name(self) -> None:
        with patch.object(
            hostname.socket,
            "getnameinfo",
            side_effect=socket.gaierror(socket.EAI_NONAME, "Name or service not known"),
        ):
            self.assertIsNone(reverse_lookup("192.168.8.185"))

    def test_raises_when_the_lookup_fails(self) -> None:
        with (
            patch.object(
                hostname.socket,
                "getnameinfo",
                side_effect=socket.gaierror(
                    socket.EAI_AGAIN, "Temporary failure in name resolution"
                ),
            ),
            self.assertRaises(OSError),
        ):
            reverse_lookup("192.168.8.185")


class HostnameRefreshTests(unittest.TestCase):
    def setUp(self) -> None:
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.session_factory = sessionmaker(bind=self.engine)
        self.now = datetime.now(UTC)

    def tearDown(self) -> None:
        self.engine.dispose()

    def _hold(self, session: Session, mac: str, ip: str, last_seen: datetime) -> None:
        if session.get(Device, mac) is None:
            session.add(
                Device(mac_address=mac, first_seen=last_seen, last_seen=last_seen)
            )
        if session.get(Address, ip) is None:
            session.add(
                Address(ip_address=ip, ip_version=6 if ":" in ip else 4, scope="lan")
            )
        session.add(
            DeviceAddress(
                mac_address=mac,
                ip_address=ip,
                first_seen=last_seen,
                last_seen=last_seen,
            )
        )
        session.flush()

    def test_targets_the_current_ipv4_address_of_recent_devices(self) -> None:
        minute = timedelta(minutes=1)
        with Session(self.engine) as session:
            # Moved from .10 to .11: only the newer address is looked up.
            self._hold(session, "aa", "192.168.8.10", self.now - 20 * minute)
            self._hold(session, "aa", "192.168.8.11", self.now - 5 * minute)
            # .20 went from bb to cc, so bb's address now names cc.
            self._hold(session, "bb", "192.168.8.20", self.now - 20 * minute)
            self._hold(session, "cc", "192.168.8.20", self.now - 5 * minute)
            # Not seen within the window.
            self._hold(
                session, "dd", "192.168.8.30", self.now - 2 * HOSTNAME_LOOKUP_WINDOW
            )
            # IPv6 only.
            self._hold(session, "ee", "fe80::1", self.now - 5 * minute)
            session.commit()

            targets = query_get_hostname_targets(
                session, self.now - HOSTNAME_LOOKUP_WINDOW
            )

        self.assertEqual(
            sorted(targets), [("aa", "192.168.8.11"), ("cc", "192.168.8.20")]
        )

    def test_stores_names_and_keeps_old_name_when_lookup_fails(self) -> None:
        with Session(self.engine) as session:
            for mac, ip in (
                ("aa", "192.168.8.10"),
                ("bb", "192.168.8.20"),
                ("cc", "192.168.8.30"),
            ):
                self._hold(session, mac, ip, self.now)
            session.get_one(Device, "bb").hostname = "old-bb.lan"
            session.get_one(Device, "cc").hostname = "old-cc.lan"
            session.commit()

        results: dict[str, str | None | OSError] = {
            "192.168.8.10": "aa.lan",
            "192.168.8.20": None,
            "192.168.8.30": OSError("timed out"),
        }

        def fake_lookup(ip: str) -> str | None:
            result = results[ip]
            if isinstance(result, OSError):
                raise result
            return result

        with (
            patch.object(hostname, "SessionFactory", self.session_factory),
            patch.object(hostname, "reverse_lookup", side_effect=fake_lookup),
        ):
            refresh_hostnames()

        with Session(self.engine) as session:
            hostnames = dict(
                session.execute(select(Device.mac_address, Device.hostname))
                .tuples()
                .all()
            )
        self.assertEqual(hostnames, {"aa": "aa.lan", "bb": None, "cc": "old-cc.lan"})


if __name__ == "__main__":
    unittest.main()
