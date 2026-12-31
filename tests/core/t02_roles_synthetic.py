"""t02 – commentary and AD on a synthetic file with known roles: frozen desktop app 0.35.0-dev.1 × core × new desktop
app × command line × tools/track_roles.py. Everything must give the same roles, flags, numbers and sentences."""
import json
import os
import subprocess
import sys

from tfcheck import REPO, Checker, args, cli, ensure_roles_media, load_suite, make_app, ref_legacy

from trackforge_core.context import Ctx
from trackforge_core.roles import analyze_file
from trackforge_core.texts import confidence_text, reason_text

EXPECTED = {
    0: ("main", "-", False, False),
    1: ("same", "vysoká", False, False),
    2: ("ad", "vysoká", True, True),
    3: ("commentary", "jistá", False, True),
    4: ("same", "vysoká", True, False),
    5: ("other", "střední", False, False),
    6: ("main", "-", False, False),
    7: ("ad", "jistá", False, True),
}


def main():
    a = args(__doc__)
    c = Checker("t02_roles_synthetic")
    media = os.path.join(ensure_roles_media(a.work), "roles.mkv")
    ref = ref_legacy(a)
    if not ref:
        c.skip("A reference", "frozen desktop app not available (--ref)")
        return c.done()
    old = make_app(load_suite(ref, "tf_ref"))
    new = make_app(load_suite(os.path.join(REPO, "legacy", "TrackForge.py"), "tf_new"))

    t_old, r_old = old.roles_analyze_file(media, True)
    t_new, r_new = new.roles_analyze_file(media, True)
    tracks, r_core, _dur = analyze_file(Ctx(), media)

    c.check("A1 frozen app: same tracks as the new app (get_tracks)", t_old == t_new, f"{t_old} != {t_new}")
    for i, (role, conf, mism, prop) in EXPECTED.items():
        r = r_old.get(i, {})
        c.check(f"B{i} frozen app gives the known answer for track {i} ({role}, {conf})",
                (r.get("role"), r.get("confidence"), r.get("mismatch"), r.get("propose")) == (role, conf, mism, prop),
                f"{r.get('role')} {r.get('confidence')} {r.get('mismatch')} {r.get('propose')} – {r.get('reason')}")
    keys = ("role", "confidence", "reason", "label", "audio", "mismatch", "propose")
    for i in sorted(r_old):
        ro, rn = r_old[i], r_new.get(i, {})
        c.check(f"C{i} new app = frozen app for track {i} (role, confidence, sentence, flags)",
                all(ro.get(k) == rn.get(k) for k in keys), f"\n  old {[ro.get(k) for k in keys]}\n  new {[rn.get(k) for k in keys]}")
        rc = r_core[i]
        core_cs = (rc["role"], confidence_text(rc["confidence"]), reason_text(rc), rc["label"], rc["audio"], rc["mismatch"], rc["propose"])
        c.check(f"D{i} core (codes → Czech texts) = frozen app for track {i}", core_cs == tuple(ro.get(k) for k in keys),
                f"\n  core {core_cs}")
    rc, data, err = cli("roles", media)
    ok = rc == 0 and data and data.get("ok") and len(data["files"]) == 1
    c.check("E1 command line roles: JSON, exit code 0", ok, err[-300:])
    if ok:
        by = {t["idx"]: t for t in data["files"][0]["tracks"]}
        same = all(by[i]["role"] == r_core[i]["role"] and by[i]["confidence"] == r_core[i]["confidence"]
                   and by[i]["propose_remove"] == r_core[i]["propose"] and by[i]["mismatch"] == r_core[i]["mismatch"]
                   and by[i]["metrics"] == r_core[i]["metrics"] for i in r_core)
        c.check("E2 command line = core (roles, flags, numbers)", same)
        c.check("E3 JSON fields: tool, version, schema, text in Czech", data["tool"] == "trackforge_core" and data["schema"] == 1
                and "a zvuk to potvrzuje" in by[3]["text"])
        rc2, data2, _ = cli("--lang", "en", "roles", "--no-audio", media)
        by2 = {t["idx"]: t for t in data2["files"][0]["tracks"]} if data2 else {}
        c.check("E4 --no-audio: labels only (commentary track 3 by label), English text",
                rc2 == 0 and by2.get(3, {}).get("confidence") == "by_label" and "labeled as commentary" in by2.get(3, {}).get("text", ""))
    r = subprocess.run([sys.executable, os.path.join(REPO, "tools", "track_roles.py"), media], capture_output=True)
    out = r.stdout.decode("utf-8", "ignore")
    c.check("F1 tools/track_roles.py (wrapper over the core) prints the same verdicts",
            r.returncode == 0 and out.count("SMAZAT?") == 3 and out.count("POZOR") == 1 and "popis pro nevidomé" in out, out[-600:])
    with open(os.path.join(a.work, "t02_roles.json"), "w", encoding="utf-8") as fh:
        json.dump({str(i): r_core[i] for i in r_core}, fh, ensure_ascii=False, indent=1)
    return c.done()


if __name__ == "__main__":
    sys.exit(main())
