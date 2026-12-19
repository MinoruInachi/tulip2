"""atlas — the whole Kenney library, searched from the machine:
48,192 sprites and 4,812 3D models.

    import atlas

Type what you want, see it, save it into one of your app folders. The
art lives in surfer's repo and the searching lives on the asset_search
service (server/asset_api.py); this end does the typing, the drawing and
the saving.

**...AND 4,812 3D MODELS, behind the `2d/3d` toggle in the search
row.** Kenney's kits' .glb models, served stripped to what surfer.mesh()
reads with the kit's colormap EMBEDDED — one self-contained file. The
tiles are rendered HERE, by the machine's own mesh rasterizer, because
the machine has one and the server does not: a page arrives as bytes —
CHUNKED, ten models a request, since 28 at once is up to a megabyte of
base64 in one body — each model rendered once into its 48px tile at a
fixed three-quarter view and the mesh destroyed, so browsing costs a
page's renders once and nothing per frame. The bytes stay in hand — Save
writes them straight to the folder (`coin.glb`, drawn with
`art.mesh("coin.glb")`) and the `+` inspector spins the model live off
the same copy, no second fetch anywhere. The 2D-only filters (colour,
pixel size, anim) hide with the mode, and Edit goes dead: pixie edits
pixels, and a model has none to hand it.

SIZE FILTERS ARE PART OF THE QUERY, not four more fields to tab through:
`grass maxw=32`, `ship min=16 max=64`. One box does the whole job, which
is what a machine with a touchscreen and maybe a keyboard wants.

COLOUR IS TWELVE CHIPS BESIDE THE BOX, because `green` is a word you can
type but not one you would think to. They append their word to the query
exactly as the sliders append theirs, so the box stays the whole truth
about what was searched.

**PICK AS MANY AS YOU LIKE: colours are an OR.** That is a change to the
SERVER, not a convention here, and it had to be: every term in a query
must match and a sprite has ONE dominant colour, so ANDing two of them is
always the empty set. Measured on the real index — `green grass` 212,
`blue grass` 4, `green blue grass` **0** before, **216** after, exactly
the union. A row of chips is a filter you expect to widen as you tap, and
it now does.

WHY THE PICTURES ARRIVE IN ONE REQUEST. A search shows a screenful, and
a screenful of round trips over a hotspot is a UI that fills in over ten
seconds. `/api/assets/pngs` takes the paths and returns the lot base64'd
in one body — a third more bytes for one wait instead of twenty, and
`net.py` has no multipart parser and does not want one. They also come
back ALREADY DOWNSCALED to the tile size, because the compositor's rule
is bake at final size: a sprite scaled at runtime costs a transformed
blit for ever.

**AN IMAGE IS NOT FREED WHEN PYTHON DROPS IT.** Only `destroy()` frees
the pixels, so a second search would leak the first one's twenty-four
sprites — appicon.py's rule, and the reason `clear_results()` destroys
before it forgets. Measured cheaply: 24 tiles at 48px is ~220 KB of
ARGB, which is nothing once and everything on the fortieth search.

SAVING WRITES A PNG NAMED BY ITS ID — `PBHC4.png` — into the app folder,
and both halves of that are deliberate.

A FILE, not `assets.py`. This used to merge a `NAME = b'...'` binding
into a generated Python module, which is what friend's art was before it
became files; friend deleted that, and its reasons apply here word for
word. An update rewrote the module from whatever manifest it emitted, so
a round declaring only what it was ADDING deleted the picture the round
before had written. A file cannot do that. It also makes the art ART —
you can open it, edit it in pixie, drop a better one over it, or send the
folder through World — and it costs nothing at import, where a `.py` of
byte literals is parsed and held whether the app draws it or not.

...AND THE NAME IS THE ID, because the two obvious alternatives are the
same bug. `TILE_0106` is what `name_of` calls thirty-one different
pictures and `tile_0106.png` is what Kenney calls them, so either one
puts two sprites from two packs at one filename: the second overwrites
the first and nothing anywhere says so. The id is unique across the
library and is the same five characters printed under the picture on this
screen, so the file in the folder, the row in atlas and the `art.node()`
line drawing it all say the same thing.

WHERE IT SAVES IS ASKED, not cycled. There used to be an `app` button
that stepped through the folders with a `main.py` in them, which is two
wrong answers at once: it could not reach a folder that had no app in it
yet, and a button whose label is the ANSWER gives you no way to see the
choices. Save opens a folder browser instead — the editor's Files dialog
idiom, at half the size, folders only.

**THE FOLDER YOU ARE IN IS THE TARGET**, so Save is live the moment the
dialog opens and the home folder needs no special case to be pickable.
A tap descends (a directory is a door, and the editor's dialog opens one
on the tap for the same reason); the title bar always says what Save
means, because "selected" is otherwise invisible when the selection is
the room you are standing in.
"""
import binascii
import json
import os
import sys

import surfer

import fs
import net
import ui

W, H = ui.W, ui.APP_H
F = ui.fit        # a length from the 1024x546 layout, on this screen
SERVER = "https://asset-search-production-a7df.up.railway.app"

TOP = F(44)
FILTERS_H = F(38)        # the size-slider row, under the title bar
PAD = F(12)
TILE = 48                # the CEILING the server scales down to, not a
                         # target: anything smaller arrives at its own size
# ...and TILE IS THE GRID'S NUMBER, nobody else's. Save asks for the
# sprite's own size instead, bounded by this — `assets.MAX_SIZE`, the
# service's own ceiling, above which it downscales whatever it is asked.
# Saving at TILE was the grid's tile size leaking into somebody's app
# folder: a 50x50 sprite arrived there resampled to 48x48.
SRC_MAX = 256
CELL_W, CELL_H = F(132), F(96)  # one result: art, name, size
ART_H = F(54)            # the art band inside a cell

# How fast a result plays. Kenney's cycles are mostly two to five frames
# and were drawn for a platformer, so this is the rate they read at
# rather than anything measured — a two-frame walk at 10 fps reads as
# walking and at 30 reads as a flicker.
ANIM_FPS = 10.0
COLS = 7
ROWS = 4
PER_PAGE = COLS * ROWS

C_BG = surfer.rgb(18, 22, 30)
C_TOP = surfer.rgb(38, 48, 66)
C_PANEL = surfer.rgb(28, 35, 48)
C_SEL = surfer.rgb(64, 92, 132)
C_TEXT = surfer.rgb(226, 232, 240)
C_DIM = surfer.rgb(148, 163, 184)
C_OFF = surfer.rgb(84, 94, 112)        # a control that cannot do anything
C_DEAD = surfer.rgb(24, 30, 42)        # ...and its plate
C_OK = surfer.rgb(134, 239, 172)
C_WARN = surfer.rgb(252, 211, 77)
C_ZOOM = surfer.rgb(200, 210, 226)
C_INK = surfer.rgb(10, 10, 12)
C_PAPER = surfer.rgb(250, 250, 252)

UI = ui.FONT_SMALL

# ------------------------------------------------------- the colour chips
# The twelve words the index labels sprites with — `server/assets.py`'s
# vocabulary, in the order of a colour wheel with the neutrals leading,
# because that is the order an eye scans a palette in. Each is stored as
# a TRIPLE and packed below: the ring wants the components, and surfer
# hands out no way to take a packed colour apart again.
SWATCHES = (
    ("black",  (20, 20, 24)),
    ("grey",   (140, 142, 148)),
    ("white",  (242, 244, 248)),
    ("red",    (214, 48, 49)),
    ("orange", (240, 142, 30)),
    ("brown",  (138, 90, 48)),
    ("yellow", (246, 214, 62)),
    ("green",  (86, 190, 80)),
    ("cyan",   (64, 200, 214)),
    ("blue",   (56, 110, 224)),
    ("purple", (150, 88, 210)),
    ("pink",   (240, 118, 178)),
)

SW_BOX = F(28)           # the whole chip: plate, ring, colour
SW_PITCH = F(30)
SW_X = F(416)            # ...to the right of the search box

PG_W, PG_H = F(38), F(34)  # a paging button
ZOOM_SRC = 128           # the inspector's source sprite, capped to fit
ZBOX = F(40)             # the + badge's HIT box: 6.0 mm on the panel
ZPLATE = F(22)           # ...and the plate it draws, inset in the corner

# The save dialog. ROW HEIGHT FIRST, panel second — the editor's Files
# dialog learned this: at fifteen rows they were 20px, which is 3.0 mm on
# the 169 dpi panel and under half of Apple's floor. 40 is 6.0 mm.

# The transforms the inspector lays out. Scales are surfer's own
# `sprite.scale`; ROTATIONS ARE QUARTER TURNS AND NOTHING ELSE, which is
# not a simplification — `sprite.rot` raises on anything that is not a
# multiple of 90, because the P4's PPA rotates in quarter turns and an
# arbitrary angle would have to be rasterised in software on the one
# target that can least afford it. Mirroring is the same transform's
# other half and free, so it is shown too.
SCALES = (0.125, 0.25, 0.5, 1.5, 2.0, 4.0)
SCALE_CAPS = ("1/8", "1/4", "1/2", "1.5x", "2x", "4x")
TURNS = ((90, 0, 0), (180, 0, 0), (270, 0, 0), (0, 1, 0), (0, 0, 1))
TURN_CAPS = ("rot 90", "rot 180", "rot 270", "mirror x", "mirror y")


def ring_for(rgb):
    """The outline colour for a chip: whichever of black and white the
    chip is NOT. A white ring on the white chip is a selection you cannot
    see, which is the one thing an outline exists to avoid — the task
    bar's rule, where the label colour flips on the bar's luminance."""
    r, g, b = rgb
    return C_INK if (r * 299 + g * 587 + b * 114) // 1000 > 140 else C_PAPER

state = {
    "hits": [],          # [{path,w,h,name}] from the last search
    "imgs": {},          # path -> surfer.Image, destroyed on the next search
    "glbs": {},          # path -> model BYTES (3d mode) — save and the
                         # inspector read these, so no second fetch
    "mode": "2d",        # which library the box searches — the toggle
    "sel": None,         # index into hits
    "dest": None,        # the folder saves go to, chosen in the dialog
    "colors": [],        # chosen SWATCHES names — an OR, see the docstring
    "size": {"minw": 0, "maxw": 0, "minh": 0, "maxh": 0},
    "dims": {},          # path -> [w, h] AS DELIVERED, which is not the
                         # sprite's own size when it had to be scaled
    "q": "",             # the query the current page belongs to
    "off": 0,            # first result on screen
    "total": 0,
    "glb_left": [],      # model paths still to fetch, GLB_CHUNK a time
    "glb_got": 0,        # ...and how many have landed this page
    "glb_miss": 0,
    "msg": "",
    "msg_fg": C_DIM,
    "busy": None,        # in-flight net.Request
    "dirty": True,
}

# A 3D page fills the same 28-cell grid as the sprites — and the fetch
# is CHUNKED, ten models a request, which is what makes that affordable:
# a model is 10-100 KB against a sprite's ~2, so one 28-model batch is
# up to a megabyte of base64 the device would have to hold and parse in
# a single breath. Ten at a time keeps the worst body a few hundred KB,
# the tiles fill in as each chunk lands (the grid already redraws as
# images arrive), and every request stays under the service's own batch
# cap — so the page grew without the server changing at all.
PER_PAGE_3D = 28
GLB_CHUNK = 10
TILT3D, YAW3D = 22.0, -35.0    # the tile's fixed three-quarter view
ZOOM3D = 200                   # the inspector's render target...
Z3S = 2.0 * ui.FIT             # ...and the sprite's scale over it


# ------------------------------------------------------------- the drawer
def home():
    """The user directory, without its trailing slash. Everything the
    dialog can reach is at or below this: it is what this machine means
    by home, and `..` out of it lands somewhere a Tulip app has no
    business writing to."""
    return fs.root().rstrip("/") or "/"


def save_to(app, hit, png):
    """Write one sprite into the app folder as `<ID>.png`. -> a message.

    **A PNG FILE, NOT `assets.py`.** This used to merge a `NAME = b'...'`
    binding into a generated Python module, which is what friend's art
    was before it became files — and friend deleted that for reasons
    that apply here word for word: an update rewrote the module from
    whatever manifest it emitted, so a second round that declared only
    what it was ADDING deleted the picture the first round wrote. A file
    cannot do that. Nothing touches `PBHC4.png` unless something writes
    `PBHC4.png`.

    It also makes the art ART: you can open it, edit it in pixie, drop a
    better one over it, or send the folder through World — none of which
    is true of a hundred kilobytes of byte literals in a source file the
    VM parses whether the app draws it or not.

    **AND THE NAME IS THE ID.** `hit["name"]` is `TILE_0106` for
    thirty-one different pictures, so two of them in one folder is a
    collision that overwrites the first and says nothing; the Kenney
    filename has exactly the same problem. The id is unique, and it is
    the same five characters printed under the picture on this screen —
    so the file, the row in atlas and the code drawing it all agree.
    """
    name = "%s.png" % (hit.get("id") or "art")
    dest = "%s/%s" % (app, name)
    try:
        os.stat(dest)
        return "%s is already in %s" % (name, app), C_WARN
    except OSError:
        pass
    try:
        with open(dest, "wb") as f:
            f.write(png)
        fs.sync()              # web's filesystem is not durable until this
    except OSError as e:
        return "could not write %s: %s" % (dest, e), C_WARN
    return "saved %s to %s   art.node(\"%s\", x, y)" % (name, app, name), C_OK


def save_model_to(app, hit, data):
    """Write one 3D model into the app folder as `<stem>.glb`.

    The bytes are the ones the grid already fetched — stripped to what
    surfer.mesh reads, with the kit's colormap EMBEDDED, so this one
    file is the whole model and `art.mesh("coin.glb")` needs no texture
    beside it. The stem rather than an id, because this library is 75
    descriptive names and not thirty-one files called tile_0106.
    """
    name = "%s.glb" % hit["name"]
    dest = "%s/%s" % (app, name)
    try:
        os.stat(dest)
        return "%s is already in %s" % (name, app), C_WARN
    except OSError:
        pass
    try:
        with open(dest, "wb") as f:
            f.write(data)
        fs.sync()              # web's filesystem is not durable until this
    except OSError as e:
        return "could not write %s: %s" % (dest, e), C_WARN
    return "saved %s to %s   art.mesh(\"%s\")" % (name, app, name), C_OK


# ------------------------------------------------------------- searching
_SAFE = ("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
         "0123456789-_.~")


def quote(s):
    """Percent-encode for a query string. MicroPython has no
    urllib.parse, and a search is exactly the string that needs it — the
    common query has a SPACE in it."""
    out = []
    for ch in s:
        if ch in _SAFE:
            out.append(ch)
        else:
            for b in ch.encode("utf-8"):
                out.append("%%%02X" % b)
    return "".join(out)


# A slider is 0..1; sizes people care about are not linear in it. This
# steps 0, 8, 16, 24 ... 256 so the small end — where tiles and icons
# live, and where a filter actually narrows anything — gets most of the
# travel it deserves, and every stop is a round number somebody would
# type.
SIZE_STOPS = (0, 8, 12, 16, 24, 32, 48, 64, 96, 128, 192, 256)


def px_of(v):
    """Slider value (0..1) -> one of SIZE_STOPS. 0 means no filter."""
    try:
        f = float(v)
    except Exception:          # noqa: BLE001 — a widget reporting oddly
        return 0
    i = int(f * (len(SIZE_STOPS) - 1) + 0.5)
    return SIZE_STOPS[max(0, min(i, len(SIZE_STOPS) - 1))]


# The live Atlas, so clear_results() can take its sprites down before it
# frees the pixels they draw from. A module-level function that has to
# reach into the app is a smell, but the alternative — freeing images and
# trusting the next redraw to catch up — is the crash below.
_view = [None]


def clear_results():
    """Drop the last search, and FREE ITS PIXELS.

    **SPRITES FIRST, THEN IMAGES.** A surfer Image is not released when
    Python drops it — only destroy() frees the pixels — and a sprite is
    an image plus a rectangle, so a sprite still in the tree after its
    image is destroyed draws from freed memory. That is a use-after-free
    and it ends the process, which is exactly how it was found: search,
    let a frame draw the grid, search again, and MicroPython exits with
    status 0 and no traceback anywhere.

    It was latent before the grid drew at native size, because nothing
    called frame() between two searches in a test. The ordering was
    always wrong; only the test was new.
    """
    v = _view[0]
    if v is not None:
        v.drop_sprites()
    for img in state["imgs"].values():
        try:
            img.destroy()
        except Exception:      # noqa: BLE001 — a torn-down image is fine
            pass
    state["imgs"] = {}
    state["dims"] = {}
    state["glbs"] = {}        # plain bytes; nothing to destroy
    state["glb_left"] = []    # a chunk chain in flight stops here
    state["glb_got"] = 0
    state["glb_miss"] = 0
    state["fresh"] = True     # redraw(): rebuild the sprites and badges
    state["hits"] = []
    state["sel"] = None


def search(q, off=0):
    if state["busy"] is not None:
        return
    q = (q or "").strip()
    # AN EMPTY SEARCH BROWSES, in both modes. The 3d library had this
    # from the start (a model library is a shelf you look along) and the
    # sprites refused with "type something" beside it — two rules for
    # one box, and the server's 400 went with it.
    clear_results()
    state["q"], state["off"] = q, max(0, off)
    say("searching...", C_DIM)
    if state["mode"] == "3d":
        state["busy"] = net.get(
            "%s/api/assets/search?q=%s&kind=3d&limit=%d&offset=%d"
            % (SERVER, quote(q), PER_PAGE_3D, state["off"]),
            done=found3d, timeout_ms=20000)
        return
    state["busy"] = net.get(
        "%s/api/assets/search?q=%s&limit=%d&offset=%d"
        % (SERVER, quote(q), PER_PAGE, state["off"]),
        done=found, timeout_ms=20000)


def found(r):
    state["busy"] = None
    if not r.ok:
        say("search failed: %s" % (r.error or "status %s" % r.status), C_WARN)
        return
    try:
        d = r.json() or {}
    except Exception:          # noqa: BLE001
        say("the server said something I could not read", C_WARN)
        return
    hits = d.get("hits") or []
    if not hits:
        # A FIVE-CHARACTER MISS IS ALMOST ALWAYS A MISTYPED ID, and the
        # server says so rather than leaving "nothing matched" to stand
        # for both "no such picture" and "you are one character out on a
        # code you read off this very screen".
        bad = (d.get("filters") or {}).get("bad_id")
        say("no sprite has the id %s — check it, or search for what the "
            "picture is" % bad if bad else "nothing matched", C_WARN)
        return
    state["hits"] = hits
    state["total"] = d.get("total", len(hits))
    say("%d-%d of %d — fetching pictures..."
        % (state["off"] + 1, state["off"] + len(hits), state["total"]), C_DIM)
    # ONE request for the lot; see the module docstring.
    state["busy"] = net.post(
        SERVER + "/api/assets/pngs",
        body=json.dumps({"paths": [h["path"] for h in hits], "size": TILE,
                         "anim": True}),
        headers={"Content-Type": "application/json"},
        done=drew, timeout_ms=45000)


def drew(r):
    state["busy"] = None
    if not r.ok:
        say("could not fetch the art: %s"
            % (r.error or "status %s" % r.status), C_WARN)
        return
    try:
        d = r.json() or {}
    except Exception:          # noqa: BLE001
        say("the pictures came back unreadable", C_WARN)
        return
    got = 0
    dims = d.get("dims") or {}
    for path, b64 in (d.get("pngs") or {}).items():
        try:
            state["imgs"][path] = surfer.image(binascii.a2b_base64(b64))
            state["dims"][path] = dims.get(path)
            got += 1
        except Exception:      # noqa: BLE001 — one bad sprite, not a bad page
            pass
    miss = len(d.get("missing") or [])
    say("%d-%d of %d%s — tap one, then Save"
        % (state["off"] + 1, state["off"] + got, state["total"],
           ", %d unavailable" % miss if miss else ""), C_OK)


def found3d(r):
    state["busy"] = None
    if not r.ok:
        say("search failed: %s" % (r.error or "status %s" % r.status), C_WARN)
        return
    try:
        d = r.json() or {}
    except Exception:          # noqa: BLE001
        say("the server said something I could not read", C_WARN)
        return
    hits = d.get("hits") or []
    if not hits:
        say("no model matches — try a simpler word, or an empty "
            "Search to browse everything", C_WARN)
        return
    state["hits"] = hits
    state["total"] = d.get("total", len(hits))
    state["glb_left"] = [h["path"] for h in hits]
    state["glb_got"] = 0
    state["glb_miss"] = 0
    next_glbs()


def next_glbs():
    """Fire the next chunk, or declare the page done.

    Called from `found3d` and from `got_glbs` — chaining a request out
    of the previous one's callback is the icon-then-upload shape world
    already uses, and it is what keeps `busy` honest: the page is in
    flight until the LAST chunk lands, so a second search cannot tear
    the grid out from under a fetch.
    """
    left = state["glb_left"]
    chunk, state["glb_left"] = left[:GLB_CHUNK], left[GLB_CHUNK:]
    if not chunk:
        state["busy"] = None
        miss = state["glb_miss"]
        say("%d-%d of %d%s — tap one, then Save"
            % (state["off"] + 1, state["off"] + state["glb_got"],
               state["total"],
               ", %d unavailable" % miss if miss else ""), C_OK)
        return
    say("%d-%d of %d — fetching models (%d/%d)..."
        % (state["off"] + 1, state["off"] + len(state["hits"]),
           state["total"], state["glb_got"], len(state["hits"])), C_DIM)
    state["busy"] = net.post(
        SERVER + "/api/assets/glbs",
        body=json.dumps({"paths": chunk}),
        headers={"Content-Type": "application/json"},
        done=got_glbs, timeout_ms=60000)


def got_glbs(r):
    """A chunk landed: keep the BYTES, render each into its tile, and
    chain the next chunk.

    The tile is rendered HERE, on the machine, because the machine has
    the renderer — the server never rasterises a model. One render per
    model per page at a fixed three-quarter view, the mesh destroyed
    the moment its tile is baked (the BYTES stay, for Save and the
    inspector), so a page costs its renders once and nothing per frame
    — the grid's bake-at-final-size rule with the baking local. The
    grid redraws as images arrive, so the page fills in chunk by chunk
    rather than all at once at the end.
    """
    state["busy"] = None
    if not r.ok:
        state["glb_left"] = []
        say("could not fetch the models: %s"
            % (r.error or "status %s" % r.status), C_WARN)
        return
    try:
        d = r.json() or {}
    except Exception:          # noqa: BLE001
        state["glb_left"] = []
        say("the models came back unreadable", C_WARN)
        return
    for path, b64 in (d.get("glbs") or {}).items():
        try:
            data = binascii.a2b_base64(b64)
            # textured: a painted model's detail lives inside faces,
            # and a one-shot tile render can afford the per-pixel path
            # rendered HERE, so at this screen's tile size: the grid's
            # 48 is the server's ceiling, and nothing here is the server
            t = F(TILE)
            m = surfer.mesh(data, None, True)
            img = surfer.image_new(t, t, 0, True)
            img.fill(C_BG)
            m.render(img, TILT3D, YAW3D, 0, t * 0.46, t / 2, t / 2, True)
            img.flush()
            m.destroy()
            state["glbs"][path] = data
            state["imgs"][path] = img
            state["dims"][path] = [t, t, 0, 0]
            state["glb_got"] += 1
        except Exception:      # noqa: BLE001 — one bad model, not a page
            state["glb_miss"] += 1
    state["glb_miss"] += len(d.get("missing") or [])
    next_glbs()


def say(msg, fg=C_DIM):
    state["msg"], state["msg_fg"] = msg, fg
    state["dirty"] = True


# ------------------------------------------------------------------- app
class Atlas(ui.App):
    def build(self):
        root = self.ui
        root.add(surfer.rect(0, 0, W, H, C_BG))
        root.add(surfer.rect(0, 0, W, TOP, C_TOP))
        root.add(surfer.label("Atlas", F(16), F(10), C_TEXT, ui.FONT_BIG))

        # NARROWER than it was, because the twelve colour chips have to
        # sit beside it and a search is usually two words — and narrower
        # again for the 2d/3d toggle, which lives IN the search row
        # because it changes what the box means.
        self.box = surfer.rect(F(100), F(8), F(180), F(28), C_PANEL)
        root.add(self.box)
        self.q = surfer.textinput(F(108), F(13), F(164), C_TEXT, UI)
        root.add(self.q)
        # BLANK, not a canned "space ship": the box is yours, and an
        # empty Search is a real answer now — it browses the whole
        # library, either mode.
        # FOCUSED, or there is no caret. A textinput draws text and a
        # caret and nothing else, and the caret is gated on the focus
        # flag — so an unfocused field looks like a label and types like
        # one too. There is only one field here, so it holds focus for
        # the life of the app rather than being handed it by a tap.
        self.q.focus(True)

        # WHICH LIBRARY: the sprites or the glTF models. One flat
        # button whose label IS the state, flipped by a tap — always
        # live, and its two labels get set_text'd on the flip (a label's
        # TEXT can change; only its colour cannot).
        self.mode_b = self.flat(root, F(286), F(8), F(44), F(28), "2d",
                                self.toggle_mode, UI)
        self.set_live(self.mode_b, True)

        go = surfer.button(F(336), F(8), F(56), F(28), "Search")
        go.callback = lambda _v: search(self.query())
        root.add(go)

        self.chips = []
        for i, (name, rgb) in enumerate(SWATCHES):
            x = SW_X + i * SW_PITCH
            g = surfer.group(x, F(8))
            g.set_clip(SW_BOX, SW_BOX)     # a group is hittable only with one
            # THREE RECTS, and the middle one is the reason. The ring
            # contrasts with the CHIP, so selecting white shows a black
            # ring — but a black ring on this dark bar has nothing to
            # read against at its outer edge. The plate under it is a
            # fixed light grey, so the selection reads against the bar
            # and the ring reads against the colour, whichever colour it
            # is. Every rect is set_color'd rather than made and
            # destroyed: a tap must never free the node it is running in.
            plate = surfer.rect(0, 0, SW_BOX, SW_BOX, C_TOP)
            ring = surfer.rect(F(2), F(2), SW_BOX - F(4), SW_BOX - F(4),
                               C_TOP)
            chip = surfer.rect(F(5), F(5), SW_BOX - F(10), SW_BOX - F(10),
                               surfer.rgb(*rgb))
            g.add(plate)
            g.add(ring)
            g.add(chip)
            g.on_touch = self.chipper(name)
            root.add(g)
            self.chips.append({"name": name, "plate": plate, "ring": ring,
                               "on": ring_for(rgb), "g": g})

        # Edit and Save, where the folder-cycling button used to be. Both
        # act on the SELECTED sprite, so both are dead until there is
        # one — `flat`, not `surfer.button`, for exactly that reason.
        self.edit_b = self.flat(root, F(838), F(8), F(80), F(28), "Edit",
                                lambda: self.want("edit"), UI)
        self.save_b = self.flat(root, F(928), F(8), F(80), F(28), "Save",
                                lambda: self.want("save"), UI)

        # ---- the size filters, as sliders --------------------------
        # The same four numbers the query understands (`maxw=32`), on the
        # screen, because a slider is how you say "about this big" and
        # typing is how you say "exactly 32" — both are wanted, so both
        # are here and the query is the one that gets SENT: the sliders
        # append their terms to it. Later wins in parse_filters, so a
        # slider that is set overrides the same name typed in the box.
        #
        # ZERO IS OFF, and the label says `any` there rather than `0` —
        # a filter you cannot turn off is worse than no filter, and a
        # min of 0 or a max of 0 both mean "do not bound this".
        self.sliders = {}
        self.slabels = {}
        self.f2d = []            # every 2D-only filter node, for the toggle
        sx = PAD
        for key, cap in (("minw", "min w"), ("maxw", "max w"),
                         ("minh", "min h"), ("maxh", "max h")):
            cl = surfer.label(cap, sx, TOP + F(8), C_DIM, UI)
            root.add(cl)
            self.f2d.append(cl)
            # 24 IS THE FLOOR, not a taste: surf_slider_new refuses a
            # horizontal slider shorter than its own cap, and the cap is
            # 24 tall. 22 raises `slider create failed` at build time.
            sl = surfer.slider(sx + F(44), TOP + F(6), F(128), F(24))
            sl.callback = self.slid(key)
            root.add(sl)
            self.sliders[key] = sl
            self.slabels[key] = surfer.label("any", sx + F(178),
                                             TOP + F(8), C_TEXT, UI)
            root.add(self.slabels[key])
            self.f2d.append(self.slabels[key])
            sx += F(232)

        # ...AND THE ONE FILTER THAT IS NOT A NUMBER. 177 animations out
        # of 39,713 is a needle nobody would find by typing, and it is
        # the thing you most want to narrow to when you are looking for
        # one — so it is a checkbox at the end of the row rather than a
        # query word people would have to be told about. It appends
        # `animated` to whatever was typed, exactly as the sliders append
        # theirs, so the box stays the whole truth of what was sent.
        self.anim_cb = surfer.checkbox(sx + F(6), TOP + F(7))
        # SEARCHES AT ONCE, like the colour chips and unlike the
        # sliders: a filter you have to press Search after is a filter
        # you tap twice. (`want()` is the Edit/Save route and refuses
        # without a selected sprite, which is not what this is.)
        #
        # AND WITH AN EMPTY BOX TOO, which the first cut refused on the
        # grounds that it would "ask for all 177" — that being precisely
        # what somebody ticking this box with nothing typed means. There
        # are 177 animations in 39,713 sprites; browsing them is the
        # whole reason for the control.
        self.anim_cb.callback = lambda _v: search(self.query())
        root.add(self.anim_cb)
        anim_l = surfer.label("anim", sx + F(34), TOP + F(8), C_DIM, UI)
        self.f2d.append(anim_l)
        # `anim`, not `animated`: the four slider columns leave about
        # 84px at the end of the row and the longer word ran off it.
        # Both spellings are the same filter server-side (_ANIM_WORDS),
        # so the term this appends is unchanged and only the legend is
        # shorter.
        root.add(anim_l)

        self.dot = surfer.rect(PAD, TOP + FILTERS_H + F(8), F(6), F(6),
                               C_DIM)
        root.add(self.dot)
        self.msg = surfer.label("", PAD + F(12), TOP + FILTERS_H + F(4),
                                C_DIM, UI)
        root.add(self.msg)

        # the results grid: one group per cell, built once and re-pointed
        self.cells = []
        gy = TOP + FILTERS_H + F(26)
        cw, ch = CELL_W - F(6), CELL_H - F(6)    # a cell's own plate
        for i in range(PER_PAGE):
            g = surfer.group(PAD + (i % COLS) * CELL_W,
                             gy + (i // COLS) * CELL_H)
            g.set_clip(cw, ch)                      # hittable, and bounded
            bg = surfer.rect(0, 0, cw, ch, C_PANEL)
            g.add(bg)
            # The badge is a CHILD OF THE CELL and drawn last, so a tap
            # finds it before the cell's own handler on the way up —
            # rally's rule for its play/discard marks.
            #
            # WHAT YOU HIT IS BIGGER THAN WHAT YOU SEE — the task bar's
            # rule, learned here the task bar's way. The badge drew and
            # HIT 18px, which is 2.7 mm on the 169 dpi panel: a seventh
            # of a finger, reported from the bench as a button that
            # cannot be pressed, while under a mouse in the SDL window
            # it felt fine — the exact trap CLAUDE.md warns chrome
            # about. The hit group is ZBOX (40px, 6.0 mm — the editor
            # dialog's row) filling the cell's top-right corner, with
            # the plate drawn inset; the art band only ever reaches
            # x=87 in a 126px cell, so the group covers art by at most
            # a pixel and costs the select tap nothing.
            zg = surfer.group(cw - ZBOX, 0)
            zg.set_clip(ZBOX, ZBOX)
            zx = ZBOX - ZPLATE - F(2)
            zg.add(surfer.rect(zx, F(4), ZPLATE, ZPLATE, C_ZOOM))
            zplus = surfer.label("+", 0, F(6), C_BG, UI)
            zplus.x_pos = zx + (ZPLATE - zplus.w) // 2
            zg.add(zplus)
            zg.on_touch = self.zoomer(i)
            zg.hidden = True
            nm = surfer.label("", F(4), CELL_H - F(34), C_TEXT, UI)
            g.add(nm)
            sz = surfer.label("", F(4), CELL_H - F(20), C_DIM, UI)
            g.add(sz)
            # THE ID, sharing the size row rather than taking a third
            # line — a cell is 96px and the art already has 54 of them,
            # so there is no room for a line and no need: `18x18` uses a
            # quarter of the width.
            #
            # It is the one string in this cell somebody TYPES, which is
            # why it is not dim. The name above it is `TILE_0106` for
            # thirty-one different pictures; this is the one that says
            # WHICH.
            cid = surfer.label("", F(78), CELL_H - F(20), C_OK, UI)
            g.add(cid)
            g.add(zg)
            g.on_touch = self.picker(i)
            g.hidden = True
            root.add(g)
            self.cells.append({"g": g, "bg": bg, "nm": nm, "sz": sz,
                               "cid": cid, "zoom": zg, "sprite": None,
                               "zoomed": False})
        # ---- the pager, UNDER THE LAST IMAGE ------------------------
        # It used to live in the title bar next to Search, which put "go
        # to the next screenful of pictures" as far from the pictures as
        # the screen allows. Here it is at the bottom right corner of the
        # grid, where the last thing you read is.
        py = gy + ROWS * CELL_H + F(4)
        grid_r = PAD + COLS * CELL_W - F(6)         # the last cell's edge
        self.pglabel = surfer.label("", PAD, py + F(9), C_DIM, UI)
        root.add(self.pglabel)
        self.next_p = self.flat(root, grid_r - PG_W, py, PG_W, PG_H, ">",
                                lambda: self.page(1))
        self.prev_p = self.flat(root, grid_r - PG_W * 2 - F(6), py, PG_W,
                                PG_H, "<", lambda: self.page(-1))

        # the two "a handler asked, the tick does it" slots
        self.pending = None
        self.bsp = None
        self.build_lightbox(root)
        _view[0] = self
        self.redraw()

    # -------------------------------------------------- a drawn button
    def flat(self, root, x, y, w, h, text, fn, font=None):
        """A button that can be DISABLED, drawn rather than a
        `surfer.button`.

        surfer's button has no disabled state, and its legend's colour is
        baked when the widget is made — so there is no way to grey one
        out. A rect CAN be recoloured (`set_color` guards on the node
        type, and is a silent no-op on a label — rally's rule), so the
        plate carries the state and the legend is TWO labels, a bright
        one and a dim one, with one hidden. That is exactly the trick
        rally uses for its inverse-video safety card, and for the same
        reason: a label's colour cannot change, so a second label IS what
        a colour change looks like here.

        Disabled, not absent. A control that vanishes when it cannot act
        moves its neighbour under your finger, and it also destroys the
        only clue about why nothing happened — `Save` greyed out next to
        a grid you have not tapped says "pick one" without a sentence.
        """
        font = font or ui.FONT_MID
        g = surfer.group(x, y)
        g.set_clip(w, h)               # a group is hittable only with one
        bg = surfer.rect(0, 0, w, h, C_PANEL)
        g.add(bg)
        on = surfer.label(text, 0, (h - F(20)) // 2, C_TEXT, font)
        off = surfer.label(text, 0, (h - F(20)) // 2, C_OFF, font)
        # Centred by MEASURING — a label carries the width of its own text
        # once built, so this stays right when the house face changes.
        on.x_pos = (w - on.w) // 2
        off.x_pos = (w - off.w) // 2
        g.add(on)
        g.add(off)
        b = {"g": g, "bg": bg, "on": on, "off": off, "live": None, "fn": fn}
        g.on_touch = self.tapper(b)
        root.add(g)
        self.set_live(b, False)
        return b

    def tapper(self, b):
        def hit(phase, x, y):
            if phase == surfer.TOUCH_UP and b["live"]:
                b["fn"]()
        return hit

    def set_live(self, b, live):
        if b["live"] == live:
            return                      # nothing moved; do not repaint
        b["live"] = live
        b["bg"].set_color(C_PANEL if live else C_DEAD)
        b["on"].hidden = not live
        b["off"].hidden = live

    def slid(self, key):
        """A slider moved: remember the px and relabel it."""
        def fn(v):
            n = px_of(v)
            state["size"][key] = n
            self.slabels[key].set_text("any" if not n else str(n))
        return fn

    def size_terms(self):
        """The filter row as query terms, appended to whatever was typed."""
        out = ["%s=%d" % (k, n)
               for k, n in sorted(state["size"].items()) if n]
        if self.anim_cb.value:
            out.append("animated")
        return " ".join(out)

    # -- the colour chips
    def chipper(self, name):
        """Tap a chip: add its word, or take it away again. Several are
        an OR (the server's rule), so this is a plain toggle and not a
        radio group — and the search runs at once, because a filter you
        have to press Search after is a filter you tap twice."""
        def hit(phase, x, y):
            if phase != surfer.TOUCH_UP:
                return
            picked = state["colors"]
            if name in picked:
                picked.remove(name)
            else:
                picked.append(name)
            state["dirty"] = True
            # unconditionally now: with an empty box a chip is still a
            # complete query ("everything green"), and an empty box with
            # no chips browses — both real searches since the 400 went
            search(self.query())
        return hit

    def toggle_mode(self):
        self.set_mode("3d" if state["mode"] == "2d" else "2d")

    def set_mode(self, m):
        """Swap libraries. The 2D-only filters HIDE rather than grey:
        colour, pixel size and animation are statements about sprites,
        and a row of controls that cannot mean anything is worse than
        the room they take. (Hiding moves nothing — the grid is below
        the filter row either way, so nothing lands under a finger.)"""
        if state["mode"] == m or state["busy"] is not None:
            return
        state["mode"] = m
        clear_results()
        state["q"], state["total"], state["off"] = "", 0, 0
        three = m == "3d"
        for c in self.chips:
            c["g"].hidden = three
        for sl in self.sliders.values():
            sl.node.hidden = three
        self.anim_cb.node.hidden = three
        for n in self.f2d:
            n.hidden = three
        # the toggle's label IS the state; both copies say the mode and
        # re-centre by measuring, the house rule
        for lab in (self.mode_b["on"], self.mode_b["off"]):
            lab.set_text(m)
            lab.x_pos = (F(44) - lab.w) // 2
        if self.lb_open:
            self.close_zoom()
        # no hint sentence: the toggle's label says which library, and
        # an empty Search browsing everything is true in both modes —
        # a message that mostly restated that carried a count that went
        # stale the first time the library grew
        say("")
        state["dirty"] = True

    def want(self, what):
        """A toolbar button asks; `frame()` acts.

        Edit PRESENTS ANOTHER APP and Save opens a dialog, and both of
        these run inside surfer's touch dispatch — from a node inside the
        very tree the change would disturb. The launcher's rule, and the
        editor's Quit button's: a tapped row asks, the tick does it.
        """
        if state["sel"] is None:
            say("tap a picture first", C_WARN)
            return
        self.pending = what

    def picker(self, i):
        """A tap SELECTS. Under surfer's 8px steal, so a flick across the
        grid does not pick whatever it passed."""
        def hit(phase, x, y):
            if phase == surfer.TOUCH_DOWN:
                self._down = (x, y)
            elif phase == surfer.TOUCH_UP and getattr(self, "_down", None):
                if abs(x - self._down[0]) < 6 and abs(y - self._down[1]) < 6:
                    if i < len(state["hits"]):
                        state["sel"] = i
                        h = state["hits"][i]
                        # THE ID LEADS THE LINE, because this line is
                        # what somebody reads out to friend. The path is
                        # still here — it is what the manifest gets —
                        # but it is not the part a person retypes.
                        if h.get("kind") == "3d":
                            # the ID leads, 2D's rule: it is what
                            # somebody reads out to friend, and it
                            # resolves to this exact model.
                            say("%s   %s   %d tris   %s kit   %s"
                                % (h.get("id") or "?", h["name"],
                                   h.get("tris", 0), h.get("kit", "?"),
                                   h["path"]))
                        else:
                            say("%s   %s%dx%d   %s"
                                % (h.get("id") or "?",
                                   h["label"] + "   "
                                   if h.get("label") else "",
                                   h["w"], h["h"], h["path"]))
                self._down = None
        return hit

    def drop_sprites(self):
        """Take every sprite out of the tree. Called before the images
        they draw from are freed — see clear_results()."""
        for c in self.cells:
            if c["sprite"] is not None:
                c["sprite"].destroy()
                c["sprite"] = None
            c["zoom"].hidden = True
            c["zoomed"] = False

    def page(self, d):
        """Move a screenful. The QUERY that produced this page is reused,
        not whatever is in the box now — retyping and then pressing `>`
        should not page through a search you can no longer see."""
        if state["busy"] is not None:
            return
        per = PER_PAGE_3D if state["mode"] == "3d" else PER_PAGE
        off = state["off"] + d * per
        if off < 0 or off >= state["total"]:
            return
        search(state["q"], off)

    def query(self):
        """What is typed, plus the chips, plus what the sliders say.

        The chips APPEND their word rather than filtering the answer here,
        so the query stays the single description of what was searched —
        the same bargain the sliders already made, and what keeps `>`
        able to re-run a page without knowing about any of this.

        In 3d mode the box alone is the query: colours, pixel sizes and
        the anim flag are statements about sprites, and their controls
        are hidden with them.
        """
        if state["mode"] == "3d":
            return self.q.text.strip()
        return " ".join(p for p in (self.q.text, " ".join(state["colors"]),
                                    self.size_terms()) if p.strip()).strip()

    # ---------------------------------------------------- the inspector
    def build_lightbox(self, root):
        """The `+` view: one sprite, every transform surfer can do to it.

        Built ONCE and shown, never built from inside a tap — `hidden` is
        write-only on a node so what is up has to be remembered anyway
        (`self.lb_open`), and rebuilding a fixed panel per tap is node
        pool churn for nothing. midicontrol's rule.

        THE SPRITES ARE MADE ONCE AND RE-POINTED. Every pane holds a
        sprite whose transform is set at build time and never changes;
        opening a different picture calls `set_src`-by-rebuild only for
        the image, because a sprite is an image plus a rectangle and the
        image is the only part that differs between two sprites here.
        """
        # IT LIVES IN THE APP'S OWN GROUP, and it used to be re-added to
        # the ROOT screen on open ("above the grid"). Nodes draw in add
        # order, so re-adding it last in this group is above the grid
        # just the same -- and a node on the root belongs to nobody:
        # deactivate hides the app's group and quit destroys it, and
        # the inspector was in neither. Close atlas with a model open
        # and its scrim, caption and X stayed composed over the next
        # app for the rest of the session -- reported as face_ball
        # starting on atlas's inspector.
        self.lb = surfer.group(0, 0)
        self.lb.set_clip(W, H)          # a group is hittable only with one
        # A SCRIM THAT SWALLOWS THE TAP, or the grid underneath takes it
        # and you select a different sprite through the picture you are
        # looking at.
        self.lb.add(surfer.rect(0, 0, W, H, C_BG))
        self.lb.on_touch = lambda ph, x, y: None
        self.lb_img = None
        self.lb_cap = surfer.label("", PAD, F(14), C_TEXT, ui.FONT_MID)
        self.lb.add(self.lb_cap)
        x_btn = surfer.button(W - F(60), F(10), F(44), F(30), "X")
        x_btn.callback = lambda _v: self.close_zoom()
        self.lb.add(x_btn)

        # Each pane is a clipped group so an oversized transform shows its
        # middle rather than spilling over its neighbour. 4x of anything
        # bigger than a quarter of the pane MUST overflow — that is what
        # 4x means — and clipping is the honest way to show it.
        self.panes = []
        for i in range(len(SCALES)):
            self.panes.append(self.pane(F(16 + i * 168), F(54), F(160),
                                        F(190), SCALE_CAPS[i]))
        # the original, in a WHITE box that says so: the reference every
        # other pane on this screen is a transform of.
        self.orig = self.pane(F(16), F(256), F(232), F(274), "original",
                              frame=C_PAPER)
        for i in range(len(TURNS)):
            self.panes.append(self.pane(F(264 + (i % 3) * 152),
                                        F(256 + (i // 3) * 140), F(144),
                                        F(130), TURN_CAPS[i]))
        self.bounce = self.pane(F(736), F(256), F(272), F(274), "bounce")
        # ...in the HEADER, because the panes fill the rest. They sat at
        # (264, 400) first, which is exactly where the second row of
        # transform panes starts — two lines of grey text printed across
        # the mirrored sprites.
        self.lb_detail = surfer.label("", F(300), F(18), C_DIM, UI)
        self.lb.add(self.lb_detail)
        self.lb_detail2 = surfer.label("", F(660), F(18), C_DIM, UI)
        self.lb.add(self.lb_detail2)
        self.bx = self.by = 8
        self.bvx, self.bvy = 3, 2
        # THE 3D PANE: one big box the model spins in, LIVE — a row of
        # stills cannot tell you whether a model reads, the cel strip's
        # own argument. It shares the lightbox with the 2D panes and the
        # open puts up whichever set the selection is; scale panes and
        # mirrors mean nothing on a thing you can simply turn.
        self.pane3 = self.pane(F(300), F(54), F(424), F(476), "")
        self.z3 = None      # {"mesh","img","spr","angle"} while open
        self.lb_3d = False
        self.lb.hidden = True
        self.lb_open = False
        root.add(self.lb)

    def pane(self, x, y, w, h, cap, frame=None):
        """One labelled box. `frame` draws a border in that colour — the
        original's white surround — as two rects rather than a stroke,
        since a rect is the only thing here whose colour can change."""
        g = surfer.group(x, y)
        g.set_clip(w, h)
        if frame is not None:
            g.add(surfer.rect(0, 0, w, h, frame))
            g.add(surfer.rect(F(3), F(3), w - F(6), h - F(6), C_BG))
        else:
            g.add(surfer.rect(0, 0, w, h, C_PANEL))
            g.add(surfer.rect(1, 1, w - 2, h - 2, C_BG))
        lab = surfer.label(cap, F(6), h - F(20),
                           C_DIM if frame is None else C_PAPER, UI)
        g.add(lab)
        self.lb.add(g)
        return {"g": g, "w": w, "h": h, "art": h - F(26), "sprite": None,
                "lab": lab}

    def zoomer(self, i):
        """The badge on cell i ASKS; `frame()` opens the inspector.

        Deferred like Save and Edit, and for the 3D branch it is
        load-bearing rather than hygiene: open_zoom3 builds sprites and
        re-fronts the lightbox where the 2D path only starts a net
        request (its node work happens in the callback, outside
        dispatch) — so acting here would rearrange the tree the touch
        dispatch is still walking. The launcher's rule.
        """
        def hit(phase, x, y):
            if phase == surfer.TOUCH_UP and i < len(state["hits"]):
                self.pending = ("zoom", i)
        return hit

    def open_zoom(self, h):
        if state["busy"] is not None:
            return
        if h.get("kind") == "3d":
            self.open_zoom3(h)
            return
        # ONE FETCH FEEDS EVERY PANE, capped so the biggest scale is still
        # a picture rather than a wall of pixels. A sprite can be 2048 px
        # and the screen is not; the caption says when we capped, which is
        # better than silently showing a scaled picture in a box whose
        # whole point is that it is not scaled.
        want = min(max(h["w"], h["h"]), ZOOM_SRC)
        say("loading %s at %dx%d..." % (h["name"], h["w"], h["h"]))
        state["busy"] = net.post(
            SERVER + "/api/assets/pngs",
            # TRIMMED, deliberately — this is the DISPLAY, which is what
            # the trim was decided for, and the caption below says so
            # when it happened. Save and Edit ask for the untrimmed file
            # instead; see save() and pixie's fetch().
            body=json.dumps({"paths": [h["path"]], "size": want}),
            headers={"Content-Type": "application/json"},
            done=lambda r: self.zoomed(r, h), timeout_ms=25000)

    def put(self, pane, img, dw, dh, scale=1.0, rot=0, mx=0, my=0):
        """Point one pane at the image under one transform, centred.

        The FOOTPRINT is computed rather than read back, because a
        sprite's w/h only become the transformed size once the transform
        is applied and we want to place it in the same breath.
        """
        if pane["sprite"] is not None:
            pane["sprite"].destroy()
            pane["sprite"] = None
        if img is None:
            return
        fw, fh = dw, dh
        if rot in (90, 270):
            fw, fh = dh, dw
        fw = int(fw * scale)
        fh = int(fh * scale)
        sp = surfer.sprite(img, (pane["w"] - fw) // 2,
                           (pane["art"] - fh) // 2)
        if scale != 1.0:
            sp.scale = scale
        if rot:
            sp.rot = rot
        if mx:
            sp.mirror_x = True
        if my:
            sp.mirror_y = True
        pane["g"].add(sp)
        pane["sprite"] = sp
        # THE CAPTION HAS TO STAY ON TOP OF THE ART. Nodes draw in the
        # order they were added, so a sprite added after the label covers
        # it — and at 4x it covers the whole pane, which left the one
        # picture that most needs naming as the only unnamed one. Detach
        # and re-add rather than reordering: this is the only lever surfer
        # gives, and it costs nothing at the rate this runs.
        pane["lab"].detach()
        pane["g"].add(pane["lab"])
        return sp

    def zoomed(self, r, h):
        state["busy"] = None
        if not r.ok:
            say("could not load it: %s"
                % (r.error or "status %s" % r.status), C_WARN)
            return
        try:
            d = r.json() or {}
            b64 = (d.get("pngs") or {}).get(h["path"])
            d3 = (d.get("dims") or {}).get(h["path"]) or (0, 0, 0)
            dw, dh = d3[0], d3[1]
        except Exception:      # noqa: BLE001
            b64 = None
        if not b64:
            say("that one did not come back", C_WARN)
            return
        self.drop_zoom()
        self.drop_zoom3()
        for p in [self.orig, self.bounce] + self.panes:
            p["g"].hidden = False
        self.pane3["g"].hidden = True
        self.lb_img = surfer.image(binascii.a2b_base64(b64))
        self.put(self.orig, self.lb_img, dw, dh)
        for i, s in enumerate(SCALES):
            self.put(self.panes[i], self.lb_img, dw, dh, scale=s)
        for i, (rot, mx, my) in enumerate(TURNS):
            self.put(self.panes[len(SCALES) + i], self.lb_img, dw, dh,
                     rot=rot, mx=mx, my=my)
        self.bsp = self.put(self.bounce, self.lb_img, dw, dh)
        self.bw, self.bh = dw, dh
        self.bx = self.by = 6
        self.bvx, self.bvy = 3, 2
        # The inspector is where somebody DECIDES this is the picture, so
        # the id is in the caption beside the name rather than buried in
        # the path line under it.
        self.lb_cap.set_text("%s   %s   %dx%d"
                             % (h.get("id") or "?", h["name"],
                                h["w"], h["h"]))
        self.lb_detail.set_text(h["path"][:52])
        self.lb_detail2.set_text(
            "source %dx%d%s" % (dw, dh,
                                "  (capped from %dx%d)" % (h["w"], h["h"])
                                if (len(d3) > 2 and d3[2]) else
                                ("  (trimmed of transparent padding)"
                                 if (dw, dh) != (h["w"], h["h"]) else "")))
        self.lb.hidden = False
        self.lb_open = True
        self.lb.detach()
        self.ui.group.add(self.lb)         # above the grid, IN the app
        say("")

    def open_zoom3(self, h):
        """The 3D inspector: no fetch — the page's bytes are in hand.

        Renders at ZOOM3D and lets the sprite's scale double it, the
        machine's own rule: the render is the cost and the scale is
        free, so the big picture is bought at the small picture's price.
        """
        data = state["glbs"].get(h["path"])
        if data is None:
            say("that one did not arrive", C_WARN)
            return
        self.drop_zoom()
        self.drop_zoom3()
        try:
            m = surfer.mesh(data, None, True)   # textured, like the tiles
            img = surfer.image_new(ZOOM3D, ZOOM3D, 0, True)
        except Exception as e:             # noqa: BLE001
            say("could not load it: %s" % e, C_WARN)
            return
        side = int(ZOOM3D * Z3S)
        sp = surfer.sprite(img, (self.pane3["w"] - side) // 2,
                           (self.pane3["art"] - side) // 2)
        sp.scale = Z3S
        self.pane3["g"].add(sp)
        self.pane3["lab"].detach()          # the caption stays on top
        self.pane3["g"].add(self.pane3["lab"])
        self.z3 = {"mesh": m, "img": img, "spr": sp, "angle": 0.0,
                   "tilt": 20.0, "drag": None, "shown": None}
        self.lb_3d = True
        for p in [self.orig, self.bounce] + self.panes:
            p["g"].hidden = True
        self.pane3["g"].hidden = False
        self.lb_cap.set_text("%s   %s   %d tris   %s kit"
                             % (h.get("id") or "?", h["name"],
                                h.get("tris", 0), h.get("kit", "?")))
        self.lb_detail.set_text(h["path"][:52])
        self.lb_detail2.set_text("%d KB, texture embedded - drag to spin"
                                 % (len(data) // 1024))
        self.lb.hidden = False
        self.lb_open = True
        self.lb.detach()
        self.ui.group.add(self.lb)         # above the grid, IN the app
        say("")

    def step_spin(self, pts=None):
        """One frame of the inspector's turntable — the render happens
        HERE, on the app's own frame, the lowpoly app's contract.

        A DRAG STEERS IT, lowpoly's own gesture: sideways spins, up and
        down tilts (clamped so it cannot go over the pole), and the
        turntable resumes when the finger lifts. The contacts are
        POLLED, so no scrim can eat them — and taken as an ARGUMENT
        (pixie's rule: a gesture handler takes the contact list),
        because `surfer.touches()` asks the HAL what is on the glass
        and a test cannot put a synthetic finger there.

        A frame where nothing moved renders nothing: a held-still
        finger would otherwise redraw an identical picture at frame
        rate, which on the device is milliseconds for no pixels.
        """
        z = self.z3
        if z is None:
            return
        if pts is None:
            pts = surfer.touches()
        if pts:
            t = pts[0]
            d = z["drag"]
            if d and d[0] == t[0]:
                z["angle"] += (t[1] - d[1]) * 0.5
                z["tilt"] = max(-80.0, min(80.0,
                                z["tilt"] + (t[2] - d[2]) * 0.3))
            z["drag"] = (t[0], t[1], t[2])
        else:
            z["drag"] = None
            z["angle"] += 2.0
        now = (z["angle"], z["tilt"])
        if z["shown"] == now:
            return
        z["shown"] = now
        z["img"].fill(C_BG)
        z["mesh"].render(z["img"], z["tilt"], z["angle"], 0, ZOOM3D * 0.46,
                         ZOOM3D / 2, ZOOM3D / 2, True)
        z["img"].flush()
        z["spr"].damage()

    def drop_zoom3(self):
        """Sprite, then image, then mesh — the order everything here
        dies in, because a node outliving its image draws freed memory."""
        z = self.z3
        if z is not None:
            z["spr"].destroy()
            z["img"].destroy()
            z["mesh"].destroy()
            self.z3 = None
        self.lb_3d = False

    def step_bounce(self):
        """One frame of the bouncing sprite. Position only — nothing is
        made or freed here, because this runs sixty times a second."""
        sp = getattr(self, "bsp", None)
        if sp is None:
            return
        w, h = self.bounce["w"] - self.bw, self.bounce["art"] - self.bh
        if w <= 0 or h <= 0:
            return                     # too big to bounce; sit still
        self.bx += self.bvx
        self.by += self.bvy
        if self.bx <= 0 or self.bx >= w:
            self.bvx = -self.bvx
            self.bx = max(0, min(self.bx, w))
        if self.by <= 0 or self.by >= h:
            self.bvy = -self.bvy
            self.by = max(0, min(self.by, h))
        sp.x_pos = self.bx
        sp.y_pos = self.by

    def drop_zoom(self):
        """Every sprite out of the tree, THEN the pixels. clear_results()'
        rule: a sprite outliving its image draws from freed memory, and
        MicroPython dies with status 0 and no traceback."""
        for p in [self.orig, self.bounce] + self.panes:
            if p["sprite"] is not None:
                p["sprite"].destroy()
                p["sprite"] = None
        self.bsp = None
        if self.lb_img is not None:
            self.lb_img.destroy()
            self.lb_img = None

    def close_zoom(self):
        self.lb.hidden = True
        self.lb_open = False
        # the turntable's render runs per frame while it is up, so
        # closing frees it rather than leaving a hidden model spinning
        self.drop_zoom3()

    # ------------------------------------------------- the save dialog
    def open_folders(self):
        """Where should this sprite go? — ui.pick, folders only.

        This was a dialog of its own, and its docstring said the title
        IS the answer: the folder you are standing in is the selection,
        so there is nothing to highlight and OK means "here". That is
        exactly `dirs=True` with `exts=()` now, and the shared picker
        says the same thing in its own path line.

        It starts where you last saved rather than at home — the one
        thing this caller remembers, and worth keeping: saving a second
        sprite into the same app folder is the common case.
        """
        ui.pick(self.save_into, title="Save into which folder?",
                ok="Save here", exts=(), dirs=True,
                start=state["dest"] or home())

    def save_into(self, path):
        state["dest"] = path
        self.do_save()

    def do_save(self):
        i = state["sel"]
        if i is None or i >= len(state["hits"]):
            say("tap a picture first", C_WARN)
            return
        if not state["dest"]:
            say("no folder chosen", C_WARN)
            return
        h = state["hits"][i]
        if h.get("kind") == "3d":
            # NO FETCH: the grid already holds the model's whole bytes —
            # they are what the tile was rendered from — and the file
            # the server would send is those exact bytes.
            data = state["glbs"].get(h["path"])
            if data is None:
                say("that one did not arrive", C_WARN)
                return
            msg, fg = save_model_to(state["dest"], h, data)
            say(msg, fg)
            return
        img = state["imgs"].get(h["path"])
        if img is None:
            say("that one did not arrive", C_WARN)
            return
        # RE-FETCH THE BYTES rather than reading them back off the Image:
        # surfer hands out no pixel reader, and the app wants the PNG the
        # server made, not a re-encode of a decoded one.
        want = min(max(h["w"], h["h"]), SRC_MAX)
        state["busy"] = net.post(
            SERVER + "/api/assets/pngs",
            # `anim` MATCHES THE SEARCH, and it did not. The grid asks
            # for animations and plays them, so a walk cycle is walking
            # on screen — and this call left the flag off, so what
            # landed in the folder was frame one, silently. You saved
            # the thing you were watching and got a still of it.
            #
            # The strip is an ordinary PNG carrying an `Animation` chunk
            # (python/anim.py), and `art.node()` reads that chunk and
            # returns a playing filmstrip, so the saved file works as an
            # animation with nothing else to do.
            #
            # `trim` IS OFF HERE, and `size` IS THE SPRITE'S OWN — both
            # for the same reason the bytes are re-fetched at all: what
            # this writes is a FILE. Trimming and downscaling are both
            # DISPLAY decisions, made so a screenful of mixed sheet art
            # reads evenly at 48 px a tile, and this call inherited the
            # grid's numbers wholesale: a 50x50 sprite went into
            # somebody's app folder as a 48x48 with its padding gone,
            # having been resampled for no reason anybody asked for.
            # A ceiling is not a target — anything under it now arrives
            # untouched, so what lands on the disk is the size atlas
            # printed under the picture.
            body=json.dumps({"paths": [h["path"]], "size": want,
                             "anim": True, "trim": False}),
            headers={"Content-Type": "application/json"},
            done=lambda r: self.saved(r, h), timeout_ms=20000)
        # SAY THE SIZE, because the whole point of the two flags above is
        # that it is the sprite's own — and on the one sprite in the
        # library too big for the service, say that instead of printing a
        # number the file will not have.
        if max(h["w"], h["h"]) <= SRC_MAX:
            say("saving %s at %dx%d..." % (h.get("id") or h["name"],
                                           h["w"], h["h"]))
        else:
            say("saving %s, capped to %d px..."
                % (h.get("id") or h["name"], SRC_MAX))

    def saved(self, r, h):
        state["busy"] = None
        if not r.ok:
            say("could not fetch it to save: %s"
                % (r.error or "status %s" % r.status), C_WARN)
            return
        try:
            b64 = ((r.json() or {}).get("pngs") or {}).get(h["path"])
        except Exception:      # noqa: BLE001
            b64 = None
        if not b64:
            say("the server did not send that one back", C_WARN)
            return
        msg, fg = save_to(state["dest"], h, binascii.a2b_base64(b64))
        say(msg, fg)

    def redraw(self):
        self.msg.set_text(state["msg"][:110])
        for c in self.chips:
            on = c["name"] in state["colors"]
            c["plate"].set_color(C_ZOOM if on else C_TOP)
            c["ring"].set_color(c["on"] if on else C_TOP)
        # Edit and Save act on the selection, so they are dead without
        # one. Paging is dead at the ends. Both through the same helper.
        live = (state["sel"] is not None
                and state["sel"] < len(state["hits"]))
        sel3d = (live and
                 state["hits"][state["sel"]].get("kind") == "3d")
        # pixie edits PIXELS; a model has none to hand it. Dead rather
        # than absent, the button's own rule.
        self.set_live(self.edit_b, live and not sel3d)
        self.set_live(self.save_b, live)
        # THE PAGE SIZE FOLLOWS THE MODE. A 3D page is twelve, and this
        # read PER_PAGE unconditionally — so in 3d the label claimed
        # "1-28 of 75" over twelve tiles, and `>` went dead at offset 60
        # with a page still to go (60+28 is past 75; 60+12 is not).
        # page() already stepped by the right number; the display and
        # the liveness were the halves left behind.
        per = PER_PAGE_3D if state["mode"] == "3d" else PER_PAGE
        self.set_live(self.prev_p, state["off"] > 0)
        self.set_live(self.next_p,
                      state["off"] + per < state["total"])
        if state["total"]:
            self.pglabel.set_text(
                "%d-%d of %d" % (state["off"] + 1,
                                 min(state["off"] + per,
                                     state["total"]), state["total"]))
        else:
            self.pglabel.set_text("")
        # THE COLOUR LIVES IN A RECT, never in type: set_color guards on
        # the node type and is a silent no-op on a label, so the message
        # text is built once in one colour and a dot beside it carries
        # ok/warning. rally's rule, and midicontrol's.
        self.dot.set_color(state["msg_fg"])
        if state.get("fresh"):
            state["fresh"] = False
            for c in self.cells:
                if c["sprite"] is not None:
                    c["sprite"].destroy()
                    c["sprite"] = None
                c["zoom"].hidden = True
                c["zoomed"] = False
        for i, c in enumerate(self.cells):
            if i >= len(state["hits"]):
                c["g"].hidden = True
                c["zoom"].hidden = True
                c["zoomed"] = False
                continue
            h = state["hits"][i]
            c["g"].hidden = False
            c["bg"].set_color(C_SEL if state["sel"] == i else C_PANEL)
            c["nm"].set_text(h["name"][:16])
            if h.get("kind") == "3d":
                # a model's numbers are its cost, not its pixels — and
                # the ID is in the same green slot the sprites print
                # theirs in: models draw from the same id well now, and
                # it is the one string in this cell somebody TYPES. The
                # kit still shows in the tap's status line and the
                # inspector.
                c["cid"].set_text(h.get("id") or h.get("kit") or "")
                c["sz"].set_text("%d tris" % h.get("tris", 0))
            else:
                c["cid"].set_text(h.get("id") or "")
                if h.get("frames"):
                    c["sz"].set_text("%dx%d  %df"
                                     % (h["w"], h["h"], h["frames"]))
                else:
                    c["sz"].set_text("%dx%d" % (h["w"], h["h"]))
            img = state["imgs"].get(h["path"])
            if img is not None and c["sprite"] is None:
                # AT ITS OWN SIZE, centred in the cell. The server sends
                # a sprite that already fits at its native pixels and only
                # scales the ones that do not, so this is a plain blit and
                # a 16x16 tile looks like a 16x16 tile beside a 48px one.
                d3 = state["dims"].get(h["path"]) or (TILE, TILE, 0)
                dw, dh = d3[0], d3[1]
                # AN ANIMATION IS ONE RESULT AND IT PLAYS. The server
                # collapses a group into its leader and sends the whole
                # thing as one filmstrip, so the grid shows a walk cycle
                # walking rather than five stills of the same character
                # taking up five cells of a page you were browsing.
                nfr = h.get("frames") or 0
                if nfr > 1:
                    sp = surfer.filmstrip(img, dw, dh,
                                          (CELL_W - F(6) - dw) // 2,
                                          F(6) + (ART_H - dh) // 2)
                    sp.fps = ANIM_FPS
                else:
                    sp = surfer.sprite(img, (CELL_W - F(6) - dw) // 2,
                                       F(6) + (ART_H - dh) // 2)
                c["g"].add(sp)
                c["sprite"] = sp
                # THE BADGE IS ON EVERY PICTURE NOW. It used to appear
                # only on the ones the server had scaled, which made it a
                # warning ("this is not its real size") rather than a
                # control — and left most of the grid with no way into
                # the inspector at all. Every sprite is worth looking at
                # closely, so every cell offers it.
                c["zoom"].hidden = False
                # ...and RECORDED, because `hidden` is write-only on a
                # node: nothing can read back which badges are up, so the
                # app says what it drew the way taskbar.layout() does.
                c["zoomed"] = True
                # THE SERVER SAYS whether it scaled — comparing dw/dh to
                # the index size is wrong, because trim() drops
                # transparent padding first and an untouched sprite then
                # looks scaled. The `.` is the only remaining hint that
                # what is on screen is not the sprite's own pixels.
                if len(d3) > 2 and d3[2]:
                    c["sz"].set_text("%dx%d ." % (h["w"], h["h"]))
            elif img is None and c["sprite"] is not None:
                c["sprite"].destroy()
                c["sprite"] = None

    def frame(self):
        # KEYS ONLY WHEN NOTHING IS OVER THE APP. A modal that lets Enter
        # start a search behind it is not modal, and the query box has no
        # business collecting the keystrokes aimed at a dialog.
        keys = surfer.keys()
        if not (ui.pick_open() or self.lb_open):
            for kind, text, _shift, _ctrl in keys:
                if kind == surfer.KEY_ENTER:
                    search(self.query())
                else:
                    self.q.key((kind, text, _shift))
        # the deferred half of every handler that would disturb the tree
        # it is running in — see want() and folder_tap()
        if self.pending is not None:
            what, self.pending = self.pending, None
            if what == "save":
                self.open_folders()
            elif what == "edit":
                self.to_pixie()
            elif isinstance(what, tuple) and what[0] == "zoom":
                if what[1] < len(state["hits"]):
                    self.open_zoom(state["hits"][what[1]])
        if self.lb_open:
            if self.lb_3d:
                self.step_spin()
            else:
                self.step_bounce()
        if state["dirty"] or state["imgs"]:
            state["dirty"] = False
            self.redraw()
        return True

    def to_pixie(self):
        """Hand the selected sprite to the pixel editor.

        Through `appdata`, not through an import: the two apps are
        separate screens with separate lifetimes, and a module-level
        handshake would tie pixie's startup to atlas still being alive.
        A file is the thing both can read whichever order they run in.
        """
        h = state["hits"][state["sel"]]
        try:
            import appdata
            appdata.save("pixie", {"path": h["path"], "name": h["name"],
                                   "w": h["w"], "h": h["h"],
                                   "server": SERVER})
        except Exception as e:             # noqa: BLE001
            say("could not hand it over: %s" % e, C_WARN)
            return
        try:
            ui.start("pixie")
        except Exception as e:             # noqa: BLE001
            say("pixie would not start: %s" % e, C_WARN)

    def closing(self):
        clear_results()
        self.drop_zoom()
        self.drop_zoom3()
        _view[0] = None


if __name__ == "__main__":
    surfer.init(ui.W, ui.H)
Atlas().present()
if __name__ == "__main__":
    ui.run_standalone()
