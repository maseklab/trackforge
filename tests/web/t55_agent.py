"""t55 – the door for programs and AI agents (0.36.0-dev.10, alpha): every action of agent.py as a program would use it.

A  what a key may do: the list by its level, arguments, mistakes that say what is wrong, limits
B  a dub from the beginning to the finished film; what is not verified is never made and says that a person is needed; replacing the original
C  films of the library: looking, checking, repairing; what a person has to hear first
D  looking for dubs of films that have none; a series
E  Model Context Protocol: both generations message by message; the official client (when it is installed)
F  the extension for the Claude app on a computer (with Node)
G  the pages: who has set a job, links of the answers, a key made by clicking (only with Playwright)"""
import base64
import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import time
import zipfile

from webcheck import REPO, Checker, Client, Server, args, ensure_dub_media, ensure_gap_media

META = "io.modelcontextprotocol/"


def sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


class Program:
    """Calls actions by HTTP with one key."""

    def __init__(self, s, secret):
        self.http = Client(s.base, {"Authorization": "Bearer " + secret})

    def __call__(self, name, **args):
        code, d, _h = self.http("/api/ext/v1/" + name, args)
        return {**d, "code": code}

    def mcp(self, body, headers=None):
        return self.http("/mcp", body, headers=headers)[:2]

    def new(self, method, params=None, headers=None, version="2026-07-28", i=1):
        """A request of the revision 2026-07-28 with everything it has to have; headers: changed (None = left out)."""
        params = {**(params or {}), "_meta": {META + "protocolVersion": version, META + "clientInfo": {"name": "t55", "version": "1"}, META + "clientCapabilities": {}}}
        h = {"MCP-Protocol-Version": version, "Mcp-Method": method, **({"Mcp-Name": params["name"]} if method == "tools/call" else {}), **(headers or {})}
        return self.mcp({"jsonrpc": "2.0", "id": i, "method": method, "params": params}, {k: v for k, v in h.items() if v is not None})


OFFICIAL = """
import asyncio, json, sys
import httpx2
from mcp import StdioServerParameters
from mcp.client.client import Client
from mcp.client.streamable_http import streamable_http_client
job = json.loads(sys.argv[1])
async def talk(server, mode):
    async with Client(server, mode=mode) as c:
        tools = [t.name for t in (await c.list_tools()).tools]
        a, b = await c.call_tool("status", {}), await c.call_tool("dub", {"id": 9999})
        return {"tools": tools, "version": json.loads(a.content[0].text)["version"], "failed": [a.is_error, b.is_error], "said": json.loads(b.content[0].text)["error"]}
async def main():
    out = {}
    for mode in ("auto", "legacy"):
        if "command" in job:
            out[mode] = await talk(StdioServerParameters(command="node", args=[job["command"]], env=job["env"]), mode)
        else:
            async with httpx2.AsyncClient(headers={"Authorization": "Bearer " + job["key"]}, timeout=70, trust_env=False) as http:
                out[mode] = await talk(streamable_http_client(job["url"], http_client=http), mode)
    print(json.dumps(out))
asyncio.run(main())
"""


def official(job):
    """What the client of the authors of the protocol gets, by the new and by the old generation."""
    r = subprocess.run([sys.executable, "-c", OFFICIAL, json.dumps(job)], capture_output=True, text=True, timeout=120)
    return json.loads(r.stdout) if r.returncode == 0 else {"error": r.stderr[-1500:]}


def main():
    a = args(__doc__, lambda p: p.add_argument("--shots", help="folder for pictures of the pages"))
    c = Checker("t55_agent")
    d, gap = ensure_dub_media(a.work), ensure_gap_media(a.work)
    os.environ["TRACKFORGE_FIND_SMALL"] = "1"
    s = Server(a.work, "t55")
    films, src = os.path.join(s.media, "Filmy"), os.path.join(s.sources, "Stažené")

    def put(folder, name, path):
        os.makedirs(folder, exist_ok=True)
        return shutil.copy(path, os.path.join(folder, name))
    good = put(os.path.join(films, "Dobrý film (2001)"), "Dobrý film (2001).mkv", os.path.join(d, "g_same.mkv"))
    mix = put(os.path.join(films, "Jiný mix (1999)"), "Jiný mix (1999).mkv", os.path.join(d, "g_mix.mkv"))
    third = put(films, "Třetí film (2005).mkv", os.path.join(d, "g_same.mkv"))
    later, unsure = put(films, "Pozdní zvuk.mkv", os.path.join(gap, "library.mkv")), put(films, "Nejistý.mkv", os.path.join(d, "d_cut.mkv"))
    ok, cut, found = put(src, "d_ok.mkv", os.path.join(d, "d_ok.mkv")), put(src, "d_cut.mkv", os.path.join(d, "d_cut.mkv")), put(src, "Jiny.mix.1999.CZ.dabing.mkv", os.path.join(d, "d_offset.mkv"))
    before = {p: sha(p) for p in (good, mix, third, later, unsure, ok, cut, found)}
    try:
        s.start()
        s.ready()
        s.api("/api/settings", {"values": {"lang": "cs", "compare": "quick", "langs": ["cze"], "onboarding_done": True}})
        secret = {x: s.api("/api/v2/security/keys", {"name": n, "level": x})[1]["secret"] for x, n in (("look", "Domácnost"), ("work", "Claude"), ("replace", "Správce"))}
        look, work, over = (Program(s, secret[x]) for x in ("look", "work", "replace"))

        # --- A
        lists = [[x["name"] for x in p.http("/api/ext/v1")[1]["actions"]] for p in (look, work, over)]
        c.check("A1 a key sees only what it may do", len(lists[0]) == 10 and lists[1] == lists[2] and len(lists[1]) == 20 and set(lists[0]) < set(lists[1]) and "create_film" not in lists[0], lists)
        r = look("add_dub", film=good, dub=ok)
        c.check("A2 and nothing else works", r["code"] == 403 and r["error"] == "level" and not s.api("/api/dubs")[1]["films"], r)
        r = look("status")
        c.check("A3 the state in one answer", r["code"] == 200 and r["ready"] and [x["name"] for x in r["folders"]] == ["Filmy", "Stažené"] and [x["writable"] for x in r["folders"]] == [True, False] and r["settings"]["dub_languages"] == ["cze"], r)
        wrong = {"missing": look("dub"), "unknown": look("films", word="x"), "one of": look("films", state="bad"), "number": look("dub", id="first"), "bool": look("browse", newest="maybe"), "text": look("films", q=5), "none": look("dub", id=77),
                 "action": look("delete_everything"), "many": work("measure_dub", ids=list(range(501))), "nobody": work("measure_dub", ids=[])}
        c.check("A4 a mistake says what is wrong", {k: (r["code"], r["error"]) for k, r in wrong.items()} == {**dict.fromkeys(wrong, (400, "bad_argument")), "none": (404, "not_found"), "action": (404, "unknown_action")}
                and "id" in wrong["missing"]["text"] and "without_dub" in wrong["one of"]["text"] and "status" in wrong["action"]["text"] and "add_dub" not in wrong["action"]["text"], wrong)
        r = [look.http("/api/ext/v1/films?q=dobr%C3%BD&limit=5")[:2], look.http("/api/ext/v1/browse?newest=true&path=Filmy")[:2], work.http("/api/ext/v1/measure_dub?ids=1,2")[:2], look.http("/api/ext/v1/films?limit=x")[:2]]
        c.check("A5 looking works by address too, work does not", [x[0] for x in r] == [200, 200, 405, 400] and len(r[1][1]["files"]) == 3, r)
        big = look.http("/api/ext/v1/films", {"q": "x" * 1_100_000})
        c.check("A6 a huge or broken request is refused", big[0] == 400 and look.http("/api/ext/v1/films", [1, 2])[0] == 400, big[:2])
        sys.path.insert(0, REPO)
        from trackforge_web import agent, programs
        c.check("A7 too many calls of one key in a minute", not any(programs._too_many("k1") for _ in range(programs.MINUTE)) and programs._too_many("k1") and not programs._too_many("k2"))
        fn, say, said, r = agent.ACTIONS["status"].fn, agent.logs.say, [], None
        agent.ACTIONS["status"].fn, agent.logs.say = lambda v: 1 / 0, lambda *x, **k: said.append((x, k.get("level")))
        try:
            agent.run("status", {}, agent.Visit({"name": "Claude", "level": "look"}, s.base))
        except agent.Problem as e:
            r = e
        finally:
            agent.ACTIONS["status"].fn, agent.logs.say = fn, say
        c.check("A7b an error nobody thought of is an answer too, and the log has it", r is not None and r.args[0] == "failed" and "ZeroDivisionError" in r.args[1] and r.args[2] == 500 and said == [(("log_agent_failed", "Claude", "status", "ZeroDivisionError: division by zero"), "error")], (r and r.args, said))

        missing = {f: [n for n in lists[1] if f"`{n}`" not in open(os.path.join(REPO, "docs", f), encoding="utf-8").read()] for f in ("agent.md", os.path.join("cs", "agent.md"))}
        c.check("A8 every action is in the guide, in both languages", not any(missing.values()), missing)

        # --- B
        s.scan()
        r = look("browse", path=os.path.dirname(ok))
        c.check("B1 the folders and files it may use", {x["name"] for x in r["files"]} == {"d_ok.mkv", "d_cut.mkv", "Jiny.mix.1999.CZ.dabing.mkv"} and r["files"][0]["path"].startswith(src) and look("browse")["folders"][1]["only_sources"]
                and look("browse", path="/etc")["code"] == 404 and [x["name"] for x in look("browse", path=src, q="ok")["files"]] == ["d_ok.mkv"], r)
        p = work("add_dub", film=good, dub=ok)
        q = work("add_dub", film="Filmy/Dobrý film (2001)/Dobrý film (2001).mkv", dub="Stažené/d_cut.mkv")
        c.check("B2 pairs are added by path, also as the pages show it", p["code"] == q["code"] == 200 and p["state"] == "reading" and p["next"] == "wait" and p["set_by"] == "Claude", (p, q))
        c.check("B3 the same pair twice is one pair", work("add_dub", film=good, dub=ok)["id"] == p["id"] and work("add_dub", film=good, dub=ok).get("was_there") and len(s.api("/api/dubs")[1]["films"]) == 2)
        c.check("B4 nothing outside of the connected folders", work("add_dub", film="/etc/passwd", dub=ok)["error"] == "not_a_film" and work("add_dub", film=good, dub=good)["error"] == "same_film")
        t0 = time.time()
        r = look("dub", id=p["id"], wait_s=50)
        c.check("B5 one question waits for the measurement", r["state"] == "ready" and r["next"] == "create_film" and r["measured"]["delay_ms"] == -1256 and all(x["fits"] for x in r["measured"]["checks"]) and r["film"]["path"] == good and r["dub"]["path"] == ok
                and [x["from"] for x in r["finished_film"]["audio"]] == ["the film", "the dub"] and not r["finished_film"]["replaces_the_original"], r)
        bad = look("dub", id=q["id"], wait_s=50)
        c.check("B6 what does not fit needs a person, with the reason and a link", bad["state"] == "check" and bad["needs_person"] and "next" not in bad and "skáče" in bad["text"] and bad["link"] == f"{s.base}/#dubs/{q['id']}" and time.time() - t0 < 110, bad)
        r = work("create_film", ids=[p["id"], q["id"], 555])
        c.check("B7 only the verified film is made", r["code"] == 200 and [x["dub"] for x in r["made"]] == [p["id"]] and [(x["dub"], x["reason"], x.get("needs_person")) for x in r["not_made"]] == [(q["id"], "confirm", True), (555, "not_found", None)]
                and "skáče" in r["not_made"][0]["text"] and r["not_made"][0]["link"].endswith(f"#dubs/{q['id']}"), r)
        job = look("job", id=r["made"][0]["job"], wait_s=50)
        c.check("B8 one question waits for the job", job["status"] == "completed" and job["outcome"] == "done" and job["set_by"] == "Claude" and job["result"].endswith("Dobrý film (2001).dabing.mkv") and os.path.exists(job["result"]) and len(job["done"]) >= 2, job)
        c.check("B9 finished: once more there is nothing to make", work("create_film", ids=[p["id"]])["not_made"][0]["reason"] == "done" and look("dub", id=p["id"])["state"] == "done" and look("jobs", state="finished")["jobs"][0]["id"] == job["id"])
        r = look("status")["needs_person"]
        c.check("B10 the state lists what waits for a person", [(x.get("dub"), "skáče" in x["why"]) for x in r] == [(q["id"], True)], r)
        r = work("create_film", ids=[q["id"]], replace=True)
        c.check("B11 this key may not replace films", r["code"] == 403 and r["error"] == "no_replace", r)
        hand = s.pair(good, ok)[1]["id"]
        s.measured([hand])
        s.api(f"/api/dubs/{hand}", {"opts": {"in_place": True}})
        r = work("create_film", ids=[hand])
        c.check("B12 not even when a person has set the pair so", r["made"] == [] and r["not_made"][0]["reason"] == "set_to_replace" and sha(good) == before[good], r)
        r = over("create_film", ids=[hand], replace=True)
        j = over("job", id=r["made"][0]["job"], wait_s=50)
        c.check("B13 a key with the right to it may", j["outcome"] == "done" and j["replaces_the_original"] and sha(good) != before[good] and j["set_by"] == "Správce", j)
        r = work("remove_dub", ids=[q["id"], hand])
        c.check("B14 a program takes away only what a program has added", r["removed"] == 1 and [x["dub"] for x in r["not_removed"]] == [hand] and [f["id"] for f in s.api("/api/dubs")[1]["films"] if f["id"] in (q["id"], hand)] == [hand], r)
        before[good] = sha(good)
        r = look("log", limit=200)
        c.check("B15 the log says what each of them did", any("[API] Claude: add_dub" in x and "d_ok.mkv" in x for x in r["lines"]) and any("[API] Správce: create_film" in x for x in r["lines"]) and not any("[API] Domácnost" in x for x in r["lines"]), r["lines"][-12:])
        c.check("B16 … and can be asked for errors only, or for one job", look("log", level="error")["total"] == 0 and all(f"#{job['id']}" in x or "Dobrý film" in x for x in look("log", job=job["id"])["lines"]) and look("log", job=job["id"])["total"] >= 2)

        # --- C
        s.scan()
        r = look("films", q="pozdní")
        f = r["films"][0]
        c.check("C1 films with what was found in them", r["total"] == 1 and f["found"]["gap"]["state"] == "todo" and f["state"] == "to_repair" and f["path"] == later and any("cze" in x for x in f["audio"]), r)
        names = lambda **k: sorted(x["name"] for x in look("films", **k)["films"])          # noqa: E731
        c.check("C2 by state, finding and words", names(finding="gap") == ["Pozdní zvuk.mkv"] and "Pozdní zvuk.mkv" in names(state="to_repair") and names(q="film 2001 dabing") == ["Dobrý film (2001).dabing.mkv"] and names(state="without_dub") == ["Jiný mix (1999).mkv", "Třetí film (2005).mkv"],
                (names(finding="gap"), names(state="to_repair"), names(state="without_dub")))
        un = look("films", q="Nejistý")["films"][0]["id"]
        s.api("/api/settings", {"values": {"compare": "auto"}})
        r = work("check_films", what="dubs", films=[un])
        s.until(lambda x: not x["check"]["running"])
        x = look("film", id=un)
        c.check("C3 a check that reads the dub: off its place, but somebody has to hear it", r["started"] == "dubs" and x["dub_check"]["state"] == "does not fit" and x.get("found", {}).get("sync", {}).get("state") == "check" and x["state"] == "needs_person", x)
        r = work("repair", ids=[f["id"], un, 444], what=["gap", "sync"])
        c.check("C4 a repair of what is certain; the rest needs a person", [x["film"] for x in r["made"]] == [f["id"]] and [(x["film"], x["reason"], x.get("needs_person")) for x in r["not_made"]] == [(un, "listen", True), (444, "not_found", None)] and not r["replaces_the_original"], r)
        j = look("job", id=r["made"][0]["job"], wait_s=50)
        c.check("C5 repaired into a new file", j["outcome"] == "done" and j["result"].endswith("Pozdní zvuk.opraveno.mkv") and j["does"] == "gap" and sha(later) == before[later], j)
        r = work("repair", ids=[f["id"]], replace=True), work("repair", ids=[un], what=["nonsense"])
        c.check("C6 replacing and unknown repairs are refused", r[0]["error"] == "no_replace" and r[1]["error"] == "bad_argument", r)
        s.api("/api/settings", {"values": {"in_place": True}})
        r = work("repair", ids=[look("films", q="2005")["films"][0]["id"]], what=["clean"])
        j = look("job", id=r["made"][0]["job"], wait_s=50)
        c.check("C7 Settings say replace, this key still makes a new file", not r["replaces_the_original"] and sha(third) == before[third] and not j["replaces_the_original"], (r, j))
        s.api("/api/settings", {"values": {"in_place": False}})
        r = work("check_films", what="files", folder="Filmy/Pozdní zvuk.mkv", how="read")
        s.until(lambda x: not x["check"]["running"])
        x = look("film", id=f["id"])
        c.check("C8 is the file whole", r["started"] == "files" and x["file_check"]["result"] in ("whole", "has small flaws") and x["file_check"]["how"] == "read" and work("check_films", what="files", folder="/etc")["code"] == 404, x.get("file_check"))
        r = work("control_jobs", ids=[j["id"]], do="again"), work("control_jobs", ids=[j["id"]], do="delete")
        c.check("C9 jobs: nothing to do with a finished one, and none can be erased", r[0]["changed"] == 0 and r[1]["error"] == "bad_argument", r)
        s.api("/api/settings", {"values": {"intake": False}})
        r = work("repair", ids=[un], what=["clean"])
        i = r["made"][0]["job"]
        q = look("jobs")
        done = [work("control_jobs", ids=[i], do=x)["changed"] for x in ("postpone", "again", "stop")]
        c.check("C10 the queue: waiting, postponed, on again, stopped", look("status").get("queue_closed") and [x["id"] for x in q["jobs"]] == [i] and q["jobs"][0]["place_in_queue"] == 1 and done == [1, 1, 1] and [x["id"] for x in look("jobs", state="failed")["jobs"]] == [i], (q, done))
        hand = s.api("/api/library/queue", {"films": [un], "in_place": True, "fixes": ["clean"]})[1]
        i = hand["jobs"][0]
        s.api("/api/jobs/action", {"ids": [i], "action": "pause"})
        r = [work("control_jobs", ids=[i], do=x) for x in ("again", "now")]
        q = look("job", id=i)["status"]
        c.check("C11 a job that replaces a film, postponed by a person, this key does not start again", all(x["changed"] == 0 and x["not_changed"][0]["reason"] == "job_replaces" for x in r) and q == "paused", (hand, r, q))
        r = work("control_jobs", ids=[i], do="stop"), over("control_jobs", ids=[i], do="again"), over("control_jobs", ids=[i], do="stop")
        c.check("C12 it may stop it, and the key with the right to it may start it", [x["changed"] for x in r] == [1, 1, 1] and sha(unsure) == before[unsure], r)
        s.api("/api/settings", {"values": {"intake": True}})

        # --- D
        r = work("search_dubs")
        s.until(lambda _s: not s.api("/api/find")[1]["search"]["running"])
        x = look("found_dubs")
        hit = [y for z in x.get("films", []) for y in z["files"] if y["file"].endswith("Jiny.mix.1999.CZ.dabing.mkv")]
        c.check("D1 a dub found by its name", r["started"] and len(hit) == 1 and hit[0]["level"] == "likely", x)
        r = work("add_found", ids=[hit[0]["id"]])
        y = look("dub", id=r["dubs"][0]["dub"], wait_s=50)
        c.check("D2 added and measured like any other", r["added"] == 1 and y["state"] in ("ready", "check") and y["set_by"] == "Claude" and y["dub"]["path"] == found, y)
        again = look("found_dubs")["films"][0]["files"][0]
        c.check("D3 and it is marked as added", again.get("added") is True, again)
        show, cz = os.path.join(films, "Seriál"), os.path.join(src, "Seriál CZ")
        for n in (1, 2):
            put(show, f"Seriál S01E0{n}.mkv", os.path.join(d, "g_same.mkv"))
            put(cz, f"serial.1x0{n}.cz.mkv", os.path.join(d, "d_ok.mkv"))
        r = work("add_dub", film=show, dub=cz)
        rows = look("dubs", series=r["series"])
        c.check("D4 two folders are a series", r["episodes"] == 2 and r["with_dub"] == 2 and rows["total"] == 2 and all(x["set_by"] == "Claude" for x in rows["dubs"]) and rows["series"][0]["name"] == "Seriál", (r, rows))
        s.measured()
        r = work("create_film", ids=[x["id"] for x in look("dubs", state="ready", series=r["series"])["dubs"]])
        c.check("D5 and its films are made at once", len(r["made"]) == 2, r)
        s.idle()

        # --- E
        h = {"MCP-Protocol-Version": "2025-06-18"}
        r = look.mcp({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "x", "version": "1"}}})
        c.check("E1 the older generation: greeting", r[0] == 200 and r[1]["result"]["protocolVersion"] == "2025-06-18" and r[1]["result"]["serverInfo"]["name"] == "trackforge" and "needs_person" in r[1]["result"]["instructions"] and r[1]["result"]["capabilities"] == {"tools": {}}, r)
        r = [look.mcp({"jsonrpc": "2.0", "method": "notifications/initialized"}, h), look.mcp({"jsonrpc": "2.0", "id": "p", "method": "ping"}, h), look.mcp({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, h), look.mcp({"jsonrpc": "2.0", "id": 3, "method": "prompts/list"}, h),
             look.mcp({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "films", "arguments": {"q": "dobrý", "limit": 1}}}, h), look.mcp({"jsonrpc": "2.0", "id": 5, "method": "initialize", "params": {"protocolVersion": "1999-01-01"}})]
        c.check("E2 … notification, ping, tools, an unknown method, a call, an unknown version", [x[0] for x in r] == [202, 200, 200, 200, 200, 200] and r[1][1] == {"jsonrpc": "2.0", "id": "p", "result": {}} and len(r[2][1]["result"]["tools"]) == 10
                and r[3][1]["error"]["code"] == -32601 and json.loads(r[4][1]["result"]["content"][0]["text"])["total"] >= 1 and r[5][1]["result"]["protocolVersion"] == "2025-11-25", [x for x in r if x[0] not in (200, 202)])
        r = look.new("server/discover")
        c.check("E3 the newest generation: discovery", r[0] == 200 and r[1]["result"]["resultType"] == "complete" and "2026-07-28" in r[1]["result"]["supportedVersions"] and r[1]["result"]["_meta"][META + "serverInfo"]["version"], r)
        r = work.new("tools/list")
        t = {x["name"]: x for x in r[1]["result"]["tools"]}
        c.check("E4 tools with their rules", len(t) == 20 and r[1]["result"]["cacheScope"] == "private" and t["dub"]["inputSchema"]["required"] == ["id"] and t["dub"]["annotations"]["readOnlyHint"] and t["create_film"]["annotations"]["destructiveHint"] and not t["add_dub"]["annotations"]["destructiveHint"]
                and all(x["inputSchema"]["type"] == "object" and x["description"] and x["inputSchema"]["additionalProperties"] is False for x in t.values()), t.get("dub"))
        try:
            import jsonschema
        except ImportError:
            c.skip("E4b the rules say what is taken", "the package jsonschema is not installed")
        else:
            rules = {n: jsonschema.Draft202012Validator(x["inputSchema"]) for n, x in t.items()}
            for x in rules.values():
                x.check_schema(x.schema)
            fits = {"repair": {"ids": [1, 2], "what": ["gap", "sync"], "replace": False}, "films": {"state": "without_dub", "limit": 5}, "dub": {"id": 1, "wait_s": 50}, "status": {}, "search_dubs": {"folders": ["Filmy"], "listen": False}}
            bad = {"repair": {"ids": [1], "what": ["nonsense"]}, "films": {"state": "bad"}, "dub": {"wait_s": 5}, "status": {"x": 1}, "control_jobs": {"ids": [1], "do": "delete"}}
            c.check("E4b the rules say what is taken", all(rules[n].is_valid(x) for n, x in fits.items()) and not any(rules[n].is_valid(x) for n, x in bad.items()), [n for n, x in fits.items() if not rules[n].is_valid(x)])
        r = look.new("tools/call", {"name": "dub", "arguments": {"id": 9999}})
        ok_call, name = look.new("tools/call", {"name": "status", "arguments": {}}), "=?base64?" + base64.b64encode(b"status").decode() + "?="
        c.check("E5 a failed call is an answer the agent can read", r[0] == 200 and r[1]["result"]["isError"] and json.loads(r[1]["result"]["content"][0]["text"])["error"] == "not_found" and not ok_call[1]["result"]["isError"], r)
        c.check("E6 a name in Base64", look.new("tools/call", {"name": "status"}, {"Mcp-Name": name})[0] == 200)
        r = {"header without": look.new("tools/list", headers={"MCP-Protocol-Version": None}), "header other": look.new("tools/list", headers={"MCP-Protocol-Version": "2025-06-18"}), "method without": look.new("tools/list", headers={"Mcp-Method": None}),
             "method other": look.new("tools/list", headers={"Mcp-Method": "tools/call"}), "name without": look.new("tools/call", {"name": "status"}, {"Mcp-Name": None}), "name other": look.new("tools/call", {"name": "status"}, {"Mcp-Name": "films"}),
             "version": look.new("tools/list", version="2031-01-01"), "method": look.new("resources/list"), "tool": look.new("tools/call", {"name": "erase", "arguments": {}}), "not allowed": look.new("tools/call", {"name": "create_film", "arguments": {"ids": [1]}}),
             "body without version": look.mcp({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, {"MCP-Protocol-Version": "2026-07-28", "Mcp-Method": "tools/list"})}
        want = {**dict.fromkeys(("header without", "header other", "method without", "method other", "name without", "name other", "body without version"), (400, -32020)), "version": (400, -32022), "method": (404, -32601), "tool": (200, -32602), "not allowed": (200, -32602)}
        c.check("E7 what the protocol refuses, with its codes", {k: (x[0], x[1]["error"]["code"]) for k, x in r.items()} == want and "2026-07-28" in r["version"][1]["error"]["data"]["supported"], {k: (x[0], x[1].get("error")) for k, x in r.items()})
        raw = [look.mcp([{"jsonrpc": "2.0", "id": 1, "method": "ping"}]), look.mcp({"id": 1}), look.mcp({"jsonrpc": "2.0", "id": None, "method": "ping"}), look.mcp({"jsonrpc": "2.0", "id": 1, "method": "ping", "params": [1]}), look.mcp({"jsonrpc": "2.0", "id": 1, "result": {}})]
        c.check("E8 nonsense", [x[0] for x in raw] == [400, 400, 400, 400, 202] and look.http("/mcp", {"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {"x": "y" * 1_100_000}})[0] == 413 and [look.http("/mcp", method=m)[0] for m in ("GET", "DELETE")] == [405, 405], raw)
        client = importlib.util.find_spec("mcp") is not None
        if not client:
            c.skip("E9 the official client", "the package mcp is not installed")
        else:
            r = official({"url": s.base + "/mcp", "key": secret["work"]})
            c.check("E9 the official client, both generations", "error" not in r and all(len(x["tools"]) == 20 and x["failed"] == [False, True] and x["said"] == "not_found" for x in r.values()), r)

        # --- F
        code, blob, hd = s.api("/api/v2/security/keys/extension", raw="bytes")
        z = zipfile.ZipFile(io.BytesIO(blob))
        m = json.loads(z.read("manifest.json"))
        c.check("F1 the extension: the address is in it, no key is", code == 200 and "TrackForge.mcpb" in hd["Content-Disposition"] and m["user_config"]["url"]["default"] == s.base and m["user_config"]["key"]["sensitive"] and not any(x.encode() in blob for x in secret.values())
                and sorted(z.namelist()) == ["icon.png", "manifest.json", "server/index.js"] and len(m["tools"]) == 20, m)
        node = shutil.which("node")
        if not node:
            c.skip("F2 the extension at work", "Node is not installed")
        else:
            ext = os.path.join(s.dir, "extension")
            z.extractall(ext)
            js, env = os.path.join(ext, "server", "index.js"), {"PATH": os.environ["PATH"], "TRACKFORGE_KEY": secret["look"]}

            def lines(rows, **more):
                r = subprocess.run([node, js], input="\n".join(x if isinstance(x, str) else json.dumps(x) for x in rows) + "\n", capture_output=True, text=True, env={**env, **more}, timeout=60)
                return {x.get("id"): x for x in map(json.loads, r.stdout.splitlines())}
            ask = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "x", "version": "1"}}}, {"jsonrpc": "2.0", "method": "notifications/initialized"}, "nonsense",
                   {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "status", "arguments": {}}}]
            r = lines(ask, TRACKFORGE_URL=s.base + "/")
            c.check("F2 it carries the messages", set(r) == {1, 2, 3} and len(r[2]["result"]["tools"]) == 10 and json.loads(r[3]["result"]["content"][0]["text"])["ready"], r)
            r = lines(ask[3:], TRACKFORGE_URL=s.base.replace("http://", ""), TRACKFORGE_KEY="tf_other"), lines(ask[3:], TRACKFORGE_URL="http://127.0.0.1:9")
            c.check("F3 a wrong key and a server that is off are said in words", all("key" in json.dumps(x) for x in r[0].values()) and r[0][3]["result"]["isError"] and "does not answer" in r[1][3]["result"]["content"][0]["text"] and "does not answer" in r[1][2]["error"]["message"], r)
            if client:
                r = official({"command": js, "env": {**env, "TRACKFORGE_URL": s.base}})
                c.check("F4 the official client through it, both generations", "error" not in r and all(len(x["tools"]) == 10 and x["failed"] == [False, True] for x in r.values()), r)

        # --- G
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            sync_playwright = None
        if sync_playwright is None or not os.path.exists(os.path.join(REPO, "web", "vendor", "vue.js")):
            c.skip("G the pages", "Playwright or web/vendor is missing")
        else:
            with sync_playwright() as pw:
                b = pw.chromium.launch(args=["--no-proxy-server", f"--host-resolver-rules=MAP film.example.org:{s.port} 127.0.0.1:{s.port}"])
                page = b.new_context(viewport={"width": 1280, "height": 900}, locale="cs-CZ").new_page()
                wrong = []
                page.on("pageerror", lambda e: wrong.append(str(e)))
                shot = lambda name: a.shots and page.screenshot(path=os.path.join(a.shots, f"t55_{name}.png"), full_page=True)          # noqa: E731
                page.goto(f"{s.base}/#done/{job['id']}")
                page.wait_for_selector("[data-job-window]")
                c.check("G1 the link of a job opens it, with the program that has set it", "Claude" in page.inner_text("[data-job-window] [data-by]") and page.url == s.base + "/", page.url)
                shot("job")
                page.keyboard.press("Escape")
                page.wait_for_selector(f"[data-job='{job['id']}'] [data-by]")
                page.goto("about:blank")
                page.goto(f"{s.base}/#library/{un}")
                page.wait_for_selector("text=Nejistý.mkv")
                c.check("G2 the link of a film opens it", page.locator(".hb-modal").count() == 1 and "Nejistý" in page.inner_text(".hb-modal"))
                page.goto("about:blank")
                page.goto(f"{s.base}/#dubs")
                page.wait_for_selector("[data-dub] [data-by]")
                c.check("G3 pairs say it too", page.locator("[data-dub] [data-by]").count() >= 3)
                page.goto("about:blank")
                other = b.new_context(locale="cs-CZ").new_page()
                other.goto(f"http://film.example.org:{s.port}/")
                c.check("G4 under an unknown name the page explains what to do", "film.example.org" in other.inner_text("#yours") and "Povolit" in other.inner_text("#two"))
                page.goto(f"{s.base}/#settings/security")
                page.click("[data-name-wait='film.example.org'] button >> nth=0")
                page.wait_for_selector("[data-sec-names] .hb-chip:has-text('film.example.org')")
                other.click("#again")
                other.wait_for_selector("[data-nav]")
                c.check("G5 allowed by one click, the other window goes on", other.locator("[data-nav]").count() == 1)
                page.fill("[data-sec-keys] form input", "Skript")
                page.select_option("[data-sec-keys] form select", "work")
                page.click("[data-sec-keys] form button")
                page.wait_for_selector("[data-key-new] code")
                fresh = page.inner_text("[data-key-new] code")
                c.check("G6 a key made by clicking works, with ready commands", Program(s, fresh)("status")["code"] == 200 and fresh in page.inner_text("[data-sec-keys]").split("claude mcp add")[1] and "/api/ext/v1/status" in page.inner_text("[data-sec-keys]"), fresh[:8])
                shot("security")
                page.reload()
                page.wait_for_selector("[data-key='Skript']")
                c.check("G7 after a reload it is not shown any more", fresh not in page.content() and page.locator("[data-key-new]").count() == 0)
                row = page.locator("[data-key='Skript'] button")
                row.click()
                row.click()
                page.wait_for_selector("[data-key='Skript']", state="detached")
                c.check("G8 removed by two clicks, and dead", Program(s, fresh)("status")["code"] == 401)
                c.check("G9 no error in the pages", not wrong, wrong)
                b.close()
        c.check("H1 sources and originals are as they were", all(sha(p) == x for p, x in before.items()), [p for p, x in before.items() if sha(p) != x])
    finally:
        s.stop()
    return c.done()


if __name__ == "__main__":
    sys.exit(main())
