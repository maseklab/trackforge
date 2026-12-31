"""What changes every second and never goes to the disk: revisions the pages watch and the progress of running jobs."""
import threading

_lock = threading.Lock()
_revs = {"queue": 1, "library": 1, "done": 1, "settings": 1, "dubs": 1}
jobs = {}                         # job id → what proc.Proc says about it
work = {}                         # the same for films that are being measured: dub id → …


def bump(*names):
    with _lock:
        for n in names:
            _revs[n] += 1


def revs():
    with _lock:
        return dict(_revs)
