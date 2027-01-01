"""Captions that are pictures, one by one: Blu-ray (PGS) and DVD (VobSub), with their times, places on the screen and colours."""
import os
import re
import struct
import zlib
from dataclasses import dataclass, field

import numpy as np

from .. import retime, subs


@dataclass
class Caption:
    """What is on the screen at once."""
    start: float
    end: float
    forced: bool
    screen: tuple                            # (width, height)
    parts: list = field(default_factory=list)   # [(x, y, numbers of colours, colours (n, 4): Y, Cr, Cb, alpha 0 … 255)]
    number: int = 0                          # of the caption in the file


# ---------------------------------------------------------------------------------------------------
# PGS
# ---------------------------------------------------------------------------------------------------
def _runs(data, w, h):
    """The picture of an object: runs of one colour, line by line."""
    out = np.zeros(w * h, np.uint8)
    i, n, x, y = 0, len(data), 0, 0
    try:
        while i < n and y < h:
            c, k = data[i], 1
            i += 1
            if not c:
                f = data[i]
                i += 1
                if not f:
                    x, y = 0, y + 1
                    continue
                k = f & 0x3F
                if f & 0x40:
                    k = k << 8 | data[i]
                    i += 1
                if f & 0x80:
                    c = data[i]
                    i += 1
            at = y * w + x
            x += k
            if c and x <= w:
                if k == 1:
                    out[at] = c
                else:
                    out[at:at + k] = c
            elif c:
                out[at:(y + 1) * w] = c
    except IndexError:                                        # cut off: what is there is used
        pass
    return out.reshape(h, w)


def _pgs_parts(segs):
    """[(x, y, picture, colours)] of one entry of retime.pgs_shows, and how visible it is."""
    pcs = subs._pcs_parse(segs[0][1])
    colours, objects = np.zeros((256, 4), np.uint8), {}
    for typ, d in segs:
        if typ == 0x14:
            e = np.frombuffer(d[2:2 + (len(d) - 2) // 5 * 5], np.uint8).reshape(-1, 5)
            colours[e[:, 0]] = e[:, 1:]
        elif typ == 0x15:
            oid = d[0] << 8 | d[1]
            if d[3] & 0x80 and len(d) >= 11:
                objects[oid] = [d[7] << 8 | d[8], d[9] << 8 | d[10], bytearray(d[11:])]
            elif oid in objects:
                objects[oid][2] += d[4:]
    parts = []
    for o in pcs["objs"]:
        if o["id"] not in objects:
            continue
        w, h, raw = objects[o["id"]]
        if not (0 < w <= 4096 and 0 < h <= 4096):
            continue
        pic = _runs(raw, w, h)
        if len(o["crop"]) == 8:
            cx, cy, cw, ch = struct.unpack(">HHHH", o["crop"])
            pic = pic[cy:cy + ch, cx:cx + cw]
        if pic.size:
            parts.append((o["x"], o["y"], pic, colours))
    return parts, int(colours[:, 3].max()), (pcs["w"], pcs["h"]), any(o["flags"] & 0x40 for o in pcs["objs"])


def _pgs(path, only=None):
    shows = retime.pgs_shows(path)
    n, number = 0, -1
    while n < len(shows):
        k = n + 1                                             # one caption with its fades
        while k < len(shows) and not shows[k][2] and shows[k][0] - shows[k - 1][1] < 0.001:
            k += 1
        number += 1
        if only is not None and number not in only:
            n = k
            continue
        best = None
        for s in shows[n:k]:
            pal = next((d for t, d in s[3] if t == 0x14), b"")
            seen = sum(pal[6::5])
            if best is None or seen > best[0]:
                best = (seen, s[3])
        parts, _top, screen, forced = _pgs_parts(best[1])
        yield Caption(shows[n][0], shows[k - 1][1], forced, screen, parts, number)
        n = k


# ---------------------------------------------------------------------------------------------------
# VobSub
# ---------------------------------------------------------------------------------------------------
def _field(data, at, w, rows):
    """Every other row of a DVD picture: runs of 2-bit numbers of colours, read by half-bytes."""
    out = np.zeros((rows, w), np.uint8)
    n, end = at * 2, len(data) * 2
    for y in range(rows):
        x = 0
        while x < w:
            v = 0
            for least in (4, 16, 64, 0):                      # longer runs take more half-bytes
                if n >= end:
                    return out
                v = v << 4 | (data[n >> 1] & 15 if n & 1 else data[n >> 1] >> 4)
                n += 1
                if v >= least:
                    break
            k = v >> 2 or w - x
            out[y, x:x + k] = v & 3
            x += k
        n += n & 1
    return out


def _spu(spu):
    """(x, y, picture of numbers 0 … 3, [4 numbers in the palette], [4 alphas 0 … 15]) of a caption, None = nothing in it."""
    if len(spu) < 4:
        return None
    off = struct.unpack_from(">H", spu, 2)[0]
    colours = alphas = box = at = None
    seen = set()
    try:
        while off + 4 <= len(spu) and off not in seen:
            seen.add(off)
            after, p = struct.unpack_from(">H", spu, off + 2)[0], off + 4
            while p < len(spu):
                c = spu[p]
                p += 1
                if c in (3, 4):
                    v = [spu[p + 1] & 15, spu[p + 1] >> 4, spu[p] & 15, spu[p] >> 4]
                    if c == 3:
                        colours = colours or v
                    elif alphas is None or sum(v) > sum(alphas):
                        alphas = v
                    p += 2
                elif c == 5:
                    b = spu[p:p + 6]
                    box = (b[0] << 4 | b[1] >> 4, (b[1] & 15) << 8 | b[2], b[3] << 4 | b[4] >> 4, (b[4] & 15) << 8 | b[5])
                    p += 6
                elif c == 6:
                    at = struct.unpack_from(">HH", spu, p)
                    p += 4
                elif c == 7:
                    p += max(2, struct.unpack_from(">H", spu, p)[0])
                elif c == 0xFF:
                    break
            off = after
    except (IndexError, struct.error):
        pass
    if not (colours and alphas and box and at):
        return None
    w, h = box[1] - box[0] + 1, box[3] - box[2] + 1
    if not (0 < w <= 2048 and 0 < h <= 2048):
        return None
    pic = np.zeros((h, w), np.uint8)
    pic[0::2], pic[1::2] = _field(spu, at[0], w, (h + 1) // 2), _field(spu, at[1], w, h // 2)
    return box[0], box[2], pic, colours, alphas


def _ycc(rgb):
    r, g, b = (int(rgb[i:i + 2], 16) for i in (0, 2, 4))
    return [16 + 0.257 * r + 0.504 * g + 0.098 * b, 128 + 0.439 * r - 0.368 * g - 0.071 * b, 128 - 0.148 * r - 0.291 * g + 0.439 * b]


def _vobsub(idx, only=None):
    head, ents = subs._vobsub_index(idx)
    line = next((x for x in head if x.lower().startswith("palette:")), "")
    palette = [_ycc(x) for x in re.findall(r"[0-9a-fA-F]{6}", line)] or [[235 - 14 * i, 128, 128] for i in range(16)]
    size = re.search(r"(?im)^size:\s*(\d+)x(\d+)", "".join(head))
    screen = (int(size[1]), int(size[2])) if size else (720, 576)
    times = subs.vobsub_events(idx)
    with open(os.path.splitext(idx)[0] + ".sub", "rb") as fh:
        data = fh.read()
    for n, ((_t, pos, _l), (start, end, forced, _x)) in enumerate(zip(ents, times)):
        if only is not None and n not in only:
            continue
        r = _spu(subs._vobsub_spu(data[pos:ents[n + 1][1] if n + 1 < len(ents) else len(data)]))
        if r is None:
            continue
        if n + 1 < len(times):                                # the next caption takes the place of this one
            end = min(end, max(start + 0.04, times[n + 1][0]))
        end = start + 5.0 if end - start > 60 else end        # … and nobody reads one so long
        x, y, pic, colours, alphas = r
        c = np.array([palette[i % len(palette)] + [a * 17] for i, a in zip(colours, alphas)], np.float32)
        yield Caption(start, end, forced, screen, [(x, y, pic, np.clip(c, 0, 255).astype(np.uint8))], n)


def captions(path, only=None):
    """Captions of a .sup or .idx file in the order of time. only: numbers of those that are wanted."""
    return _pgs(path, only) if path.lower().endswith(".sup") else _vobsub(path, only)


def png(gray):
    """A grey picture (rows × columns, 0 … 255) as a PNG file."""
    h, w = gray.shape
    rows = np.zeros((h, w + 1), np.uint8)
    rows[:, 1:] = gray

    def piece(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return b"\x89PNG\r\n\x1a\n" + piece(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0)) + piece(b"IDAT", zlib.compress(rows.tobytes(), 6)) + piece(b"IEND", b"")
