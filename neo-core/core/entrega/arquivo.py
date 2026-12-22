"""Prova do download a partir do registro do navegador, nunca da nota."""
import mimetypes


def verified_downloads(registry: list[dict]) -> list[dict]:
    verified = []
    for entry in registry:
        try:
            size = int(entry.get("bytes") or entry.get("size") or 0)
        except (TypeError, ValueError):
            continue
        actual = str(entry.get("mime") or entry.get("mime_type") or entry.get("content_type") or "").split(";", 1)[0].lower()
        expected, _ = mimetypes.guess_type(str(entry.get("name") or ""))
        if (size > 0 and not entry.get("incomplete") and entry.get("exists") is not False
                and not entry.get("error") and entry.get("state", "complete") == "complete"
                and expected and actual == expected):
            verified.append(dict(entry))
    return verified
