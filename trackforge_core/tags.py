"""Tags of MKV files: what stays after cleaning and how the sync status is written (the agreement with HB Cluster and the
library overview is in docs/tags.md).

Global tags (the whole film): ENCODING_* (written by HB Cluster), AUDIO_SYNC_* and SUB_SYNC_* (written here) stay, the
rest goes. Tags of tracks: only the statistics stay (MediaInfo shows the bit rate from them).
  verified = the check over the whole film confirmed the sync,  manual = a person set or accepted it.
  AUDIO_SYNC_METHOD (since 0.35.0-dev.9) only when the dub was not simply measured against the good film.
"""
import copy
import datetime
import os
import shutil
import xml.etree.ElementTree as ET
from dataclasses import dataclass

from .mux import own_file, temp_folder

KEEP_GLOBAL_PREFIXES = ("ENCODING_", "AUDIO_SYNC_", "SUB_SYNC_")
TRACK_STATISTICS = ("BPS", "DURATION", "NUMBER_OF_FRAMES", "NUMBER_OF_BYTES",
                    "_STATISTICS_WRITING_APP", "_STATISTICS_WRITING_DATE_UTC", "_STATISTICS_TAGS")
VERIFIED, MANUAL = "verified", "manual"
READ_TIMEOUT = 300            # seconds; reading the tags of a healthy file takes a moment
_UID_TARGETS = ("TrackUID", "EditionUID", "ChapterUID", "AttachmentUID")


def parse(xml_text):
    """XML from mkvextract → list of <Tag> elements."""
    xml_text = (xml_text or "").lstrip("\ufeff").strip()
    if not xml_text:
        return []
    return list(ET.fromstring(xml_text).findall("Tag"))


def _targets(tag):
    out = {}
    tg = tag.find("Targets")
    if tg is not None:
        for c in tg:
            out.setdefault(c.tag, []).append((c.text or "").strip())
    return out


def _name(simple):
    return (simple.findtext("Name") or "").strip()


def is_global(tag):
    """A global tag points at no track, edition, chapter or attachment."""
    t = _targets(tag)
    return not any(k in t for k in _UID_TARGETS)


def keep_global(tags, keep_prefixes=KEEP_GLOBAL_PREFIXES):
    """Copies of the global tags with the allowed items only (keep_prefixes=None = all). Empty tags are left out."""
    out = []
    for tag in tags or []:
        if not is_global(tag):
            continue
        new = ET.Element("Tag")
        tg = tag.find("Targets")
        new.append(copy.deepcopy(tg) if tg is not None else ET.Element("Targets"))
        for s in tag.findall("Simple"):
            if keep_prefixes is None or _name(s).upper().startswith(tuple(keep_prefixes)):
                new.append(copy.deepcopy(s))
        if new.find("Simple") is not None:
            out.append(new)
    return out


def set_values(global_tags, reset_prefix=None, values=None):
    """Removes the items starting with reset_prefix (and those written again) and adds values (name → text)."""
    values = dict(values or {})
    names = {k.upper() for k in values}
    for tag in global_tags:
        for s in list(tag.findall("Simple")):
            n = _name(s).upper()
            if (reset_prefix and n.startswith(reset_prefix)) or n in names:
                tag.remove(s)
    global_tags = [t for t in global_tags if t.find("Simple") is not None]
    if values:
        target = global_tags[0] if global_tags else None
        if target is None:
            target = ET.Element("Tag")
            ET.SubElement(target, "Targets")
            global_tags.append(target)
        for k, v in values.items():
            s = ET.SubElement(target, "Simple")
            ET.SubElement(s, "Name").text = k
            ET.SubElement(s, "String").text = str(v)
    return global_tags


def now_utc():
    """Time in the form of ENCODING_DATE of HB Cluster: 2026-12-08T12:20:00Z."""
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sync_values(kind, status, when=None, method=""):
    """kind 'AUDIO' / 'SUB' → (prefix to remove, new values). status None = only remove what is no longer true.
    method: how it was verified, when it was not the direct measurement (sync.SyncSolution.verified_by)."""
    prefix = f"{kind}_SYNC_"
    if not status:
        return prefix, {}
    return prefix, {f"{prefix}CHECK": status, f"{prefix}DATE": when or now_utc(), **({f"{prefix}METHOD": method} if method else {})}


def track_stats(tags):
    """{TrackUID: [copies of the statistics of the track]}."""
    out = {}
    for tag in tags or []:
        t = _targets(tag)
        if "TrackUID" not in t or any(k in t for k in ("EditionUID", "ChapterUID", "AttachmentUID")):
            continue
        keep = [copy.deepcopy(s) for s in tag.findall("Simple") if _name(s).upper() in TRACK_STATISTICS]
        for uid in t["TrackUID"]:
            out.setdefault(uid, []).extend(copy.deepcopy(x) for x in keep)
    return out


def flat(tags_list):
    """[(NAME, value)] of global tags – to compare and print."""
    return [(_name(s).upper(), (s.findtext("String") or "").strip()) for t in tags_list or [] for s in t.findall("Simple")]


def needs_cleaning(tags, wanted_global):
    """Is there anything to change? (other global tags than wanted, tags of tracks besides the statistics, tags of
    chapters, editions or attachments)."""
    if sorted(flat([t for t in tags or [] if is_global(t)])) != sorted(flat(wanted_global)):
        return True
    for tag in tags or []:
        if is_global(tag):
            continue
        t = _targets(tag)
        if "TrackUID" not in t or any(k in t for k in ("EditionUID", "ChapterUID", "AttachmentUID")):
            return True
        if any(_name(s).upper() not in TRACK_STATISTICS for s in tag.findall("Simple")):
            return True
    return False


def to_xml(tag_elems):
    root = ET.Element("Tags")
    for t in tag_elems:
        root.append(copy.deepcopy(t))
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode")


def read(ctx, path):
    """Tags of a file: list of <Tag>; [] = the file has none; None = they cannot be read (then nothing is changed)."""
    tmp = temp_folder(ctx, "tf_tags_")
    try:
        out = os.path.join(tmp, "tags.xml")
        rc, _out, _err = ctx.run_raw([ctx.tools.mkvextract, path, "tags", out], timeout=READ_TIMEOUT)
        if rc not in (0, 1):
            return None
        if not os.path.exists(out) or os.path.getsize(out) == 0:
            return []
        with open(out, encoding="utf-8-sig", errors="replace") as fh:
            return parse(fh.read())
    except (OSError, ET.ParseError):
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def write_args(tmp, global_tags, track_stats=None, track_numbers=None, clear_all=False):
    """Arguments for mkvpropedit. The XML files are written into tmp and named without a folder – mkvpropedit must run
    with tmp as its working folder (a path with "C:" would fall apart in the argument).
    clear_all: first remove all tags (also of chapters and attachments), then write the global ones and the statistics."""
    args = ["--tags", "all:"] if clear_all else []
    if global_tags:
        with open(os.path.join(tmp, "global.xml"), "w", encoding="utf-8") as f:
            f.write(to_xml(global_tags))
        args += ["--tags", "global:global.xml"]
    elif not clear_all:
        args += ["--tags", "global:"]
    if clear_all:
        for uid, simples in (track_stats or {}).items():
            num = (track_numbers or {}).get(str(uid))
            if num is None or not simples:
                continue
            tag = ET.Element("Tag")
            ET.SubElement(tag, "Targets")
            for s in simples:
                tag.append(s)
            name = f"track{num}.xml"
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(to_xml([tag]))
            args += ["--tags", f"track:@{num}:{name}"]
    return args


def write_global(ctx, path, global_tags):
    """Replaces the global tags of a file (header only, no remux). True = written."""
    tmp = temp_folder(ctx, "tf_tagw_")
    try:
        args = write_args(tmp, global_tags)
        rc, _out, _err = ctx.run_raw([ctx.tools.mkvpropedit, os.path.abspath(own_file(ctx, path))] + args, cwd=tmp)
        return rc in (0, 1)
    except OSError:
        return False
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@dataclass
class Origin:
    """Where the sound or the subtitles of the result come from. changed: something was added from elsewhere, so the older
    sync status is no longer true; status: "verified", "manual", or None = cannot be told (the older one only goes)."""
    changed: bool = False
    status: str = None
    method: str = ""


def result_tags(source_tags, audio=None, subs=None, filtered=True, when=None):
    """Global tags of the result: those of the good source only (the dub source never adds anything) + the new sync status.
    filtered: only the allowed prefixes stay. None = the source cannot be read (the tags are then left alone)."""
    if source_tags is None:
        return None
    out = keep_global(source_tags, KEEP_GLOBAL_PREFIXES if filtered else None)
    for kind, o in (("AUDIO", audio), ("SUB", subs)):
        if o is not None and o.changed:
            prefix, values = sync_values(kind, o.status, when, o.method)
            out = set_values(out, prefix, values)
    return out


def describe(global_tags, nothing="none"):
    """Short text for a log: "ENCODING_* 5×, AUDIO_SYNC_CHECK=verified, AUDIO_SYNC_DATE=…"."""
    items = flat(global_tags)
    enc = sum(1 for n, _v in items if n.startswith("ENCODING_"))
    parts = [f"ENCODING_* {enc}×"] if enc else []
    parts += [f"{n}={v}" for n, v in items if not n.startswith("ENCODING_")]
    return ", ".join(parts) if parts else nothing
