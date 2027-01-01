"""Draws made-up lines the way discs have them: many fonts, sizes of DVD and Blu-ray, few shades, letters eaten by their outline, squeezed for
16:9. Then they go the same way as pictures of real captions (trackforge_core/ocr/lines.py)."""
import functools
import os
import subprocess
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(os.path.dirname(HERE))]
import text as T  # noqa: E402
from trackforge_core.ocr import lines as L  # noqa: E402

FAMILIES = {"Liberation Sans": 20, "TeX Gyre Heros": 7, "FreeSans": 7, "Liberation Sans Narrow": 2.5, "TeX Gyre Heros Cn": 1, "DejaVu Sans": 7, "Roboto": 5, "Open Sans": 6, "Source Sans 3": 4, "Fira Sans": 4, "Inter": 3, "DM Sans": 2,
            "Montserrat": 1.5, "Poppins": 1, "Carlito": 5, "Gillius ADF": 2, "Gillius ADF No2": 1, "Latin Modern Sans": 2, "TeX Gyre Adventor": 1, "Comic Relief": 1, "Liberation Serif": 3, "Caladea": 1, "Gelasio": 1, "Bitstream Charter": 0.7,
            "DejaVu Serif": 1, "FreeSerif": 1, "TeX Gyre Termes": 1, "TeX Gyre Schola": 0.5, "Bitter": 0.5, "Lora": 0.5, "DejaVu Sans Mono": 1, "Liberation Mono": 1, "Latin Modern Roman": 0.5, "Noto Sans": 6, "Lato": 3, "Ubuntu": 2, "Cantarell": 1.5,
            "Tahoma": 4, "Tiresias PCfont Z": 2, "Tiresias Signfont": 1.5, "Cabin": 1.5, "Nunito": 1, "PT Sans": 3, "Arimo": 3, "Noto Sans Display": 1, "Hind": 1, "Libre Franklin": 2, "Asap": 1, "Signika": 1, "Mukta": 0.5, "Work Sans": 1, "Karla": 0.5, "Rubik": 1,
            "IBM Plex Sans": 1.5, "Barlow": 1, "Overpass": 1, "Jost": 1.5, "Archivo": 1, "Oxygen": 0.5, "Exo 2": 0.5, "Titillium Web": 0.7, "Encode Sans": 0.7, "Universalis ADF Std": 1.5, "Verana Sans": 2, "Ikarius ADF Std": 1, "Go": 1, "Play": 0.5, "Andika": 1, "Hack": 0.5, "Clear Sans": 2, "Dosis": 0.5, "Quicksand": 0.5, "B612": 1, "National Park": 0.5, "Tiresias Infofont": 2, "Tiresias PCfont": 2, "Tiresias Infofont Z": 1,
            "Tiresias Keyfont": 0.3, "Tiresias LPfont": 1, "Nimbus Sans": 6, "Nimbus Sans Narrow": 1, "Nimbus Roman": 1, "URW Gothic": 1, "Droid Sans Fallback": 0.0, "M+ 1c": 0.5, "M+ 2p": 0.5, "Charis SIL": 0.5, "Cousine": 0.5, "Tinos": 1, "Noto Serif": 1, "Noto Sans UI": 1, "Gillius ADF Std": 1}
STYLES = {"Regular": 6, "Book": 6, "Roman": 6, "Medium": 4, "Bold": 5, "SemiBold": 3, "Semibold": 3, "DemiBold": 3, "Demi": 3, "Demi Bold": 3, "Italic": 3, "Oblique": 3, "Medium Italic": 1, "Bold Italic": 2, "Bold Oblique": 2, "BoldOblique": 2, "BoldItalic": 2,
          "SemiBold Italic": 1, "Book Italic": 2, "10 Regular": 3, "10 Bold": 2, "10 Oblique": 2, "Condensed": 1, "Condensed Bold": 1, "Semi Bold": 3, "ExtraBold": 0.5, "Light": 0.4, "Normal": 5, "Heavy": 1.5, "normal": 4, "Semi-Bold": 3, "SemiBold Oblique": 1, "Text": 3, "Condensed Regular": 1}


def fonts(more):
    """[(path, number in the file, weight, family, style, letters)] of the installed fonts and those in the folder `more` that know all the letters
    that matter."""
    from fontTools.ttLib import TTFont
    out = subprocess.run(["fc-list", "--format", "%{file}\t%{index}\t%{family[0]}\t%{style[0]}\n"], capture_output=True, text=True).stdout
    rows = [r.split("\t") for r in out.splitlines()]
    extra = subprocess.run(["fc-scan", "--format", "%{file}\t%{index}\t%{family[0]}\t%{style[0]}\n", more], capture_output=True, text=True).stdout
    rows += [r.split("\t") for r in extra.splitlines()]
    some, seen = {}, set()
    for p, i, fam, sty in rows:
        if fam in FAMILIES and sty in STYLES and p.lower().endswith((".ttf", ".otf", ".ttc")) and int(i) < 100 and (fam, sty) not in seen:
            seen.add((fam, sty))
            some.setdefault(fam, []).append((p, int(i), STYLES[sty], sty))
    need = set("aábcčdďeéěfghiíjklmnňoópqrřsštťuúůvwxyýzžAÁBCČDĎEÉĚFGHIÍJKLMNŇOÓPQRŘSŠTŤUÚŮVWXYÝZŽ0123456789.,!?:-–'\"()")
    done = []
    for fam, files in some.items():
        good = []
        for p, i, w, sty in files:
            try:
                f = TTFont(p, fontNumber=i, lazy=True)
                have = set(map(chr, f.getBestCmap()))
                f.close()
            except Exception:
                continue
            if need <= have:
                good.append((p, i, w, sty, frozenset(have)))
        total = sum(g[2] for g in good)
        done += [(p, i, FAMILIES[fam] * w / total, fam, sty, have) for p, i, w, sty, have in good]
    return done


@functools.lru_cache(maxsize=600)
def face(path, index, size):
    return ImageFont.truetype(path, size, index=index, layout_engine=ImageFont.Layout.BASIC)


@functools.lru_cache(maxsize=2000)
def small_of(path, index):
    f = face(path, index, 400)
    a, b = f.getbbox("x", anchor="ls"), f.getbbox("H", anchor="ls")
    return -a[1] / 400, -b[1] / 400


class Drawer:
    def __init__(self, words, more, seed=0):
        self.f = fonts(more)
        w = np.array([x[2] for x in self.f])
        self.k = np.cumsum(w / w.sum())
        self.words, self.r = words, np.random.default_rng(seed)
        self.notes = [x for x in self.f if "♪" in x[5] and "♫" in x[5]]

    def font(self):
        return self.f[int(np.searchsorted(self.k, self.r.random()))]

    def raw(self, text, font, size, track=0.0, slant=0.0):
        """Coverage of the text at its own size, the row of the baseline"""
        f = face(font[0], font[1], size)
        up, down = int(size * 1.15) + 4, int(size * 0.42) + 4
        other = None
        x, at = 4.0, []
        for c in text:
            g = f
            if c not in font[5] and c != " ":
                other = other or face(self.notes[0][0], self.notes[0][1], size)
                g = other
            at.append((x, c, g))
            x += g.getlength(c) + track
        img = Image.new("L", (int(x) + int(size * 0.5) + 8, up + down), 0)
        d = ImageDraw.Draw(img)
        if track or other is not None:
            for x, c, g in at:
                if c != " ":
                    d.text((x, up), c, fill=255, font=g, anchor="ls")
        else:
            d.text((4, up), text, fill=255, font=f, anchor="ls")
        if slant:
            img = img.transform(img.size, Image.Transform.AFFINE, (1, slant, -slant * up, 0, 1, 0), Image.Resampling.BILINEAR)
        return np.asarray(img, np.float32) / 255, up

    def blur(self, x, s):
        k = np.exp(-0.5 * (np.arange(-2, 3) / max(s, 1e-3)) ** 2)
        k /= k.sum()
        x = sum(k[i + 2] * np.roll(x, i, 0) for i in range(-2, 3))
        return sum(k[i + 2] * np.roll(x, i, 1) for i in range(-2, 3))

    def sample(self, most=34):
        """(picture HEIGHT × width, text)"""
        r = self.r
        drawn, want = T.line(self.words, r, most)
        font = self.font()
        xh, ch = small_of(font[0], font[1])
        dvd = r.random() < 0.45
        small = r.uniform(9.5, 15) if dvd else r.uniform(15, 34)
        size = max(8, int(round(small / xh)))
        small = xh * size
        italic = "Ital" in font[4] or "Obli" in font[4]
        img, base = self.raw(drawn, font, size, r.uniform(-0.03, 0.09) * size if r.random() < 0.3 else 0.0, r.uniform(0.14, 0.24) if not italic and r.random() < 0.05 else 0.0)
        if dvd and r.random() < 0.4:                         # squeezed for a wide picture
            k = r.uniform(0.7, 0.97)
            img = img @ L.weights(img.shape[1], int(img.shape[1] * k), k, 0.0).T
        elif r.random() < 0.15:
            k = r.uniform(0.88, 1.12)
            img = img @ L.weights(img.shape[1], int(img.shape[1] * k), k, 0.0).T
        q = r.random()
        if q < 0.55:                                         # thinner or thicker by a part of a pixel
            g, t = self.blur(img, r.uniform(0.4, 0.75)), r.uniform(0.08, 0.5)
            img = np.clip((g - t) / r.uniform(0.25, 1.0 - t), 0, 1)
        elif q < 0.65:
            img = self.blur(img, r.uniform(0.4, 0.8))
        q = r.random()
        if dvd:
            if q < 0.55:
                a, b, m = r.uniform(0.15, 0.4), r.uniform(0.6, 0.85), r.uniform(0.35, 0.7)
                img = np.where(img > b, 1.0, np.where(img > a, m, 0.0)).astype(np.float32)
            elif q < 0.85:
                img = (img > r.uniform(0.3, 0.6)).astype(np.float32)
        elif q < 0.5:
            n = int(r.integers(4, 16))
            img = np.round(img * n) / n
        if r.random() < 0.03:
            img = np.maximum(img, (r.random(img.shape) < 0.002) * r.uniform(0.3, 1.0)).astype(np.float32)
        rows = np.nonzero((img > 0.3).any(axis=1))[0]
        if not len(rows):
            return None
        top, bottom = int(rows[0]), int(rows[-1]) + 1
        guess = small * float(np.exp(r.normal(0, 0.055)))
        if want.upper() == want and want.lower() != want and r.random() < 0.4:
            guess = ch * size * float(np.exp(r.normal(0, 0.05)))         # a film all in capitals
        if r.random() < 0.05:                                # what the lines above and below leave in it
            other, _b = self.raw(T.line(self.words, r, most)[0], font, size)
            w = min(img.shape[1], other.shape[1])
            k = int(1.05 * size + r.uniform(0, 0.4) * size) * (1 if r.random() < 0.5 else -1)
            o = np.zeros_like(img)
            if 0 < k < len(img):
                o[k:, :w] = other[:len(img) - k, :w]
            elif 0 < -k < len(img):
                o[:k, :w] = other[-k:, :w]
            keep = np.zeros(len(img), bool)
            keep[max(0, top - 2):bottom + 2] = True
            img = np.maximum(img, o * keep[:, None])
        cols = np.nonzero((img > 0.3).any(axis=0))[0]
        row = L.Row(img, base, 0, int(cols[0]), int(cols[-1]) + 1)
        return L.normal(row, guess, base + r.normal(0, 0.06) * small), want
