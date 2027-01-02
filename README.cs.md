<h1 align="center">TrackForge</h1>

<p align="center">
  <b>Synchronizace, skládání a úklid stop v MKV.</b><br/>
  Přidejte k nejlepšímu obrazu, jaký máte, dabing a titulky z jiné verze stejného filmu – srovnané, ověřené a uklizené.
</p>

<p align="center">
  <a href="https://github.com/maseklab/trackforge/actions/workflows/tests.yml"><img src="https://github.com/maseklab/trackforge/actions/workflows/tests.yml/badge.svg?branch=main" alt="Testy"></a>
  <a href="https://github.com/maseklab/trackforge/releases/latest"><img src="docs/badges/release.svg" alt="Poslední vydání"></a>
  <a href="#instalace"><img src="docs/badges/platforms.svg" alt="Platformy: Windows, Linux"></a>
  <a href="THIRD-PARTY-NOTICES.md"><img src="docs/badges/tools.svg" alt="Verze nástrojů"></a>
  <a href="LICENSE"><img src="docs/badges/license.svg" alt="Licence MIT"></a>
  <a href="https://ko-fi.com/maseklab"><img src="docs/badges/kofi-cs.svg" alt="Ko-fi"></a>
</p>

<p align="center">
  <a href="README.md">English</a> · <b>Česky</b> ·
  <a href="#instalace">Instalace</a> ·
  <a href="docs/cs/tags.md">Tagy MKV</a> ·
  <a href="docs/cs/core.md">Jádro a příkazová řádka</a> ·
  <a href="CHANGELOG.md">Historie změn</a>
</p>

---

> **Stav:** program je desktopová aplikace pro Windows ([`legacy/`](legacy/)) a příkazová řádka. Okno je zatím **jen česky**,
> příkazová řádka umí česky i anglicky. Nová aplikace v obou jazycích přijde s verzí 0.36.0,
> vývojovou verzi jde vyzkoušet už teď [v Dockeru](docs/cs/web.md) i [ve Windows](docs/cs/windows.md).

## Co je TrackForge?

Máte film s nejlepším obrazem, jaký jste sehnali, a jinou verzi stejného filmu se zvukem nebo titulky, které chcete
(český dabing, vynucené titulky…). TrackForge vezme stopy z druhé verze, srovná je s první a přidá je jako nové
stopy. Obraz ani původní stopy se znovu nepřevádějí.

- **Automatická synchronizace:** posun najde porovnáním společné zvukové stopy (nebo ruchů, nebo střihů v obraze).
- **Rozdílné snímkování:** pozná PAL zrychlení (25 fps) proti 23,976 / 24 fps a přidaný zvuk natáhne.
- **Kontroluje vlastní výsledek:** hotovou synchronizaci změří po celé délce filmu a nepotvrzený výsledek odmítne.
- **Opraví dabing, který plave nebo skáče:** stopu AC-3 nebo E-AC-3 srovná bez převodu, po celých rámcích v tichých místech.
- **Rozdílné sestřihy:** pozná skok v posunu (chybějící scéna, jiné logo) místo toho, aby vydal špatný výsledek.
- **Role stop:** komentáře a zvukový popis pro nevidomé pozná porovnáním zvuku s hlavní stopou, u titulků pozná vynucené
  a SDH a vynucené titulky vytáhne z Blu-ray (PGS) i DVD titulků bez Javy.
- **Náhled výsledku:** konečné pořadí, názvy a příznaky stop ještě před složením; přidat jde i externí titulky a zvuk
  a samotný film jde podle náhledu přeskládat i bez druhé verze.
- **Dávka** pro seriály a ruční „chirurg“ pro složité případy.
- **Úklid:** ASS → SRT, prázdné a duplicitní titulky, zbytečná metadata (údaje o převodu a stav synchronizace zůstanou –
  viz [Tagy MKV](docs/cs/tags.md)), přílohy a obrázkové stopy s obalem, záložní AC3 stopa, kontrola stop.
- **Zdvojená jádra DTS:** najde filmy, kde je jádro DTS uložené podruhé jako samostatná stopa vedle DTS-HD (tak to dělá
  HandBrake), ukáže, kolik místa zabírá, a kopii odebere po důkazu, že je bit po bitu stejná. Když je kopie časově
  posunutá, ukáže o kolik a odebere ji až po vašem potvrzení; DTS-HD se nikdy neposouvá.
- **Kontrola knihovny:** `tools/check_dub_sync.py` změří synchronizaci dabingu u hotových filmů, aniž by je měnil,
  `tools/fix_dub_sync.py` ji opraví do kopie.
- **Jádro a příkazová řádka:** výpočetní část je balík v Pythonu bez okna (`python -m trackforge_core`, výstup
  v JSON) – viz [Jádro a příkazová řádka](docs/cs/core.md).

## Jak to vzniklo

TrackForge vyrostl z *MKV Master Suite*, mého vlastního nástroje na přidávání českého dabingu k filmům. Jeho verze 35
prošla revizí, opravami a přejmenováním; čísla verzí na ni navazují, takže první vydání TrackForge je **0.35.0**.

## Instalace

1. Nainstalujte **[Python](https://www.python.org/downloads/) 3.10 nebo novější** a v instalátoru zaškrtněte *Add python.exe to PATH*.
2. Z [posledního vydání](https://github.com/maseklab/trackforge/releases/latest) stáhněte **Source code (zip)** a rozbalte ho.
3. V rozbalené složce otevřete terminál (pravé tlačítko → *Otevřít v Terminálu*) a spusťte:

   ```
   python -m pip install -r requirements.txt
   python legacy/TrackForge.py
   ```

4. Při prvním spuštění si aplikace stáhne své nástroje (FFmpeg a MKVToolNix, asi 50 MB). Pak v první záložce vyberte film
   s kvalitním obrazem a film s dabingem.

**Aktualizace:** nové vydání rozbalte do nové složky a zkopírujte do ní své nastavení `legacy/trackforge_config.json`.

Na Linuxu nainstalujte i Tkinter (`sudo apt install python3-tk`); okno je dělané pro Windows, příkazová řádka funguje na obou
stejně: `python -m trackforge_core --help`.

## Požadavky

| Část | Poznámka |
|---|---|
| **Python 3.10+** | s Tkinterem; knihovna: `pip install -r requirements.txt` (numpy) |
| **[FFmpeg](https://ffmpeg.org/)** (`ffmpeg`, `ffprobe`) | rozbor a převod zvuku |
| **[MKVToolNix](https://mkvtoolnix.download/)** 57+ (`mkvmerge`, `mkvextract`, `mkvpropedit`) | skládání, vytažení stop, příznaky a tagy |
| Java + [BDSup2Sub](https://github.com/mjuhasz/BDSup2Sub) | nepovinné, jen záloha pro vynucené PGS titulky |

FFmpeg a MKVToolNix nemusíte instalovat: desktopová aplikace si při prvním spuštění stáhne vlastní vyzkoušenou sadu
(asi 50 MB, jednou pro každou sadu; Windows x64, Linux x64 a ARM64). Každá verze TrackForge používá jednu přesně danou
sadu, takže výsledky jsou všude stejné. Stahování jde vypnout, sadu jde načíst ze souboru a místo ní jde použít i vlastní
FFmpeg a MKVToolNix (záložka Cesty a Nastavení).

## Dokumentace

- **[Tagy MKV](docs/cs/tags.md)** – které globální tagy TrackForge zapisuje a zachovává (společné s HB Clusterem a budoucím přehledem knihovny).
- **[Jádro a příkazová řádka](docs/cs/core.md)** – `trackforge_core`: příkazy, pole JSON, kódy výsledků.
- **[Webová aplikace (Docker)](docs/cs/web.md)** – vývojová verze: dabing k filmům i seriálům, nástroje na jednotlivé úpravy, kontrola a opravy vaší knihovny.
- **[Aplikace pro Windows](docs/cs/windows.md)** – totéž přímo ve Windows, s instalací jedním řádkem.
- **[Programy a AI agenti](docs/cs/agent.md)** – klíč pro jiné programy, akce přes HTTP i MCP (alfa).
- **[Historie změn](CHANGELOG.md)** (anglicky)

## Soukromí

TrackForge **nesbírá žádnou telemetrii**. Jediné, co stahuje, je jeho sada nástrojů (FFmpeg, MKVToolNix) z vydání tohoto
repozitáře na GitHubu, a to jde vypnout. Nová aplikace pro Windows navíc stáhne Python a jeho knihovny (python.org, PyPI)
a z GitHubu své novější verze, kontejner se ptá ghcr.io na novější verzi svého obrazu; automatické aktualizace jdou vypnout. Pracuje jen se soubory, které vyberete; synchronizace nikdy nemění zdrojové
filmy – výsledek je vždy nový soubor.

## Plánovaný vývoj

- **Jedno jádro** – synchronizace, role stop, slučování jader DTS, skládání, úklid i titulky běží ve společném jádře
  (`trackforge_core`). Stejné jádro bude pro některé kontroly používat i [HB Cluster](https://github.com/maseklab/hb-cluster).
- **Webové rozhraní** – stejné technologie a vzhled jako HB Cluster, jako Docker obraz i jako aplikace pro Windows.
- **Chirurg s obrazem vedle sebe** a posunem po snímcích, **synchronizace titulků** podle řeči.
- **Přehled knihovny** napojený na Radarr: filmy bez ověřeného dabingu, staré presety převodu (z tagů MKV).
- **OCR** obrázkových titulků a převod do SRT.

## Podpora

Pokud vám TrackForge šetří čas, můžete mi koupit kafe (nebo večerní pivo):

[![Ko-fi](https://ko-fi.com/img/githubbutton_sm.svg)](https://ko-fi.com/maseklab)

Bezpečnostní problémy prosím hlaste neveřejně – viz [SECURITY.md](SECURITY.md).

## Licence a nástroje třetích stran

**TrackForge** je šířen pod licencí **[MIT](LICENSE)** – © 2026 MasekLab / Petr Mašek.

Software je poskytován **„tak, jak je“**, bez jakékoli záruky. Používáte ho na vlastní riziko; před smazáním originálů
vždy zkontrolujte výsledky. Autor neodpovídá za ztrátu dat ani poškozené soubory.

Program TrackForge neobsahuje žádné nástroje třetích stran. Volá FFmpeg a MKVToolNix – buď vyzkoušenou sadu pro Windows
a Linux, která vychází v tomto repozitáři (předběžná vydání `tools-RRRR.MM.DD`, i se zdrojovými kódy a licencemi)
a aplikace si ji stáhne, nebo vaši vlastní instalaci. Nástroje zůstávají majetkem svých autorů a řídí se
vlastními licencemi:

- [FFmpeg / FFprobe](https://ffmpeg.org/) – LGPL-2.1+ nebo GPL-2.0+ (podle sestavení)
- [MKVToolNix](https://mkvtoolnix.download/) (`mkvmerge`, `mkvextract`, `mkvpropedit`) – GPL-2.0
- [BDSup2Sub](https://github.com/mjuhasz/BDSup2Sub) (nepovinné) – Apache-2.0
- Python a NumPy (SciPy jen pro testy) – PSF / BSD-3-Clause

Úplný seznam s názvy licencí a odkazy na zdrojové kódy je v souboru **[THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md)**.

TrackForge není nijak spojen s projekty FFmpeg ani MKVToolNix, ani jimi není schválen či sponzorován. Všechny názvy
produktů a ochranné známky patří jejich vlastníkům.

---

<sub>**Jak vzniká:** TrackForge je hobby projekt jednoho člověka. Vzniká s velkou pomocí AI asistentů pro programování
a zkouším ho na své vlastní filmové knihovně. Každé vydání sám kontroluji, testuji a udržuji.</sub>
