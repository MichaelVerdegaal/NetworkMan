import asyncio
import json
import multiprocessing as mp
import os
import signal
from datetime import UTC, datetime
from pathlib import Path
from typing import TypedDict

import ifaddr
from fastapi import HTTPException
from loguru import logger
from sqlalchemy import select

from networkman.capture.ingest import finish_run
from networkman.db import SessionFactory
from networkman.db.models import CaptureRun

from .schemas import CaptureRunSchema

# NFStream raises ImportError when it is not installed, and also when its native
# engine cannot load libpcap/Npcap (on Windows: "DLL load failed").
try:
    from networkman.capture.worker import run_capture
except ImportError as exc:
    CAPTURE_AVAILABLE: bool = False
    logger.warning(f"Live capture disabled, NFStream could not be loaded: {exc}")
else:
    CAPTURE_AVAILABLE = True

CAPTURE_SETTINGS: dict[str, int] = {
    "n_dissections": 20,
    "n_meters": 1,
    "max_nflows": 0,
    "active_timeout": 60,
    "idle_timeout": 10,
    "system_visibility_mode": 1,
}


class CaptureStatus(TypedDict):
    available: bool
    running: bool
    run: CaptureRunSchema | None


class InterfaceInfo(TypedDict):
    name: str
    ips: list[str]


def get_interfaces() -> list[InterfaceInfo]:
    """Return configured interface names and their IP addresses."""
    interfaces: list[InterfaceInfo] = []
    for adapter in ifaddr.get_adapters(include_unconfigured=False):
        addresses: list[str] = []
        for address in adapter.ips:
            ip_value = address.ip
            addresses.append(ip_value[0] if isinstance(ip_value, tuple) else ip_value)
        interfaces.append({"name": adapter.name, "ips": addresses})
    return interfaces


def is_capture_worker(pid: int) -> bool:
    """Return whether a process is still a spawned capture worker.

    A pid stored before a crash or reboot can now belong to another process, and
    the backend runs as root.

    Args:
        pid: Worker pid stored in a capture run.

    Returns:
        True when the process exists and was started by multiprocessing spawn.
    """
    try:
        cmdline: bytes = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return False
    return b"spawn_main" in cmdline


def interrupt_unfinished_run(run_id: int) -> None:
    """Mark a run interrupted when its worker ended without finishing it.

    This happens when the worker is killed, or stopped before it reaches its own
    cleanup (a Stop right after Start).

    Args:
        run_id: Capture run of the worker that has exited.
    """
    with SessionFactory.begin() as session:
        capture_run = session.get(CaptureRun, run_id)
        if capture_run is not None and capture_run.status == "running":
            finish_run(session, run_id, "interrupted", None)


class CaptureManager:
    """Own the capture worker process for the API lifetime."""

    def __init__(self) -> None:
        self._lock: asyncio.Lock = asyncio.Lock()
        self._process: mp.Process | None = None
        self._run_id: int | None = None

    def is_running(self) -> bool:
        """Return whether the managed worker process is alive."""
        return self._process is not None and self._process.is_alive()

    def status_snapshot(self) -> CaptureStatus:
        """Read the latest capture run and current worker state."""
        with SessionFactory() as session:
            run = session.scalar(
                select(CaptureRun).order_by(CaptureRun.id.desc()).limit(1)
            )
            run_schema = (
                CaptureRunSchema.model_validate(run) if run is not None else None
            )
        return {
            "available": CAPTURE_AVAILABLE,
            "running": self.is_running(),
            "run": run_schema,
        }

    async def status(self) -> CaptureStatus:
        """Return the latest capture run without blocking the event loop on SQLite."""
        async with self._lock:
            return await asyncio.to_thread(self.status_snapshot)

    async def start(self, interface: str) -> CaptureStatus:
        """Start a capture worker for a configured interface.

        Args:
            interface: Network interface name.

        Returns:
            The current capture status.

        Raises:
            HTTPException: If NFStream is unavailable or the interface is not
                configured.
        """
        if not CAPTURE_AVAILABLE:
            raise HTTPException(
                status_code=503,
                detail="Live capture is unavailable: NFStream could not be loaded",
            )
        async with self._lock:
            if self.is_running():
                return self.status_snapshot()

            if self._process is not None:
                self._process.join()
                if self._run_id is not None:
                    interrupt_unfinished_run(self._run_id)
                self._process = None
                self._run_id = None

            if interface not in {item["name"] for item in get_interfaces()}:
                raise HTTPException(status_code=422, detail="Unknown interface")

            with SessionFactory.begin() as session:
                capture_run = CaptureRun(
                    interface=interface,
                    status="running",
                    started_at=datetime.now(UTC),
                    settings=json.dumps(CAPTURE_SETTINGS, sort_keys=True),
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
            except Exception as exc:
                with SessionFactory.begin() as session:
                    finish_run(session, run_id, "error", repr(exc))
                raise

            if process.pid is None:
                with SessionFactory.begin() as session:
                    finish_run(
                        session,
                        run_id,
                        "error",
                        "Spawned capture worker has no process ID.",
                    )
                raise RuntimeError("Spawned capture worker has no process ID.")

            self._process = process
            self._run_id = run_id
            with SessionFactory.begin() as session:
                capture_run = session.get(CaptureRun, run_id)
                if capture_run is None:
                    raise LookupError(f"Capture run {run_id} was not found.")
                capture_run.pid = process.pid

            return self.status_snapshot()

    async def stop(self) -> CaptureStatus:
        """Stop the worker with SIGINT, escalating to SIGKILL after ten seconds."""
        async with self._lock:
            process = self._process
            run_id = self._run_id
            if process is None:
                return await asyncio.to_thread(self.status_snapshot)

            if process.is_alive():
                pid = process.pid
                if pid is None:
                    raise RuntimeError("Capture worker has no process ID.")
                try:
                    os.kill(pid, signal.SIGINT)
                except ProcessLookupError:
                    pass

                await asyncio.to_thread(process.join, 10)
                if process.is_alive():
                    try:
                        os.killpg(pid, signal.SIGKILL)
                    except ProcessLookupError:
                        # No process group yet: the worker has not called setsid.
                        process.kill()
            await asyncio.to_thread(process.join)

            if run_id is not None:
                await asyncio.to_thread(interrupt_unfinished_run, run_id)
            self._process = None
            self._run_id = None
            return await asyncio.to_thread(self.status_snapshot)

    def interrupt_stale_runs(self) -> None:
        """Stop workers left running by an API process that exited unexpectedly."""
        with SessionFactory() as session:
            stale_runs = session.scalars(
                select(CaptureRun).where(CaptureRun.status == "running")
            ).all()
            run_processes = [(run.id, run.pid) for run in stale_runs]

        for run_id, pid in run_processes:
            # Without NFStream this machine never started the worker, and
            # os.killpg does not exist on Windows.
            if pid is not None and CAPTURE_AVAILABLE and is_capture_worker(pid):
                try:
                    os.killpg(pid, signal.SIGINT)
                except ProcessLookupError:
                    pass
            with SessionFactory.begin() as session:
                finish_run(session, run_id, "interrupted", None)
