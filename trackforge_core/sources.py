"""Where a dub for a film may be (0.36.0-dev.5, alpha): compares films that want one with files that have one – by names, years, episodes
and lengths, without opening them. What the names do not settle is left to the ears (alike.py).
"""
from dataclasses import dataclass, field

from . import names
from .align.mapping import SPEEDS

LIKELY, MAYBE = "likely", "maybe"
SAME, NEAR, EPISODE = 0.012, 0.06, 0.20      # how far the lengths may be from each other
TITLE, HINT = 0.6, 0.34                      # likeness of the titles that says it is the film; … that it could be
MOST = 6                                     # files for one film that are only a guess


@dataclass
class File:
    path: str
    seconds: float = 0.0
    fps: float = None
    langs: tuple = ()                        # languages of its audio tracks
    name: names.Name = None

    def __post_init__(self):
        self.name = self.name or names.read(self.path)


@dataclass
class Hint:
    film: str
    file: str
    level: str                               # likely | maybe (only a guess: its sound has to be compared)
    title: float = 0.0                       # 0 … 1
    year: bool = None                        # the same year (± 1), None = one of the names does not say it
    length: float = None                     # how far the lengths are from each other at the right speed, None = not known
    tempo: float = 1.0
    episode: bool = False                    # the same episode
    score: float = field(default=0.0)


def speed_between(film, file):
    """(how far the lengths are from each other, speed) at the speed that explains them best; frame rates decide when both are known."""
    if not film.seconds or not file.seconds:
        return None, 1.0
    some = SPEEDS
    if film.fps and file.fps:
        near = min(SPEEDS, key=lambda s: abs(s - film.fps / file.fps))
        some = (1.0, near) if abs(near - film.fps / file.fps) < 0.002 else SPEEDS
    return min((abs(file.seconds / s / film.seconds - 1), s) for s in some)


def compare(film, file, weight):
    """Hint for one pair, None = certainly another film."""
    a, b = film.name, file.name
    far, tempo = speed_between(film, file)
    title = 1.0 if a.ids & b.ids else names.likeness(a, b, weight)
    year = None if a.year is None or b.year is None else abs(a.year - b.year) <= 1
    h = Hint(film.path, file.path, LIKELY, round(title, 2), year, None if far is None else round(far, 4), tempo)
    close = 0.0 if far is None else max(0.0, 1 - far / NEAR)
    if a.episode or b.episode:
        if a.episode != b.episode or title < 0.5 or far is not None and far > EPISODE:
            return None
        h.episode, h.score = True, round(title + 1 + close, 2)
        return h
    h.score = round(2 * title + (0.5 if year else 0.0 if year is None else -1.0) + close, 2)
    if a.ids & b.ids:
        return h
    if title >= TITLE and year is not False and (far is None or far <= NEAR):
        return h
    h.level = MAYBE
    if title >= TITLE and (year is not False or far is not None and far <= SAME):
        return h                                             # another cut, or a wrong year
    if far is not None and far <= SAME and (year or title >= HINT and year is None):
        return h                                             # the same length and year, the title may be in another language
    return None


def suggest(films, files, langs=(), check=None):
    """[Hint] for films without a dub, the best first. langs: languages that are looked for; a file that says it has none of them is left out."""
    want = set(langs)
    files = [f for f in files if not want or want & set(f.langs) or not f.langs or "und" in f.langs or want & f.name.langs or f.name.dub]
    weight = names.weights([x.name for x in [*films, *files]])
    by_word, by_year, by_id = {}, {}, {}
    for n, f in enumerate(files):
        for w in set().union(*f.name.titles) if f.name.titles else ():
            by_word.setdefault(w, []).append(n)
        by_year.setdefault(f.name.year, []).append(n)
        for i in f.name.ids:
            by_id.setdefault(i, []).append(n)
    out = []
    for film in films:
        if check:
            check()
        words = sorted(set().union(*film.name.titles) if film.name.titles else (), key=lambda w: -weight.get(w, 0))
        some = {n for w in words[:6] for n in by_word.get(w, ())} | {n for i in film.name.ids for n in by_id.get(i, ())}
        if film.name.year and not film.name.episode:
            some |= {n for y in (film.name.year - 1, film.name.year, film.name.year + 1) for n in by_year.get(y, ())}
        mine = [h for h in (compare(film, files[n], weight) for n in some if files[n].path != film.path) if h]
        mine.sort(key=lambda h: (h.level != LIKELY, -h.score, h.file))
        sure = [h for h in mine if h.level == LIKELY]
        out += sure or mine[:MOST]
    # a file that certainly belongs to one film is no guess for another one
    taken = {h.file for h in out if h.level == LIKELY}
    return [h for h in out if h.level == LIKELY or h.file not in taken]
