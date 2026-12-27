from fastapi import Request

from app.platform.runs import resolve_event_cursor


def _request(headers: list[tuple[bytes, bytes]]) -> Request:
    scope = {"type": "http", "headers": headers}
    return Request(scope)


def test_event_cursor_uses_last_event_id_for_reconnect() -> None:
    request = _request([(b"last-event-id", b"12")])
    assert resolve_event_cursor(request) == 12
    assert resolve_event_cursor(request, 8) == 8


def test_event_cursor_fails_closed_for_invalid_header() -> None:
    request = _request([(b"last-event-id", b"not-a-sequence")])
    assert resolve_event_cursor(request) == 0
