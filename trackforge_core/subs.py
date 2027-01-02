"""Subtitle tracks: what they are (forced, for the deaf, commentary, full) and forced captions taken out of picture subtitles.

  forced      few captions for the length of the film or against the full track of the same language; for PGS and VobSub also by the
              forced flag of the captions
  sdh         text: descriptions of sounds and names of speakers; pictures: the times of the full track and clearly more captions
  commentary  by the label, or when the times of the captions do not fit the dialogue of the full track
  extract     a picture track where only some captions are flagged: they can be put into a track of their own (filter_forced)

Results are codes and numbers; the sentences are in texts.py (subs_reason_text, subs_forced_text). No Java, no BDSup2Sub.
The algorithms are those of the desktop app up to 0.35.0-dev.9.
"""
import bisect
import os
import re
import shutil
import struct
from concurrent.futures import ThreadPoolExecutor

from .mux import temp_folder
from .probe import get_duration, probe_tracks

PGS_CODECS = ("hdmv_pgs_subtitle", "pgs", "s_hdmv/pgs")
VOBSUB_CODECS = ("dvd_subtitle", "vobsub", "s_vobsub")
TEXT_CODECS = ("subrip", "srt", "ass", "ssa", "mov_text", "webvtt", "text", "s_text/utf8", "s_text/ass", "s_text/ssa")
RE_COMMENT = re.compile(r"(?i)(commentary|koment[aá][rř])")
RE_SDH = re.compile(r"(?i)(\bsdh\b|\bcc\b|hearing|neslyš|\bhi\b)")
RE_FORCED = re.compile(r"(?i)(forced|vynucen)")
RE_SDH_CUE = re.compile(r"\[[^\]]{2,}\]|\([^)]{3,}\)|[♪♫]|^\s*-?\s*[A-ZÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ][A-ZÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ0-9 .'\-]{1,25}:", re.M)
RE_TAGS = re.compile(r"\{[^}]*\}|<[^>]+>")


def group(codec):
    c = (codec or "").lower()
    if c in PGS_CODECS:
        return "pgs"
    if c in VOBSUB_CODECS:
        return "vobsub"
    if c in TEXT_CODECS:
        return "text"
    return "other"


# ---------------------------------------------------------------------------
# PGS (Blu-ray picture subtitles)
# ---------------------------------------------------------------------------
def _pcs_parse(p):
    w, h, fr, num, state, pal_upd, pal_id, nobj = struct.unpack_from(">HHBHBBBB", p, 0)
    objs, o = [], 11
    for _ in range(nobj):
        oid, win, flags, x, y = struct.unpack_from(">HBBHH", p, o)
        o += 8
        crop = bytes(p[o:o + 8]) if flags & 0x80 else b""
        o += len(crop)
        objs.append({"id": oid, "win": win, "flags": flags, "x": x, "y": y, "crop": crop})
    return {"w": w, "h": h, "fr": fr, "num": num, "state": state, "pal_upd": pal_upd, "pal_id": pal_id, "objs": objs}


def _pcs_build(pcs, objs, state):
    b = struct.pack(">HHBHBBBB", pcs["w"], pcs["h"], pcs["fr"], pcs["num"], state, 0, pcs["pal_id"], len(objs))
    for ob in objs:
        b += struct.pack(">HBBHH", ob["id"], ob["win"], ob["flags"], ob["x"], ob["y"]) + ob["crop"]
    return b


def _segment(typ, pts, dts, payload):
    return b"PG" + struct.pack(">IIBH", pts & 0xFFFFFFFF, dts & 0xFFFFFFFF, typ, len(payload)) + payload


def pgs_read(path):
    """Display sets of a PGS file: [{pts, pcs, segs: [(type, pts, dts, payload)]}]."""
    with open(path, "rb") as f:
        data = f.read()
    pos, n, sets, cur = 0, len(data), [], None
    while pos + 13 <= n:
        if data[pos:pos + 2] != b"PG":
            raise ValueError(f"damaged PGS (position {pos})")
        pts, dts, typ, size = struct.unpack_from(">IIBH", data, pos + 2)
        payload = data[pos + 13:pos + 13 + size]
        pos += 13 + size
        if typ == 0x16:
            cur = {"pts": pts, "pcs": _pcs_parse(payload), "segs": []}
            sets.append(cur)
        if cur is None:
            continue
        cur["segs"].append((typ, pts, dts, payload))
        if typ == 0x80:
            cur = None
    return sets


def pgs_events(sets):
    """Captions on the screen: [(start s, end s, forced, None)]. The same objects right after each other (a refresh, a fade) = one caption."""
    ev = []
    real = [s for s in sets if not s["pcs"]["pal_upd"]]
    for i, s in enumerate(real):
        objs = s["pcs"]["objs"]
        if not objs:
            continue
        start = s["pts"] / 90000.0
        end = real[i + 1]["pts"] / 90000.0 if i + 1 < len(real) else start + 4.0
        forced = any(o["flags"] & 0x40 for o in objs)
        key = tuple(sorted(o["id"] for o in objs))
        if ev and abs(ev[-1][1] - start) < 0.001 and ev[-1][3] == key and ev[-1][2] == forced:
            ev[-1] = (ev[-1][0], end, forced, key)
        else:
            ev.append((start, end, forced, key))
    return [(a, b, f, None) for a, b, f, _ in ev]


def pgs_filter_forced(src, dst):
    """Writes only the captions with the forced flag into dst. Every display set that is kept stands on its own (the start of an
    epoch with its window, palette and picture) and is followed by one that clears the screen. Returns the number of forced
    captions (0 = nothing was written)."""
    sets = pgs_read(src)
    wds, pds, ods = None, {}, {}
    out = bytearray()
    showing, shown_key, count = False, None, 0
    for s in sets:
        pcs = s["pcs"]
        if pcs["state"] & 0x80:  # start of an epoch: earlier definitions are gone
            pds, ods = {}, {}
        frag = {}
        for typ, _pts, _dts, p in s["segs"]:
            if typ == 0x17:
                wds = bytes(p)
            elif typ == 0x14 and p:
                pds[p[0]] = bytes(p)
            elif typ == 0x15 and len(p) >= 4:
                oid, seq = struct.unpack_from(">H", p, 0)[0], p[3]
                if seq & 0x80 or oid not in frag:
                    frag[oid] = [bytes(p)]
                else:
                    frag[oid].append(bytes(p))
        ods.update(frag)
        pts = s["pts"]
        forced_objs = [o for o in pcs["objs"] if o["flags"] & 0x40]
        if forced_objs and wds and all(o["id"] in ods for o in forced_objs):
            out += _segment(0x16, pts, 0, _pcs_build(pcs, forced_objs, 0x80))
            out += _segment(0x17, pts, 0, wds)
            pal = pds.get(pcs["pal_id"])
            if pal:
                out += _segment(0x14, pts, 0, pal)
            for oid in dict.fromkeys(o["id"] for o in forced_objs):
                for p in ods[oid]:
                    out += _segment(0x15, pts, 0, p)
            out += _segment(0x80, pts, 0, b"")
            key = tuple(sorted(o["id"] for o in forced_objs))
            if not showing or (key != shown_key and not pcs["pal_upd"]):
                count += 1
            showing, shown_key = True, key
        elif showing and not (pcs["pal_upd"] and not pcs["objs"]):
            out += _segment(0x16, pts, 0, _pcs_build(pcs, [], 0x00))
            out += _segment(0x17, pts, 0, wds)
            out += _segment(0x80, pts, 0, b"")
            showing, shown_key = False, None
    if count:
        with open(dst, "wb") as f:
            f.write(out)
    return count


# ---------------------------------------------------------------------------
# VobSub (DVD picture subtitles, .idx + .sub from mkvextract)
# ---------------------------------------------------------------------------
def _vobsub_index(idx_path):
    """(header lines of the .idx, [(time s, position in the .sub, the line itself)])."""
    head, ents = [], []
    with open(idx_path, encoding="latin-1") as f:
        for line in f:
            m = re.match(r"\s*timestamp:\s*(-?)(\d+):(\d+):(\d+):(\d+),\s*filepos:\s*([0-9a-fA-F]+)", line)
            if m:
                t = int(m.group(2)) * 3600 + int(m.group(3)) * 60 + int(m.group(4)) + int(m.group(5)) / 1000
                ents.append(((-t if m.group(1) else t), int(m.group(6), 16), line))
            else:
                head.append(line)
    return head, ents


def _vobsub_spu(chunk):
    """One SPU caption from a piece of MPEG-PS (pack + PES private stream 1)."""
    spu, pos, n = bytearray(), 0, len(chunk)
    while pos + 4 <= n:
        if chunk[pos:pos + 3] != b"\x00\x00\x01":
            pos += 1
            continue
        sid = chunk[pos + 3]
        if sid == 0xBA:  # pack header (MPEG-2)
            if pos + 14 > n:
                break
            pos += 14 + (chunk[pos + 13] & 0x07)
        elif sid == 0xBD and pos + 9 <= n:  # private stream 1 = subtitles
            ln = struct.unpack_from(">H", chunk, pos + 4)[0]
            hdr = chunk[pos + 8]
            data = chunk[pos + 9 + hdr:pos + 6 + ln]
            spu += data[1:]  # the first byte is the number of the subtitle stream
            pos += 6 + ln
        elif pos + 6 <= n:
            pos += 6 + struct.unpack_from(">H", chunk, pos + 4)[0]
        else:
            break
    if len(spu) >= 4:
        size = struct.unpack_from(">H", spu, 0)[0]
        return bytes(spu[:size]) if size else bytes(spu)
    return b""


def _spu_info(spu):
    """(forced, duration s) from the control sequences of an SPU. Command 0x00 = forced display."""
    if len(spu) < 4:
        return False, None
    forced, dur = False, None
    off = struct.unpack_from(">H", spu, 2)[0]
    seen = set()
    while off + 4 <= len(spu) and off not in seen:
        seen.add(off)
        delay = struct.unpack_from(">H", spu, off)[0] * 1024 / 90000.0
        nxt = struct.unpack_from(">H", spu, off + 2)[0]
        p = off + 4
        while p < len(spu):
            c = spu[p]
            p += 1
            if c == 0x00:
                forced = True
            elif c == 0x02:
                dur = delay
            elif c == 0x03 or c == 0x04:
                p += 2
            elif c == 0x05:
                p += 6
            elif c == 0x06:
                p += 4
            elif c == 0x07 and p + 2 <= len(spu):
                p += struct.unpack_from(">H", spu, p)[0]
            elif c == 0xFF:
                break
        if nxt == off:
            break
        off = nxt
    return forced, dur


def vobsub_events(idx_path):
    """[(start, end, forced, None)] of a pair .idx / .sub."""
    head, ents = _vobsub_index(idx_path)
    sub_path = os.path.splitext(idx_path)[0] + ".sub"
    with open(sub_path, "rb") as f:
        data = f.read()
    ev = []
    for k, (t, pos, _l) in enumerate(ents):
        end_pos = ents[k + 1][1] if k + 1 < len(ents) else len(data)
        forced, dur = _spu_info(_vobsub_spu(data[pos:end_pos]))
        nxt = ents[k + 1][0] if k + 1 < len(ents) else t + 4.0
        ev.append((t, t + dur if dur else min(nxt, t + 4.0), forced, None))
    return ev


def vobsub_filter_forced(idx_path, out_idx):
    """Writes an .idx / .sub with the captions that have the forced command only. A VobSub caption stands on its own (its picture and
    the time it goes off), so its data are simply copied. Returns their number (0 = nothing was written)."""
    head, ents = _vobsub_index(idx_path)
    with open(os.path.splitext(idx_path)[0] + ".sub", "rb") as f:
        data = f.read()
    out, lines = bytearray(), []
    for k, (t, pos, line) in enumerate(ents):
        end_pos = ents[k + 1][1] if k + 1 < len(ents) else len(data)
        chunk = data[pos:end_pos]
        forced, _d = _spu_info(_vobsub_spu(chunk))
        if forced:
            lines.append(re.sub(r"filepos:\s*[0-9a-fA-F]+", f"filepos: {len(out):09x}", line))
            out += chunk
    if not lines:
        return 0
    with open(os.path.splitext(out_idx)[0] + ".sub", "wb") as f:
        f.write(out)
    with open(out_idx, "w", encoding="latin-1", newline="") as f:
        f.write("".join(head).rstrip("\r\n") + "\n" + "".join(lines))
    return len(lines)


def filter_forced(src, dst):
    """Forced captions of a PGS (.sup) or VobSub (.idx) file, by the extension of the source."""
    if src.lower().endswith(".idx"):
        return vobsub_filter_forced(src, dst)
    return pgs_filter_forced(src, dst)


# ---------------------------------------------------------------------------
# Text subtitles
# ---------------------------------------------------------------------------
def _seconds(h, m, s, frac):
    return int(h) * 3600 + int(m) * 60 + int(s) + int(frac) / (10 ** len(frac))


def text_events(path):
    """[(start, end, False, text)] of a .srt / .ass / .ssa file, whatever its letters are (UTF-16 and Windows-1250 of older files as well)."""
    from .retime import read_text
    txt = read_text(path).replace("\r\n", "\n").replace("\r", "\n")
    ev = []
    if os.path.splitext(path)[1].lower() in (".ass", ".ssa"):
        fmt, in_ev = None, False
        for line in txt.splitlines():
            ls = line.strip()
            if ls.startswith("["):
                in_ev = ls.lower() == "[events]"
                continue
            if in_ev and ls.lower().startswith("format:"):
                fmt = [x.strip().lower() for x in ls[7:].split(",")]
            elif in_ev and fmt and ls.lower().startswith("dialogue:"):
                parts = ls[9:].split(",", len(fmt) - 1)
                if len(parts) < len(fmt):
                    continue
                d = dict(zip(fmt, parts))
                try:
                    st = _seconds(*re.match(r"(\d+):(\d+):(\d+)[.:](\d+)", d["start"].strip()).groups())
                    en = _seconds(*re.match(r"(\d+):(\d+):(\d+)[.:](\d+)", d["end"].strip()).groups())
                except (AttributeError, KeyError):
                    continue
                t = RE_TAGS.sub("", d.get("text", "")).replace("\\N", "\n").replace("\\n", "\n").strip()
                if t:
                    ev.append((st, en, False, t))
    else:
        for m in re.finditer(r"(\d+):(\d+):(\d+)[,.](\d+)\s*-->\s*(\d+):(\d+):(\d+)[,.](\d+)[^\n]*\n(.*?)(?:\n\s*\n|\Z)", txt, re.S):
            g = m.groups()
            t = RE_TAGS.sub("", g[8]).strip()
            if t:
                ev.append((_seconds(*g[0:4]), _seconds(*g[4:8]), False, t))
    ev.sort(key=lambda e: e[0])
    return ev


# ---------------------------------------------------------------------------
# Analysis
# ---------------------------------------------------------------------------
def overlap(a, b, tol=0.5):
    """Share of the captions of a whose middle falls into a caption of b (± tol s)."""
    if not a or not b:
        return 0.0
    starts = [e[0] for e in b]
    hit = 0
    for e in a:
        mid = (e[0] + e[1]) / 2
        i = bisect.bisect_right(starts, mid + tol) - 1
        for j in range(i, max(-1, i - 6), -1):
            if b[j][1] >= mid - tol:
                hit += 1
                break
    return hit / len(a)


def extract(ctx, path, tracks, tmp, duration=None):
    """Takes the given subtitle tracks out of the film in one read. Returns {idx: file}. tracks: idx (ffprobe), mkv_id, codec.
    By mkvextract; without it by FFmpeg, which cannot take DVD subtitles out."""
    outs = {}
    if ctx.tools.mkvextract:
        args = []
        for t in tracks:
            g = group(t["codec"])
            text = ".ass" if "ass" in t["codec"].lower() or "ssa" in t["codec"].lower() else ".srt"
            outs[t["idx"]] = os.path.join(tmp, f"s{t['idx']}" + (".sup" if g == "pgs" else ".idx" if g == "vobsub" else text))
            args.append(f"{t['mkv_id']}:{outs[t['idx']]}")

        def percent(line):
            m = re.search(r"(\d+)\s*%", line)
            if m:
                ctx.progress(int(m.group(1)) / 100)
        ctx.run_lines([ctx.tools.mkvextract, "--gui-mode", path, "tracks"] + args, percent)
    else:
        cmd = [ctx.tools.ffmpeg, "-v", "error", "-nostats", "-progress", "pipe:1", "-y", "-i", path]
        for t in tracks:
            if group(t["codec"]) == "vobsub":
                continue
            pgs = group(t["codec"]) == "pgs"
            outs[t["idx"]] = os.path.join(tmp, f"s{t['idx']}" + (".sup" if pgs else ".srt"))
            cmd += ["-map", f"0:{t['idx']}"] + (["-c", "copy", "-f", "sup"] if pgs else ["-c:s", "srt", "-f", "srt"]) + [outs[t["idx"]]]

        def percent(line):
            m = re.match(r"out_time_(?:ms|us)=(\d+)", line)
            if m and duration:
                ctx.progress(int(m.group(1)) / 1e6 / duration)
        ctx.run_lines(cmd, percent)
    return {i: o for i, o in outs.items() if os.path.exists(o) and os.path.getsize(o) > 0}


def label_role(t):
    """Role by the name and the flags of a track: commentary, forced, sdh or None."""
    title = t.get("title") or ""
    if t.get("comment") or RE_COMMENT.search(title):
        return "commentary"
    if t.get("forced") or RE_FORCED.search(title):
        return "forced"
    if t.get("sdh") or RE_SDH.search(title):
        return "sdh"
    return None


def _events(path):
    """Captions of a file taken out of a film, None = it cannot be read."""
    f = path.lower()
    try:
        return pgs_events(pgs_read(path)) if f.endswith(".sup") else vobsub_events(path) if f.endswith(".idx") else text_events(path)
    except Exception:
        return None


def analyze(ctx, path, tracks, duration, keep_dir=None, workers=None, pre_files=None):
    """tracks: dicts with idx, mkv_id, lang, codec, title, forced, sdh, comment. pre_files: {idx: file} of tracks that are outside of
    the film already (external subtitles). keep_dir: the files taken out stay there. Returns {idx: result}:
      role, label (role by the label), confidence (certain, high, medium, label, none), mismatch (the label says something else, or
      nothing at all), n, n_forced, forced (none, all, some, unknown, "" = text), extractable, file,
      why {code, …numbers} and note (unconfirmed_sdh, unconfirmed_commentary, differs) – for texts.subs_reason_text"""
    pre_files = dict(pre_files or {})
    can_dvd = bool(ctx.tools.mkvextract)
    usable = [t for t in tracks if group(t["codec"]) in ("pgs", "vobsub", "text") and t["idx"] not in pre_files
              and (can_dvd or group(t["codec"]) != "vobsub")]
    tmp = keep_dir or temp_folder(ctx, "tf_subs_")
    try:
        files = extract(ctx, path, usable, tmp, duration) if usable else {}
        files.update(pre_files)
        ctx.check()
        with ThreadPoolExecutor(max_workers=workers or os.cpu_count() or 2) as ex:
            events = dict(zip(files, ex.map(_events, files.values())))
    finally:
        if not keep_dir:
            shutil.rmtree(tmp, ignore_errors=True)
    minutes = max(1.0, (duration or 0) / 60.0)
    by_lang = {}
    for t in tracks:
        by_lang.setdefault(t.get("lang") or "und", []).append(t)
    out = {}
    for ts in by_lang.values():
        out.update(_judge_language(ts, events, files, minutes, can_dvd))
    return out


def scan_file(ctx, path):
    """All subtitle tracks of a film: ([track as for analyze], {idx: result}). Reads the whole file, writes nothing next to it."""
    tracks = [{"idx": t["idx"], "mkv_id": t["mkv_id"], "lang": t["lang_raw"], "codec": t["codec"], "title": t["title_raw"],
               "forced": bool(t["forced"]), "sdh": bool(t["is_sdh"]), "comment": bool(t["is_comm"])} for t in probe_tracks(ctx, path)["subs"]]
    return tracks, analyze(ctx, path, tracks, get_duration(ctx, path)) if tracks else {}


def _judge_language(ts, events, files, minutes, can_dvd):
    """Roles of the subtitle tracks of one language."""
    out = {}
    meas = {t["idx"]: events[t["idx"]] for t in ts if events.get(t["idx"])}
    n_max = max((len(v) for v in meas.values()), default=0)
    full = [t for t in ts if t["idx"] in meas and len(meas[t["idx"]]) >= 0.5 * n_max and len(meas[t["idx"]]) / minutes >= 2.0]
    # the track with the dialogue: a full one without a label, otherwise SDH; a commentary only when there is nothing else
    plain = [t for t in full if label_role(t) not in ("commentary", "sdh")] or [t for t in full if label_role(t) == "sdh"] or full
    ref = min(plain, key=lambda t: (group(t["codec"]) != "text", len(meas[t["idx"]]))) if plain else None
    for t in ts:
        i, lr, ev, grp = t["idx"], label_role(t), meas.get(t["idx"]), group(t["codec"])
        graphic = grp in ("pgs", "vobsub")
        r = {"label": lr, "n": len(ev) if ev else 0, "n_forced": 0, "extractable": False, "file": None, "mismatch": False,
             "forced": "unknown" if graphic else "", "note": None}
        if not ev:
            code = "dvd_needs_mkvextract" if grp == "vobsub" and not can_dvd else "unreadable" if grp != "other" else "unknown_format"
            r.update(role=lr or "unknown", confidence="label" if lr else "none", why={"code": code})
            out[i] = r
            continue
        n = len(ev)
        nf = sum(1 for e in ev if e[2])
        r["n_forced"] = nf
        rate = n / minutes
        if graphic:
            r["file"] = files.get(i)
            r["forced"] = "none" if nf == 0 else "all" if nf >= 0.8 * n else "some"
        if graphic and nf >= 0.8 * n:
            cr, cc, why = "forced", "certain", {"code": "all_flagged"}
        elif rate < 1.0 and (n_max == n or n < 0.3 * n_max):
            cr, cc, why = "forced", "high" if rate < 0.6 else "medium", {"code": "few", "rate": rate}
        else:
            other = ref is not None and ref["idx"] != i
            ov = overlap(ev, meas[ref["idx"]]) if other else 1.0
            sdh = sum(1 for e in ev if e[3] and RE_SDH_CUE.search(e[3])) / n if grp == "text" else None
            nr = len(meas[ref["idx"]]) if ref else n
            if other and ov < 0.35:
                cr, cc, why = "commentary", "medium", {"code": "other_times", "overlap": ov}
            elif sdh is not None and sdh >= 0.08:
                cr, cc, why = "sdh", "high" if sdh >= 0.15 else "medium", {"code": "sound_cues", "share": sdh}
            elif graphic and other and n >= 1.12 * nr and ov >= 0.75:
                cr, cc, why = "sdh", "medium", {"code": "more_captions", "more": n / nr - 1}
            else:
                cr, cc, why = "full", "high" if sdh is not None else "medium", {"code": "full", "rate": rate}
        r["extractable"] = bool(graphic and 0 < nf < 0.8 * n)
        # the label against the content
        if lr is None or lr == cr:
            r.update(role=cr, confidence="certain" if lr else cc, mismatch=lr is None and cr in ("forced", "sdh", "commentary"))
        elif lr == "sdh" and cr == "full":
            r.update(role="sdh", confidence="label", note="unconfirmed_sdh")
        elif lr == "commentary" and cr in ("full", "sdh"):
            # a commentary has a similar density and times as the dialogue, the content cannot tell it reliably
            r.update(role="commentary", confidence="label", note="unconfirmed_commentary")
        else:
            r.update(role=cr, confidence=cc, mismatch=True, note="differs")
        r["content"], r["why"] = cr, why
        out[i] = r
    return out
