"""atlas — 39,713 pieces of Kenney art, searched from the machine.

    import atlas

Type what you want, see it, save it into one of your app folders. The
art lives in surfer's repo and the searching lives on the asset_search
service (server/asset_api.py); this end does the typing, the drawing and
the saving.

SIZE FILTERS ARE PART OF THE QUERY, not four more fields to tab through:
`grass maxw=32`, `ship min=16 max=64`. One box does the whole job, which
is what a machine with a touchscreen and maybe a keyboard wants — and it
is the shape "green grass max w=32" will want when the index grows
colours.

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

SAVING WRITES `assets.py`, not a loose PNG, because that is what a Tulip
app already reads: `import assets; surfer.image(assets.SHIP_A)`. It
MERGES — reads what is there, adds the new name, writes it back — and
keeps the `# ASSETS` manifest comments that friend's server leaves
behind, so a later friend round can still see what the folder has and
will not delete it. Replacing the file instead is exactly the bug that
cost friend an app's art.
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
SERVER = "https://asset-search-production-a7df.up.railway.app"

TOP = 44
FILTERS_H = 38           # the size-slider row, under the title bar
PAD = 12
TILE = 48                # the CEILING the server scales down to, not a
                         # target: anything smaller arrives at its own size
CELL_W, CELL_H = 132, 96      # one result: art, name, size
ART_H = 54               # the art band inside a cell
LB_MAX = 400             # the light box caps at what the screen can show
COLS = 7
ROWS = 4
PER_PAGE = COLS * ROWS

C_BG = surfer.rgb(18, 22, 30)
C_TOP = surfer.rgb(38, 48, 66)
C_PANEL = surfer.rgb(28, 35, 48)
C_SEL = surfer.rgb(64, 92, 132)
C_TEXT = surfer.rgb(226, 232, 240)
C_DIM = surfer.rgb(148, 163, 184)
C_OK = surfer.rgb(134, 239, 172)
C_WARN = surfer.rgb(252, 211, 77)
C_ZOOM = surfer.rgb(200, 210, 226)

UI = ui.FONT_SMALL

state = {
    "hits": [],          # [{path,w,h,name}] from the last search
    "imgs": {},          # path -> surfer.Image, destroyed on the next search
    "sel": None,         # index into hits
    "app": None,         # the folder saves go to
    "size": {"minw": 0, "maxw": 0, "minh": 0, "maxh": 0},
    "dims": {},          # path -> [w, h] AS DELIVERED, which is not the
                         # sprite's own size when it had to be scaled
    "q": "",             # the query the current page belongs to
    "off": 0,            # first result on screen
    "total": 0,
    "msg": "",
    "msg_fg": C_DIM,
    "busy": None,        # in-flight net.Request
    "dirty": True,
}


# ------------------------------------------------------------- the drawer
def folders():
    """Every app folder here: one with a main.py in it. friend's rule,
    so the two agree about what an app is."""
    out = []
    try:
        for name in sorted(os.listdir(".")):
            try:
                os.stat("%s/main.py" % name)
            except OSError:
                continue
            out.append(name)
    except OSError:
        pass
    return out


def read_assets(app):
    """-> (text, set of names already in it). Missing file is empty."""
    try:
        with open("%s/assets.py" % app) as f:
            text = f.read()
    except OSError:
        return "", set()
    names = set()
    for line in text.split("\n"):
        head = line.split("=")[0].strip()
        # NOT isalnum(): MicroPython's str has isalpha and isdigit and
        # NOT that one, which is in tulip5's CLAUDE.md because it took
        # the editor down once. It raises here rather than at a redraw,
        # but it raises just the same.
        if (head and head.isupper()
                and all(c.isalpha() or c.isdigit() or c == "_"
                        for c in head)):
            names.add(head)
    return text, names


def save_to(app, hit, png):
    """Add one sprite to the folder's assets.py. -> a message.

    MERGES rather than rewrites, and keeps the `# ASSETS` manifest lines
    the friend server writes: that block is how a later friend round
    knows what art the app already has, and dropping it is how the art
    gets deleted from under code that still draws it.
    """
    text, have = read_assets(app)
    name = hit["name"]
    if name in have:
        return "%s is already in %s" % (name, app), C_WARN
    body = text.rstrip("\n")
    if not body:
        body = ("# Art from atlas (Kenney, CC0 — kenney.nl).\n"
                "# PNG bytes; hand one to surfer.image().")
    # the manifest block has to stay LAST, so a new name goes above it
    head, sep, man = body.partition("\n# ASSETS")
    head = head.rstrip("\n") + "\n%s = %r\n" % (name, png)
    man = (sep + man) if sep else (
        "\n# ASSETS (the block that baked this; keep the lines you still use)")
    man = man.rstrip("\n") + "\n#   %s = %s @ %d\n" % (name, hit["path"], TILE)
    try:
        with open("%s/assets.py" % app, "w") as f:
            f.write(head + man)
        fs.sync()              # web's filesystem is not durable until this
    except OSError as e:
        return "could not write %s: %s" % (app, e), C_WARN
    return "saved %s to %s/assets.py" % (name, app), C_OK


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
    state["fresh"] = True     # redraw(): rebuild the sprites and badges
    state["hits"] = []
    state["sel"] = None


def search(q, off=0):
    if state["busy"] is not None:
        return
    q = (q or "").strip()
    if not q:
        say("type something to look for", C_WARN)
        return
    clear_results()
    state["q"], state["off"] = q, max(0, off)
    say("searching...", C_DIM)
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
        say("nothing matched", C_WARN)
        return
    state["hits"] = hits
    state["total"] = d.get("total", len(hits))
    say("%d-%d of %d — fetching pictures..."
        % (state["off"] + 1, state["off"] + len(hits), state["total"]), C_DIM)
    # ONE request for the lot; see the module docstring.
    state["busy"] = net.post(
        SERVER + "/api/assets/pngs",
        body=json.dumps({"paths": [h["path"] for h in hits], "size": TILE}),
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


def say(msg, fg=C_DIM):
    state["msg"], state["msg_fg"] = msg, fg
    state["dirty"] = True


# ------------------------------------------------------------------- app
class Atlas(ui.App):
    def build(self):
        root = self.ui
        root.add(surfer.rect(0, 0, W, H, C_BG))
        root.add(surfer.rect(0, 0, W, TOP, C_TOP))
        root.add(surfer.label("Atlas", 16, 10, C_TEXT, ui.FONT_BIG))

        self.box = surfer.rect(150, 8, 420, 28, C_PANEL)
        root.add(self.box)
        self.q = surfer.textinput(158, 13, 404, C_TEXT, UI)
        root.add(self.q)
        self.q.text = "space ship"
        # FOCUSED, or there is no caret. A textinput draws text and a
        # caret and nothing else, and the caret is gated on the focus
        # flag — so an unfocused field looks like a label and types like
        # one too. There is only one field here, so it holds focus for
        # the life of the app rather than being handed it by a tap.
        self.q.focus(True)

        go = surfer.button(580, 8, 70, 28, "Search")
        go.callback = lambda _v: search(self.query())
        # PAGES, not scrolling: a grid of pictures is something you look
        # at a screenful at a time, and the server already answers with a
        # `total` and takes an `offset`. Both buttons are always here —
        # one that appears and disappears moves the other one under your
        # finger — and they simply do nothing at the ends.
        prev_b = surfer.button(658, 8, 34, 28, "<")
        next_b = surfer.button(696, 8, 34, 28, ">")
        prev_b.callback = lambda _v: self.page(-1)
        next_b.callback = lambda _v: self.page(1)
        root.add(prev_b)
        root.add(next_b)
        root.add(go)

        self.save = surfer.button(W - 210, 8, 90, 28, "Save")
        self.save.callback = lambda _v: self.do_save()
        root.add(self.save)
        # A BUTTON'S LABEL IS BAKED AT CREATION -- set_label is the tabs
        # widget's alone -- so the folder name is a LABEL beside the
        # button rather than on it. A label's text can change; its colour
        # cannot, which is fine here because this one is always dim.
        self.folder_b = surfer.button(W - 112, 8, 46, 28, "app")
        self.folder_b.callback = lambda _v: self.next_folder()
        root.add(self.folder_b)
        self.folder_l = surfer.label("-", W - 62, 14, C_TEXT, UI)
        root.add(self.folder_l)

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
        sx = PAD
        for key, cap in (("minw", "min w"), ("maxw", "max w"),
                         ("minh", "min h"), ("maxh", "max h")):
            root.add(surfer.label(cap, sx, TOP + 8, C_DIM, UI))
            # 24 IS THE FLOOR, not a taste: surf_slider_new refuses a
            # horizontal slider shorter than its own cap, and the cap is
            # 24 tall. 22 raises `slider create failed` at build time.
            sl = surfer.slider(sx + 44, TOP + 6, 128, 24)
            sl.callback = self.slid(key)
            root.add(sl)
            self.sliders[key] = sl
            self.slabels[key] = surfer.label("any", sx + 178, TOP + 8,
                                             C_TEXT, UI)
            root.add(self.slabels[key])
            sx += 232

        self.dot = surfer.rect(PAD, TOP + FILTERS_H + 8, 6, 6, C_DIM)
        root.add(self.dot)
        self.msg = surfer.label("", PAD + 12, TOP + FILTERS_H + 4, C_DIM, UI)
        root.add(self.msg)

        # the results grid: one group per cell, built once and re-pointed
        self.cells = []
        gy = TOP + FILTERS_H + 26
        for i in range(PER_PAGE):
            g = surfer.group(PAD + (i % COLS) * CELL_W,
                             gy + (i // COLS) * CELL_H)
            g.set_clip(CELL_W - 6, CELL_H - 6)      # hittable, and bounded
            bg = surfer.rect(0, 0, CELL_W - 6, CELL_H - 6, C_PANEL)
            g.add(bg)
            # The badge is a CHILD OF THE CELL and drawn last, so a tap
            # finds it before the cell's own handler on the way up —
            # rally's rule for its play/discard marks.
            zg = surfer.group(CELL_W - 6 - 20, ART_H - 8)
            zg.set_clip(18, 18)
            zg.add(surfer.rect(0, 0, 18, 18, C_ZOOM))
            zg.add(surfer.label("+", 6, 1, C_BG, UI))
            zg.on_touch = self.zoomer(i)
            zg.hidden = True
            nm = surfer.label("", 4, CELL_H - 34, C_TEXT, UI)
            g.add(nm)
            sz = surfer.label("", 4, CELL_H - 20, C_DIM, UI)
            g.add(sz)
            g.add(zg)
            g.on_touch = self.picker(i)
            g.hidden = True
            root.add(g)
            self.cells.append({"g": g, "bg": bg, "nm": nm, "sz": sz,
                               "zoom": zg, "sprite": None, "zoomed": False})
        self.lb_sprite = None
        self.build_lightbox(root)
        _view[0] = self
        self.pick_folder(0)
        self.redraw()

    def slid(self, key):
        """A slider moved: remember the px and relabel it."""
        def fn(v):
            n = px_of(v)
            state["size"][key] = n
            self.slabels[key].set_text("any" if not n else str(n))
        return fn

    def size_terms(self):
        """The slider row as query terms, appended to whatever was typed."""
        return " ".join("%s=%d" % (k, n)
                        for k, n in sorted(state["size"].items()) if n)

    # -- the folder saves go to
    def pick_folder(self, i):
        fs_ = folders()
        state["app"] = fs_[i % len(fs_)] if fs_ else None
        self.folder_l.set_text((state["app"] or "-")[:8])

    def next_folder(self):
        fs_ = folders()
        if not fs_:
            say("no app folders here — friend makes one with /new", C_WARN)
            return
        i = fs_.index(state["app"]) + 1 if state["app"] in fs_ else 0
        self.pick_folder(i)
        state["dirty"] = True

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
                        say("%s  %dx%d" % (h["path"], h["w"], h["h"]))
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
        if state["busy"] is not None or not state["q"]:
            return
        off = state["off"] + d * PER_PAGE
        if off < 0 or off >= state["total"]:
            return
        search(state["q"], off)

    def query(self):
        """What is typed, plus what the sliders say."""
        return (self.q.text + " " + self.size_terms()).strip()

    # ---------------------------------------------------- the light box
    def build_lightbox(self, root):
        """Built ONCE and shown, never built from inside a tap.

        `hidden` is write-only on a node so what is up has to be
        remembered anyway (`self.lb_open`), and rebuilding a fixed panel
        per tap is node-pool churn for nothing — midicontrol's rule.
        """
        self.lb = surfer.group(0, 0)
        self.lb.set_clip(W, H)          # a group is hittable only with one
        # A SCRIM THAT SWALLOWS THE TAP, or the grid underneath takes it
        # and you select a different sprite through the picture you are
        # looking at.
        self.lb.add(surfer.rect(0, 0, W, H, C_BG))
        self.lb.on_touch = lambda ph, x, y: None
        self.lb_img = None
        self.lb_cap = surfer.label("", PAD, H - 30, C_DIM, UI)
        self.lb.add(self.lb_cap)
        x_btn = surfer.button(W - 60, 12, 44, 30, "X")
        x_btn.callback = lambda _v: self.close_zoom()
        self.lb.add(x_btn)
        self.lb.hidden = True
        self.lb_open = False
        root.add(self.lb)

    def zoomer(self, i):
        """The badge on cell i: open the sprite at its real size."""
        def hit(phase, x, y):
            if phase == surfer.TOUCH_UP and i < len(state["hits"]):
                self.open_zoom(state["hits"][i])
        return hit

    def open_zoom(self, h):
        if state["busy"] is not None:
            return
        # AS BIG AS FITS, and the caption tells the truth about the rest.
        # A sprite can be 2048 px and the screen is not, so "real size" is
        # capped at the window — saying so is better than silently showing
        # a scaled picture in a box whose whole point is that it is not.
        want = min(max(h["w"], h["h"]), LB_MAX)
        say("loading %s at %dx%d..." % (h["name"], h["w"], h["h"]))
        state["busy"] = net.post(
            SERVER + "/api/assets/pngs",
            body=json.dumps({"paths": [h["path"]], "size": want}),
            headers={"Content-Type": "application/json"},
            done=lambda r: self.zoomed(r, h), timeout_ms=25000)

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
        if self.lb_img is not None:
            self.lb_img.destroy()          # the pixels, not just the node
            self.lb_img = None
        if self.lb_sprite is not None:
            self.lb_sprite.destroy()
            self.lb_sprite = None
        self.lb_img = surfer.image(binascii.a2b_base64(b64))
        self.lb_sprite = surfer.sprite(self.lb_img, (W - dw) // 2,
                                       (H - dh) // 2 - 10)
        self.lb.add(self.lb_sprite)
        self.lb_cap.set_text(
            "%s  %s  %dx%d%s"
            % (h["name"], h["path"], h["w"], h["h"],
               "  (shown at %dx%d — bigger than the screen)" % (dw, dh)
               if (len(d3) > 2 and d3[2]) else
               ("  (trimmed to %dx%d of ink)" % (dw, dh)
                if (dw, dh) != (h["w"], h["h"]) else "")))
        self.lb.hidden = False
        self.lb_open = True
        self.lb.detach()
        surfer.screen().add(self.lb)       # above the grid
        say("")

    def close_zoom(self):
        self.lb.hidden = True
        self.lb_open = False

    def do_save(self):
        i = state["sel"]
        if i is None or i >= len(state["hits"]):
            say("tap a picture first", C_WARN)
            return
        if not state["app"]:
            say("no app folder to save into", C_WARN)
            return
        h = state["hits"][i]
        img = state["imgs"].get(h["path"])
        if img is None:
            say("that one did not arrive", C_WARN)
            return
        # RE-FETCH THE BYTES rather than reading them back off the Image:
        # surfer hands out no pixel reader, and the app wants the PNG the
        # server made, not a re-encode of a decoded one.
        state["busy"] = net.post(
            SERVER + "/api/assets/pngs",
            body=json.dumps({"paths": [h["path"]], "size": TILE}),
            headers={"Content-Type": "application/json"},
            done=lambda r: self.saved(r, h), timeout_ms=20000)
        say("saving %s..." % h["name"])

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
        msg, fg = save_to(state["app"], h, binascii.a2b_base64(b64))
        say(msg, fg)

    def redraw(self):
        self.msg.set_text(state["msg"][:110])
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
            c["sz"].set_text("%dx%d" % (h["w"], h["h"]))
            img = state["imgs"].get(h["path"])
            if img is not None and c["sprite"] is None:
                # AT ITS OWN SIZE, centred in the cell. The server sends
                # a sprite that already fits at its native pixels and only
                # scales the ones that do not, so this is a plain blit and
                # a 16x16 tile looks like a 16x16 tile beside a 48px one.
                d3 = state["dims"].get(h["path"]) or (TILE, TILE, 0)
                dw, dh = d3[0], d3[1]
                sp = surfer.sprite(img, (CELL_W - 6 - dw) // 2,
                                   6 + (ART_H - dh) // 2)
                c["g"].add(sp)
                c["sprite"] = sp
                # ...and say so when it did NOT fit. The badge is the
                # only honest signal that what you are looking at is not
                # the sprite's real size.
                # THE SERVER SAYS whether it scaled. Comparing dw/dh to
                # the index size is wrong: trim() drops transparent
                # padding first, so an untouched sprite looks scaled.
                if len(d3) > 2 and d3[2]:
                    c["zoom"].hidden = False
                    # ...and RECORDED, because `hidden` is write-only on a
                    # node: nothing can read back which badges are up, so
                    # the app says what it drew the way taskbar.layout()
                    # and fontshow's view do.
                    c["zoomed"] = True
            elif img is None and c["sprite"] is not None:
                c["sprite"].destroy()
                c["sprite"] = None

    def frame(self):
        for kind, text, _shift in surfer.keys():
            if kind == surfer.KEY_ENTER:
                search(self.query())
            elif not self.q.key((kind, text, _shift)):
                pass
        if state["dirty"] or state["imgs"]:
            state["dirty"] = False
            self.redraw()
        return True

    def closing(self):
        clear_results()
        if self.lb_img is not None:
            self.lb_img.destroy()
            self.lb_img = None
        _view[0] = None


if __name__ == "__main__":
    surfer.init(ui.W, ui.H)
Atlas().present()
if __name__ == "__main__":
    ui.run_standalone()
