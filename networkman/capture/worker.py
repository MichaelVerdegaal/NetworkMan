import json
import multiprocessing as mp
import os
import signal
import sys
import time
from datetime import UTC, datetime

from nfstream import NFStreamer
from nfstream.flow import NFlow

from networkman.db import SessionFactory, init_db
from networkman.db.models import CaptureRun

from .ingest import finish_run, write_batch
from .streamer import init_streamer


def run_capture(run_id: int, interface: str) -> None:
    """Capture flows from an interface until SIGINT, in its own process.

    Args:
        run_id: Database row for this capture.
        interface: Network interface to capture.
    """
    os.setsid()
    status: str = "stopped"
    error: str | None = None
    batch: list[NFlow] = []
    last_write: float = time.monotonic()
    try:
        streamer: NFStreamer = init_streamer(interface)
        for flow in streamer:
            batch.append(flow)
            if len(batch) >= 200 or time.monotonic() - last_write >= 1:
                with SessionFactory.begin() as session:
                    write_batch(session, run_id, batch)
                batch.clear()
                last_write = time.monotonic()
    except KeyboardInterrupt:
        pass  # SIGINT arrived during a database write, not inside NFStream.
    except Exception as exc:  # noqa: BLE001 - Persist unexpected worker failures.
        status, error = "error", repr(exc)
    finally:
        # Separate transactions: when the batch itself cannot be written, the run
        # must still be finished with the error.
        if batch:
            try:
                with SessionFactory.begin() as session:
                    write_batch(session, run_id, batch)
            except Exception as exc:  # noqa: BLE001 - Keep the first error.
                if error is None:
                    status, error = "error", repr(exc)
        with SessionFactory.begin() as session:
            finish_run(session, run_id, status, error)


def main() -> None:
    """Create a capture run and supervise its spawned worker process."""
    if len(sys.argv) != 2:
        raise SystemExit(f"Usage: {sys.argv[0]} INTERFACE")

    interface: str = sys.argv[1]
    init_db()
    settings: str = json.dumps(
        {
            "n_dissections": 20,
            "n_meters": 1,
            "max_nflows": 0,
            "active_timeout": 60,
            "idle_timeout": 10,
            "system_visibility_mode": 1,
        },
        sort_keys=True,
    )
    with SessionFactory.begin() as session:
        capture_run = CaptureRun(
            interface=interface,
            status="running",
            started_at=datetime.now(UTC),
            settings=settings,
        )
        session.add(capture_run)
        session.flush()
        run_id: int = capture_run.id

    process = mp.get_context("spawn").Process(
        target=run_capture,
        args=(run_id, interface),
        daemon=False,
    )
    try:
        process.start()
        if process.pid is None:
            raise RuntimeError("Spawned capture worker has no process ID.")
        with SessionFactory.begin() as session:
            capture_run = session.get(CaptureRun, run_id)
            if capture_run is None:
                raise LookupError(f"Capture run {run_id} was not found.")
            capture_run.pid = process.pid
        process.join()
    except KeyboardInterrupt:
        if process.pid is not None:
            try:
                os.kill(process.pid, signal.SIGINT)
            except ProcessLookupError:
                pass
            process.join()


if __name__ == "__main__":
    main()
