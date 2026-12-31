"""SQLite database: films of the library, jobs, settings. One process writes, one write at a time."""
import os
import threading
from contextlib import contextmanager

from sqlalchemy import JSON, BigInteger, Boolean, Column, Float, Index, Integer, String, create_engine, event
from sqlalchemy.orm import declarative_base, sessionmaker

from . import config

Base = declarative_base()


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
    gap = Column(String, default="")              # "" | todo | kept
    dts = Column(String, default="")              # "" | todo | check | kept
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
    path = Column(String, nullable=False)
    folder = Column(String, default="")
    name = Column(String, default="")
    status = Column(String, index=True, default="WAITING")   # WAITING RUNNING PAUSED CANCELLED ERROR COMPLETED
    pos = Column(Float, index=True, default=0.0)             # order in the queue
    fixes = Column(JSON, default=list)            # dts, gap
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


Index("ix_jobs_status_pos", Job.status, Job.pos)

ACTIVE = ("WAITING", "PAUSED", "RUNNING")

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
    with _engine.begin() as con:
        for table in Base.metadata.sorted_tables:
            have = {r[1] for r in con.exec_driver_sql(f"PRAGMA table_info({table.name})")}
            for c in table.columns:
                if c.name not in have:
                    con.exec_driver_sql(f"ALTER TABLE {table.name} ADD COLUMN {c.name} {c.type.compile(_engine.dialect)}")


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


def close():
    if _engine is not None:
        _engine.dispose()
