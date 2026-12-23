# Tulip Friend — the server

The API that writes Tulip apps. A person at the machine says *"make me
an app that bounces a ball"* or *"change this so the ship is black"* and
gets back a folder of files to run.

```
POST /api/friend/generate   {request, app, files?}  -> {files, binaries, note}
POST /api/friend/stop       {id}                    -> stop that generation
GET  /api/friend/apps                               -> the shipped app list
GET  /api/friend/apps/{name}                        -> one app's source
GET  /health
```

## ...and asset_search, the second service

`asset_api.py` is a SEPARATE Railway service from the same repo, because
the two cost wildly different things:
friend needs an API key, takes a minute and is rate-limited; this is a
static index in front of a CDN — no key, milliseconds, safe to hammer.
They share `assets.py`, so a filter added to one is in the other.

```
GET  /api/assets/search?q=ship+maxw=64   -> {hits:[{path,w,h,name}], total}
POST /api/assets/pngs   {paths, size}    -> {pngs:{path: b64}, missing}
GET  /api/assets/png?path=...&size=48    -> image/png
GET  /health
```

Size filters live in the query — `maxw`/`minw`/`maxh`/`minh`, and
`min`/`max` for both axes. `make asset-server` runs it on :8078;
`make test-asset-api` and `make test-atlas` cover it.

**ONE `railway.json` SERVES ALL THREE SERVICES**, picked by a variable:

```json
"startCommand": "uvicorn ${RAILWAY_APP_MODULE:-friend_api}:app ..."
```

`asset-search` sets `RAILWAY_APP_MODULE=asset_api`, TULIP WORLD's
service sets `RAILWAY_APP_MODULE=world_api` (see `world_api.py` — the
one of the three that holds state and wants a volume), and
`tulip-friend` sets nothing and gets the default. Railway runs the
start command through a shell, so the expansion works — verified by
deploying the new service and asking `/health` which app answered
before this file was ever pushed, precisely because getting it wrong
would have taken friend down on its next deploy.

Why not a second config file: the config-file PATH is a per-service
setting the CLI cannot set, and Railway's config-as-code needs an npm
SDK this repo has no other use for. A variable needs neither.

## Run it

```bash
python3 -m venv .venv && .venv/bin/pip install -r server/requirements.txt
FRIEND_API_KEY=sk-ant-... make friend-server        # :8077
```

```bash
curl -s localhost:8077/api/friend/generate -H 'content-type: application/json' \
  -d '{"request":"a ball that bounces off the walls","app":"ball"}' | python3 -m json.tool
```

`make test-friend-api` covers everything except the model call.

## What it is, in four decisions

**It is not a chat.** One request, one app. There is no session and no
clarifying question — the person is standing at a machine, and their
next sentence is a better correction than any question would be. The
client sends the previous code back as `files` to modify it.

**It lives in this repo because the corpus is this repo.** The generator
does not work from a description of the API; it searches and reads
`apps/`, `docs/tulip2_api.md`, `python/` and AMY's docs with tools, the
way a person would, and only then writes. Keeping it here means what
the generator knows and what the machine does are the same commit, with
no sync step to go stale — and nothing private is published to make it
work. (tulipcc's AMYboard generator is the model for the loop itself;
this is the same shape.)

**Art is server-side, and cannot be invented.** Kenney's library is
182 MB over 39,721 files — it cannot ship to a 6 MiB device filesystem
or into a wasm, and its index alone is 4.4 MB. So a trimmed index lives
here, the model searches it, and the bytes are fetched from surfer's
public repo and written as PNG FILES into the generated app's folder. A
path the model invents is refused before anything is fetched: it is not
in the index, so it does not exist. That is the rule enforced by code
rather than by asking nicely.

**Small beats complete.** The prompt says one screen, under ~200 lines,
no configuration, prefer an existing widget. A hundred lines that run
beat four hundred that nearly do, and a fast turn is the whole product.

## What comes back

```json
{"ok": true, "app": "ball",
 "files": {"main.py": "..."},
 "binaries": {"ball.png": "<base64>"},
 "note": "a ball you can flick with a finger",
 "assets": [{"name": "ball.png", "path": "2d/...", "size": 32,
             "bytes": 449, "frames": 1}],
 "problems": []}
```

`files` is text and `binaries` is base64 PNGs; both are written into the
app's folder, and the app draws a picture with `art.node("ball.png")`.
An asset whose `frames` is more than 1 is an animated FILMSTRIP (see
python/anim.py) and `art.node` plays it without being asked to.

`problems` is non-fatal grumbling (art that could not be baked, a
manifest line that was dropped) — the app still runs.

Failures are HTTP: 400 a bad request, 422 could not write a valid app
(the detail says why, in words a person can act on), 429 out of quota,
503 not configured.

## Validation, and why each check exists

An app that does not run is worse than an error, so what comes back is
checked before it is handed over. Each of these is a mistake that has
actually been made in this codebase:

- it parses;
- it builds a `ui.UIScreen`, or the launcher will not list it;
- it does not sit in `while surfer.tick()` — the host owns the loop;
- it does not call `surfer.init()` **outside the standalone guard**.
  Every shipped app calls it *inside* one, which is how the first
  version of this check got caught: a grep flagged all 21 of them. It
  is an AST walk now, and the test asserts that every app that ships
  would pass;
- it imports nothing this MicroPython does not have.

A failure gets ONE corrective retry that names the fault — "it sits in
`while surfer.tick()`; the host owns the loop" — because a model told
only "invalid" writes the same thing again.

## Does it learn?

Not by itself, and deliberately — but the loop is closed and it is one
command each way.

**It collects.** When an app Friend wrote fails to run, the client sends
the traceback back for a repair AND names it as an error, so the server
sees that something it wrote broke. Every one is printed
(`railway logs | grep 'friend] broke'`) and the last sixty are readable:

```bash
make friend-lessons
```

**A person decides what the lesson is**, because "this error happened"
and "here is the rule that prevents it" are different sentences, and a
prompt that grew itself from tracebacks would fill with noise and
contradictions. What you write goes in `server/pitfalls.md`, one line
each, naming the ERROR TEXT — a model that meets
`AttributeError: 'Image' object has no attribute 'rect'` in its own
traceback has to recognise it, and a rule phrased as advice ("prefer
fill") matches nothing.

**Publishing is a push.** `pitfalls.md` is appended to the system prompt
and read fresh on every request, so adding a fact is a one-line edit and
a redeploy, not a code change.

Everything in there was found the same way: `make friend-eval` generates
a spread of apps, runs each under a real tulip, and prints what broke.
Generating is not the hard part.

## The admin panel, and the app store the schema is shaped for

**https://tulip.computer/2/admin** — ONE panel for the whole of Tulip 2,
served by the world service and reaching these routes through a
server-side proxy. Its FRIEND tab is what `/dashboard` used to be: every
generation, newest first — what was asked for, what came back, how long
it took, the IP and the failures — and a row opens that generation on
its own page. `/dashboard` here now forwards to it.

**HTTP Basic, username `admin`, password `TULIP2_ADMIN_TOKEN`** — the
same secret this service checks in `X-Admin-Token`. Basic, because the
browser then attaches the credential to every request the page makes on
its own, so no JavaScript holds a secret and no token is ever in a URL.
See `server/adminauth.py`.

```
GET /api/friend/search?q=drums     public: successful apps, no IPs, ever
GET /api/friend/gen/{id}           one app, with its files
GET /api/friend/stats              counts
GET /api/friend/log                the operator's view — X-Admin-Token
```

**It is built for the app store, not just the page.** The panel is
something a person looks at; the store is an app on a Tulip asking "what
has anybody made that plays drums". Same rows, harder query, so the
schema is shaped for the harder one:

- **every generation is a row, failures included** — what people ask for
  and do not get is the more interesting half of that question;
- **an update points at its parent**, so a folder's history is a chain
  and the store can offer the newest of a lineage rather than eight
  near-identical drafts. Keyed by app AND ip, which is the only handle
  there is without accounts;
- **the files come back as one JSON blob**, because what a machine wants
  to download is exactly what was sent;
- **`fts5` indexes the request and the code**, which is the query the
  store will want. It degrades to `LIKE` where fts5 is not compiled in,
  because a slower search beats a server that will not start.

`/api/friend/search` is already the store's endpoint. What is missing is
the Tulip app that calls it.

### Storage, and the two things to get right

**It needs a Railway VOLUME.** The container filesystem is thrown away
on every deploy, so without one the log looks like it works and vanishes
at the next push. `FRIEND_DB` points at the mount; `/health` and the
panel both say `EPHEMERAL` when it is not on one, because a deploy that
quietly lost its disk should be visible rather than mysterious.

**IPs are personal data.** They are stored — rate limiting and abuse
handling need them — and they are never returned by the public search,
only by the admin views. `FRIEND_IP_DAYS` (30) is how long before
`prune()` blanks them; the rows stay, since what was asked for is the
point of keeping any of it. Keeping them for ever by default would be a
decision nobody made on purpose.

## Environment

| | default | |
|---|---|---|
| `FRIEND_API_KEY` | — | Anthropic key; `ANTHROPIC_API_KEY` also works. Without it every generate is a 503 |
| `FRIEND_MODEL` | `claude-sonnet-5-6` | |
| `FRIEND_EFFORT` | `medium` | how hard it thinks: `low` to `max`, or empty for the model's own default |
| `FRIEND_MAX_TOKENS` | 8000 | one small app |
| `FRIEND_MAX_TOOL_TURNS` | 6 | then it must write |
| `FRIEND_PER_IP_PER_DAY` | 40 | |
| `FRIEND_GLOBAL_PER_DAY` | 600 | the cap that protects the bill |
| `FRIEND_SURFER_REF` | `main` | which surfer commit art is fetched from |
| `FRIEND_ASSET_CACHE` | `/tmp/tulip_friend_assets` | |
| `FRIEND_DB` | `/tmp/tulip_friend.db` | **point this at a Railway volume** or every deploy forgets |
| `TULIP2_ADMIN_TOKEN` | — | the operator's key, SHARED WITH THE WORLD SERVICE — it opens the admin panel and friend's IP/failure log. `FRIEND_ADMIN_TOKEN` still works as a fallback. Without either, there is no admin here |
| `FRIEND_IP_DAYS` | 30 | how long an IP is kept before it is blanked |

**Quotas are in memory**, which is fine for one process and wrong for
two: a second worker gets its own idea of "global". If this ever scales
out, that is the thing to fix first.

## Deployed

**https://tulip-friend-production.up.railway.app** — Railway project
`tulip-friend` in the `curiousdb` workspace, service connected to
`shorepine/tulip2` **on main**, so every push redeploys it. Nothing has
to be uploaded from a laptop and the corpus the generator reads is
always the shipped one.

```bash
curl -s https://tulip-friend-production.up.railway.app/health
```

## Deploying it yourself

`railway.json` at the repo root starts it. Railway clones without
submodules, which is why the things that come from elsewhere are
vendored here rather than read from `amy/` and `surfer/`:

```bash
python3 tools/gen_kenney_index.py surfer/assets/kenney/lib
cp amy/docs/*.md server/refdocs/amy/
python3 tools/fetch_amyboard_sketches.py   # AMYboard's featured/official
                                           # sketches -> refdocs/sketches/,
                                           # the `music` reference category
```

`make friend-refresh` does all three. Re-run it when any moves. The index
is generated, not cut from surfer's — the generator adds the dominant-
colour and animation columns that atlas's colour search and the
animation dedup read, and reuses colours already in the old index so a
re-run after new art costs only the new art.

### Two routes, and the first is better

**From GitHub** (recommended): point a Railway service at the tulip2
repo. Railway clones **without submodules**, which is exactly what this
service wants — everything it needs from `surfer/` and `amy/` is
vendored above — and it redeploys on every push, so the corpus the
generator reads is always the shipped one.

**From a laptop** (`railway up`): uploads the working directory. That
means `.railwayignore`, which exists for one reason — the submodules
here are **2.4 GB** of firmware sources and sprite art the server never
opens. With it the upload is 4.4 MB; without it, it is not worth
attempting.

```bash
railway init                       # or: railway link, for an existing project
railway variables --set "CLAUDE_KEY=$(grep '^CLAUDE_KEY=' .env | cut -d= -f2-)"
railway up
railway domain                     # the public URL
```

The key never appears literally in that command — the shell substitutes
it — so it does not land in shell history. Setting it in the Railway
dashboard instead is equally fine.

Check it came up:

```bash
curl -s https://<your-domain>/health
```

`{"configured": true}` means the key arrived; `"assets": true` means the
Kenney index is in the image; `"apps": 21` means the corpus is there.
All three are things a deploy can silently get wrong, which is why
`/health` reports them rather than just saying ok.
