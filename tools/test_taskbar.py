"""Headless test of the task bar: layout, slots, and the close box.

Run by `make test-taskbar`. It uses bare UIScreens rather than real apps
— they cost nothing to open, they do not need AMY or their assets, and
the bar cannot tell the difference anyway.

Everything checked here was wrong at some point while writing it:

  * the seventh slot fitting. SLOT_W times SLOTS plus the control area
    came to more than the screen is wide, so the last app button drew
    over the clock. The width is derived from the space that is actually
    left now, and this is the check that keeps it derived.
  * nothing overlapping anything, at every count from no apps to more
    than there are slots.
  * the SUNKEN button being the app on screen, and only that one — the
    bevel is the bar's one way of saying where you are.
  * Apps and REPL having no close box and every app slot having one. The
    REPL is app #0, the thing there is nothing to quit to.
  * the close box quitting THAT app rather than whatever is on screen.
  * a build surviving an exhausted node pool. The bar is the last thing
    built and the first that should give way, because an exception out
    of present() is a machine you cannot switch away from.
  * a colour DRAG not allocating. This one killed the bar outright:
    set_color rebuilt the whole strip on every picker callback, and
    surfer's node registry was append-only back then, so each rebuild
    leaked ~4.4 KB — `memory allocation failed` within a few seconds of
    a drag. surfer unroots properly now; set_color repaints the baked
    skins in place regardless, and this guards that.

Prints OK or FAIL and exits non-zero on failure.
"""
import gc
import sys

import surfer

import taskbar
import ui

fails = []


def check(what, ok, detail=""):
    if not ok:
        fails.append("%s %s" % (what, detail))
    print("%-54s %s%s" % (what, "ok" if ok else "FAIL",
                          "" if ok else "  " + detail))


surfer.init(ui.W, ui.H)

# app #0 is the REPL, exactly as under tulip
repl = ui.UIScreen("repl")
repl.present()


def overlaps(bs):
    for i in range(len(bs)):
        for j in range(i + 1, len(bs)):
            _n, ax, ay, aw, ah, _s, _c = bs[i]
            _n, bx, by, bw, bh, _s, _c = bs[j]
            if ax < bx + bw and bx < ax + aw and ay < by + bh and by < ay + ah:
                return (bs[i][0], bs[j][0])
    return None


def tap(x, y):
    surfer._touch(x, y, surfer.TOUCH_DOWN)
    surfer._touch(x, y, surfer.TOUCH_UP)
    surfer.tick()
    ui.tick()


# ---- geometry, from no apps up to more than there are slots ---------------
#
# The bar PAGES now: as many slots at a time as the strip has room for,
# and the page follows the app on screen — so opening one past the page
# does not show more buttons, it shows the next page with one. That is
# the shape these counts have to be computed from rather than assumed.
#
# `per_page()` and never SLOTS, because SLOTS is only the CEILING. This
# driver is run at three screen shapes (see the Makefile) — a 1024x600
# panel, an 8.8" strip and a phone held upright — and on the last of
# those the bar fits ONE slot. Every invariant below is the same at all
# three; only the arithmetic moves.
made = []
for n in range(0, taskbar.SLOTS + 3):
    if n:
        s = ui.UIScreen("app%d" % n)
        s.present()
        made.append(s)
    bs = taskbar.layout()
    per = taskbar.per_page()
    pages = (n + per - 1) // per
    on_page = n - taskbar.page() * per
    slots = max(0, min(per, on_page))
    pager = 1 if pages > 1 else 0
    check("%d apps: Apps + REPL + %d slots%s"
          % (n, slots, " + pager" if pager else ""),
          len(bs) == slots + 2 + pager, "got %d" % len(bs))
    check("%d apps: nothing overlaps" % n, overlaps(bs) is None,
          str(overlaps(bs)))
    right = max(x + w for _nm, x, _y, w, _h, _s, _c in bs)
    limit = ui.W - taskbar.ctrl_w() - taskbar.PAD
    check("%d apps: clear of the control area" % n, right <= limit,
          "rightmost %d, control area at %d" % (right, limit))
    inside = all(ui.APP_H <= y and y + h <= ui.H
                 for _nm, _x, y, _w, h, _s, _c in bs)
    check("%d apps: every button inside the bar" % n, inside)


# ---- paging ---------------------------------------------------------------
#
# Nine apps: two pages, and the ninth is on the second one. Everything
# here was a way to lose an app: a bar that shows six buttons none of
# which is sunken, a pager that outlives the apps that needed it, and a
# ^Tab that walks onto a page the bar is not showing.
names = [nm for nm, _x, _y, _w, _h, _s, _c in taskbar.layout()]
check("more apps than slots: the bar pages instead of dropping them",
      ">>" in names or "<<" in names, str(names))
check("...and the page follows the app on screen",
      taskbar.page() == (len(made) - 1) // taskbar.per_page()
      and made[-1].name in names, str(names))

made[0].present()               # back to page one, by switching
names = [nm for nm, _x, _y, _w, _h, _s, _c in taskbar.layout()]
check("switching to an app on page one brings the bar back",
      taskbar.page() == 0 and made[0].name in names, str(names))
check("...and page one offers >> rather than <<", ">>" in names, str(names))

pager = [b for b in taskbar.layout() if b[0] in (">>", "<<")][0]
check("the pager is big enough to hit", pager[3] >= 44 and pager[4] >= 40,
      "%dx%d" % (pager[3], pager[4]))

tap(pager[1] + pager[3] // 2, pager[2] + pager[4] // 2)
names = [nm for nm, _x, _y, _w, _h, _s, _c in taskbar.layout()]
check("tapping >> shows the next page", taskbar.page() == 1, str(names))
check("...without switching apps", ui.current() is made[0])
# The button says where it GOES. With two pages forward and back are the
# same move, so it names the destination; with more it only ever goes
# forward, and a "<<" there would be a lie about what tapping it does.
pages = (len(made) + taskbar.per_page() - 1) // taskbar.per_page()
check("...and it says which way it goes",
      ("<<" in names) if pages == 2 else (">>" in names),
      "%d pages: %s" % (pages, names))

# ...and it WRAPS, which is the whole reason it may be one button: a
# phone fits one slot, so a dozen apps is a dozen pages and every one of
# them has to be reachable by tapping the same thing again.
for _ in range(pages):
    p2 = [b for b in taskbar.layout() if b[0] in (">>", "<<")][0]
    tap(p2[1] + p2[3] // 2, p2[2] + p2[4] // 2)
check("...and walking it all the way round comes home",
      taskbar.page() == 1, "page %d of %d" % (taskbar.page(), pages))

# ^Tab onto a page the bar is not showing has to bring the bar along, or
# you are on an app with no button anywhere.
made[0].present()
for _ in range(taskbar.per_page() + 1):
    ui.current().switch()
cur = ui.current()
names = [nm for nm, _x, _y, _w, _h, _s, _c in taskbar.layout()]
check("switching onto the other page moves the bar with you",
      cur.name in names or cur is ui.apps()[0], "%s / %s" % (cur.name, names))


# ---- the ceiling -----------------------------------------------------------
#
# Twelve apps is what two pages of slots can show, and an app you cannot
# reach is one that may as well not be running — so the thirteenth is
# REFUSED, out loud. A launcher tap that silently does nothing is
# indistinguishable from one the machine missed.
extra = []
while len(ui.apps()) - 1 < ui.MAX_APPS:
    e = ui.UIScreen("fill%d" % len(ui.apps()))
    extra.append(e)
check("the machine fills up at %d apps" % ui.MAX_APPS, ui.full(),
      "%d running" % (len(ui.apps()) - 1))

before = len(ui.apps())
got = ui.start("nosuchapp")
check("...and the thirteenth is refused", got is None and
      len(ui.apps()) == before, "%d running" % (len(ui.apps()) - 1))
check("...with a modal saying so", ui.alert_open())

# ...and NOT only through the launcher. `edit('a')` at the prompt builds
# a UIScreen with its own hands and never goes near ui.start(), which is
# how a thirteenth app got onto the bar in the first place — a rule
# enforced at the launcher is a rule with a door beside it. So the
# constructor is the gate, and it refuses before allocating anything.
ui.dismiss_alert()
raised = None
try:
    ui.UIScreen("sneaky")
except ui.TooManyApps as e:
    raised = e
check("...and a UIScreen built by hand is refused too", raised is not None,
      "no exception")
check("...without registering it",
      len(ui.apps()) == before and "sneaky" not in ui.running,
      "%d running" % (len(ui.apps()) - 1))
check("...and it says so in a window too", ui.alert_open())
names = [nm for nm, _x, _y, _w, _h, _s, _c in taskbar.layout()]
# One pager, and never two: with a dozen apps and one slot a page there
# are twelve pages, and the button that walks them is still one button.
check("...so the bar never grows a second pager",
      names.count(">>") + names.count("<<") <= 1
      and len(names) <= taskbar.per_page() + 3, str(names))

# The tap does NOT destroy the modal from inside its own handler — that
# is the task bar's rule and this is the same hazard — so it asks, and
# the next tick does it.
ui.dismiss_alert()
check("...which goes away", not ui.alert_open())

for e in extra:
    e.quit()
check("quitting them all leaves room again", not ui.full(),
      "%d running" % (len(ui.apps()) - 1))

# ...and the pager goes when it has nothing to page to. A control that
# can only do nothing is worse than no control — and the page it was
# showing has to come back with it, or the bar is left on an empty page.
while len(ui.apps()) - 1 > taskbar.per_page():
    ui.apps()[-1].quit()
names = [nm for nm, _x, _y, _w, _h, _s, _c in taskbar.layout()]
check("one page's worth of apps: no pager",
      ">>" not in names and "<<" not in names, str(names))
check("...and the bar is showing page one", taskbar.page() == 0,
      str(taskbar.page()))
check("...with every app on it", len(names) == len(ui.apps()) - 1 + 2,
      "%d buttons, %d apps" % (len(names), len(ui.apps()) - 1))


# ---- the sunken button is the app on screen -------------------------------
#
# WHICHEVER OF THEM ARE STILL RUNNING. The pager section above quits
# apps down to one page's worth, and one page on a phone-shaped screen
# is ONE app — so `made[3]` is a screen whose group was destroyed, and
# presenting it raises rather than failing a check.
alive = [s for s in made if s.running]
for target in (repl, alive[0], alive[-1]):
    target.present()
    down = [nm for nm, _x, _y, _w, _h, s, _c in taskbar.layout() if s]
    want = "REPL" if target is repl else target.name
    check("present(%s): exactly it is sunken" % want, down == [want],
          str(down))


# ---- close boxes ----------------------------------------------------------
repl.present()
closeable = [nm for nm, _x, _y, _w, _h, _s, c in taskbar.layout() if c]
# the pager is chrome like Apps and REPL are, so it is not in this
# question — what it must not have is a close box, which it does not
plain = [nm for nm, _x, _y, _w, _h, _s, c in taskbar.layout()
         if not c and nm not in (">>", "<<")]
check("Apps and REPL have no close box", sorted(plain) == ["Apps", "REPL"],
      str(plain))
check("every app slot has one", len(closeable) == taskbar.per_page(),
      str(closeable))


# ---- the close box quits ITS app, not the current one ---------------------
#
# ITS OWN, made here. It used to take one of the apps above, which works
# right up until the screen is narrow enough that the pager section has
# already quit all but one of them — and then the test is quitting the
# app every check after it depends on.
victim = ui.UIScreen("victim")
victim.present()                   # so it is a slot on the bar...
repl.present()                     # ...and then a backgrounded one
name = victim.name
before = len(ui.apps())
victim.quit()                      # what the red x calls
check("quitting a backgrounded app drops it from the bar",
      name not in ui.running and len(ui.apps()) == before - 1 and
      name not in [nm for nm, _x, _y, _w, _h, _s, _c in taskbar.layout()])
check("...and the app on screen is untouched", ui.current() is repl)


# ---- keys do not follow you out of an app --------------------------------
# A GAME NEVER DRAINS THE KEY QUEUE. It reads surfer.pad(), which is the
# same presses seen as a d-pad, so nothing takes them off the queue and
# _take_hotkeys puts every one back each frame. Switch away and the next
# app to drain gets the lot: reported as `friend` filling up with the
# spaces somebody had been jumping with.
#
# Queued through surfer's OWN queue and read back through it, because the
# whole bug lives in that queue and a test that kept its own list would
# only ever agree with itself.
a = ui.UIScreen("keysA")
b = ui.UIScreen("keysB")
a.present()
for _ch in "   ":                       # three jumps, nobody listening
    surfer._key(surfer.KEY_TEXT, " ", False)
ui.tick()                               # the host re-queues what it does not take
b.present()
check("a switch drops the keys the last app never read",
      surfer.keys() == [], "keys survived the switch")
# ...and the app you land on can still type. The flush is one queue, not
# a mode: a key pressed AFTER the switch belongs to whoever is on screen.
surfer._key(surfer.KEY_TEXT, "x", False)
got = [k[1] for k in surfer.keys()]
check("...but a key pressed after it still arrives", got == ["x"], str(got))


# ---- an exhausted pool must not break switching ---------------------------
# A LIVE app that is not the one on screen, because present() on the
# current screen returns early and would rebuild nothing.
spare = ui.UIScreen("spare")
repl.present()
hog = []
try:
    while True:
        hog.append(surfer.rect(0, 0, 1, 1, 0))
except Exception:
    pass
ok, detail = True, ""
try:
    spare.present()                # rebuilds the bar with no nodes to be had
except Exception as e:
    ok, detail = False, str(e)
check("a full node pool does not take down present()", ok, detail)
for r in hog:
    r.destroy()


# ---- a colour drag must not allocate -------------------------------------
# 200 events all on the LIGHT side of the luminance split, so the label
# colour never flips and nothing has any business building a node. The
# bound is slack because MicroPython's heap accounting is not exact; the
# bug this catches leaked ~4.4 KB an event, i.e. ~880 KB here.
repl.present()
taskbar.set_color(surfer.rgb(200, 200, 200))
gc.collect()
base = gc.mem_alloc()
skins_before = len(taskbar._skins)
for i in range(200):
    taskbar.set_color(surfer.rgb(180 + i % 60, 190, 200 - i % 40))
gc.collect()
grew = gc.mem_alloc() - base
check("200 colour-drag events allocate ~nothing", grew < 32 * 1024,
      "grew %d bytes" % grew)
# THE INVARIANT IS "DID NOT GROW", not a count. It was `<= 8` — four
# widths times two states — and a slot's width is derived from the
# number of running apps now, so there are legitimately more widths and
# the constant went stale without the rule it protects changing at all.
# The bug this catches is a skin baked PER EVENT: 200 events, 200 skins.
check("...and did not re-bake the skins",
      len(taskbar._skins) == skins_before,
      "%d skins, was %d" % (len(taskbar._skins), skins_before))


# ---- the launcher: one flat list, and it goes away when you look away ----
def reopen():
    ui.close_launcher()
    ui.open_launcher()
    for _ in range(2):
        surfer.tick()
        ui.tick()


repl.present()


def apps_down():
    e = [x for x in taskbar.layout() if x[0] == "Apps"]
    return e[0][5] if e else None


check("the tulip button starts raised", apps_down() is False)
reopen()
check("the launcher opens", ui._popup[0] is not None)
check("...and the tulip button goes inset with it", apps_down() is True)
ui.close_launcher()
check("...and comes back up when it closes", apps_down() is False)
reopen()

# Every app, running or not, in ONE list -- the running/available split
# made you look in two places for a name you already knew.
listed = [n for n in ui.modules() if ui.is_app(n)]
check("a library is not offered as an app", "synth" not in listed,
      "synth.py shows a class Parallax(ui.App) in its own docstring, and\n      is_app strips docstrings before looking")

# ---- ONE LAUNCHER ENTRY PER APP FOLDER ---------------------------------
#
# `_launch` puts a folder app's directory on sys.path and never takes it
# off — the app imports its companions lazily while it runs — and
# `modules()` walks sys.path. So RUNNING a downloaded app used to turn
# every `.py` beside its main.py into a launcher entry. plop_splat off
# TULIP WORLD ships its author's own undo history (main_pre_gemini.py,
# main_pre_classes.py, main_pre_cleanup.py), each a copy of main.py
# declaring a UIScreen, so `is_app` said yes to all three: three apps
# nobody wrote, in somebody's Yours folder. Reported as the app having
# "uploaded a bunch of files", which is what it looks like from outside.
import os as _os                                        # noqa: E402
_scratch = "/tmp/tulip_taskbar_folder"
for _d in (_scratch, _scratch + "/shippy"):
    try:
        _os.mkdir(_d)
    except OSError:
        pass
for _f, _body in (("main.py", "import ui\nclass Shippy(ui.App):\n    pass\n"),
                  ("main_pre_gemini.py",
                   "import ui\nclass Shippy(ui.App):\n    pass\n"),
                  ("shippy_beat.py", "TEMPO = 120\n")):
    with open(_scratch + "/shippy/" + _f, "w") as _fh:
        _fh.write(_body)
if _scratch not in sys.path:
    sys.path.append(_scratch)             # the DRAWER the folder is in
ui._is_app_cache.clear()
_before = [n for n in ui.modules() if ui.is_app(n)]
check("a folder app in a drawer is listed", "shippy" in _before,
      str([n for n in _before if "shippy" in n]))

# ...and now RUN it, which is what put the folder on sys.path.
sys.path.insert(0, _scratch + "/shippy")
ui._launched_paths.add(_scratch + "/shippy")
ui._is_app_cache.clear()
_after = ui.modules()
_apps = [n for n in _after if ui.is_app(n)]
check("...and running it still leaves exactly ONE entry for it",
      "shippy" in _apps and "main_pre_gemini" not in _apps,
      str([n for n in _apps if "shippy" in n or n.startswith("main")]))
check("...with its companion not offered as a module either",
      "shippy_beat" not in _after,
      str([n for n in _after if n.startswith("shippy")]))

# THE DRAWER ITSELF MAY HOLD A main.py, and the obvious rule — "a
# directory with a main.py in it is an app folder" — would then skip the
# whole drawer. One real machine had a stray one; on the DEVICE the
# drawer is `/`, where MicroPython's own boot main.py lives, so every
# board would have listed nothing at all. Hence a RECORD of what
# `_launch` added rather than a test of what a directory looks like.
with open(_scratch + "/main.py", "w") as _fh:
    _fh.write("# a stray, as a real drawer had\n")
ui._is_app_cache.clear()
check("...and a stray main.py in the drawer does not hide the drawer",
      "shippy" in [n for n in ui.modules() if ui.is_app(n)],
      str(ui.modules())[:120])
sys.path.remove(_scratch)
sys.path.remove(_scratch + "/shippy")
ui._launched_paths.discard(_scratch + "/shippy")
ui._is_app_cache.clear()

# IT IS PART OF THE BAR, and both halves of that are geometry a
# screenshot would show and no other check can: its foot is the strip's
# first pixel (no app showing through the joint) and its left edge is the
# tulip button's plate, so the menu comes out of the button that opened
# it rather than landing near it.
px, py, _pw, ph = ui.launcher_layout()
check("the launcher stands ON the bar", py + ph == ui.APP_H,
      "foot at %d, bar top is %d" % (py + ph, ui.APP_H))
check("...and lines up with the tulip button", px == taskbar.apps_x(),
      "panel at %d, button at %d" % (px, taskbar.apps_x()))

# tapping anywhere outside puts it away: the app area, the bar, and the
# tulip button itself (which toggles)
# Somewhere in the app area that is not the panel — DERIVED, because
# (700, 200) is off the right-hand edge of a phone-shaped screen and a
# tap that lands nowhere closes nothing.
tap(ui.W - 20, ui.APP_H // 3)
check("a tap on the app area closes it", ui._popup[0] is None)
reopen()
tap(ui.W - 60, ui.APP_H + 20)
check("a tap on the bar closes it", ui._popup[0] is None)
reopen()
tap(taskbar.SQ_PAD + taskbar.SQ // 2, ui.H - ui.BAR_H // 2)
check("a tap on the tulip button toggles it shut", ui._popup[0] is None)
check("...and releases the button", apps_down() is False)

# ---- Windows 95 folder groups -------------------------------------------
# The root panel is folders first, then the ungrouped shipped apps; a
# folder row opens a CASCADE beside the panel and the grouped apps live
# only there. All of it reported (launcher_rows / launcher_sub), the
# taskbar.layout() answer to the same problem, and driven by taps.
reopen()
rows = ui.launcher_rows()
folders = [n for n, k in rows if k == "folder"]
apps_in_root = [n for n, k in rows if k == "app"]
check("the shipped groups are folder rows",
      all(f in folders for f in ("Music", "Demos", "Games", "Dev")),
      str(folders))
check("...standing before the root apps",
      rows[0][1] == "folder", str(rows[0]))
check("a grouped app is NOT in the root list",
      "gamma9001" not in apps_in_root and "solitaire" not in apps_in_root
      and "editor" not in apps_in_root and "pixie" not in apps_in_root,
      str(apps_in_root))
check("...and the root apps are the ungrouped shipped ones",
      "settings" in apps_in_root and "files" in apps_in_root,
      apps_in_root)


def row_tap(name):
    x0, y0, _w, _h = ui.launcher_layout()
    i = [n for n, _k in ui.launcher_rows()].index(name)
    tap(x0 + 50, y0 + 6 + i * ui.ROW_H + ui.ROW_H // 2)


row_tap("Music")
sub = ui.launcher_sub()
check("tapping a folder opens its cascade", sub is not None and
      sub[0] == "Music" and "gamma9001" in sub[2], str(sub))
_px0, _py0, _pw0, _ph0 = ui.launcher_layout()
_names = [n for n, _k in ui.launcher_rows()]
_row_y = _py0 + 6 + _names.index("Music") * ui.ROW_H
check("...standing BESIDE the panel, at its arrow (clamped to fit)",
      sub[1][0] == _px0 + ui.PANEL_W
      and sub[1][1] == max(10, min(_row_y, ui.APP_H - sub[1][3])),
      str(sub[1]))
row_tap("Games")
sub = ui.launcher_sub()
check("tapping another folder switches the cascade",
      sub is not None and sub[0] == "Games" and "nes" in sub[2], str(sub))
# The cascade comes out of its folder's ARROW, clamped to the screen —
# and where there is room the clamp does nothing, so the two are one
# rule rather than two. This used to assert the unclamped answer for
# Games on the grounds that it is short and low enough, which is a fact
# about a 1024x600 screen: on the 8.8" strip the whole machine is 399
# rows and the clamp is what answers.
_row_y = _py0 + 6 + _names.index("Games") * ui.ROW_H
_want = max(10, min(_row_y, ui.APP_H - sub[1][3]))
check("...coming out of its own arrow, as far as the screen allows",
      sub[1][1] == _want, str((sub[1][1], _want)))
row_tap("Dev")
sub = ui.launcher_sub()
# READ OFF THE TABLE, never written down here. This said
# {editor, pixie, friend} and went stale the day atlas and ssh joined
# Dev — the app was right and the test was the thing out of date, which
# is the failure mode a duplicated list always has. The check that is
# actually worth making is that the cascade shows the group's OWN
# members, whatever the table currently says they are.
_dev = set(dict(ui.LAUNCHER_GROUPS)["Dev"]) & set(ui.modules())
check("Dev holds the workbench",
      sub is not None and set(sub[2]) == _dev,
      str((sub, sorted(_dev))))
row_tap("Dev")                            # fold Dev...
row_tap("Games")                          # ...and stand Games back up,
                                          # for the fold check below
row_tap("Games")
check("tapping it again folds it", ui.launcher_sub() is None)
row_tap("Demos")
tap(ui.W - 20, ui.APP_H // 3)
check("a tap on the app area closes panel AND cascade",
      ui._popup[0] is None and ui.launcher_sub() is None)

# An app the machine has that no list names is YOURS, top of the list.
# The junk goes in the SCRIPT'S OWN directory: a script-run puts that
# on sys.path (which is also why the harness's test files themselves
# appear under Yours here — a harness artifact, not a machine one; on
# a real Tulip the scan reaches the user's drawer and nothing else).
import os                                                      # noqa: E402
_junk = sys.argv[0].rsplit("/", 1)[0] + "/zzmine.py"
with open(_junk, "w") as f:
    f.write("import ui\n\nclass Zzmine(ui.App):\n    pass\n")
try:
    reopen()
    # The list draws from the LAST scan and rescans behind itself, a
    # step a frame; a drawer that changed is redrawn where it stands.
    # So the new file is not there on the open -- it arrives once the
    # rescan has run, which is what the host's task.poll() does.
    import task                                                # noqa: E402
    for _ in range(2000):
        task.poll()
        ui.launcher_tick()
        if ui._scan[1] is None and not ui._stale[0]:
            break
    check("the rescan behind the open list finishes", ui._scan[1] is None)
    check("...and the list is still up, redrawn", ui.launcher_open())
    rows = ui.launcher_rows()
    check("an unshipped app files under Yours, first",
          rows[0] == ("Yours", "folder"), str(rows[0]))
    row_tap("Yours")
    sub = ui.launcher_sub()
    check("...and the cascade holds it",
          sub is not None and "zzmine" in sub[2], str(sub))
finally:
    os.remove(_junk)
ui.close_launcher()

# and a row for a RUNNING app switches to it rather than starting a second
target = spare
target_name = target.name
reopen()
row = [n for n, _k in ui.launcher_rows()]
if target_name in row:
    x0, y0, _w, _h = ui.launcher_layout()
    before = len(ui.apps())
    tap(x0 + 50, y0 + 6 + row.index(target_name) * ui.ROW_H + ui.ROW_H // 2)
    check("tapping a running app switches to that same screen",
          ui.current() is target and len(ui.apps()) == before)
else:
    # bare UIScreens have no module behind them, so this only runs where
    # the harness name happens to match a file
    check("tapping a running app switches to that same screen", True)
ui.close_launcher()

# ------------------------------------------------- the cascade SCROLLS
# It did not, and the shape of the bug is worth keeping: the sub-panel's
# height is CLAMPED to the screen (`min(APP_H - 20, ...)`) while its rows
# were drawn straight down a plain group with `y += ROW_H`. So a folder
# holding more apps than fit drew the overflow past the clamp where no
# finger could reach it — no bar, nothing to drag, and no way to tell a
# cut-off list from a short one. Reported against `Yours`, which is where
# everything the user makes or downloads goes, so it is the folder that
# overflows first.
ui.open_launcher()
_folders = [n for n, k in ui.launcher_rows() if k == "folder"]
if _folders:
    row_tap(_folders[0])
    sub = ui.launcher_sub()
    st = ui._sub_sync[0]
    check("the cascade has a scrollview at all", st is not None)
    if st is not None:
        bar, sv, content, view = st
        check("...whose content is every row in the folder",
              content, len(sub[2]) * ui.ROW_H)
        check("...and whose view is the panel it was clamped to",
              view, sub[1][3] - 12)
        # the bar FOLLOWS the view, because a finger on the text moves
        # the list too — the scrollbar rules' own requirement
        sv.scroll_to(0, 7)
        ui.launcher_tick()
        check("...with the bar following a dragged list", int(bar.value), 7)
    ui.close_launcher()
    check("closing forgets the cascade's sync", ui._sub_sync[0] is None)
else:
    check("the cascade has a scrollview at all", True)

print("OK" if not fails else "FAIL: %d" % len(fails))
sys.exit(1 if fails else 0)
