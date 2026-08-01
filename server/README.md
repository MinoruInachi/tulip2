# Tulip Friend — the server

The API that writes Tulip apps. A person at the machine says *"make me
an app that bounces a ball"* or *"change this so the ship is black"* and
gets back a folder of files to run.

```
POST /api/friend/generate   {request, app, files?}  -> {files, note, assets}
GET  /api/friend/apps                               -> the shipped app list
GET  /api/friend/apps/{name}                        -> one app's source
GET  /health
```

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
`apps/`, `docs/tulip5_api.md`, `python/` and AMY's docs with tools, the
way a person would, and only then writes. Keeping it here means what
the generator knows and what the machine does are the same commit, with
no sync step to go stale — and nothing private is published to make it
work. (tulipcc's AMYboard generator is the model for the loop itself;
this is the same shape.)

**Art is server-side, and cannot be invented.** Kenney's library is
182 MB over 39,721 files — it cannot ship to a 6 MiB device filesystem
or into a wasm, and its index alone is 4.4 MB. So a trimmed index lives
here, the model searches it, and the bytes are fetched from surfer's
public repo and baked into an `assets.py` beside the generated app. A
path the model invents is refused before anything is fetched: it is not
in the index, so it does not exist. That is the rule enforced by code
rather than by asking nicely.

**Small beats complete.** The prompt says one screen, under ~200 lines,
no configuration, prefer an existing widget. A hundred lines that run
beat four hundred that nearly do, and a fast turn is the whole product.

## What comes back

```json
{"ok": true, "app": "ball",
 "files": {"main.py": "...", "assets.py": "..."},
 "note": "a ball you can flick with a finger",
 "assets": [{"name": "BALL", "path": "2d/...", "size": 32, "bytes": 449}],
 "problems": []}
```

`files` is what to write into the app's folder. `problems` is non-fatal
grumbling (art that could not be baked, a manifest line that was
dropped) — the app still runs.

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

## Environment

| | default | |
|---|---|---|
| `FRIEND_API_KEY` | — | Anthropic key; `ANTHROPIC_API_KEY` also works. Without it every generate is a 503 |
| `FRIEND_MODEL` | `claude-sonnet-5` | |
| `FRIEND_MAX_TOKENS` | 8000 | one small app |
| `FRIEND_MAX_TOOL_TURNS` | 6 | then it must write |
| `FRIEND_PER_IP_PER_DAY` | 40 | |
| `FRIEND_GLOBAL_PER_DAY` | 600 | the cap that protects the bill |
| `FRIEND_SURFER_REF` | `main` | which surfer commit art is fetched from |
| `FRIEND_ASSET_CACHE` | `/tmp/tulip_friend_assets` | |

**Quotas are in memory**, which is fine for one process and wrong for
two: a second worker gets its own idea of "global". If this ever scales
out, that is the thing to fix first.

## Deployed

**https://tulip-friend-production.up.railway.app** — Railway project
`tulip-friend` in the `curiousdb` workspace, service connected to
`shorepine/tulip5` **on main**, so every push redeploys it. Nothing has
to be uploaded from a laptop and the corpus the generator reads is
always the shipped one.

```bash
curl -s https://tulip-friend-production.up.railway.app/health
```

## Deploying it yourself

`railway.json` at the repo root starts it. Railway clones without
submodules, which is why the two things that come from elsewhere are
vendored here rather than read from `amy/` and `surfer/`:

```bash
cut -f1,3 surfer/assets/kenney/lib/index.tsv > server/kenney_index.tsv
cp amy/docs/*.md server/refdocs/amy/
```

`make friend-refresh` does both. Re-run it when either moves.

### Two routes, and the first is better

**From GitHub** (recommended): point a Railway service at the tulip5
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
