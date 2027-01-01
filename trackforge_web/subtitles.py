"""Separate subtitles of a film: fitted to it by the process that measures the dubs, chosen from several files, and set by hand (alpha)."""
import os

from trackforge_core import captions as core
from trackforge_core import subsync
from trackforge_core.subs import group
from trackforge_core.texts import clock, length_text

from . import config, settings, texts

FEW = 12                          # captions: less of them cannot be fitted by themselves
GOOD = (subsync.VERIFIED, core.BY_HAND)
RANK = {subsync.VERIFIED: 0, core.BY_HAND: 0, "few": 1, subsync.UNVERIFIED: 2, subsync.NOT_FOUND: 3, "unreadable": 4}
BY = ("auto", "subs", "speech")


def is_ours(e):
    return bool(e.get("external")) and e["kind"] == "subs"


def waiting(plan):
    """Files that wait to be fitted."""
    return [e for e in plan or [] if is_ours(e) and e["external"].get("want")]


def task(d, folder):
    """What the process needs (runner.study, kind fit). One way of comparing at once."""
    todo = waiting(d.plan)
    by = todo[0]["external"]["want"] if todo else "auto"
    return {"files": [e["external"]["path"] for e in todo if e["external"]["want"] == by], "by": by, "folder": folder}


def done(plan, found):
    """What was found goes to the files. Of several files in one language the best one is taken, unless the user chose."""
    for e in plan:
        f = found.get(e["external"]["path"]) if is_ours(e) else None
        if f is None or not e["external"].pop("want", None):
            continue
        if f["status"] != "unreadable" and f["lines"] < FEW and f["status"] not in GOOD:
            f = {**f, "status": "few", "parts": []}
        if f["status"] == subsync.NOT_FOUND:
            f = {**f, "parts": []}
        e["external"]["fit"] = f
    choose(plan)
    return plan


def order(e):
    f = e["external"].get("fit") or {"status": "few"}
    return RANK.get(f["status"], 9), round(sum(b - a for a, b in f.get("missing") or []) / 30), round((f.get("fast") or 0) * 20), -(f.get("sure") or 0)


def choose(plan):
    by = {}
    for e in plan:
        if is_ours(e) and not e["forced"] and e["external"].get("fit"):
            by.setdefault(e["t"]["lang_raw"], []).append(e)
    for es in by.values():
        if len(es) > 1 and not any(e["external"].get("own") for e in es):
            best = min(es, key=order)
            for e in es:
                e["include"] = e is best


def asks(inc):
    """Is there a chosen file a person should look at?"""
    return any(is_ours(e) and not e["external"].get("delay_ms") and (e["external"].get("fit") or {}).get("status") in (subsync.UNVERIFIED, subsync.NOT_FOUND, "unreadable") for e in inc)


def _ms(s):
    return f"{s:+.2f} s".replace("-", "−").replace(".", "," if texts.current == "cs" else ".")


def _move(f):
    """What is done with the times, in words."""
    parts, tempo = f.get("parts") or [], f.get("tempo") or 1.0
    out = [texts.trn("sub_parts", len(parts))] if len(parts) > 1 else [texts.tr("sub_shift", _ms(parts[0]["delay"])) if abs(parts[0]["delay"]) >= 0.02 else texts.tr("sub_as_is")] if parts else []
    if abs(tempo - 1) > 1e-7:
        from .dubs import TEMPOS
        name = next((k for k, v in TEMPOS.items() if abs(v / tempo - 1) < 2e-6), None)
        out.append(texts.tr("tempo_" + name) if name else f"×{tempo:.6f}")
    return ", ".join(out)


def view(e):
    """The fit of one file for the page."""
    x = e["external"]
    f, want = x.get("fit"), x.get("want")
    if want or not f:
        return {"status": "waiting" if want else "", "text": texts.tr("sub_waits") if want else "", "tone": "", "notes": [], "parts": []}
    st = f["status"]
    by = texts.tr("sub_by_subs", f["name"]) if f.get("kind") == subsync.SUBS else texts.tr("sub_by_speech") if f.get("kind") == subsync.SPEECH else ""
    text = {subsync.VERIFIED: "sub_ok", core.BY_HAND: "sub_hand", subsync.UNVERIFIED: "sub_unsure", subsync.NOT_FOUND: "sub_none", "few": "sub_few"}.get(st, "sub_unreadable")
    notes = []
    if f.get("missing"):
        notes.append(texts.trn("sub_missing", len(f["missing"]), length_text(sum(b - a for a, b in f["missing"]), texts.current), ", ".join(clock(a) for a, _b in f["missing"][:4]) + (" …" if len(f["missing"]) > 4 else "")))
    if f.get("lost"):
        notes.append(texts.trn("sub_lost", f["lost"]))
    if f.get("fast") is not None and f["fast"] >= 0.15:
        notes.append(texts.tr("sub_fast", round(f["fast"] * 100)))
    if f.get("ads"):
        notes.append(texts.trn("sub_ads", len(f["ads"])) if settings.get("drop_ads") else texts.trn("sub_ads_stay", len(f["ads"])))
    return {"status": st, "text": texts.tr(text, _move(f), by), "tone": "ok" if st in GOOD else "" if st == "few" else "warn", "notes": notes,
            "parts": [{"first": p["first"], "last": p["last"], "delay": p["delay"]} for p in f.get("parts") or []], "pins": f.get("pins") or []}


def find(plan, key):
    return next((e for e in plan or [] if e["key"] == key and is_ours(e)), None)


def rows(d, key):
    """All captions of a file at their places in the film."""
    e = find(d.plan, key)
    path = config.readable(e["external"]["path"]) if e else None
    if not path or not os.path.isfile(path):
        raise FileNotFoundError(key)
    got = core.preview(path, e["external"].get("fit"), (d.info or {}).get("duration_good") or float("inf"), settings.get("drop_ads"))
    return {"key": key, "name": os.path.basename(path), "pictures": group(e["t"]["codec"]) != "text", "delay_ms": e["external"].get("delay_ms") or 0, "rows": got, **{"fit": view(e)}}


def by_hand(e, pins):
    """pins [[number of the caption, s of the film]]; ValueError when they make no sense. An empty list = measure again."""
    x = e["external"]
    if not pins:
        x.pop("fit", None)
        x["want"] = "auto"
        return
    x["fit"] = core.by_hand(x["path"], pins, x.get("fit"))
    x["delay_ms"] = 0
    x.pop("want", None)
