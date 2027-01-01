"""What a name of a file says about the film in it: titles, year, episode, languages (0.36.0-dev.5, alpha).

Names come from everywhere: "Film (1999)/Some.Movie.1999.1080p.BluRay.x264-GROUP.mkv", "some movie cz dabing tvrip.avi",
"01 - Pilot.mkv". The folder often has the title in one language and the file in another, so all titles are kept and any of them may fit.
"""
import math
import os
import re
import unicodedata
from dataclasses import dataclass, field

from .plan import episode_key

# a title ends where one of these begins
TAGS = re.compile(r"(?ix)^(?: \d{3,4}[pi] | [48]k | uhd | fhd | hd | sd | hdr(?:10)?\+? | hlg | dv | dovi | sdr | (?:8|10|12)bits? | hi10p? | blu-?ray | b[dr]-?rip | bdremux | remux | web | web-?(?:dl|rip) | hdtv | (?:hd|pd|dv|sat|ds|)tv-?rip"
                  r"| dvd | dvd-?(?:rip|scr|5|9|r) | vhs-?rip | tv-?rip | cam | hdrip | ts | tc | [xh]\.?26[45] | hevc | avc | av1 | xvid | divx | vp9 | mpeg-?[24] | aac\d? | ac-?3 | e-?ac-?3 | ddp?\d?(?:\.\d)? | dts(?:-?(?:hd|x|es|ma))? | truehd | atmos"
                  r"| flac | mp3 | opus | lpcm | [1257]\.[01] | [1257]ch | multi(?:lang)? | dual | proper | repack | internal | readnfo | custom | hybrid | open-?matte | amzn | nf | dsnp | hmax | atvp | pcok | criterion | imax )$")
LANGS = {"cz": "cze", "cze": "cze", "ces": "cze", "czech": "cze", "cesky": "cze", "cestina": "cze", "czdab": "cze", "czdabing": "cze", "sk": "slo", "slo": "slo", "slk": "slo", "slovak": "slo", "slovensky": "slo", "skdab": "slo",
         "en": "eng", "eng": "eng", "english": "eng", "de": "ger", "ger": "ger", "german": "ger", "pl": "pol", "pol": "pol", "fr": "fre", "fre": "fre", "french": "fre", "hun": "hun", "hu": "hun", "it": "ita", "ita": "ita", "es": "spa", "spa": "spa"}
DUB = {"dab", "dabing", "dabovane", "dub", "dubbed", "dubbing", "czdab", "czdabing", "skdab"}
EDITIONS = {"extended", "uncut", "unrated", "remastered", "directors", "director", "theatrical", "special", "ultimate", "final", "anniversary", "edition", "cut", "rezisersky", "rezijni", "prodlouzeny", "prodlouzena", "verze", "sestrih"}
IDLE = {"the", "a", "an", "of", "and", "in", "on", "to", "der", "die", "das", "und", "le", "la", "les", "et", "el", "il", "i", "ve", "na", "z", "ze", "v", "s", "se"}
ROMAN = {"ii": "2", "iii": "3", "iv": "4", "vi": "6", "vii": "7", "viii": "8", "ix": "9"}
PLAIN_FOLDERS = re.compile(r"(?i)^(?:season|series|serie|série|řada|rada|staffel|disc|disk|cd|dvd|s)\s*\d+$|^(?:movies?|films?|filmy|serials?|serialy|seriály|downloads?|stazene|stažené|complete|video|media|tv|subs?|titulky|extras?|bonus\w*)$")


@dataclass
class Name:
    titles: list = field(default_factory=list)          # [frozenset of words]
    year: int = None
    episode: tuple = None                                # (season, episode)
    langs: set = field(default_factory=set)              # languages the name speaks of
    dub: bool = False                                    # … and a dub
    ids: set = field(default_factory=set)                # tt0123456, tmdb-123


def plain(s):
    return "".join(c for c in unicodedata.normalize("NFKD", s.lower()) if not unicodedata.combining(c))


def _words(s):
    w = [ROMAN.get(x, x) for x in re.findall(r"[a-z0-9]+", plain(s).replace("'", "").replace("’", ""))]
    return frozenset(x for x in w if x not in IDLE and x not in EDITIONS) or frozenset(w)


def _read(text, out, episode=None):
    """Titles and facts of one name (of a file or a folder)."""
    for m in re.finditer(r"(?i)\b(tt\d{7,8})\b|\btmdb(?:id)?[-= ]?(\d{2,8})\b", text):
        out.ids.add(m[1].lower() if m[1] else "tmdb-" + m[2])
    s = re.sub(r"[\[{][^\]}]*[\]}]", " ", text)
    s = re.sub(r"(?i)\btt\d{7,8}\b", " ", s)
    s = re.sub(r"[._]+", " ", s) if " " not in s.strip() or s.count(".") + s.count("_") > 3 else s
    m = re.search(r"(?i)(?<![a-z0-9])(?:s\d{1,2}\s*[._\-x]?\s*e\d{1,3}|\d{1,2}x\d{1,3}(?!\d))", s)
    if m:
        s = s[:m.start()]
    tokens = re.findall(r"\S+", s)
    end, year = len(tokens), None
    for n, t in enumerate(tokens):
        bare = t.strip("()-–,")
        y = re.fullmatch(r"(19[1-9]\d|20[0-4]\d)", bare)
        # a number at the beginning may be the title itself ("1917", "2012"), the last year counts
        if y and (n or "(" in t) and (year is None or "(" in t or n < end):
            year, end = int(y[1]), n
        elif TAGS.match(bare) or TAGS.match(re.sub(r"-[^-]+$", "", bare)):
            end = min(end, n)
            break
    for t in tokens:
        w = plain(t.strip("()-–,"))
        if w in LANGS and tokens.index(t) >= end - 2:
            out.langs.add(LANGS[w])
        out.dub |= w in DUB and tokens.index(t) >= 1
    while end > 1 and plain(tokens[end - 1].strip("()-–,")) in {*LANGS, *DUB}:
        end -= 1
    if year is None:                                     # "Film CZ dabing TVRip 1999": behind the tags
        later = {int(t.strip("()-–,")) for t in tokens[end:] if re.fullmatch(r"(19[1-9]\d|20[0-4]\d)", t.strip("()-–,"))}
        year = later.pop() if len(later) == 1 else None
    title = " ".join(tokens[:end])
    out.year = out.year or year
    for part in {title, *re.split(r"(?i)\s+(?:aka|a\.k\.a\.)\s+|\s*/\s*|\s+[-–]\s+|\s*\(|\)", title)}:
        w = _words(part)
        if w and not (len(w) == 1 and len(next(iter(w))) < 2) and w not in out.titles:
            out.titles.append(w)


def read(path):
    """Name of the film in a file: from the name of the file and of the folders above it that are not only a shelf."""
    out = Name(episode=episode_key(path))
    _read(os.path.splitext(os.path.basename(path))[0], out)
    d = os.path.dirname(path)
    for _ in range(3):
        b = os.path.basename(d)
        if not b:
            break
        if not PLAIN_FOLDERS.match(b.strip()):
            _read(b, out)
            break
        d = os.path.dirname(d)
    return out


def weights(names):
    """How much a word says: the rarer among all the names, the more."""
    count, n = {}, max(1, len(names))
    for x in names:
        for w in set().union(*x.titles) if x.titles else ():
            count[w] = count.get(w, 0) + 1
    return {w: math.log(1 + n / c) for w, c in count.items()}


def likeness(a, b, weight=None):
    """0 … 1: how much the titles of two names are alike (the best pair of them)."""
    weight = weight or {}
    best = 0.0
    for x in a.titles:
        for y in b.titles:
            both = sum(weight.get(w, 1.0) for w in x & y)
            if both:
                best = max(best, both / sum(weight.get(w, 1.0) for w in x | y))
    return best
