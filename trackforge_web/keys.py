"""Keys for programs: another application, a script or an AI agent comes with a key of its own instead of the password of the pages.

Without a key the addresses for programs do not exist at all. A key is shown once, when it is made; only its print (SHA-256) is kept, so nobody
can read it from the disk. Each key has a name, which the log and the queue then speak of, and one of three levels: it may look, it may also
set work (new files only), or its work may also take the place of the original file.

Nothing here belongs to one application (HB Cluster can take the file as it is); find() never touches the disk, so the loop of the server may
call it."""
import hashlib
import json
import secrets
import threading
import time

LEVELS = ("look", "work", "replace")
MOST = 50
NOTE_S = 600                       # the time of the last use is written at most this often


def print_of(secret):
    return hashlib.sha256(secret.encode("utf-8", "replace")).hexdigest()


def allows(level, needed):
    return LEVELS.index(level) >= LEVELS.index(needed)


def sent(headers):
    """The key a program has sent: "Authorization: Bearer <key>" or "X-Api-Key: <key>"; "" = none. Never from the address, that ends in logs."""
    a = (headers.get("authorization") or "").strip()
    if a[:7].lower() == "bearer ":
        return a[7:].strip()
    return (headers.get("x-api-key") or "").strip()


class Keys:
    def __init__(self, path, prefix, save, log=None):
        """prefix: what every key of this application begins with. save(path, data): writes the file with the rights of its owner only, and not in
        the thread that calls it (security.SAVER)."""
        self.path, self.prefix, self.save, self.log = path, prefix, save, log or (lambda error: None)
        self.rows = {}                                         # print → {id, name, level, begins, created, used, ip}
        self.lock = threading.Lock()

    def load(self):
        try:
            with open(self.path, encoding="utf-8") as fh:
                rows = json.load(fh)["keys"]
            self.rows = {r["print"]: {"id": str(r["id"]), "name": str(r["name"]), "level": r["level"], "begins": str(r.get("begins") or ""), "created": float(r["created"]),
                                      "used": float(r.get("used") or 0), "ip": str(r.get("ip") or "")} for r in rows if r["level"] in LEVELS}
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:      # a damaged file lets nobody in
            self.rows = {}
            self.log(str(e)[:200])

    def _write(self):
        self.save(self.path, {"keys": [{"print": p, **r} for p, r in self.rows.items()]})

    def __len__(self):
        return len(self.rows)

    def find(self, headers, ip=""):
        """The key of a request, None = it has none, or an unknown one."""
        secret = sent(headers)
        r = self.rows.get(print_of(secret)) if secret else None
        if r is None:
            return None
        now = time.time()
        with self.lock:
            old, r["used"] = r["used"], now
            if now - old > NOTE_S or ip and ip != r["ip"]:
                r["ip"] = ip or r["ip"]
                self._write()
        return dict(r)

    def add(self, name, level):
        """Returns (the key, which is never shown again, its row). ValueError: too_many | bad_level"""
        if level not in LEVELS:
            raise ValueError("bad_level")
        secret = self.prefix + secrets.token_urlsafe(32)
        with self.lock:
            if len(self.rows) >= MOST:
                raise ValueError("too_many")
            row = {"id": secrets.token_hex(6), "name": self._free(" ".join(str(name or "").split())[:40]), "level": level, "begins": secret[:len(self.prefix) + 4],
                   "created": time.time(), "used": 0.0, "ip": ""}
            self.rows = {**self.rows, print_of(secret): row}
            self._write()
        return secret, dict(row)

    def _free(self, name):
        """Two keys never have the same name: the log speaks of them by it."""
        have, name, n = {r["name"].lower() for r in self.rows.values()}, name or "API", 1
        while (name if n == 1 else f"{name} {n}").lower() in have:
            n += 1
        return name if n == 1 else f"{name} {n}"

    def drop(self, key_id):
        """Returns its row, None = there is no such key."""
        with self.lock:
            gone = next((p for p, r in self.rows.items() if r["id"] == key_id), None)
            if gone is None:
                return None
            row = self.rows[gone]
            self.rows = {p: r for p, r in self.rows.items() if p != gone}
            self._write()
        return dict(row)

    def view(self):
        """For the page: everything but the prints."""
        return sorted((dict(r) for r in list(self.rows.values())), key=lambda r: -r["created"])

