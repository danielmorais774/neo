import logging

from uvicorn.logging import AccessFormatter

from api.access_log import protect_access_logs


def _capture_uvicorn_logs(monkeypatch):
    for name in ("uvicorn.access", "uvicorn.error"):
        logger = logging.getLogger(name)
        monkeypatch.setattr(logger, "filters", logger.filters.copy())
        monkeypatch.setattr(logger, "propagate", True)
    protect_access_logs()


def test_http_log_keeps_path_and_status_without_query(caplog, monkeypatch):
    _capture_uvicorn_logs(monkeypatch)
    logger = logging.getLogger("uvicorn.access")
    with caplog.at_level(logging.INFO, logger=logger.name):
        logger.info(
            '%s - "%s %s HTTP/%s" %d',
            "127.0.0.1:12345", "GET", "/devices/mine?token=fake&other=hidden", "1.1", 401,
        )

    [record] = caplog.records
    formatter = AccessFormatter('%(request_line)s %(status_code)s', use_colors=False)
    assert formatter.format(record) == "GET /devices/mine HTTP/1.1 401 Unauthorized"


def test_websocket_logs_keep_route_and_outcome_without_query(caplog, monkeypatch):
    _capture_uvicorn_logs(monkeypatch)
    logger = logging.getLogger("uvicorn.error")
    route = "/ws/devices/control?device_id=example&token=fake"
    with caplog.at_level(logging.DEBUG, logger=logger.name):
        logger.info('%s - "WebSocket %s" [accepted]', "127.0.0.1:12345", route)
        logger.info('%s - "WebSocket %s" %d', "127.0.0.1:12345", route, 403)
        logger.debug("< GET %s HTTP/1.1", route)
        logger.debug("< %s %s %s", "GET", route, "HTTP/1.1")

    assert caplog.messages == [
        '127.0.0.1:12345 - "WebSocket /ws/devices/control" [accepted]',
        '127.0.0.1:12345 - "WebSocket /ws/devices/control" 403',
        "< GET /ws/devices/control HTTP/1.1",
        "< GET /ws/devices/control HTTP/1.1",
    ]
