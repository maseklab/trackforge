# Programs and AI agents (alpha)

**English** · [Česky](cs/agent.md) · [web application](web.md)

Another program, a script or an AI agent can work with TrackForge: look what is in the library, add a dub, wait until it is measured, have
the film made and say how it ended. It comes with a key of its own, by plain HTTP or by the Model Context Protocol (MCP), which Claude and
other AI assistants speak.

> **Alpha.** The names of the actions and what they answer may still change.

## The key

*Settings → Security → Keys for programs*: say what the key is for, choose what it may do, and copy it – it is shown only once.

| Level | What it may do |
|---|---|
| **Only look** | films, folders, dubs, jobs, the log |
| **Give work, new files only** | also add and measure dubs, have films made, check and repair the library, control the queue. The result is always a new file |
| **Give work and replace films** | the result may also take the place of the original, when the program asks for it or Settings say so |

Until you make a key, the addresses below do not exist. They need a key also when the pages have no password, and a password is not needed when
there is a key. Every film and job says which key has set it, the log too. A removed key stops working at once.

**What no key can do:** confirm a dub that was not verified – a person has to hear it –, delete films, and get to the password, the settings
and the keys.

## Connecting

Ready lines with your address are on the page below the keys.

The application for Windows lets programs on other computers in only after you turn on *Settings → Application → Also for other devices at home*;
programs on the same computer connect right away.

**Claude on a computer.** *Download the extension* gives a file `TrackForge.mcpb`. Open it in the Claude app (*Settings → Extensions*), paste the
key and it is done: ask Claude what is new in TrackForge. The address is filled in, the key is kept in the safe of the system. The app has to be
in the same network as TrackForge. A connector added on claude.ai comes from the internet and cannot reach an address in your home.

**Claude Code:**

```
claude mcp add --transport http trackforge http://<address>:8484/mcp --header "Authorization: Bearer <key>"
```

**Another agent (MCP):** address `http://<address>:8484/mcp` (Streamable HTTP) and the header `Authorization: Bearer <key>`. Spoken are the
revision 2026-07-28 and the older ones from 2024-11-05 on.

**A script:**

```
curl -H "Authorization: Bearer <key>" http://<address>:8484/api/ext/v1/status
curl -H "Authorization: Bearer <key>" -d '{"film": "/media/Movies/Film (2001).mkv", "dub": "/sources/Downloads/film.cz.avi"}' \
     http://<address>:8484/api/ext/v1/add_dub
```

`GET /api/ext/v1` lists the actions with their arguments. An action is called by `POST` with JSON; those that only look also by `GET` with
`?name=value`. The header `X-Api-Key: <key>` works as well. The answer has `"ok": true`; when something went wrong, `"ok": false`, a code in `error` and a
sentence in `text`. Sentences are in the language of the application.

## Actions

| Action | Level | What it does |
|---|---|---|
| `status` | look | what runs, what is ready, what waits for a person, folders and free space – the best first call |
| `films` | look | films of the library with their tracks and findings; by words, state, finding; also those without a dub |
| `film` | look | one film in detail |
| `browse` | look | folders and files, with the paths for `add_dub` |
| `dubs`, `dub` | look | pairs of a film and its dub; one pair in detail, with `wait_s` the answer comes when it is measured |
| `jobs`, `job` | look | the queue, finished and failed jobs; one job in detail, with `wait_s` the answer comes when it ends |
| `log` | look | lines of the log, also only errors or one job |
| `found_dubs` | look | what the last search for dubs has found |
| `add_dub` | work | adds a film and the file with its dub, or two folders of a series; they are measured by themselves |
| `measure_dub` | work | measures again, also the whole films from the beginning to the end |
| `create_film` | work | makes the films that are ready |
| `remove_dub` | work | takes a pair a program has added off the list; files stay |
| `check_films` | work | reads films of the library: what can be repaired, are the files whole, do the dubs fit |
| `search_dubs`, `add_found` | work | looks for dubs in the folders; adds the chosen ones |
| `stop` | work | stops a check or a search |
| `repair` | work | repairs what was found in films of the library |
| `control_jobs` | work | order in the queue, holding, stopping, once more |

`needs_person` in an answer means that a person has to listen or decide. With it comes the reason and a link that opens the right page.

## Safety

- Give a key only the level it needs. An agent also reads the names of files, and somebody else has named the downloaded ones.
- Over plain HTTP the key goes through the network as it is. That is fine at home; from outside use HTTPS or a VPN.
- One key can make 240 calls in a minute. Use `wait_s` instead of asking again and again.
