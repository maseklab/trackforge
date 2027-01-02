# Webová aplikace (Docker)

[English](../web.md) · **Česky** · [totéž pro Windows](windows.md)

> **Vývojová verze.** Obraz `:dev` se často mění; `:latest` vznikne s vydáním 0.36.0.

TrackForge jako kontejner. Umí dvě věci: **přidat k filmu dabing a titulky z jiné verze** a **dát do pořádku filmy, které už máte** – po jedné
úpravě v *Nástrojích*, nebo celou knihovnu najednou.

## Dabing

Vyberete film s dobrým obrazem a druhý soubor s dabingem, u seriálu dvě složky (díly se spárují podle názvu, a když název nic neříká,
podle zvuku). Nebo necháte TrackForge dabing najít. Oba soubory potom přečte a sám změří, jak k sobě sedí.

- **Stopy** – co z obou souborů ve výsledku bude, v jakém pořadí, jak se to jmenuje a jaké to má příznaky. Přidat jde i titulky nebo
  zvuk ze samostatného souboru.
- **Synchronizace** – posun a rozdíl rychlosti (PAL) s grafem všech měřených míst. Dabing, který v průběhu filmu ujíždí nebo skáče,
  se u AC-3 a E-AC-3 opraví bez převodu. Co se nepodaří ověřit, čeká na vás a samo se nevytvoří.
- **Poslech** – pár vteřin výsledku kdekoli ve filmu: obraz dobrého filmu a zvuk obou verzí. Místa, která stojí za kontrolu, mají
  vlastní tlačítko.
- **Ruční nastavení** – najdete stejný okamžik v obou filmech po snímcích; dva okamžiky daleko od sebe určí i rychlost.
- **Výsledek** – nový film (výchozí), nebo náhrada původního. Obraz a stopy dobrého filmu se nikdy nepřevádějí.

**Dabing z jiného sestřihu** (alfa). Většina filmů se měří na jednotlivých místech. Když to nestačí – dabing je z televize, z jiné verze
nebo běží nezvyklou rychlostí –, přečtou se oba filmy samy od začátku do konce a v dabingu se najde každá scéna. Na stránce je vidět,
z jakých částí se dabing skládá; místo, kde se dvě části potkávají, jde přehrát i posunout. Kde v dabingu nic není, zazní původní znění
s hlasitostí dabingu a jdou k němu přidat vynucené titulky. Hotový film se ještě jednou změří.

**Podle obrazu** (alfa). Když hudba a ruchy obou souborů nemají nic společného – záznam s jiným mixem, dabing, který o ně přišel –,
porovná se obraz obou filmů od začátku do konce. Nevadí, že je jeden z nich oříznutý na 4:3, jeho výřez jezdí za dějem, má logo, šum, jiné
pruhy nebo běží jinou rychlostí. Podle obrazu se pak dohledá zvuk, protože v záznamu může být dřív nebo později než obraz. Když spolu
souhlasí jen hlasy, výsledek čeká na váš poslech. Trvá to déle: 4K film na malém NASu až hodinu, na rychlém počítači minuty.

**Titulky ze samostatného souboru** (alfa). Titulky stažené k jiné verzi se s filmem srovnají samy: podle titulků, které v něm jsou, nebo
podle hlasů. Z více souborů se vybere nejlepší. Řádky jde prohledávat a pustit přes film; když se výsledek nepodařilo ověřit, najděte větu,
kterou poznáte, a stiskněte *Teď*, když ji uslyšíte. Reklamy se vynechají. Seriál dostane titulky ze složky najednou.

**Díly, jejichž názvy nic neříkají** (alfa). Když se soubory seriálu jmenují `01.mkv` a ty druhé `cast-a.avi`, TrackForge si z každého dílu
poslechne kousky a najde soubor, ke kterému patří – i když jsou dva díly v jednom souboru nebo dabing běží jinou rychlostí. Začne sám, když
názvy nesedí vůbec; jinak použijte u seriálu *Spárovat … podle zvuku*.

**Najít dabing** (alfa). Tlačítko *Najít dabing* vezme filmy z knihovny, které nemají dabing ve vašich jazycích, a hledá ho ve složkách,
které vyberete: podle názvu (i původního vedle českého), roku, dílu a délky. Soubory ze stejného roku a stejně dlouhé, ale s jiným názvem,
porovná podle zvuku, když to dovolíte. Samo se nic nevytvoří – z nalezeného si vyberete a dvojice se změří jako každá jiná.

**Nahrávky** (`.ts`, `.m2ts`, `.mpg`). Jejich časy nezačínají od nuly a MKVToolNix v nich vidí stopy v jiném pořadí. TrackForge proto takový
soubor nejdřív přepíše do MKV – obraz ani zvuk se nemění – a pracuje s ním. Totéž udělá s MP4, ze kterého se bez převodu vystřihl kus. Na
disku s daty TrackForge je na to potřeba tolik místa, kolik soubor zabírá; po vytvoření filmu se tahle kopie smaže. Samotný soubor zůstane,
jak je.

**Jak dobře dabing zní** (alfa), se změří spolu se synchronizací: jak vysoko zvuk sahá, co v kanálech opravdu je a kolik je v něm šumu –
soubor označený 5.1 může být mono nahrávka z kazety. Když má film víc souborů s dabingem, ten lepší je označený.

Jazyky, pořadí a názvy stop, záložní AC-3, úklid a složka pro hotové filmy jsou v *Nastavení → Dabing*.

## Nástroje

Každá úprava má vlastní kartu. Vyberete **jeden film, složku nebo celou knihovnu**, nastavíte, co se má udělat, a v tabulce vidíte, co by se
u kterého filmu změnilo. Teprve potom filmy pošlete do fronty – jako nový soubor, nebo přes původní. Nastavení si každý nástroj pamatuje.

| Nástroj | Co se dá vybrat |
|---|---|
| **Titulky: převod a úklid** | ASS na SRT (i bez písem, která potřebovalo jen ASS), titulky uložené dvakrát, prázdné titulky |
| **Vynucené titulky z Blu-ray** | jazyky, ze kterých se vytáhnou do vlastní stopy |
| **Obrázkové titulky na text** (alfa) | jazyky |
| **Úklid MKV** | název, cizí tagy, přílohy a obaly, výchozí stopy – každé zvlášť |
| **Pořadí a názvy stop** | podle *Nastavení → Dabing* |
| **Komentáře a zvukový popis** | které stopy odebrat, nebo jen opravit jejich označení |
| **Záložní zvuk AC-3** | ke kterým stopám, AC-3 nebo E-AC-3, datový tok, stereo, název |
| **Jádra DTS navíc**, **Začátek zvuku** | totéž, co dělá *Knihovna* |
| **Kontrola souborů** | rychlá (hlavička a jestli je soubor celý), celý film, nebo i s dekódováním obrazu |
| **Sedí dabing?** (alfa) | měření dabingu hotových filmů |

**Kontrola souborů** jen čte. Rychlá pozná za vteřinu film, který se nedokopíroval nebo nestáhl, takže zvládne celou knihovnu. Při čtení
celého filmu najde místo, kde kus filmu chybí, soubor, který končí dřív, než má, a vadný zvuk – a řekne, ve které minutě to je. Poškozený film
opravit nejde, musí se sehnat znovu.

Karty ve skupině *Dabing a titulky* otevřou stránku *Dabing*; *Upravit stopy filmu* stačí jeden film bez druhého souboru.

## Knihovna

Prohledání projde připojené knihovny a ukáže, co se u kterého filmu našlo. Opravit jde všechno najednou, nebo jen něco; všechny opravy
filmu se udělají jako jedna úloha.

| Nález | Co udělá oprava |
|---|---|
| **Dabing není na svém místě** (alfa) | posune dabing, který hraje dřív nebo později, a srovná ten, který ujíždí nebo skáče – AC-3 a E-AC-3 bez převodu |
| **Začátek zvuku** | doplní ticho na začátek stopy, která začíná pozdě – jinak Plex takový film při převodu nespustí |
| **Jádro DTS navíc** | odebere kopii jádra, které už je uvnitř DTS-HD, po důkazu bit po bitu; uvolní 0,5 až 4 GB. Posunuté jádro čeká na vaše rozhodnutí |
| **Chybí AC-3** | k DTS, TrueHD nebo FLAC přidá AC-3 (nebo E-AC-3) pro televizi, která je neumí |
| **Komentáře a popis pro nevidomé** | odebere stopy, které vyberete; poslechem je pozná i bez názvu |
| **Titulky** | ASS převede na SRT, odebere prázdné a stejné stopy, vytáhne vynucené titulky z Blu-ray titulků |
| **Obrázkové titulky i jako text** (alfa) | přečte titulky z Blu-ray a DVD a přidá je jako text (SRT); obrázky zůstanou |
| **Úklid** | název filmu, reklamní tagy, přílohy a obrázky v souboru |
| **Pořadí a názvy** | pořadí jazyků, názvy stop a výchozí stopa podle *Nastavení → Dabing* |

Které nálezy mají film označit jako „k opravě“, vyberete v *Nastavení → Knihovna*; ostatní jsou vidět, ale neruší.

**Měření dabingu v hotových filmech** (alfa) se spouští zvlášť v nabídce knihovny, protože se při něm z každého filmu čtou části: dabing se
porovná s původním zněním, které leží v tomtéž souboru, podle hudby a ruchů. Většina filmů je hotová do půl minuty; film, u kterého se
jednotlivá místa neshodnou, se přečte od začátku do konce. Měření jde zastavit a příště pokračuje dalším filmem. Když výsledek není jistý,
film se otevře v *Dabingu* s místy k poslechu a sám se neopraví.

**Obrázkové titulky jako text** (alfa). Titulky z Blu-ray a DVD jsou obrázky: část přehrávačů je neukáže a Plex kvůli nim převádí celý film.
TrackForge je přečte sám – bez Javy a bez internetu – v jazycích psaných latinkou, i s kurzívou, titulky nahoře v obraze a vynucenými
titulky jako samostatnou stopou. Knihovna ukáže každý film, který má titulky ve vašich jazycích jen jako obrázky (*Nastavení → Knihovna*;
aby film označila jako „k opravě“, musí se tam tento nález zapnout). *Přečíst a prohlédnout* v detailu filmu jen čte; titulky, kterými si
program není jistý, ukáže s obrázkem, dají se opravit a potom přidat do filmu. Co opravíte později, nahradí první text. S *Nastavení → Dabing →
Obrázkové titulky i jako text* je dostane i film složený na stránce *Dabing*. U velkého filmu trvá čtení minuty, protože se jednou
přečte celý.

## Fronta a vzhled

Úlohy běží jedna po druhé a čekají ve *Frontě*, kde je jde přetáhnout. Nabídka *Zařazení ve frontě* pošle film *Hned teď* – co běží,
se pozastaví a potom samo pokračuje – *Jako další*, nebo *Až nakonec*. Tlačítko v hlavičce pozastaví příjem dalších úloh.
Pět barevných témat (tmavé, světlé, OLED černé, grafit, vysoký kontrast) je v *Nastavení → Vzhled*; jeden prohlížeč může mít vlastní.

## Instalace

1. Vezměte [`docker-compose.yml`](../../docker-compose.yml) a upravte uživatele, časové pásmo a složky:

   ```yaml
   services:
     trackforge:
       image: ghcr.io/maseklab/trackforge:dev
       container_name: trackforge
       restart: unless-stopped
       stop_grace_period: 1m
       network_mode: host
       environment:
         - PUID=1000
         - PGID=1000
         - TZ=Europe/Prague
       volumes:
         - ./data:/data
         - /mnt/nas/filmy:/media/Filmy
         - /mnt/nas/serialy:/media/Seriály
         - /mnt/nas/stazene:/sources/Stažené:ro
         - /var/run/docker.sock:/var/run/docker.sock   # volitelné: TrackForge se aktualizuje sám
   ```

2. `docker compose up -d` a otevřete `http://<adresa>:8484`. Krátký průvodce se zeptá na jazyk, heslo a jazyky dabingu.

**Knihovny:** každá složka pod `/media` je jedna knihovna. Tam se hledají chyby a tam se ukládají výsledky.
**Zdroje dabingu:** složky pod `/sources` se nabízejí jen při výběru souborů k dabingu. Připojte je s `:ro`; TrackForge do nich nikdy
nezapisuje. Když máte filmy s dabingem přímo v knihovně, `/sources` nepotřebujete.
Nic jiného TrackForge otevřít nemůže.
**Uživatel:** `PUID` a `PGID` jsou uživatel a skupina, kterým filmy patří – na serveru spusťte `id`. Na Synology bývá první uživatel
`1026` a skupina `100`. Bez nich běží TrackForge jako root; opravený film má v obou případech stejného vlastníka a práva jako původní.
**Platformy:** amd64 a arm64. FFmpeg a MKVToolNix jsou součástí obrazu, za běhu se nic nestahuje.
**Zastavení:** úlohy se přeruší a po dalším spuštění pokračují. Díky `stop_grace_period` se předtím dopíše hlavička filmu, pokud se zrovna zapisuje.

| Proměnná | Význam |
|---|---|
| `PUID`, `PGID` | uživatel a skupina filmů |
| `TZ` | časové pásmo, třeba `Europe/Prague` |
| `TRACKFORGE_PORT` | port webu, `8484` |
| `TRACKFORGE_ALLOWED_NAMES` | názvy, pod kterými se stránky otevřou i bez hesla, třeba `trackforge.example.org` (viz [Přihlášení](#přihlášení)) |
| `TRACKFORGE_TEMP` | jiná složka pro dočasné soubory (zvukové stopy právě opravovaného filmu; jinak `/data/temp`) |

## Co je bezpečné

- Výsledek je **nový soubor** (`Film.dabing.mkv`, `Film.opraveno.mkv`). Přepsat původní film je vaše volba u každé úlohy.
- Soubor s dabingem se nikdy nemění ani nemaže.
- Než nový soubor dostane svůj název nebo nahradí film, porovná se obraz a všechny ostatní stopy paket po paketu.
- Rozepsané soubory končí `.part`, takže je Plex nevezme do knihovny. Po zastavení úlohy se smažou.
- Úloha přerušená výpadkem nebo restartem kontejneru pokračuje sama; po třetím neúspěchu skončí chybou.
- Když složka není připojená, její úlohy počkají.

## Přihlášení

Je doporučené, ne povinné, stejně jako v HB Clusteru. V *Nastavení → Zabezpečení* je heslo, zapamatovaná zařízení, passkeys (přes HTTPS)
a *doma bez hesla*. Cizí webové stránky TrackForge neovládnou ani bez hesla.

**Bez hesla** se stránky otevřou jen přes IP adresu, pod názvem z vaší sítě (`nas`, `nas.local`) a pod názvy, které povolíte. Cizí web by si jinak
mohl nasměrovat svůj název na váš server a knihovnu si ve vašem prohlížeči přečíst. Když otevíráte TrackForge přes doménu, stránka vám to poprvé
řekne: otevřete ho přes IP adresu a v *Nastavení → Zabezpečení* stiskněte *Povolit*. S heslem na názvu nezáleží.

**Jiné programy a AI agenti** se připojují vlastním klíčem, viz [Programy a AI agenti](agent.md).

**Zapomenuté heslo:** ve složce připojené jako `/data` vytvořte prázdný soubor `reset_admin_password`. Do 10 sekund se přihlášení vypne.

## Aktualizace

**Sama:** s posledním řádkem příkladu výše si TrackForge stáhne novější verzi své značky (`:latest` nebo `:dev`), vyzkouší ji ve vlastním
kontejneru a vymění se, až nic neběží a nikdo nemá otevřené stránky. *Nastavení → Aplikace* ukazuje, co se zrovna děje, je tam tlačítko
*Aktualizovat teď* (běžící úlohy se zastaví a v nové verzi pokračují) a vypínač automatických aktualizací. Když se nová verze do dvou minut
neozve, vrátí se předchozí, stránka i log řeknou proč a ten den se už znovu nezkouší. Před každou výměnou se databáze zkopíruje do
`/data/backup` (zůstávají poslední tři kopie).

**Co ten řádek znamená:** přístup k `/var/run/docker.sock` je přístup k celému Dockeru serveru. TrackForge ho používá jen pro svůj vlastní
kontejner, přesto mějte nastavené heslo, nebo řádek vynechte – stránka pak jen řekne, že je k dispozici novější verze.

**Ručně:** `docker compose pull && docker compose up -d`, v Arcane nebo Portaineru *Pull* a kontejner znovu vytvořit. Nastavení i úlohy
zůstávají v `/data`.
