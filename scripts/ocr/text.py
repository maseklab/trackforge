"""Made-up lines of subtitles for teaching the recogniser: words of a language about as often as people say them in films, with the punctuation
subtitles have. The words come from lists "word count" (see README.md)."""
import os

import numpy as np

LANGS = {"cs": 22, "sk": 12, "en": 22, "pl": 6, "de": 7, "hu": 4, "fr": 5, "es": 5, "it": 4, "pt": 3, "ro": 1, "hr": 1.5, "sl": 1, "sv": 1, "da": 1, "no": 1, "fi": 1, "nl": 1, "tr": 1, "et": .7, "lv": .7, "lt": .7}
LOWER = "abcdefghijklmnopqrstuvwxyzßàáâãäåæçèéêëìíîïðñòóôõöøùúûüýþăąāćčďđēėęěğģīįıķĺľłļńňņőōœŕřśšşșťţțūůűųźžż"
UPPER = "ABCDEFGHIJKLMNOPQRSTUVWXYZÀÁÂÃÄÅÆÇÈÉÊËÌÍÎÏÐÑÒÓÔÕÖØÙÚÛÜÝÞĂĄĀĆČĎĐĒĖĘĚĞĢĪĮİĶĹĽŁĻŃŇŅŐŌŒŔŘŚŠŞȘŤŢȚŪŮŰŲŹŽŻ"
REST = " 0123456789.,!?:;-–'\"„…()[]/&%#*+=$€£@♪♫¿¡«»°§~<>_|"
ALPHABET = "".join(dict.fromkeys(REST + LOWER + UPPER)).replace("…", "").replace("|", "")       # an ellipsis is written as three dots
SAME = {"’": "'", "‘": "'", "`": "'", "´": "'", "“": '"', "”": '"', "‟": '"', "—": "–", "…": "...", "‚": ",", "ţ": "ț", "ş": "ş", "Ţ": "Ț", "\u00a0": " ", "♬": "♫", "♩": "♪"}


class Words:
    def __init__(self, folder, langs=LANGS):
        self.w, self.p, self.rare = {}, {}, {}
        for l in langs:
            words, n = [], []
            with open(os.path.join(folder, l + ".txt"), encoding="utf-8") as fh:
                for line in fh:
                    w, k = line.rstrip("\n").rsplit(" ", 1)
                    if w and all(c in LOWER or c in "'-0123456789." for c in w) and len(w) < 22:
                        words.append(w)
                        n.append(float(k))
            n = np.array(n) ** 0.62
            n /= n.sum()
            often = {}
            for w, k in zip(words, n):
                for c in set(w):
                    often[c] = often.get(c, 0.0) + k
            self.w[l], self.p[l], self.rare[l] = words, np.cumsum(n), np.array([min(often[c] for c in w) for w in words])
        self.langs, k = list(langs), np.array(list(langs.values()), float)
        self.k = np.cumsum(k / k.sum())

    def word(self, r, l):
        k = min(len(self.w[l]) - 1, int(np.searchsorted(self.p[l], r.random())))
        if r.random() < 0.42:                                # seldom letters more often than people say them
            n = min(len(self.w[l]) - 1, int(np.searchsorted(self.p[l], r.random())))
            k = min(k, n, key=lambda i: self.rare[l][i])
        return self.w[l][k]


# lists of words have "it" and "'s" apart; most of them belong together like this
ENGLISH = {"'s": "it it it that that he she what what there who let here where how everything one name", "'m": "i", "'re": "you you we they what", "'ll": "i i you we he she it they that there", "'ve": "i you we they should could would",
           "'d": "i you he she we they", "'t": "don don don can didn isn won doesn wasn couldn ain haven wouldn aren shouldn weren hasn hadn"}


def joined(r, w):
    """An English "'s" with a word it follows."""
    some = ENGLISH[w].split()
    a = some[int(r.integers(0, len(some)))]
    return ("I" if a == "i" else a) + w


def elided(r, words, l):
    """A French or Italian "l'" with the word it belongs to."""
    some = [w for w in words.w[l][:3000] if w.endswith("'") and len(w) > 1]
    a = some[min(len(some) - 1, int(r.exponential(5)))]
    for _ in range(12):
        b = words.word(r, l)
        if b[0] in "aeiouhàâéèêîôûœ" and "'" not in b:
            return a + b
    return a + "a"


LOW_QUOTES = ("cs", "sk", "de", "hr", "sl", "hu", "pl", "ro", "et", "lt", "lv")


def quotes(r, l):
    """Quotation marks as they are used in a language."""
    q = r.random()
    if l in LOW_QUOTES:
        return ("„", "“") if q < 0.45 else ("„", "”") if q < 0.65 else ('"', '"') if q < 0.9 else ("»", "«")
    return ("“", "”") if q < 0.4 else ('"', '"') if q < 0.75 else ("«", "»") if l in ("fr", "it", "es", "pt", "no", "tr") else ("‘", "’") if q < 0.85 else ("”", "”")


def up(w, l):
    if l == "tr":
        w = w.replace("i", "İ").replace("ı", "I")
    return w.upper()


def cap(w, l):
    return up(w[0], l) + w[1:] if w else w


def number(r):
    k = r.integers(0, 9)
    a = int(10 ** r.uniform(0, 4.3))
    return [str(a), str(r.integers(1900, 2030)), f"{r.integers(0, 24)}:{r.integers(0, 60):02d}", f"{a} %", f"{a}%", f"${a}", f"{a}.", f"{a // 1000 + 1} {a % 1000:03d}", f"{r.integers(1, 99)},{r.integers(0, 99)}"][k]


def line(words, r, most=34, lang=None):
    """(text as it is drawn, text as it should be read)"""
    l = lang or words.langs[int(np.searchsorted(words.k, r.random()))]
    kind = r.random()
    if kind < 0.05:                                          # letters without a sense, so that it reads and does not guess
        pool = "".join(c for c in ALPHABET if c not in "♪♫_~<>|=")
        n = int(r.integers(2, max(3, most // 2)))
        t = "".join(pool[int(i)] for i in r.integers(0, len(pool), n)).strip()
        return finish(t or "a", r)
    want, out, start = int(r.integers(1, most + 1)), "", r.random() < 0.6
    tail = end = ""
    head = ""
    d = r.random()
    if d < 0.16:
        head, start = r.choice(["-", "- ", "– ", "—", "-", "- "]), True
    elif d < 0.19:
        head = "..."
    elif d < 0.22:
        head, start = up(words.word(r, l), l) + ": ", True
    elif d < 0.25:
        head = r.choice(["♪ ", "♫ ", "# ", "* "])
    elif d < 0.255:
        head = r.choice(["¿", "¡"])
    elif d < 0.285:
        head, tail = quotes(r, l)
        start = r.random() < 0.8
    caps, left = r.random() < 0.07, 0
    while len(out) + len(head) < want:
        q = r.random()
        w = number(r) if q < 0.03 else words.word(r, l)
        if l == "en" and (r.random() < 0.06 or w in ENGLISH and r.random() < 0.8):
            w = joined(r, w if w in ENGLISH else list(ENGLISH)[int(r.integers(0, len(ENGLISH)))])
        elif l in ("fr", "it") and r.random() < 0.07:
            w = elided(r, words, l)
        elif w.startswith("'") and out:                       # "Molly" + "'s"
            out = out.rstrip(".,!?:;…") + w
            continue
        if l == "en" and (w == "i" or w.startswith("i'")):
            w = "I" + w[1:]
        if caps:
            w = up(w, l)
        elif start or r.random() < (0.3 if l == "de" else 0.07):
            w = cap(w, l)
        start = False
        if r.random() < 0.015:
            w = w + "-" + words.word(r, l)
        if len(out) + len(head) + len(w) > most and out:
            break
        if left == 0 and r.random() < 0.012:                 # "a word" or two of something else
            begin, end = quotes(r, l)
            w, left = begin + w, int(r.integers(1, 4))
        out += (" " if out and not (out[-1] == "'" and l in ("fr", "it")) else "") + w       # French "l'" + "homme"
        if left:
            left -= 1
            if left == 0:
                out += end
        q = r.random()
        if q < 0.09:
            out += ","
        elif q < 0.15:
            out, start = out + r.choice([".", ".", "!", "?", "...", "…"]), True
        elif q < 0.158:
            out += r.choice([":", ";", " –", " -"])
    q = r.random()
    if not out[-1:] in ".!?,;:…":
        out += "." if q < 0.3 else "," if q < 0.4 else "?" if q < 0.5 else "!" if q < 0.58 else "..." if q < 0.63 else "…" if q < 0.65 else "?!" if q < 0.655 else ""
    if left:
        out += end
    if d >= 0.255 and d < 0.285 and r.random() < 0.7:
        out += tail
    elif d >= 0.22 and d < 0.25 and r.random() < 0.8:
        out += " " + head.strip()
    elif r.random() < 0.05:
        a, b = ("(", ")") if r.random() < 0.6 else ("[", "]")
        out = a + out.rstrip(".,") + b
    return finish(head + out, r)


def finish(t, r):
    t = " ".join(t.split())
    if r.random() < 0.5:
        t = t.replace("'", "’")
    seen = "".join(SAME.get(c, c) for c in t)
    return t, "".join(c for c in seen if c in ALPHABET)
