"""Captions that are pictures → text (0.36.0-dev.6, alpha): without Java, without another program, without the internet.

Every caption is taken apart into lines (lines.py), all of them are brought to one size and read by a small network (net.py). It also says
how sure it is of every letter, and ink that no letter was found for is noticed, so it is known what a human should look at – nothing
uncertain is passed on in silence.
"""
from dataclasses import dataclass, field

import numpy as np

from . import lines as L
from . import pics, words
from .net import Net

LANGS = frozenset(words.OWN)                 # languages it was taught
LOOK = 200                                   # captions from which the size of the letters is found
TOP = 0.42                                   # a line that stands higher on the screen than this belongs to the top
GAP = 0.12                                   # s: the same text again after this = one caption
LEANS = 1.0                                  # slant() above this = italics
CHUNK = 480                                  # lines read between two reports
DOUBT = 0.6                                  # a letter less sure than this should be looked at
_net = None


def knows(lang):
    """Can it read this language? Only Latin letters; where the language is not known, it is tried."""
    return not lang or lang in ("und", "mul", "zxx", "mis") or lang in LANGS


@dataclass
class Line:
    """One line of a caption."""
    text: str
    sure: list                               # of every letter, 0 … 1; 0 for ink without a letter is added to it
    at: float                                # its middle on the screen, 0 = top, 1 = bottom
    left: int
    italic: bool
    picture: np.ndarray                      # as the network saw it (36 × width, 0 … 255)
    missed: int = 0                          # pieces of ink no letter was found for


@dataclass
class Cue:
    start: float
    end: float
    lines: list
    top: bool = False
    forced: bool = False
    number: int = 0                          # of the caption in the file

    @property
    def sure(self):
        return min((0.0 if x.missed else min(x.sure, default=0.0) for x in self.lines), default=0.0)

    def text(self, tags=True):
        """Without the lines nothing could be read in; such a caption is never sure. "" = nothing of it was read."""
        rows = [(x.text, x.italic) for x in self.lines if x.text]
        return joined(rows, self.top, tags) if rows else ""


@dataclass
class Text:
    cues: list = field(default_factory=list)
    captions: int = 0                        # pictures of captions in the file
    small: float = None                      # height of the small letters in rows
    sure: float = 0.0                        # share of letters it is sure of

    def unsure(self, limit=DOUBT):
        """Numbers of the cues somebody should look at."""
        return [n for n, c in enumerate(self.cues) if c.sure < limit]


def joined(rows, top=False, tags=True):
    """Text of a caption for SRT. rows: [(text, italic)]"""
    out, k = [], 0
    while k < len(rows):
        n = k + 1
        while n < len(rows) and rows[n][1] == rows[k][1]:
            n += 1
        t = "\n".join(x for x, _i in rows[k:n])
        out.append(f"<i>{t}</i>" if rows[k][1] and tags else t)
        k = n
    return ("{\\an8}" if top and tags else "") + "\n".join(out)


def slant(row):
    """Does the line lean to the right? The strokes of leaning letters stand upright only when the line is pushed back."""
    h, w = row.shape
    x = np.arange(w)[None, :] + 16
    y = (L.BASE - np.arange(h))[:, None]
    some = []
    for s in (0.0, 0.14, 0.18, 0.22, 0.26):
        col = np.bincount((x - np.round(y * s).astype(int)).ravel().clip(0, w + 31), weights=row.ravel(), minlength=w + 32)
        some.append(float((np.diff(col) ** 2).sum()))
    return max(some[1:]) / max(some[0], 1e-6)


def missed(row, cols):
    """Pieces of ink (separate columns of it) no letter was found in."""
    n = 0
    for k, (a, b) in enumerate(L.runs((row > 0.5).any(axis=0))):
        if b - a >= 3 and row[:, a:b].sum() >= 6 and not any((a - 4 <= c or k == 0) and c <= b + 3 for c in cols):      # the first letter is seen at once
            n += 1
    return n


def net():
    global _net
    if _net is None:
        _net = Net()
    return _net


def size(path):
    """Height of the small letters in the pictures of a file (rows), None = no pictures in it."""
    rows = []
    for n, c in enumerate(pics.captions(path)):
        for _x, _y, pic, colours in c.parts:
            i = L.ink(pic, colours)
            rows += [i[a:b].sum(axis=1) for a, b in L.rough(i)]
        if n >= LOOK:
            break
    return L.size_of(rows) if rows else None


def read(path, lang="", network=None, tick=None, check=None):
    """Text of a .sup or .idx file. tick(share 0 … 1), check() may raise Cancelled."""
    network = network or net()
    out = Text(small=size(path))
    if not out.small:
        return out
    likely = words.weights(network.alphabet, lang)
    rows, where, shown, got = [], [], [], []

    def some(all_of_them=False):
        while len(rows) - len(got) >= (1 if all_of_them else CHUNK):
            part = [r.astype(np.float32) / 255 for r in rows[len(got):len(got) + CHUNK]]
            for r, (text, sure, cols) in zip(part, network.read(part, check, likely)):
                got.append((text, sure, slant(r) > LEANS, missed(r, cols)))

    for c in pics.captions(path):
        if check:
            check()
        out.captions += 1
        for x, y, pic, colours in c.parts:
            for row in L.split(L.ink(pic, colours), out.small):
                rows.append((L.normal(row, out.small) * 255 + 0.5).astype(np.uint8))
                where.append((len(shown), (y + row.top + row.base - out.small / 2) / max(1, c.screen[1]), x + row.left))
        shown.append(c)
        some()
        if tick and out.captions % 50 == 0:
            tick(out.captions)
    some(True)
    film = words.Film([(t, s) for t, s, _i, _m in got])
    found = [[] for _ in shown]
    for (n, at, left), (text, sure, italic, miss), pic in zip(where, got, rows):
        text, sure = words.hooks(*film.help(text, sure), lang)
        text = words.polish(text, lang)
        if text or miss:
            found[n].append(Line(text, sure, at, left, italic, pic, miss))
    for c, some_lines in zip(shown, found):
        for top in (True, False):
            part = [x for x in some_lines if (x.at < TOP) == top]
            if part:                                      # also when only ink without a letter is in it: a person is shown its picture
                out.cues.append(Cue(c.start, c.end, part, top, c.forced, c.number))
    out.cues = merged(out.cues)
    every = [s for c in out.cues for x in c.lines for s in x.sure]
    out.sure = round(sum(s >= words.SURE for s in every) / len(every), 4) if every else 0.0
    return out


def merged(cues):
    """A caption that was sent in several pieces (the same text right after itself) becomes one."""
    out = []
    for c in cues:
        last = next((o for o in reversed(out[-2:]) if o.top == c.top), None)
        if last and -0.001 <= c.start - last.end < GAP and last.text() == c.text() != "":
            last.end = c.end
        else:
            out.append(c)
    return out


def strip(path, numbers):
    """{number of a caption: its picture as a PNG}, letters dark on a light ground."""
    out = {}
    for c in pics.captions(path, set(numbers)):
        rows = []
        for _x, _y, pic, colours in c.parts:
            i = L.ink(pic, colours)
            used = np.nonzero((i > L.SEEN).any(axis=1))[0], np.nonzero((i > L.SEEN).any(axis=0))[0]
            if len(used[0]):
                rows.append(i[max(0, used[0][0] - 4):used[0][-1] + 5, max(0, used[1][0] - 6):used[1][-1] + 7])
        if rows:
            wide = max(r.shape[1] for r in rows)
            page = np.zeros((sum(r.shape[0] + 6 for r in rows) - 6, wide), np.float32)
            y = 0
            for r in rows:
                page[y:y + r.shape[0], :r.shape[1]] = r
                y += r.shape[0] + 6
            out[c.number] = pics.png(np.round(255 - page * 255).astype(np.uint8))
    return out
