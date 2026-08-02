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
atlas.SERVER = "http://127.0.0.1:%s" % sys.argv[1]
a = [s for s in ui.apps() if s.name == "atlas"][0].owner

fails = []
def check(w, ok, d=""):
    if not ok: fails.append(w)
    print("%-52s %s%s" % (w, "ok" if ok else "FAIL", "" if ok else "  " + d))

check("quote() encodes a space", atlas.quote("space ship") == "space%20ship",
      atlas.quote("space ship"))
check("it found the app folder", atlas.state["app"] == "ball",
      str(atlas.state["app"]))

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

# select and save
atlas.state["sel"] = 0
a.do_save()
for _ in range(400):
    import net; net.poll(); surfer.tick()
    if atlas.state["busy"] is None: break
    time.sleep(0.02)
print("  msg:", atlas.state["msg"])
name = atlas.state["hits"][0]["name"]
body = open("ball/assets.py").read()
check("save wrote assets.py", ("%s = b" % name) in body, body[:70])
check("...and left a manifest line", ("#   %s = " % name) in body)

# saving a second one MERGES rather than replacing
atlas.state["sel"] = 1
a.do_save()
for _ in range(400):
    import net; net.poll(); surfer.tick()
    if atlas.state["busy"] is None: break
    time.sleep(0.02)
body = open("ball/assets.py").read()
n2 = atlas.state["hits"][1]["name"]
check("a second save MERGES, it does not replace",
      ("%s = b" % name) in body and ("%s = b" % n2) in body)
check("...and the manifest has both",
      body.count("#   ") >= 2, str(body.count("#   ")))
check("...with the manifest still LAST",
      body.rindex("#   ") > body.rindex(" = b"))

# and the art actually loads back
ns = {}
exec(open("ball/assets.py").read(), ns)
img = surfer.image(ns[name])
check("the saved bytes are a real PNG surfer can load", img is not None)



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
# the badge follows the SERVER's flag, not a comparison against the index
# size -- trim() drops transparent padding, so an untouched sprite would
# otherwise look scaled and be marked as such.
flagged = sum(1 for v in atlas.state["dims"].values() if v and len(v) > 2 and v[2])
check("the zoom badge is shown exactly for the scaled ones",
      sum(1 for c in a.cells if c["zoomed"]) == flagged,
      "%d badges, %d flagged" % (sum(1 for c in a.cells if c["zoomed"]), flagged))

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

scaled = [h for h in atlas.state["hits"]
          if (atlas.state["dims"].get(h["path"]) or [0, 0, 0])[2]]
if scaled:
    a.open_zoom(scaled[0])
    for _ in range(700):
        net.poll(); surfer.tick()
        if atlas.state["busy"] is None: break
        time.sleep(0.02)
    check("the zoom badge opens a light box", a.lb_open)
    check("...with the sprite in it", a.lb_sprite is not None)
    a.close_zoom()
    check("...and X closes it", not a.lb_open)

before = len(atlas.state["imgs"])
atlas.clear_results()
check("a new search frees the old pixels",
      not atlas.state["imgs"] and before > 0)

print()
if fails: print("FAIL"); sys.exit(1)
print("ATLAS OK")
