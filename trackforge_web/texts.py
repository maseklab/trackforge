"""Texts of the server (log lines) from the same file as the pages: web/locales.js."""
import json
import threading

from .config import WEB

_lock = threading.Lock()
_data = None
LANGS = ("en", "cs")
current = "en"                    # language of the application, kept up to date by settings.py


def load():
    global _data
    with _lock:
        if _data is None:
            raw = (WEB / "locales.js").read_text(encoding="utf-8-sig")
            _data = json.loads(raw[raw.index("{"):raw.rindex("}") + 1])
        return _data


def tr(key, *args):
    d = load()
    s = d.get(current, {}).get(key) or d["en"].get(key) or key
    for i, a in enumerate(args):
        s = s.replace("{%d}" % i, str(a))
    return s


def trn(key, n, *args):
    """A text by the number of things: key_1, key_2 (2–4), key_5; the number is {0}."""
    return tr(f"{key}_{1 if n == 1 else 2 if 2 <= n <= 4 else 5}", n, *args)
