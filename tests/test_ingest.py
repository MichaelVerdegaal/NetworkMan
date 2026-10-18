import unittest
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from nfstream import NFStreamer
from nfstream.flow import NFlow
from sqlalchemy import create_engine, func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from networkman.capture.ingest import write_batch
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
        capture_path = Path(__file__).parent.parent / "output" / "capture.pcap"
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


if __name__ == "__main__":
    unittest.main()
