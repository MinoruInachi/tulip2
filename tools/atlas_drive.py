"""atlas driven against a local asset_search — run by tools/test_atlas.py.

Separate file because the two halves need different interpreters: the
harness is CPython (it starts uvicorn) and this is MicroPython with
surfer. argv[1] is the port the harness bound."""
import os
import sys
import time

import surfer

import ui

# A scratch drawer with one app folder in it: atlas saves into a FOLDER,
# and the check that matters is that a second save merges into the same
# assets.py rather than replacing it.
DRAWER = "/tmp/tulip_atlas_test"
try:
    os.mkdir(DRAWER)
except OSError:
    pass
try:
    os.mkdir(DRAWER + "/ball")
except OSError:
    pass
with open(DRAWER + "/ball/main.py", "w") as f:
    f.write("import ui\n")
try:
    os.remove(DRAWER + "/ball/assets.py")
except OSError:
    pass
surfer.init(ui.W, ui.H)
ui.UIScreen("host").present()
os.chdir(DRAWER)
import atlas


def _isfile(path):
    """os.path is not on this MicroPython; os.stat raising IS the test."""
    try:
        os.stat(path)
        return True
    except OSError:
        return False
atlas.SERVER = "http://127.0.0.1:%s" % sys.argv[1]
a = [s for s in ui.apps() if s.name == "atlas"][0].owner

fails = []
def check(w, ok, d=""):
    # `%s` AND NOT `+`: a detail is whatever the caller had in its hand,
    # and several of them pass a surfer Node. Concatenating raised
    # `unsupported types for __add__: 'str', 'Node'` from inside the
    # failure path — so a real FAIL took the whole run down with a
    # TypeError two frames from the check that failed, and the message
    # naming the actual problem was never printed.
    if not ok: fails.append(w)
    print("%-52s %s%s" % (w, "ok" if ok else "FAIL",
                          "" if ok else "  %s" % (d,)))

check("quote() encodes a space", atlas.quote("space ship") == "space%20ship",
      atlas.quote("space ship"))
# The dialog starts at the user's home directory; point that at the
# scratch drawer so the test browses a tree it made rather than whatever
# is on the machine running it.
atlas.home = lambda: DRAWER
check("nothing is selected yet, so Edit and Save are DEAD",
      not a.edit_b["live"] and not a.save_b["live"])

atlas.search("space ship maxw=64")
for _ in range(600):                  # pump net until both requests land
    import net; net.poll(); surfer.tick()
    if atlas.state["busy"] is None and atlas.state["imgs"]: break
    time.sleep(0.02)
print("  msg:", atlas.state["msg"])
check("a search returns hits", len(atlas.state["hits"]) > 0,
      str(len(atlas.state["hits"])))
check("...and the pictures decoded into Images",
      len(atlas.state["imgs"]) > 0, str(len(atlas.state["imgs"])))
check("...all within the size filter",
      all(h["w"] <= 64 for h in atlas.state["hits"]))

a.frame()
check("the grid drew sprites",
      sum(1 for c in a.cells if c["sprite"] is not None) > 0)

# ---- ANIMATIONS ARE ONE RESULT, AND THEY PLAY ----------------------
# A walk cycle is five files on disk and must be ONE thing to pick up
# here, or a page of results is five stills of the same character.
import anim
atlas.search("walk")
for _ in range(600):
    import net; net.poll(); surfer.tick()
    if atlas.state["busy"] is None and atlas.state["imgs"]: break
    time.sleep(0.02)
hits = atlas.state["hits"]
anims = [h for h in hits if h.get("frames")]
check("a search collapses a group into one hit", len(anims) > 0,
      "%d of %d hits are animations" % (len(anims), len(hits)))
check("...and no two hits are frames of the same thing",
      len({h["path"] for h in hits}) == len(hits))
lead = anims[0]
check("...which says how many frames it has", lead["frames"] > 1,
      lead["frames"])

# ---- the `animated` checkbox --------------------------------------------
# 177 animations out of 39,713 is a needle nobody finds by typing, and
# `animated` is a word that could plausibly be in a path -- so the thing
# worth proving is that it is claimed as a FILTER rather than ANDed as a
# term, which would match the handful of files named "animated" and look
# like a working but very selective search.
# LIKE FOR LIKE: the same word, with and without the box ticked. The box
# and the colour chips both feed query(), so they are set explicitly
# here -- comparing against whatever an earlier part of this driver left
# in them would compare two different searches.
# THE TOTAL, not the page. A screenful is capped, so both searches come
# back with a full page and comparing lengths compares the cap.
_mixed = atlas.state["total"]
a.q.text = "walk"
del atlas.state["colors"][:]
a.anim_cb.value = True
check("the checkbox appends a filter, not a search word",
      "animated" in a.size_terms(), repr(a.size_terms()))
atlas.search(a.query())
for _ in range(600):
    import net; net.poll(); surfer.tick()
    if atlas.state["busy"] is None and atlas.state["hits"]: break
    time.sleep(0.02)
only = atlas.state["hits"]
check("...and every hit is then an animation",
      only and all(h.get("frames", 0) > 1 for h in only),
      "%d of %d" % (sum(1 for h in only if h.get("frames", 0) > 1), len(only)))
check("...which is FEWER than the same search without it",
      0 < atlas.state["total"] < _mixed,
      "%d vs %d" % (atlas.state["total"], _mixed))
a.anim_cb.value = False
check("...and unticking it takes the term back off",
      "animated" not in a.size_terms(), repr(a.size_terms()))
img = atlas.state["imgs"].get(lead["path"])
d3 = atlas.state["dims"].get(lead["path"])
check("the server sent ONE strip, not one frame",
      img is not None and img.w == d3[0] * lead["frames"],
      img and (img.w, d3 and d3[0], lead["frames"]))
a.frame()
# THE CELLS HOLD THE **CURRENT** SEARCH, and this walked the list from
# the search before it — `hits` is the unfiltered `walk`, the grid is
# showing the filtered one. It only ever worked because the two happened
# to put `lead` at the same index, which is not a property of anything:
# it broke the day the index grew vision labels and `walk` started
# matching sprites labelled "walking" as well as sprites with walk in
# the path. Ask the grid what it is drawing.
cell = None
_cur = atlas.state["hits"]
for i, c in enumerate(a.cells):
    if i < len(_cur) and _cur[i]["path"] == lead["path"]:
        cell = c
check("...and the grid drew it as a filmstrip",
      cell is not None and cell["sprite"] is not None
      and cell["sprite"].w == d3[0], cell and cell["sprite"])
if cell is not None and cell["sprite"] is not None:
    sp = cell["sprite"]
    check("...that is playing", sp.fps > 0, sp.fps)
    seen = set()
    t0 = time.time()
    while time.time() - t0 < 0.6:
        surfer.tick()
        seen.add(sp.frame)
    check("...and really advances through its cels", len(seen) > 1,
          sorted(seen))

# ---- the disabled states -------------------------------------------
a.redraw()
check("...still dead with results but nothing picked",
      not a.edit_b["live"] and not a.save_b["live"])
check("`<` is dead on page 1", not a.prev_p["live"])
check("`>` is live when there is more to see",
      a.next_p["live"] == (atlas.state["total"] > atlas.PER_PAGE),
      "%d total" % atlas.state["total"])
atlas.state["sel"] = 0
a.redraw()
check("picking one brings Edit and Save to life",
      a.edit_b["live"] and a.save_b["live"])
# a dead button must not act: want() is what the tap calls, and the tap
# only reaches it through `live`. Prove the guard rather than the paint.
atlas.state["sel"] = None
a.want("save")
check("a dead Save does nothing", a.pending is None, str(a.pending))
atlas.state["sel"] = 0

# ---- the colour chips are an OR ------------------------------------
atlas.state["colors"] = []
a.q.text = "grass"
one = a.query()
atlas.state["colors"] = ["green"]
check("a chip puts its word in the query", "green" in a.query())
atlas.state["colors"] = ["green", "blue"]
q2 = a.query()
check("...and two chips put both", "green" in q2 and "blue" in q2, q2)
atlas.search(q2)
for _ in range(900):
    net.poll(); surfer.tick()
    if atlas.state["busy"] is None and atlas.state["imgs"]: break
    time.sleep(0.02)
two = atlas.state["total"]
atlas.state["colors"] = ["green"]
atlas.search(a.query())
for _ in range(900):
    net.poll(); surfer.tick()
    if atlas.state["busy"] is None and atlas.state["imgs"]: break
    time.sleep(0.02)
green = atlas.state["total"]
# THE UNION, not the intersection. ANDing two colours is always empty --
# a sprite has one dominant colour -- so this is the whole point of the
# server change and the only thing that proves it landed.
check("two colours find MORE than one, not fewer", two > green,
      "green+blue %d vs green %d" % (two, green))
atlas.state["colors"] = []
a.q.text = "space ship"
atlas.search("space ship maxw=64")
for _ in range(900):
    net.poll(); surfer.tick()
    if atlas.state["busy"] is None and atlas.state["imgs"]: break
    time.sleep(0.02)
a.frame()

# ---- save, through the folder dialog -------------------------------
atlas.state["sel"] = 0
a.want("save")
a.frame()
# The dialog is ui.pick now, folders-only with the folder you are IN as
# the answer — its mechanics are covered once in make test-pick. What is
# atlas's is that Save asks for a FOLDER, and remembers the one you chose.
check("Save opens the folder picker", ui.pick_open())
check("...starting at home", ui.pick_path() == DRAWER, ui.pick_path())
_rows = ui.pick_rows()
check("...listing the folders in it",
      len([r for r in _rows if r[1] and r[0] != ".."]) >= 1, str(_rows))
check("...and NO files, since a file is not an answer here",
      not [r for r in _rows if not r[1]], str(_rows))
check("...with OK live from the start, the folder being the selection",
      ui.pick_ok_live())


def pick_tap(name):
    _x, _y, _w, _h, vx, vy, rh = ui.pick_layout()
    i = [r[0] for r in ui.pick_rows()].index(name)
    surfer._touch(vx + 60, vy + i * rh + rh // 2, surfer.TOUCH_DOWN)
    surfer._touch(vx + 60, vy + i * rh + rh // 2, surfer.TOUCH_UP)
    surfer.tick(); ui.tick(); a.frame()


pick_tap("ball")
check("a tap descends", ui.pick_path() == DRAWER + "/ball", ui.pick_path())
_x, _y, _w, _h, _vx, _vy, _rh = ui.pick_layout()
surfer._touch(_x + _w - 84, _y + _h - 31, surfer.TOUCH_DOWN)
surfer._touch(_x + _w - 84, _y + _h - 31, surfer.TOUCH_UP)
surfer.tick(); ui.tick(); a.frame()
check("...and Save here closes it and sets the target",
      not ui.pick_open() and atlas.state["dest"] == DRAWER + "/ball",
      str(atlas.state["dest"]))
for _ in range(400):
    import net; net.poll(); surfer.tick()
    if atlas.state["busy"] is None: break
    time.sleep(0.02)
print("  msg:", atlas.state["msg"])
# ---- WHAT LANDS IN THE FOLDER IS `<ID>.png` -----------------------------
# Not `assets.py`, and not the Kenney filename. Both of those were the
# same bug from opposite ends: `TILE_0106` is what name_of calls
# thirty-one different pictures and `tile_0106.png` is what Kenney calls
# them, so two sprites from two packs land on one name and the second
# quietly overwrites the first. An id is unique, and it is what atlas
# prints under the picture — so what you read on screen is what the file
# is called and what art.node() opens.
h0 = atlas.state["hits"][0]
first = "%s.png" % h0["id"]
check("save wrote <id>.png into the folder", _isfile("ball/" + first),
      str(os.listdir("ball")))
check("...and NOT assets.py", not _isfile("ball/assets.py"),
      str(os.listdir("ball")))
check("...nor the Kenney file name",
      not _isfile("ball/" + h0["path"].rsplit("/", 1)[-1]),
      str(os.listdir("ball")))
check("...and the message names the file and how to draw it",
      first in atlas.state["msg"] and "art.node" in atlas.state["msg"],
      atlas.state["msg"])
with open("ball/" + first, "rb") as f:
    _b = f.read()
_saved = surfer.image(_b)
check("the saved bytes are a real PNG surfer can load",
      _b[:4] == b"\x89PNG" and _saved is not None, repr(_b[:8]))
# ...AT THE SPRITE'S OWN SIZE, which is the thing this call kept getting
# from the GRID instead of from the sprite. Save used to ask for the
# tile size (48) with the display's trim left on, so a 50x50 sprite
# landed in somebody's app folder as a 48x48 with its padding gone —
# resampled for nobody, and with the alignment that holds a SET together
# thrown away. A ceiling is not a target: under it, nothing is touched.
if _saved is not None and h0.get("frames", 1) == 1 \
        and max(h0["w"], h0["h"]) <= atlas.SRC_MAX:
    check("...at the sprite's own size, neither trimmed nor resampled",
          (_saved.w, _saved.h) == (h0["w"], h0["h"]),
          "%dx%d against the index's %dx%d"
          % (_saved.w, _saved.h, h0["w"], h0["h"]))

# a second save ADDS A FILE; it can neither replace nor delete the first,
# which is the whole reason this is not a generated module any more.
atlas.state["sel"] = 1
a.do_save()
for _ in range(400):
    import net; net.poll(); surfer.tick()
    if atlas.state["busy"] is None: break
    time.sleep(0.02)
h1 = atlas.state["hits"][1]
second = "%s.png" % h1["id"]
check("a second save ADDS a file", _isfile("ball/" + second), second)
check("...and cannot have touched the first", _isfile("ball/" + first))
check("...and the two sprites got two different names", first != second,
      "%s / %s" % (first, second))

# SAVING THE SAME ONE TWICE IS REFUSED rather than silently rewritten —
# the id is the name, so there is nothing a second copy could be called.
atlas.state["sel"] = 0
a.do_save()
for _ in range(400):
    import net; net.poll(); surfer.tick()
    if atlas.state["busy"] is None: break
    time.sleep(0.02)
check("saving one twice says so instead of writing it again",
      "already in" in atlas.state["msg"], atlas.state["msg"])



# ---- pages, native sizes, and the light box ------------------------
a.q.text = "tile"
atlas.search(a.query())
for _ in range(900):
    net.poll(); surfer.tick()
    if atlas.state["busy"] is None and atlas.state["imgs"]: break
    time.sleep(0.02)
a.frame()
p1 = [h["path"] for h in atlas.state["hits"]]
check("a page reports where it is in the whole result set",
      atlas.state["total"] > len(p1), str(atlas.state["total"]))
check("sprites arrive at DIFFERENT sizes, not all padded to one",
      len({(v[0], v[1]) for v in atlas.state["dims"].values() if v}) > 1,
      str(sorted({(v[0], v[1]) for v in atlas.state["dims"].values() if v})[:4]))
# EVERY populated cell offers the inspector now -- it used to appear only
# on the sprites the server had scaled, which made it a warning rather
# than a control and left most of the grid with no way in.
drawn = sum(1 for c in a.cells if c["sprite"] is not None)
check("every drawn picture gets a [+]",
      sum(1 for c in a.cells if c["zoomed"]) == drawn,
      "%d badges, %d drawn" % (sum(1 for c in a.cells if c["zoomed"]), drawn))

a.page(1)
for _ in range(900):
    net.poll(); surfer.tick()
    if atlas.state["busy"] is None and atlas.state["imgs"]: break
    time.sleep(0.02)
check("`>` is a different screenful",
      [h["path"] for h in atlas.state["hits"]] != p1)
check("...and the offset moved", atlas.state["off"] == atlas.PER_PAGE,
      str(atlas.state["off"]))
a.page(-1)
for _ in range(900):
    net.poll(); surfer.tick()
    if atlas.state["busy"] is None and atlas.state["imgs"]: break
    time.sleep(0.02)
check("`<` comes back to the same page",
      [h["path"] for h in atlas.state["hits"]] == p1)
at_start = atlas.state["off"]
a.page(-1)
check("...and does nothing at the start", atlas.state["off"] == at_start)

# A SECOND SEARCH AFTER A FRAME HAS DRAWN. This is the one that found a
# use-after-free: clear_results() freed the Images while the cells still
# held sprites pointing at those pixels, and MicroPython exited with
# status 0 and no traceback. Anything after this line only runs if the
# ordering is right.
a.frame()
atlas.search("ship")
for _ in range(900):
    net.poll(); surfer.tick()
    if atlas.state["busy"] is None and atlas.state["imgs"]: break
    time.sleep(0.02)
a.frame()
check("a second search after a drawn frame does not crash",
      len(atlas.state["hits"]) > 0, str(len(atlas.state["hits"])))

# ---- the inspector -------------------------------------------------
a.open_zoom(atlas.state["hits"][0])
for _ in range(700):
    net.poll(); surfer.tick()
    if atlas.state["busy"] is None: break
    time.sleep(0.02)
check("[+] opens the inspector", a.lb_open)
check("...with the original in its white box", a.orig["sprite"] is not None)
check("...and a pane for every transform",
      all(p["sprite"] is not None for p in a.panes),
      "%d of %d filled" % (sum(1 for p in a.panes if p["sprite"]), len(a.panes)))
# surfer's own transforms, read back off the sprites -- the point of the
# screen is that these are NATIVE, so asserting the values it set is the
# check that they were accepted rather than silently ignored.
check("the scales are surfer's, and it kept them",
      [round(a.panes[i]["sprite"].scale, 3) for i in range(len(atlas.SCALES))]
      == [round(s, 3) for s in atlas.SCALES],
      str([a.panes[i]["sprite"].scale for i in range(len(atlas.SCALES))]))
rots = [a.panes[len(atlas.SCALES) + i]["sprite"].rot for i in range(3)]
check("...and the rotations are quarter turns", rots == [90, 180, 270],
      str(rots))
mx = a.panes[len(atlas.SCALES) + 3]["sprite"]
my = a.panes[len(atlas.SCALES) + 4]["sprite"]
check("...and both mirrors are set", mx.mirror_x and my.mirror_y,
      "%s %s" % (mx.mirror_x, my.mirror_y))
# the bounce has to MOVE, and has to turn round at the wall
p0 = (a.bx, a.by)
for _ in range(4):
    a.frame()
check("the bounce sprite moves", (a.bx, a.by) != p0, str(p0))
seen = set()
for _ in range(400):
    a.frame()
    seen.add((a.bvx > 0, a.bvy > 0))
check("...and turns round at the walls rather than leaving the box",
      len(seen) > 1 and 0 <= a.bx <= a.bounce["w"] and 0 <= a.by <= a.bounce["h"],
      "%s at %d,%d" % (sorted(seen), a.bx, a.by))
a.close_zoom()
check("...and X closes it", not a.lb_open)
# keys must not reach the search box while a modal is up
a.lb_open = True
before = a.q.text
a.frame()
check("a modal takes the keyboard", a.q.text == before)
a.lb_open = False

# ---- Edit hands the sprite to pixie --------------------------------
# Through appdata and a DEFERRED present, because want() runs inside
# surfer's touch dispatch. The two apps have separate lifetimes, so the
# handover is a file rather than a module-level rendezvous: pixie has to
# come up the same whether atlas is still running or was never open.
check("pixie is an app the launcher lists", "pixie" in ui.modules())
atlas.state["sel"] = 0
a.want("edit")
check("Edit defers rather than presenting inside a touch handler",
      a.pending == "edit", str(a.pending))
a.frame()
check("...and the tick starts pixie",
      "pixie" in [s.name for s in ui.apps()],
      str([s.name for s in ui.apps()]))
import appdata
_d = appdata.load("pixie", {})
check("...having handed over what was selected",
      _d.get("name") == atlas.state["hits"][0]["name"], str(_d))

# ...AND PIXIE OPENS THE WHOLE ANIMATION, not frame one.
#
# This is the half the handover test was missing and the bug it let
# through: pixie fetches the sprite itself, over the network, and its
# request has to ASK for animation or the service sends one frame --
# which is exactly what "tap Edit on a walk cycle and pixie opens with
# one frame" was.
import anim                                                   # noqa: E402
atlas.search("walk")
for _ in range(600):
    import net; net.poll(); surfer.tick()
    if atlas.state["busy"] is None and atlas.state["imgs"]: break
    time.sleep(0.02)
lead = None
for i, h in enumerate(atlas.state["hits"]):
    if h.get("frames", 0) > 1:
        lead = (i, h)
        break
check("there is an animation to hand over", lead is not None)
if lead is not None:
    atlas.state["sel"] = lead[0]
    a.to_pixie()
    px = [s for s in ui.apps() if s.name == "pixie"][0].owner
    px.start()
    for _ in range(900):
        import net; net.poll(); surfer.tick()
        if px.busy is None and px.art is not None: break
        time.sleep(0.02)
    check("pixie opened it over the network", px.art is not None)
    # str() every detail: this harness's check() concatenates it, so a
    # tuple turns a clean FAIL into a TypeError from the reporter.
    check("...as the WHOLE animation, not one frame",
          px.frames == lead[1]["frames"],
          "got %s want %s" % (px.frames, lead[1]["frames"]))
    check("...with a cel size, not a strip size",
          px.art is not None and px.art.w == px.fw * px.frames,
          "%s x %s, %s cels" % (px.art and px.art.w, px.fw, px.frames))
    check("...and somewhere to save it", bool(px.path), str(px.path))
    check("...named for the cycle, not for frame one",
          not px.path[:-4].endswith("1"), str(px.path))
    px.save()
    with open(px.path, "rb") as f:
        again = anim.info(f.read())
    check("...and saving keeps it an animation",
          again is not None and again["frames"] == px.frames,
          str(again and again["frames"]))

before = len(atlas.state["imgs"])
atlas.clear_results()
check("a new search frees the old pixels",
      not atlas.state["imgs"] and before > 0)

print()
if fails: print("FAIL"); sys.exit(1)
print("ATLAS OK")
