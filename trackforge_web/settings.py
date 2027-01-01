"""Settings of the application. Kept in memory, written into the database when they change."""
import os
import re
import threading

from trackforge_core.finish import FALLBACKS
from trackforge_core.probe import normalize_lang

from . import config, texts
from .db import Setting, read, write

DEFAULTS = {
    "lang": "en",
    "theme": "dark",
    "onboarding_done": False,
    "double_confirm": True,       # destructive buttons need a second click
    "auto_clean": False,          # completed jobs older than 30 days are removed from the list
    "intake": True,               # the queue may start another job
    "auto_update": True,          # the container exchanges itself for a newer version (container.py); the Windows application has its own
    "slots": 1,                   # jobs at once
    "check_threads": 2,           # films read at once by the check
    "gap_min_ms": 2000,           # the check reports a sound that begins later than this
    "sync_limit_ms": 120,         # and a dub further than this from its place
    "in_place": False,            # what a new job starts with: a new file, or the original replaced after a full check
    "watch": ["sync", "gap", "dts", "ac3", "roles", "subs"],     # findings that make a film "to be repaired"
    # films with a dub
    "langs": [],                  # languages added to a film ([] = those it does not have); not chosen yet: see _guess
    "order": [],                  # languages of the audio in the finished film ([] = original, then the added ones)
    "names": "distinct",          # names of tracks: keep | drop | distinct (only where they tell two tracks of a language apart)
    "default_flag": "none",       # none | source | first
    "keep_audio": True,           # audio tracks of the good film stay
    "keep_subs": True,
    "keep_chapters": True,
    "fallback": "ac3_640",        # "" | a key of trackforge_core.finish.FALLBACKS
    "ass_to_srt": True,
    "drop_empty": True,
    "dedup_subs": True,
    "drop_ads": True,             # adverts of the pages separate subtitles come from
    "sub_text": False,            # picture subtitles of the finished film also as text (they are read, trackforge_core.ocr)
    "text_langs": [],             # languages of picture subtitles worth having as text ([] = those added to films, without any all)
    "take_forced": False,         # captions with the forced flag out of PGS (the whole result is read once more)
    "clean": True,                # title, tags, attachments, pictures
    "measure_slots": 2,           # films measured at once
    "measure_points": 10,
    "auto_measure": True,         # a new pair is measured at once
    "compare": "auto",            # auto = single places, the whole film when they are not enough | whole | quick
    "fill": "original",           # where the dub has nothing: original | silence
    "fill_captions": True,        # forced captions for such places
    "dub_out": "",                # folder of finished films ("" = next to the good film)
    "advanced": False,            # Settings show the advanced options
    "help_open": False,           # Settings show all explanations
}
LIMITS = {"slots": (1, 4), "check_threads": (1, 8), "gap_min_ms": (500, 60000), "sync_limit_ms": (60, 1000), "measure_slots": (1, 4), "measure_points": (5, 25)}
THEMES = ("dark", "light", "oled", "graphite", "contrast")            # web/themes, the same as in HB Cluster
CHOICES = {"lang": texts.LANGS, "theme": THEMES, "names": ("keep", "drop", "distinct"), "default_flag": ("none", "source", "first"),
           "fallback": ("", *FALLBACKS), "compare": ("auto", "whole", "quick"), "fill": ("original", "silence")}
KINDS = ("sync", "gap", "dts", "ac3", "roles", "subs", "text", "clean", "style")       # what the check of the library knows
KNOWN = "watch_known"             # row of the table: the findings that existed when the user chose what he watches
LANG = re.compile(r"^(orig|\*|[a-z]{2,3})$")

_lock = threading.Lock()
_values = dict(DEFAULTS)
_chosen = set()                   # keys somebody has really set


def _guess():
    """Until the user chooses languages, a Czech application adds Czech and Slovak."""
    if "langs" not in _chosen:
        _values["langs"] = ["cze", "slo"] if _values["lang"] == "cs" else []


def load():
    with read() as s:
        got = {r.key: r.value for r in s.query(Setting).all()}
    with _lock:
        _values.clear()
        _values.update(DEFAULTS)
        _chosen.clear()
        _chosen.update(got)
        for k, v in got.items():
            if k in DEFAULTS and _clean(k, v, True) is not None:
                _values[k] = _clean(k, v, True)
        if "watch" in got:                                # a finding the user could not choose yet is watched as if he had not chosen
            known = got.get(KNOWN) or [k for k in KINDS if k != "sync"]
            _values["watch"] = [k for k in KINDS if k in _values["watch"] or k in DEFAULTS["watch"] and k not in known]
        if "lang" not in got and os.environ.get("TRACKFORGE_APP_LANG") in CHOICES["lang"]:
            _values["lang"] = os.environ["TRACKFORGE_APP_LANG"]              # the Windows application begins in the language of Windows
        _guess()
        texts.current = _values["lang"]


def languages(v):
    """A list of languages as Settings keep it, None = it is not one."""
    if not isinstance(v, list) or not all(isinstance(x, str) and LANG.match(x.strip().lower()) for x in v):
        return None
    out = []
    for x in v:
        x = x.strip().lower()
        x = x if x in ("orig", "*") else normalize_lang(x)
        if x not in out:
            out.append(x)
    return out[:12]


def _clean(key, v, loading=False):
    d = DEFAULTS[key]
    if isinstance(d, bool):
        return v if isinstance(v, bool) else None
    if isinstance(d, int):
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            return None
        lo, hi = LIMITS[key]
        return max(lo, min(hi, int(v)))
    if key == "watch":
        return [k for k in KINDS if k in v] if isinstance(v, list) else None
    if isinstance(d, list):
        return languages(v)
    if key == "dub_out":
        # when the server starts, the drive may not be connected yet: the choice stays
        return v if v == "" or loading and isinstance(v, str) else config.inside(v) if isinstance(v, str) and os.path.isdir(v) else None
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
                if c is not None and (c != _values[k] or k == "langs" and k not in _chosen):
                    done[k] = c
        _values.update(done)
        _chosen.update(done)
        _guess()
        texts.current = _values["lang"]
    if done:
        with write() as s:
            for k, v in done.items():
                s.merge(Setting(key=k, value=v))
            if "watch" in done:
                s.merge(Setting(key=KNOWN, value=list(KINDS)))
    return done


def langs():
    """Languages added from the film with the dub. [] = those the good film does not have."""
    return get("langs")


def text_langs():
    """Languages whose picture subtitles should also be text; [] = all."""
    some = get("text_langs") or get("langs")
    return [] if "*" in some else [x for x in some if x != "orig"]


def order():
    """Languages of the audio in the finished film."""
    return get("order") or ["orig"] + [x for x in langs() if x != "*"]
