import unittest
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from typing import cast
from unittest.mock import patch

from nfstream import NFStreamer
from nfstream.flow import NFlow
from sqlalchemy import create_engine, func, inspect, or_, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from networkman.capture import worker
from networkman.capture.ingest import (
    confidence_name,
    finish_run,
    is_lan_hostname_lookup,
    write_batch,
)
from networkman.constants import FlowApplicationConfidence
from networkman.db import db
from networkman.db.db import NULLABLE_TEXT_FLOW_COLUMNS, init_db
from networkman.db.models import Address, Base, CaptureRun, Flow


class WriteBatchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = TemporaryDirectory()
        database_path = Path(self.temp_dir.name) / "networkman-test.db"
        self.engine: Engine = create_engine(
            f"sqlite:///{database_path.as_posix()}",
            connect_args={"check_same_thread": False},
        )
        Base.metadata.create_all(self.engine)

    def tearDown(self) -> None:
        self.engine.dispose()
        self.temp_dir.cleanup()

    def test_writes_fixture_flows_and_layer7_fields(self) -> None:
        capture_path = Path(__file__).parent / "data" / "capture.pcap"
        flows: list[NFlow] = list(
            NFStreamer(
                source=capture_path.as_posix(),
                n_dissections=20,
                system_visibility_mode=0,
            )
        )
        self.assertGreater(len(flows), 0)

        with Session(self.engine) as session:
            capture_run = CaptureRun(
                interface="fixture",
                status="running",
                started_at=datetime.now(UTC),
                settings='{"n_dissections": 20, "system_visibility_mode": 0}',
            )
            session.add(capture_run)
            session.flush()

            write_batch(session, capture_run.id, flows)
            session.commit()

            flow_count = session.scalar(select(func.count(Flow.id))) or 0
            run_flow_count = session.scalar(
                select(CaptureRun.flow_count).where(CaptureRun.id == capture_run.id)
            )
            recorded_at_count = (
                session.scalar(select(func.count(Flow.recorded_at.distinct()))) or 0
            )
            named_application_count = (
                session.scalar(
                    select(func.count(Flow.id)).where(
                        Flow.application_name.is_not(None), Flow.application_name != ""
                    )
                )
                or 0
            )
            named_server_count = (
                session.scalar(
                    select(func.count(Flow.id)).where(
                        Flow.requested_server_name.is_not(None),
                        Flow.requested_server_name != "",
                    )
                )
                or 0
            )

            empty_text_count = (
                session.scalar(
                    select(func.count(Flow.id)).where(
                        or_(
                            *(column == "" for column in NULLABLE_TEXT_FLOW_COLUMNS),
                            Flow.system_process_pid < 0,
                        )
                    )
                )
                or 0
            )

        self.assertEqual(flow_count, len(flows))
        self.assertEqual(run_flow_count, len(flows))
        self.assertEqual(recorded_at_count, 1)
        self.assertGreater(named_application_count, 0)
        self.assertGreater(named_server_count, 0)
        self.assertEqual(empty_text_count, 0)

    def test_finish_run_records_status_error_and_stop_time(self) -> None:
        started_at = datetime.now(UTC)
        with Session(self.engine) as session:
            capture_run = CaptureRun(
                interface="test0",
                status="running",
                started_at=started_at,
                settings="{}",
            )
            session.add(capture_run)
            session.flush()

            finish_run(session, capture_run.id, "error", "RuntimeError('failed')")
            session.commit()

            saved_run = session.get(CaptureRun, capture_run.id)
            self.assertIsNotNone(saved_run)
            assert saved_run is not None
            self.assertEqual(saved_run.status, "error")
            self.assertEqual(saved_run.error, "RuntimeError('failed')")
            self.assertIsNotNone(saved_run.stopped_at)
            assert saved_run.stopped_at is not None
            self.assertGreaterEqual(saved_run.stopped_at, started_at)

    def test_confidence_name_keeps_unknown_values(self) -> None:
        self.assertEqual(confidence_name(7), "MATCH_BY_IP")
        self.assertEqual(confidence_name(42), "42")

    def test_run_capture_finishes_run_when_batch_write_fails(self) -> None:
        with Session(self.engine) as session:
            capture_run = CaptureRun(
                interface="test0",
                status="running",
                started_at=datetime.now(UTC),
                settings="{}",
            )
            session.add(capture_run)
            session.commit()
            run_id = capture_run.id

        # A flow without NFStream attributes makes write_batch raise.
        with (
            patch.object(worker, "SessionFactory", sessionmaker(bind=self.engine)),
            patch.object(worker, "init_streamer", return_value=[SimpleNamespace()]),
            patch.object(worker.os, "setsid"),
        ):
            worker.run_capture(run_id, "test0")

        with Session(self.engine) as session:
            saved_run = session.get(CaptureRun, run_id)
            assert saved_run is not None
            self.assertEqual(saved_run.status, "error")
            self.assertIn("AttributeError", saved_run.error or "")
            self.assertIsNotNone(saved_run.stopped_at)


class HostnameLookupTests(unittest.TestCase):
    def test_recognises_reverse_lookups_of_lan_addresses(self) -> None:
        def lookup(name: str, application_name: str = "DNS") -> NFlow:
            return cast(
                NFlow,
                SimpleNamespace(
                    requested_server_name=name, application_name=application_name
                ),
            )

        self.assertTrue(is_lan_hostname_lookup(lookup("205.8.168.192.in-addr.arpa")))
        self.assertTrue(is_lan_hostname_lookup(lookup("10.8.168.192.IN-ADDR.ARPA.")))
        # An internet address, a whole network, a normal domain and mDNS.
        self.assertFalse(is_lan_hostname_lookup(lookup("8.8.8.8.in-addr.arpa")))
        self.assertFalse(is_lan_hostname_lookup(lookup("8.168.192.in-addr.arpa")))
        self.assertFalse(is_lan_hostname_lookup(lookup("example.org")))
        self.assertFalse(
            is_lan_hostname_lookup(lookup("205.8.168.192.in-addr.arpa", "MDNS"))
        )


class InitDbTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = TemporaryDirectory()
        database_path = Path(self.temp_dir.name) / "networkman-test.db"
        self.engine: Engine = create_engine(f"sqlite:///{database_path.as_posix()}")
        Base.metadata.create_all(self.engine)

    def tearDown(self) -> None:
        self.engine.dispose()
        self.temp_dir.cleanup()

    def test_replaces_empty_strings_and_negative_pids_once(self) -> None:
        self._add_flow(
            requested_server_name="",
            client_fingerprint="",
            server_fingerprint="",
            user_agent="",
            content_type="",
            system_process_name="",
            system_process_pid=-1,
        )

        with patch.object(db, "engine", self.engine):
            init_db()
            with Session(self.engine) as session:
                flow = session.scalars(select(Flow)).one()
                self.assertEqual(flow.application_name, "TLS")
                self.assertIsNone(flow.requested_server_name)
                self.assertIsNone(flow.user_agent)
                self.assertIsNone(flow.system_process_name)
                self.assertIsNone(flow.system_process_pid)
                # A later "" is not rewritten: the migration has already run.
                flow.user_agent = ""
                session.commit()
            init_db()

        with Session(self.engine) as session:
            self.assertEqual(session.scalars(select(Flow.user_agent)).one(), "")

    def test_fixes_the_misspelled_confidence_name(self) -> None:
        self._add_flow(application_confidence="DEEP_PACKET_NSPECTION")
        # Databases from before this fix already ran the first migration.
        with self.engine.begin() as connection:
            connection.exec_driver_sql("PRAGMA user_version = 1")

        with patch.object(db, "engine", self.engine):
            init_db()

        with Session(self.engine) as session:
            self.assertEqual(
                session.scalars(select(Flow.application_confidence)).one(),
                FlowApplicationConfidence.DEEP_PACKET_INSPECTION.name,
            )

    def _add_flow(self, **columns: str | int | None) -> None:
        """Store one flow, as an older capture wrote it."""
        seen_at = datetime(2026, 1, 1, tzinfo=UTC)
        with Session(self.engine) as session:
            capture_run = CaptureRun(
                interface="test0",
                status="stopped",
                started_at=seen_at,
                settings="{}",
            )
            session.add_all(
                [
                    capture_run,
                    Address(ip_address="192.168.1.10", ip_version=4, scope="lan"),
                    Address(ip_address="203.0.113.5", ip_version=4, scope="remote"),
                ]
            )
            session.flush()
            flow_columns: dict[str, object] = {
                "capture_run_id": capture_run.id,
                "nfstream_id": 0,
                "recorded_at": seen_at,
                "src_ip": "192.168.1.10",
                "src_port": 5000,
                "src_mac": "aa",
                "dst_ip": "203.0.113.5",
                "dst_port": 443,
                "dst_mac": "bb",
                "protocol": "TCP",
                "first_seen": seen_at,
                "last_seen": seen_at,
                "ip_version": 4,
                "bidirectional_duration_ms": 0,
                "bidirectional_packets": 1,
                "bidirectional_bytes": 60,
                "src2dst_packets": 1,
                "src2dst_bytes": 60,
                "dst2src_packets": 0,
                "dst2src_bytes": 0,
                "application_name": "TLS",
                "application_category_name": "Web",
                "application_is_guessed": False,
                "application_confidence": "DPI",
            }
            session.add(Flow(**(flow_columns | columns)))
            session.commit()

    def test_adds_device_columns_to_an_older_table(self) -> None:
        with self.engine.begin() as connection:
            connection.exec_driver_sql("DROP TABLE device_addresses")
            connection.exec_driver_sql("DROP TABLE devices")
            connection.exec_driver_sql(
                "CREATE TABLE devices (mac_address VARCHAR PRIMARY KEY, "
                "first_seen DATETIME, last_seen DATETIME)"
            )

        with patch.object(db, "engine", self.engine):
            init_db()

        device_columns = {
            column["name"] for column in inspect(self.engine).get_columns("devices")
        }
        self.assertLessEqual({"name", "hostname"}, device_columns)


if __name__ == "__main__":
    unittest.main()
