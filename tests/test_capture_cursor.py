import asyncio
import unittest
from collections.abc import AsyncGenerator
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.sse import ServerSentEvent
from starlette.requests import Request

from networkman.backend.main import capture_events


class CaptureEventCursorTests(unittest.TestCase):
    def test_query_cursor_is_used_without_last_event_header(self) -> None:
        self.assert_cursor(query_string=b"lastEventId=42", headers=[], expected=42)

    def test_last_event_header_takes_precedence_over_query_cursor(self) -> None:
        self.assert_cursor(
            query_string=b"lastEventId=42",
            headers=[(b"last-event-id", b"7")],
            expected=7,
        )

    def assert_cursor(
        self,
        query_string: bytes,
        headers: list[tuple[bytes, bytes]],
        expected: int,
    ) -> None:
        observed_ids: list[int] = []
        request = Request(
            {
                "type": "http",
                "http_version": "1.1",
                "method": "GET",
                "scheme": "http",
                "path": "/capture/events",
                "raw_path": b"/capture/events",
                "root_path": "",
                "query_string": query_string,
                "headers": headers,
                "client": ("test", 1234),
                "server": ("test", 80),
                "app": SimpleNamespace(state=SimpleNamespace(capture=object())),
            }
        )

        async def finite_stream(
            last_id: int,
            _capture_manager: object,
        ) -> AsyncGenerator[ServerSentEvent]:
            observed_ids.append(last_id)
            yield ServerSentEvent(event="status", data={"running": False, "run": None})

        async def read_first_event() -> ServerSentEvent:
            generator = capture_events(request)
            try:
                return await anext(generator)
            finally:
                await generator.aclose()

        with patch("networkman.backend.main._capture_event_stream", new=finite_stream):
            event = asyncio.run(read_first_event())

        self.assertEqual(event.event, "status")
        self.assertEqual(observed_ids, [expected])


if __name__ == "__main__":
    unittest.main()
