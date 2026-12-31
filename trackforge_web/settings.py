"""Settings of the application. Kept in memory, written into the database when they change."""
import threading

from . import texts
from .db import Setting, read, write

DEFAULTS = {
    "lang": "en",
    "theme": "dark",
    "onboarding_done": False,
    "double_confirm": True,       # destructive buttons need a second click
    "auto_clean": False,          # completed jobs older than 30 days are removed from the list
    "intake": True,               # the queue may start another job
    "slots": 1,                   # jobs at once
    "check_threads": 2,           # films read at once by the check
    "gap_min_ms": 2000,           # the check reports a sound that begins later than this
    "in_place": False,            # what a new job starts with: a new file, or the original replaced after a full check
    "advanced": False,            # Settings show the advanced options
    "help_open": False,           # Settings show all explanations
}
LIMITS = {"slots": (1, 4), "check_threads": (1, 8), "gap_min_ms": (500, 60000)}
CHOICES = {"lang": texts.LANGS, "theme": ("dark",)}

_lock = threading.Lock()
_values = dict(DEFAULTS)


def load():
    with read() as s:
        got = {r.key: r.value for r in s.query(Setting).all()}
    with _lock:
        _values.clear()
        _values.update(DEFAULTS)
        for k, v in got.items():
            if k in DEFAULTS and _clean(k, v) is not None:
                _values[k] = _clean(k, v)
        texts.current = _values["lang"]


def _clean(key, v):
    d = DEFAULTS[key]
    if isinstance(d, bool):
        return v if isinstance(v, bool) else None
    if isinstance(d, int):
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return None
        lo, hi = LIMITS[key]
        return max(lo, min(hi, int(v)))
    return v if v in CHOICES[key] else None


def get(key):
    with _lock:
        return _values[key]


def all_values():
    with _lock:
        return dict(_values)


def change(new):
    """Saves the known keys with allowed values; returns what really changed."""
    done = {}
    with _lock:
        for k, v in (new or {}).items():
            if k in DEFAULTS:
                c = _clean(k, v)
                if c is not None and c != _values[k]:
                    done[k] = c
        _values.update(done)
        texts.current = _values["lang"]
    if done:
        with write() as s:
            for k, v in done.items():
                s.merge(Setting(key=k, value=v))
    return done
