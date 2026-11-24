# Revize MKV Master Suite v35 a opravy v TrackForge 0.1.0-dev.1

Datum: 24. 11. 2026
Předmět: `MKV_Master_Suite.py` v35 (3392 řádků), hlavně synchronizace dabingu, skládání MKV a čištění.
Opravená verze: `legacy/TrackForge.py` (TrackForge 0.1.0-dev.1). Původní v35 je beze změny v `legacy/MKV_Master_Suite_v35.py`.

## Jak se to testovalo

Na skutečných filmech nelze poznat, jaký je „správný“ výsledek. Proto jsem vyrobil umělé dvojice souborů,
u kterých je správná odpověď známá předem (`tests/synthetic/make_media.py`). Na obou verzích jsem spustil
stejné jádro výpočtu (bez okna, přes `tests/synthetic/run_legacy.py`):

| Případ | Správně | v35 | TrackForge 0.1 |
|---|---|---|---|
| Stejné FPS, dabing o 2,5 s později | tempo 1, posun −2,500 s | ✅ −2,500 s | ✅ −2,500 s |
| PAL 25 → 23,976 (zrychlení s vyšší výškou tónu) | tempo 0,959041, posun −3,337 s | ❌ odmítl („různé sestřihy“) | ✅ −3,337 s |
| PAL 25 → 24 | tempo 0,960000, posun −3,333 s | ❌ **tiše špatně**: tempo 0,999, posun +4,3 s | ✅ −3,333 s |
| PAL 25 → 23,976 s korekcí výšky tónu | tempo 0,959041, posun −3,337 s | (netestováno) | ✅ −3,349 s |
| Rozdílný sestřih (−0,8 s, od 60 % +0,7 s) | musí odmítnout | ❌ **tiše špatně**: „natáhl“ zvuk o 0,1 % | ✅ odmítnuto se skokem v posunu |
| Obálkový režim, PAL 25 → 24 | tempo 0,96 | ❌ odmítl (u 25 → 23,976 dokonce **tiše** tempo 1,062) | ✅ −3,330 s |

U PAL v TrackForge jsem ověřil i hotový výstup: česká stopa sedí na anglickou po celé délce s přesností na 10 ms.

Umělý zvuk je přísnější než skutečný film. Na skutečných filmech může v35 u PAL občas projít, ale postavený je
tak, že na to spoléhat nejde (viz bod 1).

---

## Nalezené chyby a co znamenají v praxi

### 1. Radar u rozdílného snímkování (PAL) porovnává nenatažené úseky — OPRAVENO
**Dopad:** u dabingu z PAL zdroje je výsledek věcí náhody. Buď nástroj odmítne, nebo hůř vydá špatný výsledek,
jako by byl v pořádku.

První průchod radaru bere stejný úsek z obou souborů bez úpravy rychlosti. U PAL se ale dabing za 300 s okna
rozjede o 12,8 s a průběh zvuku je navíc o 4 % výš. Korelace pak nenajde jednu jasnou špičku, jen náhodná čísla.
Ověřeno: body radaru u PAL vyšly −24, +2, +5, +3, −22, +1, +5, +32 … s.

**Oprava:** nová „0. fáze“. Když poměr délek souborů ukazuje na jiné snímkování, zkusí se každý
standardní převod tak, že se úsek dabingu nejdřív natáhne. Dva způsoby:
- převzorkování: vrací i výšku tónu, přesně jak vznikl běžný PAL, a funguje i při porovnání průběhu zvuku,
- natažení se zachováním výšky (atempo): pro PAL s korekcí výšky.

Správný převod dá na třech místech filmu stejný posun s výraznou špičkou (kvalita kolem 100 proti 1,0 u
špatných). Obyčejné filmy se stejným FPS tuto fázi vůbec nespouští, takže se nezpomalí.

### 2. Sousední převody se pletou (25→24 proti 25→23,976) — OPRAVENO
**Dopad:** u filmů s obrazem 24,000 fps (některé Blu-ray) se mohlo zvolit 25→23,976. Chyba 0,1 % znamená na
konci dvouhodinového filmu posun dabingu o několik sekund.

Hrubý odhad tempa ze sklonu bodů nedokáže tyto dva převody (liší se o 0,096 %) spolehlivě rozlišit. Ze simulace:
skutečné 25→24 se kvantovalo na 25→23,976 a skutečné 23,976→25 na 24→25.

**Oprava:** z hrubého odhadu se berou až tři nejbližší kandidáti a rozhodne kontrolní měření (bod 4).
Hodnoty převodů jsou přesné (24000/1001 místo zaokrouhleného 23,976).

### 3. Skok v posunu se proložil přímkou, nebo se menšina bodů tiše zahodila — OPRAVENO
**Dopad:** rozdílný sestřih (chybějící scéna, jiné logo uprostřed) mohl projít jako „lineární posun“. Nástroj pak
dabing nepatrně natáhl a část filmu byla mimo. Nebo stačilo, aby se shodla polovina bodů, a druhá polovina filmu
byla mimo bez varování.

Tolerance přímky 0,8 s pojme skok 1,5 s. Hledání pevného posunu bralo nejpočetnější skupinu bodů, a pokud měla
aspoň 50 %, zbytek ignorovalo.

**Oprava:** po měření se hledají dvě skupiny bodů s rozdílným posunem, které jdou po sobě v čase a
přímkou je proložit nejde. Pak nástroj odmítne s hlášením typu: „posun se mění skokem z −0,80 s na +0,70 s
kolem 52 % filmu“. Lze to rovnou opravit Chirurgem po částech.

### 4. Výsledek se nikdy nekontroloval — PŘIDÁNO
**Dopad:** dosavadní „kontrola integrity“ ověřila jen to, že soubor má obraz a zvuk a sedí délka. Jestli dabing
opravdu sedí, nezjistila. Navíc měření běží jen mezi 10 a 85 % filmu, takže rozdíl v posledních 15 % zůstal
neodhalen.

**Oprava:** kontrolní měření na 8 místech mezi 5 a 95 % filmu se zvoleným tempem a posunem. Každé místo
musí sedět do ±80 ms (obálkový režim ±120 ms). Musí sedět aspoň 75 % měřitelných míst. V logu je tabulka
odchylek. Když měření neprojde:
- jednotlivý film: dotaz, jestli přesto pokračovat,
- dávka: díl se přeskočí jako chyba.

Optický režim se zvukem ověřit nedá, v logu je proto výslovné upozornění ke kontrole poslechem.

### 5. Chyba FFmpegu se brala jako úspěch — OPRAVENO
**Dopad:** když FFmpeg selhal (například při natahování zvuku do AC3), program pokračoval s chybějícím nebo
useknutým souborem.

`run_cancellable` přijímal návratový kód 1 jako úspěch u všech programů. To platí jen pro MKVToolNix, kde 1
znamená varování. U FFmpegu je 1 chyba. **Oprava:** kód 1 se toleruje jen u programů `mkv*`.

### 6. Neměřitelný úsek se počítal jako posun 0,000 s — OPRAVENO
**Dopad:** při tichu nebo chybě čtení vznikl bod „0,000 s“. Několik takových bodů mohlo vytvořit falešnou
shodu na nulovém posunu. **Oprava:** takový bod se vynechá a v logu je „nelze změřit“.

### 7. Neznámá délka souboru = tiše 300 s — OPRAVENO
**Dopad:** když ffprobe selhal, celé měření se rozložilo do prvních 5 minut a výsledek byl nesmyslný.
**Oprava:** jasná chyba „Nelze zjistit délku souboru“.

### 8. Obrázek (obal) jako video stopa vedle videa — OPRAVENO (původní hlášení)
**Příčina (ověřeno testem):** deduplikace titulků a čistič prázdných titulků mazaly stopy remuxem přes FFmpeg
(`-map 0 -c copy`). FFmpeg ukazuje obrázkovou přílohu MKV (cover.jpg) jako video stopu a při zápisu z ní udělá
**skutečnou video stopu V_MJPEG**. Čistič příloh pak nic nenašel (příloha už neexistovala) a mkvpropedit stopy
mazat neumí.

**Oprava:**
- deduplikace i čistič prázdných titulků mažou stopy přes mkvmerge, takže přílohy, kapitoly i příznaky zůstanou,
- Čistič bordelu nově najde a odstraní obrázkové video stopy (V_MJPEG, PNG a podobně) i v souborech, které už
  poškodila v35. Podmínka: v souboru zůstane skutečné video,
- při skládání se z kvalitního souboru berou jen skutečné video stopy (`--video-tracks`),
- kontrola integrity na obrázkovou stopu upozorní.

### 9. Čistič bordelu nedělal nic, když měla některá stopa příznak Default — OPRAVENO
**Dopad:** pokud měla zvuková nebo titulková stopa zapnutý Default, mkvpropedit skončil chybou a neprovedl
**nic**: titulek, tagy ani přílohy zůstaly. V logu bylo jen „Varování mkvpropedit“.

Příčina: stopa se adresovala `track:=N` (to je UID stopy), správně je `track:@N` (číslo stopy).
U souborů skládaných s volbou „Vypnout u všech stop“ se to neprojevilo, proto to vypadalo, že čistič funguje.

### 10. Falešná „bezztrátová“ stopa podle názvu — OPRAVENO
Generátor AC3 záložní stopy považoval za bezztrátovou každou stopu, která měla v názvu písmena „ma“
(například „Prima“, „Kinema“). **Oprava:** hledá se skutečné „DTS-HD MA“ nebo „DTS MA“.

---

## Nalezeno, ale zatím záměrně neopraveno (další fáze)

| # | Co | Dopad | Návrh |
|---|---|---|---|
| A | Natažený dabing se vždy převádí přes atempo do AC3 640k | U běžného PAL (vyšší hlas) zůstane hlas o 4 % výš a natahování přidává artefakty | Pokud 0. fáze potvrdila převzorkování, natáhnout dabing převzorkováním: vrátí se přirozená výška hlasu bez artefaktů. Výstup E-AC3 nebo FLAC místo AC3 640k |
| B | Zdroj 7.1 do AC3 | AC3 umí nejvýš 5.1, převod selže (teď už aspoň ohlášeně) | Automaticky převést na 5.1 nebo použít E-AC3 |
| C | Kapitoly z dabingu se při změně tempa nepřepočítávají | Kapitoly by byly posunuté | Přepočítat, nebo je při tempu ≠ 1 nebrat |
| D | Korelace nemá míru jistoty v původním radaru | Slabou shodu nelze odlišit od náhody | Nová měření už kvalitu mají; převést na ni i radar |
| E | Párování dílů: `1920x1080` v názvu se chytí jako „S20E108“ | Jen soubory bez SxxEyy | Vyžadovat hranici slova a rozumný rozsah |
| F | Párování dílů dává přednost názvu dílu před SxxEyy | Při stejných názvech dílů hrozí záměna | Při rozporu SxxEyy a názvu nespárovat a upozornit |
| G | Forced PGS používá pevné názvy `temp.sup` ve sdíleném TEMP | Dvě běžící kopie si přepíšou soubory | Unikátní dočasná složka |
| H | Rozdílné sestřihy se umí jen odmítnout | Ruční práce | Automatické skládání po částech podle skoků v posunu |
| I | Výpočet je propletený s oknem (Tkinter) | Nejde použít v kontejneru ani v HB Clusteru | Fáze 2 TrackForge: samostatné jádro |

## Co se nezměnilo

- Uživatelské rozhraní, nastavení a konfigurační soubor (převezme se z `mkv_master_config.json`, nově se ukládá do `trackforge_config.json`).
- Měření u filmů se stejným FPS (1:1). Navíc proběhne jen kontrolní měření, které zabere zhruba půl minuty.
- Ruční Chirurg (kromě výběru jen skutečných video stop).
