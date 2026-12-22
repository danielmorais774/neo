"""Keep URL query parameters out of Uvicorn's HTTP and WebSocket logs."""

import logging


class _StripQuery(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        # Uvicorn uses structured arguments, including for WebSocket denials.
        # Keep the path and status available to its existing formatters.
        if record.name == "uvicorn.access" and record.msg == '%s - "%s %s HTTP/%s" %d':
            index = 2
        elif record.name == "uvicorn.error" and isinstance(record.msg, str):
            if record.msg.startswith('%s - "WebSocket %s"') or record.msg == "< %s %s %s":
                index = 1
            elif record.msg == "< GET %s HTTP/1.1":
                index = 0  # websockets' debug log for the request line
            else:
                return True
        else:
            return True

        args = record.args
        record.args = (*args[:index], args[index].partition("?")[0], *args[index + 1:])
        return True


_strip_query = _StripQuery()


def protect_access_logs() -> None:
    for name in ("uvicorn.access", "uvicorn.error"):
        logging.getLogger(name).addFilter(_strip_query)
