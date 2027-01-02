"""What is known about languages: their letters, and what may be put right in a text that was read from pictures. No dictionary is needed –
the network has seen the words of these languages, and a film says most of its names and words more than once."""
import re
from collections import Counter

OWN = {"cze": "áčďéěíňóřšťúůýž", "slo": "áäčďéíĺľňóôŕšťúýž", "eng": "", "pol": "ąćęłńóśźż", "ger": "äöüß", "hun": "áéíóöőúüű", "fre": "àâæçéèêëîïôœùûüÿ", "spa": "áéíñóúü", "ita": "àèéìíîòóùú",
       "por": "áâãàçéêíóôõúü", "rum": "ăâîșț", "hrv": "čćđšž", "bos": "čćđšž", "slv": "čšž", "swe": "åäöé", "dan": "æøåé", "nor": "æøåéòô", "nob": "æøåéòô", "nno": "æøåéòô", "fin": "äöå", "dut": "éèëïóöü", "tur": "çğıöşüâî",
       "est": "äöõüšž", "lav": "āčēģīķļņšūž", "lit": "ąčęėįšųūž", "ice": "áðéíóúýþæö", "cat": "àçèéíïòóúü", "glg": "áéíñóúü", "baq": "ñç", "gle": "áéíóú", "wel": "âêîôûŵŷäëïöü", "alb": "çë", "ltz": "äéëüö"}
GUESTS = "éèüöäáíóçñ"                        # of names and borrowed words, in every language
SIGNS = " 0123456789.,!?:;-–'\"„()[]/&%#*+=$€£@♪♫¿¡«»°§~<>_"
LOW_QUOTES = ("cze", "slo", "ger", "pol", "hun", "hrv", "bos", "slv", "rum", "est", "lav", "lit", "ice")       # „like this“
SURE = 0.8                                   # a word whose every letter is surer than this can be a model for others
ALIKE = ["il1Ií!|ľĺlìîïı", "oO0óöôòõő", "aáäàâãå", "eéěèêëę", "uúůüùûű", "yýÿ", "cčćç", "rřŕ", "sšśş5", "zžźż", "nňńñ", "tťț", "dďđ", "lľĺł", "gğ9", "b6", "B8", "S5$", "Z2", "G6", ".,", ":;", "-–", "'\"", "mnr", "vwy", "hb", "fí", "cec"]


def weights(alphabet, lang):
    """How likely every letter of the alphabet is in a language: strange ones need a much clearer picture. None = the language is not known."""
    if lang not in OWN:
        return None
    own = OWN[lang] + OWN[lang].upper() + ("İ" if lang == "tur" else "")
    out = []
    for c in alphabet:
        if c in SIGNS or c.lower() in "abcdefghijklmnopqrstuvwxyz" and c not in "İı" or c in own or c in "ťďľ":      # see polish
            out.append(1.0)
        else:
            out.append(0.1 if c.lower() in GUESTS else 0.02)
    if lang not in ("spa", "cat", "glg"):
        out = [0.05 if c in "¿¡" else w for c, w in zip(alphabet, out)]
    return out


SHORT = r"(?!bs?\b|td\b|gbt)"                  # lbs., ltd. and lgbt begin with a small l
# what stands in front of the last -ťte of an imperative (pusťte, vraťte, zaplaťte, odleťte, chyťte, krouťte …); Charlotte, baguette or latte have nothing like that
COMMANDS = re.compile(r"(?:s|[bktv]r[aá]|pl[aá]|ml[aá]|zla|kro|(?:^|po|vy|pro)c[ií]|sv(?:[ií]|ie|ě)|(?:za|pod|roz)nie?|(?:^|do|při|pri|vy|po|z)n[uú]|kr(?:ou|u|ú)|rmou|chy|sy|"
                      r"^(?:ne)?(?:od|při|pri|vy|po|za|pře|pre|do|na|u|roz|s|vz)?le)$")
LOW = "a-zßàáâãäåæçèéêëìíîïðñòóôõöøùúûüýþăąāćčďđēėęěğģīįıķĺľłļńňņőōœŕřśšşșťţțūůűųźžż"
UP = "A-ZÀÁÂÃÄÅÆÇÈÉÊËÌÍÎÏÐÑÒÓÔÕÖØÙÚÛÜÝÞĂĄĀĆČĎĐĒĖĘĚĞĢĪĮİĶĹĽŁĻŃŇŅŐŌŒŔŘŚŠŞȘŤŢȚŪŮŰŲŹŽŻ"


def polish(text, lang=""):
    """Mistakes that are certain from the letters around."""
    t = re.sub(r"[ \u00a0]+", " ", text).strip()
    own = OWN.get(lang, "ťďľ")
    for a, b in (("ť", "t'"), ("ď", "d'"), ("ľ", "l'")):       # an apostrophe after t is drawn like a hook
        if a not in own:                                      # a Slovak kráľ in a Czech film keeps it: nothing is left out behind the last letter
            t = re.sub(a + (rf"(?=[{LOW}{UP}])" if a == "ľ" and lang == "cze" else ""), b, t.replace(a + "'", b))
    t = re.sub(rf"(?<=[{LOW}])(?<!Mc)(?<!Mac)I(?=[{LOW}])", "l", t)
    t = re.sub(rf"(?<![{LOW}{UP}])(?=[il]*[{UP}][il]*[{UP}])[{UP}il]{{3,}}(?![{LOW}{UP}])", lambda m: m.group()[0] + m.group()[1:].replace("i", "I") if m.group()[0] == "i" else m.group().replace("l", "I").replace("i", "I"), t)      # GIGi, UTl; not iPHONE
    t = re.sub(rf"(?<![{LOW}{UP}'’])([{UP}])I(?=[{LOW}])", r"\1l", t)
    t = re.sub(r"(?<=\d)[oO](?=[\d:.,]*\d)|(?<=\d[:.,])[oO](?=\d)", "0", t)
    t = re.sub(r"(?<=\d)[lI](?=\d)", "1", t)
    t = re.sub(rf"(?<=[{LOW}])0(?=[{LOW}])", "o", t)
    t = t.replace("''", '"').replace(",,", "„" if lang in LOW_QUOTES else '"')
    if lang in LOW_QUOTES:
        t = re.sub("„([^„\"]*)\"", "„\\1“", t)
    if lang in ("cze", "slo"):                                # no word begins with these, "It…", "Ind…", "Ir…" do
        t = re.sub(rf"(?<![{LOW}{UP}'’])l{SHORT}(?=[dfgmrt]|n[bcčdďfghjklmnpqrřsštťvwxzž])", "I", t)
    if lang and lang != "eng":                                # l' stands only in front of a vowel or h: Italkou was read as l'talkou
        t = re.sub(rf"(?<![{LOW}{UP}])l['’](?=[bcdfgjklmnpqrstvwxz][{LOW}]{{2}})", "I", t)
    if lang == "eng":
        t = re.sub(r"(?<![A-Za-z'’])A(?:Il|lI|II)(?![A-Za-z])", "All", t)
        t = re.sub(r"(?<![A-Za-z'’])(?<!\d )(?<!\d)l(?=(?:['’](?:m|ll|ve|d|s)\b)|(?![A-Za-z'’]))", "I", t)           # not 2 l
        t = re.sub(rf"(?<![A-Za-z'’])l{SHORT}(?=[bcdfghjkmnpqrstvxz])", "I", t)
    return t


def hooks(text, sure, lang):
    """The hook of ť is easily lost in front of another t: a doubtful -tte at the end of a Czech or Slovak imperative is -ťte (Vraťte, Pusťte). Other words stay, and in doubt."""
    if lang not in ("cze", "slo"):
        return text, sure
    out, sure = list(text), list(sure)
    for m in re.finditer(r"(?<=[^\W\d_])t(?=te(?![^\W\d_]))", text):
        if sure[m.start()] < 0.9 and COMMANDS.search(re.search(r"[^\W\d_]*$", text[:m.start()]).group().lower()):
            out[m.start()], sure[m.start()] = "ť", max(SURE, sure[m.start()])
    return "".join(out), sure


def _parts(text):
    """[(from, to)] of the words of a text."""
    return [(m.start(), m.end()) for m in re.finditer(r"[^\W\d_]+(?:['’][^\W\d_]+)?", text)]


class Film:
    """Words of a film that were read without a doubt help with those that were not."""

    def __init__(self, rows):
        """rows: [(text, [how sure of every letter])]"""
        self.known = {}                                       # word in small letters → Counter of how it was written
        for text, sure in rows:
            for a, b in _parts(text):
                if b - a > 2 and min(sure[a:b]) >= SURE:
                    self.known.setdefault(text[a:b].lower(), Counter())[text[a:b]] += 1
        self.pairs = {}
        for group in ALIKE:
            for c in group:
                self.pairs.setdefault(c, set()).update(group)

    def count(self, word):
        return sum(self.known.get(word.lower(), {}).values())

    def help(self, text, sure):
        """(text, sure) with doubtful words replaced by those the film knows: the same letters except the doubtful ones, which look alike."""
        out, sure = list(text), list(sure)
        for a, b in _parts(text):
            w = text[a:b]
            if b - a < 3 or min(sure[a:b]) >= SURE or self.count(w) >= 2:
                continue
            best = None
            for k in range(a, b):
                if sure[k] >= SURE:
                    continue
                for c in self.pairs.get(text[k].lower(), set()) | self.pairs.get(text[k], set()):
                    new = (w[:k - a] + c + w[k - a + 1:]).lower()
                    n = self.count(new)
                    if c.lower() != text[k].lower() and n >= 2 and n > 3 * self.count(w) and (best is None or n > best[0]):
                        best = (n, k, new)
            if best:
                _n, k, new = best
                usual = self.known[new].most_common(1)[0][0][k - a]      # as the film writes it
                out[k], sure[k] = usual.upper() if w[:k - a].isupper() and w[k - a + 1:].isupper() else usual, SURE
        return "".join(out), sure
