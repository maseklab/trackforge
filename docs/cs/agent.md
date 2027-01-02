# Programy a AI agenti (alfa)

[English](../agent.md) · **Česky** · [webová aplikace](web.md)

S TrackForge může pracovat i jiný program, skript nebo AI agent: podívá se, co je v knihovně, přidá dabing, počká, až se změří, nechá
vytvořit film a řekne, jak to dopadlo. Připojí se vlastním klíčem, buď obyčejným HTTP, nebo přes Model Context Protocol (MCP), kterým mluví
Claude a další AI asistenti.

> **Alfa.** Názvy akcí a podoba odpovědí se ještě můžou změnit.

## Klíč

*Nastavení → Zabezpečení → Klíče pro programy*: napište, k čemu klíč bude, vyberte, co smí, a zkopírujte si ho – ukáže se jen jednou.

| Úroveň | Co smí |
|---|---|
| **Jen se dívat** | filmy, složky, dabingy, úlohy, log |
| **Zadávat práci, jen nové soubory** | navíc přidávat a měřit dabing, nechat vytvořit film, kontrolovat a opravovat knihovnu, řídit frontu. Výsledek je vždy nový soubor |
| **Zadávat práci i přepisovat filmy** | výsledek smí nahradit i původní film, když si o to program řekne nebo je to tak v Nastavení |

Dokud žádný klíč nevytvoříte, adresy níže neexistují. Klíč je potřeba i tehdy, když jsou stránky bez hesla, a naopak s klíčem už program heslo
nepotřebuje. U každého filmu i úlohy je vidět, který klíč je zadal, v logu také. Zrušený klíč přestane platit hned.

**Co neumí žádný klíč:** potvrdit dabing, který se nepodařilo ověřit – ten si musí poslechnout člověk –, mazat filmy a dostat se k heslu,
nastavení a klíčům.

## Připojení

Hotové řádky s vaší adresou jsou na stránce pod klíči. Aplikace pro Windows pustí programy z jiných počítačů, až když zapnete *Nastavení →
Aplikace → Přístup i z jiných zařízení doma*; programy na stejném počítači se připojí hned.

**Claude v počítači.** *Stáhnout rozšíření* uloží soubor `TrackForge.mcpb`. Otevřete ho v aplikaci Claude (*Nastavení → Rozšíření*), vložte
klíč a je hotovo: zeptejte se Clauda, co je v TrackForge nového. Adresa je předvyplněná, klíč se uloží do bezpečného úložiště systému. Počítač
musí být ve stejné síti jako TrackForge. Konektor přidaný na claude.ai se připojuje z internetu a na domácí adresu nedosáhne.

**Claude Code:**

```
claude mcp add --transport http trackforge http://<adresa>:8484/mcp --header "Authorization: Bearer <klíč>"
```

**Jiný agent (MCP):** adresa `http://<adresa>:8484/mcp` (Streamable HTTP) a hlavička `Authorization: Bearer <klíč>`. Podporuje se verze protokolu
2026-07-28 i starší od 2024-11-05.

**Skript:**

```
curl -H "Authorization: Bearer <klíč>" http://<adresa>:8484/api/ext/v1/status
curl -H "Authorization: Bearer <klíč>" -d '{"film": "/media/Filmy/Film (2001).mkv", "dub": "/sources/Stažené/film.cz.avi"}' \
     http://<adresa>:8484/api/ext/v1/add_dub
```

`GET /api/ext/v1` vypíše akce a jejich parametry. Akce se volá přes `POST` s JSON; ty, které se jen dívají, i přes `GET` s `?název=hodnota`. Funguje
i hlavička `X-Api-Key: <klíč>`. V odpovědi je `"ok": true`; když se něco nepovede, `"ok": false`, kód v `error` a věta v `text`. Věty jsou v jazyce
aplikace.

## Akce

| Akce | Úroveň | Co dělá |
|---|---|---|
| `status` | dívat se | co běží, co je připravené, co čeká na člověka, složky a volné místo – nejlepší první dotaz |
| `films` | dívat se | filmy z knihovny se stopami a nálezy; podle slov, stavu a nálezu; i ty bez dabingu |
| `film` | dívat se | jeden film podrobně |
| `browse` | dívat se | složky a soubory s cestami pro `add_dub` |
| `dubs`, `dub` | dívat se | dvojice filmu a dabingu; jedna podrobně, s `wait_s` přijde odpověď, až je změřená |
| `jobs`, `job` | dívat se | fronta, hotové a neúspěšné úlohy; jedna podrobně, s `wait_s` přijde odpověď, až skončí |
| `log` | dívat se | řádky logu, třeba jen chyby nebo jedna úloha |
| `found_dubs` | dívat se | co našlo poslední hledání dabingu |
| `add_dub` | práce | přidá film a soubor s dabingem, nebo dvě složky seriálu; změří se samy |
| `measure_dub` | práce | změří znovu, třeba i celé filmy od začátku do konce |
| `create_film` | práce | vytvoří filmy, které jsou připravené |
| `remove_dub` | práce | odebere ze seznamu dvojici, kterou přidal program; soubory zůstanou |
| `check_films` | práce | přečte filmy z knihovny: co jde opravit, jestli jsou soubory celé, jestli dabing sedí |
| `search_dubs`, `add_found` | práce | hledá dabing ve složkách; přidá vybrané |
| `stop` | práce | zastaví kontrolu nebo hledání |
| `repair` | práce | opraví, co se ve filmech z knihovny našlo |
| `control_jobs` | práce | pořadí ve frontě, pozastavení, zastavení, znovu |

`needs_person` v odpovědi znamená, že je potřeba poslech nebo rozhodnutí člověka. S ním přijde důvod a odkaz, který otevře správnou stránku.

## Bezpečnost

- Dejte klíči jen úroveň, kterou potřebuje. Agent čte i názvy souborů a ty stažené pojmenoval někdo cizí.
- Přes obyčejné HTTP jde klíč sítí tak, jak je. Doma to nevadí, zvenku použijte HTTPS nebo VPN.
- Jeden klíč může poslat 240 dotazů za minutu. Místo opakovaných dotazů použijte `wait_s`.
