"""t29 – look and texts of the web application, read from the files (0.36.0-dev.1).

A  colours only in the themes: no colour in the pages, styles or icons, every theme knows the same names, none is missing
B  contrast of texts and controls in every theme
C  texts: the same keys and places to fill in both languages, no text missing, none forgotten
D  icons, and nothing from the internet"""
import glob
import json
import os
import re

from webcheck import REPO, Checker, args

WEB = os.path.join(REPO, "web")
COLOUR = re.compile(r"(?<![&\w/-])#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})\b(?!;?\w)|(?:rgba?|hsla?|oklch)\((?!var\()", re.I)
PALETTE = re.compile(r"\b(?:bg|text|border|ring|from|to|via|fill|stroke|divide|outline|shadow|accent|decoration|placeholder)-(?:slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|"
                     r"green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose|white|black)(?:-\d+)?\b")
NAMED = re.compile(r"(?:color|background|fill|stroke|border[a-z-]*)\s*[:=]\s*[\"']?(?:white|black|red|green|blue|gray|grey|yellow|orange|navy|silver)\b", re.I)
# parts of security.py that belong to the workers of HB Cluster; TrackForge has none
WORKERS = re.compile(r"sec_log_(wk_|appr_|keys_|id_)")


def read(*p):
    with open(os.path.join(REPO, *p), encoding="utf-8-sig") as fh:
        return fh.read()


def luminance(rgb):
    v = [(x / 255) / 12.92 if x / 255 <= 0.04045 else ((x / 255 + 0.055) / 1.055) ** 2.4 for x in rgb]
    return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]


def contrast(a, b):
    x, y = sorted((luminance(a), luminance(b)), reverse=True)
    return (x + 0.05) / (y + 0.05)


def over(top, alpha, base):
    return tuple(t * alpha + b * (1 - alpha) for t, b in zip(top, base))


def main():
    args(__doc__)
    c = Checker("t29_look")
    pages = [p for p in glob.glob(os.path.join(WEB, "**", "*.*"), recursive=True) if os.sep + "vendor" + os.sep not in p and p.endswith((".js", ".html", ".css"))]
    themes = sorted(p for p in pages if os.sep + "themes" + os.sep in p)
    code = {p: read(p) for p in pages if p not in themes and not p.endswith("locales.js")}

    # --- A
    bad = []
    for p, s in code.items():
        for n, line in enumerate(s.splitlines(), 1):
            for rx in (COLOUR, PALETTE, NAMED):
                m = rx.search(line)
                if m and "//" not in line[:m.start()].strip()[:2]:
                    bad.append(f"{os.path.relpath(p, WEB)}:{n} {m.group(0)}")
    c.check(f"A1 no colour outside of the themes ({len(code)} files)", not bad, bad[:20])
    known = {os.path.basename(p): dict(re.findall(r"--ui-([a-z0-9-]+):\s*(\d+ \d+ \d+);", read(p))) for p in themes}
    first = next(iter(known.values()))
    c.check(f"A2 every theme knows the same names ({', '.join(known)}: {len(first)})", all(set(k) == set(first) for k in known.values()) and len(first) >= 40)
    used = set(re.findall(r"--ui-([a-z0-9-]+)", "".join(code.values())))
    conf = read("tailwind.config.js")
    config = set(re.findall(r"v\('([a-z0-9-]+)'\)", conf)) | {f + x for f in re.findall(r"family\('([a-z]+)'\)", conf) for x in ("", "-hi", "-line", "-text", "-tint")}
    c.check("A3 no name without a colour", (used | config) <= set(first), sorted((used | config) - set(first)))
    c.check("A4 no colour without a use", set(first) <= used | config, sorted(set(first) - used - config))

    # --- B
    for name, t in known.items():
        v = {k: tuple(int(x) for x in s.split()) for k, s in t.items()}
        rows = [(f"{a} on {b}", contrast(v[a], v[b]), 4.5) for a in ("strong", "text", "soft", "mute") for b in ("bg", "card", "well", "deep", "raise")]
        rows += [(f"{f}-text on {b}", contrast(v[f + "-text"], v[b]), 4.5) for f in ("accent", "ok", "warn", "bad") for b in ("card", "well", "bg")]
        # labels: text of a family on its own tint laid over a card
        rows += [(f"{f}-text on its tint", contrast(v[f + "-text"], over(v[f + "-tint"], 0.6, v["card"])), 4.5) for f in ("accent", "ok", "warn", "bad")]
        # bold labels of buttons, borders of controls, icons
        rows += [(f"on-accent on {b}", contrast(v["on-accent"], v[b]), 3.0) for b in ("accent", "ok", "bad")]
        rows += [(f"{f}-line on card", contrast(v[f + "-line"], v["card"]), 3.0) for f in ("accent", "ok", "warn", "bad")]
        rows += [("faint on card", contrast(v["faint"], v["card"]), 3.0), ("on-bright on warn-line", contrast(v["on-bright"], v["warn-line"]), 4.5)]
        low = [f"{n} {x:.2f} < {m}" for n, x, m in rows if x < m]
        c.check(f"B1 {name}: {len(rows)} pairs of colours are readable", not low, low)

    # --- C
    raw = read("web", "locales.js")
    texts = json.loads(raw[raw.index("{"):raw.rindex("}") + 1])
    en, cs = texts["en"], texts["cs"]
    c.check(f"C1 the same keys in both languages ({len(en)})", list(en) == list(cs), sorted(set(en) ^ set(cs)))
    places = [k for k in en if sorted(set(re.findall(r"\{\d\}", en[k]))) != sorted(set(re.findall(r"\{\d\}", cs.get(k, ""))))]
    c.check("C2 the same places to fill", not places, places)
    c.check("C3 no empty text", not [k for d in (en, cs) for k in d if not d[k].strip()])
    every = "".join(code.values()) + "".join(read(p) for p in glob.glob(os.path.join(REPO, "trackforge_web", "*.py")) if not p.endswith("runner.py"))
    want = set(re.findall(r"(?:\bt|TF\.t|tr|say)\(\s*['\"]([a-z][a-z0-9_]+)['\"]\s*[,)]", every))
    counted = set(re.findall(r"\btr?n\(\s*['\"]([a-z0-9_]+)['\"]\s*,", every))
    want = {k for k in want if not WORKERS.match(k)}
    c.check("C4 no text missing", want <= set(en) and all(f"{k}_{n}" in en for k in counted for n in (1, 2, 5)), sorted(want - set(en)) + [k for k in counted if f"{k}_1" not in en])
    quoted = set(re.findall(r"['\"]([a-z][a-z0-9_]+)['\"]", every)) | want
    built = tuple(set(re.findall(r"['\"`]([a-z][a-z0-9_]*_|onb_step|dub_how)(?:['\"]\s*\+|\$\{)", every)))       # keys put together while running
    idle = [k for k in en if k not in quoted and not k.startswith(built) and re.sub(r"_[125]$", "", k) not in counted | quoted]
    c.check("C5 no forgotten text", not idle, idle)
    wrong = [k for k in cs if re.search(r"\b(klikni|vyber|zadej|zkontroluj|otevři|spusť|můžeš|máš|chceš)\b", cs[k], re.I)]
    c.check("C6 Czech texts address the user formally", not wrong, wrong)

    page = read("web", "pages", "tools.js")
    tools = re.findall(r"\['([a-z0-9]+)', '[a-z-]+'\]", page[page.index("const CARDS"):page.index("const ICON")])
    deep = re.findall(r"'([a-z]+)'", re.search(r"DEEP = \[([^\]]+)\]", page).group(1))
    need = [f"tool_{x}{y}" for x in tools for y in ("", "_d")] + [f"{a}{x}{b}" for x in deep for a, bs in (("deep_", ("_1", "_2", "_5", "_b")), ("bpl_wait_", ("",)), ("bst_wait_", ("",))) for b in bs]
    need += [f"tool_{x}_h" for x in re.findall(r"^    \"([a-z0-9]+)\": \{", read("trackforge_web", "bench.py"), re.M)]
    c.check(f"C7 every tool has its texts ({len(tools)} tools)", len(tools) > 15 and len(deep) > 3 and set(need) <= set(en), sorted(set(need) - set(en)))

    # --- D
    icons = set(re.findall(r"^\s*['\"]?([a-z0-9-]+)['\"]?:\s*['\"`]<", read("web", "icons.js"), re.M))
    named = set(re.findall(r"(?<![:\w-])(?:icon|n)=\"([a-z][a-z0-9-]*)\"", every)) | set(re.findall(r"\bicon:\s*'([a-z0-9-]+)'", every)) | set(re.findall(r"\bico\('([a-z0-9-]+)'", every))
    c.check(f"D1 every icon exists ({len(icons)})", named - {"true", "icon"} <= icons, sorted(named - icons))
    out = [m for p, s in code.items() for m in re.findall(r"(?:src|href|url|fetch|import)\s*[=(]\s*['\"`]?(https?://[^'\"`)\s]+)", s) if not m.startswith("https://github.com/maseklab/")]
    c.check("D2 no file from the internet, only links to the project", not out, out)
    return c.done()


if __name__ == "__main__":
    raise SystemExit(main())
