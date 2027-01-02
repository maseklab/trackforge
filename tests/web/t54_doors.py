"""t54 – who may come and under what name (0.36.0-dev.10).

A  names: what is an address of the network and what has to be allowed, who is a browser
B  pages without a password: a foreign name is refused and waits for a decision, allowed from the right address only, kept after a restart
C  with a password the name does not matter, only where the home network needs none
D  keys for programs: without one the addresses do not exist, what a key opens and what it does not, its life
E  a real browser: a foreign website with its name pointed at the server gets nothing (only with Playwright)"""
import importlib.util
import json
import os
import stat
import sys
import time

from webcheck import REPO, Checker, Client, Server, args

BROWSER = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/159.0 Safari/537.36", "Accept-Language": "cs"}
PW = "correct horse battery"


def log_lines(s, part):
    return [r["msg"] for r in s.api("/api/logs")[1]["rows"] if part in r["msg"]]


def rebinding(s):
    """What a page of evil.example gets when its name leads to the server. The browser's own guard is switched off: not every browser has one."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--host-resolver-rules=MAP evil.example 127.0.0.1", "--no-proxy-server", "--disable-features=LocalNetworkAccessChecks,LocalNetworkAccessChecksWarn"])
        g = b.new_context(locale="cs-CZ").new_page()
        site = f"http://evil.example:{s.port}"
        g.route(site + "/page", lambda r: r.fulfill(body="<title>evil</title>", content_type="text/html"))
        g.goto(site + "/page")
        out = g.evaluate("""async () => {
          const ask = async (path, body) => { const r = await fetch(path, body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {}); return [r.status, (await r.text()).slice(0, 200)]; };
          return { state: await ask('/api/state'), library: await ask('/api/library'), settings: await ask('/api/settings', { values: { in_place: true } }), password: await ask('/api/v2/security/enable', { password: 'taken over 1' }),
                   allow: await ask('/api/v2/security/names', { action: 'allow', name: 'evil.example' }), key: await ask('/api/v2/security/keys', { name: 'x', level: 'replace' }), page: await ask('/') };
        }""")
        b.close()
        return out


def main():
    a = args(__doc__)
    c = Checker("t54_doors")
    sys.path.insert(0, REPO)
    from trackforge_web import hosts, keys

    # --- A
    got = {x: hosts.name_of(x) for x in ("Film.Example.org:8443", "192.168.5.5:8484", "[::1]:8484", "fe80::1", "nas", "NAS.local.", "čaj.example.org", "", "a b", "-x.org", "x" * 64 + ".org", "a..b", None)}
    c.check("A1 the name without its port", got == {"Film.Example.org:8443": "film.example.org", "192.168.5.5:8484": "192.168.5.5", "[::1]:8484": "::1", "fe80::1": "fe80::1", "nas": "nas", "NAS.local.": "nas.local",
                                                   "čaj.example.org": "xn--aj-nja.example.org" if got["čaj.example.org"] == "xn--aj-nja.example.org" else got["čaj.example.org"], "": None, "a b": None, "-x.org": None, "x" * 64 + ".org": None, "a..b": None, None: None}
            and str(got["čaj.example.org"]).startswith("xn--"), got)
    inside, outside = ("10.0.0.1", "8.8.8.8", "::1", "localhost", "nas", "nas.local", "film.lan", "a.b.home.arpa", "tf.internal"), ("example.org", "nas.local.example.org", "local.evil.example", "evil.xlan", "192.168.1.5.nip.io", "", None)
    c.check("A2 an address and names that exist only in a network", all(map(hosts.is_inside, inside)) and not any(map(hosts.is_inside, outside)), ([x for x in inside if not hosts.is_inside(x)], [x for x in outside if hosts.is_inside(x)]))
    who = {"browser": BROWSER, "Firefox with another name": {"user-agent": "curl/8", "accept-language": ""}, "old browser": {"user-agent": "Mozilla/5.0"}, "form": {"origin": "http://x"}}
    prog = {"curl": {"user-agent": "curl/8.5.0", "accept": "*/*"}, "requests": {"user-agent": "python-requests/2", "accept-encoding": "gzip"}, "nothing": {}, "PowerShell": {"user-agent": "Mozilla/5.0 (Windows NT; cs-CZ) WindowsPowerShell/5.1"}}
    low = lambda d: {k.lower(): v for k, v in d.items()}          # noqa: E731
    c.check("A3 who is a browser", all(hosts.from_browser(low(d)) for d in who.values()) and not any(hosts.from_browser(low(d)) for d in prog.values()), [n for n, d in {**who, **prog}.items() if hosts.from_browser(low(d)) != (n in who)])
    c.check("A4 what a proxy says counts too", hosts.asked({"host": "10.0.0.1:8484", "x-forwarded-host": "a.example, b.example:443", "forwarded": 'for=1.1.1.1;host="c.example";proto=https'}) == ["10.0.0.1:8484", "a.example", "b.example:443", "c.example"])
    h = hosts.Hosts(os.path.join(a.work, "none.json"), " tf.example.org, https://x ")
    c.check("A5 names from the container", h.fixed == ["tf.example.org", "x"] and not h.refused({**low(BROWSER), "host": "TF.example.org"}) and h.refused({**low(BROWSER), "host": "x.example.org"}) == "x.example.org"
            and not hosts.Hosts("x", "*").refused({**low(BROWSER), "host": "x.example.org"}), h.fixed)
    for n in range(40):
        h.refused({**low(BROWSER), "host": f"n{n}.example.org"})
    c.check("A6 a thousand names fill neither the memory nor the log", len(h.view()["waiting"]) == hosts.WAITING and h.view()["waiting"][0]["name"] == "n39.example.org")

    # --- B
    s = Server(a.work, "t54")
    os.makedirs(os.path.join(s.media, "Filmy"))
    try:
        s.start()
        s.ready()
        s.api("/api/settings", {"values": {"lang": "cs", "onboarding_done": True}})

        def come(host, path="/api/state", body=None, **more):
            return Client(s.base, {**BROWSER, "Host": host, **more})(path, body)
        good = {n: come(n)[0] for n in (f"127.0.0.1:{s.port}", f"localhost:{s.port}", "192.168.7.7:8484", "nas:8484", "nas.local", "[::1]:8484")}
        c.check("B1 by address and by a name from the network the pages open", set(good.values()) == {200}, good)
        r, page = come("film.example.org"), come("film.example.org", "/")
        c.check("B2 a name nobody has allowed: the API says so", r[0] == 403 and r[1] == {"detail": "unknown_name", "name": "film.example.org"}, r[:2])
        c.check("B3 … and instead of the page there is an explanation, with its style", page[0] == 403 and 'data-name="film.example.org"' in page[1] and "TRACKFORGE_ALLOWED_NAMES" in page[1] and "__" not in page[1].replace("__proto__", "") and "no-store" in page[2]["Cache-Control"]
                and all(come("film.example.org", p)[0] == 200 for p in ("/static/themes/dark.css", "/static/vendor/fonts.css", "/favicon.svg", "/api/health")), page[1][:200])
        evil = come('x"><script>alert(1)</script>', "/")
        c.check("B4 nonsense instead of a name is not written into the page as it is", evil[0] == 403 and "<script>alert(1)" not in evil[1], evil[0])
        proxied = [come("127.0.0.1", **{"X-Forwarded-Host": "other.example.org"})[0], come("127.0.0.1", **{"X-Forwarded-Host": "nas.local"})[0]]
        c.check("B5 a proxy that changes the name does not hide it", proxied == [403, 200], proxied)
        c.check("B6 a program is not asked for the name", Client(s.base, {"Host": "film.example.org", "User-Agent": "curl/8.5.0"})("/api/stats")[0] == 200)
        w = s.state()["security"]["names"]["waiting"]
        c.check("B7 the names wait for a decision", [x["name"] for x in w] == ["other.example.org", "film.example.org"] and w[0]["ip"] == "127.0.0.1", w)
        c.check("B8 the log says it once", len(log_lines(s, "film.example.org")) == 1, log_lines(s, "example.org"))
        c.check("B9 it cannot be allowed from that name itself", come("film.example.org", "/api/v2/security/names", {"action": "allow", "name": "film.example.org"})[0] == 403)
        act = lambda what, name: s.api("/api/v2/security/names", {"action": what, "name": name})          # noqa: E731
        r = act("allow", "film.example.org")
        c.check("B10 allowed from the address in the network it works", r[0] == 200 and r[1]["security"]["names"]["allowed"] == ["film.example.org"] and come("film.example.org")[0] == 200 and come("FILM.example.org:443")[0] == 200 and come("other.example.org")[0] == 403)
        act("dismiss", "other.example.org")
        r = [act("allow", "https://Tf.Example.org:8443/x")[1]["security"]["names"], act("allow", "a b")[0], act("allow", "")[0], act("steal", "x.org")[0]]
        c.check("B11 a whole address is understood, nonsense is not", r[0]["allowed"] == ["film.example.org", "tf.example.org"] and r[0]["waiting"] == [] and r[1:] == [400, 400, 400], r)
        s.stop()
        s.start()
        c.check("B12 they are allowed after a restart too", come("tf.example.org")[0] == 200 and come("other.example.org")[0] == 403)
        act("drop", "tf.example.org")
        c.check("B13 and can be forbidden again", come("tf.example.org")[0] == 403 and come("film.example.org")[0] == 200)
        s.stop()
        os.environ["TRACKFORGE_ALLOWED_NAMES"] = "one.example.org two.example.org"
        s.start()
        n = s.state()["security"]["names"]
        c.check("B14 names from the variable of the container", come("two.example.org")[0] == 200 and n["fixed"] == ["one.example.org", "two.example.org"] and n["allowed"] == ["film.example.org"], n)
        os.environ.pop("TRACKFORGE_ALLOWED_NAMES")
        s.stop()
        with open(os.path.join(s.data, "allowed_names.json"), "w") as fh:
            fh.write("{damaged")
        s.start()
        c.check("B15 a damaged file allows nothing and stops nothing", come("film.example.org")[0] == 403 and s.api("/api/state")[0] == 200)

        # --- D (still without a password)
        ext = ("/api/ext/v1", "/api/ext/v1/status", "/mcp")
        got = [Client(s.base)(p, {} if p == "/mcp" else None)[0] for p in ext]
        c.check("D1 without a key the addresses for programs do not exist", got == [404, 404, 404], got)
        new = lambda name, level: s.api("/api/v2/security/keys", {"name": name, "level": level})          # noqa: E731
        look, work = new("Domácnost", "look"), new("Claude", "work")
        secret = look[1]["secret"]
        c.check("D2 a key is made and shown once", look[0] == 200 and secret.startswith("tf_") and len(secret) > 40 and secret not in json.dumps(s.api("/api/v2/security/keys")[1]) and [k["name"] for k in work[1]["keys"]] == ["Claude", "Domácnost"], look)
        path = os.path.join(s.data, "program_keys.json")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        c.check("D3 on the disk is only its print, readable only for its owner", secret not in text and secret[7:] not in text and (os.name == "nt" or stat.S_IMODE(os.stat(path).st_mode) == 0o600), oct(os.stat(path).st_mode))
        none, wrong = Client(s.base), Client(s.base, {"Authorization": "Bearer tf_wrong"})
        got = [none("/api/ext/v1")[0], wrong("/api/ext/v1/status")[0], wrong("/mcp", {})[0]]
        c.check("D4 then nobody gets in without it", got == [401, 401, 401] and "Bearer" in none("/api/ext/v1")[2]["WWW-Authenticate"], got)
        mine, other = Client(s.base, {"Authorization": "bearer " + secret}), Client(s.base, {"X-Api-Key": secret})
        r = mine("/api/ext/v1")
        c.check("D5 with it, by both headers", r[0] == 200 and r[1]["key"] == "Domácnost" and r[1]["level"] == "look" and other("/api/ext/v1/status")[0] == 200, r[1])
        c.check("D6 never from the address", none("/api/ext/v1/status?apikey=" + secret)[0] == 401)
        c.check("D7 a key works under any name and a foreign website cannot use it", Client(s.base, {**BROWSER, "Host": "film.example.org", "X-Api-Key": secret})("/api/ext/v1/status")[0] == 200
                and mine("/api/ext/v1/stop", {}, headers={"Origin": "https://evil.example", "Sec-Fetch-Site": "cross-site"})[0] == 403 and mine("/mcp", {}, headers={"Origin": "https://evil.example"})[0] == 403)
        r = [new("Claude", "work")[1]["key"]["name"], new("", "look")[1]["key"]["name"], new("x", "all")[0], new("  dlouhý   název " + "x" * 60, "look")[1]["key"]["name"]]
        c.check("D8 two keys never have the same name", r[:3] == ["Claude 2", "API", 400] and len(r[3]) == 40 and r[3].startswith("dlouhý název x"), r)
        used = next(k for k in s.api("/api/v2/security/keys")[1]["keys"] if k["name"] == "Domácnost")
        c.check("D9 the page says when it was used and from where", abs(used["used"] - time.time()) < 60 and used["ip"] == "127.0.0.1", used)
        lines = log_lines(s, "bez platného klíče")
        c.check("D10 the log knows about new keys and about those who had none, once in a minute", len(log_lines(s, "Vytvořen klíč pro programy")) == 5 and 1 <= len(lines) <= 3, lines)
        s.stop()
        s.start()
        c.check("D11 after a restart it still works", mine("/api/ext/v1/status")[0] == 200)

        # --- C
        s.api("/api/v2/security/enable", {"password": PW})
        strange = Client(s.base, {**BROWSER, "Host": "film.example.org"})
        r = [strange("/")[0], strange("/login")[0], strange("/api/state")[0], strange("/api/auth/login", {"password": PW}, headers={"Origin": "http://film.example.org"})[0], strange("/api/state")[0]]
        c.check("C1 with a password the name does not matter: sign in and go on", r == [302, 200, 401, 200, 200], r)
        got = [mine("/api/ext/v1/status")[0], mine("/api/state")[0], mine("/api/v2/security/keys")[0], mine("/api/v2/security/keys", {"name": "more", "level": "replace"})[0], mine("/", raw=True)[0]]
        c.check("D12 a key needs no password, and opens nothing but its own addresses", got == [200, 401, 401, 401, 302], got)
        s.api("/api/v2/security/network", {"home_bypass": True, "home_networks": ["127.0.0.0/8"]})
        home, foreign = Client(s.base, {**BROWSER}), Client(s.base, {**BROWSER, "Host": "evil.example"})
        r = [home("/api/state")[0], home("/")[0], foreign("/api/state")[0], foreign("/")[0], foreign("/login")[0]]
        c.check("C2 at home without a password only under a name that belongs there, otherwise the password is asked", r == [200, 200, 401, 302, 200], r)
        c.check("C3 that name waits for a decision too", [x["name"] for x in home("/api/state")[1]["security"]["names"]["waiting"]] == ["evil.example"])
        s.api("/api/v2/security/disable", {"password": PW})
        gone = s.api("/api/v2/security/keys/" + used["id"], method="DELETE")
        c.check("D13 a removed key is dead at once, the others live", gone[0] == 200 and mine("/api/ext/v1")[0] == 401 and Client(s.base, {"X-Api-Key": work[1]["secret"]})("/api/ext/v1")[0] == 200 and s.api("/api/v2/security/keys/" + used["id"], method="DELETE")[0] == 404)
        for k in s.api("/api/v2/security/keys")[1]["keys"]:
            s.api("/api/v2/security/keys/" + k["id"], method="DELETE")
        c.check("D14 without the last one the addresses are gone again", mine("/api/ext/v1")[0] == 404 and wrong("/mcp", {})[0] == 404)
        got = [none("/.well-known/oauth-protected-resource")[0], none("/.well-known/oauth-authorization-server/mcp")[0]]
        c.check("D15 a program that looks for another way to sign in finds none", got == [404, 404], got)
        k = keys.Keys(os.path.join(a.work, "k.json"), "x_", lambda p, d: None)
        for n in range(keys.MOST):
            k.add(str(n), "look")
        try:
            k.add("one more", "look")
            full = False
        except ValueError as e:
            full = e.args[0] == "too_many"
        c.check("D16 there is an end to them", full and len(k) == keys.MOST)
        with open(os.path.join(a.work, "k.json"), "w") as fh:
            fh.write('{"keys": [{"print": "x", "level": "god", "id": 1, "name": "x", "created": 0}]}')
        said = []
        k2 = keys.Keys(os.path.join(a.work, "k.json"), "x_", lambda p, d: None, said.append)
        k2.load()
        with open(os.path.join(a.work, "k.json"), "w") as fh:
            fh.write("{nonsense")
        k2.load()
        c.check("D17 a damaged file lets nobody in and is mentioned", len(k2) == 0 and len(said) == 1, said)

        # --- E
        if importlib.util.find_spec("playwright") is None:
            c.skip("E a foreign website in a real browser", "Playwright is not installed")
        else:
            r = rebinding(s)
            c.check("E1 a foreign website whose name leads to the server gets nothing and changes nothing", {k: v[0] for k, v in r.items()} == dict.fromkeys(r, 403) and not s.state()["security"]["enabled"] and s.state()["settings"]["in_place"] is False
                    and s.api("/api/v2/security/keys")[1]["keys"] == [], r)
    finally:
        s.stop()
    return c.done()


if __name__ == "__main__":
    sys.exit(main())
