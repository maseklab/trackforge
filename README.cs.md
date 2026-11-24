# TrackForge

**Synchronizace, skládání a úklid stop v MKV.**

<p>
  <a href="README.md">English</a> · <b>Česky</b>
</p>

> **Stav:** začátek vývoje (`0.1.0-dev`). Zatím nic není vydané. Funkční nástroj je dnes původní desktopová aplikace
> ve složce [`legacy/`](legacy/), TrackForge z ní vzniká postupně.

## Co je TrackForge?

Máte film s nejlepším obrazem, jaký jste sehnali, a jinou verzi stejného filmu se zvukem nebo titulky, které chcete
(český dabing, vynucené titulky…). TrackForge vezme stopy z druhé verze, srovná je s první a přidá je jako nové
stopy. Obraz ani původní stopy se znovu nepřevádějí.

- **Automatická synchronizace:** posun najde porovnáním společné zvukové stopy (nebo ruchů, nebo střihů v obraze).
- **Rozdílné snímkování:** pozná PAL zrychlení (25 fps) proti 23,976 / 24 fps a přidaný zvuk natáhne.
- **Kontroluje vlastní výsledek:** hotovou synchronizaci změří po celé délce filmu a nepotvrzený výsledek odmítne.
- **Rozdílné sestřihy:** pozná skok v posunu (chybějící scéna, jiné logo) místo toho, aby vydal špatný výsledek.
- **Úklid:** vynucené PGS titulky, ASS → SRT, prázdné a duplicitní titulky, zbytečná metadata, přílohy a obrázkové
  stopy s obalem, záložní AC3 stopa, kontrola stop.

## Plán

- Jedno jádro pro synchronizaci a úklid s ovládáním z příkazové řádky a výstupem v JSON.
- Jedno webové rozhraní ve dvou podobách: aplikace pro Windows (vlastní okno) a Docker kontejner.
- Dávka pro seriály, ruční „chirurg“ s porovnáním obrazu po snímcích a synchronizace samostatných titulků.
- Volitelné propojení s [HB Clusterem](https://github.com/maseklab/hb-cluster) jako krok po převodu.

Podrobně viz [docs/roadmap.md](docs/roadmap.md).

## Požadavky (původní aplikace)

Python 3.10+, `numpy`, `scipy`, [FFmpeg](https://ffmpeg.org/), [MKVToolNix](https://mkvtoolnix.download/),
Java + BDSup2Sub (jen pro vynucené PGS titulky).

## Licence

[MIT](LICENSE) © MasekLab
