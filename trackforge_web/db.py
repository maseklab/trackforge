"""SQLite database: films of the library, jobs, settings. One process writes, one write at a time."""
import contextvars
import os
import re
import sqlite3
import threading
import time
from contextlib import contextmanager

from sqlalchemy import JSON, BigInteger, Boolean, Column, Float, Index, Integer, String, create_engine, event
from sqlalchemy.orm import declarative_base, sessionmaker

from . import config

Base = declarative_base()
who = contextvars.ContextVar("who", default="")       # the key of the program that is being served (agent.py), "" = a person: kept with what it has set


class Setting(Base):
    __tablename__ = "settings"
    key = Column(String, primary_key=True)
    value = Column(JSON)


class Film(Base):
    """One film of the library and what the last check found in it."""
    __tablename__ = "films"
    __table_args__ = {"sqlite_autoincrement": True}
    id = Column(Integer, primary_key=True)
    path = Column(String, unique=True, nullable=False)
    folder = Column(String, index=True)           # connected folder it lies in
    name = Column(String, index=True)
    size = Column(BigInteger, default=0)
    mtime_ns = Column(BigInteger, default=0)
    links = Column(Integer, default=1)            # more than 1 = the same file has another name elsewhere (hard link)
    duration = Column(Float, default=0.0)
    checked_at = Column(Float, default=0.0)
    rev = Column(Integer, default=0)              # what the check looked for (library.CHECK_REV)
    state = Column(String, index=True, default="ok")   # fix | check | kept | ok | error
    # findings, each "" | todo | check (a person has to look first) | kept: a dub that is off its place, a sound that begins late, a DTS core
    # stored twice, a language without AC-3, commentary / audio description, subtitles, pictures of subtitles without a text, junk in the
    # header, order and names of the tracks
    sync = Column(String, default="")
    gap = Column(String, default="")
    dts = Column(String, default="")
    ac3 = Column(String, default="")
    roles = Column(String, default="")
    subs = Column(String, default="")
    text = Column(String, default="")             # picture subtitles of a language that has none as text
    clean = Column(String, default="")
    style = Column(String, default="")
    look = Column(JSON, default=dict)             # trackforge_core.look.look
    heard = Column(JSON, default=dict)            # what listening to the tracks said (library.hear)
    dub = Column(String, index=True, default="")  # the check of its dub: "" (has none) | wait | fits | off | unknown
    dubs = Column(JSON, default=dict)             # what it measured (library.measure_dub)
    texts = Column(JSON, default=dict)            # what was read in its picture subtitles (reading.py)
    facts = Column(String, default="")            # what was seen in it, as words with spaces around them, whatever Settings say (library.facts_of)
    tried = Column(JSON, default=list)            # facts a tool could do nothing about in this very file
    whole = Column(String, index=True, default="")   # is the file whole: "" (not checked) | ok | warn | bad
    health = Column(JSON, default=dict)           # trackforge_core.health, and when
    quick = Column(Boolean, default=False)        # Windows application: chosen somewhere on the computer for quick work, not a part of the library
    gaps = Column(JSON, default=list)
    lost = Column(JSON, default=list)
    pairs = Column(JSON, default=list)
    proposals = Column(JSON, default=list)        # shifted cores waiting for a confirmation
    worst_ms = Column(Integer, default=0)
    saving = Column(BigInteger, default=0)
    reason = Column(String, default="")           # why a finding was kept
    error = Column(String, default="")
    fixed_at = Column(Float, default=0.0)
    fixed_out = Column(String, default="")        # the repaired film next to this one ("" = this film was replaced)


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = {"sqlite_autoincrement": True}    # a number is never used again, the log speaks of jobs by it
    id = Column(Integer, primary_key=True)
    film_id = Column(Integer, index=True)
    kind = Column(String, default="fix")          # fix (a film of the library) | dub (two films put together)
    dub_id = Column(Integer, index=True, default=0)
    path = Column(String, nullable=False)
    folder = Column(String, default="")
    name = Column(String, default="")
    status = Column(String, index=True, default="WAITING")   # WAITING RUNNING PAUSED CANCELLED ERROR COMPLETED
    pos = Column(Float, index=True, default=0.0)             # order in the queue
    fixes = Column(JSON, default=list)            # settings.KINDS, or ["dub"]
    drop = Column(JSON)                           # audio tracks to remove (FFprobe indexes), None = those that were found
    opts = Column(JSON, default=dict)             # a job of the page Tools: {"tool", and its choices} (bench.py)
    in_place = Column(Boolean, default=False)
    accept = Column(JSON, default=list)           # confirmed proposals of shifted cores
    findings = Column(JSON, default=dict)         # what was found, for the card of the job
    attempts = Column(Integer, default=0)
    info = Column(String, default="")             # why it came back into the queue: interrupted | stopped
    created = Column(Float, default=0.0)
    started = Column(Float, default=0.0)
    finished = Column(Float, default=0.0)
    seconds = Column(Float, default=0.0)
    outcome = Column(String, default="")          # fixed | waiting | nothing | kept
    reason = Column(String, default="")
    detail = Column(String, default="")
    result = Column(JSON, default=dict)
    out_path = Column(String, default="")
    size_before = Column(BigInteger, default=0)
    size_after = Column(BigInteger, default=0)
    parts = Column(JSON, default=list)            # unfinished files of this job, removed after a failure
    placing = Column(JSON, default=dict)          # the last step has begun: {part, out, size}
    by = Column(String, default=lambda: who.get())          # the program that has set it


class Dub(Base):
    """A film that gets a dub, subtitles or other tracks: the two films, the plan of the result, how they fit together."""
    __tablename__ = "dubs"
    __table_args__ = {"sqlite_autoincrement": True}
    id = Column(Integer, primary_key=True)
    group_id = Column(Integer, index=True, default=0)        # series it belongs to, 0 = a film
    pos = Column(Float, default=0.0)
    good = Column(String, nullable=False)
    dub = Column(String, default="")                         # "" = no second film
    name = Column(String, default="")
    want = Column(String, index=True, default="read")        # what is to be done now: read | measure | listen | verify | ""
    error = Column(String, default="")                       # why the last of them failed
    info = Column(JSON, default=dict)                        # trackforge_core.dub.Pair
    plan = Column(JSON, default=list)                        # trackforge_core.plan entries
    sync = Column(JSON)                                      # trackforge_core.dub.measure / manual
    found = Column(JSON, default=dict)                       # what the analysis of the tracks said
    opts = Column(JSON, default=dict)
    decided = Column(Boolean, default=False)                 # the user confirmed a result that is not verified
    edited = Column(Boolean, default=False)                  # the user changed the plan himself
    job_id = Column(Integer, default=0)
    out_path = Column(String, default="")
    done_at = Column(Float, default=0.0)
    created = Column(Float, default=0.0)
    by = Column(String, default=lambda: who.get())                     # the program that has added it


class DubGroup(Base):
    """A series: its episodes are set together."""
    __tablename__ = "dub_groups"
    __table_args__ = {"sqlite_autoincrement": True}
    id = Column(Integer, primary_key=True)
    name = Column(String, default="")
    sample = Column(JSON)                                    # plan.sample_of the episode the user set
    opts = Column(JSON, default=dict)
    spare = Column(JSON, default=list)                       # files with a dub nobody asked for
    want = Column(String, default="")                        # pair = its films and files are to find each other by sound
    error = Column(String, default="")                       # what became of it when nothing was found
    created = Column(Float, default=0.0)


class Source(Base):
    """A film in the folders a dub may come from: only what its header says, so that it has not to be opened again."""
    __tablename__ = "sources"
    id = Column(Integer, primary_key=True)
    path = Column(String, unique=True, nullable=False)
    folder = Column(String, index=True)
    size = Column(BigInteger, default=0)
    mtime_ns = Column(BigInteger, default=0)
    duration = Column(Float, default=0.0)
    fps = Column(Float, default=0.0)
    langs = Column(JSON, default=list)                       # languages of its audio tracks
    error = Column(String, default="")


class Hint(Base):
    """A file that may have the dub of a film (trackforge_core.sources). Made anew by every search."""
    __tablename__ = "hints"
    __table_args__ = {"sqlite_autoincrement": True}
    id = Column(Integer, primary_key=True)
    film = Column(String, index=True, nullable=False)
    file = Column(String, nullable=False)
    level = Column(String, default="maybe")                  # likely (by its name) | heard (its sound was compared) | maybe (only a guess)
    facts = Column(JSON, default=dict)                       # title, year, length, tempo, episode
    score = Column(Float, default=0.0)
    state = Column(String, default="")                       # "" | added


Index("ix_jobs_status_pos", Job.status, Job.pos)

ACTIVE = ("WAITING", "PAUSED", "RUNNING")

BACKUPS = 3                                                   # copies of the database that stay

_engine = None
_Session = None
write_lock = threading.RLock()


def init(path=None):
    global _engine, _Session
    path = path or os.path.join(config.DATA, "trackforge.db")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    _engine = create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False, "timeout": 30}, pool_size=20, max_overflow=20)

    @event.listens_for(_engine, "connect")
    def _pragmas(con, _rec):
        cur = con.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.close()
    Base.metadata.create_all(_engine)
    _add_columns()
    _Session = sessionmaker(bind=_engine, expire_on_commit=False)


def _add_columns():
    """A newer version may know more columns than the database on the disk."""
    name = _engine.dialect.identifier_preparer.quote_identifier       # "drop" and "plan" are also words of SQL
    with _engine.begin() as con:
        for table in Base.metadata.sorted_tables:
            have = {r[1] for r in con.exec_driver_sql(f"PRAGMA table_info({name(table.name)})")}
            for c in table.columns:
                if c.name not in have:
                    con.exec_driver_sql(f"ALTER TABLE {name(table.name)} ADD COLUMN {name(c.name)} {c.type.compile(_engine.dialect)}")
            for i in table.indexes:
                i.create(con, checkfirst=True)


@contextmanager
def read():
    s = _Session()
    try:
        yield s
    finally:
        s.close()


@contextmanager
def write():
    """One write at a time; nothing slow (a film, a network drive) belongs inside."""
    with write_lock:
        s = _Session()
        try:
            yield s
            s.commit()
        except BaseException:
            s.rollback()
            raise
        finally:
            s.close()


def backup():
    """A copy of the database before another version of the program opens it; the last three stay."""
    src = os.path.join(config.DATA, "trackforge.db")
    d = os.path.join(config.DATA, "backup")
    if not os.path.exists(src):
        return ""
    os.makedirs(d, exist_ok=True)
    out = os.path.join(d, f"trackforge-{config.VERSION}-{time.strftime('%Y%m%d-%H%M%S')}.db")
    a, b = sqlite3.connect(src, timeout=30), sqlite3.connect(out + ".tmp")
    try:
        a.backup(b)
    finally:
        b.close()
        a.close()
    os.replace(out + ".tmp", out)
    mine = sorted((e for e in os.scandir(d) if re.fullmatch(r"trackforge-.+-\d{8}-\d{6}\.db", e.name)), key=lambda e: e.stat().st_mtime)
    for e in mine[:-BACKUPS]:
        os.remove(e.path)
    return out


def close():
    if _engine is not None:
        _engine.dispose()
