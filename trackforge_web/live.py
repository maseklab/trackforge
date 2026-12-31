"""What changes every second and never goes to the disk: revisions the pages watch and the progress of running jobs."""
import threading

_lock = threading.Lock()
_revs = {"queue": 1, "library": 1, "done": 1, "settings": 1}
jobs = {}                         # job id → {"progress", "step", "at", "paused"}


def bump(*names):
    with _lock:
        for n in names:
            _revs[n] += 1


def revs():
    with _lock:
        return dict(_revs)
