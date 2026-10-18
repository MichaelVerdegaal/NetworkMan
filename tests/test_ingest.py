import unittest
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from nfstream import NFStreamer
from nfstream.flow import NFlow
from sqlalchemy import create_engine, func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from networkman.capture import worker
from networkman.capture.ingest import confidence_name, finish_run, write_batch
from networkman.db.models import Base, CaptureRun, Flow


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

        self.assertEqual(flow_count, len(flows))
        self.assertEqual(run_flow_count, len(flows))
        self.assertEqual(recorded_at_count, 1)
        self.assertGreater(named_application_count, 0)
        self.assertGreater(named_server_count, 0)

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


if __name__ == "__main__":
    unittest.main()
