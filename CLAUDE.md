# CLAUDE.md — tulip2

tulip2 is the Tulip "OS" and application layer: boot, the on-screen REPL,
the app model, filesystem, settings, apps. It composes three submodules:

**IT IS CALLED TULIP 2, INSIDE AND OUT.** It was `tulip5` internally
(the hardware revision) with "Tulip 2" on everything a person saw, and on
2026-09-25 the split went: the repo (`shorepine/tulip2`), the
directories (`bindings/tulip2/`, `docs/tulip2_api.md`), the bundle
identifier (`computer.tulip.tulip2`), the release assets
(`tulip2-macos.zip`...), the Vercel projects and domains
(`tulip2-web`, `tulip2-firmware`), `TULIP2_ADMIN_TOKEN`. The update
check moved with a HARD CUT: a Tulip built before then asks
`tulip5-firmware.vercel.app`, which no longer publishes, and is updated
by hand once. One name stayed on purpose: the user drawer is still
`tulipcc2`, since renaming it strands everybody's files. Window and
page titles come from `SURFER_WINDOW_TITLE` in
`bindings/tulip2/micropython.mk` (SDL writes it into `document.title`
on web, which is how the web build once came up titled "surfer").
The iOS build under `ios/` is parked.

- `surfer/` — widgets, drawing, MicroPython UI API. Has its own CLAUDE.md
  and DESIGN.md; those rules govern any change made there.
- `amy/` — the synth.
- `micropython/` — pinned v1.28.0. Never commit changes inside it.

## The boundary (the reason this repo exists)

Application-layer code goes HERE, not in surfer. surfer is a UI library:
node types, widgets, text, hal backends, the `surfer` Python module. If a
change is about how Tulip-the-computer behaves — app launching/switching,
boot, storage, audio wiring, the REPL experience — it belongs in tulip2.
When a task seems to need surfer changes, the test is: "would a non-Tulip
user of surfer want this?" If no, find a way to do it on top of surfer's
Python API instead. Submodule bumps are fine; drive-by feature additions to
surfer from a tulip2 task are not — ask first.

## The filesystem

`fs.py` gives every target one user directory and `setup()` chdirs into
it at boot, putting it and its `lib/` on `sys.path` — so a `.py` dropped
there is importable and is listed by `ui.modules()` (which the launcher
reads; the boot banner is one line now and lists nothing).

| | where | notes |
|---|---|---|
| desktop | `~/.local/share/tulipcc2/` | `~/Documents/tulipcc2/` if there's no XDG dir — tulipcc's fallback |
| device | `/` | **nothing to mount.** MicroPython's own frozen `_boot.py` mounts the board's `vfs` partition there, and its first-boot formatter makes it **LittleFS** — which survives a crash mid-write and which no computer mounts, so the drawer is never shared over USB (the SD card is). It was FAT for a fortnight in September 2026 and a crash wiped its root directory twice in an hour; `usbdisk.convert()` moves a drawer from that fortnight back, files kept. See "The USB gadget". The partition CSV gives it the 5 MiB left after the app and the drum banks |
| web | `/tulipcc2/` | **IDBFS** (IndexedDB), so files survive a reload. `drivers/fs_web.c` mounts it; the host page waits for the initial `syncfs(true)` before booting tulip, so the first `ls` is the truth. Writes reach the store on `fs.sync()` — tulip.py calls it on a 120-frame divider and `pagehide` flushes a closing tab |

`pysh.py` is the shell: `ls` bare, `cd("x")`, `cat`, `head`, `cp`, `mv`,
`rm`, `mkdir`, `rmdir`, `df`, `man`, `clear`. Adapted from upysh
(micropython-lib, MIT) with one change that matters — tulip's REPL prints
to the console on the glass, not to stdout, so pysh routes output through
`pysh.echo`, which tulip.py rebinds at boot. Leave it as the builtin
`print` and every listing lands in the serial terminal instead.

## Layout

```
python/   the environment: tulip, ui, synth, midi, fs, pysh, vt, edit,
          tulip_pye
apps/     what a user runs — and what the launcher lists
worldapps/ apps that live on TULIP WORLD instead of shipping (below)
drivers/  the C hardware layer (device + desktop + web)
bindings/ tulip2's own MicroPython builds (desktop mk, web variant)
boards/   the P4 board defs
tools/    generators and the headless editor test
```

Both `python/` and `apps/` are on the import path; the split is what the
launcher's app list keys off. surfer's examples dir stays on the path for
the ASSET modules (`space_assets`, `forest_assets`, `parallax_assets`)
that our copies of those apps import.

## What ships, and `worldapps/`

The launcher is a curated set, `ui.LAUNCHER_GROUPS`: Music (amyboard,
audioview, gamma9001, midicontrol, midimon, pattern, player, rack, tb303,
voices), Demos (forest, isostage, lifetv, lowpoly, oscdemo, pulse, shaders,
tweens, viewfinder, widgets, parallax), Games (nes, solitaire), Dev (atlas,
editor, pixie, ssh, tasks, padtest, fontshow, screenshare, hwtest -- the
factory hardware test, docs/hardware/elecrow_factory_test.md --
cvbench, cvgate, cvscope, cvnote, the CV and gate jacks' own apps), and
files, friend,
settings and world on the root panel. That is the whole of
`FROZEN_APPS` and of `apps/`.

**Everything else that used to be in the bar is on TULIP WORLD under
the `shorepine` account**, and its SOURCE stays here, in `worldapps/`
as flat `.py` files — the repo is the source of truth and the board is
a copy. `make world-publish` (tools/world_publish.py) builds each one's
folder in `build/worldpub/` — `main.py`, `icon.png` from
`gen_app_icons.py --png` (`WORLD_PICKS`), and any generated table it
imports (`EXTRAS`: pipes_assets, track_models, space_assets, none of
which is frozen any more) — runs them all on one booted Tulip on the
SHIPPED path (without worldapps/, so a folder that only worked because
the repo was on sys.path fails here), photographs each, and with
`ARGS=--apply` uploads through the admin route as shorepine. Re-running
replaces the previous uploads by name. An app that does not run is not
uploaded. The account's password is `SHOREPINE_WORLD_PASSWORD` in
`.env`, the only copy; the uploads themselves use the admin token.

`worldapps/` is NOT on any boot path, so none of it is in the launcher,
the manifests or the lint's manifest check — but `make lint`'s call
check reads it, and the moved apps' own tests (test-rally,
test-rally-ui, test-tracker, test-track, test-nodes) run with
`WORLDAPPS_PATH`, which is TULIP_PATH plus that directory. Moving an
app out of the launcher is: `git mv apps/x.py worldapps/`, drop it from
the shared manifest, `FROZEN_APPS`/`FROZEN_MODULES` and
`LAUNCHER_GROUPS`, move its pick to `WORLD_PICKS`, add a `DESCR` line,
and publish.

**`make shots` photographs all of it** (tools/shoot_apps.py): every
shipped app into `docs/img/`, a few extra views (the REPL, the launcher,
world's games and chat tabs), every worldapps/ app into
`docs/img/world/`, and `docs/gallery.md`, a page of all of them,
grouped the way the launcher is. One process per shot, in a SCRATCH
home (`/tmp/tulipcc2`) whose settings are the defaults plus only your
TULIP WORLD sign-in -- your drawer holds apps and ROMs that must not end
up in a public picture, and your colours are not Tulip's. Three traps it
found: an app that reads `SURF_SHOT` itself (parallax, pulse, forest,
voices, gamma9001, fontshow) takes its own picture and QUITS, so it is
shot before that or its own `<shot>_*.ppm` is preferred; surfer's
examples directory carries its own `space.py`, so worldapps/ goes FIRST
on the path; and a scripted run now lasts until its shot frame even
with the REPL on screen (tulip.py's `max(10, shot_at)`).

**The four CV apps (cvbench, cvgate, cvscope, cvnote) went out to
worldapps/ with the trim and came BACK on 2026-11-02**: a jack app is
for the board, and the board is where they had gone missing from. Three
copies are still on TULIP WORLD under shorepine from that publish; cvnote
never went up, because it crashes the desktop build (SIGBUS inside amy's
note-output path, 2026-09-25) -- and it is in the launcher with that
crash now, on a desktop that has no jacks to drive anyway.

## The app model

`ui.py` is tulipcc's UIScreen without LVGL. A `UIScreen` is a group to
build into, a name, and hooks — `activate`, `deactivate`, `quit`,
`frame`. Several are alive at once; one is on screen.

**An app is a `ui.App`**, which is a thin wrapper over one of those:

```python
class Myapp(ui.App):
    def build(self):                 # once, while the screen is made
        self.beats = 0
        self.ui.add(surfer.label("hello", 10, 10))

    def frame(self):                 # every frame; False quits
        self.beats += 1
        return True


Myapp().present()
```

**Composition, not inheritance, and the reason is the NAMESPACE.** A
UIScreen has nineteen names on it — `name`, `group`, `add`, `present`,
`quit`, `running`, `subtitle`, `view`, `game`... — and an app subclassing
it inherits all nineteen as things it may not use. `self.name` and
`self.group` are exactly what a game wants to call its own variables,
and shadowing one of them breaks the task bar rather than raising. So
the machine goes on `self.ui` and **six names are reserved**: `ui`, and
the five hooks `build` / `frame` / `activate` / `deactivate` /
`closing`. Everything else on `self` is the app's.

The name comes from the class, lower-cased (`class Bounce` is `bounce`),
which is also what the launcher lists — so the file, the class and the
task-bar slot cannot drift apart. `ui.App(name=...)` overrides it and
`game=True` asks for the frame-rate lock, both for the cases that need
them (the editor opens several at once; parallax is a game).

`closing` is `quit` renamed, because `self.quit()` on an app that also
has a `quit` HOOK reads as calling itself. Returning False from it
refuses the quit — the editor's unsaved-changes window is the one caller.

State is attributes, not a dict of strings. That is not only taste:
measured on this MicroPython, an attribute read+write is **0.77x** the
cost of the same through a dict, so `self.x_pos` is cheaper than
`state["x_pos"]` as well as being readable. Where an app keeps a
DOCUMENT rather than UI state — gamma9001's `patterns[p][ch][step]`,
tracker's song, solitaire's `piles` — that stays a module-level
structure, because it is data with indices and because the REPL pokes at
it directly.

**An image an app builds is the app's to free, and `self.ui.own(img)`
is how.** A surfer Image is not released when Python drops it, and the
only hook an app has on the way out -- `closing` -- runs BEFORE the group
is destroyed, where freeing a sprite's image leaves it drawing freed
memory. `own()` hands the image to the screen, which destroys it right
after `group.destroy()` in `quit()`: sprites first, then images, on every
quit, a half-finished build() included. parallax never freed its
twenty and ran the P4X out after about ten launches (`image_new failed`
in `build_sky`), found 2026-09-24 once a crash stopped hiding it.

`ui.UIScreen` itself is still there and still works; use it directly for
a screen with no class behind it. Its hooks are then callbacks that take
the screen (`def frame(scr)`).

**The host owns the loop.** An app builds its UI and RETURNS; it may not
sit in `while surfer.tick()`, because a loop that never returns is a loop
no other app can run beside. tulip.py drives `ui.tick()`, which calls the
active app's `frame`. Returning False from `frame` quits the app. An app
that wants to run standalone (`micropython fontshow.py`) calls
`ui.run_standalone()` — the same loop, hosted by itself.

**^Q quits the app on screen and ^Tab moves to the next one**, wrapping,
the REPL included — `ui.QUIT_KEY` / `ui.SWITCH_KEY`, taken out of the key
queue by `ui._take_hotkeys()` at the top of `tick()`. ^Q does exactly
what the task bar's red x does, the editor's unsaved-changes window
included; a machine with a keyboard attached should not need you to
reach for the glass, and every app should have a way out.

It has to happen in the HOST's tick because the key queue belongs to
whoever is on screen — every app drains `surfer.keys()` for itself, so
this is the only place that sees them all. `surfer.keys()` is a queue and
not something you can peek at, so it drains, drops the chord and puts the
rest back IN ORDER. Two things follow:

- **^Q never takes app #0.** The REPL is the thing there is nothing to
  quit to, which is why the bar gives it no close box either.
- **Quitting goes BACK TO WHERE YOU CAME FROM**, not to the REPL.
  `ui._recent` is FOCUS order — most recently left first — as against
  `_order`, which is START order and is what the bar and ^Tab walk.
  Quit used to present `_order[0]`, the oldest survivor, i.e. always the
  REPL: `/run` an app from friend, quit it, and you were at the prompt
  instead of back in friend, however deep you had gone. Everything that
  changes the app on screen goes through `present()`, so ^Tab and the
  launcher count as focus too. A screen is dropped from `_recent` as it
  quits, because handing back to a destroyed one is a use-after-free of
  its node tree; `_order[0]` is the floor, and with nothing else running
  that is the REPL, which is right. `make test-back`.
- **An app can hold ^Q for as long as it needs**, via a `holds_quit_key`
  predicate. The editor holds it while one of pye's prompts is open,
  because there ^Q is the only Cancel there is (^C, its other one, is
  tulip's global interrupt) and quitting the whole app mid-Save-As would
  be a nasty surprise. `line_edit` sets `prompting` in a `try/finally` —
  it returns from three places, and a flag left set would stop ^Q ever
  quitting again. ^Tab is never held: switching leaves the app alive and
  exactly where it was, prompt and all.

**^Tab needs the drivers' help.** Tab is not a letter, so neither the USB
driver nor the SDL hal can turn the chord into a control character the
way they do ctrl+letter — without a case of its own it arrives as an
ordinary `0x09` and an editor indents instead of switching. There is no
standard code for the chord either, so both send **0x1e** (RS), which
nothing else here uses: `drivers/usb_input.c` on the device and surfer's
SDL hal on the desktop, deliberately in step, because a chord that works
on one platform and not the other is the exact shape of the ctrl+letter
bug above.

**Both ctrl AND alt are accepted, because neither is portable alone.**
On Linux and Windows alt+Tab belongs to the window manager and never
reaches the application; on macOS the system switcher is cmd+Tab, so
alt+Tab does arrive. ctrl+Tab is free everywhere and is the one to
document; alt+Tab is taken where it survives.

**An app may REFUSE to quit**, by returning False from its `closing` hook
(`quit=` on a bare UIScreen): nothing is torn down and it stays on screen. One app uses it — the
editor, which has to put an unsaved-changes question up and act on the
answer — and it costs the rest nothing, since a hook that returns None
goes straight through. It does mean the quit hook runs BEFORE
`deactivate` rather than after; see the editor's section for why that is
forced and why it is safe.

**A REFUSAL IS `False`; AN EXCEPTION IS NOT ONE, AND THE DIFFERENCE WAS
AN APP NOBODY COULD CLOSE.** `activate` and `deactivate` have been
netted for a while — a hook that throws must not stop the screen
arriving or leaving — and the QUIT hook was the one that never was. It
threw from the middle of `quit()`: before `running.pop`, before
`_order.remove`, before the group was freed. So the app kept its slot on
the bar, and the red x ran the same broken hook again, and again.

Reported end to end, and every step of it is this file's own machinery
working exactly as written: a generated app died in `frame()` with an
attribute it had never set; the host's crash handler blamed it, printed
the traceback and called `scr.quit()`; `closing` released `self.snd`,
which `build()` had never got as far as setting; the handler's own net
caught THAT and stopped the cascade — and what the machine was left
holding was a dead app on the task bar whose x threw the same
AttributeError every time it was pressed. Two of the three tracebacks
the user saw were the x, and both were headed with the name of an
INNOCENT app, because the blame heuristic names the app on screen and
by then that was friend.

A hook that throws has said nothing about whether the app wants to stay
— it has only proved it is broken, and **a broken app must still be
closable**. So `closing` is netted like the other two: printed, recorded
for `fix`, and the teardown carries on. `make test-crash` covers both
routes (the crash handler's quit, and the red x with no crash in front
of it) and asserts against `taskbar.layout()`, since the bar is what was
reported and a slot is the only place this shows.

Backgrounded apps are **fully suspended**: hidden, and `frame` stops
being called, so a game's loop sleeps with no code of its own. Anything
in C carries on — AMY keeps sequencing, so gamma9001 still plays while
you read the REPL; only its on-screen playhead pauses.

The **REPL is app #0** — the one `switch` wraps to, the one that means
"no app is running", and the only one with no quit button. Its console
and scrollbar live in its group, so they hide with it. Keys go to the app
on screen: tulip only feeds the REPL while the REPL is current, or it
would drain a queue the app is about to read.

**An app's exception kills THAT APP, not the machine.** `_frame` in
tulip.py is one `try` around the whole frame, and that is the only place
it can be: an app's code is reached two ways and neither can be wrapped
closer to the app. Its `frame()` comes through `ui.tick()`, but its touch
handlers are dispatched by **surfer, from C, inside `surfer.tick()`** —
so an exception in one arrives at the host having passed through no
Python of ours at all. That is how a one-line typo in rally (a `say()`
called with the two arguments it used to take) took down the window, the
REPL, every other running app and anything unsaved.

The handler prints the traceback to the console AND mirrors it to stdout
(which is what keeps `make test` honest — it fails on `Traceback` in the
log), quits the offending app, and hands the screen back to the REPL.

Two judgement calls in it:

- **Blame is the app on screen**, which is a heuristic and a blunt one.
  A `frame()` belongs to it by definition and a touch lands on visible
  nodes, so a hit is either its own or the CHROME's — and chrome that
  throws gets an innocent app quit for it. Worth it: leaving a dead
  machine is worse than quitting one app too many, and the traceback
  names the real file either way.
- **A crash with nobody to blame says so once.** With the REPL on screen
  there is nothing to quit, so the same traceback would land 60 times a
  second and bury the console. Consecutive duplicates are counted, not
  printed. `quit()` gets its own net too — it runs the quit hook of an
  app that has just proved it can throw, and a failing hook must not
  stop the teardown.

What this does NOT do is make an app's exception harmless. It is a
crash; it just costs one app. `make lint` (tools/check_calls.py) is the
cheap half of the answer — it reads every call in apps/, python/ and
tools/ against the defs in the same file and would have caught rally's
`say()` without running anything.

**AND THE MACHINE REMEMBERS WHAT DIED.** The traceback used to go to the
console and nowhere else, which is a dead end for the one case that
matters most: an app **friend just wrote**. It throws on line 33 of
`frame()`, the host quits it, you are back at the prompt holding a
traceback about code you did not write — and friend, one window along,
never heard a word, because by then friend is backgrounded and its own
frame is not being called.

`ui.note_crash(app, name, tb)` / `ui.last_crash()` is that one slot, and
three things about it:

- **It lives in `ui.py`, not in tulip.py.** friend may not `import
  tulip` — that name BOOTS a Tulip — and this is a fact about the app
  registry, which is ui's. It is ONE slot rather than a log, because
  the question anybody asks is "what broke just now" and a queue of
  these is a machine keeping a grudge.
- **The APP name and the BAR's name are both kept**, and they are not
  the same thing: a repair opens a FOLDER, and the bar has already
  de-duplicated a second instance to `edit 2`. `n` is a counter, so a
  reader can tell a crash it has already reported from an identical one
  that has just happened again.
- **`ui._launch` records too**, which is the crash the host's handler
  never sees: an app that will not even start raises out through
  whoever called it — `run("exploder")` at the prompt, a launcher tap —
  rather than out of a frame. It is re-raised unchanged, so every
  caller's own cleanup is exactly as it was.

**A TRACEBACK WITH NO NEXT MOVE ON THE END OF IT IS A DEAD END**, so the
handler prints one:

```
exploder crashed:
Traceback (most recent call last):
  File "main.py", line 33, in frame
TypeError: can't convert tuple to int
`fix` and friend will try to repair exploder, or
`edit("exploder/main.py")` to look at it yourself.
```

`fix` is a bare prompt word, `friend`'s idiom and for its reason. It
starts a friend (friend is multi now, so with one already up that is a
fresh session — whose module is the one `sys.modules["friend"]` holds,
which is what keeps `fix_now` paired with the instance it drives) and
hands it the record; the OFFER is at the
prompt because that is where a crash leaves you standing. It is offered
only for an app `ui.repairable()` says yes to — a folder in the user's
own drawer — since the shipped apps are frozen on two of the three
targets and have no file to edit at all, and an offer that cannot be
kept is worse than no offer.

## App timers — `self.ui.after()`, and the split from task.py

Every screen has timers of its own, because every app was hand-rolling
`msg_at = ticks_ms()` and a compare in `frame()` (files, shaders,
forest), and a cooldown flag on top of that is three pieces of state for
one question:

```python
self.ui.after(500, fn)            # once, half a second of APP time on
self.ui.soon(fn)                  # next frame — the deferral idiom, named
self.ui.every(1000, fn)           # until fn returns False, or .cancel()
if self.ui.cooldown("hit", 300):  # True arms the lockout and means go
    self.bounce(a, b)
self.ui.now()                     # seconds of APP time since it started
```

**`now()` IS THERE BECAUSE `time.time()` IS A TRAP ON A BOARD, AND A
SILENT ONE.** MicroPython on the device has SINGLE-precision floats, so
at epoch scale (1.75e9) the gap between two representable values is
about **82 seconds** — and the obvious way to time anything:

```python
self.next = time.time() + 9.4          # stores NO offset at all
if time.time() >= self.next: ...       # true on the very next frame
```

fires every frame for ever. Measured on this build: offsets of 1, 9.4,
12 and 60 seconds all store as **0.0**, and 200 stores as 256. It works
PERFECTLY on the desktop, whose unix port has double precision, so an
app is written and tested on a laptop and is broken on every board with
no error anywhere. That is not hypothetical: it arrived as face_ball off
TULIP WORLD throwing all of its balls out at once, and cost a day to
find because every layer downstream looked wrong first.

Counting from the APP's own start is the fix — the number stays in the
seconds, where single precision still holds milliseconds. `now()` is
advanced by the same `dt` as the timers, one line above them in
`tick()`, so the two can never disagree about how long half a second is,
and it FREEZES with them while the app is backgrounded. That is the
point rather than a limitation: a game that spent a minute behind the
REPL comes back to the gap it left, not to a minute of owed spawns.

The other two clocks, for the two questions this one refuses:
**`tulip.ticks_ms()`** (and `tulip.seconds()`) is the MACHINE's — it
keeps running while an app is away, and it ACCUMULATES rather than
handing back `time.ticks_ms()` raw, which wraps about every twelve days
and is the second trap underneath the first. **`clock.local()`** is the
wall clock, the only one that can say what time it actually is, and the
only one allowed to jump when NTP lands.

**APP TIME, and that is the whole design.** They are advanced in
`ui.tick()` for the CURRENT screen only, so a backgrounded app's timers
freeze exactly the way its `frame()` does — with no code of their own —
and they die with the quit, deadened so a kept handle reads `.active
False` rather than lying. That is the split from **task.py**, which is
the MACHINE's timer: wall clock, machine scope, runs while you are
hidden, survives your quit — right for net.py's callbacks and wrong for
an X mark that should fade half a second of *gameplay* later, or a
`task.soon` firing into an app that quit in between. Anything musical is
neither: `synth.Seq` keeps time backgrounded, on the machine's one
tempo. Milliseconds, because `task.after(500)` set the unit and two
`after`s disagreeing about what 0.5 means is a trap.

Four decisions, each forced by something already in this file:

- **A callback MAY destroy nodes**, which is the quiet win: it fires
  from the host's tick, after `surfer.tick()`'s touch dispatch has
  returned, so `self.ui.soon(fn)` is the launcher's ask-then-act rule
  with a name instead of a hand-rolled `self.todo` (atlas, world and
  friend each carry one).
- **A late repeat fires ONCE and re-anchors** — `due()`'s rule, anchor
  on the cadence and never bank a backlog — because a UI timer that
  catches up after a stall is a stutter. Drift-free beats are the C
  sequencer's job.
- **An exception is NOT caught**: it propagates to tulip's `_frame`
  handler, which blames the app on screen — whose timer it is, by
  construction — quits it, and records the crash for `fix`. task.py
  catches and prints instead, because a machine-wide timer has nobody
  to quit; these belong to somebody.
- **A quit from inside a callback stops the rest of that frame's due
  list** (`_run_timers` checks `scr.running` between firings), or the
  second callback runs into the group the first one just destroyed.

The clock seam is `ui._frame_dt` — a Python function precisely so a
test can replace it, since MicroPython's C `time` module is immutable
(the `sys` lesson). Clamped to 500 ms, so a stalled frame advances
timers by at most that. `make test-timer` drives all of it through the
real `ui.tick()`, suspension included — which is the half a screenshot
cannot show.

## One file picker

`ui.pick()` is the machine's file dialog, and it is ONE because there
were four. pixie's was a copy of the editor's down to the comment
wording; world's docstring said it was atlas's dialog widened. Between
them they disagreed on every decision worth making, and each had learned
something the others had not — three had a flick guard and the fourth
fired on TOUCH_DOWN; three reset the scroll on a refill and the fourth
did not. **567 lines came out of the four apps.**

```python
ui.pick(self.load, title="Open a picture", ok="Open", exts=(".png",))
ui.pick(self.save_into, title="Save into which folder?",
        ok="Save here", exts=(), dirs=True, start=state["dest"])
```

`on_ok(path)` takes ONE argument, an absolute path. `exts=None` accepts
any file, a tuple accepts those, and `exts=()` accepts none — which also
stops files being listed, since a dialog whose answer is a folder has no
use for them. `dirs=True` makes the folder you are STANDING IN a valid
answer, which is atlas's "Save here" and world's "send this folder".
`floor` is how far up `..` goes.

What was settled, out of four disagreements:

- **A TAP SELECTS, THE BUTTON COMMITS.** The caller names that button,
  so it is the point of the dialog; a tap that committed for it would
  make it a decoration. world used to send a file the instant you
  touched it, with no confirm — for a board other people read, seeing
  what you are about to hand over named on a button first is the better
  trade. A FOLDER is the exception and descends on the tap, because
  "select a folder and press OK to go into it" is a second meaning for
  OK and the wrong one.
- **A PRIVATE PATH, never `os.chdir`.** The editor and pixie moved the
  WHOLE MACHINE's working directory to browse, which is a side effect on
  every other app and made the answer depend on when you asked. What
  comes back is absolute, so a caller needs nothing else — and pixie's
  result path, which was built from `os.getcwd()` at the far end, stopped
  needing to care.
- **A file that does not match is SHOWN, and inert.** You should be able
  to see the .png is there. world hid them and had no argument for it.
- **`..` stops at home.** Above it is the host's filesystem on a
  desktop, which is not somewhere an app should be writing. THE EDITOR
  IS THE EXCEPTION and passes `floor="/"`: most of what you would open
  on a laptop is outside the user's drawer.

It lives in `ui.py` beside `alert` because it is the same kind of thing
— a machine-level modal with a scrim, an ask-then-act tick, one at a
time — and `ui.tick()` already drives `alert_tick()`. Its own module
would mean every app remembering to call `pick_tick()`, which is a rule
that gets forgotten once and then silently does nothing.

Three things it reports, because surfer nodes cannot be walked from
Python and `hidden` is write-only on a node: `pick_rows()` (what it
drew, with which rows are live), `pick_layout()` (where, so a test can
put a finger on row 3 rather than on a number it made up), and
`pick_ok_live()`. `make test-pick` drives all of it through surfer's own
touch queue — **"is this reachable by a finger" is the whole question
and calling the handler assumes the answer** — with taps on the row's
ICON, on its letters, and past the end of the name, since a handler on
the row's background rect leaves the first two dead and looks identical
in a screenshot. That is how two apps shipped it.

The icons are `editor_assets.FOLDER` / `.PAGE`, decoded ONCE for the
session and deliberately never freed: every picker the machine opens
draws from them, and a surfer Image is not released when Python drops
it. They shared a slot with the panel skin at first, and the skin
overwrote them on every open — which drew `[name]` instead, silently.

## Text fields, and Tab between them

`ui.Fields` is the machine's one answer to "which text field has the
keyboard". A textinput has no keyboard of its own, so every app drains
`surfer.keys()` and feeds the field it thinks is focused -- and settings,
world, pixie and nodes each wrote that by hand, with Tab meaning
something different in each: world moved on, and settings TYPED IT, an
invisible tab character in the wifi password.

```python
self.ring = ui.Fields(on=FIELD_ON, off=FIELD)          # plate colours
self.ring.add(ti, plate=bg, where=g, on_enter=self.save,
              live=lambda: self.tabs.value == 3)
for k in surfer.keys():
    if not self.ring.key(k):
        ...                                           # the app's own keys
```

- **Tab moves on, shift+Tab back, both wrap.** ctrl+Tab never reaches
  an app -- the host takes it to switch.
- **ORDER IS TOP TO BOTTOM, THEN LEFT TO RIGHT**, read off `where`'s
  position (the node that was placed -- usually the plate's group, since
  the textinput sits at a fixed inset inside it) when the field is
  added; ties go in the order added. No tabindex: a screen is already
  laid out to be read in that order.
- **`live` keeps the walk on the page you can see.** Positions are
  parent-relative and `hidden` is write-only, so the app says what is
  showing: settings makes each field live only while its own tab is up
  (Tab from the wifi password never lands in the World tab's e-mail
  box), world the same per tab and per dialog. A key for a field that is
  not live goes nowhere.
- **Enter submits where the field has `on_enter` and moves on where it
  has not** -- ssid, Enter, password. A textarea takes Enter as a new
  line first.
- **surfer refuses Tab too**: `ti.key()` returns False for TEXT `"\t"`
  now (it inserted it), so an app still feeding a field by hand types no
  invisible tabs even without a ring.

settings and world use it; pixie's Canvas fields and the single-field
apps still feed by hand, and are the next to move. `make test-settings`
and `make test-world` walk it through surfer's key queue.

## A system modal

`ui.alert("...")` is the machine talking rather than an app: a message
over everything, dismissed by a tap. One at a time — a second `alert`
replaces the first, because a queue of these is a machine arguing with
itself.

- **Over everything, task bar included.** It is added last and
  `_front_bar()` is deliberately not called after it.
- **Not a UIScreen**, so it has no task-bar slot, cannot be switched to,
  and dismissing it is not quitting anything.
- **The tap does not destroy it.** The handler runs inside surfer's touch
  dispatch, from a node inside the very group a destroy would free — the
  task bar's rule — so it asks and `ui.tick()` does the work a frame
  later.
- The scrim is the modal's own clipped GROUP: it draws nothing, so what
  is behind stays visible, and it swallows every tap that misses the
  panel.

Its one caller today is the twelve-app ceiling, below.

## One machine, several screens

There is no such thing as "the screen" any more. The same Python boots on
a 7" 1024x600 panel, an 8.8" 1920x480 strip, a desktop window, a browser
tab somebody has made any shape at all, and an iPhone held upright at
402x874 — so **a screen size written down anywhere is right for at most
one of them**, and every number that used to be a pixel count is now
either measured or derived.

**THE MACHINE ASKS AT BOOT.** `ui.py` walks a short list and takes the
first answer, before `surfer.init` and therefore before anything is
drawn:

| | | |
|---|---|---|
| device | `c_panel.size()` | the panel that is plugged in, and on the 8.8" that is the TRANSPOSE of its 480x1920 raster — the P4 hal turns each dirty rect on the way to the scanout (`PANEL_ROT`) |
| iOS | `c_ios.screen()` | the viewport in UIKit points, less the key bar and the safe areas |
| web | `c_web.screen()` | the viewport in CSS pixels, measured by the page |
| desktop | the default | 1024x600 — or `TULIP_SCREEN=402x874` to pretend |

Getting it wrong is **not a layout bug, it is a memory bug**: surfer
composes W-wide rows into the panel's stride, so 1024 into 480 writes
1088 bytes past the end of every row, boots, banners, and dies seconds
later somewhere in the Python heap. Asking is how that stops being
possible in the first place.

**AND A PIXEL IS NOT A LENGTH.** Every hit box in this machine is really
a claim about a fingertip — 6.9 mm is Apple's floor, 9.0 Google's, a
fingertip patch is 8-10 — and the pixel count that satisfies those is a
fact about the SCREEN. 54 px is 8.1 mm on the 7" panel at 169 dpi and
6.1 mm on the 8.8" at 224, which is UNDER the floor on the panel with
the finer pixels. So chrome is sized in **points** and multiplied by
`ui.SCALE`:

```python
ui.W, ui.H       the framebuffer, in pixels — what apps draw in
ui.W_PT, ui.H_PT the same screen in points — what layout should think in
ui.SCALE         pixels per point
ui.px(54)        one and the other
```

A point is **1/160 inch** — Android's dp, near enough iOS's 1/163 that
no target needs to care — and SCALE is **quantised to a quarter**. That
is not tidiness: two things here are baked pictures at a fixed size (the
bar's icons, an app's 32 px icon) and a sprite scaled by 1.06 is a soft
picture with a seam in it for no visible gain. The quarter step lands
the 8.8" on exactly the **1.5 that was arrived at by eye** when that
panel was brought up, which is the check on the arithmetic:

| | dpi | SCALE |
|---|---|---|
| 7" 1024x600, desktop, web, iPhone | 169 / 160 / 163 | **1.0** |
| 8.8" 1920x480 | 224 | **1.5** |

**THE 1.5 WAS A HACK AND SO WAS THE AUTO-HIDE.** The 8.8" first got a
`BAR_SCALE = 1.5` written into an `if WIDE:` and, with it, a bar that
slid off the bottom ten seconds after boot and came back on a two-finger
swipe — the phone's bargain, bought because 81 rows of 480 is a sixth of
the machine. The scale is now what SCALE derives on its own. The
auto-hide is **gone**: the gesture was one the app underneath also saw
(the bar polled `surfer.touches()` rather than owning a node, precisely
so it would not steal contacts), on the panel whose apps are most
cramped, and chrome over a running app is the repaired-every-frame
rectangle the reserved strip exists to avoid. Every target reserves its
strip now, the 8.8" included; it gets 399 rows and the same machine as
everywhere else.

**A SCREEN SHAPE IS NOT A SCREEN.** An app that wants to lay out
differently asks `ui.WIDE` (the 8.8"'s 4:1, against the 7"'s 1.71 — 3
separates them with room either way) or `ui.TALL` (simply portrait: a
phone is 2.2 and an iPad 1.4, and both want the same answer). Neither
decides a WIDTH — things that need one measure the room they actually
have. midicontrol was the first to want WIDE; the task bar is the first
to want TALL.

**WHAT PORTRAIT COST, so far.** The REPL, the tracker and friend came
out right with no work at all: a textgrid app computes its columns from
the font's cell and the screen it is given, which is the whole reason
that format keeps winning here. What needed fixing was everything that
had a WIDTH written into it —

- **the bar's six slots.** Six was a ceiling on a 1024-wide strip and
  read as a constant; on a phone it drew six 56 px buttons with the
  close box on top of the icon and the name elided to `f.`. Slots per
  page is measured against `MIN_SLOT_W` now and the rest of the apps go
  on another page, so a phone shows one readable slot and a pager. The
  pager WRAPS (it always could) and says `<<` only when there are
  exactly two pages, since with a dozen it only ever goes forward.
- **`_elide` keeping a letter and a dot whatever it was given.** No room
  is not one character: a slot that narrow has already said what it can
  with the icon.
- **friend's tagline and its status line.** `i can help you write tulip
  apps!` arrived as `...write tuli`, and the legend was cut mid-word AND
  drawn under the `[live]` marker at the other end of the same row. The
  tagline now draws whole or not at all, and the legend takes whole
  items while they fit.

**FIT IS THE OTHER NUMBER, AND IT IS ABOUT THE ROOM, NOT THE FINGER.**
Every app was laid out by eye in PIXELS for 1024x546, and SCALE cannot
carry that layout anywhere bigger: the Tab5's 1280x720 is 294 dpi, SCALE
1.75, and a 1024-wide design at 1.75 is 1792 px. What a pixel layout
wants on a bigger screen is how much bigger the ROOM is, so the panel
that filled the 7" fills that one too instead of sitting as a 1024x546
island in its top-left corner. `ui.FIT` is min(W/1024, APP_H/546),
quantised DOWN to a twentieth and never below 1.0 (under 1 a layout is
a different design, so the 8.8" strip and a phone keep 1.0): **1.2** on
the Tab5. An app wraps its design numbers in `ui.fit(n)` and hand-named
faces in `ui.face(name)`, both identities at FIT 1.0 -- so a 1024x600
machine draws THE SAME PIXELS, which every conversion was checked
against by a pixel diff of before and after.

- **Faces are matched by LINE HEIGHT, to the nearest in the family**
  (measured: ui12 17, ui16 22, ui23 32, ui28 38, ui36 48), so at 1.2
  ui12 -> ui16, ui16 stays, ui28 -> ui36. The house defaults follow
  (`ui.fit_fonts()`, at import and again after `prefs.load()`): a slot
  still holding its 1024 default is taken as the default and grown,
  because prefs saves every key and "ui12" in the file is not a choice;
  anything else is the user's and stays. prefs.DEFAULTS follows, so the
  settings app's `defaults` and `save` agree with the glass. Mono is not
  scaled: a textgrid already uses the room by getting more columns.
- **The task bar and the launcher are NOT fitted**: they are sized in
  points and SCALE already sizes them, so `ui.unfit()` hands them the
  1024 face behind a grown house face.
- **Knobs, selectors, checkboxes and leds do not scale**: surfer's
  binding rounds a knob to its 40 or 64 px art and the others are fixed
  (art.c would bake any size; widening the binding is a surfer change
  and was declined). Apps give them fitted slots instead.
- `TULIP_SCREEN=1280x720 TULIP_DPI=294 TULIP_BOARD=TAB5` is the Tab5 on
  the desktop -- `TULIP_BOARD` because the bar's height is per board.

Still wrong on a phone and knowingly so: **files** puts two panels side
by side, which is 20 columns each, and its row of operations runs off
the edge. That wants one panel on a narrow screen, which is a redesign
rather than a fix.

**`make test-taskbar` runs at all three shapes** — 1024x600, 1920x480,
402x874 — because a derivation is only as good as the shapes it was
tried on, and every invariant the bar already had (nothing overlapping,
nothing past the control area, every button inside the strip, the sunken
one being the app on screen) is the same at all three. It found four
things: an assertion that a cascade lands exactly on its folder's arrow
(true only where there is room for it), a section that quit the apps a
later section needed, and two taps at a hardcoded (700, 200) which is
off the right-hand edge of a phone.

**On the desktop, `TULIP_SCREEN=402x874` boots the machine an iPhone's
shape** (with `TULIP_DPI` beside it), which is how all of the above was
found without an iPhone. `os.getenv` is unix-only, which is fine — every
other target has already answered by the time that line is reached.

## The task bar

`taskbar.py` is a strip along the bottom that is **always there**:

```
[Apps][ REPL ][ gamma9001 x][ tb303 x]...          [wifi 14:32]
```

It replaced floating `switch`/`quit`/`apps` buttons that sat ON TOP of
the running app, and that is the whole reason it exists: a button
overlapping an animating app is a rectangle the app damages every frame
and the chrome then has to be repaired over the top of it
(`surf_damage_above` — the same cost the scrollbar rules below describe).
A reserved strip has nothing above or below it, so it composes once and
then costs nothing until something in it changes.

The trade is Windows 95's: **an app's screen is `ui.APP_H`, not `ui.H`**
(600 − `BAR_H` 54 = 546). Every app takes `W, H = ui.W, ui.APP_H` and
passes the PHYSICAL `ui.H` to `surfer.init()`, which is the one place the
bar's own rows have to exist. Anything drawn below APP_H is behind the
bar. tulip.py sizes the console's rows the same way.

**Everything in the bar is sized in POINTS, which is millimetres with
the arithmetic done for you** — see "One machine, several screens" above
for what a point is and where SCALE comes from. The 7" panel is 1024x600
over 7 inches — 169 dpi, so a pixel is 0.15 mm — and the numbers that
matter are Apple's 6.9 mm floor, Google's 9.0, and a fingertip patch of
8-10. At `BAR_H` 40 the close box measured 2.7 x
2.7 mm, about a seventh of a finger, and the two squares 6.3 x 6.0 —
which was hard to hit ON HARDWARE even though it looks generous in the
SDL window at 110 dpi. That is the trap: **the desktop window is always
coarser than the panel, so chrome that feels fine under a mouse is not
evidence.** `SURF_NATIVE=1` gets closer (see Fonts).

Vertical is the binding constraint and no amount of invisible margin
fixes it: nothing in the bar can be taller than the bar. Hence 54 — 8.1
mm — costing 14px of app height, the same trade the bar made going 34 ->
40. Every hit box is the full height of the strip with its skin drawn
INSET, so the 14px a button does not draw into is still margin nobody
has to aim around. The quit box is the one that does NOT get horizontal
slack past its own button's edge: it is a child of that button and a hit
finds it before the switch underneath, so reaching into the neighbour
would mean tapping app N+1 quits app N.

- **Apps** and **REPL** are SQUARE icon buttons: tulip.computer's own
  mark and a Kenney CRT, baked by `tools/gen_taskbar_icons.py` into
  `taskbar_assets.py`. They are the only pictures in the bar that are
  baked rather than drawn — a logo is a logo, and a monitor has more
  shape in it than poly calls are worth. Each sits in a hit group that is
  the FULL height of the bar and `SQ + 2*SQ_PAD` wide, so what you can
  hit is bigger than what you can see — 8.4 x 8.1 mm on the panel.
  A build that has not run the generator still gets a working bar with
  two-letter labels on those buttons instead.
- **Apps** is drawn INSET while the list is open, the same way the app
  on screen is — an open menu over a button still standing proud reads as
  a menu about to close by itself. It gets a PRIVATE skin image for that,
  because the shared (SQ, raised) one is what the REPL button is drawn
  from; toggling repaints it and damages the strip rather than rebuilding
  the bar, which would mean destroying the very node whose touch handler
  is running.
- **Apps** opens the launcher: every app, running or not, under
  WINDOWS 95 FOLDER GROUPS. The root panel is folders first — `Yours`
  (anything the scan finds that no shipped list names: the user's own
  drawer and World downloads, top because the thing you made is the
  thing you are most likely opening), then `Music`, `Demos`, `Games`,
  each row wearing a `>` — followed by the ungrouped shipped apps
  (files, friend, settings, world). Tapping a
  folder opens a CASCADE beside the panel, same foot on the bar;
  tapping it again folds it, another folder switches it, and the scrim
  closes both. Which app sits where is POLICY, so it is a table
  (`ui.LAUNCHER_GROUPS`) — with the USER'S OWN ARRANGEMENT laid over
  it: settings' Taskbar tab shows a column per folder plus Root AND
  Yours — the user's own apps default to Yours and file anywhere the
  shipped ones can — tap an app to pick it up, tap a column to file it
  there (tap-picks-
  tap-drops — the gesture a drag ends with, and one a test's finger
  can drive; the redraw defers through `self.ui.soon`, since a tapped
  row is inside the very tree the redraw destroys). Every move applies
  LIVE through the `launcher_groups` pref (`ui.launcher_place()` is
  the overlay; an app a future build ships that the saved blob never
  heard of falls to the built-in placement rather than vanishing), and
  settings' save makes it stick — prefs' one rule, the key is in
  DEFAULTS. A group only draws when at least one of its
  apps exists on the build, and the folder taps defer through
  `launcher_tick` like every other row — never acting from inside the
  dispatch that is walking them. `launcher_rows()` and
  `launcher_sub()` report what was drawn, `launcher_layout()`'s
  contract.
  **A CASCADE SCROLLS, exactly like the root panel it came out of**, and
  it did not: its height is CLAMPED to the screen
  (`min(APP_H - 20, ...)`) while its rows were drawn straight down a
  plain group with `y += ROW_H` — so a folder holding more apps than fit
  drew the overflow past the clamp, where no finger could reach it. No
  bar, nothing to drag, and no way to tell a cut-off list from a short
  one. `Yours` hits it first, being where everything the user makes or
  downloads goes. It carries the root panel's scrollview and scrollbar
  now, and `launcher_tick` polls BOTH syncs — a bar has to FOLLOW a list
  dragged by its own text, not merely drive it.
  The benchmarks and framebench are in no group because they
  were never apps — they print rather than present. A running app gets
  a dot; the one on screen gets a filled row. The panel is drawn from the BAR's palette (it used to be a
  purple panel on a grey bar), so recolouring the bar recolours it.
- **The panel is PART OF THE BAR, and that is two pixels either way.** It
  used to float 2px clear of the strip and 2px in from the screen edge,
  which reads as a menu hovering over a task bar rather than one that
  came out of it — and the tell is that thin line of the running app
  showing through the joint. Its foot is now the strip's first pixel and
  its left edge is the tulip button's PLATE (`taskbar.apps_x()` — the hit
  group around that button is fatter than the square it draws, and what
  the eye lines up with is the square). The bottom bevel goes with it:
  `panel_skin(..., foot=False)` leaves that edge unbevelled, so the two
  faces — the same colour already — meet with no dark line between them.
  The bar is fronted ABOVE the panel, so the strip's own light top edge
  still runs under it and is what the menu now stands on.
  `ui.launcher_layout()` reports where the panel landed, for the same
  reason `taskbar.layout()` exists: surfer nodes cannot be walked from
  Python, so a test that recomputed the arithmetic would only ever agree
  with itself.
- **A tapped row ASKS; `launcher_tick()` acts.** The row is inside the
  group that closing the launcher destroys, and it runs from inside
  surfer's touch dispatch — acting there frees the tree the dispatch is
  still walking. This is the task bar's "never destroy the node whose
  handler is running", and the launcher was breaking it.
- **A tap is SIX pixels, and it must be fewer than surfer's eight.** The
  scrollview steals a gesture after `STEAL_PX` (8) and hands the row a
  synthetic UP; a row that calls anything past that a tap launches the
  app you were only scrolling past. It was 10, and the overlap is what
  took the WEB BUILD DOWN on Safari — the launcher closed mid-steal, the
  freed scrollview was captured a line later, and the next move called
  through a recycled slot: "Out of bounds memory access" in the console
  and a machine that answers nothing. surfer is hardened against the
  second half now (it re-checks the contact after every handler), but a
  steal must never look like a tap in the first place.
- It closes when you **tap anywhere else**. That is a full-screen SCRIM
  group with a handler, under the panel and under the bar — under the
  bar specifically, or the bar's own buttons would stop working while the
  list is open. A group needs `set_clip` to be hittable at all.
- **REPL** is always the second square and has no close box — it is app
  #0, the thing there is nothing to quit to.
- then one slot per running app, `SLOTS` (6) AT A TIME. Tap to switch,
  tap the red x to quit THAT app. The x is a child group of the button,
  so a hit finds it first on the way up and anywhere else falls through
  to the switch.
- **the bar PAGES rather than dropping apps off the end.** Past six, a
  `>>` appears — 52px, 7.8 mm, the touch floor again — and the second
  page holds the rest; it reads `<<` while you are there, because the
  button says where it GOES rather than where you are, and it disappears
  entirely when the count falls back to one page's worth. A control that
  can only do nothing is worse than no control.
- **The page follows the app on screen, and that is computed in
  `build()`** rather than pushed from `present()`, so every route in gets
  it free: ^Tab, the launcher, an app presenting itself. Switching to an
  app on the other page would otherwise leave six buttons with none of
  them sunken and no clue where you are.
  It follows only when the app has actually CHANGED (`_followed`), or a
  manual `>>` is undone by its own rebuild — flip the page, build, and
  the current app drags it straight back. Browsing has to outlast the
  redraw that shows it.
- **Twelve apps is the machine's ceiling** (`ui.MAX_APPS`), and it is the
  BAR's number: two pages of slots is what the strip can show with the
  buttons still readable, and an app you cannot reach may as well not be
  running. `ui.start()` refuses the thirteenth and puts up a modal
  saying so, before importing anything — a launcher tap that silently
  does nothing is indistinguishable from one the machine missed.
  **The gate is `UIScreen.__init__`, not the launcher**, and that
  distinction is not theoretical: thirteen `edit('a')`s at the prompt
  build their screens with their own hands, never go near `start()`, and
  grew a third page on the bar. A constructor cannot return None, so it
  raises `ui.TooManyApps` — before allocating anything, since a refusal
  that has already made a group has leaked one — and tulip's REPL prints
  that one as a single line rather than a traceback, because it is an
  answer to what you typed rather than a bug in it.
- the **sunken** button is the app on screen. That bevel is the bar's
  only way of saying where you are.
- the **tray** at the right end: the wifi state and the clock, and THE
  WHOLE TRAY IS THE BUTTON — anywhere in it opens settings. It used to
  be two 22 px icons you had to hit, one of them a gear that only opened
  settings; a gear is a picture of the word "settings", and the box was
  already 40 tall. So the gear went, the clock took the room and moved
  up to the house MID face — it is the one thing in the bar you read
  from across the room — and the plate carries the handler.
  Its width is **measured, not chosen**: `ctrl_w()` builds one label,
  asks it how wide "00:00" is in the current face and adds the glyph and
  three bezels. A fixed 132 was right for the two icons it was written
  for and would go wrong the moment the clock's font changed — which is
  a PREFERENCE. Everything else on the bar sizes off what is left, so
  this number has to be honest.
- the **wifi glyph stays**, because it says something the clock does not:
  three arcs when this machine is on a network, and the same silhouette
  HOLLOW when it is not, which is what a laptop shows for a radio that is
  off. `taskbar.wifi_on()` is the question, and a desktop or a browser
  answers yes by definition — `wifi.supported()` is false there because
  the host's own networking is already up, with nothing to connect. Both
  states are ONE baked image picked with `set_src`, because a sprite's
  picture is fixed at birth and an icon that follows the radio would
  otherwise cost an image per change. It is polled on the clock's own
  lazy cadence, so a state change costs a sprite swap and not a rebuild
  of the strip.

- **a computer joins the tray while the SD card is shared** with the
  computer on the gadget port — the emoji set's own `desktop`, drawn by
  a label, in a hit group of its own so a tap on it opens settings on
  the Devices tab (where the share/unshare button is) and a tap
  anywhere else in the tray still opens settings plain. It is polled
  from the frame tick (`usbdisk.any_shared()`, one bool), and a change
  REBUILDS the strip, because the tray is measured and the icon is
  part of the measurement. See "The USB gadget" for why the card is
  read-only here while it is up.

- **a battery sits between the wifi glyph and the clock** on a machine
  that has one to report (the Elecrow's STC8, `tulip.battery()`), and
  nowhere else: it appears on the first reading of the session (a
  rebuild, since the tray is measured) and stays, so an empty connector
  is a struck-through body rather than a vanishing icon. One ARGB atlas
  of 25 cells picked with `set_src`, the wifi glyph's shape: GREEN juice
  in eighths, the same with a bolt while charging, full-and-plugged (the
  bolt cut out of a full body), no battery, red juice under 20% and not
  charging, and a red outline as well under 10% -- the STC8's own blink
  threshold. The outline wears the palette's dim. ARGB rather than A8
  because the bolt is cut out of the fill and the juice is not the
  palette's tint; a recolour repaints it in place, clearing through the buffer
  since fill and poly cannot make a pixel transparent again. Polled once
  a second from the frame, which is free: `c_panel.battery()` answers
  from a cache a C task refreshes every ten seconds (see ELECROW_V1 --
  the STC8 shares the bus with the CV chips). `taskbar._battery_read` is the seam a desktop
  run uses to fake every state.

Every colour derives from ONE pref, `taskbar_bg` (default Win95 grey,
192/192/192): the button face is a darker shade, the two bevel colours a
lighter and a darker one again, and the label colour flips on the bar's
luminance so a dark bar still reads. Settings edits it with the same
colorpicker as the console, retargeted by two buttons under it.

Two things learned building it, both now load-bearing:

- **A button is one baked image, not five rects.** surfer's node pool is
  4096 for the whole machine and the bar is permanent, so five rects a
  button times nine buttons is 45 nodes held for the session. Eight
  cached skins (four widths x two states) cover every bar it can draw,
  and one blit beats five fills for the same pixels — the compositor's
  own "bake at final size" rule. Before this, opening a sixth app threw
  `node pool exhausted` from inside `build()` and out of `present()`.
- **A live recolour repaints, it does not rebuild.** `set_color` runs on
  every colour-picker callback, and rebuilding the strip each time killed
  it with `memory allocation failed` inside a second: surfer's
  registry was append-only and `destroy()` never unpinned, so each
  rebuild leaked ~4.4 KB (measured: 1.33 MB over 300 events). The skins
  are allocated once and repainted in place; the sprites already point at
  them, so `node.damage()` is the whole update. That leak is **fixed in
  surfer now** (the registry is keyed by pool slot and a freed-node
  callback clears it), but repainting is still the right shape here —
  rebuilding a permanent strip per picker event is work nobody asked
  for.
- **The bar must never take down its caller.** It is the last thing built
  and the first that should give way: an app with no chrome is still an
  app you can use, whereas an exception out of `present()` is a machine
  you cannot switch away from. `build()` catches and prints.

`make test-taskbar` covers slot layout at every app count (the seventh
slot used to draw over the clock — the width is derived from the space
actually left now), which button is sunken, the close boxes, and that a
full node pool cannot break switching. surfer nodes cannot be walked from
Python, so `taskbar.layout()` reports what the bar drew.

**ONE LAUNCHER ENTRY PER APP FOLDER, and getting that wrong put three
apps nobody wrote into somebody's drawer.** `_launch` puts a folder
app's directory on `sys.path` and never takes it off — deliberately,
since the app imports its companions lazily while it runs — and
`modules()` walks `sys.path`. So the moment you RAN a downloaded app,
every `.py` beside its main.py became a name in the list. plop_splat
off TULIP WORLD ships its author's own undo history
(`main_pre_gemini.py`, `main_pre_classes.py`, `main_pre_cleanup.py`),
each a copy of main.py declaring a UIScreen, so `is_app` said yes to
all three.

Reported as the app having **"uploaded a bunch of files to my Yours
folder"**, which is exactly what it looks like from outside and is not
what happened: the files were always in the folder, and the LIST went
and found them. Nothing was written anywhere.

**`_launched_paths` is a RECORD, not a test, and that distinction is
the whole fix.** The obvious rule — a directory holding a `main.py` is
an app folder — was written first and is wrong twice over: it
classifies the USER'S DRAWER as an app the moment somebody leaves a
stray main.py in it, which one real machine had; and on the DEVICE the
drawer is `/`, where MicroPython's own frozen boot main.py lives, so
every board would have listed nothing at all. Measured on the reporting
machine: the drawer's 16 apps vanished. `_launch` is the only thing
that ever adds one of these entries, so `_launch` is what remembers,
and the record dies with the session exactly as the `sys.path` entry
does.

What is left to scan is therefore the drawers apps actually live in —
`fs.roots()`, the user directory and a mounted card, both put on
`sys.path` by `fs.setup` — and the shipped directories. `make
test-taskbar` holds all three halves: a folder app in a drawer is
listed, running it does not multiply it, and a stray main.py in the
drawer does not hide the drawer.

**THE FIRST TAP ON THE TULIP BUTTON TOOK A SECOND, and it was
`utf8_text`.** is_app reads every source in the drawer once a session
and the first launcher open paid for the lot in ONE frame — profiled
on the P4X through a wrapper on every call the tap can reach (a tap
injected from the REPL did not show it, because that REPL session had
already warmed the cache by accident): 887 ms in the frame, 800 of it
in is_app, and of THAT 604 ms was `utf8_text` walking 64 KB of source
a byte at a time in Python, against 3 ms for `bytes.decode()`. The
walk is stricter than MicroPython's decoder by exactly two classes of
lead byte (C0/C1, F5..FF), which can never be continuation bytes — so
decode() first, a `find()` per forbidden lead, and the walk only for a
file that fails either; identical answers, checked under the real VM.
`_declares_app` stops before stripping when neither marker is in the
file at all (108 ms of split-and-find proving what one `in` says).
What is left of the cold scan (~300 ms on that drawer) runs in
`ui.warm_launcher()`, a generator `task.run()` steps a module a frame
from 1.5 s after boot, so the first tap opens the list in the 64 ms
every later one takes.

**AND EVERY LATER TAP PAID FOR THE SCAN AGAIN.** `open_launcher` and
each folder tap called `modules()` afresh: a listdir of every drawer on
`sys.path` and two stats per folder in it, between the tap and the
panel. With programs on the SD card that is a large part of a second,
per open and per cascade. The scan is cached now (`ui._scan`): the list
draws from the last one at once, the cascade draws from the groups its
panel was built from (`_groups_shown`, no scan at all), and a rescan
runs behind the open list a step a frame (`_rescan_steps`, on
`task.run`). If it finds the drawer changed, `launcher_tick` redraws
the open launcher where it stands, same cascade open, unless a finger
is on a row. So an app made a second ago appears a moment after the
list opens. `ui.launcher_groups()` called by hand still reads the disk
(`fresh=True`); a standalone app with no `task.poll()` never steps the
rescan. Not yet timed on a board.

`ui.modules()` is the scan (it also feeds the boot banner). **An app is
one that follows the protocol**, decided by `is_app()` reading the source
for `(ui.App)` or `ui.UIScreen(` — NOT by importing it, since importing
to find out would run it, and a half-finished scratch file in the user's
directory is exactly what should not run. The marker has to be in CODE:
`is_app` strips docstrings and comments first, because `synth.py` shows
`class Parallax(ui.App)` in an example in its own docstring and a LIBRARY
offered in the launcher as something to run is worse than the scratch
file the test exists to exclude. That keeps `dog.py`, the benchmarks (`bench`,
`amybench`, which print rather than present) and the `amy` library out of
the launcher while leaving them importable. Frozen modules have no source
to read, so `FROZEN_APPS` names them.

### A byte that is not UTF-8 is one character, not a lost file

`ui.utf8_text(data)` -> `(text, bad, line)` is the machine's ONE answer,
and it is in ui.py rather than in any of its three callers for
`tb_text`'s reason: **friend** sends the file, **`is_app`** classifies
it and **the editor** opens it, and three spellings of "mend it" is how
they start disagreeing about what is in somebody's source. It walks the
bytes and puts a `?` where a sequence is not legal — stricter than
MicroPython's own `utf8_check`, so the result is valid by construction
rather than by agreeing with one implementation — and returns the COUNT
and the LINE, because MicroPython's UnicodeError carries no message at
all and "save it as UTF-8" is not something anybody can act on without
being told where to look. A sequence cut off at the END is dropped and
not counted: a caller reading to a byte ceiling (friend truncates a
companion at 24 KB) splits a character there as a matter of course.

Each of the three used to answer by DROPPING THE FILE, and each failure
looked like something else entirely:

- **`is_app` took the app out of the launcher** — the UnicodeError hit
  its catch, which fails toward "not an app" — while `run("probably")`
  carried on working, since `start()` imports and never scans. That is
  the exact shape that reads as a task bar bug rather than a bad file.
  A byte the file cannot carry says nothing about whether the source
  declares a UIScreen, so it gets no vote.
- **The editor would not open it**, so the one tool that could fix the
  byte was the one tool that could not show it to you. It says so on
  the open — before anything is typed, since what is on screen is not
  what is on disk — and again on the save that makes the `?` real,
  because by then the line from the open has long since been replaced
  and that is the moment the file stopped having those bytes in it.
- **friend sent the request anyway**, without the source; see its
  section.

`import` never minded any of it — the lexer does not validate UTF-8, so
the app ran the whole time with the byte sitting in a string as
mojibake. Nothing that EXECUTES the file ever complained; only the
things that READ it did.

### One manifest, and a lint that checks it

**All three builds freeze one list**, `bindings/tulip_manifest.py` — the
environment, every app, the baked art. The device manifest and the web
variant each `include()` it and add only what genuinely differs, which
turns out to be three files, all device-only: `main.py` (the web build
is booted by its host page) and the two benchmarks, which measure a
board. Paths in it are relative to ITSELF, which is what lets one list
serve two callers with different roots: MicroPython's manifest reader
chdirs into each included manifest's directory, so `../apps` means the
same thing from `boards/TULIP_P4/` and from `bindings/tulip2/web/`.

It is one file because the two lists had silently diverged, and **the
desktop is structurally unable to notice**: `make mac` freezes nothing —
`apps/` is a real directory on `sys.path` — so an app can be written,
tested and shipped while being in NEITHER manifest, work perfectly on a
laptop, and simply not exist in the browser or on the board. That is
what happened to atlas and pixie, with no error anywhere.

**And there were FOUR lists, not two.** `modules()` cannot enumerate
frozen modules, so a frozen target's boot banner and launcher read a
tuple in `ui.py` — and there were two of those as well, `FROZEN_MODULES`
and a hand-kept `WEB_MODULES` which had drifted further still: it was
missing `amy` and `midi`, both of which the web build has frozen all
along. They are now ONE list plus `DEVICE_MODULES`, the same three
extras, mirroring the manifests exactly.

`tools/check_manifests.py` runs in `make lint` — no build, nothing
executed, it reads the manifests and `ui.py` as text — and fails on all
four drifts: an app frozen but absent from `FROZEN_APPS` (invisible in
the launcher), an app frozen but absent from `FROZEN_MODULES` (not
importable by name), a name listed that nothing freezes (an import that
fails on device and web only), and an app in `apps/` that no manifest
freezes at all. Each was verified to fail by breaking it on purpose.
`make test-web` additionally asserts atlas and pixie BY NAME in a real
browser, because the count alone would not have caught this — the count
was fine, it was just smaller than anyone had checked.

`ui.start(name)` focuses a running app or imports it — and
drops it from `sys.modules` first, because a module only executes on
first import and an app that has quit would otherwise refuse to restart.
`ui.run()` at the prompt does the same (its old quit-and-restart is
gone: restarting fresh is quit, then run). **Unless the app declared
`multi=True`** — `ui.App(multi=True)` / `ui.UIScreen(..., multi=True)`,
a public flag any third-party app can set — in which case launching it
while it is up opens ANOTHER copy. The editor, ssh, pixie, files and
friend are multi; everything else is one-copy by default, which is what
a launcher tap on a running app should mean. The flag is read off the
RUNNING instance, the only place it can be read without importing the
module to ask. A multi app owes the bar's SECOND LINE a descriptor
(`retitle()` — the editor's line): the server for ssh, the file for the
editor and pixie, the folder for files and friend. Slots with no second
line are identical buttons, and six of them is a bar nobody can use.

All eight apps are converted: fontshow, gamma9001, voices, parallax, and
the four demos (space, forest, padtest, pulse) copied out of surfer's
examples — CLAUDE.md always said that layer would migrate here; surfer
keeps its own copies for its own repl. `widgets` is tulip2's own: every
widget the `surfer` module exposes, on FIVE TABS, each under a live
readout of what its callback reported — a specimen sheet that doubles as
a manual test, since a widget that stops reporting stops moving a number.
It found three real bugs on its first run — horizontal scrollbars drew as
beads, their MicroPython callback reported a Q16 fraction instead of the
caller's unit, and `textinput` turned out never to have been bound at
all. All three fixed in surfer.

It was one screen and one screen was FULL: twelve cards tiled edge to
edge, with the colorpicker left out entirely because there was nowhere
to put it — a sheet that cannot show a widget is not a sheet. Tabs
(buttons, knobs & sliders, scrollers, text, other) gave every page room
to be laid out for what is on it, and the missing widget a home. The
tabs card holds TABS INSIDE A TAB, which is not a stunt: it is the check
that the strip's handler belongs to the strip and not to its page, or
the outer page would change every time you tapped an inner one.
`tb303` is a Roland TB-303: the real panel (three bands, the six sound
knobs, the two big selector knobs, the black key section with its lamps)
over one AMY oscillator — saw or square into a resonant LPF24 with the
filter swept by an envelope, which is the whole machine. The pattern
lives in AMY's C sequencer, two slots a step, so SLIDE is literally the
absence of a note-off plus a portamento on the next note-on. surfer's
`led` and `selector` widgets were added for its panel.

Two things the panel taught about drawing on a LIGHT background, both
reported from the bench: **a pale widget on a pale panel cannot be
rescued by its art.** surfer's knob and selector art is A8, so the tint
IS the widget's colour, and the default is a chrome grey that all but
disappears on this silver. The answer is a tint with contrast — which is
also what Roland did, since the two selectors and the tempo and volume
knobs are dark on the hardware and only the six sound knobs are chrome.
And **the bottom of the screen is 546, not 600**: the readout under the
panel sat at 548, entirely behind the task bar, and the help line was
cut through the middle. Both are laid out from MEASURED label heights
now (a MID label is 22px, a SMALL one 17) rather than eyeballed.

Two things it learned the hard way, both now in `synth`'s remit: AMY's
sequencer slots are a ceiling tulip2 sets (1024 — see below) and a tag at
or above it is
REJECTED with a printed complaint rather than an error (the first version
hand-picked 256 and played nothing), and AMY clamps the filter's floor
but **not its ceiling** — env mod and accent each add octaves in the log
domain, so cutoff+envmod+accent all up drove the LPF24 unstable and the
output saturated at full scale (measured: peak 255.98 against 0.5
nominal). tb303 shares out the octaves under a ceiling instead, which is
also what the hardware does: with the filter already open there is
nothing left for the envelope to open.

`friend` is the CLI coding assistant everyone now runs in a terminal,
except the terminal is a Tulip and the year is 1990: Workbench blue, a
title bar naming the drawer you are in, an ASCII tulip in the corner, a
transcript that grows and a box along the bottom you type into. `friend`
bare at the prompt starts it, the way you would type `claude` — the
`_Friend` object in tulip.py, upysh's idiom, and `friend("dir")` cds
first because that is what typing `claude` in a terminal means and this
machine has ONE working directory.

**IT ONLY WORKS SIGNED IN, AND SAYS SO IN ORANGE.** friend's whole
job is a server round trip billed to an account, so being online and
signed in to TULIP WORLD are PRECONDITIONS, checked at boot and again
on every activate — not errors to discover a minute into a request.
Gated, the transcript shows one orange message and the WHOLE CHAT AREA
is the button (a machine with no keyboard has to be able to tap its
way out): a tap goes to settings' World tab through `ui.world_login`,
and coming back with the account sorted greets you by name, smiley
included. A line typed while gated is refused with the same message —
`say_you` never runs, so the refusal cannot be mistaken for a request.

**It writes apps.** `server/` is the other half — a FastAPI service that
prompts a model with surfer's and tulip2's own reference docs, and hands
back a folder: `myapp/main.py`, plus `myapp/assets.py` when the app uses
art. The answer arrives LATER than the call, because an app may not sit
and wait for a socket: `net.py`'s non-blocking fetch is the shape — send,
print a "thinking" line, let a callback add the reply.

**SOUND GETS ALWAYS-ON GUIDANCE, because tools were proven not enough.**
friend had the same three reference tools and the same vendored amy docs
as tulipcc's AMYboard generator and was still worse at AMY — and the
generation log showed why: a model does not look up what it does not
know it is wrong about. It "knows" a plausible AMY and writes it
confidently — a GM drum kit on an allocated Synth (silent, and the
correction round kept the broken shape), GM program numbers read as AMY
patch numbers (`patch=81  # FM lead` is Juno preset 81). tulipcc hit the
identical wall and answered with `AMY_AGENTS.md` in the system prompt;
`server/amy_guidance.md` is that answer here — the kwarg allowlist,
patch ranges, how a drum kit is set up, vel-vs-amp, envelope strings,
mod-dict LFOs, SFX recipes lifted from parallax, and the dialect table
for the sketches below. Loaded per request like `pitfalls.md` (an edit
is a push; stable bytes keep the prompt cache warm), ~3k tokens that
caching prices at a fraction of a cent. Three supporting changes:
`MAX_TOOL_TURNS` back to 6 (a ceiling, not a target — UI requests stop
at 2–3 on their own, and the requests that spend 6 are the ones where a
wrong kwarg costs the user a whole silent round trip), a per-category
read cap so `synth.md` (36 KB) stops being silently truncated by the
flat 24 KB limit on every read, and a `music` reference category —
AMYboard World's featured/official sketches, vendored by
`tools/fetch_amyboard_sketches.py` (in `make friend-refresh`), curation
theirs. They stay in AMYboard dialect ON PURPOSE: what friend mines
them for is the sound design, the guidance file maps the plumbing, and
38 hand-ported sketches would be 38 chances to break a sound nobody
here can verify by ear. `python/synth.py`'s own module docstring was
teaching the kit-on-a-Synth trap as its lead example — the lib category
is reference corpus, so a doc bug there is a generation bug — and is
fixed with it.

**AN APP CANNOT ASK FOR ART THAT DOES NOT EXIST.** The model searches an
INDEX of the real Kenney library and names paths out of it; a path it
invents is refused before a byte is fetched, and art the CODE needs and
cannot have is an error that stops the write rather than a note under
"wrote main.py". An app that cannot start is not a smaller win than no
app; it is a crash with a filename on it.

**THE ART IS FILES IN THE APP FOLDER, and `assets.py` is gone.** What
came back used to be a generated module binding names to PNG byte
literals — `SHIP = b'\\x89PNG...'` — which an app then drew as
`assets.SHIP`. It is `ship.png` sitting beside `main.py` now, drawn with
`art.node("ship.png", x, y)`.

That file was written for a machine with no obvious place to put a
picture, and an app is a FOLDER, so the obvious place exists. Three
things it bought:

- **an update ADDS a file instead of replacing a module**, which
  deletes a whole class of bug. `assets.py` was rewritten from whatever
  manifest each answer emitted, so a second round that declared only the
  art it was ADDING deleted the picture round one used — `AttributeError:
  'assets' has no attribute 'SHIP'` on the first frame. Preventing that
  took the manifest being echoed back into the file as comments, the
  client scraping those comments out and sending them up, a paragraph of
  prompt begging the model to repeat every line verbatim, and a check in
  `_art` for names the block dropped. **All four are deleted.** Nothing
  touches `ship.png` unless something writes `ship.png`.
- **the art is art.** You can open it, edit it in `pixie`, drop a better
  one over it, or send the folder through World. A hundred kilobytes of
  byte literals in a source file is none of those.
- **it costs nothing at import.** A `.py` of byte literals is parsed and
  held by the VM whether the app draws it or not.

What is left of `_art()` is the honest half: art the model asked for that
does not exist, and pictures the CODE opens that nothing has. The second
one now takes `have` — the names the client says are already in the
folder — because on an update the code may quite correctly draw a
picture no line of this round's manifest mentions.

**AND ART A TURN MOVES OFF IS PRUNED, because a leftover reads as a
request.** Nothing in the protocol deletes a file, so an app whose
smiley PNGs were swapped for real emoji characters still held the PNGs
— and the next request advertised them to the model under **USE THESE**
("if the request mentions pictures at all it means these ones"), each
described by the index as a smiley. "More variety in the emojis" was
therefore answered by swapping the files back in: generation 671 undid
670, reported from the bench as friend resurrecting assets it had been
asked to drop. Two halves, one per layer:

- **The client prunes on the TRANSITION** (`prune_art`, from
  `landed()`): a picture goes iff the main.py this answer replaced drew
  it and nothing in the folder draws it now — both sides through
  `ui._code_only`, companions counted on the keep side, and any failure
  to read a file prunes nothing. Only an id-shaped name is ever touched
  (`_asset_id`, tools/assetid's alphabet spelled client-side — exact,
  every id carries a digit by construction), because an id names a
  picture the library can always re-supply, where `ship.png` might be
  the only copy of something somebody drew. Art saved out of atlas for
  later is referenced by no code and never qualifies. It goes to
  `.bak`, not away, so `/revert` — which already restores
  `<art>.png.bak` by the same predicates — puts the picture back beside
  the main.py that drew it; the transcript names each one removed.
- **The server's framing splits on the CODE** (`frame_request`):
  pictures the code draws keep USE THESE, and pictures nothing draws go
  in their own block that names them leftovers — "if the code draws
  emoji as CHARACTERS, 'more variety' means more characters, not these
  files." That half is what covers a folder that is ALREADY stale,
  since the prune only fires on the turn that makes the change; a
  fresh folder with no code keeps the old framing whole, because the
  saved-a-pizza case is that block's whole reason to exist.

**A COMPANION MODULE IN THE FOLDER IS SENT, SEEN AND IMPORTABLE.** "make
an animation using the beats — music is in beats.py" came back as a
main.py with its own drum machine written from scratch, because friend
was a one-file protocol at both ends: `read_app` sent main.py alone, so
the model never saw the API it was asked to call (`files_in: []` in the
generation log, against a request that names the file) — and had it
guessed `import beats` anyway, the validator would have refused it as a
library this MicroPython has not got. Three locks now, one per layer:
`read_app` sends EVERY `.py` in the folder — all of them WHOLE, see the
next paragraph; the old era's byte-literal `assets.py` stays home,
main.py's own import keeping it allowed —
`frame_request` names them COMPANION MODULES importable by bare name (a
folder holding modules and no main.py yet is "build main.py around
them", the pizza-sprite lesson in code), and `folder_modules()` joins
the validator's `also` set so `import beats` passes exactly when
beats.py was sent. WRITING is still main.py only — `FILES` is the write
allowlist, so a confused answer cannot touch a companion — the model is
told so, and a request to change a companion is answered in the note
rather than by a file the client would silently drop.

**NOTHING A PERSON SENDS IS EVER TRUNCATED — IT IS WHOLE, OR REFUSED
WITH A NUMBER.** Both ends used to cut at 24000, and that number was
never a decision about source at all: it is `reference.MAX_READ_CHARS`,
the cap on the model READING DOCS through a tool, a latency budget
across four tool turns ("the difference between a 13-second answer and
a 100-second one"). It got copied onto files that are sent once, in the
first message, where it buys nothing and costs everything —

- **a cut `main.py` is an app handed back short.** `MAX_FILE_CHARS`
  says what that does: the model reads a file with no end, and a
  WHOLE-FILE answer — which the protocol invites whenever a change is
  too big to edit, and which `resolve_answer` lets win — comes back
  missing its tail, the final `.present()` included. Edits escaped it,
  since they resolve against the full `files["main.py"]` rather than
  against what was framed. That was half-fixed once: the REFUSAL
  ceiling went to 100k and the slice stayed, so every app between the
  two numbers still arrived chopped, and 873 lines is about 28k
  characters.
- **a cut companion is a library with no end**, which is `read_app`'s
  own bug with a subtler symptom — the model calls an API whose second
  half it never saw, or reinvents what it could not read. reference.py
  already wrote the rule it was breaking: "the model never knows what
  it did not see, which is the worst shape a truncation can have."

So `friend_api.check_files` is the only bound, and every limit in it
NAMES ITS NUMBER: `MAX_FILE_CHARS` (100k) per file, `MAX_FOLDER_CHARS`
(150k, ~40k tokens — rally is the biggest app here at 39k) over the
folder, and eight files. The folder total is the one that was actually
missing: "split the app into more files" is what the per-file refusal
tells you to do, so eight files each under the per-file cap is 800k
characters and about the whole context. It is its own function so a
test can call it — the alternative is a request object, a body model
and a live model call to find out whether an oversized folder is
refused. `reference.MAX_READ_CHARS` stays exactly where it was; it is
right for what it was written for.

**...AND A COMPANION THAT IS ITSELF AN APP IS A SPARE COPY, NOT A
LIBRARY.** `main_backup.py` and `main_before.py` beside a main.py are
what somebody's own undo looks like, and sending them is worse than
wasteful: `frame_request` names every companion as a module to IMPORT
AND CALL, so three copies of one drum machine went up described as an
API to build on, and `folder_modules()` would have let `import
main_backup` past the validator. `_is_copy` is the launcher's own test
through the same `ui._code_only`, so there is one predicate rather than
a second to keep in step — and stripping docstrings first is what keeps
a real library that shows `class Parallax(ui.App)` in its own docstring
from being read as a copy, which is `is_app`'s lesson exactly.

**ONE BYTE THAT IS NOT UTF-8 USED TO COST THE WHOLE APP**, and the shape
of it is worth more than the fix. MicroPython's text-mode `read()`
raises UnicodeError on bytes that are not valid UTF-8, so one latin-1
character anywhere in an 873-line main.py — a curly quote off a desktop
editor, a degree sign, half a paste — made the file unreadable, and
`read_app` said so and sent the request ANYWAY. What the server then
received was a change request with no source in it, which
`frame_request` reads, correctly, as "the user is making a NEW app":
reprint after reprint from scratch of the file he was asking for one
line of, each long enough that the proxy answered `upstream error`
rather than the model. Reported as two unrelated bugs — "it is still not
updating the name of the drum on the track's display" and three files
"not sent (UnicodeError)" — which are one bug seen from both ends, and
the first of them names a symptom in an app friend never once saw.

Two answers, at two levels:

- **The file is read `"rb"` and MENDED** — `ui.utf8_text`, below, which
  is the machine's one answer to this and not friend's. Since the
  answer comes back whole and is written over the top, asking friend for
  anything at all now REPAIRS the file.
- **An app that EXISTS may never go up as a new one.** `submit()`
  refuses when main.py is on the disk and missing from what it is about
  to send. That is unreachable by the route above now, and it stays
  because the invariant outlives its one cause — the price of finding
  out the other way is a minute of the model's time, somebody's quota,
  and their app overwritten by a stranger.

**AND `import` NEVER MINDED**, which is what made the whole thing so
quiet: MicroPython's lexer does not validate UTF-8, so the app RAN the
entire time, with the bad byte sitting in a string as mojibake. Nothing
that executes the file ever complained; only the things that READ it did
— which is why this arrived as three unrelated reports about the app
having vanished, the editor refusing to open it, and a drum name that
would not update.

**AND THEN THE MEND STARTED REPORTING FILES NOBODY WROTE**, which is the
same machinery seen from the other end and is worth its own paragraph
because the fix was right and the INPUT was not a file:

```
._main: 8 bytes that are not UTF-8, first on line 1
._main_backup: 8 bytes that are not UTF-8, first on line 1
._main_before: 8 bytes that are not UTF-8, first on line 1
```

Three complaints, per request, about source that does not exist.
`._main.py` is macOS's **AppleDouble** — the resource fork written
beside every file the moment a folder crosses a filesystem with no
xattrs (a FAT card, a share, a zip somebody mailed you), 163 bytes
beginning `00 05 16 07`, and named so that it ends in `.py`. So
`read_app` sent it: eight bytes of a header mended to `?`, a complaint
naming a file its owner has never seen, and — much the worse half —
`frame_request` naming `._main` to the model as a COMPANION MODULE TO
IMPORT AND CALL, with `folder_modules()` ready to let `import ._main`
past the validator. Reported as friend being confusing, which it was.

`ui.hidden_name(fn)` is the answer and it is one line, but it is in
ui.py rather than in friend for `utf8_text`'s exact reason: the launcher
lists a folder, friend SENDS one and `ui.pick` draws one, and three
spellings of "that is not a file" is how they start disagreeing about
what is in somebody's app. It answers on the NAME alone — no stat, no
read — because every caller is already walking a listing.

The rule is **the leading dot, not `._` in particular**. AppleDouble is
only the case that was reported; `.DS_Store` rides in the same folder,
and the next filesystem's litter will make the same statement, which is
that a name begins with a dot precisely so tools do not treat it as
content. `_art_name_ok` — the WRITE side, which already refused a
leading dot — spells it through the same predicate now.

**`files` is the exception and shows them**, because showing you
everything on the disk is a file manager's whole job and hiding the turd
is not much use when deleting it is why you opened the app.

**AN ANIMATED ASSET JUST WORKS, and neither end has to know.** If the
path the model names is the leader of an animation group, `bake()` emits
the whole FILMSTRIP with its `Animation` chunk (the format `python/anim.py`
defines) instead of the first frame, and `art.node()` reads that chunk and
returns a playing `surfer.filmstrip` at the file's own fps. So the model
searches for "an animated walking guy", names the path it gets back, and
draws it with the same line it would use for a rock — which is the only
way this could work, since it cannot be asked to reason about a frame
layout it never sees. The decision is made on the SERVER, from the index,
because that is the only place that knows the other frames exist.

**Bytes ride in their own field.** `files` is text and stays text — the
client writes it with `open(p, "w")`, and a PNG through that is corrupt on
some targets and a `UnicodeDecodeError` on the rest — so the pictures come
back base64'd in `binaries` and are written `"wb"`. Two fields also means
an older client gets no art rather than a folder of mojibake. A file NAME
is checked at both ends (`assets._NAME` on the server, `_art_name_ok` on
the Tulip): these are bytes off the network being written into somebody's
filesystem, so a name with a slash in it is a write outside the folder,
and the lock belongs on the machine that holds the files as well as on
the one that bakes them.

**THE SERVER CANNOT TELL WHETHER AN APP RUNS**, only whether it parses,
is a UIScreen, and imports nothing missing. A `TypeError: can't convert
tuple to int` on line 33 of `frame()` gets past every one of those. So
friend runs what it wrote, on the frame after it writes it, before it
says the app is finished: `smoke()` starts the app, drives
`SMOKE_FRAMES` (5) frames, and puts it away again.

- **It drives the frames BY HAND, and it has to.** `ui.tick()` only ever
  calls the CURRENT app's frame, so the moment the app under test
  presents itself friend is backgrounded and friend's own frame — the
  code doing the testing — stops being called. They are called straight,
  inside the one friend frame that started it. Nothing composes in
  between, which is exactly right here: the question is "does it throw",
  not "what does it look like". It is also why nothing flickers — by the
  time `surfer.tick()` composes, friend is back on screen.
- **Five frames, because a FIRST frame is where these break** — the ones
  that read something `build()` got wrong. Few enough that a heavy app
  costs one slow friend frame and not a stall anybody sees.
- **It puts the app away whatever happens, and it finds it by what is
  NEW rather than by what is in FRONT.** A check that leaves the app it
  was testing on screen is not a check, it is a launch; one that leaves
  a crashed app in the task bar is exactly the dead slot `run_app`
  already exists to prevent. The teardown used to quit `ui.current()`,
  which is the app under test only when that app PRESENTED itself — and
  the case this check exists to catch is the one that did not. There the
  current screen is friend, so nothing was quit and the screen the app
  had already registered BY BEING CONSTRUCTED sat in `ui.running` and in
  the task bar for the rest of the session, with the next attempt
  de-duplicating to `boom 2`. `run_app`'s own cleanup cannot reach it:
  from its side the launch returned. So smoke snapshots `ui.apps()` and
  sweeps whatever the launch added.
- Touch handlers are NOT exercised, since nobody is touching it. A crash
  that needs a finger still arrives the long way round.

**AND THE LONG WAY ROUND IS `ui.last_crash()`.** An app that starts fine
and dies ten seconds later is caught by the HOST, printed at the prompt
and quit there — friend hears nothing. Two doors back in, and they are
the same door from either side:

- **friend's `activate` asks what died while it was away.** If it was
  the app friend is holding, the transcript says so and offers `/fix`.
  It ASKS rather than acting: a generation the machine started on its
  own while you were reading something else is one nobody asked for.
  Once, not every time you switch back — hence the counter on the
  record.
- **`fix` at the prompt** is the same thing for somebody who never had
  friend open. It starts friend, and `fix_now()` DEFERS to friend's own
  next frame rather than opening a folder from inside the REPL's exec.

`ask_repair()` is the one place a traceback goes back up, and the latch
on it is worth keeping: **ONCE automatically, unlimited when asked.** A
second failure of an unattended repair means the fix did not work, and a
machine that keeps trying burns somebody's quota on a loop nobody is
watching — but a person typing `/fix` IS watching, so that path forces
it. The traceback rides in `body["error"]` as well as in the sentence,
so the server can see that an app it wrote did not run.

**A generation is twenty to seventy seconds, so the wait has to say two
things**: that it is working, and how to stop. The transcript line reads
`thinking...` with two CP437 music notes dancing to the right of it —
inline, where the eye already is — and the yellow status bar says
`Stop <Esc>`. It used to be a one-off `writing it...` in the transcript
and a `writing...` in the status bar, which after ten seconds reads as a
machine that has stopped rather than one that is working, with no way
out of either.

The notes are `chr(0x266A)`/`chr(0x266B)` rather than literals, and the
escape is deliberate: `make lint` refuses a character outside Latin-1 in
a string, because a string can be drawn in ANY face and only the
fixed-width ones carry CP437. That rule is right, and this is its one
real exception — a transcript is a TEXTGRID, which surfer refuses to
build from a proportional face, so the mono set is guaranteed here. The
`chr()` says so out loud instead of quietly widening the lint for
everybody.

**Esc CANCELS, at both ends.** It stops the in-flight request here AND
posts the request's id to `/api/friend/stop`, because an answer nobody
will read is still somebody's money and a rate limit. The server checks
that id in `call()` — the one place every model turn goes through, so
the first answer, each tool turn and the missing-art retry are all
covered — and stops where it stands. Between turns is the whole
granularity and it is enough: the expensive thing is the NEXT call.

Two things that make it work rather than nearly work. `cancel()` clears
`state["busy"]` and THEN cancels the request, which calls `landed()`
straight back with `error="cancelled"` — so `landed` drops any reply
that is not the one being waited on, or the transcript reads `no luck:
cancelled` under the line that already says `stopped.` And the request
carries an id built from a counter as well as `synth.ticks_ms()`,
because that clock only advances as AMY renders and stands still on a
silent machine — two requests would otherwise share a name and one Esc
would kill both.

It is **all textgrid**, the tracker's shape and for the tracker's reason:
a chat is a column of text. One grid node and one backing rect however
long the transcript gets, and the input box is three rows of `+---+` and
`|` rather than a `textinput` — which is what a string gadget looked like
anyway, and means the caret, the sideways scroll and the history are ours.
Three things it had to get right:

- **ASCII art has to be drawn WIDE.** A mono cell is about half as wide
  as it is tall (mono16 is 10x22), so a logo laid out as though the cells
  were square comes out squeezed to a third of its width: the first cut
  was ten cells across and read as three small brackets rather than as a
  flower. Eighteen — roughly two cells per pixel of width — puts it back.
  The tips take their petal's colour too; two cells of dark outline up
  there read as a gap rather than as an edge.
- **A transcript that FITS is drawn from the top**, and only anchors to
  the bottom once it is longer than the window. An almost-empty chat
  floated down onto the input box reads as a screen that has scrolled
  away from you.
- **Wrapping leaves a line that already fits ALONE.** Splitting on `" "`
  collapses a run of spaces, so `/help` — whose whole job is two aligned
  columns — silently lost them. A word wider than the box is broken
  rather than dropped, since that word is a path or a URL and is exactly
  what you wanted to read.

`/quit` sets a flag the next `frame()` answers with `False` rather than
calling `quit()` where it stands: it runs inside the key handler, which
is drawing into the very group `quit()` destroys. Same rule as the
editor's Quit button. `make test-friend` covers all of it — the keyboard
through surfer's own queue, the wrap, the scroll clamps, a tap in the box,
and that a quitted session starts again.

**A FRIEND REQUEST BELONGS TO A TULIP WORLD ACCOUNT.** friend has
required a sign-in since the gate went in, and that gate is ENTIRELY
CLIENT-SIDE: it reads a pref on the device, the token never left the
machine, and the service had no idea who anybody was — its only handle
on a person was an IP that `prune` deliberately blanks after a month,
and anything at all could post to `/api/friend/generate`.

The client sends its token in `X-World-Token` (a HEADER, because it is
a credential and the body is what this service logs verbatim), and
friend asks WORLD who that is. Four things follow:

- **It is an HTTP hop, not a shared database.** They are separate
  services with a volume each; world's `person` table is not friend's
  container to open. The one route that answers is `/api/world/me`,
  gated on the very token being offered — so friend learns a name and
  nothing else, and cannot learn one without being handed the
  credential. The token is never stored and never logged.
- **A failure is ANONYMOUS, not an error.** World being slow must not
  take friend down: an unresolved token logs the row without a name,
  exactly as every row before this did. Cached for five minutes so a
  generation does not pay for a lookup, and a FAILURE is cached for
  twenty seconds — long enough that an outage is not one six-second
  wait per request, short enough that a blip does not make somebody
  anonymous for five minutes.
- **The quota and the LINEAGE follow the person.** `_count` keys on the
  account where there is one: a household behind one router is several
  people, and one person on a hotspot and then on their wifi is one.
  `latest_for` likewise, so the chain of somebody's `ball` survives
  changing networks — the IP is the fallback and was never a claim
  about identity.
- **`who` is ADMIN-ONLY on the way out**, beside the IP. A name on the
  board is already public — it is on every file and every chat line —
  but WHAT SOMEBODY ASKED FRIEND FOR is not, and `_public` is the
  corpus view anybody can read.

**REFUSING an anonymous request is a SWITCH, and it is off.**
`FRIEND_REQUIRE_WORLD` turns the convention into a rule; leaving it off
is what stops every Tulip that has not updated from breaking
mid-generation, and the client's own gate already stops the honest
ones. Flip it once the fleet has caught up.

**THE SEAM BETWEEN THE TWO SERVICES HAS ITS OWN TEST**, and it needed
one: they share this repo and nothing else — no schema, no import, no
type — so renaming that route or its JSON key would log everybody as
anonymous for ever with no error anywhere. Neither service's own tests
can see it, since each is the half the other is missing. `make
test-world`'s third stage registers against the live world service and
asks friend's resolver who the token belongs to, signing out at the end
because a cache that goes stale rather than being dropped is the other
way this breaks quietly.

`atlas` is the whole Kenney library — 48,192 sprites and 4,812 3D
models — searched from the machine: type
what you want, see it, save it into one of your app folders. The art is
in surfer's repo and the searching is `asset_search`, the SECOND Railway
service (server/asset_api.py, railway-assets.json).

**A second service rather than more routes on friend**, and the reason is
what each one costs. friend needs an Anthropic key, takes a minute, is
rate-limited per IP and is logged as a corpus; this is a static index and
a cache in front of raw.githubusercontent — no key, milliseconds, safe to
hammer. One process would put a browsing UI behind friend's budget and
make friend's restarts drop somebody's search.

**One `railway.json` serves both**, picked by a variable —
`uvicorn ${RAILWAY_APP_MODULE:-friend_api}:app`, with `asset-search`
setting `RAILWAY_APP_MODULE=asset_api` and friend setting nothing. The
config-file PATH is a per-service setting the CLI cannot reach and
Railway's config-as-code wants an npm SDK this repo has no other use
for; a variable needs neither. Verified before it was pushed, by
deploying the new service from local files and asking `/health` which
app answered — getting that wrong would have taken friend down on its
next push. They share SOURCE though:
`server/assets.py` is the index, the matcher and the downscaler for both,
so a filter added for atlas is a filter the model gets in the same commit
(`search_assets` takes them today).

**Size filters are part of the QUERY** — `grass maxw=32`, `ship min=16
max=64`; `min`/`max` alone bound both axes — AND on four sliders, which
append their terms to whatever was typed. Later wins in `parse_filters`,
so a slider that is set overrides the same name in the box, and zero is
`any` rather than a filter you cannot switch off. (24 px is the floor for
a horizontal slider, not a taste: `surf_slider_new` refuses one shorter
than its own cap and raises `slider create failed` at build time.)

**COLOUR IS A SEARCH TERM.** Every sprite carries its dominant colour as
a third index column, so `green grass maxw=32` is a query somebody can
type. A term matches the path OR the colour, which is what makes it work
at all: Kenney names files `genericItem_color_051.png`, so the path
describes the THING and the colour describes how it looks.

**SEVERAL COLOURS ARE AN OR; everything else stays an AND.** That is
forced by the data rather than chosen: a sprite has ONE dominant colour,
so ANDing two of them is always the empty set. Measured — `green grass`
212, `blue grass` 4, `green blue grass` **0** before and **216** after,
exactly the union. Nothing that worked before answers differently unless
it named two colours, in which case it answered nothing. The vocabulary
the matcher checks against is READ OFF THE INDEX (`color_words()`), not
typed out, so a thirteenth colour needs no edit in the matcher — the
same rule that now ties the count in the docs to the file. It was
"eleven words" in three places, including the model's own tool
description, while listing all twelve; `make test-asset-api` counts them
now.

**The twelve colours are also twelve CHIPS in atlas**, beside the search
box, each appending its word to the query the way the size sliders
already append theirs. A selected chip gets a ring in whichever of black
and white it is NOT — a white ring on the white chip is a selection you
cannot see — on a light plate, because the ring contrasts with the CHIP
and a black ring would otherwise have nothing to read against on the
dark bar.

`tools/gen_kenney_index.py` bakes it — 39,713 PNGs decoded with pnglite
in 3m37s, cached in the index so a rebuild after new art costs only the
new art. The MODE of named pixels, not the mean: averaging a red-and-
green sprite gives brown, a colour that is not in it. Transparent pixels
are skipped (sheet art is mostly transparent, and counting it makes
everything "black"), and twelve words is the whole vocabulary, because a
hundred shades of blue-grey is a worse search than one `blue` — the
person searching does not know which shade the designer picked. It cost
229 KB on the index. Two of the twelve earned their place empirically:
`brown` is dark orange and half of Kenney's terrain lands there, and the
`grass1.png` that reads brown really is 100% RGB(165,112,66) — the namer
was right and the expectation was wrong.

**PAGES, not scrolling.** The server answers with a `total` and takes an
`offset`; `<` and `>` move a screenful and are always both present,
because a button that appears and disappears moves the other one under
your finger. They live at the bottom right corner of the grid, under the
last picture — they were in the title bar, which put "show me the next
screenful" as far from the pictures as the screen allows. The query that
produced the page is reused rather than whatever is in the box now —
retyping and then pressing `>` should not page through a search you can
no longer see.

**DISABLED HAS TO SHOW, and surfer's button cannot.** It has no disabled
state and its legend's colour is baked when the widget is made, so `<`
at page 1, and Edit and Save with nothing selected, are DRAWN buttons: a
rect whose colour changes (`set_color` guards on the node type) plus TWO
labels, a bright one and a dim one, with one hidden. That is rally's
inverse-video trick and it is here for rally's reason — a label's colour
cannot change, so a second label IS what a colour change looks like.
Disabled rather than hidden: a control that vanishes moves its
neighbour under your finger, and `Save` greyed out beside a grid you
have not tapped says "pick one" without a sentence.

**EVERY picture has a `[+]`**, and it opens an INSPECTOR rather than a
plain light box: the sprite at its own size in a white box saying
`original`, then the same image at 1/8, 1/4, 1/2, 1.5x, 2x and 4x, then
every rotation and mirror surfer has, then a copy bouncing round a box —
all on one screen, with an X. Three things it settled:

- The badge used to appear only on sprites the server had scaled, which
  made it a WARNING ("this is not its real size") rather than a control,
  and left most of the grid with no way in at all.
- **Rotation is quarter turns and nothing else.** `sprite.rot` raises on
  anything that is not a multiple of 90, because the P4's PPA rotates in
  quarter turns; an arbitrary angle would have to be rasterised in
  software on the one target that can least afford it. Mirroring is the
  same transform's other half and free, so it is shown too. Every pane
  reads its transform back off the sprite in `make test-atlas`, which is
  what proves surfer accepted it rather than quietly ignoring it.
- **A pane's caption has to be re-added after its art.** Nodes draw in
  the order they were added, so the sprite covers the label — and at 4x
  it covers the whole pane, which left the one picture that most needs
  naming as the only unnamed one.

**Where it saves is ASKED, not cycled.** There used to be an `app`
button stepping through the folders with a `main.py` in them, which is
two wrong answers at once: it could not reach a folder with no app in it
yet, and a button whose label is the ANSWER gives you no way to see the
choices. Save opens a folder browser — the editor's Files dialog idiom
at half the size, folders only, `..` floored at home. **The folder you
are IN is the target**, so Save is live the moment it opens and the home
folder needs no special case to be pickable; a tap descends, and the
title bar always says what Save means, because "selected" is otherwise
invisible when the selection is the room you are standing in.

**Edit hands the sprite to `pixie`**, the pixel editor (its own section
below). atlas writes the path, name and
size through `appdata` and pixie reads them, because the two are
separate screens with separate lifetimes and pixie has to come up the
same whether atlas is still running, has quit, or was never open. Both
Edit and Save DEFER to the next `frame()` — they run inside surfer's
touch dispatch, and presenting another app or opening a dialog from
there disturbs the tree the dispatch is walking. The launcher's rule.

**SIZE IS A CEILING, NOT A TARGET.** A 16x16 icon asked for at 48 used to
come back as a 48x48 upscale, because `fit` scales to the square it is
given — so every sprite in the grid looked the same size and pixel art
arrived blurred. Anything that already fits now arrives at its own size
and only the oversized are scaled, and **the server SAYS which it did**.
That flag is reported rather than inferred for a reason: `trim` drops
transparent padding first, so tileGoo is 64x100 in the index and 64x74 of
ink, and a client comparing those numbers marks an untouched sprite as
scaled and tells you it did not fit. A scaled one gets a `+` badge that
opens a light box at full size; the caption says `trimmed to 64x74 of
ink` or `bigger than the screen`, whichever is true.

**...AND BOTH OF THOSE ARE DISPLAY DECISIONS, WHICH IS NOT WHAT SAVE
AND EDIT ARE DOING.** The trim and the 48 px tile were decided for a
GRID — so padded sheet art does not read as smaller than its neighbour,
and so a screenful bakes at its final size — and the two callers that
write a FILE inherited the grid's numbers wholesale. Reported from the
bench in one sentence: search 5THAN, the lightbox says 50x50, save it,
open it in pixie, and **the canvas says 48x48**.

Two faults with one shape, and neither said a word:

- **`size` was `TILE`**, the grid's own 48. A ceiling is not a target
  everywhere else on this service; here it was somebody's app folder
  getting a resampled 48x48 of a 50x50 sprite that never needed
  touching. Save asks for the sprite's own size now, bounded by
  `SRC_MAX` (256, `assets.MAX_SIZE`), and says the size it is writing.
- **`trim` was on**, so the file lost its padding too. That padding is
  frequently the only thing holding a SET in register — four rotations
  of an isometric prop, tiles that abut — and Kenney records the offset
  nowhere else, which is the whole reason `anim.py` has to recompute
  registration at bake time. A consumer cannot put it back.

So `/api/assets/pngs` and `/api/assets/png` take **`trim`** (default
true), and the callers split on what they are making: the grid and the
inspector ask for a PICTURE and keep the trim, while atlas's Save and
pixie's `fetch` ask for a FILE and turn it off. **`/health` reports the
flags it understands**, and that field is not ceremony: pydantic drops
a body field it has never heard of, so a pixie asking `trim: false` of
a server built before the flag existed is handed a trimmed sprite with
a 200 — indistinguishable from a client that never sent it, and
reported exactly that way once ("I click edit and it opens as
84x100"), against a client that was already correct. **Both halves of
this ship together or the client half does nothing**, silently. It is
the still path only — an animation's frames are trimmed and then RE-REGISTERED on a
common canvas, so the registered canvas IS the alignment and there is
no untrimmed strip to ask for. **The crop did not go away; it moved to
where it can be seen** — pixie's Canvas tab has a `trim to ink` button,
which is the same operation as a thing you chose, with the new size
printed and the option of not doing it.

**LOADING WAS 95% WAITING, and it is measured.** 28 sprites on a cold
cache took 5.12 s, of which 4.89 s was sequential fetches from
raw.githubusercontent at 174 ms each; decode and downscale were 0.24 s
and base64 was unmeasurable. So the answer was never a faster decoder or
a smaller payload — it was not waiting one at a time. A 12-way thread
pool takes it to **0.32 s cold, 16x**, and the warm cache is 36x on top.
Threads rather than async because the work is urllib blocking on a
socket, which releases the GIL. Answers come back in the order ASKED,
not the order the CDN finished: `as_completed` shuffles, and a screenful
arriving shuffled looks like it loaded wrong.

Four things it had to get right:

- **The pictures arrive in ONE request.** A screenful of round trips over
  a hotspot fills in over ten seconds; `/api/assets/pngs` takes the paths
  and returns the lot base64'd in one body. A third more bytes for one
  wait instead of twenty, and net.py has no multipart parser.
- **Already downscaled, server-side**, to the tile size — the
  compositor's rule is bake at final size, and a sprite scaled at runtime
  costs a transformed blit for ever.
- **An Image is not freed when Python drops it.** Only `destroy()` frees
  the pixels, so `clear_results()` destroys before it forgets or every
  search leaks a screenful (24 tiles at 48px is ~220 KB). **SPRITES
  FIRST, THEN IMAGES**: a sprite is an image plus a rectangle, so one
  left in the tree after its image is destroyed draws from freed memory
  — and MicroPython exits with status 0 and no traceback anywhere. The
  ordering was always wrong; it only showed once a test drew a frame
  between two searches.
- **Saving MERGES into `assets.py`**, and keeps the `# ASSETS` manifest
  comments. That file is what a Tulip app already reads (`import assets;
  surfer.image(assets.SHIP_A)`), and replacing it instead is exactly the
  bug that deleted art out from under friend's generated apps.

**The index is the allowlist**, server-side: a path not in it is a 404
before a byte is fetched. Without that, `path` is a URL fragment somebody
else chooses. `make test-atlas` starts the service on a port and drives
the app against it — a real search, a real fetch, a real save — because
the thing worth proving is that the bytes the server bakes are bytes
`surfer.image()` accepts.

### atlas is TWO libraries, and the `2d/3d` toggle in the search row picks

**4,812 Kenney 3D models beside the 48,192 sprites**, and BOTH are the
FULL library now: **shorepine/kenney** is the whole kenney.nl dump in a
repo of its own, built by that repo's `tools/build_tree.py` and served
at a PINNED COMMIT (`assets.KENNEY_REF`). It replaced the culled copy
vendored inside surfer — 39,713 sprites under a 20 KB ceiling, no 3D —
and the path scheme is identical for every file that copy had, which is
what carried all the ids (path hashes) and 38k vision labels across
unchanged. The library reaches a Tulip ONLY through atlas and friend;
tulip2's own build-time bakes (cards, icons, pipes) read
`assets/kenney-picks/`, ~900 files vendored small so CI needs no
network and no 300 MB clone. `tools/gen_kenney3d_index.py` indexes a
LOCAL checkout (`build/kenney-repo`); `kind=3d` on
`/api/assets/search`, `/api/assets/glb` and the batch `/glbs` serve it.
Four decisions, each load-bearing:

- **A MODEL IS ONE SELF-CONTAINED FILE.** The kits reference external
  textures (a UnityGLTF habit), and two models from two kits saved into
  one app folder would fight over one `colormap.png` name — the loser
  silently wearing the winner's palette. So the server strips each
  model to what `surfer.mesh()` reads (`tools/glbtools.py`, shared with
  gen_lowpoly — half the bytes) and EMBEDS every texture the model's
  OWN image URIs name, as bufferViews mesh.c decodes natively. Reading
  the URIs off the model is what admits all three styles the kits use:
  none (the vertex-coloured Nature Kit), one shared colormap (most),
  per-model textures (Retro Urban, Blocky Characters) — all three
  verified rendering coloured. `surfer.mesh(bytes)` takes no second
  argument; `art.mesh("coin.glb")` is the app-side line.
  **atlas loads its models TEXTURED** (`surfer.mesh(data, None, True)`,
  tiles and inspector both; `art.mesh(name, textured=True)` for an
  app): surfer's default flat load samples the texture ONCE per face at
  the UV centroid — exact for Kenney's palette kits, and exactly wrong
  for painted models, whose eyes and lettering are texels inside
  a face and shipped rendering as faceless clay (reported from the
  bench against a web viewer of the same files). The flag keeps the
  texture resident and samples per pixel; a Kenney model looks the
  same either way, so atlas does not have to know which library a
  model came from. The same report's "brighter over there" was
  surfer's lighting multiplying sRGB bytes raw — fixed in surfer with
  a gamma-lifted light factor, no tulip2 code involved; see surfer's
  CLAUDE.md.
- **THE TILES ARE RENDERED ON THE MACHINE**, because the machine has
  the rasterizer and the server does not: a full 28-cell page of models
  arrives as bytes — CHUNKED, ten a request, because a model is
  10-100 KB against a sprite's ~2 and one 28-model batch is up to a
  megabyte of base64 held and parsed in a single breath; the chain
  keeps `busy` set until the last chunk so a second search cannot tear
  the grid mid-fetch, and the tiles fill in as chunks land. Each model
  is rendered ONCE into its 48px tile at a fixed three-quarter view and
  the mesh destroyed. The BYTES stay in hand:
  Save writes them straight to the folder and the `+` inspector spins
  the model live off the same copy — no second fetch anywhere, which is
  the opposite of the 2D flow and right because here the grid already
  holds the exact file.
- **The 2D-only filters HIDE with the mode** (colour chips, size
  sliders, anim — statements about pixels), Edit goes dead (pixie edits
  pixels; a model has none to hand it), and a cell prints `252 tris`
  and the kit where a sprite prints `18x18` and its id. The save name
  is the model's own STEM (`coin.glb`), not an id: this library is 75
  descriptive names, not thirty-one files called tile_0106.
- **friend gets the same door**: `3d` is a CLAIMED query word
  (`_KIND_WORDS`, the `animated` bargain), so `search_assets("3d
  coin")` searches models; a manifest line is the model's full path
  with NO size (`3d/platformer/coin.glb`), baked by `fetch_model` into
  the app folder; `_art` scans code for `.glb` strings the way it scans
  `.png`; and the client's `_art_name_ok` and `art_files` both speak
  `.glb`, so the bytes are written and an update sees what the folder
  holds. The GUIDANCE carries the render recipe — render small in
  `frame()`, one flush, damage, sprite scale, and **into an ARGB target
  cleared TRANSPARENT through the memoryview**: `fill` writes full
  alpha even on ARGB, so the lowpoly demo's opaque-RGB565-plus-
  background-fill form puts the model in a solid square the moment the
  sprite sits over a scene (reported as a "red mask" around friend's
  rotating pizza — the fill was only ever invisible where it matched
  the app's background). It also says 3D is only for requests that ASK
  for it.

**Every model has a five-character id from the sprites' own well**
(assetid, probed against all 48,192 sprite ids: one namespace, so an id
is unambiguous whichever library it names; ids resolve in the model
search, in a manifest line, and in friend's text search without a `3d`
term, and atlas prints them in the cell's green slot). Every row also
carries its COLLECTION, which is a search term; `kenney` (the 49 kits)
is the only one. A new one goes in the kenney repo, so nothing here
serves art this repo may not publish.

`art.mesh(name)` in python/art.py loads and caches by the images' own
rules — resolved path, sig-checked, superseded handles never destroyed,
`forget()` the way back. `make test-asset-api` covers the index, the
routes, the allowlist and the manifest line.

## An animated sprite is ONE PNG

`python/anim.py` is the format, and the whole of it is: **the frames laid
out left to right on one common canvas, in an ordinary PNG, with the
numbers in a standard `tEXt` chunk.**

```
playerRed_walk.png     240x36, five 48x36 frames
  tEXt  Animation  action=walk anchor=bottom fps=10 frames=5 loop=1
```

**It is still a PNG, and that is the design rather than a detail.** Every
tool opens it, an asset store serves it as an image, you SEE the frames
in a row in any previewer, and `surfer.image()` decodes it with no new
codec anywhere — stb_image ignores chunks it does not know.
`surfer.filmstrip(img, fw, fh, x, y)` then takes that shape exactly, so
playing one costs no conversion at either end. `tEXt` rather than a
private chunk because it is standard and preserved by most tools, which
is what matters when a stranger's asset comes back from a store.

**The alignment is BAKED IN, and that is what makes the rest easy.**
Frames are trimmed to their ink by whoever drew them, so they are
different sizes — of Kenney's 177 animations only 116 have uniform
frames, and `playerRed_walk` runs 39x48, 39x45, 39x45, 49x42, 64x38 —
and *nothing anywhere records how they line up*: not the file names, and
not Kenney's own spritesheet XML, which carries sheet rects and no trim
offset. So registration is a DECISION, made once at bake time by placing
each frame in the shared cell. After that the strip is correct for
anyone who opens it and no consumer needs an offset table. It costs a
median 1.00x and a mean 1.09x of the trimmed pixels; effects are the
exception (2.67x on `sonicExplosion`).

Which anchor is a real choice the data cannot make, so `anchor_for()`
guesses from what the thing IS — a character walks, so its feet stay
planted; an explosion expands from its origin, so it grows about the
middle. An editor overrides it.

**The frame size is DERIVED, never stored.** A declared frame width that
disagreed with the image's own pixels would draw garbage with no way for
a consumer to tell which of the two was right, so `info()` computes it
from the width and the frame count and the file carries only the count.

**anim.py is arithmetic and bytes, and composites nothing.** Its two
callers have completely different pixel machinery — the device composes
with `surfer.image_new`/`blit` and encodes with `surfer.write_png`, the
server uses `tools/pnglite.py` — so the shared thing is the LAYOUT and
each side blits for itself. It needs no compression either way, which is
why it runs on the device at all: `tEXt` is uncompressed and MicroPython
here has `binascii.crc32` and no zlib. `server/assets.py` imports it out
of `python/` the same way it already imports `tools/pnglite.py`.

### Which Kenney files are frames of one thing

`tools/gen_kenney_index.py` decides, and writes both halves so they
cannot drift: a fourth `anim` column in `server/kenney_index.tsv` (a
frame COUNT on the first frame, `^` on every following one) and
`server/kenney_anim.tsv`, the frame list per animation.

**The number in the filename is not the signal.** 63.9% of the library
sits in a numbered group and almost none are animations: the biggest is
1,036 map tiles, and the commonest shape by far is an isometric prop in
its FOUR ROTATIONS — 997 such groups. The signal is an ACTION WORD in
the stem, matched as a whole token. That finds **177 animations over 628
files**, and measured against contact sheets of random groups it is 13
of 14 correct, with one real miss out of 137 non-matching groups inside
packs that do contain animation.

Two things that do NOT work, so nobody re-tries them:

- **Substring matching.** The first pass found `walk` in sideWALK, `run`
  in tRUNk and `die` in meDIEval, and all three arrived as animations.
  Tokenise on separators and camelCase humps. `die` is out of the
  vocabulary entirely for a second reason — it is a homonym, and
  Boardgame Pack's `dieRed_border` is six faces of a DICE.
- **Clustering by pixel similarity**, which is backwards from the
  intuition: frames of a walk cycle are deliberately different pictures
  (mean difference 16.2) while four rotations of a tile are nearly
  identical (12.3). Similarity finds near-duplicates, which is the
  opposite question.

### ...and a search returns the animation, not the frames

`find()` drops `^` rows outright, so a five-frame walk cycle is ONE hit
carrying `frames: 5` rather than five hits of the same character
cluttering a page. Measured: `walk` went from 207 files to 108 hits.

`/api/assets/pngs` takes `anim: true` and bakes the group into a strip,
which atlas sets and friend does not — the two callers want different
things from the same path, and a leader is a perfectly good still for
whoever wants one, so neither breaks. The strip is **scaled as a whole,
never per frame**: fitting each frame to the size ceiling independently
would scale them by different factors and destroy the alignment that was
just computed, whereas downscaling the finished strip keeps every frame
boundary on an exact multiple of the cell.

atlas draws a result with `frames > 1` as a `surfer.filmstrip` at
`ANIM_FPS`, so the grid shows a walk cycle walking.

`pixie` is the pixel editor: a narrow left column under TABS — Edit
FIRST AND DEFAULT, then Animation, then Canvas, then Hitboxes — and the
zoomable grid,
most of the screen, on the right, with the zoom's +/- FLOATING on its
bottom-right corner (where a thumb already is; a contact starting on
them is excluded from the box's gesture ownership, or a tap on + would
also paint). The top bar is file operations only — New, Files, Save,
Save as, Revert; New opens a blank 32x32 behind an unsaved-changes
confirmation (cancel / discard / save + new) when there is work to
lose, and straight through when there is not.

**REVERT IS RED, IT IS LAST, AND IT ASKS.** It is the only control in
that bar that can only LOSE work — everything since the last save, not
a stroke and not a turn but the document — and nothing on this machine
undoes it afterwards, so the question in front of it (`Are you sure?
This will revert to your last save.`, over cancel and a red revert) is
the whole feature rather than politeness. Three things follow. It is
DRAWN, like the plate's `Undo Rotate`, because surfer's button bakes
its style and has no colour — and a drawn button is a GROUP with the
handler on the group, never a rect with a label stacked over it. Its
YES is red as well, the same red as the button that opened it: a
confirm whose yes looks like its no is a confirm nobody reads. And a
picture with NO FILE — a blank, or one atlas handed over — is TOLD
rather than asked, because a dialog whose yes can do nothing is worse
than the sentence saying why. The implementation is `open_file(path)`
and nothing else, which is the point: reverting IS opening it again,
so the frame count, the hitboxes and the Animation chunk all come back
off the file rather than being unwound from memory. The
**Animation** tab is the reference view (the WHOLE picture, at its own
size where it fits the pane and scaled DOWN where it does not, because
a pane that clips lies about how much picture there is: the bird
sheet's 1:1 crop landed exactly on cell boundaries and ten frames read
as eight), the Play and Cels buttons — they act on the animation, so
they live on its page rather than in the top bar among the file
operations — plus the cel strip, one FIXED row that sized the column:
`< [cel][cel] > [new copy][delete]`, every control keeping its place
whatever the count. The fitted copy is made once per document
(`image_scale`, the compositor's own transform), never per redraw, and
the Play preview wears the same fit in the same place so pressing Play
does not jump the picture.

The **Canvas** tab is the document's SHAPE, and its two halves have
different scopes on purpose. Width and height (typed, Enter or
`resize` commits — refused outside 1..512, and the fields re-read the
truth on every document change) apply to EVERY frame, because a strip
whose cels disagree about their size is not a strip; resize is TWO
buttons — `resize` keeps the picture CENTRED, cropping evenly when the
box shrinks and padding transparent ground all round when it grows, by
row slices over the overlap; `scale + resize` stretches the pixels to
the new box, nearest-neighbour (whole pixels, no blur — pixel art's
own resample), per cel so the strip's alignment holds. **`trim to ink`
is the third one in that column**, and it is where the asset service's
trim went when the editor stopped inheriting it (atlas's section, above):
the crop is a decision about somebody's document, so it belongs where it
can be seen, refused and read off the fields afterwards rather than
happening silently in a bake on the way here. The box is the UNION over
every cel — trimming each to its own ink is exactly the registration
loss the whole change is about, and a strip's cels must agree about
their size anyway. A row of all-zero bytes is rejected wholesale
before the per-pixel alpha walk — in padded sheet art most rows are,
and that test is one C call.

**THE HITBOXES FOLLOW THE PIXELS through all three**, and each moves
them differently because each moves the picture differently: `resize`
shifts by the ground it centred the drawing in, `scale + resize`
stretches by the same factor the pixels did (never below a side of 1 —
hb_change's rule, or a box scaled down far enough vanishes), and
`trim` shifts by the padding it took off. A box is in the CEL's own
coordinates, so an operation that moves the drawing and leaves the
boxes standing is a box that has stopped naming anything — and it is
wrong by a knowable amount every time, not occasionally. Rotate and
mirror are the exception and leave them alone, deliberately: those act
on ONE cel and the boxes belong to the FILE, so there is no answer
that would be right for the other cels. Rotate and mirror act on THE FRAME YOU ARE ON — what an
animation wants: one cel of a walk cycle turned, not the lot — and are
therefore IN PLACE, about the cel's centre, since a per-frame rotate
cannot swap a cel's dimensions out from under its neighbours: corners
crop, new ground is transparent. Each op remaps into a fresh strip
built fully before the old one goes (dup_frame's order), the other
cels riding over verbatim by rows.

A SINGLE frame has no strip to agree with, so its quarter turn is
the exact TRANSPOSE — a 128x64 becomes a 64x128 with every pixel kept,
and the fields follow. An animation's cels must share one size, so
there the turn stays in place and the overhang crops; reshaping the
whole strip is what the width and height fields are for.
Quarter turns are exact; **the DESTRUCTIVE group (45, -45, and a typed
angle) is nearest-neighbour and says so in its name**. No blur — whole
pixels move to their closest bin — but the rotated lattice sits at
root-2 pitch against the grid, so pixels drop and double, hand-placed
stairs become machine-placed jags, and two 45s do NOT make a clean 90
(measured: 12 ink pixels -> 10 across a double turn). A one-shot
effect you clean up by hand, offered as exactly that.

**ANY ANGLE IS A FIELD IN THAT ROW** — `-180..180`, floats included,
Enter or `turn` commits — and it is in the DESTRUCTIVE row rather than
beside the quarter turns because that is what an arbitrary angle is.
Three decisions:

- **A right angle typed is the BUTTON's answer, not a worse one.**
  `cv_rot` normalises to `[0, 360)` before it chooses a path, so `90`
  and `-90` from the field reach the exact transpose, and `-45` and
  `315` are one turn. A field offering a lossy 90 next to a button
  offering a lossless one is two answers of different quality for the
  same number.
- **The RANGE is the typed one, not the normalised one**, and out of
  range is REFUSED rather than wrapped: somebody thinks in "a bit
  anticlockwise" as readily as clockwise, `350` typed for `-10` is a
  fair mistake, and a field that silently reinterprets what you typed
  is worse than one that says what it takes.
- **Enter commits the field you are IN.** It always meant `resize`,
  which from the rotate row would reshape the document — a long way
  from what was asked, and not something undo keeps.

**AND A DESTRUCTIVE TURN CARRIES ITS OWN WAY BACK, ON THE PLATE.** The
status plate now takes an `X` and a red `Undo Rotate` (`say(...,
revert=fn)`), and the rotate is its one caller. It is named for what it
undoes rather than "Revert", because the top bar has a `Revert` and that
one means the whole FILE — two red buttons on one screen may not share a
word. Four things it had to get right:

- **THE STROKE STACK CANNOT SERVE HERE.** `_cel_map` rebuilds the strip
  through `_replace_art`, which CLEARS the undo stack — correctly, since
  a snapshot of a cel means nothing once the document is reshaped — so
  by the time the message is on screen there is nothing to pop. The
  plate carries the op's own `_snap_cel`, one CEL rather than the strip,
  because the turn is in place and nothing outside it moved.
- **AN OFFER MAY NOT TIME OUT.** Every other message on that plate hides
  itself after `NOTE_MS`; an offer that expires while you are still
  looking at what it did is not an offer. It holds until the X or the
  Revert answers it.
- **AN OFFER BELONGS TO ITS DOCUMENT.** It is stamped with a `doc_gen`
  and `adopt` withdraws it, because 9x9 is 9x9: the cel-size check that
  guards undo cannot tell one picture from another of the same shape,
  and the failure would be one drawing's pixels pasted into another's.
- **The buttons are DRAWN, and are a GROUP with the handler on the
  group.** surfer's own button bakes its style, so it has no red; and a
  handler on the rect with the word stacked over it leaves the word
  dead and looks identical in a screenshot — the settings-font-list bug,
  which is the easiest mistake in this repo to make twice. The plate
  went 34 px to 48 to hold them at 42 (6.3 mm, the editor dialog's row),
  since a plate that changed height with its contents would have to be
  two plates: a rect cannot be resized.

`_restore_cel` is shared by the plate's Revert and by `undo`, because
two restores agree exactly until somebody fixes a bug in one of them.
`note_acts` reports whether the buttons are up, `hidden` being
write-only on a node — `taskbar.layout()`'s answer again. On this tab the
keyboard feeds the focused field, not the zoom keys — a `4` that
zoomed the grid while you typed a width would be the tracker's
column-overloading bug without the tracker's excuse.

The **Edit** tab is piskel's toolbar, tulip's parts: pen, mirror pen,
bucket, eraser, line, rectangle, ellipse, hand, dropper, lighten; pen
sizes 1..4, drawn as SQUARES OF INK rather than numerals — a brush is
a picture of itself, and the squares wear the selected colour so they
double as a swatch; a permanent colour picker (not a popup — the page
has the room; everything beside and below it is placed from what the
picker MEASURED, because the first cut eyeballed it and the buttons
landed on the picker's face) and an ink pair with swap, where `no ink`
makes the primary transparent so the shape tools can erase too. On that tab a one-finger
drag IS the tool (`hand` gives it back to panning; a two-finger pinch
still zooms either way — a second finger cancels the stroke rather
than drawing with it). Three things structural:

- **Drawing is per-pixel through the art's BUFFER, and that is forced,
  not chosen**: `blit` composites, so it cannot write "transparent
  here", and `fill` carries no alpha — bytes are the only honest way
  to put one pixel down or take one away. ARGB8888 is little-endian
  BGRA, PROBED rather than assumed.
- **Every write lands in `flat` in the same breath** — art and view in
  one call, the checker re-derived with flatten()'s own arithmetic —
  so the grid, the pane and the strip's thumbnails follow a stroke
  live. The once-per-frame `_edited()` does the flush, the nat rescale
  and the sprite damage, however many pixels the stroke touched.
- **Shapes RUBBER-BAND, and the preview lives in FLAT** — the one
  buffer both zoom paths read, so the band follows the finger at any
  cell size (the first cut previewed on the baked canvas only, and at
  low zoom the band simply did not appear). The bytes it covers are
  saved and restored IN REVERSE, because a shape's point walk crosses
  itself and the first save of a pixel is the true one; the art is
  never touched until release commits. The tool buttons are DRAWN
  buttons because a tool has a SELECTED state and surfer's button has
  not.
- **The tool pictures are PISKEL'S OWN icons** — vendored under
  `assets/piskel` (Apache-2.0, 46x46, white strokes drawn for a dark
  toolbar, which this is), baked by `tools/gen_pixie_icons.py` into
  one atlas keyed by pixie's tool names so the app never spells a
  piskel path. All fifteen are baked — the five tools pixie has not
  grown yet included, because the atlas is the cheap place to be
  early — and a build that never ran the generator gets text labels,
  the task bar's fallback rule.

SELECT is there: a rectangle drag drawn as a marching-ants band —
alternating black and white, because a band in the ink's colour
disappears on art of that colour — sharing the shape preview's
save-and-restore, standing until a new stroke, a tool change or a cel
change retires it. CUT / COPY / PASTE ride it: a paste is AIMED by
selecting its destination first (its top-left is where the clip
lands), transparent clip pixels leave the ground alone so a cut sprite
lands on a new background whole, cut and paste are undo steps like any
stroke, and the clipboard survives cel and document changes — which is
how art moves between frames. x / c / v at the keyboard (plain c only:
ctrl-c is the machine's interrupt). THE LASSO is select's freehand
twin: the traced loop closes into a MASK (even-odd scanline fill
through cel centres, with the drawn path itself OR'd in — the outline
you traced is part of what you selected), the band is the path itself
marching on the overlay, cut clears only masked pixels, and copy bakes
the mask into the clip AS TRANSPARENCY so paste needs no mask of its
own — it already skips a == 0. Not there yet, deliberately: piskel's
shape-select, dither and colour-swap bucket. UNDO is there: a step is a STROKE — down to up,
the bucket and the shapes included — keeping the CEL as it was when
the stroke began (every Edit tool acts inside one cel), pushed on
release and only when the stroke changed a pixel; twelve deep;
restored through the same reflatten path dup uses, standing on the cel
being restored. The stack clears when the document changes SHAPE — a
snapshot of cel 3 means nothing after a delete renumbers the cels. A
palette button, and z / ctrl-z. `make test-pixie` draws with every tool
through `gestures()` (drawing is POLLED — the pinch's rule, so a test
hands it the contact list) and reads the ART's bytes back. Two fingers pinch it, one finger pans it, and it
opens either from atlas's Edit button or from a `Files ...` of its own,
the editor's dialog listing pictures instead of text.

**The zoom runs 1 px a cell to 48**, which is native resolution at one
end (the floor there is any point in having) and 7.2 mm on the panel at
the other — a cell you can put a finger on, past Apple's 6.9 mm. That is
a range of 50x, and the thing worth knowing is that **no single
primitive covers it**, so there are two draw paths and a threshold:

- **Under `BAKE_CELL` (10) it is ONE SCALED SPRITE** of the picture, with
  `set_src` for the visible window and `scale` for the enlarging. It
  costs the app nothing per frame — the compositor's own transform, the
  PPA's SRM block on the device — so a pinch down there is real-time
  however big the picture is. There are no grid LINES and there is no
  room for any: a 1 px rule inside a 4 px cell is a quarter of it.
- **At or above it the grid is BAKED, one `img.fill()` per pixel**, into
  a box-sized image, each cell a pixel short of its pitch so the paper
  shows through as the grid. Exact rectangles rather than whatever the
  hal's scaler does with a fractional factor, the lines for free, and it
  is the shape EDITING wants — setting one pixel is one `fill` into the
  same canvas.

**The split works because the work is inversely proportional to the
SQUARE of the cell**, so the per-pixel path only ever runs where there
are few pixels to run over. Measured on the desktop over the 512x502
box: cell 1 is 257,024 cells and 24 ms, cell 10 is 2,550 and 0.25 ms,
cell 48 is 121 and 0.02 ms. The device is tens of times slower, which is
what puts the threshold at 10 rather than 4 — ~2,500 fills is a bake it
can afford on the frame a finger moves and 17,000 is not.

**And the obvious speed-up for the bake is SLOWER.** An Image carries
the buffer protocol, so the tempting trick is to build one zoomed row as
bytes and slice-assign it into `cell` destination rows — far fewer
Python operations. Measured over the same picture: **2.43 ms against
0.70**. `img.fill()` is one C call that already knows how to write a
rectangle, and building the row in Python costs more than the call it
saves.

Four more things, each of which was wrong first:

- **A gesture handler takes the CONTACT LIST, it does not call
  `touches()`.** That is the only way any of it is testable:
  `surfer.touches()` asks the HAL what is on the glass and
  `surfer._touch` injects into the DISPATCH, so a test pushing two
  synthetic fingers finds `touches()` still reporting the mouse. Same
  shape as `ui.dirs_from_held()` and for the same reason.
- **A PINCH CANNOT HAPPEN ON THE DESKTOP, and this is surfer's decision
  rather than a gap.** Its SDL hal feeds `touches()` from
  `SDL_TOUCH_DEVICE_DIRECT` devices only: a mac trackpad is
  INDIRECT_ABSOLUTE, and taking it would inject a contact into whatever
  is on screen every time a palm rested on it — so there a trackpad is a
  mouse and a wheel, nothing else. Two fingers therefore report ONE
  contact (the held mouse, as contact 0), which is a pan and never a
  zoom. **The pinch itself can only ever be confirmed on the panel.**
- **So the WHEEL is the laptop's pinch**, and it is the same gesture
  with the same hand: what SDL sends for two fingers on a trackpad is a
  wheel. `surfer.wheel()` drains the ones no scrollview took — a surfer
  addition made for this, see its CLAUDE.md — so a notch over the box is
  a cell of zoom about the pointer, and the Files dialog's own list still
  scrolls under the identical gesture without pixie seeing any of it.
  `+`/`-`, the two bar buttons and `0`/`m` are still there and
  `make test-pixie` drives all of them through the real dispatch,
  because on a desktop they are the whole input surface.
- **A picture that FITS has nowhere to pan, and the first gesture anyone
  makes is a drag.** It opens fitting the box, `clamp()` correctly pins
  it centred, and the drag does exactly nothing — which is
  indistinguishable from an app that is broken, and was reported as
  one. The hint line under the native pane says which of the two states
  the box is in, and names the keys.
- **The grid line has to be MID.** It was a dark slate, which reads
  perfectly against Kenney's cyan and vanishes completely inside a ship's
  navy cockpit — a solid dark block with no grid in it, on exactly the
  art the grid exists to separate. No colour contrasts with everything;
  a middling one is the only kind that contrasts with BOTH ends.
- **The transparency checks ZOOM WITH THE PICTURE**, because they are
  baked into it rather than laid under it — so the usual 8 px check is
  384 px across at the biggest cell, a whole screenful inside one check,
  and transparency stops reading as transparency. Two source pixels is
  what still reads at the top of the zoom; a picture over 65,536 pixels
  takes the coarse check instead, since it costs `w*h/4` fills at load
  and is one you look at zoomed out anyway.
- **The panes are IMAGES, not nodes.** The native view carries a
  rectangle saying what the grid is looking at, and a rect cannot be
  resized (rally's note), so an outline of nodes would be destroyed and
  rebuilt on every frame of a drag. Four `fill`s over one `blit`
  instead. It is CLAMPED to the picture, too: the window is bigger than
  the picture whenever the picture fits, and an unclamped box slides off
  up and to the left and leaves two stray lines in the corner of the
  pane.

**It edits an ANIMATED ASSET as N cels of one strip**, which is what the
file is (see the format above). Four things that shape the app:

- **`self.art` is the truth and `self.flat` is the view.** The art is
  ARGB8888 with the real alpha and is what `save()` encodes; flat is
  that composited over a checkerboard in RGB565, which both panes read.
  Saving the VIEW would bake the transparency checks into the file, so
  the split is not tidiness.
- **Everything works in CEL coordinates and only the read reaches into
  the strip**, at `cel * fw`. The grid pans and clamps inside one
  drawing; a viewer that let you pan off the end of a cel into its
  neighbour would be showing two drawings at once.
- **The native pane has to MASK the neighbouring cels.** Its own edges
  clip the strip only when the strip is wider than the pane, which for a
  small sprite it is not — so five cels of a walk cycle all showed at
  once in the view whose entire job is to show one. Two fills either
  side, painted AFTER the blit — which is why the trick is legal there.
- **`_copy_cel` goes through a ONE-CEL SCRATCH, and the old shortcut is
  a warning.** `blit` takes no source rect from Python and it
  COMPOSITES, so "blit the whole strip at an offset and let the
  destination edge clip it" writes every interior cel the shifted strip
  overlaps and layers ink where it lands — reported as "copy the 10th
  frame and every frame wears it", and delete had the same disease.
  An edge only clips at the EDGES. A scratch exactly one cel wide makes
  the clipping honest (the strip goes in at `-i*fw`, the scratch keeps
  one cel, that lands in the new strip touching fw pixels and no more),
  and both scratch and a new strip start TRANSPARENT, where compositing
  IS copying — measured byte-for-byte. dup and del both build the new
  strip from empty, every destination cel written exactly once.
  `make test-pixie` reads the WHOLE sequence back after dup-at-last,
  dup-mid, and delete, because the first version of the test checked
  only the copy and the cel after it and this shipped.
- **A NEW CEL IS A COPY of the one you are on**, landing next to it
  rather than at the end — which is how cel animation is drawn, and the
  only way to make an animation here at all until there is a brush.
  The strip's buttons say so now — `copy` and `delete`, which were `+`
  and `x`, and an `x` beside a picture reads as "close". And **the
  strip's window has a door a finger can open**: it always followed the
  SELECTED cel, which served the keyboard's `[` `]` and nobody else — a
  tap only reaches the buttons drawn, so on the glass the cels past the
  window simply could not be reached. `<` `>` steppers appear when
  there are more cels than fit (both together, atlas's pager rule) and
  step the selection, so the window follows for free; the ends clamp,
  a scrollbar at its stop. The task bar grew its `>>` for the identical
  reason.
  `Play` runs the whole thing over the native pane through surfer's
  filmstrip, because a row of stills cannot tell you whether a cycle
  reads.

**A FOREIGN SHEET IS SLICED BY SAYING SO, never by guessing.** Piskel
and its relatives export an animation as frames side by side in a PNG
with NO metadata anywhere — verified against a real export off World
(plop_splat's bird: IHDR, IDAT, IEND and nothing else; Piskel keeps its
fps and count in the `.piskel` project file, never in the PNG) — and
that layout is exactly anim.py's, minus the one fact the pixels cannot
supply: the count. The `Cels` button opens a modal sheet OFFERING the
counts that cut the width evenly, each button naming the cel size it
would make (`10 - 64x64`), because the valid answers are enumerable and
a choice you can see cannot be answered wrongly — atlas's "asked, not
cycled", inverted. Picking one re-slices the document where it stands;
fps is nudged on the same sheet; Save then writes the Animation chunk
and the file plays in `art.node()` everywhere. Slicing back to 1
un-tags it. The most pixie volunteers is a HINT when a still's width is
an exact multiple of its height — a 4:1 landscape drawing and a
four-frame walk are the same pixels, and only a person knows which.
The scrim and panel are SIBLINGS (midicontrol's shape: a hit walks up
ancestors only, so a tap on the panel that misses a button dies there
instead of closing the sheet), every button ASKS and `frame()` acts,
and while the sheet is up the poll-driven inputs — `gestures()` and the
wheel, which no scrim can stop — are drained, ui.pick's bargain.

**Save As is a name and a folder, and only the name is new UI.** The
field is a `surfer.textinput` fed from `frame()` while the panel is up
(a textinput has no keyboard of its own — midicontrol's bargain, one
field wide; Enter saves, Esc cancels), prefilled with the current name
because Save As usually means "this, but called something else". The
folder goes through `ui.pick` with `dirs=True` — atlas's Save dialog,
which is what that mode of the one picker exists for — so the panel
never grows a file browser of its own. A name that exists ARMS instead
of replacing or refusing (the settings reboot button's two-tap shape:
"x.png exists - save again to replace it", disarmed by any edit), a
name with a path in it is refused (friend's `_art_name_ok` rule — the
folder is chosen above), and `.png` is supplied when left off. It
shares the Cels sheet's modal slot and gating, one panel at a time.

**And the same job from CODE is `art.image_anim(name, fw, fh, fps)`**,
for an app that ships a bare sheet rather than a person looking at one:
a playing `surfer.filmstrip` sliced by the caller. `fh` defaults to the
image's height (one row); given both it plays a GRID sheet — Piskel's
columns x rows export — because surfer's filmstrip walks a grid
row-major on its own, which is more than the Animation chunk can even
say.

**`self.cel`, and NEVER `self.frame`.** `frame` is one of ui.App's six
reserved names — it is the per-frame hook — and shadowing it makes the
host call an integer sixty times a second. It shipped that way for about
a minute and the test suite caught it as `TypeError: 'int' object isn't
callable`, which is precisely the failure the reserved-names rule exists
to prevent.

`make test-pixie` reads the box's own canvas AND the framebuffer back
and asks which source pixel landed in which cell, because that is the
one thing the app is for and it fails in a way that still looks
plausible — an off-by-one in the pan arithmetic draws a perfectly
convincing grid of the wrong pixels. It also holds the pinch invariant
(the pixel under the fingers stays under them), which when it is wrong
does not look broken, it looks *slippery*.

`tracker` is a four-channel pattern tracker and it is **all textgrid** —
one grid node and a backing rect, no widget anywhere. A tracker's screen
IS a grid of text, which is why the format won, and the taps it takes
(a cell to move the cursor, a word along the bottom row to press it) are
arithmetic on the cell size rather than nodes: surfer cannot hit-test a
textgrid per cell and does not need to.

**The layout is computed from `surfer.font(ui.FONT_MONO).cell_w/cell_h`,
never written down**, because the house mono face is a PREFERENCE.
mono16 gives 102x24 — 19 pattern rows — and mono24 gives 73x16, or 11,
with the four columns narrowing to suit. A hardcoded column table would
have been wrong on the glass the first time somebody changed the font.

Playback is in AMY's C sequencer, which is not an optimisation but the
only shape obeying the rule above: a backgrounded app's `frame()` never
runs, so notes scheduled from Python would stop the moment you went to
the REPL. `frame()` only moves the playhead. Two consequences:

- **A slot per event, out of the machine's 1024.** It asks for 256 —
  `CHANNELS * ROWS`, every cell in the pattern, so nothing you can type
  can be dropped — down a ladder (256, 192, 128, 96, 64) when something
  got there first. It used to ask for 128 and fill HALF the grid, because
  the machine had 256 tags in total and gamma9001 alone wants 128;
  measured with both up now: tracker 0..255, gamma9001 256..383, 640
  still free. The header carries `ev 79/256` at all times and the status
  line complains the instant a note is dropped, because a note you typed
  that does not sound with no explanation is the worst thing a sequencer
  can do.
- **Note-offs are not automatic** — one would double the cost of every
  note. A note sounds until the next one in that channel replaces it,
  which is what a tracker does anyway; `1` writes an explicit `===`.

**Rebuilding the pattern coalesces.** `Seq.set()` writes straight through
while the block is live, so every keystroke of an edit would send.
Muting first puts the block in record-only mode, every `set()` then only
builds its wire string, and `unmute()` writes the lot back. An edit while
playing is a wipe and a write. `frame()` coalesces, so a held key costs
one rebuild and not one per character.

**That rebuild used to be ONE message and cannot be any more** — and the
reason is amy 1.2.111 gaining an ability rather than losing one, which is
the easy thing to get backwards. The wire is now
`H<tick,period,tag><payload>`, where the payload is everything after the
schedule command and **may itself be several `Z`-terminated messages**:
one tag can fire a whole chord, or a note plus the sweep that shapes it.
Verified — `H4,0,0i1n60l0.8Zi1n64l0.8Zi1n67l0.8Z` stores as one entry and
plays all three.

What follows is that N separate ENTRIES cannot share a call, because a
second `H` in the same string is payload text rather than a command. So
`_send_raw_batch` sends a scheduling message on its own call; everything
else still batches. It fails silently otherwise — a batched wipe cancels
its first tag and leaves the rest playing — which is why the rule is code
and not a comment; see synth.py's `_schedules`.

**AND A TAG ACCUMULATES NOW, so every rewrite is a cancel first.** amy
1.2.166 (shorepine/amy#1156) stopped treating a tag as a slot: a second
send to the same tag ADDS an event beside the first, and
`ticks="0,0,tag"` is the only way to take a tag back. Every slot `Seq`
hands out is one an app rewrites in place -- a tracker cell retyped, a
step re-lit, a sample changed -- so `_write` and `oneshot` send the
slot's cached clear on its own call before the new event, or the old
one keeps playing under it. Two calls per set, ~12 us each on the P4X;
`make test-synth` asserts the pair. A one-shot that has fired releases
its own slot, so a ring of them (Ticks) clears nothing.

**Nothing exploits the payload yet.** `Seq` still puts one message in one
slot, so a tracker row hitting four channels on one tick spends four tags
on what could be one — against a budget that is a real constraint here
(tracker asks for `CHANNELS * ROWS`). A `set_many()` is the obvious next
move and is a design change, not part of the rename.

What that costs is **one millisecond**, and the number this repo used to
carry for it was wrong by an order of magnitude. Re-measured on the P4X
(three runs inside 0.5%, `Seq`'s own cached clears, the whole loop in one
timed statement, an identical no-op loop subtracted):

| | |
|---|---|
| 114 no-op calls — the control | 566 us (5.0 us/call) |
| 114 individual `send_raw()` | **1911 us** |
| 1 batched `send_raw()`, same 114 | **947 us** |
| `send_raw` itself | **11.8 us/call** |
| what batching is worth | **2.0x** |

So 1.9 ms, not the 55.7 ms this file claimed; 12 us a call, not 489; 2x,
not 18x. The old figure (`babb36f`) predates `c_amy.message()` and predates
`Seq` caching its strings, and was taken with a loop that built every
message via the PYTHON `amy.message()` inside the timed section — ~550 us
each, so 62.7 ms for 114 on its own, MORE than the 55.7 ms the slow arm
was supposed to have cost in total. It was timing message building.

**And 2.0x is the ceiling.** A clear is the shortest message there is, so
parse is near nothing and the fixed per-call cost is the whole gap. With
real note events (2854 chars for the same 114) parse dominates and the
ratio measured **1.0x** — batching bought nothing. It is kept because it
cannot hurt, not because anything depends on it.

Two things that poisoned earlier attempts at this, both invisible until
the numbers looked absurd: **anything amy printf's during a timed region
is milliseconds of serial charged to the measurement** (a 60-char line at
115200 is ~5 ms — periodic `vel=0` events made it print "note off does
not match note on" at the tick rate, and far-future note-ons made it
print "forgotten pool overflow"), and a benchmark typed at the prompt
measures the prompt. Put the whole loop inside one statement, carry a
no-op control, and assert the board printed nothing.

Its keyboard is Impulse Tracker's, and **a character means different
things in different columns**: `z s x d c v...` and `q 2 w 3 e...` are
the two piano rows in the NOTE field, `0-9 a-f` are the velocity's two
hex digits in the other two, and `1` is a note cut in the first and the
digit 1 in the rest. That overloading has no guard other than testing
the field first, so `make test-tracker` drives it both ways.

Songs save as a **Python literal** — `repr` out, `eval` back — the same
choice prefs.py makes and for the same reason: this machine has an
editor, so `edit("song.trk")` beats a format needing a parser.

`files` is Midnight Commander: two panels of the filesystem side by
side, a path over each, and the operations along the bottom — new
folder, rename, copy, move, delete, reload. Tap a folder to go in, tap a
file to open it in whatever app owns its extension. It is **all
textgrid**, the tracker's shape and for the tracker's reason: a listing
IS a column of text, and the only content there is is a NAME, so every
pixel a widget spends on a border is a pixel taken off it. Two nodes (a
grid and a backing rect) however many files are in the folder, which a
row of widgets could not promise.

**The emoji are the point, not the decoration.** A listing is a wall of
near-identical strings with nothing for the eye to land on; a picture per
KIND turns "which of these is the folder" into a question you answer
without reading one. They are a surfer FALLBACK FACE, so they are
characters in a cell — no image, no sprite, no node, nothing to free.

Four things that shape it, and the first is the whole drawing premise:

- **AN EMOJI OWNS TWO CELLS AND `set_cells` DOES NOT KNOW IT.** That
  advance is `set_row`'s business, deliberately — a caller using
  `set_cells` is keeping its own columns and a hidden extra step would
  desync it (surfer's textgrid.c says so in as many words), which is
  exactly what tulip's console and vt.py rely on. This app is such a
  caller: an icon, a mark, a name and a size at four computed columns.
  So `put()` counts the cells, and **it decides what is wide by reading
  `surfer.emoji()`** rather than by guessing at codepoint ranges — the
  question is which FACE answered for that codepoint, and only surfer
  knows. It also blanks the cell under the picture's right half, for
  set_row's reason: the paint loop skips a cell owned by the wide glyph
  to its left, so anything left there is invisible right up until the
  icon becomes something narrow and a stale character appears from
  nowhere. `fit()` cuts a name by CELLS too, because people put emoji in
  file names and the size column after it is at a fixed place.
- **A tap CHOOSES; a second tap OPENS.** atlas's rule, and here it is
  also the safety rail: every destructive button acts on what is
  HIGHLIGHTED, so a listing you can arm with one careless tap is one you
  can delete with two. Tapping a row in the other panel takes the focus
  and moves the highlight and does nothing else.
- **The word row's CONTENT depends on the mode.** A question puts `yes`
  and `no` (or `ok` and `cancel`) where the buttons were, because a `y/N`
  in the status line with no `y` on screen is a dialog a machine with no
  keyboard cannot get out of. ^Q is held while one is open — the
  editor's bargain with pye's prompts, and for its reason.
- **Every mutation calls `fs.sync()`.** A no-op on a laptop and a real
  flush to IndexedDB in a browser, where a folder written one frame and
  a tab closed the next simply never existed. appdata already takes this
  care with a few hundred bytes of settings.

**What opens what is hardcoded**, and that is the one piece of policy in
the file: `.py .txt .json .md` and friends go to `edit()`, `.png` goes to
`pixie`. There is no MIME anywhere on this machine and sniffing the first
bytes would open the wrong editor on a `.py` that starts with a BOM. An
extension it does not know is listed and highlighted and inert, which is
the call the editor's Files dialog already makes — pye reading a PNG as
text leaves you looking at mojibake with an unsaved-changes prompt
behind it. **pixie is handed its file through `appdata`**, not through an
argument, because that is the handshake it already has with atlas: two
screens with two lifetimes, and a file is the thing both can read in
either order. pixie is MULTI now, so the tap opens a FRESH pixie that
reads the file in its `build` — one already holding a picture keeps it,
in its own slot, and nobody's work is displaced by opening a second.

**...AND THE SAME RULE NOW BINDS `prefs`.** `prefs.path()` was a bare
relative name, so `prefs.save()` followed the working directory: at boot
that is the user drawer and it was right, and it stopped being right the
moment anything moved the cwd. Reported from a real machine as a TULIP
WORLD token that would not stick — sign in, press save, and the whole
settings file lands in `<root>/data/` because that is where the cwd
happened to be. The next boot reads `<root>/tulip_settings.py`, gets the
OLD contents, and the app cheerfully says `signed in as bwhitman`
(that line is a pref, and it had been saved too) while every request
401s. Nothing complains at any layer: `save()` catches its own errors,
and writing to the wrong directory is not an error.

It is anchored at `fs.root()` now, appdata's rule for appdata's reason —
and **anchoring it made every test that presses SAVE a hazard**, which
is the same trap arriving from the other side. `test-settings` and the
world drivers used to write a throwaway file into their scratch cwd;
the moment prefs followed the root instead, they wrote the DEFAULTS over
the real one — wifi ssid and password, fonts, colours, launcher groups
and the World token, all reset, silently, on a `make test-settings`.
Both take `TULIP_HOME` now. `world_drive` additionally keeps its own
copy of the token and puts it back, which restores the VALUE and cannot
un-write the FILE; only the sandbox can. **Anything that calls
`prefs.save()` — directly, through a save button, or through
`worldnet._remember` on a login — needs its own drawer.**

**A HEADLESS TEST NEEDS ITS OWN DRAWER, AND A SCRATCH CWD IS NOT ONE.**
`TULIP_HOME` relocates `fs.root()` on the desktop, which is the only
thing that works: **appdata is anchored at the ROOT, not the cwd**
(deliberately — `appdata.dir()`'s own docstring), so a test that
chdirs somewhere disposable and then boots an app still reads and
WRITES the user's real saved work. `make test-gamma-export` was doing
exactly that: gamma9001 autoloads its song from `data/`, so the test
got somebody's ACTUAL saved pattern instead of the starter beat it
asserts against — five failures, none of them about the code — and
autosaved over that song on the way out. It reads as a regression in
whatever you last touched, which is how it survived: the first run
after autosave landed passed, and every run since had been failing
against the file the previous run wrote. The target wipes
`build/gexport_home` and points `TULIP_HOME` at it. Every other test
that boots an app with settings wants the same treatment.

`make test-files` runs in a SCRATCH DIRECTORY, because the app deletes
things and `fs.setup()` has chdir'd into the user's real Tulip directory
— the world app's driver wrote among somebody's actual songs for a while
before that was noticed. It covers the two halves a screenshot cannot:
the column arithmetic, read back out of the FRAMEBUFFER (an off-by-one
draws a perfectly convincing listing with the first letter of every name
under a picture), and what is on the disk after a question was answered
NO.

## ssh, and a panel that is somebody else's computer

`ssh` is a terminal on another machine, and the files app's eighth button
is `connect` — put a server in one panel, press `copy`, and the file goes
over scp. **It is the same button and that is the design**: you do not
learn a second verb to put a file on a server.

`python/sshclient.py` is the transport, auth and channel layers; it is
the whole protocol and nothing else on this machine had one.
`python/sshcrypt.py` is the primitives under it, `python/servers.py` is
the profile list both apps read — its own `appdata` drawer, named for
the THING rather than either reader, because a server typed into one app
must be pickable from the other and two copies are two lists that
disagree the first time you fix a password.

**THE HANDSHAKE IS A GENERATOR, and it is the EDITOR's answer rather
than net.py's.** An app builds its UI and returns, so a `while not done:
recv()` would freeze the panel for the length of a key exchange. net.py
solves that with a hand-written state machine (`"dns"`, `"connect"`,
`"handshake"`), which is right for one request and miserable for a dozen
ordered round trips — every local variable becomes a field. pye instead
YIELDS where it wants to block, `yield from` all the way down, and the
app calls `next()` once a frame; that reads like straight-line protocol
code here. It costs the editor's rule too: **everything on that path
must be `yield from`** or the call returns a generator instead of an
answer. Measured: a full connect is 14 poll() calls, so about a quarter
of a second of frames.

**poll() STEPS UNTIL IT WOULD BLOCK, not once**, and that is throughput
rather than tidiness: one step is one PACKET, so at 60 fps a 32 KB
packet caps a transfer around 2 MB/s in theory and far less in practice.
The generator yields WITHOUT consuming when it needs more bytes, so "the
input buffer stopped shrinking" is exactly the signal that it is waiting
on the network again. Bounded at 64, because a chatty server must not be
able to hold the frame loop.

**MicroPython EXPOSES ALMOST NO CRYPTO, and that decides the cipher
suite.** mbedtls is linked on both targets that can open a socket, with
X25519, AES-CTR and ChaCha20 in it, and none of that is reachable from
Python — `cryptolib` publishes AES in ECB and CBC and that is all. So
the suite is the smallest one a current OpenSSH accepts:
`curve25519-sha256` + `aes*-ctr` + `hmac-sha2-256`, with an AEAD
deliberately not attempted (chacha20-poly1305 needs a second key
schedule and a Poly1305; aes-gcm needs GHASH). **AES-CTR is built on
ECB** — CTR *is* "encrypt the counter and xor" — because
`MICROPY_PY_CRYPTOLIB_CTR` defaults to 0 and only the `coverage` variant
turns it on; reaching it would mean two build changes on two targets for
one mode, and the ECB path works on every build today. The xor is ONE
bignum operation over the whole packet rather than a Python loop.
Verified on the P4X's own VM: 128 KB in 13 ms.

**The host key is VERIFIED — ed25519 and RSA both — and remembered.**
Skipping that check is what every "it connects!" milestone does and it
is worth being blunt about: without it the session is exactly as exposed
as no encryption at all to anyone on the path. `ssh_known.py` in the
user's directory is the trust store, prefs.py's format for prefs.py's
reason, and a changed key raises `HostKeyChanged` — its own class
because it is the one failure that must never be retried automatically.

**Ed25519 is VERIFIED but never SIGNED**, which is not laziness: a bad
verify costs a comparison, whereas signing needs a secret-dependent
scalar multiplication that MicroPython's bignums cannot do in constant
time, and a key that leaks itself through timing is worse than one that
is not offered. So publickey auth is RSA (one modexp, the same exposure
a password already has) and an ed25519 private key is refused BY NAME
rather than failing somewhere inside the handshake.

**FOUR THINGS PASSED UNDER CPYTHON AND DIED ON THE REAL VM**, which is
this repo's oldest trap and why `make test-ssh` runs under MicroPython:

- **`hashlib` has md5, sha1 and sha256 and nothing else.** There is not
  even a `MICROPY_PY_HASHLIB_SHA512` to switch on, so no build change
  can produce one — and **Ed25519 is DEFINED over SHA-512**, so an
  ed25519 host key cannot be checked without one. `sshcrypt.sha512` is
  it, with the constants GENERATED from the primes rather than typed.
- **`int` has no `bit_length`.** It is on the RSA path and in `mpint`,
  so host key verification and the exchange hash both wanted it.
  `sshcrypt.bits()` goes via `hex()` — one conversion, four bits a
  character — rather than shifting 2048 times.
- **A `bytearray` cannot have a slice deleted.** `del buf[:n]` is a
  CPython habit; every receive path here was written with it.
- **A built-in exception exposes no `__init__`**, so
  `SSHError.__init__(self, ...)` raises AttributeError — from inside
  `HostKeyChanged`, i.e. the one path that must never fail quietly.
  `super().__init__` works on both.

**THE REMOTE LISTING IS `ls`, chosen over SFTP.** SFTP is the
non-deprecated way and it is twenty packet types, a request-id table and
a second subsystem channel; this app needs four verbs — list, delete,
mkdir, rename — and each is one line of shell, while the transfer goes
over scp either way. `-L` dereferences links so a link to a directory
reads as one and the `->` that would break the split never appears, and
the name is taken with `split(None, 8)` because that is the one form
surviving both GNU's and BSD's date columns — and because a file called
`my holiday photos` must not become three files. If this ever grows
resume or a progress bar that needs a size up front, SFTP earns its keep
and `sshclient` is where it goes.

A remote refill FIRES and returns, the panel draws `...`, and `frame()`
fills the rows in — the same bargain net.py makes, for the same reason.
Folders are REFUSED by the transfer rather than flattened: scp's D/E
recursion is not implemented, and a half-copied tree reporting success is
worse than a sentence saying to go into it. A remote panel wears a
different icon and says whose machine it is, because two identical halves
of a screen are a keypress away from deleting the wrong computer's files.

**WEB CANNOT RUN ANY OF IT** and says so at the constructor rather than
failing on an import: a browser has no sockets, only `fetch`, which is
the whole reason net.py has a web branch at all.

**A MODERN TUI OVER SSH WAS `?` MARKS AND CROOKED COLUMNS**, reported
as Claude Code looking wrong, and it was two faults in the terminal's
TEXT path, neither in the protocol. The `?`s: the mono bake was ASCII +
CP437, and a current TUI is drawn from just past it — the ROUNDED box
corners (U+256D..2570, four codepoints above where CP437's box set
stops), the spinner asterisks, the em dashes and curly quotes prose
arrives in. Those are in the face now (`SURF_RANGE_TERM`, fontbake.c),
and the two DejaVu lacks (`⏺` U+23FA, `⎿` U+23BF) get CP437 lookalikes
from vt.py's `_TUI_SUBST` — substituted rather than left to the emoji
fallback DELIBERATELY, because the remote counted them one column wide
and the emoji is two. The spacing: a real emoji IS two cells here and
two columns on the remote's wcwidth, and vt.py advanced one — see the
emoji section for `_put_wide`. Both are gated per run on `max(s)`
against the lowest special character, so the editor's ASCII hot path
pays one comparison per run and nothing else.

**...AND THEN IT HAD NO SPACES BETWEEN THE WORDS**, which was the SAME
report one layer down: the glyphs were right and the line read
`Tackleyourtoughestworkwith`. Not a font problem and not a width
problem — **a missing cursor op**. `CSI n G` (CHA, go to an absolute
column) was not implemented, and a modern TUI renderer does not write
the spaces between words at all: it writes a word and JUMPS to where
the next one starts. Captured off a real session through a pty at
102x24, one second of Claude Code carries **73 CHAs against a single
cursor-forward**, so dropping them silently closes every gap on every
line.

That is the shape of this whole class of bug and the reason for the
test target: **a terminal fails in a way that still looks like text.**
An unimplemented final byte draws no error and leaves no litter — it
draws the same words, slightly wrong, which reads as a font or a face
problem and sends you to the bake. Twice.

So the parser now implements what the wire actually carries, taken from
the capture rather than from a wish list: `G`/`` ` `` (CHA/HPA) and `d`
(VPA), `E`/`F` (CNL/CPL), `X` (ECH), `@`/`P` (ICH/DCH), `L`/`M`
(IL/DL), `S`/`T` (SU/SD), `s`/`u` and `ESC 7`/`ESC 8` (cursor save and
restore, which Claude Code opens its session with), and `?1049` — the
ALT SCREEN, without which a full-screen program never goes away and the
shell that was underneath is gone for good on exit. IL/DL stay inside
the scroll region, which is what keeps a status line where it was put.

Three more, each its own fault:

- **A QUERY NEEDS SOMEWHERE TO ANSWER.** `CSI c` and `CSI 6n` are
  questions, and a program may wait on one before drawing anything. A
  `Terminal` owns a grid and not a socket, so the owner supplies the way
  back — `term.reply`, which ssh.py points at the channel and the editor
  leaves None. A dropped answer is what every query used to get.
- **THE UTF-8 DECODE HAS TO SURVIVE A PACKET BOUNDARY.** ssh.py did
  `data.decode("utf-8", "replace")` per read, which is correct exactly
  while every read ends on a character boundary — and a socket promises
  no such thing. A box-drawing character is three bytes and a screenful
  of a TUI is thousands of them, so a split is a matter of time; when it
  comes, `replace` makes two U+FFFD out of one character and every
  column after it is out by one. `vt.Utf8` holds the tail back, ONE PER
  STREAM, since stdout and stderr must not share it. It cuts on the lead
  byte's own length field because MicroPython's decoder raises without
  saying how much it consumed.
- **AN OSC IS NOT A CSI AND CANNOT SHARE ITS RUNAWAY CAP.** Both were
  abandoned at 32 characters, and `ESC ] 0 ; <title> BEL` carries a
  PATH — this machine's own working directory is 96. So setting the
  window title dropped the sequence partway and printed the rest of the
  title, and the BEL, as ordinary text. 512 for OSC/DCS/APC/PM, 32 for
  a CSI, which really is a handful of digits.

The BLOCK QUADRANTS are the last of the `?`s and the one the logo is
made of: `▘▛▜▝` (U+2596..259F). CP437 carries the HALVES and the shades
and has no quadrants at all, so a face baked to it draws Claude Code's
banner as a row of question marks. `_TUI_SUBST` degrades each to the
half-block covering the same edge — the mark comes out blocky but
readable — and a face that carries them skips the table and draws the
real shape.

**AND THEN THERE WERE STILL `?` MARKS, BECAUSE A HAND-KEPT LIST ALWAYS
LAGS.** `_TUI_SUBST` named FIVE of the spinner asterisks and Claude Code
cycles through ELEVEN, so the other six came out as question marks the
moment it started thinking. Measured against the shipped bake, the table
alone left **25** of a current TUI's characters undrawable — the extra
asterisks, `⚠`, `×`, `−`, `―`, and the thin and narrow spaces.

So there is a RULE under the table now, `_RANGE_SUBST`: anything the
face has not got and the table does not name falls through to its
Unicode BLOCK's default — dingbats to `*`, box drawing to `+`, blocks
to `#`, dashes to `-`, spaces to a space, arrows to `>`. The table
survives for the cases where a SPECIFIC lookalike beats the generic one
(a rounded corner wants a square corner, a check wants the root sign),
and the rule catches everything else. What it buys is that a program
nobody has run yet, drawing a glyph nobody has listed, degrades to
something readable instead of to a mark **indistinguishable from the
question marks in its own prose** — which is what made this bug so hard
to see in the first place.

Three things it had to get right:

- **THE GATE MOVED TO U+00A0 AND IS NOW FIXED.** It used to be the
  minimum over what the table happened to name, which is subtly
  self-defeating: a face carrying every listed character gets a HIGH
  threshold, so anything below it never reaches the special path at all
  however undrawable it is. That is exactly what let `×` (U+00D7) and
  the thin spaces through. Nothing under U+00A0 can ever need help —
  ASCII is carried by every face here by construction — so the correct
  gate is a constant, and the editor's ASCII hot path still pays one
  comparison per run.
- **A ZERO-WIDTH CHARACTER IS DROPPED, NOT SPACED.** It costs no column
  on the remote's wcwidth either, so substituting a space would push the
  rest of the line right by one and undo the exact column agreement this
  module exists to keep. `""` is a legal replacement, which is why
  `_put_special` tests the result rather than appending it blind.
- **The degradation is LAZY and MEMOISED into the same table**, so after
  a character's first sighting a run of box drawing costs one dict hit
  each, exactly as it did when the table was the whole story.

**AND THE LAST OF THE `?` MARKS WAS NOT IN THIS MODULE AT ALL.** After
all of the above, em dashes, curly quotes, the ellipsis and the music
notes were still question marks on the glass — and `vt.unknown()` did
not list them, because vt.py did not think anything had gone wrong.

**surfer's glyph table was not sorted, and `surf_font_glyph` BINARY
SEARCHES it.** The baker emitted glyphs in the order its ranges were
parsed, and `SURF_RANGE_MONO` is `"32-126," CP437 ",8230," TERM` —
CP437 runs up to 9835, so the ellipsis and the whole terminal set after
it landed below their predecessors and the search walked past them.
Fixed in surfer (`716f3ae2`, pin bumped): sorted and de-duplicated at
bake time, since the header is generated and the invariant then costs
nothing at runtime.

Two things about it are worth carrying:

- **THE FACE LIED, AND THIS MODULE'S WHOLE STRATEGY IS TO ASK THE
  FACE.** `font.codepoints()` listed those glyphs — they are in the
  atlas, with real pixels — so `_termglyphs` correctly did NOT
  substitute them, and they fell through surfer's lookup to '?'.
  Everything vt.py does about missing glyphs is downstream of one
  question, and that was the one case where the answer was wrong.
- **EVERY TEST HERE READ THE SHADOW, AND THE SHADOW CANNOT SEE IT.**
  `t.ch[r][c]` is what vt.py DECIDED to draw; whether surfer could draw
  it is a different question. `make test-vt` now compares FRAMEBUFFER
  pixels against a known '?' for every mono face — the only check that
  catches this, verified by putting the bug back: 37 characters across
  four faces, none after.

It was also not all-or-nothing, which is what made it unreadable from
the outside: a binary search over a nearly-sorted table finds SOME
misplaced entries by luck, so which characters failed looked arbitrary
and moved as ranges were edited.

**A NARROW NO-BREAK SPACE SAT IN A GAP BETWEEN TWO RANGES** and is worth
the line, because it is the one a test caught rather than a person:
U+202F is a SPACE and fell between the bidi marks below it and the
punctuation above, so it degraded to nothing and came out as the `?` in
`Beboppin'? (3s`. U+205F was the mirror mistake in the same table —
mapped to zero-width when it is a real space.

`make test-vt` is the parser on its own, asserted against the SHADOW
buffer cell by cell, with the literals taken from that capture. It
found four wrong expectations in its own first run and none in the
code, which is the right way round: `CSI 15G` puts `check:` at columns
14..19 and `CSI 22G` lands on 21, so there is exactly ONE blank between
them, and a test that assumed two would have been a bug written down.

`make test-ssh`. The crypto half runs always against published vectors —
RFC 7748, FIPS-197, SP800-38A, RFC 4231, FIPS 180-4, RFC 8032, including
the NEGATIVES, since a verifier that returns True for everything passes
every valid vector. The live half needs an sshd and skips with a message
without one, test-nes's bargain.

`solitaire` plays **Klondike and Golf**, chosen by the `game:` button.
Golf is 35 cards face up in seven columns of five, one foundation started
from the stock, and any card at the FOOT of a column goes on it if it is
one rank above or below — suit irrelevant, which is what makes it quick.
**No wrapping** (an ace only plays on a two, a king only on a queen), and
no draw-3 either: the stock turns one at a time and never turns back, so
the `draw` button is HIDDEN in golf rather than sitting there doing
nothing. It is also the one of the two that can be LOST — stock empty and
nothing playable — which is a state klondike simply has not got.

The same thirteen piles serve both: in golf the waste IS the foundation
and the four klondike foundations are hidden. Hiding a slot means hiding
BOTH of its rects — the outline and the well — or four ghost outlines sit
on the table.

Klondike: The 52 faces are Kenney's Boardgame Pack (CC0,
in surfer's sprite library), and `tools/gen_cards.py` downscales them and
packs them into ONE atlas PNG — a card is a sprite whose `set_src` picks
its cell, so the whole deck is a single image, a single decode and a
single thing the compositor tracks, and moving a card is a reparent
rather than any drawing. The tool carries its own PNG codec because there
is no PIL on the build machines.

**THE WASTE FANS THE PACKET, NOT THE LAST THREE CARDS.** `stats["fan"]`
is how many of the waste's top cards came off the stock in the most
recent deal and are still there; `waste_fan()` is what the layout draws
and what the hit test spans. It used to fan `col[-3:]` whatever had
happened, which is a table that lies about the one thing a draw-3 player
is counting — where the packets fall: a two-card packet at the end of a
pass drew as three with a card of the previous packet fanned beside it,
playing the top of a fan spread the two under it out with a third, and
draw-1 fanned three as well. Reported from the bench as "I have played
fifty games and won two" by somebody who could not say what was wrong,
and then as "when the remaining cards are not a multiple of three you
should end up with just two cards before you cycle" — which the DEAL did,
and the screen never once showed. The shuffle was the first suspect and
is not it: the app's own Fisher-Yates chi-squares clean under the real
MicroPython, and the deal, the packet order and the recycle order are
all the standard rules. Windows Solitaire shows the current packet and
collapses it as it is played; so does this now.

**AND UNDO HAD TWO BUGS IN THE SAME PILE**, found reading the code for
the first one. Undoing a deal put the packet back onto the stock the way
it lay on the waste — REVERSED, so the stock's order was corrupted for
the rest of the game and redealing surfaced a different card. And a
recycle's undo marker records zero cards, which the general case read as
"move nothing" and undid nothing. Both go through the stock branch of
`undo_move` now: a deal reverses again on the way back, a recycle turns
the whole stock back over. The undo tuple carries the fan count too, so
a fan is restored with the cards. `make test-solitaire` holds all of it
off the FRAMEBUFFER — the third fan slot is felt after a short packet —
because a screen that draws a plausible table is exactly what a check on
the lists cannot see.

Its input taught two things about surfer's dispatch, and both are why the
whole table is driven by ONE handler on the app's group:

- **Detaching the captured node releases the capture.** Picking a card up
  has to raise it above the others, raising is detach + re-add, and doing
  that in the DOWN handler killed the drag on its first move.
- **A hit walks UP from the topmost node**, so a handler on a full-screen
  rect sitting BEHIND the cards never fires — it is their sibling, not
  their ancestor. `scr.group.on_touch` is the ancestor of every card, and
  widgets keep their own handlers, which are found first on the way up.

That second one is the easiest mistake here to make twice, and it was:
the settings font list put its handler on each row's background rect and
drew the name and the specimen ON TOP, leaving the bare strip between
them as the only clickable part of a row. **A row of things you can tap
is a GROUP with the handler on it** — `g.set_clip(w, h)` gives the group
the size that makes it hittable — not a rect with labels stacked over it.

Owning the hit test then means owning its edge cases, and two shipped:
the top row sits directly ABOVE the columns and shares their x (the waste
over column 1, the foundations over columns 3..6), so testing columns
first and giving up when their y missed made the waste grabbable only by
the sliver of card overhanging the gap, and made a card impossible to
take back off a foundation. Split on the BAND first. And a tap needs a
few pixels of slop before it becomes a drag, or a finger that wobbles by
one pixel drops the card back where it started instead of sending it
home.

`rally` is Rally 1000 — Mille Bornes, after Dave Mayes' PalmOS game: race
the "Pilot" to 700 km through hazards, remedies and safeties. It began
black-on-white, which forced every card to read from its SHAPE alone;
it now wears the 1954 Dujardin deck's four spot colours on cream, and
the shapes it grew under the harder constraint are what make the colour
legible rather than decorative. **Red is trouble, blue mends it, green
cannot be taken away** — a hazard and its remedy are otherwise the same
picture of the same misfortune, one broken and one mended.

So the fifteen card faces are **drawn, not baked** — `build_atlas` runs
surfer's shape API (poly/circle/ellipse/line/bezier) into one image at
load time, and a card is a sprite whose `set_src` picks a cell. Unlike
solitaire this ships no art, needs no generator and no `build/gen`
module, which is also why it freezes into the device and web manifests as
a single `.py`. Three things that fell out of it:

- **Draw into an OPAQUE image, not an A8 mask.** Half these icons are a
  shape with a bite taken out of it (the gauge's lower half, the wrench's
  jaws, the ambulance's cross), and on white paper "un-draw" is just
  drawing white. A mask has no way to erase.
- Every icon is drawn in a **unit square**, so the same fifteen functions
  bake the 56px face and the 28px safety chip — and a third time with ink
  and paper SWAPPED, which is the whole implementation of the Palm's
  inverse-video Coup Fourre card. A label has no colour setter in surfer,
  so white-on-black is its own art, not a tint.
- **A card's colour lives in RECTS, never in type.** `set_color` is bound
  to `surf_rect_set_color`, which guards on the node type and is a SILENT
  no-op on a label — and a Slot is built once and re-pointed forever, so
  its lettering cannot change colour with the card in it. The class shows
  in the border and in a band along the card's foot, both rects; the
  lettering stays ink. A colour that never changes CAN be type, which is
  why the two racers' names and kilometres are tinted and their cards are
  not.
- The accent palette is an argument to `Pen`, defaulting to ink, and that
  default is what makes the INVERSE sheet work: pass no accents and the
  same fifteen functions bake a white silhouette on black. Four spot
  colours at 28px on a dark ground would be mud.
- Each cell is **inset a few pixels**, because a fat stroke that runs off
  the edge of a cell lands in its neighbour — and a white one silently
  erases part of an icon baked earlier.

Two surfer facts this cost time on: **`hidden` is write-only on a node**,
so which overlay is up has to be remembered (`ui_state["panel"]`) rather
than read back off the tree; and **a widget has no `.hidden` at all** —
it is `b.node.hidden`. A rect cannot be resized either (`n.w` is
read-only), so each player's progress bar is 21 blocks shown or hidden
rather than one stretched rect.

**A card you have picked up says what it will do, and there is no
discard pile.** Pick one up and it flies two marks from its top corners:
top RIGHT is what a second tap does — a green check if it can be played,
a red X if it cannot — and top LEFT is the other choice, a red X that
only a playable card has, for throwing away a card you *could* have
played. That is a real move in Mille Bornes (a safety is often worth
holding, a 200 worth keeping), so it needs somewhere to live.

The pile it replaced was a card-shaped box at the other end of the
table, and it was where an unplayable card had to go: pick it up, be
told it cannot be played, then travel 800px to do the only thing
available. Now the answer is under the finger that asked the question.
Nothing is lost with the box — you can neither play from a discard pile
nor read anything off it, and what went in is what the narration line
just said.

- **The marks are children of ROOT, not of the card.** A hit walks UP
  from the topmost node, so a badge parented to the card would find the
  card's own handler on the way up and discard would become play. One
  set is moved to whichever card is up rather than a set per slot —
  seven idle copies is 21 nodes of a pool the whole machine shares.
- **They straddle the card's top edge.** Two 30px marks inside the
  corners of an 88px card cover both sides of its 56px icon, and a card
  you cannot read is a poor trade for a mark saying what it does. The
  room above is free precisely BECAUSE a picked-up card lifts out of
  the row.
- **What you hit is bigger than what you see**, the task bar's rule
  again: 30px is 4.5 mm on the panel, under every thumb guideline
  there is, so each mark sits in a 44px (6.6 mm) group that carries the
  handler.
- **Tapping the right-hand mark IS a second tap.** A badge that
  advertises the default and then swallows the tap is a dead patch on
  the card it is advertising.
- `hidden` being write-only (above) means the badges cannot be read off
  the tree either, so they report what they drew in
  `_view["badges"]` — the same answer `taskbar.layout()` gives.
  `make test-rally-ui` drives all three routes out of a picked-up card
  through surfer's own touch queue.

The rules engine is pure — `game` is a dict of lists and every rule is a
function of it — which is what makes `make test-rally` possible:
**tools/test_rally.py plays 40 whole games with the app's own AI on both
sides**, counting the deck after every single card. That is the check
that matters, because the bugs a card game actually has are a card played
twice and a hand that never ends, and neither is visible in a screenshot.

**A shuffle may not be seeded from a clock alone.** Both card games stir
`synth.ticks_ms()` and `seq_tick()` into the seed so a device with no RTC
does not deal the same game every boot — but those clocks advance only as
AMY renders audio blocks, so anything dealing before the machine has made
a sound reads **0 from both** and deals one identical hand forever. A
monotonic `_deals` counter is the term that cannot be stopped, and it is
what actually guarantees the variety (verified: 20 distinct deals out of
20 with both clocks stubbed to 0).

Getting there cost an hour, so: the failure looked exactly like a
regression in whatever you just changed. `make test-rally` asserts
"neither side always winning", and with a frozen seed it reports
`you 40, pilot 0` — deterministically, so it does not read as flaky.
It was reachable by **binary layout alone**: adding a C function to
surfer that was never called, a provably semantics-free change, flipped
it 3/3. If this test ever fails on a change that cannot plausibly reach
it, check `synth.ticks_ms()` at deal time before believing the diff.
It found the shape of the turn machinery: a safety does not end your
turn, a Coup Fourre moves the turn to the VICTIM — the slap and its
replacement happen OUT OF TURN and cancel out, so the victim's turn
still draws normally (treating the replacement as the turn's draw bled
the victim one card of resting hand per coup) — and once the deck is
empty the hand ends the moment the player to move has no legal PLAY —
a discard is not a play, which is what makes it terminate at all.

**The Coup Fourre is offered, never taken.** `play` places the hazard
and reports `coup_offer`; `take_coup` / `decline_coup` are the two
answers, and `advance` RAISES on an offer nobody answered rather than
quietly declining it — a turn that moves past an unanswered question
is the bug this shape exists to prevent. The first version slapped it
down automatically for both sides, which is the correct MOVE and the
wrong game: it is the best card in Mille Bornes and the one moment
that belongs to the player. The Pilot still answers its own instantly.

But the player is no longer ASKED. There used to be a panel with two
buttons, which is a modal interruption for a move they can simply make:
while the offer stands the safety sits in their hand in INVERSE VIDEO —
the mark this game already puts on a safety WON by Coup Fourre, so the
card shows what it would become — and tapping it plays it. Tapping any
other card lets the hazard land. The engine did not
change; only who answers, and how they are asked, which is not at all.
The turn guard is what makes this safe to do in the UI: `advance` still
refuses to move past an unanswered offer, so a tap that forgets to
resolve it raises instead of quietly skipping a turn.

**And an unanswered offer has to STOP THE PILOT'S CLOCK**, which taking
the panel away broke and nothing noticed for a release. The Pilot's turn
does not end while the offer stands — `after` returns without advancing,
which is the whole point — so its frame timer ran straight on and it
played again `PILOT_PACE` frames later. That replaces `game["last"]`,
and `pending_coup` reads `game["last"]`: the offer did not expire, it
was **overwritten**. Symptom, and it is a nasty one to report because
nothing is visibly wrong: the safety lights up for four tenths of a
second, and playing it then cancels the hazard exactly as it should but
scores 100 as an ordinary safety instead of 300 as the slap.

`advance`'s guard cannot catch this — by the time it runs, the event
holding the unanswered offer is not the event it is looking at. The
timer stopped for a panel because the question WAS a panel; the general
rule is the one to keep: **the Pilot does not move while a question is
open, whatever the question is drawn as.** `make test-rally-ui` waits
two of the Pilot's turns with an offer standing, which is what a player
reading the table does and what no test did.

`nes` is a Nintendo Entertainment System in a window, and it exists as a
**test of what surfer's compositor will hold at 60 fps** when something
behind it is producing a genuinely new picture 60 times a second. The
emulator is **nofrendo** (LGPLv2, vendored under `drivers/nofrendo` from
giltal/RetroESP32-P4 — see its `README.tulip.md`, and the licence note
there, which is not the wrapper repo's MIT).

Measured on the desktop, running SMB with the screen scrolling:
**60.0 fps sustained**, with the emulator and its palette conversion
costing **0.09 ms of the 16.67 ms frame** — half a percent. Whatever the
budget is spent on, it is not this.

The shape is three files and the split is the point:

| | |
|---|---|
| `drivers/nofrendo/` | the emulator, with no platform in it |
| `drivers/nes_host.c` | nofrendo's "osd" hooks, answered for tulip2. Knows nothing about MicroPython or surfer |
| `drivers/nes.c` | `c_nes` — the only file that knows about either |

That middle layer is why `tools/nes_harness.c` can exist: the emulator
builds and runs with **no VM and no window**, writing a PPM. It is the
thing to reach for when the window is black, because it answers "is the
6502 running, is the palette right, is the stride right" in a build that
takes a second and leaves only the binding as a suspect. `make
nes-harness`. It is how this was brought up — SMB was on screen as a PPM
before a line of binding existed.

- **The host owns the loop, so nofrendo's was split.** `nes_emulate()`
  was a `while (!poweroff)` with the frame pacing and an fps `printf`
  inside it. It is now `nes_emulate_start()` + `nes_emulate_frame()`, and
  the app calls the latter once per surfer frame. Nothing counts time:
  the NES runs at 60.0988 Hz and the panel at 60.4, so there is no clock
  to reconcile and being a frame behind on a video game is invisible.
- **One image, one sprite, one `damage()`.** c_nes writes 57k RGB565
  pixels straight into a surfer Image's own pixels and the app damages
  the sprite. Writing an image is INVISIBLE to the compositor — it tracks
  nodes — so a missing `damage()` is a black window, and it is a black
  window that no screenshot test distinguishes from a dead emulator.
  `make test-nes` is built around exactly that.
- **The picture is baked at 1x and SCALED by the sprite**, not rendered
  at 2x. On the P4 that scale is the PPA's hardware SRM block, so it
  costs the compositor rather than the CPU — and the CPU is the side that
  already has an emulator on it. Zoom is then one attribute, and `+`/`-`
  change it live.
- **The per-pixel loop is in tulip2, not surfer, and that is the
  boundary.** The PPU renders palette INDICES and a compositor blits
  COLOURS, so somebody must walk 57k pixels; surfer's rule is no
  per-pixel loops in ITS frame path, and this is the emulator's output
  stage — the same shape as a video decoder writing into a surface.
- **The pixels go in through surfer's Image BUFFER**, which this app is
  what prompted: an Image could be drawn into with poly/line/fill and read
  back not at all, so anything wanting to put its OWN pixels on screen had
  to reach through the binding's private struct. surfer's Image supports
  the buffer protocol now, with `.stride` / `.format` beside it and
  `.flush()` to publish writes — a general facility any video decoder,
  camera or software renderer needs, which is why it went there rather
  than being worked around here.
- **`c_nes.frame()` flushes; the app damages.** Writing an image's pixels
  is invisible twice over. It is invisible to the COMPOSITOR, which tracks
  nodes — hence `spr.damage()`, and a missing one is a black window that no
  screenshot test tells from a dead emulator. And on the P4 it is invisible
  to the PPA, which reads physical memory while the CPU's writes sit in
  cache — hence `flush()`, and a missing one tears on the panel and looks
  perfect on every desktop. The flush belongs to whoever wrote the pixels,
  so c_nes does it and a caller cannot forget; the damage belongs to
  whoever owns the sprite, so the app does.
- **`c_nes` takes any object with those five names**, not specifically a
  surfer Image — `mp_get_buffer` plus `.w/.h/.stride/.format`. It reads
  STRIDE rather than assuming `w * 2`, because on the P4 an image is
  64-byte aligned in both directions and an assumption that holds on a
  laptop shears on the glass.
- **Backgrounding pauses it for free**, which is the games half of the
  divide above: a suspended app's `frame()` is never called, so switching
  to the REPL stops the emulator mid-instruction. gamma9001 and tb303
  want the opposite and have their own machinery for it; this needs none.
- **START and SELECT ride the spare face buttons.** surfer merges the
  keyboard into pad slot 0 (arrows and WASD are the d-pad, space/Z is A,
  X is B) so ONE read serves a gamepad and a laptop and neither has a
  code path of its own — but that mapping has no chord for START or
  SELECT, so they are `pad.x` / `pad.y`, which is C and V on a keyboard
  and the real buttons on a pad.
**The APU is ONE AMY OSCILLATOR**, and that is the whole shape of the
sound. AMY can be handed a block of samples from outside
(`amy_set_external_input_buffer`) and an osc with `wave=AUDIO_EXT0` plays
it, so the NES goes through the same mixer as everything else — its level
is an ordinary AMY amplitude, and gamma9001 can be running beside it. The
osc number comes from `synth.py` like every other app's; nothing here
writes an AMY number down. It costs **308 µs a frame on the P4X**
(7451 → 7759), under 2% of the panel's period.

**...or the APU is FOUR AMY OSCILLATORS, and the switch is on the side of
the window.** "AMY simulation" keeps the emulator as the SEQUENCER and
replaces only the DAC: `nes_host_apu_view` (nes_host.c) reads nofrendo's
four tone channels RESOLVED — after the envelope, the sweep, the length
and linear counters, every silencing test the render path applies, in
step with `APU_MAKE_RECTANGLE` and friends — and the app voices them per
frame on two PULSEs (following the game's own duty bits), a TRIANGLE, and
a NOISE whose low-pass tracks the LFSR clock (the 93-step short mode is
voiced as the buzzy tone at clock/93 that it actually is; the DMC plays
samples, not tones, and is absent from this mode). Three things
load-bearing:

- **The direct-audio ring keeps running in BOTH modes**, because
  envelopes, sweeps and length counters are clocked inside `apu_process`
  — stop rendering and the simulation reads a freeze-frame. The switch
  only decides which voice is audible (the EXT osc's vel vs the four
  channels').
- **Channel levels are the DIRECT path's own mix numbers** (a pulse is
  ±vol<<8 of int16, the triangle ±8192), so flipping the switch compares
  timbre, not loudness.
- **Deduped per field per frame** — a game rewrites its registers every
  NMI whether or not anything changed, and the translator sends AMY only
  the differences.
- **`vel` is a NOTE-ON; a level change is `amp`** — and getting that
  backwards was a bug you could hear a channel away. AMY treats any
  velocity above zero as "new note on (even if something is already
  playing on this osc)" (amy.c's `play_delta`), so sending a channel's
  VOLUME as `vel` made every step of an NES envelope a fresh note. The
  second half is what made it strange rather than merely buzzy: the
  pitch was sent only when it CHANGED, so a spurious note-on carried no
  frequency and the oscillator sounded again at whatever it last held.
  Any flicker in an IDLE channel's volume therefore replayed the last
  sound effect that channel had voiced — reported from the bench as the
  coin you just collected being struck again on every note of SMB 1-2's
  bass line, which is on a different channel entirely. So `vel` goes on
  the silence->sound edge and nowhere else, `amp` carries the level (it
  lands on `COEF_CONST` and multiplies through in the log domain,
  leaving the note alone), and the pitch rides WITH the note-on as well
  as with a change. Note `amp=0` is NOT silence — `amp_combine_controls`
  skips a zero coefficient outright, removing the term instead of muting
  the osc — so going quiet stays a `vel=0` note-off.

Frequencies come out on the cart's own CPU clock, so a PAL cart's pitches
are PAL both ways. Default is direct (it IS the emulated DAC); the choice
persists through appdata, and `make test-nes` drives the switch both
directions and listens through the render tap.

**Two clocks that do not agree, and a ring between them.** The emulator
produces a frame's worth of audio when `frame()` runs — the PANEL's rate,
60.4 Hz on the P4X, and zero while the app is backgrounded — and AMY
consumes exactly `AMY_BLOCK_SIZE` every block at 44100. Neither number is
the other, so a fixed 735 samples a frame drifts into a click,
periodically, for ever. `drivers/nes_audio.h` is a lock-free SPSC ring
plus a control loop, and three things in it are load-bearing:

- **Produce what was DEMANDED, not what was taken — and that distinction
  is the whole of "the NES runs slow on the P4X".** The consumer advances
  `r` only when it finds a whole block waiting; an empty ring writes
  silence and leaves `r` alone. Pacing off `r` therefore means an
  underrun TELLS THE CONSOLE TO RUN SLOWER, which empties the ring again,
  which slows it further — a droop that holds itself down. Reported from
  the bench as "almost 50 on a PAL game and almost 60 on an NTSC one, and
  you feel the slowdowns", and the arithmetic is the proof: the console's
  rate came out as the FRACTION OF BLOCKS THAT GOT REAL AUDIO, to a third
  of a percent (NTSC took 95.2% and ran 57.3 of 60.10; PAL took 97.5% and
  ran 48.7 of 50.01). Not a slow emulator — an emulator being told to be
  slow. `nes_aud_demand` counts what AMY asked for on both consumer
  paths, so a late frame costs a short silence and nothing else: **60.1
  of 60.10 and 50.1 of 50.01, 100% of blocks fed.**
- **Three numbers hold the cadence, and each was measured.** Getting the
  average right is not enough — the picture only moves on a host frame
  that ran a console frame, so an uneven spread is judder however good
  the mean is. The TARGET depth must cover the app's WORST frame (it was
  3 blocks / 17.4 ms against a p90 of 23.7 and a max of 31.2, so a tenth
  of all frames emptied the ring; 8 blocks is 46 ms). The rate
  measurement is SMOOTHED, because it is quantised to whole AMY blocks —
  2.87 fall in a host frame, so raw `consumed` alternates 512 and 768.
  And the depth gain is GENTLE (1/64, was 1/8), because `level` is
  sampled at an arbitrary point in a bursty production cycle and a stiff
  gain hunts. Measured, irregular host frames out of 600, NTSC / PAL:
  smoothed+1/64 **4% / 16%** (runs of 1), raw+1/64 20% / 20% (runs of 3),
  smoothed+1/8 23% / 16% (runs of **11**). PAL's 16% is not a fault —
  50 Hz on a 60 Hz panel must repeat one frame in six, and spreading them
  evenly is the best there is.
- **Where the frame actually goes, and what is NOT the problem.**
  `c_nes.profile()` breaks the phases apart in C, because "the emulator
  costs 7.9 ms" is four things in a trench coat. Per CONSOLE frame on the
  P4X: `nes_emulate_frame` **6.9 ms**, of which our palette blit is
  **2.45** and nofrendo's 6502+PPU **4.5**; `apu_render` 0.19; and per
  HOST frame the ring copy 0.24 and the image flush 0.48. Compose is
  SEPARATE and small — 4.4 ms with the NES sprite damaged, of which 2.0
  is a tick with nothing damaged at all. The task bar, the mixer and the
  widgets cost nothing per frame; they are composed only when damaged (a
  whole-screen recompose is 23 ms, and only happens on a change). Zoom is
  not the cause either — 1x and 2x judder identically once the pacing is
  right — and the AMY-simulation translator is 0.21 ms.
- **Internal SRAM was tried and mostly could not be had**, so do not
  re-run it. nofrendo's 64 KB frame buffer carried `EXT_RAM_BSS_ATTR`
  from the S3 port it came from, forcing it into PSRAM; it is
  `NOFRENDO_HOT_BSS` now and lands internal (verified at 0x4ff4c428),
  and the ROM copy asks for internal first — together worth **4%**, a
  smaller win than it looks like it should be. The IMAGE is the one that
  would pay: writing into internal instead of PSRAM measured blit 2.44 ->
  1.45 and 6502+PPU 4.45 -> 3.96, a 21% saving. It cannot be allocated —
  ~49 KB of DMA-capable internal is free and a frame wants 114 KB, and
  the 139 KB block that IS free is IRAM, not byte-addressable. surfer's
  `image_new(..., fast=True)` exists and falls back silently, so it will
  simply start working if that ever changes. Two things measured and
  REFUTED on the way: widening the blit to 32-bit stores changed nothing
  (2.45 vs 2.44), and "surf_image_fill is 5x quicker than the blit" was a
  bad benchmark — best-of-20 on the same image measures a cache-hot
  rewrite, not a cold 114 KB write.
- **An empty ring writes SILENCE, not the last block again.** AUDIO_EXT
  re-reads that buffer every block, so a producer that stops without the
  consumer being told repeats one block for ever — a buzz, not a pause.
  Backgrounding is exactly that case: `frame()` stops being called.
- **The block-done hook is CHAINED**, because `audio_tap.h` is already in
  that slot and dropping it would silently kill every level meter in the
  machine. It is claimed on first use rather than at boot, which is
  midi.py's rule and for midi.py's reason.

**Reading `c_nes.audio_level()` from Python misleads, and it cost an
hour.** Production is bursty — a whole frame at once — and it can only be
read between frames, so what you see is always the level just AFTER a
top-up, about a frame above what the controller saw. It sawtooths roughly
750..1500 against a target of 768 and that is healthy. I diagnosed that
offset as controller droop and "fixed" it; the fix was worth keeping for
other reasons (it tracks the real rate instead of assuming 60 Hz) but the
droop was never there — the measurement was taken at the wrong moment.

**TWO TRIGGERS, ONE RING — and the asymmetry is amy's, not ours.**
`amy_external_block_done_hook` never fires under emscripten: amy's
`__EMSCRIPTEN__` branch does not call `amy_block_processed()` at all
(the call is commented out in `amy_fill_buffer`). So the fill never ran
in a browser and the buffer stayed the zeros amy left in it — **direct
audio was silent on web and worked on every other target**, which is
exactly how it was reported.

On web the trigger is `amy_external_render_hook`, which IS called from
`amy_render()` everywhere, once per audible oscillator per block. Three
things it had to get right:

- **Return 0, not 1.** `handled = 1` means amy does NOT mix the buffer —
  the hook is expected to have dealt with the audio itself — so
  returning 1 is silence. Returning 0 puts the NES through
  `mix_with_pan` like any other oscillator, keeping pan and level.
- **The app tells C which oscillator it is** (`c_nes.audio_osc`), because
  synth.py hands the number out and nothing in C may guess one. The
  simulation mode sets −1, so the two modes can never both feed the
  mixer.
- **Everything else is shared** — one ring, one producer, one control
  loop. Only which callback empties the ring differs, because only that
  differs in amy. `audio_tap.h` splits the same way for the same reason.

**And the test for it could not be the ring LEVEL**, which is the trap
worth keeping: the level sits near its target whether or not anything
drains it, because the control loop stops producing when the ring looks
full — so a healthy machine and a dead consumer read the same number.
`c_nes.audio_taken()` is monotonic and only the consumer moves it; both
`make test-nes` and `make test-web` assert it advances. The web test
also had to stop ticking by hand: this build's audio is a
ScriptProcessorNode on the MAIN THREAD, so a synchronous tick loop in
Python blocks the very callback that renders audio and every
measurement of it reads zero. Let the page's own rAF loop run, then
measure — 282 blocks and 70,656 samples taken, which is 256 a block
exactly.

`make test-nes` covers it: a non-zero render-tap peak DURING PLAY (the
title screen is genuinely silent, so a zero there would prove nothing),
the ring neither pinned at 0 nor near full, and silence after quit —
measured after letting the release envelope finish, because measuring
straight after the quit fails on a correct machine, which is how that
check first went red.

**On WEB the core is a pre-built archive**, `build/libnes_web.a`, for
exactly amy's reason and not a new one: the webassembly port honours no
late CFLAGS hook, so a `-Wno-` put in the usermod fragment never reaches
the compiler, and this is code from 2000 under a build that runs `-Werror`
over unused locals and float/double promotion. `drivers/nes.c` stays a
usermod SOURCE on every target and must — it carries `MP_REGISTER_MODULE`
and the c_nes QSTRs, and the QSTR scan only walks sources.

That archive has a trap in it worth the line: **`drivers/nes.c` and
`drivers/nofrendo/nes/nes.c` share a basename**, so a `vpath` covering
both directories resolves `nes.o` to whichever it sees first — it picked
the MicroPython module, which then failed on `<py/obj.h>` inside an emcc
line that has no MicroPython include path at all. `drivers` is off that
vpath and `nes_host.c` has a rule of its own.

**"SMB runs 20% fast" was a PAL CART AT NTSC PACING, and the core was
never wrong.** Worth the full story because a wrong theory lived in this
file for a release — "the true tick is 0.349 s, the 0.4 s reference is
simply wrong" — and the way it fell is the lesson: a stopwatch on real
hardware said 0.4 s, and the stopwatch was right.

The ground truth, from SMBDIS.ASM's `RunGameTimer` and the ROMs
themselves: the game clock is `GameTimerCtrlTimer`, a FRAME timer
(offset $07 in `Timers`, decremented once per NMI — the interval-timer
mechanism beside it in the NMI has nothing to do with the game clock,
and neither does the speedrunners' 21-frame "frame rule"). `ResGTCtrl`
resets it to `#$18` — **24 frames** — on the US cart, and to `#$14` —
**20** — on the European one, because **both are tuned to tick at
0.4 s on their own console**: 24/60.0988 = 20/50.007 = 0.4. Nintendo
retuned the constant per region, and the music tempos and physics with
it.

The bench ROM (`smb.nes`, zeroed header, anonymous name) turned out to
be **SMB (Europe) (Rev 0A)** — found by the reset literal (`A9 14 8D 87
07` where the disassembly says `A9 18`), confirmed by content CRC32
`9a2db086`. So the harness's "20.0 frames per tick, dead consistent"
had been a PAL cart emulating perfectly all along; run at NTSC pacing it
was 20% fast in the clock, the physics and the music AT ONCE — the
one-cause-three-symptoms shape that should have been the tell. The US
cart through the same harness: 24 frames a tick, steady.

What changed (`nes_set_pal` in the vendored core, threaded through
`nes_host_start`): the TV system is a property of the CART now — frame
rate 50.007, the PAL 6502's larger per-frame cycle budget spread over
the same 262 emulated scanlines, and the PAL APU clock (1662607 Hz), so
PAL music lands at pitch as well as tempo. Detection is layered and
honest about the header being a liar: NES 2.0 timing byte, iNES byte 9,
a deliberately tiny known-PAL content-CRC list (the SMB above is its
one entry), a filename sniff in the app ("(e)", "europe", "pal"), and
`p` in the app toggles and REMEMBERS per ROM through appdata. `make
test-nes` asserts pacing against `c_nes.fps()` — the cart's own rate,
never 60 — and its game-time waits count CONSOLE frames
(`_step_console`), because a wait tuned in host frames quietly shrinks
under a 50 Hz cart.

Two false leads worth keeping, both measurement artifacts: counting
NMIs off SMB's own `FrameCounter` ($09) with `(uint8)(fc - fc_last)`
reads a level-init RAM clear as ~255 phantom NMIs (a probe in
`nes6502_nmi` itself said one per frame, exactly); and this file's old
"1795 NMIs over 1800 frames" was true but proved delivery, not the
clock. When a timing number looks wrong here, suspect the CART's region
before the core — and check the reset literal in the ROM bytes, which
is a one-line python probe against a 16-line theory.

**A commercial ROM is never frozen and never committed** — it is
somebody's copyrighted game. The app finds `*.nes` in the user directory
(which is the cwd, since `fs.setup()` chdirs there at boot), and **no
cart is not a crash** — it is the commonest first-run state there is,
and it now boots the ONE ROM this repo may carry: **Chase**, Shiru's
public-domain homebrew (the source's own header places it in the public
domain — `assets/chase/README.md` is the provenance), baked by
`tools/gen_nes_fallback.py` into `build/gen/nes_fallback.py` and frozen
by the shared manifest, so every target has a cart. 24 KB, mapper 0,
NTSC. A `.nes` dropped into the user directory always wins over it.
`make test-nes` boots the fallback with `roms()` stubbed empty; its
ROM-specific SMB sections still skip with a message where there is no
real cart, the way `make test-web` does where there is no browser.

**And the audio CLOCK can die without taking the console with it.**
Found freezing the fallback tests: the pacing loop above slaves the
console to samples CONSUMED, and on a desktop the consumer is a
CoreAudio device that can stall, vanish or never start — consumed stays
0, nothing is ever owed, and the NES froze at two frames with the ring
pinned full. A quarter second of "on, and nothing taken" now flips
pacing to the wall clock (`NES_AUD_STALL_CALLS`, nes_audio.h); one real
sample consumed hands it back. `make test-nes` gates its PEAK
assertions on `c_amy.blocks()` actually advancing — a dead output
device on the build box is a fact about the box — and the speed section
then doubles as proof the wall fallback holds the cart's rate.

Two bugs found bringing it up, and the first is worth the paragraph:

- **nofrendo's `rom_free()` freed a pointer it did not own**, and it took
  the whole machine down with no traceback anywhere. The ESP32 port this
  tree comes from rewrote `rom_loadrom()` to point `rominfo->rom` and
  `->vrom` straight INTO the image `osd_getromdata()` returns instead of
  `malloc`+`fread` — but left the matching `free()`s in `rom_free()`, so
  quitting freed an interior pointer at ROM+16. It never bit upstream
  because nothing there ever unloaded a cart: the emulator ran until the
  board rebooted. tulip2 has a red x on every app. The symptom is the one
  CLAUDE.md already warns about for sprites outliving their images —
  **MicroPython exits with status 0 and no traceback** — and the only way
  to find it was to bisect the calls by hand, because there is no Python
  frame to blame.
- **A test that drives `app.frame()` by hand composes nothing.**
  `surfer.tick()` composes and `ui.tick()` runs the current app's frame;
  calling the app's frame directly writes the image and leaves the
  framebuffer alone, so the test reads a flat rectangle — which is the
  same thing a missing `damage()` gives, i.e. exactly what the test
  exists to catch. `make test-nes` drives the pair, and it also has to
  `present()` rather than only construct: `App.__init__` BUILDS the
  screen but does not put it on, which is why every app file ends in
  `X().present()`.

`_order` is an explicit list because **MicroPython dicts are not
insertion-ordered** (CPython's are), which made "switch" cycle by hash.
Its sibling trap, found by `make test-edit`: **MicroPython's `sorted()`
is not STABLE** either. The Files-dialog test asserted "folders first"
by key-sorting the listing and comparing, which passed only while the
directory had one file in it — add a second and the tie reorders and a
correct listing fails. Ask the question directly (no file precedes a
folder) rather than re-sorting and comparing.

**A music app does NOT stop when you switch away from it.** This is the
divide that decides what `deactivate` is for:

- **Music boxes** — gamma9001, tb303 — keep playing. That is the whole
  point of the app model here: load a drum machine and a bass line, and
  they run TOGETHER, on one clock, in sync, while you are off in the
  REPL or in either of their windows. They have no `mute` on deactivate
  at all; only a note played by HAND is stopped, because nothing is
  coming along to retrigger that one. Measured with both backgrounded
  and the REPL on screen: 128 of 140 sampled blocks sounding.
- **Games and instruments** — parallax, voices — do stop. A game's
  engine rumble and a keyboard's held note are not music anyone asked to
  keep hearing, so `deactivate` mutes and `activate` unmutes.

Two things follow for anything on the clock, and both were bugs first:

- **`sequencer_run=0` stops the MACHINE**, so an app that stops itself
  that way stops every other app's pattern too — opening gamma9001 used
  to silence a tb303 that was already running, because it arms itself
  with a `snd_transport(False)` at build time. A music app stops by
  muting its own `Seq`: the slots go away, they are remembered, edits
  made while stopped are recorded, and play writes the lot back. The
  clock itself always runs; the C sequencer with no events costs nothing.
- **The common sequencer has one tempo** (an app that wants its own takes
  a sequencer of its own: see below). An app must not re-assert its own on
  `activate` or switching windows would drag the tempo around. It goes
  the other way: `synth.tempo()` reads what the machine is on and the
  app ADOPTS it, so both readouts tell the truth. Only turning that
  app's tempo knob changes it. `RESET_TIMEBASE` restarts the bar for
  everyone, so nothing sends it any more (it USED to race the render
  thread as well; that half is fixed upstream in 1.2.146 and the rule
  outlived its second reason — see synth.send's docstring) —
  a start button writes its events at `synth.downbeat() + step * TICK`
  and subtracts that phase from its playhead, which is what gamma9001,
  pattern, tb303, the tracker and every exported beat do. downbeat()
  is the SHARED bar: alone it means "the bar starts now" (seq_tick()
  + 2 of lead), and beside music already playing it returns the
  standing anchor, so the C sequencer's mod arithmetic brings the new
  pattern in wherever the shared bar currently is — a drum machine
  started over a running bass line comes in on the beat.

What the hooks are FOR, from the two hard cases:

- **voices** silences on `deactivate` as well as `closing`. AMY keeps
  sounding whatever it was last told, so a note held as you switch away
  would sustain for as long as you were gone.
parallax is also the only app with a fail state: fly into a saucer and
both explode, the song mutes (`Seq.mute()` — the events are remembered,
so coming back is one call), a four-note sigh plays over the wreckage,
and the run restarts. Two things about it generalise:

- **The wreck has to stop being driven, not just hidden.** Hiding the
  engine flame in the death handler lasted exactly one frame, because the
  frame loop unhides one every pass — the loop is the thing that has to
  know.
- Score is the ship's X per kill, which is the whole design: the saucers
  arrive from the right, so scoring well means flying where you have the
  least time to react.

- **parallax** is a game and owns two GLOBAL things: the frame-rate lock
  and the sequencer. `activate` takes them, `deactivate` hands them back
  (`frame_rate(0)`, `snd_stop()`), so the REPL is not left running at
  half rate with the band still playing. Measured: 33 ms/frame while it
  is up, back to uncapped the moment you switch away, 33 again on
  return.

  The pair has to be SYMMETRIC, which is easy to get half-right:
  `deactivate` deletes the song's sequencer tags, so `activate` must
  build them again. Arming sound only at startup gave a game whose sfx
  (engine, lasers — all sent live) worked on the second visit over a
  silent loop. Measured across a switch cycle: 114 song tags, 0, 114, 0.
  The rule generalises — whatever an app tears down on the way out, it
  owns putting back on the way in.

**Quit means silence, and it is not the same as deactivate.** An app's
sound lives in C and does not care that its Python died:

- Silence by RANGE, not by what you think is sounding: a saucer that died
  mid-flight, a drum still ringing.
- `WAVE_OFF` as well as `vel=0`. vel=0 is a note-OFF — it starts a
  release, and parallax's engine noise runs through a resonant filter
  that can hum on after the note ends.
- Quit (not deactivate) also **releases the voices**: `num_voices=0`
  frees a synth's oscillators. Falling silent does not give them back,
  so an app started and quit repeatedly would leak AMY's voice pool.

parallax measured across start/quit/restart: loud, 0.000, loud again.
**All three of those rules now live in `synth.py`, not in the apps** —
see below.

## A function-local `import time` costs 40 ms on the device

**MEASURED ON THE P4X, 2026-10-04, chasing a stuttering startup screen
that ran smooth from the prompt.** A builtin C module is NOT in
`sys.modules`, so `import time` or `import os` written inside a
function walks `sys.path` every call -- `''`, `.frozen`, `/lib`, `/`,
`/sd`, `/sd/lib`, a stat for a `.py` and a `.mpy` in each -- before it
falls back to the C module: **39-40 ms a call**, against 94 us for a
Python module already loaded. With the card mounted on the SDMMC
controller the radio shares, those stats crawl exactly while the radio
is joining, and `wifi.poll()` did two of them a frame for the length of
the join: the boot ran at 7 fps for two and a half seconds, which is
the length of the startup screen. From the prompt, with the join long
over, the same splash measured 60.

**`tulip._cache_builtins()` is the fix**, first thing in boot: the
nineteen C modules anything here imports go into `sys.modules`, so the
search never runs again. A cache rather than a sweep, because
function-local imports are all over this tree (`import os` in twenty
places in tulip.py alone) and in every World app, and the next one
written would bring it back. wifi.py imports `time` at module level
as well, since the one in its frame path was the case that was found.

Two readings exist for the next time something is slow once, at boot:

- **`tulip.boot_frames`**, the first 400 frames stage by stage
  (surfer.tick, splash, mouse, midi+synth, wifi, bt, clock, task, net,
  the rest, ui.tick), always on because what the boot does happens
  before anybody can type `tulip.profile = ...`. Read it over the
  serial mirror after a hard reset.
- **`splash.frame_log()`**, the last splash's own frames: the interval
  since the previous tick and how long its own tick took, which is
  what said the stutter was not the splash's.

The launcher's warm-up scan (`ui.warm_launcher`, started 1.5 s after
boot) also waits for the splash to finish now: its first step lists
the drawer, half a second on a mounted card, and every step after it
reads a file at 23-40 ms, stepped under the splash.

## The startup sting, and the bench it is designed on

`python/stings.py` is what Tulip 2 will play as it comes up, in place
of amy's C `startup_bleep` (two sine notes, 220 and 440 Hz, 150 ms
apart): a SHORT RISING FIGURE WITH A LONG TAIL -- the Windows 95
sound's shape -- made of friend's own palette, the Juno chime and bell
patches its wait music is built from, over a pad, through a reverb the
tail can live in. It is PURE: a sting is a dict of parameters in their
own units (a MIDI note, milliseconds, a level), `plan()` turns one into
timed note events plus the length they span, `fx()` says what goes on
the bus, and `PRESETS` holds the examples. Three callers and none may
import another: `apps/sting.py` (the designer), `tools/sting_render.py`
(the same presets to WAV through the CPython amy package, so a
candidate can be heard on a phone from a chat), and -- once a winner is
chosen -- tulip.py's boot, through synth.py. Keeping the plan out of
the app is what lets the boot play exactly what the bench auditioned.

`sting` is the bench, in the launcher's Dev folder: a knob for every
parameter in rack's shape, a dropdown for each of the three tables
(chord shape, bell patch, pad patch), the presets as buttons, PLAY,
`random` and `print` -- which writes the dict as a PRESETS line to
paste in. The figure plays through the C sequencer from ONE reading of
`synth.soon()`, every note at `ms_ticks()` of its offset, on the app's
own bus, so the reverb knob here touches nothing else on the machine.
A preset or a throw is applied from `frame()`, since it rewrites the
knob whose handler may be running. The parameters persist through
appdata; `space` plays, `1`..`6` are the presets, `r` throws.

**AND THE STARTUP SCREEN IS `python/splash.py`**, drawn IN TIME WITH
the sting: from black, the tulip's outline draws itself in, a pale
line on the black, left petal, right petal, centre, over the first two
notes; then the petals fill, each appearing on a note with its colour
spinning round the wheel and slowing until it settles on its own
purple as the last note lands; a beat of stillness; and the whole
thing crossfades into the REPL already up underneath as the tail dies.
The picture is the app icon's, redrawn with surfer's shape API from
the same three bezier paths tools/gen_icon.py draws the .icns from --
the numbers are COPIED (gen_icon is a CPython tool), so change both.
Four things in it are the design rather than detail:

- **Six A8 masks, six sprites, in the icon's paint order** (outline
  then fill, per petal). A mask's colour is its image's `.tint`, so
  spinning a petal's hue is a tint write and a `damage()` a frame and
  no pixel is redrawn; the outline draws in by APPENDING a few `lines`
  segments a frame (coverage is additive in a mask, nothing is
  cleared); the crossfade is `.opacity` on ONE ARGB copy of the tulip
  (the six masks blitted together over nothing as the fade begins --
  six sprites fading separately showed their overlaps through each
  other half way down, which read as a solid piece going first) while
  the black RECT under it walks its colour to the console's
  background (`bg=`, passed by whoever starts it). ON THE P4 THAT RECT
  IS THE FRAME BUDGET: a fading full-screen copy of the whole screen
  was tried first and left nothing opaque over the console, so every
  frame of the fade repainted the entire textgrid beneath it before
  the blend -- 70 to 150 ms a frame, measured through `tulip.profile`
  over the serial mirror. The REPL's text and the task bar appear when
  the rect goes, one frame at the end. Each layer's image is its
  petal's BOUNDING BOX, not the logo's square (a damage repaints the
  node and a blend costs its pixels), and the composite is made in the
  stillness after the pen finishes -- a 400 ms stall of six per-pixel
  blits on the P4, invisible on a picture nothing is moving in, where
  at the first frame of the fade it was a hitch. The mouse pointer is
  hidden while a splash is up (`_mouse_tick` asks `splash.running()`).
  The petals are updated ONE A FRAME, round robin: three repainting in
  one frame is a dirty rect the size of the logo and six blends over
  it, which just missed the vsync on the P4X (a third of the spin's
  frames at 25 ms); and the fade's rect colour is written only when
  its RGB565 value moves, since a recolour dirties the whole screen.
  What is left on the board is the fade's own blend at ~25 ms a frame,
  which a dissolve has no motion to show. The pen is PALE, not the icon's ink: on a black
  screen a near-black outline is a pen drawing nothing, which the
  first run showed as three fills with gaps between them.
- **The black is a RECT, and a sprite scales to 16x at most.** It was
  a 16 px image scaled to the screen (covered a 256 px corner), then
  128 px scaled 9x -- which on the P4 STUTTERED: a scaled sprite is
  re-scaled whole for every dirty rect over it, so every petal that
  changed colour cost a re-scale of the black beneath it. A rect is a
  fill per dirty rect and needs no opacity, since the fade hides it
  behind the baked copy. And nothing is written to a node whose look
  did not change -- a tint plus `damage()` is a repaint of the whole
  petal, and the first cut repainted all three every frame for the
  rest of the show.
- **The timeline is read off `stings.plan()`'s onsets**, so every
  preset gets a splash that keeps time with it; the colours settle on
  the LAST NOTE'S ONSET, not the end of the hold (they spun on through
  the hold until that was fixed). The CENTRE petal fills first: the
  side petals' inner edges run under it, so a side filled before the
  centre shows a flat cut where the centre will be. After the settle
  the pen comes back for the side petals' TOPS -- their inner edges
  from the tip to where they tuck under the centre's ink, found by a
  point-in-polygon walk -- so the finished logo is outlined all round. The clock is `time.ticks_ms`, and
  the sting is written into the C sequencer from one `synth.soon()`
  the same instant, so the two cannot drift over five seconds.
- **It lives on the ROOT, over the task bar**, ui.alert's shape, and
  a tap skips to the crossfade. tulip.py starts it right after the
  REPL is up and ticks it after `surfer.tick()`; `splash` and
  `stings` are frozen on every target. The C `startup_bleep` is OFF
  in both drivers now (web never had it): the sting is the proof that
  wired audio works, and it is a preference (settings, Startup).

**ON THE WEB A PLAY BUTTON STARTS IT.** A browser starts audio
suspended until a gesture, so a sting played at boot was simply lost.
tulip.py does not call `boot_splash()` on webassembly; the page holds a
black sheet with a big play button over the machine (`#play` in
index.html), shown once `import tulip` has returned, and its click
resumes the audio FIRST and then runs `tulip.boot_splash()` -- the order
that makes the sting audible. The splash begins from black, so lifting
the sheet off it is seamless. Enter or space presses it; `?play=0`
skips it for an embed. `make test-web` dispatches its events on
elements rather than at coordinates, so the sheet is not in its way.

**Two prefs, `boot_sound` and `boot_screen`, both on**, as two
checkboxes on settings' own Startup category, with a `try it`. The splash is
NEVER started under the headless harness (tulip.py checks
`SURF_REPL_FEED`): a test reading the framebuffer at frame 10 must not
find a black screen with a tulip on it. `TULIP_SPLASH=1` forces it
there, which is how it was photographed, and `=0` skips it anywhere.
The sting app's `splash` button (and `s`) runs the whole startup over
the app with the current parameters, through splash's own synths.

**A STING'S LEVEL IS SET ON THE DEVICE, NOT OFF THE WAV.** min9
chimes at level 2.4 rendered to a 0.49 peak through the CPython amy and
CRACKLED on the P4X at the same moment every boot, its fourth and fifth
notes. Measured over the serial mirror (`c_amy.levels()` every frame
through `tulip.profile`, beside `blocks()` against the clock): the
render kept up to within 2 ms with no overloads, and the peak was
0.58-0.76 -- against a 0.3 sine reading 0.149 at the same tap and amy's
soft clipper bending at 0.45. The device played it about 1.5x hotter
than the offline render. Level 1.2 peaks at 0.36 and is clean. Check a
new STARTUP sting the same way before shipping it.

Three things the first renders settled, so nobody re-finds them:

- **Three of the obvious Juno patches are SILENT** through amy
  1.2.162 -- High Bells (116), Toy Rhodes (109) and Orchestral Pad (74)
  render exact zeros for a held note -- and are out of the palette. A
  dropdown entry that plays nothing is worse than one fewer.
- **Space Chimes and Pluck Bell are a tenth of Ping Bell's peak**, so
  the sting's bus `level` runs to 3.0, not 1.0 (amy's volume takes it),
  and every preset's level is calibrated to a ~0.5 peak offline: eno
  and dawn sit at 0.4, chimes and friend at 3.0.
- **The CPython amy package wants `import amy` BEFORE python/ is on
  the path.** Its package does `import tulip` looking for a C API, and
  with python/ first that name is tulip.py, which boots a machine (the
  `import tulip` section below); the render tool orders its imports
  for that and says so.

## synth.py — who owns which AMY number

AMY's numbers are GLOBAL. `amy.send(synth=5, ...)` reconfigures synth 5
for the whole machine, and this repo's whole point is that several apps
are alive at once. With the numbers written in by hand that bet was
already lost: gamma9001 wrote sequencer tags 0..127 and parallax's song
wrote 100+, so running both wiped out half a drum pattern.

`python/synth.py` hands them out. Three pools, because a real app needs
all three, and a `Group` is one app's holdings under one name:

```python
snd  = synth.Group("parallax")
bass = snd.Synth(polyphony=2, patch=1)   # an AMY instrument
oscs = snd.Oscs(7)                       # raw oscillators
song = snd.Seq(114)                      # sequencer slots ("tags")

class Parallax(ui.App):
    def activate(self):     snd.unmute()
    def deactivate(self):   snd.mute()
    def closing(self):      snd.release()
```

Those three hooks are the point, and `unmute` really is the mirror of
`mute`: **Seq remembers every event it wrote** and puts it back, **Oscs
accumulates** what each osc has been told (parallax's engine is one
`wave=NOISE, freq, filter_type, resonance` at startup and then
`filter_freq, vel` every frame — the merge is what makes restoring it
possible), Synth restores its level. The teardown/rebuild asymmetry
above is now unwritable.

Where the numbers come from, and why:

| | range | why |
|---|---|---|
| synths | **17+** | 0/1/2/10 are AMY's `default_synths`, and `amy_midi.c` routes MIDI channel *n* straight at synth *n* — an allocator handing out 5 would answer to a plugged-in keyboard. This is also why `voices.py` (which IS a MIDI-channel keyboard) needs no port |
| oscs | **amy's own** | nothing hands out a raw osc number any more: an `Oscs(n)` block is an AMY synth underneath (`num_voices=1, oscs_per_voice=n`, no patch — amy's documented reserve-without-configuring shape) and a send is `synth=N, osc=i`, i relative to the voice. amy places the physical oscs itself, so its allocator and synth.py cannot disagree about who owns one — the old top-down carve of the pool's far end was a bet, not a contract |
| slots | **0+, contiguous** | 1024 (amy's default is 256; the drivers raise it) |
| buses | **1..15, one per TAG** | 16 (amy's default is 4; the drivers raise it). Bus 0 is the machine's shared default — REPL sends, the default synths, a plugged-in MIDI keyboard, adopted synths. Keyed by NAME so an app restart reuses its bus instead of leaking one per cycle; lowest number first, because amy's per-block sweep runs 0 up to the highest bus ever touched. Pool dry: one printed complaint and the app plays through bus 0 |

**A GROUP'S NAME IS AN IDENTITY, SO A SECOND LIVE ONE IS NUMBERED** —
`friend`, `friend 2`, the way the task bar de-duplicates a second
`edit`. `release_tag` hands back everything in the registry under a
name, which is exactly right for one app quitting and catastrophic for
the second copy of a MULTI one: two friends both allocated under
"friend", so closing either released the OTHER's synths and freed the
bus they were sharing. Reported from the desktop as a friend that was
playing music dying with `ValueError: synth was released` the moment its
twin in the next window was closed — a crash in the app that did
nothing, caused by the one that went away.

It is a LIVE-name check rather than a counter, which is what keeps the
rule above working: a name goes free when its group is released, so an
app that quits and restarts finds its own name and takes its own bus
back instead of leaking one per cycle. Both halves are in
`make test-synth`.

**AND QUIT NOW SWEEPS WHAT THE APP FORGOT.** `closing: snd.release()`
is still how an app should be written — and the machine no longer
depends on every app being written that way. face_ball off World is
what forced it: a Group released faithfully in `closing`, and beside it
two bare `synth.DrumHitSynth(n)` that landed under "untagged" — which
no `Group.release()` can ever reach — so every quit left two synths,
two voices and a bus standing in `report()`. The TAG is the app's own
label and the app can get it wrong, so the sweep needed a column the
app cannot touch: every allocation (and every Group) carries an
**OWNER**, stamped by the HOST with whichever app's code was running
when it was made — the crash handler's blame-the-app-on-screen rule,
applied to allocation. `synth.owner(name)` is the context setter and it
is HOST ONLY; the host holds it everywhere app code runs: `_launch`'s
import (under a placeholder the first screen built ADOPTS, because a
module-level `snd = synth.Group(...)` above the class is the documented
shape and happens before any screen exists — and a launch that ends
with nothing claiming its audio is swept in the launch's own finally,
since no quit is ever coming for it), `build()` (`App.__init__`), the
frame and timers (`ui.tick`), touch dispatch (`surfer.tick`, scoped
from tulip's tick), the activate/deactivate/closing hooks, `smoke()`'s
hand-driven frames (which tick()'s scope never sees), and a `Ticks`
handler (`tick_poll` runs each under its own owner). `UIScreen.quit`
then calls `synth.release_app(scr.name)` — AFTER the closing hook,
because a refused quit must sweep nothing, and netted, because a broken
sweep must not make an app unclosable, the closing hook's own lesson.
Three edges that are the design rather than caution:

- **The key is the BAR name, never the app's.** Two face_balls are
  "face_ball" and "face_ball 2", and sweeping the shared name would
  silence the instance that did nothing — `_unique_group`'s lesson,
  enforced one layer up.
- **The PROMPT owns nothing and is never swept.** The REPL never quits,
  and an experiment typed at it is nobody's to take away;
  `release_tag("untagged")` is still the by-hand broom.
- **A stray's bus goes back only when nothing else lives under its
  tag**, because "untagged" is shared and the prompt may be holding the
  same bus.

`make test-synth` drives the leaker shape — a group never released plus
a bare synth beside it, quit through the real `UIScreen.quit` — and the
two halves a name-based sweep gets wrong: the prompt's own synth
surviving the sweep, and the second instance of a twice-running app
keeping its sound when the first one quits.

**EVERY GROUP HOLDS A BUS, and per-app mixing hangs off it.** A Synth's
config send carries `bus=` and an Oscs block is routed at allocation,
so everything a tag plays lands on its own bus: `snd.volume(0.6)` is
that app's level in the final mix, `snd.fx(reverb=[...])` its own
reverb/chorus/echo/EQ (amy allocates an effect's delay lines only when
its level goes above 0, so fifteen idle buses cost mix buffers and
nothing else), and `snd.fade(ms, to)` a volume ramp SCHEDULED INTO THE
C SEQUENCER via `Seq.oneshot()` — no per-frame Python, keeps fading
backgrounded, which is what an exported beat with no frame of its own
needs. gamma9001's and pattern's FX racks and volume knobs aim their
own bus now; a released tag's bus goes back with its FX cleared on
reuse. The one thing that must NOT be moved onto a private bus is an
ADOPTED synth — it is shared, and routing it would drag every other
adopter's sound with it (`Adopted.bus` is None by construction).

**A DRUM KIT USED TO BE THE ONE HOLE IN THAT TABLE, and amy 1.2.133
closed it.** A kit (patch 384+, and 258) is not really an instrument —
it is a table of MIDI note commands, one per drum — and amy plays it by
routing the note back through the MIDI machinery to pick that table up
(`patches.c`, under `SYNTH_FLAGS_NOTES_VIA_MIDI`). It used to get there
by PACKING the synth number into a status byte:

```c
bytes[0] = 0x90 + (0x0F & (e->synth - 1));
```

which meant the note arrived at MIDI channel `((n - 1) & 15) + 1`, and
since `amy_midi.c` aims channel *n* at synth *n*, a kit only landed back
on **itself** for n in 1..16. Allocated numbers start at 17, so a kit on
one played somewhere else entirely: a kit on synth 19 printed `synth 3
not defined` three times and was silent, and one on synth **17 printed
nothing at all and quietly played AMY's default Juno** — much the worse
of the two, since it sounds like a patch that came out wrong rather than
like a bug, with no error anywhere to go looking for.

shorepine/amy#1073 passes `e->synth` through as the channel instead, and
sizes the mapping root lists to `max(16, config.max_synths)` rather than
`AMY_NUM_MIDI_CHANNELS + 1` — that second half matters, since a mapping
for synth 20 was previously rejected before it could ever be looked up.
So **a kit is now an ordinary patch on an ordinary Synth**, and several
apps can each hold their own. Measured against the new pin, rendering
offline: a kit on synth 20 sounds, 20 and 21 hold different kits at
once, synth 63 works and 64 is `out of range 0..64` (`max_synths` is
amy's default 64, which is what `_LIMITS["synths"]` reads).

Two things that measurement settled, both worth keeping:

- **`num_voices` is INERT on a kit** — the patch carries its own
  voices. `polyphony=1` and `polyphony=5` render byte-identically, and
  three drums at once sound under either. So `Synth`'s habit of
  attaching `num_voices` to the first send costs a kit nothing, and an
  app should ask for 1 rather than guessing at a drum count.
- **The error text changed with the fix**, which matters for anyone
  reading an old bug report: the old failure said `synth 4 not defined
  (get_flags)`, naming the channel it wrongly landed on; the surviving
  out-of-range failure says `instrument_number 64 is out of range
  0..64`.

**A KIT IS `synth.DrumSynth`, NOT a bare `Synth(patch=384)`** — and the
reason is a flags clobber found from the prompt. A kit carries the
flags that make it one INSIDE its patch string (`if3` — NOTES_VIA_MIDI
+ IGNORE_NOTE_OFFS), and amy applies an event's own `synth_flags`
AFTER the patch load (`patches_grab_synth_tier` runs after
`patches_load_patch` and `instrument_set_flags` overwrites). Since
synth.py started stating the no-warn bit on every reconfigure, a bare
`Synth(patch=384)` therefore loads the kit and then strips its flags:
`note=50` plays as the FIRST drum pitched down — a sound that reads as
a broken patch, not a bug. `DrumSynth(kit=n)` re-states the kit bits
on every reconfigure (its own flags OR'd with the caller's), takes a
kit index or a raw patch number alike (`384 + kit % 384`, 258 passing
through), and `set_kit()` changes kits live. tracker's kit columns and
parallax's song drums each hold their own now — kit columns are
INDEPENDENT, two columns can hold different kits, and the old
"sharing the kit with..." status line is gone with the sharing.
Nothing adopts channel 10 any more; `adopt()` itself survives for
sharing amy's standing synths, but which MIDI channel holds what —
per-channel patches, which channel is drums — is UNSETTLED until the
half-built voices app owns that wiring.

**AND `DrumHitSynth` IS THAT SHAPE WITH A NAME ON IT.** The paragraph
below describes the technique; the class is so that an app never has to
know it. It came out of a real app on World — Douglas's `probably`,
which wanted a sound per track, reached for a `DrumSynth`, and sent the
SAMPLE INDEX where the note goes:

```python
clap = snd.DrumHitSynth("TR-808 Clap")   # by name, or by preset number
clap.hit()                               # at the sample's own pitch
clap.hit(vel=0.8, pan=-0.4, pitch=-5)    # semitones off the root
clap.set_sample("909CLAP")               # live
clap.note()                              # the note, for a Seq event
```

**A KIT AND A SAMPLE ANSWER DIFFERENT QUESTIONS, and the question is
whether the NOTE picks the sound or the CHANNEL does.** A kit is one
instrument played by note — right for a keyboard or a MIDI file. A drum
machine is the other one: the channel picks the sound and the note, if
it means anything, means pitch. **A kit cannot do the second job**, and
not by omission: its note is spoken for, so a particular sample is not
askable for, and the kits between them reach only 96 of the 155.

That mistake is worth recording because it is silent and it reads as a
broken patch. A sample index IS a legal note, so nothing errors — it
plays a *different* drum, far below its root, and a sample below its
root is resampled SLOWER, which is lower and longer *together*.
Measured against his own backup, same kit: the GM open hat is 7350 Hz
and 0.51 s, and note=10 (the 808 open hat's preset) is 416 Hz and rings
past 4 s. Four octaves down and eight times as long — reported as
drums that sound "low pitch" and "reverby", with no reverb anywhere in
the app. Every pad also collapses onto much the same sound, and the
long tails stack up: peaks 0.92–0.99 against 0.29–0.40.

Three things the class exists to hold, none of which is obvious:

- **The wire string is gone.** `patch_string="v0w7p3Z"` is amy's patch
  language, and in an app it is a thing nobody can read, nobody can
  lint and everybody copies. `_patch()` builds it through
  `synth.patch()` — nothing in tulip2 writes an AMY number down, and
  `w7` for PCM is exactly that with the wire codes on top.
- **A SAMPLE HAS A ROOT AND IT IS NOT 60.** The library has **26
  different roots**, from 35 to 90 — `Tight HiHat` is 42. `hit()` uses
  the sample's own, so the default is the recording as it was made,
  and `pitch` is an offset from it rather than an absolute note.
- **An INT IS A PRESET, never a list index.** Both readings are
  plausible and their ranges overlap, so one of them had to be wrong
  loudly: a preset is amy's own number, it is what the catalogue
  stores, and it is what an app that saved a choice will have saved. A
  preset nothing has raises instead of landing on a neighbour. A STRING
  matches case-insensitively — exactly first, then as a unique
  substring, so `"clap"` finds one and `"hihat"` names the seven it
  matched rather than guessing.

**And the catalogue is READ, not copied.** `synth.drum_hits()`,
`drum_hit_banks()` and `drum_hit_info()` are the chooser's data —
Douglas's app carries 165 rows of `gamma_sounds.py` pasted into its own
source, which is 165 rows that stop matching the build the first time
amy's library changes. The table stays named `gamma_sounds` (the
generator, the manifest and ui.py's `_DATA_TAILS` all know it) even
though nothing about the data is gamma9001's; synth.py reads it
lazily rather than keeping a second copy.

`make test-synth` covers it at the WIRE level, which is where it earns
its keep: that the patch is one PCM osc at the right preset, that
`hit()` sends the sample's own root, that a repatch moves the root with
it, and that all three bad lookups raise.

**AND ONE SAMPLE CAN BE AN INSTRUMENT, which is what gamma9001 is now.**
Take a kit apart and each drum in it is one PCM osc — plus a note
command pointing at it. `Synth` takes `patch_string`, so that first half
on its own is a perfectly good patch:
`snd.Synth(polyphony=1, patch_string=synth.patch(dict(osc=0,
wave=amy.PCM, preset=3)))`
is an instrument whose sound IS the 808 clap, played with `note=root +
whatever`, and `pan`, `filter_freq` and `resonance` still ride the note
event. gamma9001's eight channels are eight of these.

That is the answer whenever the app wants a PARTICULAR sample rather
than whichever drum a kit happens to put on a note, and gamma9001 is the
case that proves the difference is real. Its sound chooser offers 155
samples; the seven kits between them expose **96** of those — the two
kits nobody wrote cover the Extras and Acoustic Percussion banks at all,
and 27 of the 44 Percussion sounds have no note command anywhere. Worse
for a drum machine specifically: **in a kit the NOTE picks the drum**,
so gamma9001's Pit knob (±24 semitones off the sample's own root) would
walk through 48 different drums instead of re-pitching one.

Two things measured while converting it, both worth not re-deriving:

- **`polyphony` buys a drum machine nothing.** A repeated note-on for
  the same note re-uses its voice, so four hits 60 ms apart render
  identically at `polyphony=1` and at `4` — a hi-hat chokes itself on a
  Synth exactly as it did on one osc. Ask for 1.
- **Changing the sample is one `patch_string` send**, and every
  sequencer event already written for that channel survives it: an
  event names the SYNTH, not the sound. gamma9001 still rewrites its
  steps on a sample change, but only because the new sample's ROOT note
  moved — not because the events knew what they were playing.

**A PATTERN HAS A LENGTH, AND IT IS THE PATTERN'S OWN.** The strip over
the pad columns is an orange capsule on a dim 16-step track, sharing the
columns' geometry (PAD_X/PAD_PITCH — one source, or its taps drift off
the pads they name): tap a column and the pattern loops there, 7 and 15
being the interesting ones, 16 the default and the maximum. Steps past
the length are DIMMED, NOT CLEARED — the state keeps, so lengthening
again is non-destructive — while their sequencer tags are deleted and
every kept event's period becomes `length * TICK`, which is what makes
the C sequencer loop short with no Python in the path; the playhead
wraps with the same arithmetic. Stored per pattern (`state["lengths"]`,
so a 7-long pattern 1 sits beside a 15-long pattern 2), carried by
copy/paste, reset by clear. The capsule is ONE image redrawn on change
— a rect cannot be resized (rally's note) and length changes at tap
rate, not frame rate — opaque over the background so "rounded" is just
drawing the background back. The strip is FIXED above the scrollview
rather than a row of it (chrome overlapping a fast_scroll view is
repaired at scroll rate), and it detaches with the rows when the
controls page is up, or it would peek through the gaps between that
page's panels.

**AND A BEAT CAN LEAVE THE APP ENTIRELY.** gamma9001's pattern page has
an `export` button — a name and a folder, pixie's Save As shape down to
the armed overwrite — and what it writes is a self-contained MODULE:
drop `beats.py` in a game's folder, `import beats; beats.start()` in
`build()`, `beats.pattern(3)` to switch, `stop()`, `release()` on quit.
`update()` exists for VISUALS (the current step, None while stopped);
sound needs no per-frame call, because the pattern rides AMY's C
sequencer like everything else here. Four decisions in the file it
writes:

- **It allocates through synth.py under its own `__name__`**, so it
  plays beside gamma9001 itself, or two exports play beside each other.
  Import allocates NOTHING — `start()` does — so a game that ships a
  beat it never plays pays nothing for it.
- **Only patterns with a lit step go out, and only the channels those
  patterns use** — an importer should not pay eight synths for a kick
  and a hat. Pattern keys are the UI's 1-based button numbers, so what
  the pattern page shows is what a game passes to `pattern()`. Each
  pattern's LENGTH rides with it (`LENGTHS = {3: 7}`, 16 where
  unlisted); the rows keep all 16 steps of state and the module plays
  only the first `length` of them, on the short loop — gamma9001's own
  non-destructive rule, surviving the export.
- **A whole beat is at most 16 slots — one per STEP, not per pad**:
  every channel hitting a tick rides one tag as `set_many()` payload,
  which is the case that API was added for.
- **The FX rack stays home, and the beat gets a bus of its own.** The
  rack's settings belong to gamma's bus and do not ride the file; the
  exported module's Group holds a fresh bus, so `volume()`, the fades
  and any effects an importer sets are the BEAT's and touch nothing
  else — the game's sfx included. BPM does travel — `start()` asserts
  it, and `start(tempo=False)` is the opt-out for a game that adopts
  the machine's clock instead.
- **`start()` PHASE-SHIFTS onto the running clock and never sends
  `RESET_TIMEBASE`.** The reset used to rewind every clock amy has
  from the calling thread while the render thread read them, and once
  the machine had been up a few seconds it smeared the pattern into a
  continuous roll for a second or more — reported from the bench as
  "an oscillating tone instead of the beat", and it looked like a
  which-folder bug because the two sessions differed only in seconds
  of uptime (typing `cd(...)` first was the whole difference). THAT
  RACE IS FIXED (1.2.146), and the rule stands on its other leg: the
  bar is shared, so rewinding it is right for the app that asked and
  wrong for everyone else still playing. So the
  events are written at `tick + _phase` where `_phase` is
  `synth.downbeat()` at start: alone that is "the bar starts now" (two
  ticks of lead), beside music already playing it adopts the standing
  anchor so the beat comes in on the shared bar, and the machine's bar
  is nobody's to rewind. `update()` subtracts the same phase. Every
  transport on the machine starts this way now; nothing sends the
  reset any more; see synth.send()'s note.

**THE EXPORTED RUNTIME LIVES IN `python/beatexport.py`**, shared by
gamma9001 and pattern — both buttons write the same API and splice the
same template text (PRELUDE, an app-shaped `_setup`/`pattern` middle —
DRUM_BODY or ROLL_BODY — and TAIL), so the two exporters cannot drift
the way the four file pickers did. The surface grew with the buses:
`start(n, tempo=True, fade_in=ms)` / `pattern(n)` /
`transpose(steps)` (live — sounding notes are cut rather than left
holding a pitch whose note-off moved) / `volume(v)` (the beat's own
bus) / `fade_out(ms)` (scheduled into the C sequencer, so it keeps
fading backgrounded; the quieting parks on task.py's machine timer,
guarded so a start() that got there first wins) / `stop()` /
`update()` / `release()`. The exported file still imports only synth
(and task, lazily): the runtime is TEMPLATE TEXT, not an import, so a
beats.py travels through World whole.

`make test-gamma-export` imports what the panel wrote and plays it
beside the app — the new API and the downbeat adoption included.
tracker and tb303 want the same button eventually; beatexport is where
their middles go when they get it.

### A PATCH LOAD PUTS ITS OWN EFFECTS ON THE GROUP'S BUS

**Every Group holds one bus, `_bus_for` clears that bus's rack the
moment it is allocated — and a PATCH LOAD afterwards puts the patch's
effects back.** Juno patch 0 carries chorus at level 1, so an app that
loads it has chorus on everything else sharing that bus: its drum hits,
its coin, its raw oscillators.

Reported from World twice, and dismissed by me twice, which is the part
worth recording. face_ball has

```python
snd = synth.Group("face_ball")
snd.fx(chorus=[0])                  # at IMPORT
...
self.theme = snd.Synth(polyphony=1, patch=0)     # in build(), LATER
```

and the author's own comments read `# this has no effect!` on the first
line and `# this werks!` on the same call made from inside a sound
constructed later. Both observations were exactly right and the reason
is ORDER: the `fx` runs before the patch, and the patch undoes it; the
later call runs after. Read back off amy: a bus with a plain sine on it
answers `k0`, the same bus with a `Synth(patch=0)` beside it answers
`k1`, and clearing it after the patch answers `k0` again.

**THE FIX IS TWO GROUPS, not an ordering rule.** A Group is one bus, so
a second Group is a second bus:

```python
snd = synth.Group("face_ball")          # theme, hat: patched instruments
sfx = synth.Group("face_ball sfx")      # slimes, coin, drums: dry
```

The Juno keeps the chorus its patch asks for, everything else stays
dry, and nothing depends on what was called when. Buses are 1..15, so a
couple per app costs nothing, and **both are swept at quit whether or
not `closing()` releases them** — the sweep is by the app that
allocated them (`release_app`, stamped by the host), not by group name.
Verified: an app that released only one still left `buses 0/15`.

Clearing the rack after the patches works too and is blunt — it also
strips the Juno's chorus, which is part of how that patch is meant to
sound.

**AND YOU CAN NOW ASK AMY RATHER THAN ASSUMING.** `c_amy.get_synth_commands`
was a STUB on every target — `return mp_obj_new_list(0, NULL); /* patch
capture: not wired yet */` — so `amy.get_synth_commands()` worked under
CPython amy and answered `''` on every Tulip, which is why an argument
about whether anything was adding chorus could not be settled on the
machine. It is wired to amy's own `yield_synth_commands` iterator now
(desktop and P4; **web still has no such binding**, where these answer
empty and `fx_level` is None).

```python
synth.amy_state(n)    # every command amy holds for a synth
synth.bus_line(n)     # 'y1V1x0,0,0M0,500,,0,0k0,320,0.5,0.5h0,...'
synth.fx_level(n)     # 0.0 / 1.0 -- chorus; 'h' reverb, 'M' echo
```

**A READ NEEDS A RENDERED BLOCK FIRST**, and that is what made this take
so long: amy applies messages through its delta queue at render time, so
reading the bus in the same breath as configuring it returns the state
BEFORE the change. I read it that way, saw `k0`, and concluded twice that
no chorus was being added. A test that does not let the system act
confirms whatever you already believed.

### Scheduling a sound, without the boilerplate

Three calls, and they exist because every app that wanted a sound
EFFECT — a coin, a laser, a door — was writing the same three pieces of
arithmetic by hand:

```python
class Coin(synth.Synth):                 # DrumHitSynth's shape exactly
    def __init__(self, tag=None):
        super().__init__(polyphony=1, tag=tag,
                         patch_string=synth.patch(dict(osc=0,
                                                       wave=amy.PULSE)))

    def play(self, vel=0.6, gap_ms=45):
        t = synth.soon()
        self.send(note=83, vel=vel, ticks=t)
        self.send(note=88, vel=vel, ticks=t + synth.ms_ticks(gap_ms))
```

- **`synth.soon(offset=0)` — the earliest tick a write can land on.**
  `ticks=` is ABSOLUTE; there is no relative form, so relative-to-now
  was `seq_tick() + _LEAD` written out at every call site, six of them
  in synth.py alone. **An event written AT the current tick is silently
  dropped** — amy plays an OVERDUE tick immediately, but the tick you
  are standing on is spent — so getting this wrong costs a note with no
  error anywhere. Measured offline, on a two-note effect whose second
  note is four ticks after the first: `+0` loses the FIRST note and
  plays only the second, `+1` plays both, `+2` plays both with a tick
  of margin. It is not `next_seq_tick()`, because `+1` is the answer
  that barely works and the name would be a lie the day the margin
  moves; and the margin is `_LEAD`, the number downbeat(), Ticks and
  Seq already clamp to, because two answers to one question is how they
  start disagreeing. **Read the clock ONCE and add to it** — two calls
  can land either side of a tick and reorder the events.
- **`synth.ms_ticks(ms)` is public now.** Ticks are MUSICAL: 48 PPQ at
  108 BPM is 86.4 a second, so four of them is 46 ms at 108 and 25 ms
  at 200. Right for a fade, which should stay glued to the pattern it
  is fading, and a trap for an effect, which should sound the same
  whatever the game's tempo is doing — so an effect asks in
  milliseconds at the moment it plays rather than storing a tick count
  somebody chose at one tempo.
- **`synth.patch(*msgs)` builds a patch from KEYWORDS.** `amy.message()`
  already formats one message; this joins them, which is the only part
  that was missing. An app should never contain `"v0w1Z"` — `w1` is a
  magic number for PULSE and the day amy renumbers a wave every
  hand-written patch is quietly a different sound. Built once, at
  construction or on a sample change: `amy.message()` is ~550 us on the
  P4X, nothing on a button press and real per note.

**A FIRE-AND-FORGET EFFECT NEEDS NO TAG, so it costs no sequencer
slot.** Omitting `tag` puts the event in amy's anonymous pool: it still
fires, it is just not cancellable. That is what an effect wants —
a `Seq` block would spend a slot per bleep out of the machine's 1024
and need a ring to reuse them. Reach for `Seq.oneshot` only when the
sound has to be cancellable.

**...WHICH MEANS THE SYNTH HAS TO OUTLIVE ITS OWN TAIL, and forgetting
that is the second thing a World app has taught this module.** Not
cancellable cuts both ways: `release()` un-defines the synth in amy
(`num_voices=0`), so an event already written for a later tick arrives
to find nothing there and prints five lines — `get_flags` three times,
`voice_for_event`, `noteon_delay` — because a note reads all three off
the instrument. face_ball allocated a coin sound PER BALL, whose last
`ticks=` landed 215 ms out, and destroyed the ball on a 200 ms timer:
every coin it played orphaned its own note-off by fifteen milliseconds.

On a laptop that is noise; the sound had already played and the lost
note-off would have stopped a synth that is gone anyway. **On the
device it is an audible dropout**, `_NO_NOTE_WARN`'s own reason — the
prints leave through a 115200 UART from inside the audio path, ~4 ms a
line against a block under 3 ms long — and the flag cannot save you here,
because reading it is one of the three things that fails.

The fix is almost never a longer-lived allocation, it is **one fewer**:
a sound effect is not a per-object resource, it is an instrument the
APP owns and anything plays, which also stops an allocate/release cycle
per object. `polyphony=1` is right for it — a repeated note-on reuses
its voice, so two callers overlapping choke each other exactly the way
one instrument should. Where an effect really does belong to one
object, delay the release past the tail (`self.ui.after(400,
snd.release)`) rather than shortening the sound.

Other pieces:

- `synth.adopt(n)` **shares** one of AMY's standing synths. No app
  adopts one today — tracker and parallax held channel 10 this way
  until their kits became their own DrumSynths. Registered like
  anything else so `report()` and `mute()` see it, but `release()`
  only lets go, and `mute()` is all-notes-off *without*
  `synth_level=0`, because a level is a persistent property of a synth
  we are only borrowing.
- `Synth(polyphony=n)` with **no patch** reserves the number and sends
  nothing, which is right — but it means AMY has never heard of that
  number, so an `all_off()` on it prints `synth 20 not defined`. Check
  `.configured` before silencing a synth that may never have played.
- `synth.send(...)` is for what genuinely IS machine-wide — tempo and
  `sequencer_run`. Not allocated, just passed through. An app that
  changes one owns putting it back on activate. REVERB AND VOLUME ARE
  NOT ON THAT LIST ANY MORE: effects and mixdown are per-bus in amy
  now (1.2.131), so an app's rack goes through `Group.fx()` and its
  level through `Group.volume()`. A bare `send(volume=x)` means the
  MASTER — synth.py remembers it and applies master × each group's own
  volume to every bus, which is what keeps settings' knob a whole-
  machine knob without flattening the per-app levels under it.
- `Oscs(n, oneshot=True)` for a run that RETRIGGERS rather than sustains.
  Nothing is remembered, so unmute stays quiet instead of playing one
  phantom hit of whatever was last tapped. **No app uses it today** —
  gamma9001's drum hits were the case it was written for, and they are
  eight Synths now (below) — but it is what a PCM one-shot run wants and
  it is the half of Oscs that a standing voice like tb303's is not.
- **Every user of synth has an AMY now, and the no-AMY degradation path
  is GONE** — every target ships the binding, and a machine that
  allocates happily while silently making no sound was a worse failure
  than the ImportError that now says so. `synth.live()` survives as an
  always-True shim because shipped apps and World downloads still call
  it as a gate (`SND = synth.live()`), and `synth.amy` is still how an
  app names `amy.PCM` without importing amy itself.
- **AMY'S OVERLOAD FAILSAFE IS REPORTED AND UNDONE.** amy's own brake
  (api.c: a smoothed render load at or above 0.98 for 250 ms) frees
  every osc, forgets every instrument, clears every bus, wipes the
  sequencer and plays a descending doot, so too much polyphony costs a
  reset rather than a hung machine -- the frame loop starves first and
  recovers the moment the chord lifts, ^Q and the bar included. Until
  2026-09-16 that reset was SILENT on the Python side: every Seq still
  remembered its pattern and every Synth its patch, playing into a
  synth that held neither. `drivers/audio_tap.h` chains
  `amy_external_overload_hook` into a counter, `c_amy.overloads()`
  reads it, and `synth.overload_poll()` in the host tick puts the
  registry back on a change -- instruments first (every event names
  one, through `send()` so a DrumSynth re-states its kit flags), then
  Oscs blocks and their accumulated state, then every Seq's wires, then
  Ticks re-anchored, then the bus volumes amy set back to 1.0 -- and
  prints one line on the console. A Group's FX rack does not come back
  (only the fact of one is remembered) and neither do amy's own default
  synths. `make test-synth` drives `resync()` against the wires each
  object sent to become real; the desktop cannot trip the real thing
  (amy_overload_check lives in its ESP32 render loop), so it was
  tripped on the P4X with the threshold at 0.05 and a Seq's note
  audible on the far side.
- `synth.report()` prints who holds what. `synth.reset()` runs at boot,
  which is what makes a SOFT RESET clean: Ctrl-D throws away every Python
  object, so the registry comes back empty while AMY — in C — still holds
  the last session's setup.

Measured with both apps up (`make test-synth`): gamma9001 slots 0..127
and oscs 1016..1023, parallax synths 17/18/19 + adopted 10, slots
128..241 (114, the same count as before) and oscs 1009..1015. No
overlap; the switch cycle deletes 114 and writes back exactly 114.
(Those OSC NUMBERS describe the old top-down carve and cannot recur —
an Oscs block sits on a synth number now and amy places its oscs — but
the overlap and symmetry properties are unchanged and still asserted.)

**Those osc numbers are gamma9001's OLD shape** and the paragraph is
kept as it was last measured. It now holds eight SYNTHS (one per
channel, each patched to its sample) and no oscs at all, so parallax's
synths move up behind it — and parallax's drums are a fourth ALLOCATED
synth now (a DrumSynth) rather than an adoption of 10. Expected, not
yet re-measured, and the reason the assertions in `test_synth.py` are
about OVERLAP and pool bounds rather than about particular numbers.
Re-run it and rewrite this paragraph with what it says.

**Pool sizes are identical on device and desktop** — 1024 oscs, 192
voices, set in both `drivers/amy_p4.c` and `drivers/amy_desktop.c`
rather than taking amy's own S3-sized defaults (250/64) on the mac.
An app allocating through synth.py has to get the same answer on a
laptop as on the board, or "it worked on the mac" means nothing: this is
exactly how parallax's hardcoded raw oscs at 900 were fine on the P4 and
off the end of the pool here. 192 voices is sized to the OSC pool, not
to any limit of amy's — a voice costs `oscs_per_voice` oscs, so 1024 run
dry around 204 Juno voices. (It was capped at 255 by amy's `uint8_t`
`osc_to_voice` map until shorepine/amy#977 widened it; the ceiling is now
65535 and the number here is purely a tuning choice.)
`c_amy.limits()` reports the running values; synth.py reads it once.

### The block is 64 samples, and it is chosen in BITS by the build

**64 since 2026-09-16, 128 for the week before that, 256 before 2026-09-09.**
The sweep that priced it is in BENCH.md 2026-09-16: each halving costs
about eight Juno voices at the render's ceiling (36, 28, 20) and at the
frame-rate knee (24, 20, 16), and buys a block of 5.8, 2.9, 1.45 ms of
latency. 64 is the latency end of that trade, chosen to live with for
now; the numbers below the table were taken at 128 and are marked.

`BLOCK_SIZE_BITS=6` — amy's compile-time knob since 1.2.164
(shorepine/amy#1152: the block is a power of two because amy's per-block
amplitude and pan ramps are SHIFTS, so the host names the exponent, not
the count). Left alone amy is 8, a 256-sample block, which is what every
number in this file was measured against until 2026-09-09. It is
**one flag at four places**, and all four must agree for the pools'
reason — an app has to get the same latency in a tab as on a laptop as
on the board:

| | |
|---|---|
| desktop | `bindings/tulip2/micropython.mk`, beside GAMMA9001 |
| device | `micropython.cmake`, in the INTERFACE definitions |
| web ARCHIVE | `AMY_WEB_CFLAGS` in the Makefile |
| web c_amy | the web branch of `micropython.mk` — `amy_web.c` and `audio_tap.h` size buffers off `AMY_BLOCK_SIZE`, so a usermod built for a different block than the archive it links reads `amy_out_block` short or long, silently |

A block is 1.45 ms at 44100 now, 689 of them a second. What that costs
and what it moved, each of which was an assumption somewhere:

- **`c_amy.limits()["block"]` reports it**, on all three drivers, and
  is the only honest answer: the frozen `amy` package carries a
  GENERATED `constants.py` that says `AMY_BLOCK_SIZE=256` whatever the
  build was given, and `amy.render()` counts blocks with it. synth.py
  writes the reported value over that constant at import. Anything in
  Python that turns `c_amy.blocks()` into time asks `limits()`;
  audioview divided by a literal 256 and would have scrolled ten
  seconds of audio across the pane in five.
- **The audio tap is a 256-sample WINDOW, not a block.** `TAP_N` was
  `AMY_BLOCK_SIZE`, the same number right up until it was not: a scope
  with half the points, a spectrum with twice the bin width, and
  audioview asking `scope(256)` and drawing 128 answers across half the
  pane. The window is the DISPLAY's number, so it is fixed and the block
  slides through it — a memmove per block on the audio thread. On web,
  where no hook fires and each accessor grabs for itself, a grab that
  APPENDS has to be deduplicated per block or three accessors in a
  frame stack the same block three times; `amy_sysclock()` is the tell.
- **The NES ring target is 2048 SAMPLES**, where it was
  `8 * AMY_BLOCK_SIZE`: a depth chosen against a 31 ms worst frame that
  halved to 23 ms with the block would have put the hole back for one
  frame in ten with nothing in that file changed. A depth is a time.
- **The P4's CV scan** paces on `AMY_BLOCK_SIZE` ticks; at 250 Hz that
  rounds to the one-tick floor it already clamps to, so it scans every
  4 ms rather than every block. Fine — CV is not audio.
- **MEASURED ON THE GLASS, ONCE, UNDER LOAD — see BENCH.md 2026-09-15.**
  `run("amyload")` (worldapps/amyload.py; on TULIP WORLD now) bounces
  a 320x320 ARGB sprite while a Juno chord steps up four voices at a
  time and takes render load, blocks/s against the wall, CPU per core
  and the host frame's split at every step. At 128 on the bench P4X:
  0.028 of load per Juno voice, the render behind at 36 voices — and
  the FRAME RATE under 90% of the panel from 16 voices, 13 fps at 28,
  because amy's render tasks preempt the MicroPython task on both
  cores. **The sweep is in BENCH.md 2026-09-16**: 256, 128 and 64 on
  the same board, and each halving costs about eight voices at both
  the render's ceiling (36, 28, 20) and the frame-rate knee (24, 20,
  16) -- the per-block fixed cost paid twice as often -- against a
  block of 5.8, 2.9 and 1.45 ms. 64 runs; the tick being longer than
  the block did not click.
- **The tick/audio relation is UNMEASURED, and both directions are risks.** The
  FreeRTOS tick table above was taken at 256; at 128 a 250 Hz tick
  (4 ms) is LONGER than the block, the relation that clicked at 100 Hz.
  amy's render is notification-driven and its one tick-paced path is
  the past-overload `vTaskDelay(1)`, so it is probably fine, but the
  mechanism of that cliff was never found. And a smaller block is twice
  the per-block fixed cost — on the P4, whose render is PSRAM-bound,
  that is worth a `render_load` look before believing the desktop.

### The sequencer is Tulip's: a common one, and one per app that asks

AMY has no sequencer any more. It plays a message at the time it is given;
repeats, tags, tempo and transport are `drivers/bus_seq.c`, **one sequencer
for every bus**, ticked from AMY's block-start hook on the render thread.
`ticks=` and `sequencer_run=` are our wire codes, taught to `amy.send()` by
synth.py and to the C map by tools/gen_amy_kwmap.py: keep the two in step.

- **`synth.common` is bus 0's**, and every Group is on it unless it says
  otherwise. Music apps belong there: gamma9001, pattern, tb303, tracker,
  cvnote, amyboard's sketches and exported beats.
- **`synth.Group(name, bpm=132)` has its own**, its bus's, for music that
  belongs to one app: parallax, acid, xmas. It never calls
  `synth.tempo(x)`, so opening it changes nobody's tempo. parallax used to
  set the machine to 132 every time it came on screen.
- **`snd.sequencer` is the one a Group is on**, and its Seq, Ticks and
  fade() with it. An app with its own must use `snd.sequencer.tick()`,
  `.soon()`, `.downbeat()` and `.ms_ticks()`: the module's functions are the
  common one's, and the tick numbers have nothing to do with each other.
- **`synth.sequencer_of(app)`** is what rack asks: the common one (exact
  tempo, cannot lead it), one of its own (exact tempo, can lead), or None
  (listen for it).
- **A bus gives its tempo up when it is HANDED OUT**, `_bus_for` sending
  `seq_tempo(b, 0)`, beside the effects it clears and for the same reason:
  C keeps both across an app's quit and across a Ctrl-D.
- Tags are handed out of one pool of 1024 whichever sequencer they are on
  (`BUS_SEQ_SLOTS`); C matches a tag within its bus. 2048 events in all.

`make test-bus-seq` is both halves in the real build; `make -C tests` is
the C against amy alone, and wants amy built with its own `make` first.

### A callback on the musical clock

`synth.Ticks` is for the app whose next note cannot be written down in
advance — a probability, a generative rule, a line being improvised.
`Seq` answers "play this pattern"; this answers "ask me what to play, in
time, for ever".

```python
self.ticks = snd.Ticks(self.schedule, ahead=48)   # 48 PPQ: a quarter note

def schedule(self, t0, t1):
    """every tick in [t0, t1) is still in the FUTURE — write into it"""
```

**THERE IS NO C IN IT, and the obvious move is the wrong one.** The
sequencer is ours now and could call out per tick, but it counts them in
`seq_block_start`, AMY's block-start hook, which is THE RENDER PATH. MicroPython is not
reentrant, so nothing there may touch the VM: it would have to be a ring
in C drained from the host tick, midi_q.h's shape. And having done that,
what the drain knows is "the tick count is now N" — which is exactly what
`seq_tick()` already returns, from the same counter, for free. **The hook
cannot buy accuracy the VM cannot reach.** So this is Python, and the
submodule, the three drivers and the QSTR rebuild are untouched.

**WHAT IT DOES BUY is where it is polled**: tulip.py's HOST tick, beside
midi and wifi and task, so it does not care which app is on screen. A
backgrounded app's `frame()` stops and its music does not — and now
neither does the code DECIDING that music. That is the one property an
app cannot build for itself, and it is the whole reason this is in the
machine rather than four lines in somebody's `frame()`.

**THE ONE DISCIPLINE: A HANDLER SCHEDULES, IT DOES NOT SOUND.** It is
called from the frame loop, so a `hit()` inside it lands with frame
jitter and you have rebuilt a hand-rolled clock with a better counter
behind it. It is handed a window that has NOT HAPPENED YET and is
expected to write into it — `Seq.oneshot(i, tick)` — where being early
by a frame or by ten costs nothing at all.

Four decisions, each of which the test either forced or deleted:

- **THE CATCH-UP POLICY IS THE FUTURE-CLAMP, and a cap for it is dead
  code.** The first cut had a tunable "hand over at most N windows at
  once"; `make test-ticks` showed it unreachable. `next` is always some
  earlier `now + ahead`, so a stall longer than `ahead` has ALREADY
  pushed it behind the playhead, where the never-schedule-into-the-past
  clamp takes it. A stall therefore loses the ticks it slept through by
  construction rather than by decision — which is what you want anyway.
  A sequencer that catches up stutters.
- **The window is CONTIGUOUS AND COVERED ONCE.** A slow frame hands over
  a wider window in ONE call rather than a burst of per-tick callbacks,
  because a handler that has to schedule a span wants the span. `fn(t0,
  t1)` and not `fn(tick)` is what makes that expressible.
- **`ahead` must exceed the write lead.** A lookahead shorter than
  `_LEAD` is not a lookahead — the event lands at or behind the tick it
  was written for — so the constructor raises rather than quietly
  scheduling into the past.
- **An exception drops the handler with one traceback**, midi.py's rule
  and for midi.py's reason: it runs in the host tick, so throwing sixty
  times a second buries the console and takes the frame. The app keeps
  running; only its scheduler is gone. It is an `_Alloc`, so `report()`,
  `mute()` (which pauses, and unmute RE-ANCHORS rather than covering the
  gap — a paused app owes nothing) and `Group.release()` all work.

**A LIVE HANDLER HOLDS THE SHARED BAR, and forgetting that was a real
bug rather than a hypothetical.** `_seq_playing()` — what `downbeat()`
asks before deciding it may restart the bar — used to mean "an unmuted
Seq holding events", and a Ticks app holds NO events by construction:
`oneshot` deliberately records nothing, since a replayed past one-shot
fires immediately. So probably_seq was invisible to it. Playing alone,
`downbeat()` re-anchored on every call; start gamma9001 over the top and
gamma took a fresh bar while probably kept the old one, and the two were
off each other's grid for good. **It looked right exactly half the
time** — probably starting over gamma adopted gamma's anchor correctly,
because gamma has events — which is what hid it. A live, unmuted Ticks
counts as playing now.

**What it is worth is visible in `probably_seq`**, douglas's probability
drum machine off World: it kept its own `time.ticks_ms()` clock, so it
stopped dead when backgrounded, was on no tempo, and let its rows drift
apart independently. Rewritten on `Ticks`, the dice are thrown a quarter
note ahead into one-shots and **the bookkeeping disappears** — the
version that used standing events had to track which cells were certain,
which were coin flips, and which rows needed rewriting when a
probability, a length or a sample changed; a lookahead means an edit
applies a quarter note later with no invalidation at all. The slot budget
goes with it: a tag per step per row is 600 of the machine's 1024 for a
6x100 grid, and a ring of one-shots is **72**.

## `import tulip` is a name amy also wants

amy's Python package resolves its C API at import with, in effect,
`try: import tulip except ImportError` — it means **tulipcc's** C module,
and getattrs `amy_send`, `amy_ticks_ms` and friends off whatever it
finds, preferring `c_amy`. What it finds on our `sys.path` is
`python/tulip.py`, an application entry point that BOOTS THE MACHINE
when imported. Two consequences, both fixed:

- **Never run `tulip.py` as a script.** As `__main__` the name `tulip`
  is still free, so amy's import re-executes the file and builds a
  second Tulip on top of the first — two consoles, two REPLs, and
  surfer's node pool exhausted before the app draws anything. The
  Makefile boots with `micropython -c 'import tulip'`, which is what
  device (`main.py`) and web already do; the name is then claimed before
  amy can claim it.
- **`synth.py` claims the name around its own `import amy`** and hands
  it straight back, so `import amy` from something that is *not* a
  running Tulip — a headless test, `micropython apps/parallax.py` — gets
  an inert stand-in instead of a boot. Every `amy_*` getattr on it comes
  back None, which is correct: `c_amy` supplies all of them.

This arrived with amy 1.2.94 (its resolver used to be inside an
`except AttributeError` that never fired when `c_amy` was present).

## Scrollbars

One surfer widget, two units left. `surfer.scrollbar(x, y, len)` takes
`set_range(total, visible, pos)` and reports a dragged position through
`.callback`; it hides itself when there is nothing to scroll. The editor
feeds it lines of the document (tulip-pye calls `io_device.on_view` after
each redraw, a TULIP hook upstream has no), and gamma9001's sound chooser
pixels of scrollview offset. Each polls once a frame to stay in step,
because the underlying thing can also be moved directly — paging in the
editor, flicking the list.

**A bar is OPT-IN and is NOT free — do not put a full-height one over a
fast-scrolled view.** Nothing in surfer ever creates one; it is four
explicit lines (make, add, `.callback`, poll `set_range`). But it is
repainted every frame its thumb moves, and a stretched 9-patch costs one
hal op per source tile, so the taller the bar the worse it gets — cost is
dead proportional to length (measured: a 512px bar costs 5.1x a 100px
one). Two arrangements make it much worse still:

- a view the FULL WIDTH of the screen with the bar on top of it, so every
  hal shift has to repair the bar (`surf_damage_above`). Leave the bar a
  gutter — the scrollview should stop short of it.
- a bar spanning the whole height, whose thumb is then most of the track.

**A wheel is not a drag, and surfer has one now.** Two fingers on a
trackpad did nothing at all until `surf_input_wheel` — drag was the only
way to scroll anything, which is right for the panel and wrong for the
two targets with a mouse. It matters beyond convenience: it is a second
way to move a list when a browser's drag does something unexpected,
which is how the Safari report started.

gamma9001's channel rows had both, and dragging them cost 43-67 ms/frame
against 4.8-7.8 with no bar. It now has none, and the console's is behind
`CONSOLE_SCROLLBAR = False`. Whole-screen scrolling does not need one:
you can see where you are. A bounded list you cannot eyeball — the sound
chooser's 155 rows — is what a bar is for.

## A bare word at the prompt opens the machine's front doors

**`tulip` and `amy` are in the prompt's namespace from boot**, so
`tulip.battery()` or `amy.send(...)` needs no import first; tulip is
the running module out of sys.modules, amy is synth.py's.

`friend`, `world`, `edit` / `editor`, `pixie`, `atlas`, `settings`,
`files`, `voices` — each starts its app with no brackets, `reboot`'s
idiom throughout (a `__repr__` that acts and answers ""). Three carry a
richer object because they always did: `friend("dir")` cds first,
`world` holds the board's verbs (`world.files()`, `world.download(3)`),
and `edit("x.py")` opens a file — a FOLDER argument opening its
main.py. The other five are one `_Launch` class in tulip.py: a CALL is
the same as the word so `pixie()` is not punished with a repr,
`settings("world")` opens that tab (ui.open_settings — the door a
game's "log in to save your high score!" names), and an argument to
any of the rest is refused with a sentence rather than silently
dropped, because `pixie("pic.png")` plausibly means something and
starting the app as if nothing was asked would teach that it worked.

## Tab at the prompt completes a name

`surfer.la` + Tab types the rest of it, and `surfer.` + Tab lists all 88
things in the module, in as many columns as the console is wide. It is
readline's behaviour minus the part that needs a bell: one match
completes silently, several complete as far as they AGREE, and they list
themselves only when agreeing adds nothing (`surfer.la` types nothing
new, so it shows `label layer`). A terminal would ring and wait for a
second Tab; this console has no bell, and a key that does nothing at all
reads as a broken keyboard.

**It resolves by LOOKUP and never by eval**, which is the whole safety
argument for completing at a prompt: a Tab must not RUN anything. So the
head is walked with `getattr` down a chain of plain names, and
`foo().<tab>` or `things[0].<tab>` complete nothing — the alternative is
a keystroke that calls your function to find out what your function is
called.

Tab still INDENTS when there is no name under the cursor, which is what
a continuation line wants; the console has no tab stops, so it inserts
`Repl.TAB_WIDTH` spaces rather than a `\t` that would draw as a hole.
Two MicroPython notes it is built on: `str.isidentifier` does not exist
(hence an explicit character set), and `dir()` DOES work on a C module —
`dir(surfer)` is the 88 names above.

## The terminal that started it is a second keyboard

`make run` leaves you at a shell prompt with nothing to type into.
`_Stdin` in tulip.py makes that terminal a keyboard: type or paste into
it and the characters arrive as ordinary key events. It exists for ONE
thing the SDL window cannot do — **paste** — and that is worth a
feature on its own, because a machine you can paste a paragraph into is
a different machine to test friend with.

**IT GOES INTO THE KEY QUEUE, NOT INTO THE REPL.** Input belongs to the
app on screen; that is the rule the queue exists to keep. So typing at
the terminal means exactly what typing at the window means, and pasting
while friend is up goes into friend's box. A back door that only ever
reached the prompt would be a second input model to keep in step.

**AND IT HAS TO BE METERED.** surfer's key ring is **64 deep and drops
silently when it is full** ("typing outran the reader", keys.c), and an
event carries `char utf8[8]`, so a pasted line cannot ride in one of
them however much you would like it to. Shovelling a 500-character
paste in at once therefore delivers about 64 of it, with no error
anywhere and no way to tell which end was lost. So stdin is drained
into a buffer of tulip's own — the kernel's pipe buffer is not
somewhere to leave data either — and `PER_FRAME` (24, under the 64 with
room for somebody typing at the window on the same frame) go in per
tick. A sentence lands in a few frames; a very long paste types itself
in visibly, which is the honest thing for it to look like.

**AND THE DEVICE GETS IT TOO — the serial port is tulip4's full second
terminal again.** This was desktop-only for a long time, on the
argument that on the device `sys.stdin` is the serial console
MicroPython's own REPL reads, and taking it would take away the one way
in when the panel is not working. That argument dissolved once the
machinery around it was looked at straight: while tulip's loop runs
there IS no serial prompt to take (the REPL is blocked inside `import
tulip`), the way in is double-^C — which lives BELOW stdin, the driver
turning ^C into the VM interrupt before any buffering, so `_Stdin`
never even sees one — and the moment that bail stops the loop, the
polling stops with it and the serial REPL is exactly what it always
was. Verified on the P4X end to end: `1+1` typed over the wire answers
`2`, and ^C^C still bails.

**mpremote sends ONE ^C, so a ^C with serial bytes right behind it
bails too.** Its `enter_raw_repl` writes `\r\x03` and then `\r\x01`
a few ms later, so the double-tap never came: the ^A went into
`_Stdin` and onto the Tulip prompt, and every `mpremote ls` failed
with "could not enter raw repl". The ^C handler now asks the poller
whether a byte is waiting or arrives within 150 ms (`_Stdin.coming`,
esp32 only) and, if so, leaves the loop WITHOUT reading it, so the
serial REPL that takes over reads the ^A itself. Peeking is the whole
trick: Python cannot put a byte back. A person at a serial terminal
does not type within a tenth of a second of ^C, and a USB keyboard
never reaches stdin. Verified on the Tab5: `mpremote resume ls`,
plain `mpremote ls`, and a lone ^C still leaving Tulip running.

A serial terminal SENDS differently from the desktop's canonical tty,
so the pump speaks both: Enter arrives as `\r` (not `\n`), backspace as
`\x7f`, arrows and friends as escape sequences that can split across
reads — a partial sequence is held for the next tick, and a lone ESC
somebody actually pressed becomes `KEY_ESC` after two quiet ticks
rather than waiting forever. A complete sequence nothing maps is
consumed and dropped, vt.py's unmapped-chord lesson from the other
direction: the alternative types `[5~` into somebody's document.

**The OTHER direction is the Console's SERIAL MIRROR** — device-only,
switched on right after the boot banner (which stdout already carried,
so nothing is said twice): everything the console draws goes back out
`sys.stdout`, so a serial terminal shows the whole session — the
prompt, the echo of keys typed on the USB keyboard, every result. The
edited input line is re-rendered the terminal way (`\r ESC[K` + the
line, cursor parked with a forward-CSI) on every keystroke, and
`commit_input` writes the finished line before the newline, so the
serial side reads as a clean transcript. The explicit stdout prints
that used to be the only serial voice (the crash handler's traceback,
the Repl's exception mirror) are guarded on `console.mirror`, or the
device would say each of them twice. The desktop keeps the mirror OFF
and those prints ON, because `make test` reads stdout and that
contract predates all of this.

Two guards, and both are load-bearing:

- **A PLATFORM LIST, still** — linux, darwin, esp32: the ports where
  `sys.stdin` is a real stream someone can type into. `select` exists
  everywhere here, so the try/except is NOT the guard; the platform
  check is.
- **EOF TURNS IT OFF FOR GOOD.** A closed or exhausted stdin polls
  readable for ever and reads `""`, so without the latch this is a hot
  loop on every frame for the rest of the session — and that is the
  state every piped invocation ends in, `make test` included.

It is polled in `_tick` beside midi, wifi, clock, task and net, in the
same shape they all have: take what is there, never wait for what is
not. `TULIP_STDIN=0` turns it off, which is what the test uses so the
real one does not compete with `SURF_REPL_FEED`.

On the desktop the line-buffering is the terminal's, not ours: a tty in
canonical mode hands over a line at a time, so a paste with no trailing
newline waits for Enter — you can edit it first. The device's serial
stdin is raw and char-by-char, which is the whole point there.

**A CLIPBOARD IN THE SDL WINDOW IS THE OTHER HALF AND IS NOT THIS.**
cmd-V would be a surfer change (`SDL_GetClipboardText` in its SDL hal),
and it passes surfer's own test — any non-Tulip SDL app wants paste —
so it belongs there rather than here if it is ever wanted. `make
test-stdin`.

## Console scrollback

The console keeps ten screens of history (`SCROLLBACK` in tulip.py):
drag it to look back, and typing snaps to the bottom. The visible bar is
off (`CONSOLE_SCROLLBAR`) for the reason in Scrollbars above — the
scrollback itself is untouched. That is surfer's textgrid
feature (`grid.scrollback(mult)`, `grid.view()`, `grid.history()`), not
tulip code — see surfer's CLAUDE.md for the ring.

Those cells are a plain calloc, and on the P4 that lands in **PSRAM**:
IDF's `choice SPIRAM_USE` defaults to `SPIRAM_USE_MALLOC` — no fragment
has to enable it, and none of ours overrides it — while
`SPIRAM_MALLOC_ALWAYSINTERNAL` defaults to 16 KB, so an allocation this
size prefers external RAM. (`sdkconfig.p4` setting
`SPIRAM_MALLOC_RESERVE_INTERNAL` is the tell: that option only exists
under `SPIRAM_USE_MALLOC`.) This is a different mechanism from AMY's
`ram_caps_* = MALLOC_CAP_SPIRAM`, which is an explicit
`heap_caps_malloc`. The `(10, 4, 2)` ladder is belt-and-braces for a full
heap rather than an expected fallback; `Console.scrollback` records what
was granted. Still unrun on hardware.

## The editor, and the terminal under it

`edit("file.py")` opens **tulip-pye** (`tulip_pye.py`), tulip2's fork of
robert-hh's Micropython-Editor (MIT) — forked, not vendored, because it is
expected to diverge; every change is marked `TULIP` in the body. `edit()`
with no argument gives an empty buffer that asks for a name on save.
Commands are pye's: Ctrl-S save, Ctrl-Q quit, Ctrl-F find, Ctrl-Z undo.

**AT THE PROMPT the word is enough**: `edit` bare opens a blank editor
(`reboot`'s idiom — an editor is a thing you reach for, and empty
brackets are typing for no answer), `editor` is the same word for
whoever thinks of the app's name, and a FOLDER argument opens its
`main.py`, since an app is a folder here and `edit("bouncy")` says what
it means — one with no main.py is told, not guessed at. The prompt
binding (`_Edit` in tulip.py) also stops answering every open with
`<UIScreen object at ...>`: the screen is not handed back there, and
code that wants it imports `edit.edit`, which still returns it.

**None of them worked from a USB keyboard on the device**, and that is
worth its own line because of how long it hid. `drivers/usb_input.c`
special-cased ^C, ^A and ^E and let every other chord fall through to the
plain map, so Ctrl-S typed an `s` INTO THE BUFFER. surfer's SDL hal has
turned ctrl+letter into its control character all along, so the whole
command set worked on the mac and on nothing else — the class of bug two
input paths for one abstraction will always produce. The driver now
mirrors the hal exactly (HID usage 0x04..0x1d is A..Z, so the character
is usage−3). ^A/^E stay HOME/END on both, which is what the REPL's line
editing needs and costs the editor pye's `KEY_TOGGLE` and `KEY_REDRAW`.

**AND THE CHORDS ON KEYS THAT ARE NOT LETTERS WERE DEAD ON BOTH**, which
is the same bug one layer down and hid for longer still. ctrl+letter has
a control character to become; ctrl+**Delete** has not, so both drivers
did the only thing they could and threw the modifier away — `chord =
false; /* ctrl+arrow still arrows */` in the SDL hal, `break; /*
ctrl+arrow etc: plain keys */` in `usb_input.c`. A `surfer_key` had no
ctrl field to put it in. So ctrl+Del arrived indistinguishable from Del,
and with it ctrl+arrow, ctrl+Home/End and ctrl+PgUp/PgDn.

It was reported as ctrl+Del and shift+Del specifically, and that is not a
coincidence: **they are the only two entries in pye's KEYMAP with no
^-chord alternative.** `KEY_DEL_WORD` and `KEY_DEL_LINE` have one binding
each, while KEY_FIRST/LAST/NEXT/BACKTAB all have ^T/^B/^W/^U to fall back
on — so every other broken chord had a working synonym and looked like a
preference rather than a fault.

Three separate faults, in three places:

- **shift+Del was OURS alone.** `shift` rode the event correctly from
  both drivers all along; `vt.key_bytes` simply never spelled the
  modifier out for anything but arrows, so Delete went out as a plain
  `\x1b[3~` whatever you were holding.
- **ctrl needed a field**, so `surfer_key` grew one and
  `surfer.keys()` is a FOUR-tuple now. surfer's CLAUDE.md has the design
  and the two rejected alternatives; the one worth repeating here is
  that folding ctrl into the `shift` slot as a bitmask breaks nothing
  and is wrong — `if shift:` would be true with ctrl alone held.
- **shift+Tab was a DRIVER DISAGREEMENT**, found while widening the
  rest: the SDL hal passed shift through on Tab and `usb_input.c`
  cleared it (`out->shift = false`), so pye's `KEY_BACKTAB` worked on a
  laptop and not on the panel. Exactly the split the ctrl+letter note
  above exists to warn about, sitting three lines under it.

Two rules `key_bytes` follows, and both were arrived at by getting them
wrong first:

- **ONLY EMIT A CHORD THE CONSUMER BINDS.** pye matches its KEYMAP by
  exact string and does NOT fall back to the plain form, so an unmapped
  `\x1b[1;5H` fails to match and then leaves its tail to be read as
  typed text. A general xterm modifier encoder was the first cut and it
  typed `[1;5H` into the document. Hence `vt._CHORD`, a table of what
  pye actually maps — and `make test-edit` checks every entry against
  `tulip_pye.Editor.KEYMAP` rather than against a second copy of the
  string, since agreeing with itself is the one thing a hardcoded
  expectation cannot fail to do.
- **An unbound combination degrades ONE MODIFIER AT A TIME.**
  ctrl+shift+Left is bound by neither, and dropping both loses the
  selection the shift plainly asked for; shift is the one kept, because
  it says what to do with the movement rather than how far to move.
  Falling all the way to the bare key at the end of that is still right
  — a keyboard that goes dead because a hand is resting on ctrl is worse
  than one that ignores the hand.

**And `ui._take_hotkeys` had to be widened or none of it would have
worked.** It drains the whole machine's key queue looking for ^Q and
^Tab and re-pushes everything else with `surfer._key`, so a re-push that
copied only the first three fields would have stripped ctrl from every
key before any app ever saw it — the key still arriving, still working,
and its modifier silently gone machine-wide. That is the one place in
the system where a dropped field costs everything at once, and it has a
check of its own in `make test-edit`.

Divergence so far: **syntax highlighting**. Upstream draws each line as
one plain string and has no colour beyond the status bar and the
selection. The fork adds a Python scanner (`tokenize()` — a scanner, not
a regex, since it runs per visible line on every redraw) and
`wr_syntax()`, which tokenizes the FULL line and clips the runs to the
visible window, so a string starting left of the margin keeps its colour
when you scroll right. Monokai, emitted as 24-bit SGR. Selected text
stays plain — it is already inverted, and colour would fight it. A
triple-quoted block colours only on the lines its quotes appear on: the
scanner carries no state between lines.

Second divergence: **indent as one unit**, `Editor.tab_width` (4). Tab
inserts to the next stop; backspace over a full indent removes all four
spaces; left/right step across one; and Enter after a line whose code
ends in `:` opens a block one level deeper (a `:` inside a comment does
not count). Python is indented in spaces, and an editor that moves one
space at a time makes you press the key four times for something you
think of as one keystroke.

Tab needed plumbing before any of that could work: SDL only sometimes
emits `0x09` as text and the control-character filter drops it, so the
hal now pushes Tab explicitly, and the device's HID path used to turn it
into a *space*. tulip's REPL expands a typed Tab to `Repl.TAB_WIDTH`
spaces, since the console has no tab stops and would draw a raw `\t` as
a hole.

Third divergence: **a scrolling MARGIN**. Stock pye moves the window only
once the caret has already left it, so arrowing down does nothing at all
until you hit the last row and then the page jumps a whole screen — you
read the line you are on with no idea what is under it. `display_window`
keeps a fifth of the window in hand at each edge (`Editor.height // 5`),
so the text starts moving while you can still see where you are going.
A JUMP is left alone: find, goto and the place marks set `self.row` first
to say where they want to land, and centring a match is the whole point
of that, so the out-of-window case is still stock pye's rule.

**The margin is what made the redraw cost matter, and it nearly ruined
the editor.** Stock pye moves the window once per SCREEN, so it never
mattered that `display_window` has no cheaper path than "compare all N
rows, repaint the ones that differ" — which after a one-line shift is all
of them. With a margin the window moves once per LINE, so every arrow
past 4/5 bought a whole screen. Measured on the desktop (`make
bench-edit`, tb303.py, a 102x22 grid), and the device is ~30-60x this:

| | before | after |
|---|---|---|
| one line down (arrow held) | 6.13 ms | **0.52** |
| full repaint (page) | 5.78 | **3.17** |
| caret move, no scroll | 0.46 | 0.37 |

Two fixes, and the first is the one that matters:

- **display_window SCROLLS when the window moved a little.** `scroll_up`
  / `scroll_down` are pye's own and already do both halves — shift
  `Editor.scrbuf` so the row loop finds only the newly exposed rows
  different, and emit the terminal's scroll, which vt.py turns into ONE
  `grid_scroll`, a hal band shift rather than a repaint. It needs to know
  what the screen currently shows, which `Editor.shown_top` is: class
  scope like `scrbuf`, for the same reason (one screen, every slot shares
  it), and `None`ed by `redraw()`. A jump of a whole window or more has
  nothing to reuse and still repaints.
- **vt.py stopped parsing a character at a time.** It is still a stream
  parser — a sequence CAN be split across two writes and an ssh session
  will do it — but two fast paths carry the traffic: a run of printable
  characters goes to `_put_run` whole (one hoisted loop, not write's
  six-branch chain then `_put` then `_set` per character), and a CSI
  wholly inside the chunk is found by scanning for its terminator rather
  than appending and asking `_complete()` after every character. Plus an
  SGR parameter CACHE keyed by the body: syntax colouring re-states one
  of Monokai's eight colours per token, hundreds of times a page. That
  took the syntax overhead of a full repaint from 4.17 ms to 0.48.
  `_erase` got the same hoisting, because erase-to-end-of-line is the
  BIGGER half of drawing code — a 40-character line in a 102-column
  window leaves 62 cells to clear.

**Measured ON THE P4X** (same file and grid, over the serial REPL), which
is the number that decides how it feels:

| | ms |
|---|---|
| full repaint (page) | 112 |
| ...syntax off | 37 |
| tokenize alone, 22 lines | 20 |
| raw `set_cell`, 2244 cells | 19 |
| one line down | 15 |
| one `surfer.tick()` compose | ~50 |

So a page is ~112 ms of Python plus up to ~50 ms of compose, and
**syntax colouring is 75 ms of it while the tokenizer is only 20**. The
rest is structural and not a mistake anywhere: a coloured line is about
twelve tokens, so `_put_run` runs 264 times a page instead of 22, each
walking cells in Python and making one binding call each. Merging
adjacent same-colour runs and emitting one string per line instead of
three `wr()` calls per token was worth 3 ms of the 115 — the escapes
were never the cost.

**The obvious next lever was tried and REFUTED**, which is the useful
part. surfer grew `grid.set_cells(col, row, s, fg, bg)` — one call for a
whole same-coloured run — and in isolation it is 4.2x faster: 2244 cells
went 19 ms to 4.5. Wiring it into vt.py made the editor SLOWER at every
run length:

| BATCH_MIN | page(syntax) | page(plain) | one line |
|---|---|---|---|
| off (per-cell) | **97** | **39** | 9.0 |
| 24 | 108 | 55 | 8.6 |
| 12 | 116 | 61 | 8.7 |
| 1 | 122 | 61 | 8.7 |

The binding calls were never the bottleneck. **The SHADOW is**: a batched
write still has to record what it wrote, and by slice that is three list
allocations per span (`list(s)`, `[fg]*k`, `[bg]*k`) whose churn
outweighs the C loop — and the per-cell path additionally skips a cell
that already holds what it is given, which a batched write cannot. So
vt.py stays per-cell, and the next real step would be not keeping a
per-cell Python shadow at all (rows as strings with run-length colour),
which is a rewrite of that module rather than a tweak.

`set_cells` earns its place elsewhere: **tulip's CONSOLE keeps no shadow**
— it writes and forgets — so `Console.write` batches each run between
newlines and margins and the whole loop moves into C. That is the shape
to look for: a caller with nothing to keep in step.

Where it landed on the P4X: page **96 ms** with colour, **39** without,
one line **9.0**. `Editor.syntax = False` is still the escape hatch.

The risk in all of this is DRIFT — a screen assembled from shifts and
patches that no longer matches the document — so `make test-edit` scrolls
a long way a line at a time, then forces a repaint of the same state
(clearing `scrbuf` and `shown_top` only, never `redraw()`, which leaves
`self.row` behind and lands somewhere else) and compares the terminal's
shadow cell for cell. Down, up, after a jump, and after a drag.

Fourth: **^R reads a file IN at the caret** (`KEY_READ`), asking in the
status line the way ^O does — the other half of Open, which puts a file
in its own buffer. The splice is `KEY_PASTE`'s, so the undo history
already understands it. It took ^R off Replace, which keeps the ^H it
already had. (^V and ^Y spent a while as the page keys, nano's
bindings — that lending is UNDONE now that ^C is copy: they are paste
and redo again, and paging is the PgUp/PgDn keys alone. See the ^C
claim below.)

Fifth, and small but load-bearing for the quit dialog below: **a buffer
built from CONTENT rather than a file now hashes itself at birth**.
`get_file` sets `self.hash` and the content path did not, leaving it 0
against a `hash_buffer()` of 1 for `[""]` — so an untouched File > New
showed the `*` and answered "yes" to every "is it dirty?" there is.
Upstream merely asks `File changed! Quit (y/N/f)?` about a buffer nobody
has typed in; here it would have raised a whole modal.

Sixth: **a file that is not UTF-8 still opens.** `get_file` reads bytes
and mends them through `ui.utf8_text` (its own section above, with what
the other two callers were doing wrong), warning on the open and again
on the save that makes the `?` real. Upstream's CPython branch already
passes `errors="ignore"`; this is the MicroPython half of the same idea,
where a text-mode read RAISES instead — and `get_file` caught only
OSError, so it escaped into whoever opened the editor. Two details worth
keeping: `ui` is imported INSIDE the function, because pye is a fork of
an editor that runs under CPython with no Tulip around it and `ui` pulls
in surfer; and the split is `readlines()`-shaped, dropping the final
empty element for a file that ends in a newline — `put_file` writes
`"\n"` after every line, so a plain `split("\n")` grows the file by one
blank line on every open-and-save, which nobody notices until they diff
a file they only ever looked at. `make test-edit` round-trips a clean
file byte for byte, twice, for exactly that.

`Editor.syntax = False` turns highlighting off. And note MicroPython's `str` has
`isalpha`/`isdigit` but **not** `isalnum` — using it raised on every
redraw, and pye catches exceptions into its status line and retries, so
the editor spun until the OOM killer arrived instead of showing an error.

pye is written against a *terminal*: it emits VT escape sequences and
reads keystrokes as characters, and knows nothing about a textgrid. So:

- `vt.py` is a VT100/ANSI terminal on a surfer textgrid — CUP, EL, ED,
  SGR colour, DECSTBM scroll regions, IND/RI, cursor visibility. It keeps
  a **shadow buffer**, because surfer's textgrid can be written but not
  read and a scroll region has to move rows the terminal cannot see. The
  region scroll leans on `grid_scroll` (one operation for the whole grid)
  and then repaints only the rows that were supposed to stay put — two
  rows for pye, not fifty.
- `edit.py` hands pye an io_device joining that terminal to surfer's key
  queue, with `vt.key_bytes()` turning key events into the sequences
  pye's KEYMAP expects.

This is deliberately a *stream* parser rather than a set of goto/clear
calls, because an ssh session is the same problem with the bytes arriving
from a socket. `make test-edit` drives the whole chain headlessly.

### The editor is an app, and pye is a generator

Upstream pye OWNS the loop: it blocks in `io_device.rd()` until a key
arrives, four frames deep (`pye_edit` → `edit_loop` → `get_input` → `rd`),
and the host has to run its frames from inside that read. The app model
says the opposite — an app builds its UI and RETURNS.

So the read path YIELDS instead of blocking. Five functions are on it —
`get_input`, `line_edit`, `handle_edit_keys`, `edit_loop`, `pye_edit` —
and each reaches the one below with `yield from`, so a `yield` in `rd()`
suspends the whole nest and resumes exactly where it stopped. `pye_edit`
returns a GENERATOR; the app's `frame()` calls `next()` on it and reads
`StopIteration` as "the editor quit". Nothing else about pye changes: the
editing logic never learns its keyboard got slower.

**Everything on that path has to be `yield from`**, the nested prompt
loops included (`line_edit` is Save As, Find, Replace and every y/N), or
the call quietly returns a generator object instead of an answer. That
shipped once: `pye_edit`'s own open-file prompt is
`slot[index].line_edit(...)`, not `self.line_edit(`, so the grep that
found the other eleven missed it, and tapping a file in the tree opened a
buffer named `<generator object 'line_edit' at ...>`. `make test-edit`
now READS THE SOURCE and fails on any un-yielded call — a scenario test
only covers the paths it happens to walk, and this is a whole class.

The test harness also hands pye a key on every OTHER `_collect`, so
`rd()` genuinely runs dry and yields between keystrokes. Feeding one
every time runs the whole session inside a single `next()`, and the
suspend/resume the test exists to cover never happens.

What it buys: the editor is a `UIScreen` with a task-bar slot, you can
switch away and back, and the red x quits it. It also unblocks WEB, where
that loop used to stop the tab painting entirely.

The screen is a TOOLBAR along the top — Files, New, Open ^O, Save ^S,
Save As, Find ^F, Read In ^R — and the grid under it, full width down to
the task bar. The file tree used to be a permanent column down the left,
`ui.W//5` of the screen spent on a list you look at when you open a file
and never again; it is a modal behind Files now and the width went to the
text:

- **A full-width textgrid is not slower**, and neither was the 4/5 one.
  Measured, 200 line-scrolls: 398 µs at 4/5 against 439 µs at full width.
  The hal fast path only asks that the grid be fully ON SCREEN, not that
  it be any particular width, so this is a layout question rather than a
  performance one.
- **Nothing may be drawn OVER the grid.** A line-scroll shifts pixels in
  the hal, which drags whatever overlaps and makes `surf_damage_above`
  repair it every single scroll. So the toolbar is ABOVE, not floating.
  The scrollbar used to keep a GUTTER beside the grid for the same
  reason; there is **no scrollbar now** (`BAR_W` is a named 0). A whole
  document you scroll with a finger is exactly the case the scrollbar
  rules above say does not need one — you can see where you are — and it
  cost a gutter to say nothing.
- **A finger drags the VIEW, one line per cell of travel.** Drag 50px
  over a 12px line and the page moves 4 lines, the contract every other
  full-window scroll in the system honours. It used to drag `cur_line`
  and let pye's redraw follow, which is a different thing entirely once
  the caret keeps a margin: the window then trails the finger BY that
  margin and slides at its own rate. So the drag pins `top_line`
  (`Editor.pin_top`, which display_window honours by pulling the caret
  into the window instead of the other way round), and the pin outlasts
  the gesture — dropped by the next keystroke — so letting go does not
  snap the page back. Letting go also puts the caret at the END of the
  line you lifted off from: the finger has just pointed at a line.
  Travel truncates toward ZERO, not by `//`, or 50px is 4 lines one way
  and 5 the other (`-50 // 12 == -5`) — an asymmetry a finger feels and
  cannot name.
- **Letting go puts the caret WHERE THE FINGER WAS** — the character
  nearest the lift, row and column both, clamped to the end of a short
  line. It landed at the end of the line for one release, which meant
  every touch was followed by arrowing back to where you had actually
  pointed. A TAP is the same gesture with no travel, so this is also how
  you place the caret by touching it: down and up in one cell moves the
  view by zero lines and sets the caret. The column is `margin + cells
  across`, because the screen scrolls sideways when a line runs off the
  right and the cell you touched is not the column you touched.
- **^S on a NAMED buffer just writes it.** Stock pye always opens
  `Save File:` pre-filled with the name you are already editing, so the
  commonest act in an editor was ^S and then Enter to confirm something
  you had said by opening the file. Save As is the case where the name IS
  the question, and it is its own key (`KEY_WRITE_AS`, `\x1c` — a control
  character no keyboard here can send, since the USB driver and the SDL
  hal both only make one out of ctrl+LETTER, which is right because Save
  As has never had a shortcut and the toolbar is what sends it).
  This bit once, immediately: Save-and-Quit still sent `^S`+Enter, and
  with ^S no longer opening a prompt the Enter landed in the document as
  a newline — saving the file and re-dirtying it in the same breath, so
  the quit never came.
- **A button is a keystroke.** Save is `^S`, Save As is `\x1c`,
  Find `^F`, Open `^O`, and picking a file is `^O` + the name + Enter.
  Routing them through pye's own control characters means the prompts,
  the overwrite check and the undo history are pye's rather than a second
  implementation to keep in step. (`save` drops the Enter when the buffer
  has no name yet, or it would answer an empty prompt and save nothing.)
  **Save As shows no shortcut because it has not got one** — it is the
  write key with the Enter withheld, and `^W` is already `KEY_NEXT` in
  pye's keymap, so labelling it that would name a key that does something
  else. Replace is still on the keyboard, on `^H` now that Read In has
  `^R`; it has no button, to keep the row to one line of things you
  reach for while writing.
- **The toolbar is a GRID**: one width, one pitch (`TOOL_BTN_W` 132,
  `TOOL_GAP` 14). It used to size each button to its own legend —
  `max(64, 9*len+16)` — which put Files at 64 and Save As at 79, four
  pixels apart, and a row of seven different rectangles almost touching
  reads as one smear rather than as things you can aim at. 132px is
  19.8 mm on the panel, against a fingertip's 8–10.
- **Quitting a DIRTY buffer asks in a window**, not in the status line:
  Cancel / Quit / Save and Quit, left to right in the order they do
  progressively more. pye's own `File changed! Quit (y/N/f)?` is right
  for `^Q` — your hands are already on the keys — but the red x is a
  FINGER, on a machine that may have no keyboard plugged in, and the
  answer has to be reachable the same way the question was asked.
  Three things make it work:
  - **An app may REFUSE to quit.** `UIScreen.quit` honours a `False`
    from the quit hook by leaving the app completely alone — nothing is
    torn down, which is what makes Cancel possible at all. The hook now
    runs BEFORE `deactivate` (it has to: a refused quit must not leave
    the app hidden), which is safe because every quit hook in the tree
    is already self-sufficient — parallax's calls its own deactivate,
    and deactivate is idempotent. `False` is the ONLY refusal: a hook
    that RAISES is netted and the teardown finishes, or a broken app
    keeps a task-bar slot nobody can clear (the app model's section).
  - **The Quit button does not call `quit()`.** It runs inside surfer's
    touch dispatch, from a button living in the very group `quit()`
    destroys — the task bar's "never destroy the node whose handler is
    running" rule. It asks the next `frame()` instead.
  - **Save and Quit is a keystroke**, like every other button here, so
    the Save As prompt and the overwrite check are pye's. Knowing when
    it finished takes a heartbeat: `io.views` counts `on_view`, which
    pye calls from its MAIN loop and never from inside `line_edit`, so
    the counter moving means the prompt has been answered — clean means
    it wrote, still dirty means CANCELLED. Waiting for the buffer to go
    clean instead would leave a cancelled Save-and-Quit lying in wait to
    fire on the next save you did by hand.
- **Files is MODAL, and the modality is real.** A tap that misses the
  dialog must not reach the grid behind it and drag the document out from
  under the list you are reading. The scrim is a clipped GROUP with a
  handler, not a rect — a group draws nothing, so the text stays visible
  behind the dialog, where a rect would be a sheet of colour over the
  thing you opened it to go and find.
- **A tap CHOOSES, OK opens.** That split is the whole reason it is a
  dialog rather than the old open-on-tap column: a list you can look
  through without committing on the first touch. Directories are the
  exception and open on the tap — "select a directory and press OK to go
  into it" is a second meaning for OK, and the wrong one.
- **OK opens a NEW EDITOR**, its own app and its own task-bar slot,
  beside the one the dialog was opened from. Going to find a second file
  is not usually a wish to stop looking at the first, and the machine can
  hold both — that is what the bar's second line was built for. (The
  toolbar's Open ^O still swaps the buffer inside THIS editor: it is
  pye's own key, and pye's slot list is how pye works.)
  **A PRISTINE EMPTY EDITOR is the exception and opens the pick IN
  PLACE**: a File > New or a bare `edit()` that has never held a file or
  a keystroke is nothing to keep looking at, and a new window beside it
  would leave a blank slot on the bar nobody asked for. The buffer is
  filled and drawn from `open_picked` itself — pye's loop is suspended
  waiting on a key and would not repaint until one arrived — and the
  bar's second line follows from `frame()`'s retitle as always.
- **The dialog is sized from the ROW, not the row from the dialog.** Ten
  of them, because the number that matters is how big ONE is under a
  finger: at fifteen they were 20px, which is 3.0 mm on the 169 dpi panel
  and under half of Apple's floor. `ROW_H` is 40 (6.0 mm) and carries the
  house MID face; `DLG_H` is whatever that needs. Same trap as the task
  bar's — it looked perfectly clickable in the SDL window at 110 dpi.
- **Folders first, then files**, each alphabetical, `..` leading. Where
  you are going is a different question from what you are opening, and a
  directory interleaved with fifty `.py` files is a door you have to
  hunt for.
- **A refill scrolls back to the top.** Scrolled down in a long folder
  and then into a short one, the offset survived: every row was above the
  window, so the panel looked EMPTY and the only clue was a scrollview
  that would not go down.
- Only **text files** are selectable — `.py .txt .json .md` and friends.
  Everything else is listed, because you should be able to see the `.png`
  is there, but is inert: pye would read it as text and leave you looking
  at mojibake with an unsaved-changes prompt behind it.

**Several editors run at once**, and that is what the task bar's second
line is for. File > New, the launcher, and another `edit()` at the prompt
each open their own app and their own slot — and they are all called
`edit`, `edit 2`, `edit 3`, so the name cannot tell you which one holds
the file you want. `UIScreen.subtitle` is that line and `retitle()` sets
it; `taskbar._button` draws it dim under the name when there is one, and
draws the single centred line it always did when there is not. `retitle`
REBUILDS the strip, which is right for a file being opened and would be
wrong in a loop — it compares first, and returns early when nothing
moved, so a caller who forgets is wasteful rather than fatal.

Multiple instances are declared now — the screen passes `multi=True`,
the flag the app-model section describes. They also still fall out of
`ui.start()`'s lookup by accident (`running` is keyed by the SCREEN's
name, and the screen `edit()` builds is called `edit`, not `editor`, so
the launcher entry never finds one "already running"), but an accident
is not an API, and the flag is what ssh, pixie, files and friend use.

`apps/editor.py` is the launcher entry point and is two lines; it exists
because `ui.start()` runs an app by IMPORTING it, and `python/edit.py`
cannot build a screen at import time — tulip.py imports it at boot to bind
the `edit` name. It is in `FROZEN_APPS` because its source has
neither marker for `is_app()` to find.

surfer's nodes cannot be walked from Python, so an editor screen says
what it drew: `scr.tools` is the toolbar's rects and `scr.files` the
dialog. `make test-edit` taps through both — the same answer
`taskbar.layout()` gives to the same problem.

**`edit.reload(path)` re-reads a file something else rewrote**, which is
what friend calls after writing an app: open a file, ask friend to change
it, and without this the editor still shows the old version — with a save
button that would put it back over the new one. A DIRTY buffer is never
clobbered; it is reported and left alone, and friend says so, because
unsaved typing beats staying in step. The match is file IDENTITY (stat's
inode/device where the filesystem gives them, string compare on FAT where
it does not), not string equality: on macOS `/tmp` is a symlink to
`/private/tmp` and comparing absolute paths made reload silently find
nothing. `make test-reload`.

Two Tulip-specific deviations from stock pye, one of them since
half-undone: **^C IS COPY IN THE EDITOR NOW**, through a claim rather
than a rebinding. The drivers still turn every ctrl-C into the VM's
KeyboardInterrupt before any app can see it — that is the
runaway-loop rescue, and it can live nowhere else: when a loop typed
at the prompt has the machine stuck, the key queue is dead and the VM
interrupt is the only wire still working. What changed is the HOST
LOOP's handler: a screen that sets `wants_interrupt` (the editor, the
`holds_quit_key` idiom) gets the chord RE-INJECTED into the key queue
as the `\x03` pye's KEYMAP has mapped to KEY_COPY all along, instead
of being dumped at the REPL. Two invariants hold: double-^C within
1.5 s bails to the serial REPL UNCONDITIONALLY, checked first — the
panic button outranks the claim, and it is what rescues an opted-in
app stuck in its own loop — and the runaway-REPL rescue is untouched,
because prompt code runs with the REPL current and the REPL never
claims. `make test-crash` drives both paths through a real
KeyboardInterrupt raised in the host's own loop, its two interrupts
spaced past the double-tap window so the panic path does not fire in
the middle of the test. And with copy landed, ^V IS PASTE AND ^Y IS
REDO AGAIN — stock pye's own bindings, taken back from the page keys
they had been lent to, because copy and cut without paste is half a
feature. Paging is the PgUp/PgDn KEYS alone now; `make test-edit`
drives them by their escape sequences and closes the loop with the
round trip that made all of this worth doing: ^C copies the line, ^V
pastes it back. And Esc is not bound — quit with Ctrl-Q. (Esc used to CLOSE THE DESKTOP WINDOW from inside surfer's SDL
pump, taking the REPL, every running app and anything unsaved with it.
It is `surfer.KEY_ESC` now and means whatever the app on screen decides;
the editor decides nothing.) Ctrl+letter reaches
programs as its control character (surfer's SDL hal), which is what makes
pye's command set work at all.

## A gamepad's d-pad walks a text cursor

## Multitouch, and what an app gets of it

Capture is **per contact** in surfer now, so three fingers on three of
midicontrol's faders is three independent drags — the panel follows five
at once. Nothing in tulip2 had to change for it: the widgets are C and
dispatch routes each finger to whichever one captured it.

`on_touch` is still `fn(phase, x, y)`, because adding an id would break
every handler in this repo and MicroPython cannot ask a callable its
arity. The id has its own attribute instead: **`node.on_finger =
fn(phase, x, y, id)`**, the same event per contact, added to surfer's
binding 2026-12-21 (dispatch already captured per contact, so the core
did not change). No app here uses it yet; `paint` and `voices`'
keyboard still read `surfer.touches()`, which reports every contact on
the screen with its id.
`surfer._touch(x, y, phase, id)` drives a contact from a test.

surfer's CLAUDE.md has the design; the part worth knowing here is that a
widget follows ONE finger, so a second on the same fader is dropped
rather than fighting the first.

`ui.PadCursor` turns any connected pad's d-pad into `surfer.keys()`-shaped
arrow events — the same `(kind, text, shift)` tuples the keyboard
delivers, so nothing downstream learns where they came from. The editor
polls one in `_TulipIO._collect` and the REPL in tulip.py's tick. Moving
a cursor is what a d-pad is for, and this is a machine you may well be
sitting at with a controller and no keyboard.

**It must subtract the keyboard, or every arrow key arrives twice.**
surfer routes HELD KEYS into a pad slot (`surfer.pad_keys`, slot 0 by
default) so a keyboard can play a game — arrows *and WASD* become a
d-pad — which means `surfer.pad(0)` reports the keyboard as well, and a
PadCursor reading it sees each arrow once as the key event and once as
its own reflection. Measured on the P4X with a diagnostic app: one press
of Down, `events: 2`. And `s` is `DPAD_DOWN`, so typing in the editor
would have walked the caret down the file.

`ui.dirs_from_held()` is the inverse of surfer's `pad_pump_keys`,
computed from the same `surfer.keys_held()` with the same mapping, and a
direction the keyboard is currently asserting is dropped from the pad.
A function OF THE HELD LIST rather than of anything global, so it stays
honest if that mapping changes and a test can hand it one. The
alternative — `surfer.pad_keys(-1)` while a text app is on screen — is
machine-wide state that every activate would have to hand back, and one
forgotten hook away from a game with no keyboard.

It is deliberately **not global**, and that is the whole design: a game
reads `surfer.pad()` itself, and a d-pad that also typed into whatever
was on screen would fly parallax's ship and walk a caret at once. The
rule is the key queue's — input goes to the app on screen, and taking it
is that app's choice. Any of the four slots drives it, so it does not
matter which address a Qw/ST Pad is strapped to or which pad enumerated
first, and a held direction REPEATS on a keyboard's shape (`DPAD_DELAY`
frames, then every `DPAD_RATE`) because holding right to cross a line is
the point. `pad.set_dpad()` is how `make test-edit` drives it.

## An app's own pictures

`python/art.py` is how a folder app draws the PNGs sitting next to its
`main.py` — which is what Tulip Friend writes and what World sends:

```python
import art
self.ui.add(art.node("ship.png", 100, 80))   # a sprite
self.ui.add(art.node("walk.png", 40, 200))   # ...and this one WALKS
```

**ONE CALL, AND THE FILE DECIDES WHICH KIND IT IS.** `node()` reads the
PNG's own `Animation` chunk (the format `anim.py` defines) and returns a
`surfer.filmstrip` at the fps the file names, or a plain sprite when
there is no chunk. Nothing above has to ask, which is the entire point:
an app that draws a walk cycle and an app that draws a rock are the same
line of code, so a generator can ask for either without knowing which it
got back.

**IT LOOKS IN THE FOLDER `ui` LAUNCHED, then the cwd, then `sys.path`** —
`app_folder`'s own order, for its reason. `sys.path` alone is not enough
and that is not theoretical: `_launch` INSERTS each folder app's
directory and never removes it, so after two apps have run, a `ship.png`
in either is findable from both and the older one wins. `ui._launch`
calls `art.here(folder)` because it is the only place that knows which
app is actually starting.

Images are cached and never freed — `appicon`'s rule, and a surfer Image
is not released when Python drops it. `art.forget()` is the way back, and
it is sprites-before-images: a node still in the tree after its image is
destroyed draws from freed memory, which exits with status 0 and no
traceback anywhere.

**AND THE CACHE BELIEVES THE DISK.** It is keyed by the RESOLVED PATH
(a bare name would serve app A's `ship.png` to app B) and each entry
carries the file's (size, mtime); an entry that no longer matches is
decoded fresh. Save over a PNG — from a mac editor, from pixie, from a
World download — restart the app, and it draws the new picture; it used
to draw the old one until the whole MACHINE rebooted, because the cache
outlives every app by design and nothing ever asked the disk again
(reported from the bench exactly that way). The superseded image is
deliberately NOT destroyed — a node in some still-running app may be
drawing it, and the sprite-outliving-image failure has no traceback —
so an edit cycle leaks one superseded picture, priced in KBs and
bounded by how often a human saves.

### ...and its hitboxes

`sprite.hitboxes` is surfer's native collision-rect API (see surfer's
CLAUDE.md): boxes authored in the unrotated frame that RIDE the
transform, `hits()` answering a tuple of hit indices, `.visible` debug
outlines drawn as real nodes. tulip2's half is the FILE: a `Hitboxes`
tEXt chunk beside the `Animation` one (`anim.tag_hitboxes` /
`anim.hitboxes`, same container argument, same replace-not-append
splice), applied automatically by `art.node()` — so boxes drawn once in
an editor collide in every app that draws the file, and a generated app
collides right with no code. An empty list REMOVES the chunk: a picture
with no boxes reads exactly like one that never had any. pixie's
Hitboxes tab is that editor now: a drag on the zoomed grid rubber-bands
a box, the tab lists them (tap to select, buttons nudge and resize a
pixel a tap, the window following the selection — the strip's rule),
and Save writes the chunk. The boxes are per FILE — every cel shares
them, sprite.hitboxes' contract — and the outlines ride the selection
band's SCREEN-SPACE overlay rather than `flat`, because offsets may be
negative or past the frame edge (a reach outside the picture) and flat
has no pixels there to draw in. Capped at 32, surfer's own per-node
ceiling. `make test-pixie` drags one out through `gestures()`, saves,
and reads the chunk back off the disk.

## An app's picture

Every app has a 32x32 icon with alpha: in the launcher list, on the LEFT
of its task-bar button, and beside it on TULIP WORLD's board.
`python/appicon.py` answers "what does this app look like", and **there
is exactly one place to put one**:

1. **`<app>/icon.png`** — the app's own FOLDER, beside its `main.py`.
2. **the baked atlas**, `build/gen/app_icons.py`, which is where the
   shipped set lives and which nobody outside this repo writes.
3. **nothing** — and the caller draws no icon rather than a placeholder.

**IT TOOK THREE PATHS AND THAT WAS TWO TOO MANY.** `<app>.png` beside
`<app>.py` and `icons/<app>.png` were both accepted, from when an app was
a single file and a folder was only where this was going. A folder is
what an app IS now — `ui.app_folder` runs `<app>/main.py`, Friend writes
that shape, World sends one — so the folder answer stopped being the
aspirational one and became the only one that fits everything else.

The documentation was the tell: "how do I give my app an icon" ran to a
paragraph containing a *works too* and a *looked at first*, which is what
three spellings of one thing always costs. It is one line now. It also
cost three `open()` calls per app per miss, on a bar that rebuilds on
every app start, quit, page flip and retitle.

An app that is still one loose `.py` therefore has no icon of its own.
That is correct rather than a regression — it has nowhere to keep one.

**ONE ATLAS for the shipped set**, solitaire's rule for solitaire's
reason: a sprite is an image plus a `set_src` rectangle, so 22 icons in
one PNG is one decode, one allocation and one thing the compositor
tracks. That matters here because **the bar is rebuilt constantly** — on
every app start, quit, page flip and retitle — so an icon costing a
decode per rebuild would be a real cost rather than a theoretical one.
17.9 KB for the lot.

**Images are cached and never freed**, because a surfer Image is not
released when Python drops it — only `destroy()` frees the pixels, so a
per-rebuild decode would leak. Two dozen 4 KB images held for the
session is cheaper and simpler than tracking who is still drawing one.
A MISS is cached too: without that, six slots would stat six paths per
rebuild — eighteen, before the two extra spellings went.

**Keyed by the MODULE name, not the bar's**, `appdata`'s distinction and
for its reason — the bar de-duplicates a second editor to `edit 2`, and
its icon is still the editor's. It costs an ALIAS in the generator: the
launcher entry is `editor` (apps/editor.py, two lines) while the screen
it builds is called `edit`, so both names point at one cell. Without it
the editor is the one app with a picture in the launcher and none in the
bar.

Two things the art itself had to get right, and both are about where it
lands rather than what it is:

- **It sits on the bar's LIGHT GREY, so a white silhouette is
  invisible.** Kenney's "Mobile Controls" set has exactly the right
  vocabulary — a cog for settings, a note for music — and half of it is
  white, which is why almost none of it is used. settings is a spanner
  because every cog in the usable set is white.
- **32 px is 4.8 mm on the panel.** Anything whose meaning lives in a
  thin line is gone, so every pick is a silhouette with one strong
  colour. The art is TRIMMED to its ink before being fitted, or sheet
  art with padding around it comes out smaller than its neighbour and
  the set reads as random sizes.

**The icon costs the name room, and the bar pays it back by resizing.**
A 120px slot has 66px of label; take 32 for a picture and `gamma9001`
becomes `trac.`-sized. So `SLOT_W` went to 156 and the width is derived
from HOW MANY APPS THERE ARE rather than from how many the bar could
hold — three apps get 156 each and their names whole, six still get
~122 and lean on the icon, which is the case an icon is FOR. Windows 95
resized its task buttons for exactly this reason. It is capped at
`SLOTS` so both pages of a full bar agree and flipping pages does not
resize every button under your finger.

**The launcher gives every row one, the bar does not.** A list where
some rows have a picture and some do not reads as broken, so a launcher
row with no icon of its own gets the generic FOLDER — which is also what
a third-party app will literally be. A bar slot gets nothing, because 32
px of meaningless picture there displaced a name that meant something.

`tools/gen_app_icons.py` bakes it and records WHY each pick was made,
which for a set of stand-ins is the only thing worth recording. The
codec is `tools/pnglite.py` — a fourth copy of a stdlib PNG reader was
where that stopped being reasonable, so new generators share one; the
three that already carry their own are left alone. It reads every colour
type and every bit depth, which the copies do not: the older tools name
a handful of files that happen to be 8-bit, and this one picks out of
40k Kenney sprites where 4-bit palette and 16-bit RGBA both turn up.

## An app's own saved data

`python/appdata.py` is where an app keeps what it wants to find again —
one file per app under `data/` in the user's directory, named after the
app, holding a Python literal:

```python
self.ui.save_data({"cc": [1, 2, 3]})     # from inside a ui.App
d = self.ui.load_data({})                # ...next boot
appdata.save("name", obj) / appdata.load("name", default)   # without a screen
```

**Keyed by `scr.app`, NOT `scr.name`** (`self.ui.app`). The bar de-duplicates a second
instance to `edit 2`; its settings are still the editor's. Getting this
wrong gives every instance after the first its own private, empty
configuration, which is why `UIScreen` now records both names.

A folder rather than one shared file, because an app's data is the app's
and a machine running several at once should not have them corrupting
each other's — and because `rm data/midicontrol.py` is a reset you can
explain. Distinct from `prefs.py`, which is the MACHINE's settings, read
at boot before there is a console, by code that can import nothing.

**The format is `repr` out and `exec` back**, prefs.py's choice and the
tracker's, for prefs.py's reason: this machine has an editor, so
`edit("data/midicontrol.py")` beats a format needing a parser. Two things
fell out of that and both are load-bearing:

- **Only what `repr` round-trips can be saved** — dicts, lists, tuples,
  strings, numbers, bools, None. An object of your own comes back as
  `<Foo object at 0x...>`, which is a SyntaxError on the way IN, so
  `save()` checks by repr-ing and eval-ing before it writes. Otherwise
  the failure lands next boot, a long way from the mistake.
- **The file binds a name and is `exec`'d, not `eval`'d as a bare
  literal**, which is what it was first and which does not work: `eval`
  takes an EXPRESSION, and the comment header saying what the file is and
  that you may delete it is not part of one. `DATA = {...}` costs six
  characters and keeps the file something a human can read and annotate,
  which is the entire argument for keeping it in Python.

`save()` calls `fs.sync()`, because the web target's filesystem is
IndexedDB and a write is not durable until it is flushed — tulip.py syncs
on a frame divider, but an app that just saved deserves to survive a tab
closed one frame later. A broken file is reported and skipped, exactly
like a broken settings file: an app should come up with its defaults, not
fail to open.

## Incoming MIDI, and the one hook everybody wants

`python/midi.py` is the subscriber API:

```python
import midi
midi.add(lambda m: print(m.kind, m.chan, m.cc))
```

`m.chan` is **1-based**, like every MIDI display and like AMY's synth
numbers — channel 1 is synth 1, the convention amyboard and voices are
built on. A note-on with velocity 0 is reported as a note-OFF, because
half of all keyboards send it that way and a caller that forgets gets
stuck notes.

**A callback on top of a poll, and that is forced.** Messages arrive on
somebody else's thread — a FreeRTOS task on the P4, a CoreMIDI callback
on the mac — and MicroPython is not reentrant, so the driver may not
touch the VM there. `drivers/midi_q.h` writes bytes into a ring and
returns; `midi.poll()` drains it from tulip.py's tick, before
`ui.tick()`, so an app's frame sees this frame's controller moves. ONE
copy of that ring, included by both drivers, because two input paths that
agree only by accident is exactly the ctrl+letter bug.

A LIST of subscribers, since several apps are alive at once and a
controller belongs to all of them. A subscriber that RAISES is dropped
with one traceback: it runs inside the host tick, and throwing 60 times a
second would bury the console and take the frame with it.

**`amy_external_midi_input_hook` is a single slot that several things
want, and this cost two flash cycles to pin down.** Two separate traps:

- **amy overwrites it inside `amy_start()`.** With
  `features.default_synths` on — both drivers want it, so synth 1 plays
  the moment Tulip boots — `amy_start` calls `amy_default_synths()`,
  which installs its own `juno_filter_midi_handler` (amy/src/api.c). So
  setting the hook in the config BEFORE start looks right and does
  nothing. We CHAIN instead: `midi_q_install()` saves whatever it finds
  and calls through, so amy's Juno CC mappings keep working and we are a
  tap on top.
- **Taking it once is not enough.** `amy_default_config()` sets the slot
  to NULL, so anything re-applying a default config drops the holder. On
  the P4X the hook measured **0x0** at the prompt — not ours and not
  amy's — with tulip.py's `synth.reset()` between amy's start and the
  first look. So `midi.py` claims it on FIRST SUBSCRIBE rather than once
  at boot, which is robust to however amy started and is better layering
  besides: the module that wants the hook takes it.

**The symptom of losing it is precisely nothing.** The hook is a tap —
"Also send the external hooks if set" (amy_midi.c) — so amy's own note
handling does not depend on it. MIDI plays perfectly and no error is
raised; the only evidence is that Python never hears anything. That is
why `c_amy.midi_debug()` returns `(head, tail, installed_ptr, our_ptr)`:
comparing the two pointers is what turned "nothing prints" into an
answer, and booleans were not enough (NULL and someone-else's are very
different bugs).

`c_amy.midi_bytes(b"...")` feeds a message through
`amy_event_midi_message_received()` — the same entry point the UART and
CoreMIDI paths use — so the whole chain is testable with no controller
plugged in, and a soft keyboard or pattern generator has a way to play
the machine.

Still unconfirmed: whether the P4's UART path
(`amy_process_single_midi_byte`) reaches
`amy_event_midi_message_received` where the hook is called. Real MIDI on
the board works, so it evidently does; if that ever changes, this is the
paragraph to re-read.

## An app must not re-init the screen

`surfer.init()` on an already-live scene is the **soft-reset** path:
`surf_deinit()` then rebuild, because after Ctrl-D the VM has dropped
every Python object and stale nodes must not outlive it. An app that
calls it while a host is running invalidates every node the host still
holds — tulip's console among them, so ^C out of the app lands on a REPL
that can no longer draw (a solid-colour screen that still accepts typed
commands). Every app therefore guards it:

```python
if __name__ == "__main__":      # imported by tulip mode -> screen is up
    surfer.init(W, H)
```

### ...and nothing may call surfer BEFORE init, either

A soft reset is the other half of that rule, and it is the half that
kills the machine. **MicroPython does not clear a C module's GC roots on
Ctrl-D, but it does wipe the heap under them**: `mp_init()` leaves every
`MP_REGISTER_ROOT_POINTER` exactly as the dead session left it, pointing
into memory `gc_init()` has just handed back. surfer drops its own stale
roots inside `surfer.init()` — so the window between `mp_init()` and that
call is one where any surfer call that writes through a root is a store
fault, and a store fault at boot is a machine that never comes back.

**Both ends are fixed now.** surfer deleted the only root a pre-init call
could reach (`surfer_pins`, via `widget_font`) rather than trying to
reset it — there is no per-session hook to reset it from, since a
built-in module's `__init__` fires on every import and not once per VM.
See surfer's CLAUDE.md, "A root pointer dies with the VM". The rule
below still stands on this side and is the one to design to: **the
session boundary is `surfer.init()`**, so nothing tulip2 does may reach
surfer before it.

That window is not theoretical: `ui.py` used to call
`surfer.widget_font(FONT_SMALL)` at IMPORT time, and `tulip.py` imports
`ui` at line 12 and reaches `surfer.init()` at line 409. Every single
Ctrl-D on the P4X died there — `MPY: soft reboot` and then `Guru
Meditation Error: Core 1 panic'ed (Store access fault)`, measured 5/5.
The chrome font is now `ui.chrome_font()`, called by tulip.py once prefs
have picked the face and by `UIScreen.__init__` for a standalone app —
both of which are necessarily after `surfer.init()`, and the latch means
the face is still set once, before any chrome is baked.

Two things worth keeping:

- **The bisect exonerated the obvious suspect.** surfer's registry rework
  (`b2c22c3f`, wrappers keyed by pool slot) looked like the cause and was
  not: `4cd096b5`, its parent's parent, crashes 5/5 the same way. The bug
  is as old as `registry_add`; what made it fire was a tulip2 commit
  (`7339d50`, "chrome follows the house font") adding the first surfer
  call that ran before `surfer.init()`.
- **Symbolise against the RIGHT rom.** `MEPC` landed at `0x4fc1a59e`,
  below `.iram0.text` — the boot ROM, so the app `.elf` gives `??`. Our
  P4X is rev v3.2 and its ROM is **eco7**; IDF only ships
  `esp32p4_rev0_rom.elf`, which named a plausible but WRONG function.
  What actually decoded the crash was the **stack**, whose flash-text
  addresses are all in the app elf: `mod_widget_font` → `registry_pin` →
  `mp_obj_list_append` (in `T0`), under `mp_import_name` of `ui`.

## Outgoing MIDI, and the two exits a message has

`midi.send(data)` puts a message on the WIRE; `midi.inject(data)` feeds
it in as if it had ARRIVED. `midi.cc_bytes(controller, value, chan)`
builds the three bytes, with `chan` 1-based like everything else here.

They are separate calls on purpose, because they are different acts and a
control surface wants to choose. `send` reaches `c_amy.midi_out` →
`amy_external_midi_output` → whatever `midi_out()` is for the platform
(UART1 on the P4, CoreMIDI on the mac, WebMIDI in a browser).
`inject` reaches `c_amy.midi_bytes` →
`amy_event_midi_message_received`, amy's own entry point for a received
message — so AMY plays it and every `midi.add` subscriber hears it, and
nothing anywhere can tell it from a controller on the desk. That is what
makes an on-screen panel play the machine it is running on, and it is
also how any of this is testable with no hardware plugged in.

**On macOS the two are not as separate as they look, and that is amy's
doing, not ours.** `macos_midi.m` sends to EVERY CoreMIDI destination and
listens to EVERY source, so on a host with an IAC bus enabled anything
`send` puts out comes straight back in — with the "send to apps" switch
off. It is a real loop and worth knowing before debugging a phantom. It
is also why `make test-midicontrol` asserts the negative case on whether
the app CALLED `inject`, and never on what arrived: what arrives is a
property of the machine it is running on.

## Control voltage, and the no-op that shadowed it

`tulip.cv_out(volts, channel=0)` and `tulip.cv_in(channel=0)` are the
AMYboard shell's two jacks each way. **VOLTS FIRST**, tulipcc's order, so
a sketch written for an AMYboard reads the same here — and the binding
under it, `c_amy.cv_out(channel, volts)`, takes them the OTHER way round,
which is half of why the wrapper is worth having.

**The other half is that the name was already taken, by a no-op.**
`amyworld.patch_host()` installed `t.cv_out = lambda volts, channel=0:
None` whenever the tulip module had none — and it never had one, so the
stand-in always won. Once the amyboard app had been opened, which
`World.__init__` does at build time, `tulip.cv_out(3.5, 0)` at the prompt
of a board with a GP8413 on the bus wrote nothing and said nothing, for
the rest of the session. **A DAC write that silently does nothing is
indistinguishable from one that worked**, which is why both functions
RAISE where there is no CV rather than returning quietly, and why the
forgiving version stayed behind on `_Amyboard` — the object a World
sketch actually calls, whose own bargain is that a sketch reading CV
still runs on a laptop and just reads nothing.

The general rule, since `patch_host` is additive and full of these:
**a compat stand-in for a name tulip2 has not got yet is a name tulip2
can never quietly grow.** Adding the real one is the fix; the guard then
skips the stub, which is what makes the patch safe in the first place.

**HOW OFTEN CV IS READ AND WRITTEN IS A READING NOW**:
`c_amy.cv_stats()` (BENCH.md 2026-09-17) says the ADC task scans both
channels at 250 Hz -- the FreeRTOS tick, since one scan per 64-sample
block rounds to zero ticks and clamps to one -- in four transactions a
scan and 19% of the shell I2C bus. It was 44% while each channel POLLED
the ready bit; a 350 us one-shot esp_timer notifying the task replaced
the polls (`ADS1015_CONV_US`), which also took the latency tail from
4.9 to 3.1 ms. The DAC WAS written once per block from
the render task -- 208 us a write and up to 898 us behind the ADC's
transactions, 14% of the audio thread for one routed channel -- and is
written from its own task now: the render hook posts the sample to a
per-channel mailbox (`cv_post`, latest value wins, a per-channel bool
so the two writers never read-modify-write one word) and `cv_dac_task`
transmits, which lands 603 of 689 samples a second behind that ADC
traffic and drops the overtaken 12% (`dac_skipped`); the render load
with a channel routed is within a hundredth of idle. The prompt's
`cv_out()` posts the same way, so only that task ever holds the DAC's
device handle. DAC step to ADC reading is 1 to 5 ms, median 2, the
scan cadence from a random phase; the bus is 58% busy with one channel
out, and the ADC's 1.75 ms per scan is where the room is.

**cv_in is bench-calibrated and cv_out must not be "fixed"**
(tulipcc#1284, mirrored here). The measured ADC transfer is
`raw = 20080 + 2003*V`; the constants this shipped with never described
the hardware AND the mapping's offset was wrong the other way, so the two
errors nearly cancelled and `cv_in` read `0.99*V - 0.61` — right except
for a constant −0.6 V, which reads as an analog fault rather than as
arithmetic. **Change both or neither**: either one alone is worse than
the pair was. The ADC saturates at raw 32752, so the readable window is
about −10 V to **+6.3 V** and a 1V/oct quantizer's top octaves read flat;
the jack itself is fine to ±10 V, only the reading clips.

`cv_out`'s scaling is correct as it stands, and **the GP8413's range
register is WRITTEN at every start now** (0x01 = 0x11), which reverses
what this paragraph said until 2026-09-17. GP8413 date-code batches
differ in their power-up range: the 25+ parts on v1.4 boards come up in
the range the output stage expects, the 26+ parts on v1.5 boards come
up at HALF it, and CV out then spans -10..0 V with `cv_out(0)` sitting
at about -5 V at the jack. tulipcc's bench (bac39277, August 2026)
measured the write exact on a v1.5 and a no-op on a v1.4, which retired
the "it would double every output" warning tulipcc#1284 had carried
and this file had copied. The setting is volatile, hence every start.

**AND GATE IS CV'S DIGITAL TWIN, ON PLAIN GPIO** -- `python/gate.py`,
`gate.out(True)` / `gate.pulse(10)` / `gate.read()` / `gate.edges()`,
no AMYboard needed. **THE HEADER PICKED THE PINS AND THERE WERE THREE.**
Once the panel (4/5, 7/8), the C6 radio (14-19, 54), I2S (6, 20-23),
the JTAG console (24/25), USB host (26/27), shell I2C (32/33), the SD
card (39-44) and MIDI (46/47) have taken theirs, what is left that the
P4X's J1 actually exposes is **2, 3 and 48** -- so gate out is 2, gate
in is 3, and 48 is held back as the one plain digital pin with no
second use. **36 and 37 are on that header and are STRAPPING pins**,
which matters here rather than in the abstract: gate in idles HIGH
through its 10k with no cable plugged in, and that is the state a
strapping pin reads as a boot-mode change. **The ULN2003A inverts on
the way IN and not on the way OUT** (one channel in, a two-channel
cascade out), so a rising gate arrives as a FALLING edge and gate out
idles low from power-on -- two flags in gate.py rather than arithmetic,
because the circuit is what changes on a bench. Nothing configures a
pin until it is used, which is what makes that boot-low free.

### A JACK IS BOOKED, NOT WRITTEN

**A GATE WRITTEN FROM PYTHON DOES NOT LAND LATE, IT LANDS ON A FRAME --
AND A PERIOD IS THEN A WHOLE NUMBER OF FRAMES.** That distinction is
the whole of this section and it is not what "16 ms of jitter" sounds
like. Measured on the bench with `apps/cvgate.py` writing both jacks
from `frame()`: **500 ms asked came out at 513.5**, because 500 ms is
30.1 panel frames and the step landed on the 31st every single time
(31 x 16.57 = 513.7). Not noise around the right answer -- the wrong
answer, repeatably, and worse as the rate goes up.

So Python stopped writing the jacks and started BOOKING them, and
**both jacks now share one table** in `drivers/amy_p4.c`:

```python
gate.at(gate.ticks_ms() + 500, True)     # an edge, at an AMY millisecond
tulip.cv_at(when_ms, volts, channel=0)   # ...and a voltage, same clock
gate.pulse(10)                           # both edges of a trigger, booked
gate.clear()                             # drop the future; the present stays
gate.out_state()  -> (level, rises, first_ms, last_ms, per_min, per_max)
```

An event carries the **absolute** amy millisecond it is wanted at --
`amy_sysclock()`, the clock `synth.ticks_ms()` already hands out -- and
the table is drained once per rendered block from
`amy_external_block_done_hook` (chained ahead of `audio_tap.h`, so the
tap still gets its call). Resolution is the block, 1.45 ms at 64
samples, and there is **no accumulating error at all**, because an
absolute time means a late frame costs the lookahead and never the
cadence. `synth.Ticks`' own discipline one layer down: A CALLER
SCHEDULES, IT DOES NOT SET -- booking a moment that has not happened
yet is what makes being a frame early cost nothing, which is the only
budget a Python caller can actually meet.

**Measured on the P4X, 2026-09-19**, 24 rises booked 500 ms apart in
one pass: **mean 500.0000 ms, min 499, max 501**, nothing dropped --
the +/-1 ms is the block, and over 11.5 s there is no drift. Through
the app's own `frame()` doing the booking: the same 500.000. Against
513.5 for the same app the day before.

Three things in it are load-bearing:

- **A GATE IS WRITTEN WHERE IT IS DECIDED AND CV IS NOT**, and that
  asymmetry is the two chips' rather than a policy: `gpio_set_level`
  is about 100 ns so it happens right there on the render thread,
  while the GP8413 is a 208 us I2C transaction and goes through
  `cv_post`'s mailbox exactly as the render hook's samples do. It
  gives a CV/gate rig the ORDER it needs for free -- **a gate booked
  for the same millisecond as a voltage moves FIRST**, because the
  voltage still has a mailbox and a task to cross, so an external
  envelope never hears the slide between two notes.
- **PYTHON OWNS THE PIN AND C IS TOLD THE NUMBER.** `gate.py`
  configures the output lazily and low -- which is the whole reason
  gate out idles low from power-on -- and hands C the number and the
  polarity through `c_amy.gate_pin()`, so neither is written down
  twice. C never picks a pin, and `_route()` configures before it
  reports, because `gpio_set_level` at an unconfigured pin is a silent
  no-op and silence is the worst thing a gate can be.
- **THE PERIOD IS MEASURED IN C, off the writes that reached the
  pin.** It has to be: an app polling its own gate at frame rate could
  only ever re-quantise the period to the frame it had just escaped,
  and would report 513 for a gate that was on 500 all along.
  `gate.out_state()` keeps the FIRST and last rise rather than a
  running mean, so the average is exact over the whole run and a drift
  of one part in a thousand shows. `c_amy.cv_stats()` grew
  `booked_fired` and `booked_dropped` beside the DAC's counters,
  because a booking the 64-slot table refused is an edge LOST and not
  one delayed.

**GATE IN IS STILL A SOFT INTERRUPT and that ceiling has not moved.**
MicroPython schedules the handler between bytecodes, so its timestamp
is early-ish and an audio-rate trigger train would flood the
scheduler; the handler is therefore two statements, and the real
answer is midi_q.h's shape, an ISR stamping into a C ring drained from
the host tick. Whether it is needed is a measurement nobody has taken.

Still UNVERIFIED as of 2026-09-19: **the two polarity flags**, which
were written before the jacks were wired. A backwards one looks
exactly like a circuit that does not work, and the scope on gate out
is what settles it.

### ...and `cvscope` is the machine looking at its own jacks

`apps/cvscope.py` is CV in 1, CV in 2 and gate in on ONE scrolling
voltage axis -- cyan, amber and green -- over a window of 2 to 30
seconds. It is audioview's shape and its measurements: one column per
step written into an image used as a RING, the scroll being the
layer's own `set_offset`, and **nothing damaged**, because a band
shift is one DMA that slides what is already composed and asks for
only the newly exposed sliver -- damaging as well is the difference
between 3 ms a frame and 31.

Four decisions, and each is a thing the first version got wrong or
would have lied about:

- **THE GATE IS DRAWN AS THE VOLTAGE IT IS**, low on 0 V and high on
  +5 V, on the same axis as the CV traces rather than in a lane of its
  own. That is what a gate is on a patch cable, and it means gate out
  looped into CV in 2 puts one signal on two traces that land on top
  of each other -- which is most of what anybody opens this for, and
  is exactly what a separate lane would make impossible to see.
  **The cost is that two traces at one voltage are ONE trace**, the
  last drawn, and nothing in the app can fix it: an Image is
  write-only from Python, so there is no pixel to read back and blend.
  The readouts carry all three numbers whatever the plot shows, which
  is why they are up there in each trace's own colour -- and it is not
  a corner case, since with nothing patched both CV inputs float at
  about **+1.12 V** (measured on the bench, 2026-09-19; not zero), so
  a fresh open has them exactly coincident.
- **A COLUMN IS ONE FRAME AND THE APP SAYS SO.** This is a 60 Hz view
  of an ADC that scans at 250 Hz and of a gate that can move far
  faster than either. The CV traces are drawn as a LINE from the
  previous column's row to this one's, so a ramp reads as a ramp; what
  they cannot show is a wiggle entirely between two frames. **The gate
  has an exact answer and uses it**: its handler is an interrupt, so a
  pulse far narrower than a frame is still COUNTED, and a column whose
  edge count moved while its level did not is drawn full height
  between the rails -- the honest picture of "something happened here
  that this axis cannot resolve" rather than a flat line.
- **READING A LINE IS NOT WATCHING IT**, which split `gate.py`'s
  `_in_pin()` in two. An input with no cable on it floats, and a
  floating pin with a soft interrupt armed makes an edge every time it
  drifts past the threshold -- a way to make the machine crawl while
  looking like the app is broken. `read()` configures the pin and
  stops; `edges()` is what subscribes, because counting edges is what
  a subscription is FOR; `watching()` is the question, so an app keeps
  no second opinion about a pin it does not own. cvgate's own opt-in
  button goes through the same door now.
- **THE GRATICULE IS LAID DOWN ACROSS THE WHOLE RING AT BUILD**, not
  drawn a column at a time as the timeline arrives. Per-column is
  right while data is flowing and wrong for the first ten seconds
  after the app opens: an empty black rectangle is indistinguishable
  from a scope that is not working, and this one cannot tell you
  otherwise, because on a quiet patch every trace is legitimately
  flat.

**The axis is +/-5 V and the ADC is not.** The jack is safe to +/-10 V
and the ADS1015 only RESOLVES to about +6.3, so a sample at or past
that is clamped to the rail AND drawn in red -- a trace pinned at the
top because the signal is there has to be distinguishable from one
pinned because the converter gave up, which is where a 1V/oct
quantizer's top octaves land.

### ...and then AMY grew note outputs, and the scheduler stopped being ours

**A SYNTH CAN SEND ITS NOTES TO THE JACKS ITSELF** -- shorepine/amy#1172,
`note_output` -- so the booking table above is no longer the only way to
get an exact edge. `apps/cvnote.py` is the same scale with nothing
booked at all:

```python
amy.send(synth=n, note_output='%d,0,2' % amy.NOTE_OUTPUT_CV_GATE)
```

and then ordinary notes, played through the C sequencer. amy turns each
note-on into 1V/oct on one control output and a gate on another, from
its own render thread, and **no Python is in the path** -- not the
frame, not a lookahead, not a booking.

**The pin is amy's main again** (1.2.178, 2026-09-24). For a while it
sat on the unmerged `cv-trigger-host-inputs` branch (shorepine/amy#1179:
the cv_trigger input count, the MIDI-to-CV forwarding fix and the output
cap); #1179 has merged, along with #1170 (the P4 output halving skipped)
and #1172 (note outputs), so nothing here depends on a branch any more.

**The board's half of the contract is ONE FUNCTION**, `cv_output_hook`
in `drivers/amy_p4.c`. amy hands over an index into a flat list of
control outputs and a VOLTAGE, and holds no opinion about what one
physically is; this is the only place that knows 0 and 1 are the
GP8413's jacks and 2 is the ULN2003A on GPIO 2. A gate is a control
output driven to a voltage, which is why the pins sit in the same list
as the DACs and why asking for a gate on a CV jack costs nothing to
support. `gate.py` still owns configuring that pin lazily and low, and
reports the number through `c_amy.gate_pin()` -- so an app that never
touches the gate leaves the driver's channel at -1 and the boot-low
bargain survives amy driving it.

**IT IS AN ECHO, NOT A DIVERSION.** The synth's own voices play as they
always did and the note ALSO goes out, so cvnote is a real Juno patch
you can hear while it drives the rack. A synth that should be silent
inside AMY is simply one you never gave voices to. cvnote's `internal
sound` button is therefore the group's BUS VOLUME and deliberately not
the note output: muting the sound and stopping the CV are different
questions.

**A LOST NOTE-OFF USED TO STRAND THE GATE FOR EVER, and it is the most
useful thing this app found.** Reported from a real modular: press
`gate length` and the rack holds a note that nothing can clear. A
rewrite clears each sequencer slot before writing it, so a rewrite
landing while a note sounds wipes the note-off that was scheduled in
one of them -- and a note whose note-off never arrives stays on amy's
held-note stack, so the gate stays up, so every later note-on finds a
note held and raises no edge at all. The pattern plays on, silently,
with the jack stuck high. Measured: `Synth.all_off()` did not clear it
and neither did `RESET_ALL_NOTES`.

Fixed in amy (panic has to reach a note output or it is not panic, and
a repeated note-on now retriggers rather than stacking a duplicate) and
guarded here: **every rewrite and every teardown in cvnote ends with an
all-notes-off**, `send(vel=0)`, which is amy's own spelling for it and
the one shape that reaches a note output. Verified on the board, ten
`gate length` presses and six back-to-back stop/starts with no stuck
gate.

**BOTH APPS STAY.** cvgate books every edge from Python into the table
in `amy_p4.c`; cvnote books nothing. Run them one after the other on
the same scope and the difference is the argument: both are exact, and
only one of them needs tulip2 to own a scheduler. What cvgate still has
that cvnote does not is the MANUAL mode -- a held level on either jack
-- which is what to reach for when a circuit is the suspect rather than
the timing.

**`note_output.c` IS A NEW AMY SOURCE AND THREE BUILD LISTS NAME THEM
ONE BY ONE** (`micropython.cmake`, `bindings/tulip2/micropython.mk` and
the desktop `Makefile`'s web archive -- plus the parked iOS build's
`ios/tulip2ios/micropython.mk`, which nobody keeps in step now).
Leaving it out links with five undefined references rather than failing
anywhere useful; the same omission bit amy's own Godot and Windows
builds, and then the iOS list here -- the testflight job failed on the
pin bump and again on the commit after it before anybody read the
link error. Any amy source added upstream needs all three.

### ...and the jacks play a synth: gate in is a CV input, and `cvbench` times it

**AMY ALREADY HAD THE OTHER HALF.** `cv_trigger` (amy `src/cv_trigger.c`,
the `ig` wire command, Dan's) turns a CV INPUT crossing a threshold
into a wire message, polled once per rendered block: `ig<gate_cv>,
<high>,<low>[,<pitch_cv>,<scale>,<offset>],<template>`, with `%v` in
the template replaced by the note the pitch CV decodes to. That is a
MIDI->CV converter run backwards, inside the synth, with no Python in
the path -- and it only knew the ADC's two channels, so a gate on the
GATE JACK could never reach it.

**GATE IN IS AMY'S THIRD CV INPUT NOW.** `AMY_MAX_CV_IN` is `#ifndef`
in amy.h (shorepine/amy#1179, with `update_external_cv_in` looping
over it), every build here says 3 (the four
flag sites, beside `BLOCK_SIZE_BITS`), and `drivers/amy_p4.c`'s coef
hook answers channel 2 with 0 or 5 V read straight off GPIO 3 on the
render thread. The hook is installed whether or not the ADS1015
answered its probe, since a gate needs no chip. So

```python
voice = snd.Synth(polyphony=1, patch=0)
voice.cv_gate(gate_cv=gate.CV_IN, pitch_cv=0)   # 1V/oct on CV in 1
```

plays a note within a block or two of the edge whatever the frame loop
is doing. `Synth.cv_gate()` spells the wire: a rising trigger
(`2,2.5,1,0,1,-3.75,i20n%vl1` -- amy's scale and offset are OCTAVES with 0 at note 69, not semitones, which is the first thing the bench found: sent as 12 and 24 the note came out as 357 + 144 V and wrapped to a byte, reading as random) and a falling one (`2,1,2.5,i20l0`, whose
`l0` with no note is amy's all-notes-off), 12 semitones a volt and C1
at 0 V by default -- the MIRROR of `note_output`'s defaults, so a
loopback round-trips a note unchanged. Three things it has to hold:

- **AMY CLEARS TRIGGERS PER INPUT, NOT PER SYNTH.** `cv_trigger='2'`
  drops every trigger on input 2, another synth's included, and
  sending a config twice ADDS a duplicate (`cv_trigger_new` inserts at
  the head and nothing de-duplicates). So synth.py keeps what each
  synth asked for (`_cv_triggers`) and any change restates the whole
  input; `_release` drops a synth's, `_resync` puts them back after an
  overload reset (`amy_reset` runs `cv_trigger_deinit`), and `reset()`
  clears the inputs a dead session left armed, since amy in C still
  holds them across a Ctrl-D.
- **EACH TRIGGER IS ITS OWN MESSAGE.** The template runs to the end of
  the message, so anything amy.send() ordered after it would be eaten
  into the template. `cv_trigger` is the only keyword on those sends.
- **THE DEBOUNCE IS AMY'S AND COSTS A BLOCK.** `CV_TRIG_TRIGGERED` is
  2: the state steps once per block above the threshold and fires on
  the second, so the note lands one block after the edge is first
  seen, which is 1.45..2.9 ms after the physical edge. A clean gate
  needs none of it; whether to make it a parameter is a measurement
  first, which is what the app below is for.

**THE PITCH IS READ WHEN THE TRIGGER FIRES**, off `cv_cached`, which
the ADC task refreshes at 250 Hz -- so a converter that moves its CV
in the same instant as its gate can have amy read a pitch up to 4 ms
stale, i.e. the PREVIOUS note. The bench's note column exists to see
exactly that; faster scanning is the lever if it shows.

**`cvbench` IS THE APP, and it is four stamps on one clock.** The rig
is a keyboard into a MIDI->CV converter (gate to gate in, CV to CV in
1) with the same key also arriving as USB MIDI; every press then comes
in twice and the app reports what each path cost. Each stamp is taken
in C where the event happens, in esp_timer microseconds:

| | where |
|---|---|
| midi | the note-on's arrival, in `midi_q.h`'s hook on the USB task, BEFORE the ring (`c_amy.midi_noteon()`; the clock is the driver's `MIDI_Q_NOW_US`, esp_timer here and MicroPython's tick elsewhere) |
| gate | the physical edge, from a GPIO ISR (`gate_in_isr`, `c_amy.gate_in_state()`) |
| midi snd / cv snd | the block amy APPLIED each note-on in |

The last two needed a trick: a note-on has no timestamp once it is in
amy's delta queue, and both paths end there. So each synth is given a
NOTE OUTPUT, which amy drives from its render thread as the event is
applied, and `cv_output_hook` stamps every rise it is handed
(`c_amy.note_out_state(ch)`). The MIDI synth (amy's channel-1 Juno,
`synth.adopt`ed and handed back at quit) aims at the REAL jacks --
pitch on CV out 1, gate on gate out -- so a scope on gate out beside
the converter's gate shows the MIDI path's whole latency as two edges;
the CV synth aims at CV out 2 (the note amy decoded, on a meter) and
control output 3, which is GPIO 48 with nothing on it: a stamp and no
pin, a free observation point. Per key the table gives `gate-midi`
(the converter's own offset), `midi>snd`, `gate>snd`, `cv-midi` (what
a player hears) and the MIDI note against the decoded one, with a
running mean/min/max; the 1V/oct offset has octave and semitone
buttons because converters disagree about which C is 0 V.

**GATE IN'S EDGE COUNTER MOVED TO C WITH IT.** `gate.py` still owns
the pin -- it configures it as an input and hands C the number and the
polarity through `c_amy.gate_in_pin()`, `_route()`'s shape -- and the
Python soft IRQ is now only the fallback on a c_amy without it, never
both, because a second `gpio_isr_handler_add` on one pin REPLACES the
first. `gate.edges()` answers as it always did (rises, and the last
one in `time.ticks_ms`'s units, which on the esp32 is esp_timer/1000);
`gate.in_state()` is the full reading. MicroPython's own
`machine_pins_init` has installed the ISR service by the time anything
here runs, so the driver tolerates `ESP_ERR_INVALID_STATE` from
installing it again.

**FIRST RUN ON THE RIG (2026-09-22, a Kenton Pro Solo), and it found
four things in an afternoon**, each visible on the screen and none in
any test:

- **amy's trigger units are octaves** (above) -- the note read as
  random until synth.py converted.
- **THE ADC WAS STALE ON TWO KEYS IN FIVE**: the Kenton moves CV and
  gate together, the trigger fires within two blocks of the edge, and
  the 250 Hz scan had last looked up to 4 ms earlier -- so the note
  played was the PREVIOUS key's, with no error anywhere. The gate ISR
  KICKS the ADC task now (`cv_scan_kick_from_isr`: one notification,
  two senders, each flagging which it was, so a kick landing
  mid-conversion is not read as the conversion being done -- a read
  that lands early returns the previous sample, the exact thing the
  kick exists to prevent); the scan is fresh in ~1 ms, inside the
  trigger's 1.45 ms debounce, and `cv_stats()['kicks']` counts them.
  Every note stamp carries the pitch sample's AGE at the moment amy
  applied the note (`note_out_state`'s fourth element), and the bench
  stars a row whose sample predates its gate edge. After the kick:
  nine keys, none stale, gate>snd mean 2.5 ms.
- **THE CALIBRATION IS MEASURED, NOT TYPED.** `cal` folds the mean
  semitone error over the rows on screen into the offset, fraction
  included -- the row's cv note is decoded from the ADC's own reading
  rather than from the note output's byte, which is what makes the
  fraction available -- and keeps it in appdata. The Kenton read a
  constant -15 against C1-at-0-V: an octave of origin plus ~0.25 V of
  ADC calibration, and after `cal` (offset 39.33) every row was within
  0.1 semitones.
- **A MIDI NOTE NEVER REACHED A CV NOTE OUTPUT**, so `msnd` -- the
  "MIDI sounded" stamp -- was missing on EVERY row. amy's
  `note_output_handle_event` refused any note carrying
  `note_source_channel` unless `forward_midi_in`, a flag only MIDI_OUT
  mode can set: the feedback-loop guard is right for a MIDI port and
  has no loop to guard against on a jack. It gates MIDI_OUT only now
  (shorepine/amy#1179, with the empty-field fix below). And an
  EMPTY velocity field (`1,0,2,,12,24`, the doc's own example) parsed
  as channel 0, so every note-on wrote its velocity over the pitch
  DAC: `note_output_config` keeps an unset arg unset now.

**THE SOUNDED STAMP IS THE VELOCITY OUTPUT, ON A PHANTOM CHANNEL.** A
gate rise misses every legato press (the gate stays high, last-note
priority) and a pitch write fires on a legato RELEASE too (the
fallback re-pitches), so neither says "a note-on happened" cleanly;
the velocity write does -- every note-on, never a release. Control
outputs 4 and 5 (`NOTE_OUT_PHANTOM`) have nothing behind them and
exist so a synth's velocity can be aimed there and stamped.

**AND THE JTAG PORT IS UNREADABLE WHILE THE BOOT-LOG AGENT HOLDS IT**
(the p4x-serial memory's second reader): typed bytes arrive, echoes
do not. The gadget's CDC port with DTR asserted (pyserial, not
RawSerial -- there DTR is not the reset circuit) drove the whole
session: `\x1e` to the REPL, `share` to mount the flash on the Mac
for the screenshot, `diskutil eject` to hand it back.

Still unmeasured: the -25 ms `gate-midi` on that run says the USB MIDI
note-on reached the Tulip 25 ms AFTER the Kenton's gate, which is a
fact about whatever the keyboard's MIDI passes through on its way to
the gadget port, not about either path here.

## midicontrol

`apps/midicontrol.py` is ten faders and ten knobs that send MIDI CC —
the first consumer of both facilities above.

**It was sixteen of each, and sixteen fits without reading well.** 62 px
a column leaves a readout with room for `CC127` and nothing else, so
what a control is FOR could not be written anywhere — and a panel of
thirty-two identical numbered squares is a wall rather than an
instrument. Ten gives 99 px: the CC and the channel share ONE line and a
NAME goes under it, up to 15 characters, blank by default and typed in
the same window that sets the number. A name is what you actually look
for on a control surface, because "cutoff" is what you meant and "CC 74"
is only how you said it.

That costs two faces, not one: `CC127 CH16` is ten of bigblue12's 8 px
cells (80 px, fits), and 15 characters of it would want 120 (does not).
So the name line drops to **courR08** at 6 px a cell — exactly 90. Each
line gets the widest face that fits it, which is the same reasoning the
readout's font choice always had, applied twice.

**A fader is 56 of its column's px, and that is a TOUCH number.** The
widget clips its group to the size it is asked for, so the declared width
IS the grab area. It was 24 — the compact slider's own width, which is
what the app was built on — and that measured 3.6 mm on the 169 dpi
panel, half of Apple's 6.9 mm floor, with 38 px of dead gutter either
side doing nothing. It came back from the bench as "often hard to grab".
The task bar's trap exactly, and the compact slider's own note had said
so in millimetres: **the SDL window at 110 dpi is always coarser than the
panel, so chrome that feels aimable under a mouse is not evidence.**

Widening it to 56 (8.4 mm) also put the FULL fader art back, since surfer
picks the compact art only below the full cap's 30 px — and that is the
better half of the fix rather than a side effect. The complaint was "I am
not sure what the touch area is", and a thin bar inside a wide invisible
target cannot answer that. The 48 px track sits centred in the 56, so
what you see is a fader and what you hit is a little wider still. The
compact slider is still the right widget for a dense panel; it was the
wrong one for the only control on screen you have to grab.

The knob went 40 -> 56 with the room the sixteenth column gave back: 40
was 6.0 mm, under the same floor the fader had just been fixed for, and
leaving it there would have been the identical mistake with a smaller
widget.

Each of the twenty controls has its own CC number, MIDI channel, colour
and name, set from a window opened by tapping the little readout above or
below it. Faders default to CC 1..10 and knobs to 11..20, all on channel
1 and nothing named — no standard to honour, just a layout you can
predict from the screen without opening anything. Everything, positions
included, is in `data/midicontrol.py`.

**Two destinations, two checkboxes**, and they are independent: `to MIDI
out` is ON by default because a control surface that reaches nothing is
not one, and `to Tulip apps` — `midi.inject`, so AMY and every
`midi.add` subscriber hear it as if a controller had sent it — is OFF,
because a machine that plays itself unasked is a surprise. Both off is
allowed and is a mute. It used to be one checkbox with a line of small
print under it explaining what injection meant; two boxes say it without
the sentence.

The name field is a **`surfer.textinput`, which has no keyboard of its
own**: it draws text and a caret and nothing else, so the app hands it
what `surfer.keys()` reports, and only while the window is up. ^Q is
tested FIRST or closing the window types a control character into the
name; Enter saves. The 15-character cap is applied after the keystroke
rather than by refusing it, because a field that stops accepting keys
reads as a broken keyboard while a tail that vanishes is at least an
answer.

Four things it had to get right, all of them things this repo has got
wrong before:

- **The readout is a GROUP with the handler on the group.** A handler on
  its background rect leaves the two lines of type dead and only the gap
  between them tappable — the settings-font-list bug, which is the
  easiest mistake here to make twice.
- **The colour lives in a RECT, never in type.** `set_color` guards on
  the node type and is a silent no-op on a label, so lettering built once
  can never change colour. The readout's text stays LCD green and a
  stripe along its foot carries the control's colour — rally's rule.
- **The window is built ONCE and shown**, not built from inside the tap's
  own handler. `hidden` is write-only on a node, so what is up has to be
  remembered anyway (`view["edit"]`), and rebuilding a fixed dialog per
  tap is node-pool churn for nothing.
- **A CC is deduped.** A widget reports a float and MIDI carries seven
  bits, so most of what a slow drag reports is the same number twice.

The readout uses **`bigblue12`, not the house mono**, and that is a
layout decision rather than a taste one: the column pitch is fixed by the
number of columns in 1024px, so the face has to fit the column — the
column cannot grow to fit the face. mono16's cell is 10px wide;
bigblue12's is 8 and courR08's is 6. (The tracker computes its layout
FROM the house font because it can — a tracker's column widths are its
own business. Here they are not.)

The name is centred by **measuring it** — `n.w` after `set_text`, the
rule the panels already follow — because this is a label whose text
changes under it, and an estimate in characters would drift the moment
the name font changed.

It needs no `deactivate` hook to fall silent, and that is worth saying
because every other sounding app has one: a backgrounded app's `frame()`
never runs and its widgets get no touches, so a control surface nobody is
touching is already quiet. Nothing is sustaining that would have to be
stopped.

## nodes — a touch node editor, the seed of a max/pd

`nodes` is a PALETTE of generators down the left, a CANVAS on the right
that pans with a finger and zooms with a pinch (a wheel, or `+`/`-`, on
a laptop), nodes dragged out of the palette onto it, PATCH CORDS
rubber-banded from an output port to an input port, and a tap on a
node opening an INSPECTOR of surfer knobs over it. Four generators
today — an AMY oscillator (freq, wave, amp), audio in (L+R out), audio
out (L+R in) and a mixer4 (four stereo channels, a volume and a pan
knob each) — and **every source that reaches `audio out` through the
cords actually sounds**: an Oscs block per source, `vel` scaled by the
mixer channel's volume and `pan` by its pan, re-sent whenever a knob or
a cord changes (parallax's engine re-sends `vel` per frame, so a
standing osc nudged by `vel` is an established shape here). A source
whose path is broken gets `all_off()`. The patch saves through appdata
on every structural change and at quit, so it is where you left it.

It is Python on top of surfer's API and nothing in surfer changed,
because surfer's widget set is closed by rule and a node editor fails
its boundary test today: the parts that are hard are gestures and a
graph, and both are ordinary Python. Five decisions, each of which is
a rule this file already has:

- **A node is ONE baked image behind a sprite, one face per KIND.**
  Title bar, port dots and port names are baked once
  (`text_image` + `circle` into a 565 Image) and shared by every node of
  that kind; the sprite's `.scale` IS the zoom — the compositor's own
  transform, so zooming costs the app no redraw. The sprite sits in a
  GROUP clipped to its scaled size with the handler on the group, so a
  hit does not depend on how the hal measures a scaled sprite.
  `make test-nodes` taps a zoomed node past its unscaled edge for that.
- **The cords live in the PAPER.** The canvas background is an Image
  and every cord is a bezier drawn into it; a node that moves marks the
  paper dirty and `frame()` redraws it ONCE, however many moves the
  frame carried. So the cords follow a dragged node at frame rate and a
  held drag costs one fill and a few beziers a frame, never one per
  touch event. The bezier always LEAVES an output to the right and
  ENTERS an input from the left (control points pushed out by half the
  span, 40 world units at least), so a cord patched backwards still
  reads as a cord and not a straight line through both boxes.
- **A port drag is answered on UP by arithmetic**, not by a node under
  the finger: every input port is a known point in world space and the
  nearest within a fingertip (`px(18)`) takes the cord — atlas's rule
  that what you hit is bigger than the 6-px dot you see. An input that
  already holds a cord dragged off PICKS IT UP (it dangles from its
  source until dropped), so a cord is deleted by dropping it on
  nothing; there is no tap-a-bezier hit test, and there does not need
  to be one.
- **A tap ASKS and `frame()` ACTS**, the launcher's rule five times
  over: the palette ghost, the inspector, node deletion and raising a
  node to the top all destroy nodes, and a handler runs from inside the
  dispatch that is walking them. Raising is detach + re-add and DROPS
  SURFER'S CAPTURE on the node (solitaire's lesson), so it is deferred
  to the UP rather than done on the DOWN where it reads naturally.
- **The pinch is POLLED** (`surfer.touches()`, pixie's rule — dispatch
  only ever sees contact 0), and a second finger cancels whatever drag
  contact 0 was in the middle of; a laptop, whose trackpad cannot
  pinch, gets the wheel about the pointer and the two floating buttons.

The inspector's widgets are surfer's — knob, selector, textinput,
button — and their callbacks only write PARAMS and readouts (a label
cannot change colour and a knob cannot say `440.0`, so freq is a knob
AND a field, Enter committing the field and the knob following it).
The scrim and panel are SIBLINGS, midicontrol's shape: a tap on the
panel that misses a button dies there instead of closing the sheet.
`delete` is a DRAWN red button, a group with the handler on the group.

Not here yet, deliberately: more node types, video, a run/stop
transport, saving a named patch file, and node types in surfer — if a
node graph ever wants a C-side widget it will be after the gestures
have settled in Python, not before.

## amyboard's World page — running somebody else's sketch

`apps/amyboard.py` is the AMYboard panel; its THIRD page is the board.
AMYboard World is where people put their sketches — a `sketch.py` whose
`loop()` the sequencer calls every 32nd note, drawing on the board's
128x128 OLED and reading its rotary encoder — and amyboard.com's editor
is where they browse them. The World page is that browser plus that
board: `python/amyworld.py` and `python/amyoled.py`.

**A sketch runs off AMY's SEQUENCER TICK, not off the frame.** tulipcc
schedules `loop()` with `tulip.seq_add_callback`, a C-side Python
callback tulip2 has not got, so `Runner.tick()` reads `synth.seq_tick()`
(48 PPQ) and calls `loop()` once per six ticks elapsed. Three things
follow and all three are the reason it is done this way rather than off
a frame counter:

- **Stop really stops it.** `sequencer_tick_count` only advances while
  the transport runs (bus_seq.c's `seq_block_start` skips a stopped
  one), so the page's Stop button needs no second mechanism — the
  clock the sketch is on is the clock that stopped.
- **A sketch stays in time with everything else on the machine**, which
  is the whole argument for one transport.
- **Falling behind SKIPS.** More than four 32nds elapsed in one frame
  (a download landing, a page of text drawn) re-anchors and fires once
  rather than replaying the burst. A sequencer that catches up is a
  sequencer that stutters.

**`loop()` takes the tick number, and older ones take nothing, and
there is no way to ASK which.** MicroPython carries no `co_argcount`
and `__code__` is behind a config option that is off in these builds,
so `_call` OFFERS the tick — which serves `def loop(tick)` and
`def loop(tick=0)` alike — and retries with no arguments if the first
call raises TypeError, latching the answer per function so the probe
happens once. If BOTH forms throw then exactly one of the two is the
arity complaint and the other is the sketch's real bug: `_arity_error`
sniffs for "positional" to pick which to headline, and both are printed
either way, so a wrong guess costs a confusing first line and no
information. That double fault is the only path where a sketch's `loop`
body can run twice, and only on its first tick.

**A `loop()` that throws is stopped, not called again.** It is on the
host's frame path, so a traceback sixty times a second buries the
console and takes the frame with it — the crash handler's rule, one
layer down. One traceback to the console, one line in the status bar,
and the sketch is done.

**Two tulipcc LIBRARIES come over under tulipcc's names**, `patches` and
`music`, and those two are the whole list rather than a guess:
counted across the published sketch corpus, what a sketch imports is
`amy`, `amyboard`, `music`, `patches`, and the standard `time`, `random`,
`math`, `sys`, `os`, `json`, `re`. `amyboard` and `sequencer` are the
shims above, `tulip` and `midi` the additive patch, and these two are
files.

They are copied on OPPOSITE terms, which is the part worth keeping:

- `python/patches.py` is a **VIEW** over `build/gen/voices_patches.py`
  rather than a second copy of the same 257 strings. That table is
  generated from amy's own `patches.h`, and the two were compared entry
  for entry — 256 of them, **zero differences** once the bank prefix is
  stripped — so the only work is taking `Juno `/`DX7 ` off, since
  `voices` and the amyboard panel show one bank at a time and a sketch
  indexes a flat 0..256. Two deliberate divergences: index 256 is
  `dpwe Piano`, past the end of amy's baked DX7 bank and so the one name
  this module owns, and the DX7 half is not space-padded to ten columns
  the way tulipcc's is. `drumkit` IS a copy, because nothing generated
  carries its General MIDI column.
- `python/music.py` is a **straight copy**, because it is pure Python
  with no tulip, amy or hardware in it and there is no tulip2 table for
  it to drift against. One change, a plain bug rather than a port:
  `Key.note_in_key` was declared without `self`, so it bound the note to
  `self` and then raised NameError on the `self` in its body — it could
  not work either way round.

The one import in that corpus with no home here is `umidiparser`, in a
single sketch. It is a MIDI-FILE parser and wants a file to parse, so it
is left out until something asks for it — and a sketch that needs it
says so on the status line rather than failing silently.

**`import amyboard` means the BOARD, and tulip2 already owns that name.**
Importing `apps/amyboard.py` presents a screen, so a sketch's import
cannot be allowed to find it: the runner puts a shim in
`sys.modules["amyboard"]` for as long as a sketch is loaded and puts the
app back when it stops. MicroPython's import returns whatever is under
the name in `sys.modules` before it looks at anything else
(`py/builtinimport.c` returns `elem->value`), so the shim is an ordinary
instance rather than a module object. `sequencer` is shimmed the same
way — with one deliberate deviation: its `clear()` clears the SKETCH's
scheduled callbacks and its own tags, not `RESET_SEQUENCER`, because
tulipcc's machine-wide wipe would take the tracker's song and
gamma9001's pattern with it, and a downloaded sketch is not something to
hand that to.

**`sequencer.AMYSequence` gets its tags from `synth.Seq`, and that is
the point rather than an implementation detail.** tulipcc hands them out
from a global counter starting at 0 (`AMYSequenceEvent.SEQUENCE_TAG`),
which is fine on a machine running one sketch and is exactly what
synth.py exists to prevent here — tag 0 is gamma9001's kick drum. So
`_Slots` allocates a block from the machine's pool, lazily and down a
ladder (128, 96, 64, 32) because most sketches schedule nothing and one
that does should still get something when another app holds most of the
pool, and a full pool is a printed complaint rather than an exception
(tracker's rule). Releasing the block on stop is what stops a sketch's
pattern; `Seq._wipe` clears by TAG, so it works even for slots written
behind the block's back.

**And the wire moved under tulipcc's spelling.** There the schedule
rides on `amy.send(..., sequence="tick,period,tag")`; amy dropped that
keyword in 1.2.111 and `ticks=` is the only scheduling primitive left,
so a sketch's `sequence=` would raise `Unknown keyword` on the amy this
repo pins. When the `func` a sketch passed IS amy's `send` — tested by
IDENTITY against `sys.modules["amy"].send`, not by name — the event goes
through `Seq.set()`, which builds today's wire. Anything else is called
the way tulipcc calls it. All of tulipcc's arithmetic is unchanged:
`divider` is the step's note value, `event_length_ticks` is
`4/divider * PPQ`, and `period` is `length` of them (verified: 16ths at
48 PPQ are 12 ticks, four of them a 48-tick bar).

**The host modules are PATCHED ADDITIVELY and never replaced.** Sketches
reach for `tulip.amy_ticks_ms()` and `midi.add_callback()`, tulipcc's
spellings of things tulip2 has under other names. `patch_host()` sets
each only if the module has not got one, once — `sys.modules["tulip"]`
is the running machine, and a stand-in put there would be a machine with
no console. `add_callback` is the one that is not a rename: tulipcc
hands a subscriber the raw three bytes, tulip2 hands it a `Message`, so
the wrapper unpacks `m.data` and is remembered by the pair so
`remove_callback` works.

**Stopping a sketch puts back everything it was given**: the two
`sys.modules` entries, every MIDI subscriber it added (snapshot before,
diff after — which also catches a sketch that used `midi.add` directly),
and silence, by RANGE — `reset=RESET_ALL_NOTES`, because which channel a
sketch played on is not a question that can be answered afterwards. A
sketch whose TOP LEVEL threw gets the same treatment and is the one that
most needs it: it has played notes and subscribed without ever reaching
its `loop`.

**The OLED is drawn with RECTANGLES, because that is what surfer has.**
`framebuf` is not in these builds and a surfer Image cannot be written
per pixel from Python, so `amyoled.Display` is framebuf's API over
`img.fill(colour, x, y, w, h)` on one 128x128 image, shown by a sprite
at whole-pixel scale 2. WHOLE, and that is why it is 2 and not the 1.5
that "half of 3x" would be: the face is an 8px bitmap and a fractional
scale resamples it into grey edges, which is the one thing a pixel
display must not look like. Text is petme128 — the same 8x8 face
`framebuf.text()` draws with, so a sketch's layout lands on the same
pixels as on the glass — rasterised as RUNS: a glyph column is at most
four fills instead of eight pixel writes. `surf_image_fill` is a plain C
loop with no DMA setup, so the cost is the MicroPython call count and
nothing else. Lines are Bresenham with the same run-coalescing rather
than `img.line()`, which is anti-aliased: a soft diagonal on a 128px
panel blown up 3x reads as a smear.

**`show()` PUBLISHES before it damages, and that half is invisible until
it is on hardware.** Every drawing call above is a CPU write, and on the
P4 those sit in cache while the PPA — the thing that will composite the
image — reads physical memory. `img.flush()` is the writeback, a no-op
where the blitter is the CPU (SDL, web); surfer deliberately does not
call it from `fill`/`blit`, because those come in runs and one flush
after the last beats one per call. A `text()` is a hundred fills, so
this is exactly the caller that shape was designed for. Get it wrong and
the desktop is perfect and the panel tears, which is why it lives in
`show()` rather than with whoever notices.

Nothing can be read BACK — `pixel(x, y)` with no colour returns None and
`scroll()` goes via a scratch image — because an Image is write-only
from Python. The alternative is a 16 KB shadow buffer and a Python write
on every fill, which is a real cost for a case no sketch in the library
has.

**The frame runs on every page, the keys only on World's.** A sketch is
running on this board, so going back to SYNTH to turn a knob must not
stop it — but the search box has no business collecting what was typed
at a panel of knobs. The key queue is drained either way, or flipping to
the World page would deliver a burst of stale keystrokes into it. It
does still stop when the APP is backgrounded, which is the app model's
rule and not this page's: notes already in AMY's sequencer keep
sounding, the sketch's `loop()` waits.

**Start/Stop is `sequencer_run`, and that is machine-wide** — the same
thing the web editor's Start/Stop is. synth.py's own note says nothing
should ever send 0, and that rule is about a MUSIC BOX among peers,
which mutes its own `Seq` instead; this is the board's transport, the
button an AMYboard has, and the only one that can stop a sketch fed
from the tick counter behind it. The page says so when you press it.
The tempo knob ADOPTS `synth.tempo()` rather than asserting one, like
every other app on the clock, and follows it if something else moves it.

Only `.py` sketches are listed: the legacy `.tar` environments are a
package this has no way to unpack, and a row that cannot be tapped is
worse than a row that is not there. A downloaded sketch is also written
to `sketches/<name>.py`, so `edit("sketches/foo.py")` opens the thing
that is running — best effort, since the source is already in hand and
a filesystem that refuses it should cost the copy and not the run.

## What time it is

`python/clock.py`, and the whole of it is one distinction: **a laptop and
a browser already know both the time and the zone; the device knows
neither.**

- On the desktop and on web, `time.localtime()` is already local, the
  host OS owns the zone, and there is nothing to set. `clock.host_zone()`
  is true, `offset()` is 0 and `local()` is a pass-through. Applying a
  saved offset there would make 5 pm in New York read as noon.
- The device boots at 2000-01-01 with no RTC battery, and once NTP has
  told it the time what it knows is **UTC**. A zone is not derivable from
  a network — geolocation is a service, not a fact — so it is a setting,
  `prefs.tz_offset`, in MINUTES east of UTC because that is the only form
  needing no database. -300 is New York in winter, 330 is Kolkata.
  Nothing here knows about daylight saving: a fixed offset is right until
  the clocks change and then an hour out until you say so, which is
  honest, and a tz database is not going into 6 MiB of user filesystem.

**The RTC is never written in local time.** It holds UTC and `local()`
applies the offset on the way out, so changing zone is one number rather
than a clock that has to be set again.

**The sync is non-blocking, for net.py's reason.** `ntptime.settime()` is
frozen into the esp32 port and would do this in one line — and it blocks
on a UDP round trip inside whatever frame called it. `clock.poll()` sends
one datagram and reads the reply on a later tick, and the name lookup
runs on net.py's resolver thread (`net.lookup(HOST, PORT,
socket.getaddrinfo)`, the last argument being the seam `make test-clock`
fakes through; the test sets `net._thread = None` so the lookup is made
in line).

**DNS IS ON A THREAD NOW (2026-12-21), in net.py.** `getaddrinfo` has no
incremental form and cost 41 ms in one frame on the P4X, once per host.
`net.lookup(host, port)` starts a `_thread` that makes the call and a
request waits in its "dns" state until `lookup_poll` answers; a second
request for the same host joins the lookup in flight. The esp32 port's
getaddrinfo releases the GIL, which is what makes the thread worth
having. The handle is a three-slot LIST and not an object, because the
unix port runs threads with no GIL and a store into an existing list
slot is one pointer write. No `_thread` (web, Windows, neither of which
resolves here) or a thread that will not start falls back to the call
in line. Measured on the desktop: the call returns in 19 us against a
54 ms lookup. NOT run on a board yet.

**It fires itself when wifi comes up**, on the rising edge, because a
board that joins a network should not need telling to find out what time
it is. Once a day after that — drift, not doubt — and a minute after a
failure.

The task bar draws through `clock.local()` and asks the OS at most once a
minute (see below); a zone change or a landed sync is a change to the
ANSWER rather than to the time, so both call `taskbar.refresh_clock()`.

## The audio tap, and what procedural drawing costs

`drivers/audio_tap.h` is one tap on AMY's output, included by all three
drivers for midi_q.h's reason. amy keeps `amy_out_block` — the int16
interleaved block it last filled — and reading it is a memcpy of 1 KB
that needs no cooperation from the render path:

| | |
|---|---|
| `c_amy.scope(n)` | (left, right), n ints, decimated from the last block |
| `c_amy.levels()` | (left, right) 0..1, the PEAK since the last call |
| `c_amy.spectrum(n)` | (left, right), n ints 0..255, dB, from a 256-point FFT |
| `c_amy.blocks()` | blocks rendered — a real time base, not frames |

**The render hook is only for the PEAKS**, and that is the one thing a
poll cannot do: amy renders 344 blocks a second (128 samples each) and
a frame loop looks 60 times, so a waveform sampled at frame rate misses
five blocks in six and every transient in them. `amy_external_block_done_hook` accumulates
a peak per channel between reads. It runs on the audio thread, so it
does arithmetic on a static buffer and nothing else — midi_q.h's
bargain. On WEB it never runs at all (amy's `__EMSCRIPTEN__` branch
calls a JS hook instead), which is why every accessor refreshes from
`amy_out_block` itself and the hook is an improvement rather than a
dependency.

The FFT is in C for the blunter reason: 2048 butterflies is not
something MicroPython should be asked to do sixty times a second. It is
radix-2, Hann-windowed (a rectangular window smears every partial and
makes a clean synth look noisy), and reported in dB — hearing is
logarithmic and so is every spectrum display anyone has found useful.

**AND A BEAT TRACKER, on the INPUT block, for `tempo`.** Same hook,
same thread, over `amy_in_block` -- the ADC's, the computer's USB
playback on a board with no ADC (usb_gadget.c), the microphone on a
desktop. Three cheap stages: blocks summed into ~9 ms frames whose RMS
rise is a half-wave-rectified onset strength; an onset is a rise well
above its running mean at least 100 ms after the last; every half
second the last ~5.6 s of that is autocorrelated over 250 ms..1.5 s of
lag under a prior centred on 120 BPM, and the best lag is the period;
and a beat GRID at that period, anchored on an onset and nudged by
every onset within a quarter period of a grid point (a PLL, gain
0.4). Beats are emitted from the grid, so a light keeps time through a
quiet bar and a drum scheduled for the next grid point lands ahead of
the transient. `c_amy.beat()` -> (beats, bpm, confidence, last_ms,
next_ms, onsets, level, now_ms), the two times in amy's own
milliseconds so `next_ms - now_ms` is the lead an app has to write a
one-shot into the sequencer; `c_amy.beat_reset()`. Written to show what
the 64-sample block buys: an onset reaches the tracker 1.45 ms after
it reaches the input. `apps/tempo.py` is the app -- a light that
flashes on the count and fades, a kick (`DrumSynth` note 36) written
into a `Seq` ring at the next grid point once per beat index when its
switch is on. **NOT `beats`**: that is the module name gamma9001's
export writes, and a drawer holding one sits ahead of the frozen apps
on the path -- `run("beats")` imported a pattern, nothing took the
screen, and the headless harness ended as designed, which read as an
app dying silently at frame 20.

`apps/audioview.py` is what it is for: scope, waveform, spectrum and
spectrogram, L and R, full width. **It measures its own frame** because
the point of it is partly the question "how fast is procedural drawing
here".

**On the P4 the answer turned out to be mostly about what you DAMAGE,
not what you draw.** Taking the wave view apart on the panel:

| | ms |
|---|---|
| `surfer.tick()`, nothing changed | **16.49** — the panel's own frame, 60.4 Hz |
| `layer.set_offset()` | 3.46 — a band shift, per pane |
| `c_amy.levels()` | 2.17 — before the fix below |
| `img.fill()`, a 2x250 column | 0.57 |

The first number reframes the rest: `tick()` waits for vsync, so 16.5 ms
is the floor and anything under it is free. The wave view went **31.6 ->
17.4 ms a frame — to the floor — without changing a single drawing
call**:

1. **It was damaging the whole pane.** `set_offset` on a fast layer
   band-shifts what is already composed and dirties only the newly
   exposed sliver; calling `damage()` as well threw that away and
   repainted 1024x250 twice a frame. That is the same mistake in reverse
   as the scrollbar rule above — the fast path exists, and asking for a
   repaint on top of it is what makes it slow. **-12 ms.**
2. **`levels()` was re-copying a block the hook already had**, three
   times a frame, out of PSRAM. The accessors only refresh where no hook
   exists (web) now. **-2 ms.**
3. **It was shifting every frame for 1.7 pixels.** A band shift costs
   its AREA, not its distance, so waiting for a few pixels does the same
   work a quarter as often. **-5 ms.**

What was left after that was surfer's, and **surfer was fixed**:
`raster()` tested every edge of the path on every scanline (a 256-point
stroke is ~4000 edges, so a scope trace was four million edge tests a
call) and cleared its whole coverage buffer per row. With an active edge
window and a span-only clear: **113 ms -> 20.6 ms on the P4**, 0.70 ->
0.18 on the desktop.

**And the ERASE strategy is opposite on the two machines**, which is why
audioview measures it at startup instead of choosing. A desktop clear is
0.004 ms against a 0.18 ms polyline — clearing wins by 40x. On the P4 a
clear is 8.5 ms of PSRAM against a 3 ms trace — redrawing the old trace
in the background colour wins. Hard-coding either is right on one
machine and three times too slow on the other.

Where the four views land on the panel, after all of it: **wave 17.2 ms
a frame and spectrogram 17.2 (both vsync-bound, the panel is 16.5),
scope 30.8, spectrum 31.2.**

**And the app's self-measurement was the wrong control variable**, which
cost the spectrogram most of its resolution on the panel: it budgeted
its own frame against a hand-picked 12 ms, cut above that and climbed
only below 4 — a band nothing here is ever inside — so one expensive
frame at startup left it at **27 of its 128 bins for the rest of the
session**. Full detail turned out to fit all along (10.3 ms, loop still
paced at 60 fps). The budget is the WALL CLOCK against the panel period
now, which is the only number that sees the compositor: the scope's own
frame is 7.4 ms inside a 27.9 ms loop. See BENCH.md — including the
runaway that came with the fix, where sampling the wall AFTER the
frame-skip made the measurement proportional to the knob it drove.

**Those are the app's OWN meter, and the loop they run in was measured
later** — see BENCH.md, 2026-07-31. `framebench.py` splits the real host
frame into tick / poll / app, which matters because `surfer.tick()` is
compose PLUS the vsync wait and the two are indistinguishable in a
total. The wave view turns out to run at the panel's full **60.4 fps**
(app 8.2 ms, and the wait absorbing the rest), not the 30 that "17.2 ms
against a 16.5 ms period" reads as: `h_wait_frame` re-anchors and
returns immediately once its vsync has gone by, so the wait collapses
under load instead of adding to it. The scope is the one that is
genuinely slow — **35.8 fps, and 19.5 of its 27.9 ms is COMPOSE**,
because clearing and redrawing both panes damages very nearly the whole
screen. A full-screen redraw is 51.6 fps on this board and that is
bandwidth, so the scope is not slow in Python and is not slow in the
rasteriser: it is slow in the same place a video player would be.

**A WARNING ABOUT MEASURING ANY OF THIS.** Micro-benchmarks typed at the
serial prompt are unusable on this board: an EMPTY list comprehension
costs 477 us an iteration there, which swamps anything smaller than a
few milliseconds and invented a "fixed 490 us per image op" that does
not exist. Time things from inside the app (audioview reports its own
frame) or make the measured call big enough that half a millisecond of
prompt does not matter.

Desktop numbers, for the same calls:

| | ms |
|---|---|
| `img.fill()`, a whole 1024x250 pane | 0.004 |
| `img.lines()`, a 256-point polyline | 0.700 |
| `c_amy.scope(256)`, both channels | 0.008 |
| building those 256 points in Python | 0.023 |
| a frame: scope / wave / spectrum / spectrogram | 2.3 / 0.08 / 0.22 / 0.06 |

**The first pair is the surprise and it inverted the design.** The
classic scope trick is to erase the last trace by drawing it again in
the background colour, on the assumption that a full clear must be
expensive. Here it is exactly backwards — a fill is a memset and lands
in microseconds, a polyline is a per-pixel rasteriser and costs 175
times more — so the scope clears and draws once. That halved its frame,
4.6 ms to 2.3.

The two timeline views never clear anything: they write ONE column per
frame into an image used as a RING and let `surfer.layer`'s offset do
the scrolling, so their cost does not grow with how much history is on
screen. Ten seconds of audio is a pixels-per-BLOCK sum rather than a
pixels-per-frame one — a frame loop that drops to 40 fps must not turn
ten seconds of audio into fifteen seconds of picture.

## Sound files

`play("song.mp3")` at the prompt, `audiofile.play()` in an app
(`python/audiofile.py` over `drivers/media.c`, 2026-12-26): MP3, WAV and
AIFF through AMY's external input, on two `Oscs` (AUDIO_EXT0/1). Python
reads the file and its header; C decodes, resamples to AMY's rate and
keeps a 2.7 s ring in PSRAM that the bus postprocess hook takes a block
from (exec_audio.h's hook, the one that runs on web too).

- **NO THREAD: the host tick decodes**, as much as has been PLAYED since
  the last tick rather than so much a frame. A fixed slice a frame could
  not keep up under a 13 fps app, and four app launches then made a gap.
- **Measured on the Elecrow**: MP3 decode and resample 12-13% of the
  MicroPython core at any bitrate, plus 1-3% reading the card; a 24/96 WAV
  7% + 31%. No gaps through acid at 13 fps and four launches in a row.
- **ONE EXTERNAL INPUT, THREE USERS.** An exclusive program has it first
  (`audiofile.hold()`: the file waits where it was), then a file (`tulip_media_on`, which
  nes_audio.h checks), then the NES, which plays its simulated APU while a
  file is up.
- **The decoder is miniaudio's dr_mp3 with its 16 KB of scratch taken off
  the stack** (`drivers/dr_mp3/mp3dec.h`): that is mp_task's whole stack.
- **A volume of 1 is amp 4.5, not 10**: full scale at 10 is over the soft
  clipper's knee, and most music is mastered to full scale.
- **`rack` takes a file like any other sound**, by its bus; see below.
- **`apps/player.py` is the app over it**: a playlist goes on to the next track
  from `done`, which the host's loop calls with some other app on screen, so
  it takes `synth.owner` itself or the track would be that app's.
- The name is `audiofile` and not `player`: an app's own `player.py` would
  lose to a module the host has already imported.
- `c_media.take()` hands back decoded samples, which is how
  `make test-audiofile` MEASURES every format (length, pitch, side, noise)
  instead of asking whether something played.


## One app's sound as another's input

`synth.Tap(app)` over `drivers/bus_tap.c` (`c_bus`), made for rack's
source menu, 2026-12-26. AMY cannot send one bus into another, so the bus
postprocess hook takes the app's buses out of the mix, finished, and an
oscillator with `wave=CUSTOM` and the Tap's `left` or `right` preset plays their sum
one block later. Neither AMY nor the source app knows.

- **By APP, not by bus.** An app may hold several Groups; `_bus_owner` in
  synth.py records which app asked for each, and `_retap()` works out the
  mask again when one comes or goes. The REPL is every bus the prompt
  asked for, and bus 0.
- **NOTHING IS TAKEN UNLESS IT IS BEING READ.** The hook looks at whether
  a tap oscillator rendered this block, so a reader that is muted, crashed
  or quit gives the sound back with nobody saying so.
- **The master and the app's own level are divided out** of a tapped bus's
  volume (`c_bus.base(bus, v)`), since the reader's bus has them. That is
  what lets `synth.app_volume(name, v)`, rack's volume knob, work with a
  chain and without one: it multiplies the app's buses, and rack multiplies
  the chain's end by the same number, after the drive.
- **CUSTOM IS ONE OSCILLATOR FOR THE WHOLE MACHINE**, shared with `cc.osc`
  by preset: 0..3 are C programs, 100 up these, two a slot. cc.c registers it.
- **rack has one CHAIN per app** (a Tap, two oscillators and a Group),
  made when that app's first effect is ticked and freed with the last, so
  an app with nothing ticked costs nothing. The dry half is a second bus,
  made only once the dry/wet knob leaves wet: there are fifteen. It was
  called `pedals` for its first months.
- **The meter is `synth.meter(app, *groups)`** over `c_bus.meter(mask)`, drawn
  by `python/vumeter.py` for rack and player:
  the app's buses and its chain's together, measured after the taking, so
  whichever is heard is what shows. Its 0 is AMY's full scale, where the
  clipper is. `before=True` measures ahead of the taking, which is how
  player shows the file while rack has its sound. The lit row is one picture cropped with `set_src`, so a frame
  costs nothing until a segment changes.
- **/2 and x2 are rack's, not the tracker's** (`Board.times`): the tracker
  goes on hearing what it hears, and at half its tempo every other beat of
  it is ours, so the sequencer's offset is measured within one heard beat.
- **A Tap has a beat tracker**, `drivers/beat_track.h`, the one
  `c_amy.beat()` runs on the input: a struct, so there can be several, and
  the work is spread over the frames, since a whole pass is longer than a
  block. Its header says how it works. Three things made it hold a real
  record, 2026-12-28 (a 115.00 BPM song read 114.86 to 115.14, and 229 for
  half a minute; now 0.03 out at worst once settled):
  - **It listens to the treble as well as the whole, in dB.** Total level
    hardly moves when a hat lands under a guitar. Nothing else helped as
    much.
  - **The tempo is fitted to over a minute of beats**, not to the last 5.6
    seconds. A third of a percent is a sixteenth out in half a minute.
  - **The bass has a say in which hit is the beat**, and only a say: more
    than about 0.6 and this song's early guitar stab wins.
  Try a change on whole songs, from several places in them, AND on clicks of
  a known tempo: the clicks found a sign error the song had hidden. The
  header builds without MicroPython given a few stub includes, and a song
  takes a second.
- **AND ON THE BAR, AS FAR AS ANYBODY CAN TELL** (2026-12-31). The tracker
  keeps four sums, one per beat, of onsets with the bass counting double
  (`bt_bar()`, `Tap.bar()`, `c_amy.bar()` -> (one, confidence, sums)), and rack
  turns the common sequencer's bar onto it ONCE per lead, when the guess
  has been over `BAR_SURE` for two seconds. Four kicks to the bar say
  nothing and one-and-three is two beats out as often as not, so `bar>`
  beside the tempo turns it a beat by hand and stops the asking. NOT yet
  tried on songs: the tempo fit was, and this wants the same. Three parts:
  - **`Sequencer.hold()`**: while rack leads, `downbeat()` with nothing
    playing keeps the standing anchor and does not start a bar at the
    press. gamma9001 started alone used to move the anchor, and rack then
    spent up to six seconds at 4% getting back on the beat.
  - **`Sequencer.turn(ticks)` moves the COUNT, back** (`c_amy.seq_move_tick`),
    so every running pattern turns together and nothing is rewritten.
    Back replays a beat already played; forward would step over periodic
    note-offs and leave notes hanging. It leaves the tick in progress
    alone, where `seq_set_tick` restarts it.
  - Apps keep their own `phase` from `downbeat()` at start, so moving the
    anchor could never have turned a pattern already playing.
- **rack holds the common sequencer on the beat all the time**: 4% fast or
  slow until they first meet, then by its smoothed error, half a percent at
  most. A tempo reaches bus_seq.c in the next block and applies from the
  next tick, without moving the phase, so a stream of small changes is
  free; with AMY's old sequencer each one lost half a tick.
  `synth.tempo(bpm, nudge)` hides the push from apps that read the tempo. It
  runs on `task.every`, since `frame()` stops in the background.
- `SMULR7` and not `MUL8_SS` for the samples: the MULn family keeps only
  12 bits of each.

## Settings

**It is EIGHT CATEGORIES DOWN THE LEFT and the page beside them** — Fonts,
Colours, Startup, WiFi & Time, World, Taskbar, Update, Devices.
Everything used to be four panels tiled into one 1024x546 screen with
the save row squeezed under them, and every new setting made the fit
worse: the time row went in at 34 px tall because that was the gap
left. Then it was eight TABS across the top on surfer's `tabs` widget
(which this app is why exists), and a ninth would not have fit the
strip at a readable width; a column takes a new category as one more
40 px row, with room for several more, and it is the shape every
settings app a person already knows has. A page is still something you
cannot see the rest of, so each is laid out for itself.

- **`Sidebar` keeps the tabs widget's SURFACE** — `.value` (an index,
  settable), `.page(i)` (a group at the page's origin, so content is
  laid out from 0,0), a callback on a tap — so no page had to learn it
  changed. A row is a GROUP with the handler on the group (the font
  list's rule), and `row_rect(i)` reports where it is for a finger.
- **The selected row is drawn in the PAGE's own colour** with an accent
  bar down its edge (`PANEL` goes to the row and to the page rects
  both), so the row and the page read as one piece.
- **The sidebar owns the showing and hiding.** Nothing on a page
  touches `hidden` — it is write-only on a node, so a page doing this by
  hand keeps its own shadow of which page is up.
- **Reboot / defaults / save stay OUTSIDE the pages**, at the top right.
  They act on the whole file: a save button living on one page reads as
  saving that page.
- **Startup is its own category**: the two switches (the sting, the
  screen), what each is, and a `try it` that runs the whole startup
  over the app with the switches as they stand, from `frame()`.
- `make test-settings` taps the column and then taps where a control on
  ANOTHER page sits, because that is the half a screenshot cannot show —
  hidden is not the same as covered, and a control still reachable under
  the page in front of it would look perfectly fine. Pages are named
  through `PAGE_INDEX` there, never by number, since adding a category
  renumbers everything after it.

That test found a real bug on its first run, and an old one: the colour
picker's callback did `import tulip` to recolour the console live, which
BOOTS a Tulip (see "`import tulip` is a name amy also wants"). Under
`micropython apps/settings.py` the first tap on the picker built a
second machine on top of the first — screen, console and all. It reaches
the host through `sys.modules` now, which is what the reboot button
beside it had been doing all along.

`settings` is the app; **`prefs.py` is the file behind it** — one file of
plain Python in the user's own directory (`tulip_settings.py`), holding
`FONT_SMALL = "ui12"`, `CONSOLE_BG = 0x1234`, `VOLUME = 1.0`. Python on
purpose: tulip already has an editor and a REPL, so a settings file you
can `edit()` and read out loud beats a format needing a parser. It is
EXECUTED, not imported, so fixing it and re-running `load()` takes effect
without the import cache in the way — and a broken one is reported and
skipped rather than taking the boot down with it.

**Boot order matters**: fs.setup() then prefs.load() then the console,
because the console's face and its background ARE settings. That is why
tulip.py reads `ui.FONT_MONO` at call time rather than caching it at
import, and why the "files:" line is buffered until there is a console to
print it to.

What the app changes applies live where it can — a settings screen you
have to reboot to believe is one you stop trusting:

| | |
|---|---|
| fonts | for anything drawn AFTER the change (surfer bakes a label's face when the node is made), so the REPL catches up next boot |
| colour | immediately, via `grid.set_colors()` |
| volume | not here since 2026-12-27: rack has every app's. The master is still a pref (`VOLUME`, sent at boot) and `synth.send(volume=)`, and the defaults button puts it back to 1 |
| time | the zone is device-only for the reason clock.py gives — where the host owns it the row says so and offers nothing. `sync now` returns at once; the answer lands on a later tick |
| wifi | device only (`prefs.wifi_supported()`); the fields are what `wifi.start()` reads at boot, so saving them and rebooting is how a board joins a network |
| world | the machine's TULIP WORLD account, moved here from the world app — the token is a PREF beside the wifi password, so this is its drawer. `ui.world_login()` opens this tab from anywhere (a game's "log in to save your high score!"), via `ui.open_settings(page)`: the ask is consumed in `frame()`, not `activate()`, because `present()` on the app already on screen returns early. The account fields are deliberately NOT in `fields` — that dict is saved to prefs wholesale, and a password does not belong in `tulip_settings.py`. Two textinput facts this tab bought, both now in the app's field helper: **surfer's focus flag only draws the caret** — `ti.key()` types regardless, so "feed every field and let focus sort it out" typed each keystroke into all three boxes at once (the app tracks ONE focused field and feeds it alone); and **a tap on the text row is dispatched to the textinput's own C caret handler**, never to a group underneath, so tap-to-focus goes on the textinput AND its plate group (the binding chains a Python on_touch after the caret move) |
| update | whether a newer Tulip exists, and this machine's way of taking one. The PROTOCOL is `python/update.py` — one GET of the firmware mirror's `latest.json` (https://tulip2-firmware.vercel.app, no-store, written by release.yml every merge), `ui.version_tuple` both sides — and the page is only the asking and showing. **What the action button offers is what THIS machine can do**: web reloads (a reload IS the upgrade there, armed with reboot's two-tap since it loses the same things); a mac running from the .app downloads the notarized zip with a progress bar (net's `progress()`, drawn as ONE image repainted — a rect cannot be resized), verifies the sha, expands it and swaps itself via a /tmp script that waits for the process to die, then `raise SystemExit` — which passes the crash handler's net (it catches Exception, deliberately) and unwinds out of `import tulip`, ending the process the script is watching for. `TULIP_APP_DIR` (exported by launch.sh) is how update.py tells the .app from a `make run` checkout, and its validation is the guard on the DESTRUCTIVE half — nothing less than a real bundle with our binary in it may name itself the swap target. Machines that can only be told a sentence get the sentence with no button (the bar's a-control-that-can-only-do-nothing rule): a checkout git-pulls, a 16 MiB board flashes over USB (no room for A/B — the OTA story above), an iPhone waits on TestFlight. `update.mine()` is `worldnet.built_on` — the upload tag and the update check must never disagree about what version this machine is |
| devices | three sections, and only the first is settable. **Tulip USB devices** is what a computer on the GADGET port sees — serial, MIDI ("your computer sees Tulip MIDI ports"), audio out (the Tulip's mix into the computer), audio in (the computer's audio into the mix) and the disk ("mount your Tulip SD card on your computer" — whether MSC is offered; `share` still does the handover) — as checkboxes over the `usb_*` prefs, and under them **Disks**: one row, the SD card (the flash drawer is LittleFS and never shared), with its state and its share / unshare pair — an ACTION rather than a pref (it happens on the tap, and the rows follow the machine on the tab's slow cadence, so a `share` typed at the prompt or an eject on the computer shows here too; two buttons per row with one hidden, since a button's legend is baked); the camera is deliberately not here (it is an app's `tulip.usb_display` window, not a machine setting); the gadget column is the LEFT half of the page and the two reports below are the RIGHT, headed in the MID face; SAVE hands the set to `c_usb.start()`, which rebuilds the descriptor and re-enumerates, so the computer sees the new set without a reboot. **Tulip USB host** lists what is plugged into the Tulip's own host port from `c_usb.host()`, refreshed every half second while the tab is up; a row's fifth element is why a device is idle, today only "the host port is out of channels" — the FS controller's eight, see the usb_input paragraph under Current state. **I2C** is `c_amy.i2c_scan()` on the shell bus and `c_panel.touch()` on the panel's, labelled where the address is known, scanned once on the tab EDGE — a scan is 112 probes and not something to do per frame. Every section degrades to a sentence on a build without the module, so the tab is never blank on the desktop |

There is also a **reboot** button, calling `tulip.reboot()` — the same
API `reboot` at the prompt uses, which returns a message instead of
resetting on a build whose `machine` has no `reset` (desktop).

**ON WEB IT RELOADS THE PAGE**, and that is a real reboot rather than an
approximation: the wasm is re-instantiated, every C static goes with it,
and the filesystem comes back from IndexedDB exactly as a device comes
back from flash. It goes through `c_fs.reload()` and NOT `import js;
js.location.reload()`, because **syncfs is asynchronous** — a reload
issued from Python races the flush beside it and loses whatever the
session just saved, which for a reboot is precisely the moment you
cannot afford it. The driver reloads from inside the sync callback, so
the write has landed first. Guarded on the attribute the same way
`machine.reset` is; `make test-web` checks the binding exists and that
reboot finds it rather than falling through to "not on this build". It
takes TWO taps and the arm lapses after a few seconds: a hard reset
loses the REPL, every running app and anything unsaved, and this button
is on a touchscreen next to `save`. It reaches the host through
`sys.modules["tulip"]`, NOT `import tulip` — importing that name BOOTS a
Tulip, so a standalone `micropython apps/settings.py` would have
answered the button by building a second machine on top of the first.

The font picker is a LIST, not four dropdowns: the registry has 44 faces
and a 44-item popup is taller than the screen. Each row draws its own
name in its own face at its own line height — the only honest way to pick
a font, and a fixed row height had ui48 writing over its neighbours.

## Emoji

`surfer.emoji("fire")` gives the CHARACTER, so it concatenates:

```python
surfer.label("build " + surfer.emoji("check"), 10, 10, C)
grid.set_row(0, "shipped " + surfer.emoji("rocket"))
```

**There is no emoji API beyond that name lookup, and that is the point.**
Emoji are a surfer FALLBACK FACE — a codepoint no text face carries is
found in a colour set instead of becoming `'?'` — so they are drawn by
`label` and `textgrid` exactly like letters, in both proportional and
fixed-width text, at whatever size the face is. Nothing in tulip2 had to
learn a second way to draw a picture. surfer's CLAUDE.md has the design.

**`"\U0001F525"` works too and always has.** All three targets are built
at MicroPython's EXTRA_FEATURES ROM level, so `MICROPY_PY_BUILTINS_STR_UNICODE`
is on and an astral-plane escape is ONE character with `ord()` 128293 —
the "unicode is annoying in MicroPython strings" worry does not apply
here. The name is for reading it back in six months, not for reaching
something the escape cannot.

Three things that follow, all of which cost something to find:

- **An emoji owns TWO CELLS in a textgrid**, because it is square and a
  cell is not. `set_row` therefore advances by DISPLAY width, so the
  character after an emoji is not written into a cell the emoji covers.
  **`set_cells` does NOT** — its callers (`Console.write`, and vt.py's
  per-cell shadow) do their own column arithmetic and a hidden extra
  advance would desync them. **vt.py counts the width itself now** —
  `_put_wide` advances two and blanks the covered cell, files.py's rule,
  which is what keeps its columns in step with an ssh REMOTE whose
  wcwidth counted two for the same character. Wide is decided per FACE
  (`_termglyphs`): a char is wide iff the emoji fallback answers for it,
  i.e. the face itself does not carry it, because the face wins in
  surfer's lookup — the whole-set answer files.py uses would miscount
  `⏺` on mono16, which the face now carries narrow. **The console counts
  it too now**, which the 🌷 in the one-line boot banner is what forced:
  the rule is `vt.wide_set(face)`, shared rather than copied, because
  the terminal, the console and files.py are three callers of one
  question and two independent copies of it had already been written.
- **`make lint` reads the emoji set.** The Latin-1 rule is still right —
  a codepoint no face carries renders as `'?'`, which looks like a font
  that HAS a `'?'` there — but the set is now part of what *is*
  drawable, so a literal 🔥 passes and one outside the set still fails.
  Read from `surfer/assets/emoji/set.txt`, never written down here, for
  the reason `gen_amy_kwmap.py` gives.
- **An emoji set is not a face.** `surfer.fonts()` does not list one and
  `surfer.textgrid(..., "emoji16")` is refused — it would pass the mono
  test (one box per picture) and then be offered as a console font.

**The sheet is `fontshow`'s THIRD TAB**, not an app of its own. It was
one, and it turned out to be asking fontshow's question: which pictures
this machine can draw beside which faces it has. Two names in the
launcher for one specimen sheet was the accident, and the merge cost a
row of the sheet (four of five, since a tab page is shorter than a
screen) and gained the specimen popup a neighbour that explains it. Its
attributes are all `e_`-prefixed inside `Fontshow`, because that class
already had a `page`, a `show()` and a `groups` belonging to the
specimen pager — two tabs quietly sharing one `self.page` is a bug you
find by watching the wrong list move. **One key queue, drained once, and
`tabs.value` decides what it means**: a space is a character in the
emoji tab's search box and a page turn on the specimen tab, and
`surfer.keys()` is a queue that cannot be read twice.

It is every name in the set, searchable, paged,
with a textgrid strip under it because the grid and the label are
**separate C and fail separately**. Tapping one opens a SPECIMEN — that
emoji in every fixed-width face the build has (6x8 up to 16x32, each in
a real cell beside two letters, because "does it fit" is a question
about what it sits next to) and across the proportional ramp to ui48.
It is also where the size-matching is visible: a face takes the largest
emoji set that fits its line box, and 16 is the largest there is, so
everything above ui16 wears one — the panel says so rather than leaving
it looking like a bug.

**A textinput has no keyboard of its own.** It draws text and a caret
and nothing else, so an app must drain `surfer.keys()` and feed it —
atlas and midicontrol both do, and this app shipped for an hour without
it: the field held focus, showed a caret, and could not be typed into.
The test is the more interesting half, and the reason it is written down
here: it set `.text` directly, which drives the filter perfectly on an
app that is completely dead to a human. **A test that assigns to a field
is a test that passes on a broken one.** `make test-emoji` asserts what a
screenshot cannot — it reads the FRAMEBUFFER to prove the picture
reaches its second cell in its own colour, and drives the sheet's taps
through surfer's touch queue, since a handler on the picture's label
instead of the cell's group looks identical in an image and is dead
everywhere the name is.

**The cost is real, it is surfer's, and on the P4X it is the binding
constraint.** 403 emoji at 12 and 16px is 758 KB of ARGB against
1.25 MiB for all 45 text faces; emoji are pictures, not shapes, so the
A1 packing that makes a font atlas cheap cannot apply.

**There was a 24 as well and it had to go.** With it the P4X image was
7,262,944 bytes of a 7 MiB app partition — **77 KB spare**, which is one
font away from a build that does not link. That board's 16 MiB is FULLY
ALLOCATED (7 app / 5 vfs / 3.9 drums), so the partition cannot grow
without shrinking the user filesystem, and changing it reformats the
board. Dropping emoji24 bought 998 KB back. What it costs is visible in
the specimen: every face above ui16 wears a 16px picture. The other
lever is `set.txt`, which scales both sizes together.

**AND THE KNOB FILMSTRIPS WENT THE SAME WAY, BY BEING BAKED AT FIRST
USE.** The three A8 strips (knob 64, knob 40, selector 56, 64 frames
each) were 565 KB of the image's rodata — and the P4 was copying them
into PSRAM at init anyway, because the PPA cannot read flash. surfer's
`src/widgets/art.c` renders them into that PSRAM the first time a
widget of the size is made, from a line-for-line C port of the
generator's faces held byte-identical by surfer's own test; the frame
path is exactly what it was. Measured here before choosing that shape:
drawing a face through the shape API on EVERY value change is 2.6 ms
per knob on the P4X (0.26 for the pointer alone), where a frame-index
write is nothing — ten automated knobs would have been a dropped frame.
The bake is 30 ms for the 64 px knob, 13 for the 40 and 21 for the
selector on the P4X (body ink once, the pointer patched per frame), and
lands once, in the first such widget's app `build()`; every widget after
it costs 0.1 ms. The image went **7,339,840 -> 6,778,400 bytes**, from
192 bytes of partition spare to 561 KB.

## Fonts: none live here

Every face tulip2 draws is a **surfer built-in, reached by name** —
`surfer.label(s, x, y, c, ui.FONT_BIG)`, `surfer.textgrid(..., ui.FONT_MONO)`.
This repo bakes nothing, ships no TTF, and freezes no font module;
surfer's `gen` (already a prerequisite of `mpy` and of the device build)
produces the whole registry. `surfer.fonts()` lists what exists,
`surfer.fonts(True)` the monospace subset — a textgrid sizes its cell
from 'M', so surfer refuses a proportional face outright.

The house faces live in **`ui.py`**, in one place, because every app
draws with them and the point of a house style is changing it in a single
edit. tulip.py takes them from there; so does every app.

| | face | |
|---|---|---|
| `FONT_SMALL` | `ui12` | Roboto, antialiased |
| `FONT_MID` | `ui16` | |
| `FONT_BIG` | `ui28` | |
| `FONT_MONO` | `mono16` | DejaVu Sans Mono — the console and the editor, since a textgrid sizes its cell from 'M' and surfer refuses a proportional face |

Button and dropdown labels are drawn inside **surfer**, not by the app,
so ui.py also calls `surfer.widget_font(FONT_SMALL)` — otherwise every
piece of chrome in the system quietly disagrees with the text beside it,
which is exactly what happened when the house moved to the AA ramp and
the buttons stayed on 8px bitmap Helvetica. It applies to widgets built
after the call, and nothing is built before it.

**The AA ramp only became usable when surfer fixed two things.** fontbake
read SIZE as ascent-descent, so every face came out ~32% smaller than its
name (`ui12` was a 9.1 ppem bake), and stb_truetype interprets no hints,
so a stem thinner than a pixel spread over two columns at 30-50% each and
never reached ink — unhinted Roboto at 9 ppem is **0.0% solid**. With
ppem sizes and FreeType's autohinter the names mean what they say and the
stems are solid (ui12 is 29.6% solid), which is the whole difference
between AA text that reads and AA text that smears.

The bitmap alternative is still there and still good: `helvR08/12/18`
(Adobe X11 Helvetica, a separately DESIGNED bitmap at each size) and
`bigblue12` for the console. Swapping the four names in ui.py goes back.

**Centre labels by MEASURING them.** A label node carries the width of
its own text once built (`n.w`), so `x = cx - n.w // 2` is exact at any
face. Estimating px-per-glyph works right up until the house font changes
underneath and every legend on a panel drifts into its neighbour, which
is exactly what happened to tb303's silkscreen and gamma9001's wordmark.

On the desktop, **`SURF_NATIVE=1`** draws one framebuffer pixel per
PHYSICAL display pixel (~220dpi on a 2x laptop) instead of per point
(110-140dpi), which is much closer to the P4 panel's 169dpi — the default
window always errs coarser than the hardware, and that is most of why a
face can look worse in the window than on the glass.

A new size is a rule in **surfer's** Makefile plus its name in
`TTF_NAMES`, never a bake here. `import fontshow` (or `make fontshow`)
draws every registered face, one line each, with its measured metrics.

## The web build

`make web` is the whole machine in a canvas: the same Python, the same
apps, AMY making the sound and Web MIDI carrying the notes. Three C
drivers exist only here — `fs_web.c` (IDBFS), `midi_web.c` (Web MIDI as
a third `c_midi`), `amy_web.c` (a third `c_amy` on miniaudio) — and each
is written to the surface the Python above it already had, so
`python/midi.py` and `python/synth.py` do not learn which target they
are on.

Four constraints the browser imposes, all documented at the head of
`drivers/amy_web.c` and worth knowing before touching it:

- **AMY renders on the MAIN THREAD, ahead of time, and an AudioWorklet
  only plays what it is posted.** amy's own web build renders inside the
  worklet, which wants `-sWASM_WORKERS=1`, hence SharedArrayBuffer, hence
  COOP/COEP headers; posting finished samples needs none of that. It was
  miniaudio's ScriptProcessorNode until 2026-12-23 and it CRACKLED: asked
  for a 64-sample period it gave its minimum, 256, which is 5.3 ms on the
  thread that also draws the frame, and Chrome plays the OLD buffer again
  when one is late. `make bench-web-audio` records what reaches the
  speakers and counts that: strings.tx with the page slowed 4x replayed
  2.6 s in 6, and 0 now. The queue is 2048 frames (43 ms, which is also
  how late a note is), and grows to 6144 on a page that keeps running dry.
  `__tulip_audio.stats()` in the browser console says where it is. The
  `emscripten_lock_*` no-ops in that file must be DELETED the day AMY
  renders in a worklet — they would be a data race.
- **No ASYNCIFY**, so nothing may suspend the VM. That is the same rule
  `task.py` and `net.py` are built around.
- **No `emscripten_set_main_loop`.** amy installs one and it would fight
  tulip's rAF loop. `c_amy.pump()` does that loop's three lines from
  tulip's own tick instead.
- **Nothing sounds until a human clicks.** An AudioContext made outside
  a gesture starts suspended and drops every render silently, which
  looks exactly like a synth that does not work. The page resumes it on
  the first pointerdown or keydown.

**INCOMING MIDI HAS TO BE HANDED TO AMY HERE, and nothing else does
it.** On the P4 and the desktop the bytes arrive THROUGH amy — its own
receive path plays the note and then fills the ring `midi.py` reads — so
by the time Python sees a message it has already sounded. In a browser
the ports are the Web MIDI API (`c_midi`) and the synth is miniaudio
(`c_amy`): two separate objects that meet nowhere but in `midi.py`. So
`_take()` feeds every drained message to `c_amy.midi_bytes` when the two
backends differ (`_SPLIT`), including when nobody has subscribed —
that is what makes a plugged-in keyboard play the machine with no app
running, the way it does everywhere else.

The symptom of not doing it is a strange one, and it was reported
exactly this way: **the MIDI monitor lists every note you play, and
voices and amyboard sit there silent while their own on-screen keyboards
work fine.** Every layer works; the wire between two of them was never
run. `inject()` on web therefore pushes into the QUEUE only and lets
poll() play it — feeding both would sound every injected note twice.

**IT FITS A PHONE, and that is three lines of CSS rather than anything
in Tulip.** Without a viewport meta a phone lays the page out at 980px
and then clips it: 1024 wide with nothing scrollable means the right
edge and the task bar are simply gone, which is what the first mobile
report was.

**THE CANVAS IS 1024x600, SCALED TO FIT — the same screen every other
build of this machine has.** A phone runs a 1024x600 Tulip shrunk to
its width: every layout number in the system true, none of them the
right SIZE for the screen it is on, and that is the trade being made on
purpose. The alternative was tried and is still here, one query
parameter away.

**`?fit=1` MEASURES THE VIEWPORT AND BUILDS THE MACHINE THAT SIZE.**
`fit_canvas()` in index.html takes the box the machine gets (the
viewport less the hardware strip, the virtual pad's band and the safe
areas — the same four numbers the canvas CSS reserves, read off the
same custom properties so the two cannot disagree), publishes it as
`__tulip_screen`, and `drivers/web_ui.c` hands it to `ui.py` through
`c_web.screen()`. One canvas pixel is one CSS pixel there, which is
what makes a point a point.

What that costs, and why it is not the default: the web build stops
being ONE KNOWN SCREEN. Every layout number in the machine derives from
`ui.W`/`ui.APP_H`, so a browser tab becomes a shape nobody has laid
anything out for, and a link somebody shares looks different to
whoever opens it. The other four targets each have a screen with a
datasheet; this is the one where the "screen" is whatever window
happened to be open. `?fit=1` is the `?pad=1` / `?kbd=1` idiom this
page already uses, so the two behaviours are a URL apart rather than a
rebuild — and `make test-web` pins the DEFAULT at 1024x600, because the
older check only said the canvas and Python agreed, which they would at
any size the headless window happened to be.

**ONCE, and a rotate letterboxes rather than re-measuring**: surfer's
framebuffer is allocated at init and every layout number in every
running app came from it, so a phone that boots in portrait under
`?fit=1` is a portrait machine until it is reloaded. The CSS keeps the
same `min(100vw, 100vh * cw/ch)` fit either way, with the aspect a
custom property rather than 1024/600 — and `image-rendering: pixelated`,
because at devicePixelRatio 3 an unscaled canvas is an exact 3x and
smoothing it is three pixels of blur on every stroke of a bitmap font.
`touch-action: none` stops a double tap zooming the machine you are
trying to press, and the hardware strip hides itself under 480px of
height — in landscape a phone has no room for chrome, and the machine
is what you came for.

**A PHONE GETS A VIRTUAL PAD**, because a machine you steer with
`surfer.pad(0)` has no arrow keys there: a d-pad bottom-left and the
four face buttons bottom-right, page chrome like the hardware strip.
It feeds `surfer.pad(0).set_dpad()/set_buttons()` through Python — the
MIDI menus' split (the page reads the browser, Tulip is changed through
its own API) — and writes the HARDWARE source, so the keyboard map on
source 1 still ORs in and nothing downstream learns where the input
came from, which is the pad layer's whole point. Four decisions:

- **FIXED to the viewport corners, not in the flow.** In portrait the
  corners are the letterbox under the canvas; in landscape they are
  where thumbs already are, semi-transparent over the canvas edges —
  the mobile-game layout — and the canvas is never resized for a strip
  landscape cannot afford. The button diamond starts 66px up because
  the bottom-right 10px corner is the soft keyboard toggle's.
- **The d-pad is ONE surface, not four buttons**: bits come from where
  the finger IS (angle thresholds, dead centre), so rolling from up to
  up+right is a move rather than a release-and-press, and a diagonal
  is two thresholds crossed at once — what an 8-way hat is.
- **The buttons are A/B/X/Y and nothing else.** X and Y are what the
  NES app reads for START and SELECT, so no fifth button is invented.
  Calls cross into the VM only when the bits CHANGE; a resting finger
  costs nothing per frame.
- **Handlers install unconditionally; only visibility is gated** (touch
  devices, or `?pad=1` — the soft keyboard's `?kbd=1` lesson). That is
  what lets `make test-web` put a synthetic finger on the east arm and
  the A button and ask the PAD ITSELF what a game would read — a
  handler on the wrong element looks identical in a screenshot. It
  checks the release too, because a pad stuck on is worse than none
  and the release path is the half a demo never exercises.
  (`setPointerCapture` throws on a synthetic pointer, so it is wrapped
  — capture is a nicety for a finger that wanders off the pad.)

**A FILE DRAGGED ONTO THE WINDOW IS SAVED**, into the same IndexedDB
filesystem everything else here lives in — which is how you get a `.py`,
a `.nes` or a song onto a machine that is a browser tab and has no
`scp`. It lands in the working directory, so a module dropped there is
importable by name at the prompt and shows up in the launcher.

The split is the MIDI menus' exactly: **the page reads the browser, and
Python decides where it goes.** Only the page can read a DataTransfer —
it is not reachable from wasm — so it hands each file's bytes to
`globalThis.__tulip_drop(relpath, bytes)`, the hook `drivers/fs_web.c`
installs at mount, and the page never names a path. `tulip.drops()` then
empties the staging directory into the cwd and reports. Four things it
has to get right:

- **Both `dragover` AND `drop` must `preventDefault`**, or the browser
  does what it does with any dropped file — NAVIGATES TO IT — and the
  machine, every running app and anything unsaved go with the page. The
  swallow is installed at page scope before the wasm has even loaded,
  because the eight megabytes are exactly when a drop is most likely and
  `dropzone()` does not exist yet.
- **Staging is OUTSIDE the mount** (`/tmp/tulip2-drop`, MEMFS). Inside
  it, a `syncfs` landing mid-drop would write a half-handled file into
  IndexedDB and leave it there for the next boot to find, and an orphan
  in the user's own directory is worse than no drop at all. The cost is
  a copy rather than a rename, which is nothing against the FileReader
  that just ran; `fs._copy` chunks it, because a dropped ROM is a
  megabyte and `read()` would hold two of it.
- **A DataTransfer GOES INERT the moment the handler yields.** Every
  item, entry and File comes off it before the first `await`, or the
  files read afterwards are empty and `webkitGetAsEntry` answers null.
- **A dropped FOLDER only exists through the entries API** — a
  DataTransfer's file list simply does not contain one — so the handler
  walks `webkitGetAsEntry` when the browser offers it and falls back to
  the flat list when it does not. `readEntries` answers a BATCH at a
  time and an empty one means done; one call is not the directory.

An existing file is **replaced**, and the console says so. Landing
beside it as `name-1.py` would leave the stale copy as the one `import
name` still finds, which is the opposite of what dropping an edited file
means. And the report goes two ways, because the console is only on
screen sometimes: always written there, so it is in the scrollback when
you get back to the prompt, and `ui.alert` over the top when an app is
covering it — a file arriving with no word anywhere is indistinguishable
from a drop the browser ignored, which is what dragging onto a canvas
normally does.

`make test-web` dispatches a real `drop` with a real `File` in a real
`DataTransfer`: everything above is wiring, and the bytes reaching a
file are the easy half.

**THE HEADER SAYS WHAT THIS IS AND CARRIES THE DOWNLOADS** (`#top`):
a sentence, the way to GitHub and the docs, and a button each for Mac,
Windows and Linux with the visitor's own lit. The links are fixed URLs
into the firmware MIRROR (`tulip2-firmware.vercel.app/<asset>`), which
release.yml redeploys with every release, so the page never names a
version. Its measured height is `--hd`, which comes out of the canvas
calc the way the strip's 44 px does, so nothing has to scroll. It gives
the room back where the machine needs it: gone under `?play=0` and
`?fit=1`, while the virtual pad or the soft keyboard is up, and on a
phone in landscape once the machine has started.

**`faq.html` IS THE FAQ**, a plain page beside the machine, linked from
the header and the README. Its differences table is the README's own:
`tools/web_faq.py` renders it in when `make web` runs, so there is one
copy to edit. The sign-up form posts to EmailOctopus URL-ENCODED, because
a bare `FormData` goes as multipart and is answered 415.

**MIDI ports and the microphone are the page's business, not Tulip's**,
so `bindings/tulip2/web/index.html` draws a strip under the canvas: two
port menus and an `audio input?` checkbox, the same three controls
tulipcc's page has. Two things about it:

- **The menus are READ from JavaScript and WRITTEN through Python.** The
  list of ports is a fact about the browser (`__tulip_midi_access`);
  choosing one is a change to Tulip's state, so it goes through
  `c_midi.select()` and the driver stays the only thing that knows how a
  port is wired. `-1` means ALL, which is the default and what the other
  two targets do — amy's CoreMIDI backend talks to every destination —
  and `access.onstatechange` re-applies the SELECTION rather than
  reopening everything, or plugging a keyboard in would silently undo
  the choice you just made.
- **Audio in is a device rebuild, not a flag.** miniaudio decides
  playback-vs-duplex when the device is created, so `c_amy.audio_in()`
  tears the device down and makes it again. It is off by default because
  turning it on makes the browser ask for the microphone, and a page
  that asks for the mic to play a drum machine is a page people close.

**Every app ships.** parallax was the last one out and its exclusion was
never about size — it is 34 KB and its baked scenery 87 — but about the
stale `import repl` branch that made it unimportable in a browser at
all. That went when the web smoke test found it, so it ships now.

The 3.7 MB drum banks are linked in (see the note above);
`amy/build/drums_bin.c` is 17 MB of C, and `amy_web.c` hands amy the
blob at start (`amy_set_gamma9001_pcm`), so the gamma banks (presets
256+) sound in a browser; `make test-web` asserts it by sample length
(`c_amy.pcm_len(256)` is 18889). A build WITHOUT the blob does not go
silent, it falls through to sample 0, which is amy's behaviour and what
a device with an unflashed `drums` partition does.

**WHICH ROM BANK amy bakes is a compile-time flag, and getting it wrong
is audible and nothing else can see it.** `-DGAMMA9001=1` makes `amy.c`
include `pcm_gamma808.h` — the TR-808 set, 19 samples — where the
default is amy's generic `pcm_tiny.h` at 11. gamma9001's own kit IS
presets 0..18 of the 808 bank, so a build without the define runs off
the end of the map: `pcm.c` clamps `preset >= pcm_samples` to 0, which
with `AMY_WAVETABLE` leaves 11..15 pointing at the WAVETABLE entries.
A drum machine playing raw wavetable data — reported from the browser
as "corrupt drum sounds", with no error anywhere and every test green.
The desktop had the flag from the start and the web build did not, which
is the same class as the pool sizes: **an app has to get the same answer
in a tab as on a laptop.** `c_amy.limits()` reports `pcm` now (24 = 19 +
5 wavetables) precisely so a test can ask, and `make test-web` does —
verified to fail with `pcm: 16` when the define is taken away.

**A BUILD IS A URL.** `make web` content-stamps the two big files —
`micropython-<hash>.{mjs,wasm}`, hashed over both together since the
loader and the binary are a matched pair — and rewrites the two names
in `index.html` (`tools/web_stamp.py`). That is what makes an immutable
year-long cache the honest answer rather than a trap: the wasm is 8 MB
and changes only when this repo does, so with a FIXED name a phone that
has loaded it once is entitled to keep it for a year and no amount of
redeploying reaches it. Reported from an iPhone as a page that would not
update; the workaround is a hard reload, which is not something you can
put in a link you are sharing.

**A hash rather than a timestamp**, and that is the choice worth
keeping: both bust the cache, but a hash also does NOT bust it when
nothing changed, so redeploying an unmodified build leaves every
visitor's 8 MB where it is. `index.html` is `no-store` — it is a few KB
and it is the one file that says which build this is.

The plain names still work: the source page loads
`./micropython.mjs` and a `WASM_URL` const, and the stamper rewrites
both, so `build/web/index.html` opened before it ran still boots.
emscripten's `findWasmBinary()` checks `locateFile` before falling back
to `new URL(...)`, which is the hook the page uses to point at the
stamped binary.

**A PUSH TO MAIN IS THE DEPLOY.** `.github/workflows/web.yml` builds
and puts it on Vercel on every push that touches something reaching the
browser (path-filtered; `workflow_dispatch` is the button for a
submodule bump the filter missed). That is the answer to "how does the
site update" — never tell anybody they must run a deploy by hand after
pushing; the public build being whatever was last on somebody's laptop
is exactly what the workflow exists to end, and it already shipped a
stale wasm once. `make web-deploy` still works and is the manual
fallback: `build/web` is three files and a `vercel.json`, so Vercel
serves it as static hosting with no build step of its own (needs
`vercel login` once). **No COOP/COEP headers**, unlike tulipcc's page —
this build takes miniaudio's ScriptProcessorNode path precisely so it
needs no SharedArrayBuffer, which is what those headers exist to
unlock. The only ones that matter are the wasm's content type and an
immutable cache on it: 8 MB that changes only when this repo does.
**The public link is `tulip.computer/2`**, which is a rewrite in a
different repo onto this same deploy — see "tulip.computer/2" below.
Nothing here changes for it, which is the point of doing it that way.

**...AND A PUSH TO MAIN IS ALSO THE RELEASE.** `release.yml` builds
both boards (on the self-hosted runner, sourcing the machine's own
~/esp/esp-idf-v5.5.1 / v5.5.3 — the two-toolchains rule, and exactly
the Makefile's IDF_V1X/IDF_V3X defaults; `PANEL=normal` for now) and
the mac .app (`make app` on the same runner —
`[self-hosted, curious]`, the mac studio; it was the bench's mac mini
until the budget ran out — because GitHub's hosted macOS runners bill
at 10x and that one job is
what ran the org's Actions budget out in August 2026; its signing
step therefore uses a private keychain in RUNNER_TEMP, signs by the
identity's SHA-1 fingerprint since the runner mac's own login keychain
holds the same Developer ID, and joins/leaves the user search list —
off the list, codesign cannot reach the private key headless and
dies errSecInternalComponent), then publishes the set as a GitHub
Release tagged
`v<VERSION>` — named off the build_info the binaries CARRY, not
recomputed, so the release cannot claim a version its contents are
not. Asset names are version-less (`tulip2-esp32-p4x.zip`,
`tulip2-macos.zip`, `drums.bin`, `latest.json`) so
`releases/latest/download/<asset>` is a fixed URL per target;
`latest.json` is the OTA manifest — version, commit, per-target
sha256/size — and is what a future settings "check for updates" reads.
Because the repo is PRIVATE (release assets need auth), the publish
job also MIRRORS the newest set to a second Vercel project,
`tulip2-firmware` — same account secrets as web.yml, deliberately not
its PROJECT_ID, since a Vercel deploy is an immutable snapshot and
deploying firmware "into" the web project would replace the site.
Everything on the mirror is `no-store`: the names are stable and the
bytes change under them, which is the stale-wasm bug's shape with a
firmware image on the end. The release keeps history; the mirror is
only ever latest, which is the only set an upgrade wants. Mac signing
is GATED ON SECRETS: with `MACOS_CERT_P12` + `MACOS_CERT_PASSWORD`
set, the job re-signs the bundle inside-out with Developer ID +
hardened runtime (one entitlement, unsigned-executable-memory, for
MicroPython's native emitter), notarizes through testflight.yml's
ASC_* key, staples, and only then cuts the shipping zip; without them
it ships ad-hoc, which runs where it was built and NOT as a download —
Gatekeeper quarantines a downloaded ad-hoc .app outright.

`make test-web` is the check, and it is a REAL browser: headless Chrome
driven over the DevTools protocol by node, no npm install (node ships a
WebSocket client and an http server). It boots the page, asserts the
banner, imports every app `ui.modules()` lists and fails on a traceback.
That last part is the whole point — **this build's failures all print a
traceback to the console and let the page carry on looking perfectly
fine**: a module missing from the manifest, a QSTR the build did not
rebuild for, a C entry point amy's package getattrs. It found three on
its first run: `c_amy.ticks_ms`/`seq_tick` missing here but present in
the other two drivers (so both card games failed to import — they stir
those clocks into their shuffle seed), and a stale `import repl` branch
in voices and parallax, left over from surfer's own web arrangement,
where tulip2's answer is simply `scr.present()` like every other target.

And the trap that cost five rebuilds: **MicroPython does not rebuild for
flag or QSTR changes.** After touching the variant's defines, `rm -rf
micropython/ports/webassembly/build-web` or the link succeeds and the
name is not there.

**On the ESP32 build a QSTR that lives in a HEADER'S MACRO is found only
when the `.c` that expands it is rescanned** -- `MP_QSTR_overloads` in
audio_tap.h's table failed the link (`undeclared here`) until
`drivers/amy_p4.c` was touched, because makeqstrdefs re-preprocesses
only sources it thinks changed and a header edit is not one. `touch`
the driver, or `rm -rf` the port's build dir.

**The QSTR half of that is automatic now.** `make mac` and `make web`
delete their build directory when anything in `drivers/*.h` is newer
than the last QSTR scan — which is where our QSTRs hide, since
`audio_tap.h` and `midi_q.h` emit them from behind a macro and the
scanner never sees a header as a source. Two gentler fixes were tried
and neither works: dropping `genhdr` alone leaves makeqstrdefs taking
the old set out of its per-source cache (it re-preprocesses only CHANGED
sources), and touching the `.c` files as well gets the new QSTR in
twice — "redefinition of enumerator", the failure this note already
records. A full rebuild is ~9s for web now that both targets use every
core, and it only fires when a driver header actually moved.

**AND THE PRE-BUILT ARCHIVES HAVE THE SAME DISEASE ONE LAYER DOWN,
which built a machine that crashed at boot on one laptop and nowhere
else.** `build/amyweb` and `build/nesweb` are compiled by hand-rolled
emcc rules outside every dependency tracker, and those rules named only
the `.c` — so an amy submodule bump recompiled exactly the files git
rewrote, and a file untouched upstream (`filters.c`) kept an object
compiled against the OLD `amy.h`. One field added mid-struct
(`amy_config_t` grew `ram_caps_oscs` in 1.2.145) shifts every later
offset in `amy_global`, so the fresh `bus_reset` called the stale
`filters_init`, which read `amy_global.bus` at the old offset —
`amy_start` died with "memory access out of bounds", after the banner
(printed before anything that can fail) and before `status` cleared, so
`make test-web` said "never booted" over a console whose last line was
the banner. CI deploys were fine, because a fresh checkout has no stale
objects to mix — which is exactly what made it read as a harness bug.
The object rules carry the headers as prerequisites now
(`AMY_WEB_HDRS` / `NES_WEB_HDRS`); a checkout poisoned BEFORE the fix
stays poisoned, since the stale objects are newer than the headers —
`rm -rf build/amyweb build/libamy_web.a` once. Diagnosed with
`JSFLAGS += --profiling-funcs` in the web variant, which keeps the wasm
name section so a browser stack names C functions instead of
`wasm-function[1164]` — worth remembering before the next black-box
wasm crash.

## The iOS app — parked

**EXPERIMENTAL AND NOT KEPT UP TO DATE.** It ran (boot, REPL, AMY,
CoreMIDI, multitouch, TestFlight) and was retired before the first public
release: nothing builds it any more, CI included. `ios/README.md` is the
whole design and how to revive it; `ios/ios.mk` holds the old make
targets. The `c_ios` hooks in `ui.py` and `tulip.py` stay, since they
are guarded imports that cost the other targets nothing and the parked
code needs them.

## Which build am I looking at

**THE BANNER IS ONE LINE**, on every target, and it is the whole boot:

```
Welcome to Tulip 2 🌷 20260818-18 web
```

It was four lines and a module list — the resolution, the build, an AMY
hint, the wifi, where the files are, and every module on the path — and
a boot that says six things is a boot nobody reads. The one fact worth
having on screen every single time is WHICH BUILD THIS IS; the rest
either never changes, is reachable at the prompt (`ui.modules()`,
`pysh.ls`, `pysh.pwd`), or was a hint rather than a fact. The VERSION
carries the date, so the build timestamp and the sha came off the line
too — settings' Update tab shows all four fields for whoever wants the
detail, and a build with NO version (no git, a shallow clone) falls
back to the old `build <stamp> <sha>` form, because a machine must
still name itself. Every CI checkout is `fetch-depth: 0` for exactly
this: the stamper refuses a shallow clone, and a deploy that cannot
name its own version is the `-0` release bug's shape.

**What survives is the EXCEPTIONS.** A boot note prints only when
something went wrong — a home directory that could not be made, an AMY
that found no shell — because a silent failure is worse than a second
line. The drivers went quiet on success for the same reason: both
`amy_desktop.c` and `amy_p4.c` used to `printf` a running line to
stdout, and what the P4's named (which of the two bench rigs is live,
whether the CV chips answered) is a question about the HARDWARE that
`c_amy.limits()` and the cv calls answer on demand.

**The 🌷 is why `Console.write` had to learn about wide glyphs**, and
that closed a gap this file used to record as "the console is still not
emoji-aware". An emoji owns TWO cells and `set_cells` does not advance
for it — deliberately, since a caller of `set_cells` keeps its own
columns and a hidden extra step would desync it — so the console counts
the cells itself and blanks the covered one, files.py's rule and vt.py's.
`vt.wide_set(face)` is that rule, shared rather than copied: the
terminal, the console and files.py are three callers of one question,
and this repo had already paid for two independent copies of it.
The one thing still on stdout and not the glass is the desktop's
`stdin:` hint, which is deliberate — nobody discovers that feature by
staring at the window.

`tools/gen_build_info.py` writes `build/gen/build_info.py` (VERSION,
BUILD, COMMIT, BRANCH, TARGET) and the shared manifest freezes it, so the two
targets that most need it are covered: **a flashed board and a deployed
page look exactly like their predecessors**, and the stamp is the only
thing that says otherwise. The desktop reads it off `sys.path` like any
other generated module.

- **Three fields, because any one is misleading alone.** VERSION is the
  release NAME — `YYYYMMDD-N`, the commit's UTC day plus which
  first-parent commit of that day it is, 0-based — derived from the
  COMMIT and not from the build event, so rebuilding the same commit
  anywhere gives the same version, which is what lets an OTA manifest
  and TULIP WORLD's `built_on` tag name one. Readable where a sha is
  not, and ORDERABLE: compare the two halves as integers, never the
  string (`20260818-10` sorts before `20260818-2` as text). BUILD is
  when the binary was made — what "did my flash take?" and "is the tab
  serving the new wasm?" actually ask. COMMIT is what it was made FROM,
  with a `+` for a dirty tree (VERSION wears it too), which is the
  difference between a version somebody else can check out and one only
  you have.
- **It goes to stdout AND the glass**, and each has a reader the other
  has not: stdout is the serial console on the board (so a flash is
  confirmable before the panel is even up) and `console.log` in a
  browser, while the glass is what somebody sitting at the machine
  reads. The stdout one is printed before anything that can fail.
- **A FORCE prerequisite**, because a stamp only as fresh as whatever
  happened to change is not a stamp. The price is that device and web
  re-freeze one small module and relink each build; if that ever costs
  more than it is worth, the lever is to rewrite only when COMMIT moves.
- **`make test-web` asserts it in a real browser** — the shape of the
  line and that it says `web`. That is not ceremony: a fixed wasm
  filename once let phones cache an old build for a year (see the web
  build's content stamping), and this is the check that would have
  caught it from the outside.

`make mac` is `.PHONY` and always relinked anyway, so nothing got slower
on the desktop.

## Builds use every core

The top Makefile sets `MAKEFLAGS += -j$(JOBS)` with `JOBS` taken from
`sysctl -n hw.ncpu` (`nproc` on linux, 4 if neither answers), and surfer's
own Makefile does the same. MAKEFLAGS rather than a `-j` per recipe line,
because that carries the JOBSERVER into every sub-make — mpy-cross, the
unix and webassembly ports, surfer — which is where all the time is, and
a `make -j2` on the command line still overrides it.

Measured on a ten-core laptop, clean builds: **`make web` 45s -> 8.8s**
and `make mac` -> 5.9s at 821% CPU. Recipe LINES inside one rule still
run in order, so nothing that was sequential by intent has changed.

Two things this needed:

- **The amy-for-web archive is per-object rules now, not a shell loop.**
  A `for f in ...; do emcc; done` is one job however many cores you have,
  and that loop is twenty-odd translation units of which `drums_bin.c`
  alone is 17 MB. One `vpath` lets a single pattern rule serve both
  `amy/src` and `amy/build`.
- **A generator with two outputs must not be asked for both.** `drums.bin`
  and `drums_bin.c` come out of one `python3 -m amy.headers gamma9001`
  run, so `drums.bin` depends on `drums_bin.c` and has no recipe of its
  own — under `-j` a second rule would race the first. It was already
  written that way; keep it that way.

The DEVICE build is untouched: `idf.py` drives ninja, which has been
using every core all along.

## Never clone recursively

`tools/bootstrap.sh` is `make submodules`, and it exists because the
obvious command is **767 MB** wrong. amy and surfer have no submodules
of their own, so every bit of that recursion is micropython's: it
carries 26, one per family of board it supports, and the weight is
renesas/fsp (218 MB), btstack (107), tinyusb (52), the alif security
toolkit (51). tulip2 builds three ports and between them they read
**three** entries off that list:

| | why |
|---|---|
| `lib/micropython-lib` | the frozen manifests resolve `require()` out of it — `ports/unix/variants/manifest.py` wants mip-cmdline and ssl, and `ports/esp32/boards/manifest.py` wants bundle-networking, dht, upysh and the rest. Our own manifests `include()` both, so `make mac` and `make esp32-p4x` fail without it. `make web` does NOT need it: `bindings/tulip2/web/manifest.py` has no `require()` |
| `lib/berkeley-db-1.xx` | `ports/unix` names it unconditionally, for btree |
| `lib/mbedtls` | the unix STANDARD variant enables SSL and `extmod/extmod.mk` compiles micropython's own mbedtls — which is why grepping the port Makefile for `GIT_SUBMODULES` misses it. The first cut of the script did exactly that and `make mac` died in `modtls_mbedtls.c`; the list was two until a build said three |

The list is checkable, not just readable: `make -C
micropython/ports/unix submodules` prints exactly these three. Nothing
else there is reachable from a build here — the esp32 port takes tinyusb
and mbedtls from **IDF's** components rather than micropython's copies,
and everything remaining belongs to a port we do not build. `lib/libffi`
is the near miss: the unix port wants it only under
`MICROPY_STANDALONE=1`, and we take the system one through pkg-config.

Two things about HOW it fetches, both of which are micropython's own
reasoning in `py/mkrules.mk` and kept deliberately in step with it:

- **Blobless (`--filter=blob:none`), not shallow.** All the metadata,
  none of the history's file CONTENTS, and git fetches a blob when
  something asks for one — so you pay for the revision checked out
  rather than every revision there has ever been. That is most of the
  saving on amy, which is 180 MB of repository for 3.7 MB of drum
  samples that have been rebaked more than once. Git before 2.36
  refuses the option immediately, before fetching anything, so the
  attempt is free and the fallback is the plain form.
- **`--depth 1` would be wrong.** A submodule is pinned to an exact
  commit and a shallow fetch only reaches a branch tip, so it works
  right up until the pin is one commit behind — which is the normal
  state of a pin.

It verifies by looking for a file each build genuinely reads, rather
than trusting an exit code: a checkout that only half happened leaves a
directory that EXISTS and is empty, which every build then fails on much
later and much less clearly. micropython carries a special-cased
"micropython-lib not initialized" error for exactly that shape.

## shaders, and what a whole-screen effect costs

`shaders` is one app for the procedural drawing demos — fire, value and
Perlin fBm, plasma, gradients, SDF shapes, and the filters (blur, bloom,
CRT, grade, Sobel, feedback) — over `drivers/shade.c`. Two entry points,
because they cost differently and the caller has to know: `render()`
writes an image, `filter(dst, src, which, p0..p2)` reads one and writes
another. **A filter needs two buffers**: it reads neighbours of pixels it
is also writing, so it cannot work in place.

**RENDER SMALL AND SCALE UP.** Cost is per PIXEL and the scale is the
PPA's, i.e. free. Measured on the P4X at 512x336: gradient 50 ms, sdf 67,
plasma 125, value fBm 208, perlin 260 — only the static (5.5) is near the
~5 ms write floor. A plasma pixel is ~290 cycles, not the ~24 the
bandwidth budget allows, so the arithmetic dominates and `pack565`'s
clamps and float-to-int conversions are a real part of it. At the app's
default 192x126 rung everything down to plasma holds 60 fps and the
noises hold 28-35; the ladder is `+`/`-`.

**THE PPA BLUR IS 29x THE CPU ONE.** `surfer.image_scale` down and back
up is a bilinear blur, and a wider one: 5.0 ms full-screen against the
5-tap separable Gaussian's 146. Reach for that first; the CPU blur is
the portable fallback and the small-radius case.

### Can a shader cover the whole screen?

Yes, and the price is the answer. The `wobble` demo answered it — a
different KIND of shader, **no pixel touched at all**: the picture shown
through N horizontal STRIP SPRITES, each offset in x, so the compositor
moves bands it was going to blit anyway. (The demo is REMOVED from the
shaders app now — reported from the bench as "making things act funny",
and rightly: `_leave_warp` was never wired into `_select`, so switching
demos left the strips up over a hidden main sprite. The question it was
built to answer is answered, and these numbers are the answer.)
Measured at the full 1024x600:

| | ms |
|---|---|
| bare tick, nothing damaged | 1.3 |
| tick, WHOLE SCREEN damaged | **16.5** — the unavoidable tax |
| full-screen PPA copy A->B | 12.2 |
| 16 strip sprites, all moved | **29.6** (~32 fps) |
| 32 strip sprites | 31.4 |
| 64 strip sprites | 51.2 |
| c_shade CRT over the full screen | **134.2** (~7 fps) |
| c_shade CRT over NES 256x240 | 13.9 |

Three things fall out. **A per-pixel CPU filter over the whole panel is
not a candidate** — 134 ms is seven frames a second. **The strip warp
works and costs about half the frame rate**, because an offset band
damages both where it was and where it went: the bill is BANDWIDTH and it
is proportional to the AREA warped, not to the effect. And **16 strips
cost within 6% of 32**, which says the same thing from the other side —
only at 64 does the PPA's ~85 us-per-op floor start to show.

So: **a shader over a REGION is cheap; one over the whole panel is a
deliberate trade.** Both of the obvious wants — a game's viewport, the
NES's 256x240 — are regions, and the NES's CRT at 13.9 ms is affordable
beside its 7.9 ms of emulation (though the pair misses 60 fps and would
want a cheaper filter than the full CRT).

**WHAT SURFER CANNOT DO TODAY is post-process ARBITRARY COMPOSED NODES.**
A shader needs its source in an Image, and content that is buttons and
labels and a task bar is not one — `surf_layer` takes an existing image,
so it is a scrolling VIEW and not a render target. Anything that renders
its own framebuffer (nes, a game drawing into an Image) can be warped or
filtered right now with no surfer change at all. Wobbling a screenful of
widgets would need an offscreen render target, which is a real surfer
feature and not a small one.

Two details a strip warp needs, kept for whoever builds the next one.
The bands **overlap by one source row**: the sprite scales by a fraction
(512/192 = 2.67), so consecutive bands do not tile and the first cut
drew a black hairline between every pair — the difference between a
wobble and a venetian blind. And the strips point at the app's image, so
they are torn down before it is: sprites before images, one level out.
A third, learned by the removal: **whoever shows the strips owns hiding
them on every path out** — a demo switch, a resolution change, the quit —
or the main sprite stays hidden under a stack of frozen bands.

## c_cc — a C compiler on the machine

`cc.load("shader.c")` compiles a C file ON THE TULIP in milliseconds and
`p.call("shade", img, ...)` runs it: the loop Python cannot run, a pixel
or a sample per iteration. `drivers/cc.c` is the module (`c_cc`),
`drivers/rcc700/rcc700t.c` the compiler, `python/cc.py` the half that
knows about files, `docs/c_cc.md` the language and the API. Three users:
the shaders app's last row, "your C" (`shader.c` in the drawer,
recompiled when its size or mtime moves, the last good program kept
drawing while a broken edit shows its line and reason),
`cc.effect("effect.c")` at the prompt, which runs `process()` on an AMY
bus from the audio thread, and `cc.osc("osc.c")`, which makes a C
function an AMY oscillator.

**THE COMPILER IS rcc700**, valdanylchuk's 750-line single-pass C
compiler for RV32 (MIT; the RISC-V port of the xcc700 tulipcc uses on
the S3), forked the way tulipcc forked that one and for the same job.
The fork's header lists the changes; the ones that matter:

- **THERE IS NO ELF AND NO LOADER.** Upstream writes a relocatable ELF
  for Espressif's `elf_loader`. Everything rcc700 emits is pc-relative
  through one literal pool, so the image is `pool | code | rodata | bss`
  and linking is writing one absolute address into each pool slot
  (`rcc_link`). That saved a managed IDF component, its lockfile entry
  and a symbol-export table.
- **A PROGRAM MAY CALL ONLY THE HELPER TABLE** in cc.c (`isin`, `icos`,
  `fxmul`, `isqrt`, `irand`): a name neither defined nor listed fails
  the link with the name. Helpers take and return ints, which is what
  lets one table serve both ways of running the code. A new helper is a
  row there.
- **The dialect grew** `for`, compound assignment, postfix `++` as a
  statement, `short` pointers (RGB565 pixels are 16 bits), casts,
  `static` locals (an effect's state) and `/* */`, because those are
  what a person or a model writes without thinking. Still integers
  only, no structs, no `break`, and pointer arithmetic is in BYTES. The lexer refuses `float`, `#define`,
  `break` and friends BY NAME, since "expected token 59" teaches nobody.
- **The tables are allocated per compile**, not ~26 KB of permanent
  .bss, and errors longjmp out with `line N: reason`.

**ONE BACKEND, TWO WAYS TO RUN IT.** The compiler emits RV32 on every
target. On the P4 the image goes into `MALLOC_CAP_EXEC` RAM -- the way
MicroPython's own native emitter gets its memory on this port -- and a
call is a jump. On the desktop and web the SAME BYTES are run by a
~200-line interpreter at the bottom of cc.c covering exactly what the
compiler emits (RV32IM plus `c.lwsp`/`c.swsp`). Three things that buys:
no second backend (tulipcc carries libtcc and a wasm emitter for this),
`make test-cc` checking the instructions the device will execute, and a
SAFE mode -- every load and store is checked against the buffers the
call was handed and a call has an instruction budget, so a wild write
or an endless loop is a `RuntimeError`. On the device there is no net:
it is native code with real pointers.

**THE NATIVE PATH NEEDS A CACHE SYNC, INTERNAL RAM INCLUDED.** The
desktop cannot check the jump into executable RAM, and the sync was
skipped for internal RAM until 2026-12-23: a small program loaded where
an earlier one had been ran the earlier one's instructions. After a
change here run `make test-cc`'s checks on a board as well: many small
programs one after another, and one nested too deep.

**THE EFFECT SLOT HOLDS C STATICS, NEVER THE PYTHON OBJECT**, because a
soft reset wipes the heap while AMY carries on rendering. The image is
`malloc`'d outside the GC heap; a Program's finaliser takes its effect
off before freeing it; the hook sets `busy` BEFORE reading `on` and the
stopper clears `on` BEFORE waiting on `busy`, so the image is never
freed under the audio thread. The hook is `amy_external_bus_postprocess_hook`,
claimed on use and CHAINED (the USB gadget holds it too). An
interpreted effect that faults is switched off and the fault kept for
`cc.effect_stats()`, since a fault per block is a noise.

**AN OSCILLATOR IS AMY'S OWN `CUSTOM` WAVE, NOT THE RENDER HOOK.**
`cc.osc("osc.c")` makes `int render(int *buf, int frames, int *p)` the
sound of every AMY osc with `wave=CUSTOM`; `preset` picks one of four
slots, so a patch string names a program and `cc.voice()` is an
ordinary `synth.Synth` of them. `amy_external_render_hook` was the
other candidate (tulipcc uses it) and is the worse one: it runs AFTER
render_osc_wave, so the osc's filter and distortion have already run on
silence, and the CV driver and the NES hold it. `amy_set_custom`'s
render runs INSIDE render_osc_wave, before both and in step with
chained oscs, so the C gets AMY's envelope, filter, pan, bus and voice
stealing for nothing. AMY takes one custom oscillator, once (it asserts
on a second), so it is registered at first use and never handed back.

- **WHAT THE C SEES IS `p[]`**, rebuilt from `synth[osc]`/`msynth[osc]`
  every block: `P_STEP`, `P_PHASE`, `P_AMP0`/`P_AMP`/`P_AMP_INC`,
  `P_FREQ`, `P_NOTE`, `P_VEL`, `P_NOTE_ON`, `P_RELEASED`, `P_T`, duty,
  feedback, filter and the rest (docs/c_cc.md has the table). The names
  are an enum `compile()` PREPENDS to every program -- on one line, so
  the user's line 1 is still line 1 -- generated from the same X-macro
  as the C indices (`CC_PARAMS`), so the two cannot drift.
- **The phase is 32 bits to the cycle and kept HERE, per osc**, not
  AMY's `synth[osc]->phase`: it wraps for free in an int, and a 16-bit
  step (tulipcc's `phase_inc_q16`) is 2.5% out at 27 Hz.
- **`p[P_STATE..+7]` is eight ints of PER-NOTE state**, kept between
  blocks and zeroed at note-on, because a `static` is shared by every
  voice. One calloc of `max_oscs` entries at first use.
- **AMY LEAVES A CUSTOM OSC'S NOTE-OFF TO THE OSC**, and the first cut
  never ended a note: amy.c's note-off switch sets `note_off_clock`
  only in its default case, and KS, ALGO, PCM and CUSTOM each handle
  their own. `cc_co_note_off` does what that default does, so the
  envelope releases and the osc stops once its block is quiet -- which
  is why the render reports the block's peak and why a program MUST
  scale by the amp. `make test-cc` holds it: a released note stops
  being rendered.
- **The in-flight guard is a COUNT**, not the effect's flag: the P4
  renders oscillators on two cores at once.

Measured on the desktop, interpreted: the starter shader at 192x126 is
11.9 ms a frame (0.49 us a pixel), 822 bytes of code; the starter
effect runs every block (692 a second) with no fault. On the Elecrow
(2026-12-23) docs/mandel at 256x136 is 85 ms of C a frame, 434 before
the register allocator and 55 from GCC -O2. The code generator
is ours, not rcc700's (2026-12-23): each function is parsed
twice, the first time only to count uses weighted by loop depth, then the
busiest variables get registers. In a leaf those are the argument
registers, which cost nothing; otherwise s0..s11, saved and restored,
since AMY's render task calls this code too. 3.7x faster than before on
the desktop's interpreter for docs/mandel. The check that matters is
random programs against clang; **the generator must not write what C
leaves open** (`g |= f()` where f changes g), or it reports clang's order
as our bug. Two things only the board showed: the parser recurses on
mp_task's 16 KB stack (small `val`, no name buffers in recursive
functions, and `stack_low` turns too deep into an error), and internal
RAM is behind the instruction cache too (exec_mem.h).

## lowpoly — spinning glTF models, and where 3D rendering lives

`lowpoly` is three Kenney models (a coin, the platformer robot, a city
building — MIT, vendored in `assets/lowpoly/` with provenance) spinning
on their own lazy Susans: drag spins and tilts them, `+`/`-` rescales,
`c` toggles backface culling, and the status line reports what a frame
of rendering measured. The renderer is **`surfer.mesh()`** — a real
.glb loader and z-buffered flat-shading rasterizer in surfer's C core
(its CLAUDE.md has the design: per-face colors sampled from the palette
texture at load, depth affine in screen space, the doubleSided story) —
because "draw a small 3D model into an Image" passes the boundary test
outright: nothing about it is Tulip.

What is TULIP2's is the economy the app demonstrates, and it is the
NES's exactly: each model renders SMALL (160x160, `image_new` with
`fast=True`) on the app's own frame, one `img.flush()` after the last
write, `spr.damage()`, and the SPRITE's scale does the enlarging — the
PPA's SRM on the device, so `+`/`-` changes how big a model is on
screen without changing what a frame costs. Measured on the desktop:
~35 µs per model per render with culling on, 2.2x with it off; all
three models and their fills are ~0.2 ms a frame. The usual 30-60x
device multiplier prices the P4X around a few ms — the app's own
readout is the honest number, per machine.

**The models ship as REAL .glb bytes**, not a pre-parsed table:
`tools/gen_lowpoly.py` bakes `assets/lowpoly/*.glb` into
`build/gen/lowpoly_models.py`, stripping only the accessors the loader
never reads (NORMAL and TANGENT — surfer computes face normals from
the triangles), which halves the payload while keeping the demo honest
— the app loads its art through the same `surfer.mesh(glb, tex)` call
a user's own model goes through. The two kits' colormap.png turned out
to be the IDENTICAL file (verified by hash), so one copy serves all
three models. `_DATA_TAILS` grew `"_models"` so the baked table stays
out of the launcher, the way `_assets` and `_sounds` always have.

## track — Super Off Road in a diorama

`track` is a full-screen stadium circuit (Kenney Racing Kit) with four
Car Kit vehicles — the race car, truck, suv and van, atlas ids D23JE,
WWC7U, 67DAK, 28JYE — turning in 3D through every corner. **The red
car is yours**: pad 0 drives it — dpad steers, A is the throttle, B
brakes and, from a stop, backs up — and on a desktop the keyboard IS
pad 0 (arrows + space/Z and X), surfer's own merge, so nothing here
knows where the input came from. The other three run the racing line.

**The physics is tuned for feel, not fact**, three pieces: the
throttle is an exponential approach to the surface's top speed (strong
off the line, tapering at the top — how a motor reads); grip is two
velocities in the CAR's frame — steering rotates the frame, the old
velocity picks up a lateral slide component, and grip eats it, tight
on tarmac and loose on the lawn; and the grass is a speed limit plus
drag rather than a wall, Super Off Road's own bargain — the shortcut
is allowed and it is slower. On-road-or-not is ONE rect-distance
(`surface()`): the centerline is exactly the locus `dist(p,
[2,8]x[2,4]) == R`, because the corner arcs are circles about that
rectangle's corners and the straights run R off its sides — the
layout's own geometry, asked directly instead of tracked. The player's
top speed (2.7 cells/s) clears the AI's ~2, so the race is winnable;
`make test-track` drives the pad for real (`set_dpad`/`set_buttons`,
test_edit's feed) — throttle, steering, braking, and the lawn measured
slower than the road from the same standing start.

**THE WHOLE STADIUM IS ONE MESH RENDER, and the generator is where the
track is built.** surfer.mesh renders with a real perspective
(MESH_CAM), so road tiles rendered separately each get their own
vanishing point and the edge lines shear at every seam — measured, pw
runs 0.84..1.24 across one tile at this tilt, which is a 20% mismatch
at every joint. `tools/gen_track.py` therefore assembles the circuit —
every road piece, grandstand and tree, vendored stripped in
`assets/track/` — into ONE .glb of glTF nodes placed on the kit's own
1-unit lattice (repeated pieces share their mesh, and the kit's
colormap is deduped by CONTENT to one copy: forty placements, 65 KB),
and the app bakes it in a single render into a full-screen background
image at build. One projection, no seams, and the per-frame cost of
the entire stage is nothing. Placement translations are computed
NUMERICALLY off each piece's decoded bbox — rotate the corners, take
the min — because sign conventions are exactly the thing to get wrong
once per corner piece.

**The cars are the only live pixels**: four small ARGB images
re-rendered only when a car's HEADING has turned `TURN_STEP` degrees —
a straightaway costs sprite moves and no renders, and the corners are
where the 3D happens. They are placed by the same projection
arithmetic mesh.c uses, reproduced in the app from the generator's
META (bbox center + radius computed exactly the way the loader
normalizes — the numbers surfer cannot be asked for), so a car's
wheels sit on the road the bake drew; perspective is honored twice,
position through pw and the sprite's `.scale` carrying pw, so a car on
the near straight is honestly bigger than one by the grandstands. The
centerline is straights plus quarter arcs (R=1.5 about the corner
blocks' inner corners — the same geometry the layout put on the
ground), parameterized by arclength; each car has a lane offset, a
lane wander, and a slow speed swell on its own phase so the field
spreads, bunches and trades places. Decor is all far-side or infield
BY CONSTRUCTION, so cars drawn over the baked background is the
correct painter's order everywhere; the cars and the lawn's trees
sort among themselves by z.

**A REORDER MOVES ONLY WHAT IS OUT OF ORDER.** The first cut re-added
every car, tree, the status line and the button whenever the z-sort
changed anywhere, and a detach + re-add damages each node's whole rect:
the next compose measured ~41 ms on the P4X, on 11-16% of frames, and
the app ran at 31 fps with a 56 ms p90 (a probe on `tulip.profile`,
2026-09-23; a plain frame's compose was 12-14 ms, a car render 6.8 ms
and on half of all frames at `TURN_STEP` 3). Order only matters where
two sprites OVERLAP, so `_restack` checks the overlapping pairs with a
car in them and re-adds the smallest set that fixes them, closed over
whatever overlaps a mover and belongs above it. The cars and trees live
in a layer group of their own, so the chrome above is never touched.

**ONLY THE PLAYER'S CAR IS 3D IN THE LOOP.** A car render is 6.8 ms on
the P4X, and one landing on a frame is what misses the vsync -- the
frames without one ran 15 ms, the frames with one 26. So the three CPU
cars are strips of `CPU_HEADINGS` (24) headings rendered at build and
picked with `set_src`, which damages itself only when the cell changes;
the red car still re-renders live every `TURN_STEP` (3) degrees, the
one car whose turning you are steering and watching.

**A SCALED SPRITE IS RE-SCALED WHOLE, PER DIRTY RECT, EVERY FRAME**, and
that was most of what was left. surfer's `xform_blend` clears a scratch
buffer, SRMs the ENTIRE source into it and blends the visible part --
for each dirty rect the sprite touches -- so a tree scaled by its
perspective `pw` cost ~1.2 ms a rect (0.8 of it the SRM of a 138x138
ARGB image) even where one column of it showed, for a picture that
never changes. Read off a one-frame PPA op log (temporary counters in
hal_p4.c, 2026-09-23). Each tree is now rendered once AT its pw and
drawn at scale 1, which is one blend of what is uncovered; and a car
only calls `damage()` after a re-render, since a move or a rescale
damages itself (the parked player car was repainted every frame).
Together: 40.7 -> 55 fps paced, median frame 16.6 ms; with the CPU
cars on pre-rendered headings, 59.6 fps with the player's car parked. What remains of
a compose (~9-10 ms unpaced): the cars' own xform (~0.8 ms per rect a
car touches), a background copy per rect, and present's forward copies
(2-3 ms). Anything else that draws STILL art at a fractional scale
wants the same treatment: bake it at the size it is shown.

**The liveries are baked in the generator** — red race car, yellow
truck, green suv, blue van — through the recolor API's GENERAL form: a
function of (r, g, b), art._recolor_glb's own contract, of which
`art.mesh(name, palette={...})`'s exact-swatch dict is one special
case. Two lessons paid for: exact-pair mapping MISSES here, because a
car body is a few LARGE faces over several nearby swatches (the
face-count census reads as all tires), so each livery claims a hue
FAMILY — dominant channel plus a saturation floor that leaves window
glass and the grays alone — scaled by source brightness NORMALIZED to
the kit's body-swatch level (~190), not to white, or every livery
lands a third dark. And it is bake-time, not `art.mesh(palette=)` at
runtime, because _repaint_png's own docstring prices a 512px colormap
at a few seconds on the device — four cars of that is a launch nobody
waits for. YAW_TRIM was calibrated off the VAN, whose cab cannot be
misread — the race car's rear wing fooled the first pass and the
field lapped in reverse.

`make test-track` covers what a screenshot cannot: the lap closing,
the centerline staying inside the stadium, every car advancing AND its
pixels reaching the framebuffer (test-nes's damage trap), the
straightaway re-render economy, and a clean quit.

## TULIP WORLD

`world` is the BBS: a board of files and folders people share, and one
chat room. `server/world_api.py` + `server/worldstore.py` are the
service; `apps/world.py` is the app (**not yet written** — the server is
the part that exists today).

**A THIRD Railway service, and it earns that on state.** friend needs an
Anthropic key, takes a minute and is rate-limited against a bill;
asset-search is a static index with nothing to lose. This one is the
only one of the three holding something somebody would MISS — accounts,
uploads, a chat log — so it is the only one that wants a VOLUME, and
folding it into friend would mean friend's restarts dropping somebody's
upload. `railway.json` already picks the app by variable, so the third
service is `RAILWAY_APP_MODULE=world_api` and no new file.

**AN ARCHIVE IS ROOTED AT ITS OWN FOLDER, SO EXPANDING IT UNDER A
FOLDER OF THE SAME NAME NESTS IT TWICE.** `tar_dir` writes members as
`trippy/main.py`, and `save()` expanded them under a destination named
after the item — so a downloaded app landed at `trippy/trippy/main.py`.

Nothing complained anywhere. `ui.app_folder` looks for `trippy/main.py`,
found none, and fell through to `__import__("trippy")` on a directory
with no `__init__.py`, which in MicroPython imports nothing, runs
nothing and raises nothing — so `run("trippy")` handed back whatever was
already on screen. Reported from the bench as a game downloaded from
World that answers `<UIScreen object at ...>` and never starts, which is
the exact failure `app_folder`'s own docstring already described. It
guarded the import and not the unpack.

`untar` drops a leading segment that IS the destination now. Stripping
rather than expanding at `"."` keeps the containment: every member still
lands under `dest`, so a hostile archive cannot write a directory of its
own choosing beside the user's files.

**And the test had the bug written into it.** It tarred `wt_src`,
expanded into `wt_out`, and asserted `wt_out/wt_src/...` — two different
names, where a doubled prefix is indistinguishable from ordinary
nesting. The real call always has them the SAME, because the destination
is named after the item and the item is the folder. It expands into
`wt_dl/wt_src` now and asserts there is no `wt_src/wt_src` under it.
**A round trip that renames the thing in the middle is not the round
trip.**

**UPLOADS ARE A RAW BODY, AND THAT IS A MEMORY DECISION.** Both obvious
answers cost more than they look. multipart needs `python-multipart`
here and a parser in `net.py` that does not exist and should not.
JSON+base64 — which is what `/api/assets/pngs` does for a screenful of
sprites — is right for kilobytes and wrong here: base64 is 4 bytes out
for every 3 in, so a 6 MB folder becomes an 8 MB string that must exist
AT THE SAME TIME as the bytes it was built from, on a machine whose heap
is smaller than that. So the body IS the file and the metadata rides in
the query string, where percent-encoding carries a unicode description
with nobody writing a parser. `net.py` already takes a `bytes` body and
arbitrary headers, so the client side is one call. The icon is a SECOND
request against the item for the same reason: one blob per request means
neither end ever holds two.

**AN ITEM'S PICTURE IS ITS APP ICON, AND NOBODY CHOOSES IT.** It was any
PNG at all, picked by hand from a `picture...` button at upload time —
and **the app never drew the result anywhere**, so what that dialog
actually did was ask somebody for a file and put it in a drawer. What a
board of shared apps wants is the picture the app ALREADY HAS, so
`worldnet.upload` sends `<folder>/icon.png` if the folder has one and
sends nothing if it does not. One file feeds the launcher, the task bar
and the board, so they cannot disagree about what an app looks like —
the same reason `appicon` is down to that one path.

The server still checks the magic bytes and still **never opens the
ARCHIVE** to go looking for an icon: extracting a member server-side is
exactly the zip-slip write the "a folder is a tar the server never
opens" rule exists to prevent, and the client has the folder in its
hands already. It goes FIRST, too — the upload's callback waits for it,
because calling back the moment the tar landed has the app refresh its
list before the icon exists, leaving the row you just uploaded as the
one row with no picture until the next refresh.

**EVERY ROW HAS A PICTURE and a screenful of them is ONE REQUEST.**
`POST /api/world/icons` takes ids and answers base64, which is atlas's
rule and atlas's measurement — a request per row fills a list in over
ten seconds on a hotspot, and base64's extra third is free at a couple
of KB an icon where it was fatal at 6 MB a folder. An item with no icon
is ABSENT from the map rather than an error: most of a board has not got
one, and a caller that must handle a miss anyway does not want it spelled
two ways. What a row without one draws is `ui.file_icons()` — the same
folder and page `ui.pick` draws, because two pictures meaning "folder" on
one machine is worse than none.

The on-disk directory is still `image/` and the column is still
`has_image`: both hold live data on a Railway volume and renaming either
is a migration bought for nothing. Everything a reader touches — the
functions, the JSON key, the routes — says `icon`.

### An app goes up TAGGED, with a picture of itself running

An upload is either an APP or it is not, and the board says which —
a green `app` pill on the row, `app` where the detail panel used to say
`folder`, and a screenshot of the thing running above the download
button. Two columns carry it (`is_app`, `has_shot`), the flag rides the
upload's query string and the picture is a third request beside
`icon.png`.

**...AND STAMPED WITH THE TULIP THAT SENT IT.** `built_on` is a third
column in the same posture as `is_app` — recorded, never checked,
absent means an older client and stays `""` — carrying the sender's
`build_info.VERSION` (`YYYYMMDD-N`, the build-stamp section above). The
detail panel compares it against this machine's own through
`ui.version_tuple` — the ONE parser of that format, because the string
must never be compared directly (`20260818-10` sorts before
`20260818-2` as text) — and an item strictly newer gets one orange line
over the buttons: `made on a newer Tulip - yours may be out of date`.
A WARNING, never a gate: an app built on newer firmware usually does
not use the new API, so refusing the download would be wrong far more
often than right. Both silences are contractual — a machine with no
version of its own (a checkout that never built) and an item with no
tag both say nothing, because a board full of warnings about old
uploads is noise and a wrong warning teaches people to ignore the real
one. `worldnet.built_on()` is where the client reads its version, via
getattr, since a build_info frozen before the field existed is exactly
the machine the warning most needs to reach.

**ONLY A TULIP CAN ANSWER THE QUESTION, AND THE ANSWER IS TO RUN IT.**
The server cannot: it never opens the archive, which is the zip-slip
rule and not a gap to close. `ui.is_app` cannot either, not really —
it reads the source for `ui.UIScreen(` and a folder that declares one
and then dies in `build()` passes. That is friend's whole `smoke()`
lesson (`TypeError` on line 33 sails past every static check), so
world does what friend does: it starts the folder, drives a few
frames, and photographs the result. `python/appshot.py` is that, in
two halves — `looks_like_app(path)` reads one `main.py` and is cheap,
`shoot(path)` runs it and is not.

**`ui.smoke` IS THE RUNNER AND IT MOVED OUT OF FRIEND**, because a
second copy of that teardown is somebody's task bar. What it has to
get right is all in friend's section above: sweep what the LAUNCH made
rather than what is in front (a UIScreen registers itself when it is
constructed, so an app that never presented is registered and
invisible), raise on the app that built and never showed, and put the
caller back afterwards. One thing is new — **`compose`**. friend asks
"does it throw" and ticks nothing, so nothing flickers; world asks
"what does it LOOK like", and a frame that never composed is
`make test-nes`'s exact trap, where a picture nothing drew and an
emulator that never ran read the same. So the shot path ticks between
frames, the app is genuinely on screen for an eighth of a second, and
`watch(scr)` gets the last composed one. It is `watch` and not `after`
because `UIScreen.after` is this machine's TIMER; `make lint` said so
first.

**THE CAPTURE IS `surfer.fb_image()` THEN `write_png()`, AND BOTH ARE
C — but it was a per-pixel Python loop first, and the wrong version is
the part worth keeping.** surfer had no way to hand the framebuffer
back as an Image, so the only route to a PNG was `fb_read` -> RGB888
bytes -> **repack every pixel to RGB565 in Python** -> `image_new` ->
`write_png`: **42 ms** for one 1024x546 screen on a laptop, which on a
P4 is seconds. There was never anything to convert. The framebuffer is
RGB565 and so is an Image; it is a memcpy per row.

`surfer.fb_image(x, y, w, h)` is that memcpy, and it went into SURFER
rather than being worked around here because it passes that boundary's
own test outright: surfer's only screenshot was `screenshot(path)`, a
**PPM** written **only where the port implements one** (desktop and
web), and `write_png` took an Image and never the screen — so no
surfer user on any target could photograph a screen to a PNG at all.
It is a COPY, not a view: a view would alias memory the compositor
writes on every damage, so the picture would change under whoever was
encoding it, and freeing it would free the screen. **Capture 0 ms,
encode 19, 22 KB out.** `fb_read` stays — RGB888 is what a test
comparing pixels wants, and it needs no allocation to answer a
four-pixel question.

Still shut, so nobody re-tries them: a PNG cannot be encoded in Python
here at all, because the IDAT is a zlib stream and this build has
`binascii.crc32` and **no zlib compressor** (`deflate` is built without
`MICROPY_PY_DEFLATE_COMPRESS`, so `DeflateIO` has no `write`; stored
blocks would dodge the compressor and still want an adler32 over every
byte).

**A SHOT IS THE WHOLE SCREEN AT ITS OWN SIZE.** It was capped at
480x320 on the theory that a board wants a thumbnail, and that was
wrong in both directions: a full screen is 22 KB against 5-18 for the
capped one, on a service whose upload limit is 25 MB — and the panel
showing it can only ever scale DOWN, which is free and sharp, whereas
a capped capture can never be shown any bigger than it was taken.
`capture(max_w=, max_h=)` still takes a ceiling and hands it to
`image_scale` (the PPA on device); nothing here passes one, and
neither bound ever UPSCALES, so a 402-wide phone's screen is a
402-wide picture.

**THE ENDIAN PROBE WENT WITH THE LOOP, AND IS WORTH REMEMBERING
ANYWAY.** An image's pixels are `uint16_t`, so RGB565 is
native-endian; the Python version wrote the high byte first and
produced a perfectly sharp, perfectly composed screenshot **with red
and blue swapped and green nearly right**, which reads as a palette bug
somewhere in surfer rather than as two bytes the wrong way round. A
memcpy cannot get that wrong, which is one more reason the C answer is
the right one.

**AND IT IS A PUBLIC API NOW**, because a machine that can photograph
an upload can photograph anything: `shot` bare at the prompt (the
`reboot` idiom, and the answer is a FILENAME so it needs somewhere to
be printed), `tulip.screenshot(path=None, app=False, max_w=, max_h=,
replace=False)` as the call. The whole screen by default — that is what
a person means by a screenshot — with `app=True` for the app's own
rectangle, which is what World photographs an upload with. **It does
not clobber**: with no name it walks `shot.png`, `shot-1.png`,
`shot-2.png` to the first free one, and with a name it refuses unless
told twice. `fs.sync()` on the way out, appdata's rule, since on web a
picture written one frame with the tab closed the next never existed.

Four things around it, each of which is a rule this repo already has:

- **A TAP ASKS AND `frame()` ACTS, and here that is load-bearing
  twice.** Running the app presents a screen over the one world is
  drawing into, so it may only happen from `frame()` — and the
  "have I already got one called this?" lookup answers from a NET
  CALLBACK, which is why `_send_now` is reached through a `send_now`
  job rather than called from there. Same rule as `_dl_landed`'s
  deferred run.
- **A BROKEN APP IS STILL AN APP.** `shoot` catches everything and
  answers with a sentence; the folder goes up tagged, with no picture.
  Demoting it would hide the one thing worth telling anybody about it.
- **THE DETAIL PANEL HAS TWO HEIGHTS AND IS REBUILT BETWEEN THEM.**
  Everything else in that app is built once and shown (midicontrol's
  rule), which works because those dialogs hold the same things every
  time; this one does not, and a single panel sized for a picture is a
  180-row hole in every row that is not an app, on a machine whose
  whole app area is 546 rows. The rebuild is legal because it happens
  in `frame()`. The tall one shows TWO lines of description where the
  short one shows four — the two are competing for the same rows and
  the picture is what somebody opened this for, and a description on
  this board is a phrase. **The band is MEASURED off the panel that
  was granted**, never off the constant that was asked for: `_panel`
  clamps to the screen, so the 610 requested comes back as 530 on a
  546-row app area and a band drawn at its nominal height runs
  straight through the note and the buttons under it.
- **THE `app` PILL IS MEASURED, BOTH WAYS.** The word was placed by
  arithmetic — the plate's top plus 3 — and sat visibly low in it,
  because 3 is a guess about a face whose line height is a PREFERENCE.
  A label carries the size of its own text once built (`n.w`, `n.h`),
  so the plate is drawn ROUND the word instead. This repo's own rule,
  learned on tb303's silkscreen and gamma9001's wordmark; the vertical
  half of it is new. The label is built before the plate and added
  after, because nodes draw in the order they were added — atlas's
  caption bug.
- **A SHOT IS ONE REQUEST, NOT A BATCH**, which is the opposite call
  from the icons and for the reason the icons' batch exists: a
  screenful of rows needs every icon at once or it fills in over ten
  seconds, and a shot is only ever wanted for the ONE item somebody
  opened. Four are cached, and the evicted one is DESTROYED — an Image
  is not freed when Python drops it, and the one currently on screen is
  never a candidate, since a sprite outliving its image exits with
  status 0 and no traceback anywhere.

**A NEW COLUMN ON A LIVE VOLUME NEEDS `_migrate`, AND THE SCHEMA
CANNOT DO IT.** `SCHEMA` is `executescript`'d on every start and every
statement in it is `CREATE ... IF NOT EXISTS` — right for a table and
silently useless for a column: the table exists, the statement is
skipped, the column never appears, and the deploy comes up and 500s on
the first row it lists. **Every test against a fresh store passes**,
because there the CREATE runs in full. So `_migrate` reads
`PRAGMA table_info` and adds what is missing, `make test-world-api`
builds a deliberately OLD table and migrates it, and the second run is
asserted to be a no-op.

### The operator can upload AS somebody

`POST /api/world/admin/upload` + `worldnet.upload_as(owner, path, ...,
admin_token=)`. `admin_replace` beside it can repair an item that is
already on the board and cannot create one, so the operator could fix
somebody's upload but never seed, restore or migrate it — this is that
missing verb, with `upload`'s own body-is-the-file,
metadata-in-the-query split so the two cannot drift about what a folder
or an app flag means.

**IT IS THE WAY TO PUT ANYTHING ON THE BOARD FROM HERE**, and the point
worth carrying is that a USER token is then never needed: the admin key
posts as any existing owner, so a session token that is stale, missing
or belongs to somebody else is not a blocker for an upload. It is
`WORLD_ADMIN_TOKEN` in `.env` (and in the Railway environment);
`WORLD_TOKEN` in `tulip_settings.py` is a different credential
entirely — a person's session, only needed by things acting AS them:
friend's sign-in gate, the world app's chat and upload buttons,
`kv_set`, `/api/world/me`.

Two things it will not do, and both are the design rather than caution:

- **IT CANNOT INVENT A PERSON.** `person_id` answers None for a name
  nobody registered and the route turns that into a 404 rather than
  creating the account. Attributing to a REAL person is the operator
  acting for a user; attributing to an invented one is manufacturing
  one, and a board where posting can conjure a name is a board where a
  name means nothing.
- **IT CANNOT POST UNTRACEABLY.** `by_admin` goes on the row, because
  an item under somebody's name posted by somebody else is otherwise
  indistinguishable from one they wrote, for ever, including to them.
  It is deliberately NOT in the public view — the whole point of the
  route is that the item belongs to the owner, and a badge would undo
  that — but it is in the route's answer and on the row, so the
  operator can always find out what they posted. Nothing enforces
  anything on it; it is a fact, kept.

`icon` and `shot` take the admin token too, since an upload with no way
to carry a picture is half a verb — rather than a second pair of routes
duplicating the cap and the PNG magic check. The three admin gates are
one `_is_admin` now, because a gate spelled out per route is a gate
somebody forgets to spell.

The token is an ARGUMENT to `upload_as` and never a pref: `world_token`
is the machine's own credential and belongs beside the wifi password;
the admin key belongs to a deploy and must not be written to a user's
disk by a client that happens to have been handed it.

### ...and the board that was already there

`tools/world_backfill.py` fills in the sixteen folders uploaded before
any of this existed. It is the same loop with the network in it:
download each folder, expand it, run the lot **on ONE booted Tulip**,
and post each finding through `POST /api/world/admin/tag/{id}` — admin
gated like `admin_replace` beside it, because it writes rows this
caller does not own, and closed outright when no `WORLD_ADMIN_TOKEN`
is set.

One machine for all of them rather than one per item, and not only for
the boots: running sixteen apps in one session is what proves
`ui.smoke`'s sweep, since without it item sixteen would start behind
fifteen dead task-bar slots. **It never writes without `--apply`** —
this rewrites a live board holding other people's work, and "what
would happen" is the question anybody asks first. Measured on the real
board: **15 of 16 folders are apps and all 15 gave a picture**; the
sixteenth is `breaks`, 9.5 MB of samples, correctly left alone.

**THE BLOB IS NEVER NAMED BY THE UPLOADER.** A payload lives at
`WORLD_DIR/blob/<id>`, an integer the store assigned; the typed name is
a column. That is the whole answer to path traversal, and it is worth
doing this way round rather than sanitising and hoping — `../../etc` and
a name that is four thousand NULs are just strings in a TEXT column,
because nothing ever opens them. `safe_name()` still exists for what the
CLIENT writes to its own disk, where a bug costs one machine. Downloads
are `application/octet-stream` always: guessing a content type is how a
shared file becomes a page that runs in whoever opened it.

**A FOLDER IS A TAR THE SERVER NEVER OPENS.** `kind=folder` means the
body is an archive; expanding it server-side is how you get a zip-slip
write outside the directory you meant. Bytes in, same bytes out, and the
client that asked for it expands it into a place it chose.
micropython-lib carries `tarfile` and `tarfile-write`, so the client can
do both ends — they will need `require()` in the manifest for the frozen
targets.

Passwords are pbkdf2-hmac-sha256 with a per-user salt, from hashlib,
because the deploy installs its dependency list into a build stage
before the source exists and every added package is a real cost. argon2
would be better and this should change the day it outgrows a hobby
board; the round count is stored PER ROW, so raising it leaves old rows
verifying. Tokens are `secrets` output stored as their own sha256 — no
slow hash needed for 32 random bytes, but a leaked database hands over
no live sessions. A wrong password and an unknown name give the SAME
answer, or the error tells a stranger which names exist.

Chat is POLLED, not pushed, and `since=` makes that cheap — a quiet room
costs an empty list.

**A PER-APP KV DRAWER** (`/api/world/kv`) is the third thing the service
holds: a game's high-score table, `kv.set` from whoever just finished a
game and `kv.get` on the next machine's boot. The APP is the namespace
and it never crosses the developer-facing API —
`self.ui.kv_set("high_scores", {...})` / `self.ui.kv_get(key, done)`
on the screen supply
`scr.app` themselves, save_data's key and save_data's reason, which is
also all the "only the calling app reaches its own keys" there is (and
all there needs to be — the threat model is a typo, not an attacker).
The names ride in the QUERY STRING, not the path — a key is whatever a
developer typed and starlette does not route an encoded slash — and the
value is JSON the server stores as TEXT and never acts on: the blobs'
posture, one shelf up. Reads are open (scores show before anybody signs
in); writes take the token, which is what makes "log in to save your
high score" true. Caps REFUSE rather than truncate (16 KB a value, 64
keys an app — and the key ceiling gates NEW keys only, because
rewriting `high_scores` forever is the designed use and a fresh key per
game played is the abuse). Client-side the calls **fail fast and never
block**: knowably-offline (a device whose radio is down) answers the
callback `"not connected"` before the call returns, no token answers
`"not signed in"` the same way, and a value JSON cannot carry fails AT
THE CALL — MicroPython's `json.dumps` writes the REPR of an object it
cannot carry instead of raising, so `kv_set` round-trips through
`loads` to catch it (appdata.save's check-before-write, in JSON's
terms). `ui.world_user()` is the instant "who am I" a game asks before
posting a score.

**THE OPERATOR'S VIEW IS ONE PANEL NOW, and `/dashboard` forwards to
it** — see "One admin panel" below. `/api/world/kv/all` is the route
that was added for the old page (per-key reads exist; a panel needs to
enumerate) and it stays public, because it is the games tab's own
query: `world` reads it to list every app keeping a high-score shelf.

**SIGNING IN LIVES IN SETTINGS NOW**, on a World tab, and the world app
lost its dialog: the token was already a PREF beside the wifi password,
so the settings app was always its drawer, and a GAME wanting "Log in
to save your high score!" needs somewhere to send somebody that is not
"open the world app and find the button". `ui.world_login()` is that
somewhere — it records the page ask and defers `start("settings")`
through `task.soon`, so it is legal straight from a button's touch
handler, which is exactly where "sure, take me there" lives. The world
app's own gates (upload, chat, the sign-in button) use it too: signed
out, upload and say put up the app's confirm reading **sure / nah**
(the line someone typed STAYS IN THE BOX — switching apps must not eat
a half-written message), and the one button is the way in and the way
out, its label flipped by `_who()`. A websocket would save a request every few seconds
and cost a connection to hold open through sleep, a lost network and a
backgrounded tab, on a client whose `net.py` is deliberately
non-blocking with no persistent socket at all.

`make test-world-api` drives every route against a TEMPORARY store —
including the ones an attacker would try: the traversal name checked
from both ends, a non-PNG refused by its magic rather than its name, one
person unable to touch another's item, and the size cap REFUSING rather
than truncating (a silently truncated upload is a corrupt file somebody
downloads later). `make world-server` runs it locally on :8079.

`python/worldnet.py` is the client and draws nothing — signing in, the
board, the room, and the archive code. `apps/world.py` will draw it.

**THE TOKEN LIVES IN PREFS, not appdata.** appdata is keyed per app and
this is not one app's business: the prompt uses it, the app uses it, and
whatever grows here next will too. It is the machine's credential the way
the wifi password is, so it sits beside it in `tulip_settings.py` — which
also means `edit("tulip_settings.py")` shows you a token you can delete,
and deleting it is exactly what signing out means.

**THE CLIENT CARRIES ITS OWN TAR.** micropython-lib has `tarfile`, but
`make mac` freezes nothing — apps/ and python/ are real directories on
sys.path — so a frozen `require()` would hand the device and the browser
a module the desktop has not got, which is the "worked on the mac" split
this repo keeps getting bitten by. ustar is 512-byte headers and octal
fields; ~120 lines buys identical behaviour on all three targets.

**UNTAR REFUSES TO WRITE OUTSIDE WHERE IT WAS POINTED**, and it decides
on the SEGMENTS rather than the string — an absolute path, any `..`, a
drive-letter colon, or a name that climbs further than it descended. A
string prefix check is what people get wrong here: a destination of `out`
and a member called `outside/x` passes `startswith` and is not under
`out` at all. A hostile member is SKIPPED rather than raising, so one bad
name in somebody's upload costs that entry and not the other two hundred.
The server never opens an archive precisely so this decision is made once,
by the machine that chose the destination.

`world` at the prompt is bound in tulip.py like `friend` — `world.files()`,
`world.download(3)`, `world.upload("song.trk", "a bassline")`,
`world.say(...)`, `world.login/register/logout`. **The answer arrives
LATER**, from `net.poll()` in the host tick, because a prompt that waits
on a socket is a machine that has stopped. `download` refuses to
overwrite and asks for `replace=True`: at a prompt there is nobody to
ask, since a modal needs a frame loop and this is a REPL.

**`into=` DID NOTHING ON WEB, AND EVERY DOWNLOAD FROM THE BOARD FAILED
THERE.** `net.py`'s web branch set `.data` and finished — it never
wrote the file — so a request that asked for the body AT A PATH
reported success with nothing at that path. `worldnet.save` then
renamed a temp that was never created, and what a person saw was
**"could not write it: 44"**.

Two things made that hard to read, and both are worth keeping:

- **44 is ENOENT, not ECHRNG.** Emscripten renumbers errno — its table
  is not Linux's — so an errno looked up in the obvious place says
  "channel number out of range", which is nonsense here and sends you
  looking at the wrong layer entirely.
- **The message names neither the file nor the half of net.py that
  skipped it.** It is `os.rename` complaining about a source that is
  not there, three layers below the thing that asked.

`into` on web buys a caller nothing — fetch hands over one arrayBuffer,
so there is no streaming to be had, and on that target a file is memory
anyway. It is implemented for the CONTRACT: `.data` is None and the
bytes are at `.into`, which is what every `into` caller is written
against, and half a promise kept is worse than none.

**...AND A FAILED REQUEST NOW DELETES IT, WHICH IS NOT ONLY THE WEB.**
`_fail` has always cleaned up a torn connection, but a **404 is a
complete HTTP exchange** — so the SERVER'S ERROR PAGE was written to
the caller's path and left there, on both transports, since streaming
landed. Downstream that is precisely the bug `into` exists to prevent:
`save` renames it into place and somebody has an "app" that is a page
of HTML saying Not Found. The cleanup is in `_finish` now, which both
paths reach, and the test is one per transport — `make test-world` for
the socket, `make test-web` for fetch, because the two had different
bugs in the same feature.

**A DOWNLOAD NEVER WRITES THE INTERNAL FLASH WHILE THE SOCKET IS OPEN,
and that is a crash fix, not tidiness.** On an ESP32 a flash erase or
program parks the OTHER core in `ipc0` (priority 24, cache off) until
it finishes. Measured on the P4X, 2026-09-22, the same 82 KB World
download: 650 ms with both cores mostly idle into RAM, 2645 ms with
`ipc0` holding **60% of core 0** into a file on the drawer. esp_hosted's
SDIO tasks stall behind it, their 20-slot receive queue overflows
(`Failed to push data to rx queue`), the SDIO read times out and the
driver restarts the chip — or faults in the same path. It was NOT task
priorities: lwIP's `tiT` got its time with the flash left alone.

And the damage was worse than a reboot, because the temp was
`/.wdl.part`, in the drawer's ROOT: every flush rewrote the root
directory sector, a reset between erase and program left it 0xFF, and
the board came back with 128 unreadable entries where its settings and
apps had been. Twice in an hour, downloading limesweeper.

So `fetch` stages the body on the SD card when one is mounted, in RAM
under `RAM_STAGE_MAX` (2 MB, far inside the one-allocation join that
failed at 9.5 MB) when there is none, and in the destination only when
neither exists; `save` then writes the drawer once, after the network
is done — a rename, or a chunked copy across filesystems. Callers pass
the listing's `bytes` as `size` so a small item can stay in memory.
**Anything else that streams network data to disk on the P4 owes the
same rule.** `ui.listdir` is the other half: a garbled directory entry
raises UnicodeError from `os.listdir`, and the launcher now steps past
it (the VFS root hands back str names even for a bytes path, so listing
by bytes does not help at `/`) and says the directory is damaged.

**PROGRAMS GO ON THE CARD, AND A DOWNLOAD THAT DOES NOT FIT NEVER
STARTS** (2026-09-27). The internal flash is kept for settings, so on
hardware (`worldnet.HARDWARE`, esp32) the world app's "download to sd
card" is ON until somebody turns it off (`dl_sd` in its appdata,
defaulting to HARDWARE), the games tab lands in the same place, and a
board with no card shows "Please use an SD card to store programs" in
the toggle's row. `worldnet.room_for(size, kind, dest)` is checked in
`fetch()` before a byte moves, and a refusal comes back through `done`
as a `_Refused`, so all three callers (the detail panel, the games tab,
`world.download` at the prompt) say it with no code of their own. It
counts each filesystem once for what it will hold: the stage (the card
whenever one is mounted, so a download to the flash still needs room on
the card) and the destination, a folder TWICE where the tar is expanded
on the disk it sits on; 5% + 64 KB of slack, and `FLASH_RESERVE`
(512 KB) left free on the flash so settings can still save. Unknown
size, the web build and a statvfs that will not answer all pass:
the check may refuse a download, never invent a reason to.
`worldnet._statvfs` is the seam a test replaces.

**A download `fs.sync()`s.** Same care `appdata.save` takes: tulip.py
flushes on a 120-frame divider, and downloading something and then
closing the tab is an ordinary way to end a session.

**`net.py` has `.text` and `.ok` as PROPERTIES and `.json` as a METHOD**,
which cost a debugging round here — the attribute form hands back a bound
object and the failure lands wherever you first treat it as a dict, not
at the call. Everything in the tree calls `r.json()`.

`make test-world` is the pair end to end: the service on a port and the
client driven against it from REAL MicroPython, because net.py is
non-blocking and only a real poll loop exercises it. It covers the tar
round trip, a deliberately hostile archive, a unicode description
surviving the query string, the overwrite refusal, and a token that stops
working the moment you sign out.

`apps/world.py` is the screen: three tabs — files, chat, and
leaderboard (the games tab, in the code's own names). It
is only the drawing — the protocol is worldnet's, which is why the
prompt works with the app never opened.

**EACH TAB'S PAGE HAS ITS OWN PAPER** — files the house grey, chat a
light blue, games a light green, all at C_BG's luminance since the ink
and rows on top were picked against it. And each TAB wears its page's
own two colours, set once at build: surfer's tabs widget keeps its
tinted image copies PER TAB now (`tabs.set_face(i, c)` /
`set_dim(i, c)`, added for this — see surfer's CLAUDE.md), so the
bright face is the tab's own page background and the join rule holds
on every page with nothing chasing the selection, while the dim face
is a darker shade of the same colour — the ~2/9 drop C_BG takes to
C_TAB — so an unselected tab still names its page while clearly
reading "not this one". An earlier cut made the ONE shared face colour
follow the selection through the widget's callback plus a frame edge
(`tabs.value = n` fires no callback); the per-tab tints deleted all of
it.

**THE GAMES TAB IS THE LEADERBOARD APP FOLDED IN**, and what it lists
is every app keeping a `high_scores` key on the kv drawer that is
still up on the board — or built in: a two-column list of cells, each
an icon, the name, when the last score landed and the top three
scores. Two requests — `worldnet.kv_all` (the public shelf-dump
route) and the board listing at the server's full 200-row clamp — and
the list is the score shelves cut against the board, recomputed as
either lands: the kv order is the server's own (newest-write-first, so
keeping only the score rows IS "last score received first", no clock
arithmetic anywhere), and the board cut is because a kv row OUTLIVES
its item — the server deletes nothing on the shelf, so a game taken
off TULIP WORLD kept a slot full of scores nobody could download or
run, reported exactly that way. The exception is `GAMES_BUILTIN`, read
off the launcher's own Games folder rather than retyped (solitaire
and nes): never on the board, on every Tulip, and a game
added to that policy table joins the tab with no edit in world. (The
leaderboard app instead hardcoded six games and paid a kv_get per game
per visit.) Tapping a cell opens a modal:
the game's own chat — the `comments` key beside its scores, the
leaderboard app's exact shape so nothing already posted is orphaned,
read-modify-write with the last writer winning the list — plus
download and run. Run starts the game where this Tulip has it (the
launcher's own `ui.start`, with `_runnable` widened to shipped apps —
a games tab full of rally and solitaire is where `app_folder`-or-`.py`
stops being enough) and downloads it first where only the board does.
A cell's icon is the app's OWN first (`appicon` — the shipped atlas or
a downloaded folder's icon.png), then its board icon, then the generic
folder; the board listing rides beside the kv fetch and either landing
without the other still draws. The tab is index 2 because chat has
been 1 since the app was two tabs and the tests tap it by value; it
refreshes on the tab EDGE (and on activate when already in front),
which is fetch-on-entry, the leaderboard's own activate rule.

**A TAP ASKS; `frame()` ACTS.** Every handler sets `self.todo` and
returns. Opening the detail view, closing a dialog, starting a download
and presenting the picker all rebuild nodes, and a handler runs from
inside surfer's touch dispatch — walking the very tree the rebuild frees.
The launcher's rule; this app would break it in five places without it.

**THE APP SAYS WHAT IT DREW.** A surfer label is write-only — `set_text`
goes in and nothing comes back — so every status line is kept beside its
node (`note_text`, `d_note_text`, ...). That is what lets a test check
the sentence somebody actually READS rather than only that a request
returned 200, and it is `taskbar.layout()`'s answer to the same problem.

**The picker takes a file OR a folder**, which is atlas's Save dialog one
step wider: atlas picks a DESTINATION so its list is folders only, this
picks a THING TO SEND, so a folder is both somewhere to go and something
to choose. Hence two ways out — tap a file, or `send this folder`.

Four MicroPython and surfer facts this cost a run each, all worth
knowing before writing the next app:

- **`textinput` reads `.text`, not `.value`** — `.value` is the checkbox,
  slider, knob and colorpicker. It also draws TEXT AND NOTHING ELSE, so a
  field is a rect with one of these on top, and `.mask = "*"` is how a
  password field hides itself while the buffer stays as typed.
- **AND IT HAS NO KEYBOARD OF ITS OWN.** An app that does not drain
  `surfer.keys()` and hand them to the focused field has given somebody a
  box that draws a caret and accepts nothing — reported from the mac as
  "I cannot focus these boxes to type in them", and invisible to every
  test that ASSIGNS `.text` instead of typing into it. `world` keeps a
  `self.fields` list, focuses on a tap and on a dialog opening, shows
  which one has the keys by recolouring its RECT (a label cannot change
  colour), and routes in `frame()`. midicontrol's window is the same
  bargain one field wide.
- **There is no `KEY_TAB`.** Tab arrives as `KEY_TEXT` with `"\t"`,
  because SDL only sometimes emits 0x09 and the control-character filter
  eats it otherwise; surfer's hal pushes it explicitly. ^Tab (0x1e) never
  reaches an app at all — the host takes it to switch.
- **MicroPython's `str` has no `ljust`** — the same family of gap as the
  missing `isalnum` that once spun the editor until the OOM killer
  arrived. Pad by hand.
- **A label's text cannot be read back**, hence the reporter above.
- **`sys` is immutable**, so a driver running inside a booted tulip
  cannot be handed `sys.argv` — the port rides in the environment. And
  `print` in there is the ON-GLASS console, so a test that reports with
  it reports into a window nobody is capturing; `sys.stdout.write`.

**AN ACCOUNT HAS A PUBLIC HALF, AND IT EXISTS BECAUSE THE E-MAIL IS
PRIVATE.** `about` is up to 2048 characters somebody writes about
themselves; tapping their name anywhere in the app — a chat line, a
file row's owner column, the detail panel's `by` line — opens a card
with the name, how long they have been here, how many things they have
up, and that paragraph.

**NO E-MAIL, EVER, AND THE SHAPE OF THE CODE IS THE GUARANTEE.**
`worldstore.person()` NAMES its columns instead of handing back the
row, so a field added to `person` tomorrow is private until somebody
deliberately publishes it here. Exactly one route ever returns an
address — `/api/world/me`, gated on your own token — and somebody who
wants theirs known puts it in `about`, which they wrote and can
delete. `make test-world-api` asserts the public dict is exactly
`{about, items, name, since}` rather than merely that `email` is
absent, because the failure to catch is a NEW field arriving, not the
old one coming back.

**IT RIDES IN THE BODY, NOT THE QUERY STRING**, which is the one place
this service breaks its own rule that metadata goes in the URL: a
blurb is a paragraph with newlines in it, and 2 KB percent-encoded is
a URL proxies and logs start cutting. Refused over the cap rather than
truncated, the upload cap's lesson in prose — and cut CLIENT-side at
`worldnet.MAX_ABOUT` too, so 3 KB of typing does not become a round
trip that fails.

**THE TAB IS WHAT SOMEBODY OPENS, AND `activate` IS NOT IT.** Reported
from the web build as "I load the page, go to settings -> world, I am
logged in and the about box is empty". `activate` fires when the APP is
presented; tapping through to World inside a settings that was already
up fires nothing, so the account line and the box held whatever they had
when the app was last presented. On a FRESH open it works, because
activate had just run — which is what made the report hard to pin down
and is the shape of half-working worth naming. `frame()` edge-triggers
on the tab BECOMING World now, one comparison a frame rather than a
request a frame.

**AND A FAILED `/me` SAID NOTHING AT ALL**, which is the other half of
the same report. `signed in as X` is read from a PREF — true about this
machine's memory, and silent about whether the token still works. So a
stale token 401s, the callback returned without a word, and an empty box
is indistinguishable from an empty blurb. It says so now, and it does
NOT clear the box: what is in there may be something somebody is
halfway through typing, and throwing that away because a request failed
is the worse of the two mistakes.

**`make test-web` DRIVES THE BOARD FROM A BROWSER NOW**, because this
was the first bug where the report was "on web" and every desktop test
passed. The web build talks to the service with `fetch` and its token
rides in a header — a preflight, a cross-origin policy, a different
`net.py` branch — so a local world service on another port is started
beside the page and the whole trip is made for real: sign in, a
token-gated GET, and settings filling its box on a page load.

The first run of it reported three confident failures about code that
was fine, because `python3 -m uvicorn` is not the venv and the service
never started — and a refused connection and a real CORS fault are the
SAME "Failed to fetch" from inside a page. It uses `.venv-friend`'s
python and skips the whole block when nothing comes up, rather than
blaming the build for a service that was never there.

**`surfer.textarea` IS THE FIELD, and it is a REAL WIDGET because the
hand-rolled one was nasty.** surfer's `textinput` is ONE LINE — its own
binding says so — so the first cut of this was a textgrid with a caret
painted into it by hand in Python: MONOSPACED by construction (a
textgrid refuses a proportional face), re-wrapped in the host language
on every keystroke, and a second opinion about where a word breaks. It
came back from the bench as "a bit nasty" and it was.

The widget is the SAME NODE as textinput with a wrap and a height, not a
new node type — surfer's widget set stays small, and the parts that are
hard (a UTF-8 buffer, a caret, a selection, insert/backspace/delete) are
identical, so two copies of them agree right up until somebody fixes a
bug in one. What multiline adds is where a caret IS, and that is
arithmetic over `surf_tlayout`, the layout walker the label and the
paint already use — which is what makes it proportional, kerned and
emoji-capable for free, and what stops the caret ever disagreeing with
the glyphs about where a line broke.

- **`rows` is LINES, not pixels**, because a face is the host's
  preference; ask for five and get five of whatever it turns out to be.
  `lines` is what the TEXT takes wrapped, which is a different number
  and is how anything asks "is there more than fits".
- **Enter is a new line HERE and the caller's in a one-line field**,
  where it has always meant `submit`. `key()` returning False for what
  it did not consume is what lets both be true.
- **A caret at the end of a line is ON that line.** A newline has no
  glyph, so the layout walk steps straight over it — answering with the
  glyph it FOUND put the caret a whole line ahead, and Down from there
  skipped a line. Caught by surfer's own test, not by looking.
- **No goal column**, deliberately: crossing a short line lands at that
  line's width rather than coming back out where it started. A goal
  column is remembered state on the node that every other movement has
  to invalidate — worth it in a code editor, not in a five-line blurb.
- **No read-only flag and none is needed**: a text node has no keyboard
  of its own, so a field nothing feeds cannot be typed into. That is
  what makes the world card's copy read-only.

**AND THE WORLD TAB LOST ITS EXPLAINERS TO FIT.** Two paragraphs — what
an account is for, and what `about` is for — cost 60 rows of a 434-row
page, which is what pushed the buttons off the bottom the moment the
blurb went in. A settings tab is a form somebody came here on purpose to
fill in: the labels beside the fields already say what each one is, and
`about you (public)` says the one thing that is not obvious, in the
place somebody needs it — before they type, not after. Everything below
the box is placed from the box's MEASURED height, so the next change of
house font cannot push it off again, and `world_field_y` reports where
the fields landed because a test cannot ask a node where it is on the
screen.

**"7 THINGS UP HERE" IS A BUTTON, AND WHAT IT DOES IS A SEARCH.**
Tapping it puts `from:appdriver` IN THE SEARCH BOX and runs it — not a
filter the app is silently in. That distinction is the whole design: a
query term is something you can READ, edit (`from:pokey drums`), clear
and re-run, and the board goes on saying why it is showing what it is
showing. A hidden filter mode is the same list with no way back out of
it and nothing on screen admitting it is on. atlas made the same call
about its size filters, which are terms in the box as well as sliders.

`worldstore.parse_query` is the parser and it is its own function so a
test can call it: `from:` is pulled out wherever it appears and
whatever its case, the words either side stay words, `fromage` is a
word, and TWO of them mean the LAST — two owners is always the empty
set, so the alternative is a query that cannot match anything. The name
is matched case-insensitively, the way sign-in and `/person/{name}`
match one, because the name being tapped came off a card.

The count is drawn in the name's own colour with a `>` on the end,
because a line of grey type does not say it can be tapped — and a
label's colour is baked when the node is made (rally's rule), so that
had to be decided at build time rather than when the card opens.

**A ROW'S OWNER COLUMN IS ITS OWN GROUP OVER THE ROW'S**, because a hit
walks UP: the row's handler is that group's ancestor, so a tap that
misses the name still opens the item and one that lands on it opens the
person. Its first cut was the name's own 20 rows — 3 mm on the panel,
under every thumb guideline there is, and the test tapped the middle of
the row and missed it entirely. It is the full row height now with the
download count inside it, the task bar's rule about hit boxes being
bigger than what they draw.

**A CONFIRM SAYS WHAT ITS BUTTONS DO, AND ONE OF THEM DID NOT.**
`ask_confirm` takes the pair (`yes=`/`no=`), and the DELETE call site
never passed one — so it inherited the default, which is the OVERWRITE
pair, and asked "Take probably off the board? This cannot be undone."
over buttons reading `replace` and `keep`. Reported from a Tulip
alongside the other half: **"What is the 'Board'? My tulip board or the
bulletin board?"** — a fair question on a machine that IS a board, in
an app whose own name for itself is TULIP WORLD.

Both are the same fault seen twice: a destructive dialog that does not
name what it destroys or what the answers mean. It reads `Delete X from
TULIP WORLD? It goes for everybody, and this cannot be undone.` over
`delete` / `cancel` now, and the upload's replace question lost its
`keep` too — you are half way through sending something, and "keep"
names the copy already up there rather than the act you are in the
middle of.

**THAT NEEDED TWO LINES, and one was a CEILING ON WHAT COULD BE
ASKED.** The question was a single label cut at 60 characters, so a
confirm could not afford to name the thing AND say what would happen —
which is precisely why "the board" was doing all the work. `c_lines` is
two labels with the text wrapped on whole words, and `c_lines_text`
mirrors what was DRAWN against `c_text_text`'s what-was-asked, so a
question that outgrows the panel fails in `make test-world` rather than
on somebody's Tulip.

**THE ROOM SAYS HOW LONG AGO, AND KEEPS SAYING IT.** The chat kept
RENDERED LINES — each message wrapped into strings the moment it
arrived — which is why it could not carry a time at all: an age
rendered once is an age frozen for ever, so a room left open would read
`just now` against every line in it. `chat_msgs` holds the messages and
`_chat_render` builds the lines on every draw, which happens on every
poll, so the ages tick. `_ago` grew a seconds branch for it; the age is
right-aligned on a message's FIRST line only (an age repeated down a
wrapped paragraph reads as several messages sharing a time) and is
dropped entirely on a narrow screen, where those fifteen columns are
the message.

**THE THREE COLUMNS ARE THREE COLOURS** — dark purple for who said it,
dark orange for how long ago, the body ink for what they said — which
is what lets the eye find a name without reading one. Both are DARK
because the transcript sits on this app's near-white paper and contrast
against the page is the only thing separating a column from the prose
beside it; a bright purple on white is decoration, a dark one is a
column. It costs THREE `set_cells` calls a row rather than one, since
that call takes a single colour for what it writes — still the
console's shape and not vt.py's per-cell one, because nothing here
keeps a shadow. The age's WIDTH is reported per line by `_chat_render`
rather than re-derived by the draw, which would be guessing at where a
right-aligned run starts. `make test-world` reads it out of the
FRAMEBUFFER, because this is the one thing the app's own mirrors cannot
answer: `chat_lines` is the same string whichever colour it was painted
in.

**AND IT SCROLLS BACK — four screens, and NOT through the grid's own
ring.** `grid.scrollback()` is what the REPL uses and it is the wrong
tool here for one reason: the ring holds rows that have already been
WRITTEN, and a row that has scrolled off cannot be rewritten, so every
age in the history would freeze at the moment it was drawn. Keeping the
messages and re-rendering the window costs one list of strings and buys
a transcript whose times stay true. The drag is the editor's contract —
one line per cell of travel, truncating toward ZERO rather than by
`//`, or 50 px is 4 lines one way and 5 the other. Saying something
snaps to live (the console's rule: typing jumps to the bottom);
scrolling back while OTHER people talk holds its place, which is what
the unread badge is for.

**CHAT DEDUPES BY ID, NOT BY ARRIVAL.** `since` is applied by the server
when a request is SENT, so two polls that overlap are both told about the
same message — and sending a line starts one poll while the periodic one
may already be in the air. Appending on arrival showed everything you
said twice. The id filter makes it idempotent; a single-flight guard
stops the pointless second request. `chat_last` also advances FROM THE
MESSAGE and never from the reply's `last`, which is the newest id in the
whole room: with more new messages than fit one page, adopting it would
step past the ones that answer did not carry and they would never appear.

**`prefs.save()` WRITES `sorted(DEFAULTS)` AND NOTHING ELSE.** A key that
only ever gets `prefs.set()` lives for the session and is gone at the
next boot — silently, because setting it works and reading it back in the
same session works. worldnet's token did exactly that and signing in
looked like it had stuck. Anything meant to persist has to be in that
dict; `world_token` and `world_name` are.

**A TEST THAT WRITES FILES MUST CHDIR FIRST.** `fs.setup()` chdirs into
the user's real Tulip directory at boot, so a driver running inside a
booted machine writes among somebody's actual apps and songs. The world
app driver did, for a while — `app_folder/` ended up nested nine deep in
a real user directory, each run tarring the last run's leftovers. It
takes a scratch directory from the environment now, and puts the real
prefs back when it is done.

`make test-world` is now two stages: the protocol with no screen, then
the app booted for real. The app half checks what a screenshot cannot —
a tap reaching a row THROUGH surfer's touch queue (a handler on the
background rect would look identical in a picture and be dead), the
overwrite confirm for a file AND for a folder, a folder arriving expanded
rather than as a tar, and a long chat line wrapping instead of running
off the grid.

## One admin panel, at tulip.computer/2/admin

There were TWO, and between them no way to change anything. friend's
`/dashboard` was a token-gated log of every generation; world's was a
PUBLIC read-only view of the board, the room and the kv drawer. Two
pages, two auth stories, two services, one operator — and a board about
to be opened to strangers with no screen anywhere that could delete a
message, rename an account or clear a shelf row somebody had filled
with rubbish.

`server/admin.html` is both, with tabs — **friend / people / files /
chat / app data** — and it can edit and delete. The three rules the old
pages were built on all survive: ONE FILE with no build step and no
dependencies (a dashboard that needs npm is a dashboard that stops
working in a year), nothing user-written ever reaching `innerHTML`, and
every pane reporting what it actually drew.

**IT IS SERVED BY THE WORLD SERVICE AND REACHES FRIEND BY PROXY.** The
alternative — a page talking to two origins — is what forces a token
into JavaScript, and the whole point of the auth below is that no
JavaScript here holds a secret. `/admin/api/friend/{what}` is the hop,
and it is the same seam this pair already has pointed the other way
(friend asks world who a token belongs to). Two things about it:

- **AN ALLOWLIST, NOT A PASS-THROUGH.** The proxy carries the admin
  token, so anything reachable through it is reachable AS the operator
  — and a `{path:path}` that forwarded anything would include
  `/api/friend/generate`, which spends money. `FRIEND_GET` names the
  seven reads the panel wants, and every segment after the head is
  checked against a class WITH NO DOT IN IT, because with one `..`
  matches (two characters, both legal) and walks straight out of
  `/api/friend/`.
- **A friend that does not answer is a 502 with the reason.** It is a
  different service and it can be asleep, redeploying or gone; "the
  friend tab is empty" and "friend is down" must not look the same.

**HTTP BASIC, USERNAME `admin`, PASSWORD THE ADMIN TOKEN**, and that is
a UX decision rather than a security one. A token box in the page (what
friend's dashboard had, kept in localStorage) cannot survive being
proxied onto another domain, and it means the page holds the secret. A
Basic credential is held by the BROWSER and attached to every request
the page makes on its own — so each fetch under `/admin` is gated with
no header in any JavaScript and no token in any URL (a URL ends up in a
screenshot, which was dashboard.html's own rule). It is also why
everything hangs off `/admin`: browsers scope a credential by origin
and path prefix, so an API route somewhere else would not get it.

- **A 401 WITH A CHALLENGE, NEVER A 403, FOR THE PANEL.** Only a 401
  carrying `WWW-Authenticate` makes the browser put up its password
  box; a 403 is a dead end with no way to offer the credential. The
  routes a SCRIPT uses (`admin_replace`, `admin/upload`, `admin/tag`)
  keep their 403, because a script handed a challenge it cannot answer
  just retries a prompt nobody can see.
- **AND `X-Admin-Token` STILL WORKS**, for the same reason: one secret,
  two ways to present it. `tools/world_backfill.py` and
  `worldnet.upload_as` are not browsers and asking them to learn Basic
  would buy nothing.
- **A SERVICE WITH NO TOKEN SET HAS NOT GROWN A DOOR.** The panel
  answers 503 and says which variable to set, because the person
  reading that is the operator and it is the sentence that saves them
  an hour. The API routes answer 403 whatever the reason, so a probe
  cannot tell an unconfigured service from a wrong guess. That split is
  the one place the two differ.

**ONE SECRET FOR BOTH SERVICES.** `server/adminauth.py` prefers
`TULIP2_ADMIN_TOKEN` and falls back to the old per-service name
(`FRIEND_ADMIN_TOKEN`, `WORLD_ADMIN_TOKEN`) — not politeness: these are
live services with live variables, and a deploy that lands before the
new one is set must not lock the operator out of the panel that would
let them fix it. Set it on both and the fallbacks stop mattering.

**THE PUBLIC DASHBOARD IS GONE, ON PURPOSE.** world's was open because
every pane read routes that were already public, which was true and is
not the question: a page listing every chat message and every
high-score row to anybody who finds the URL is a bigger surface than a
launch wants, and the board is what the `world` app is for. Both
services' `/dashboard` now 307 to the panel, because that link is in
bookmarks and in this repo's own history.

### What it can change, and what it deliberately cannot

`worldstore`'s admin half is a separate section of that file, because
every function above it answers a question a stranger is allowed to ask
and every function below it edits somebody else's work — two review
standards, two sections.

- **`set_person` is an ALLOWLIST, not `**fields` into SQL.** The other
  four columns are `salt`, `pw`, `rounds` and `lname` — the password
  and the uniqueness key. A typo in the panel must not be able to reach
  any of them, and a column added later must not become editable by
  having been added. `lname` moves WITH a rename, or the two disagree
  and the account is one nobody can sign in to again.
- **`set_item` edits the TEXT and the flags, never the bytes.**
  `bytes`, `sha`, `has_image` and `has_shot` describe files on the
  disk, so a row claiming a shot that is not there draws a broken image
  on the board. Replacing a payload is `admin_replace`, which writes
  the blob and the row together.
- **A kv value is checked as JSON at the door and stored COMPACT.**
  This is the one route where a value is typed by hand, so it is the
  one place a row every reader will throw on would be introduced. The
  editor shows it pretty-printed because that is the whole reason to
  open one, and the panel re-serializes on the way back: saving the
  pretty text would grow the row by its whitespace, which for a big
  score table is how a save nobody meant to change anything with comes
  back refused for being over the 16 KB cap.
- **The operator is not a player.** An admin write leaves `who` NULL
  rather than stamping their own id into a high-score row's audit
  column, which would be a lie about who scored.
- **The download preview does not count.** The public route increments
  `gets` because a download there is somebody taking a copy; an
  operator checking what a row contains is not, and a panel that
  inflated the number on the screen it displays it on would be lying
  about its own data.

**DELETING AN ACCOUNT LEAVES THE WORK STANDING, and that made the
listing queries LEFT JOINs.** `delete_person` removes the person and
their tokens — a live session is the one thing "deleted" cannot be
allowed to mean — and nothing else. With the inner joins that were
there, their files and messages would not have been deleted, they would
have become INVISIBLE: gone from the board, gone from the panel, still
on the disk, still counted by `stats()`, and unreachable by the one
screen that could clear them. So an orphan still lists with no owner on
it, the panel draws that as `(deleted)`, and the confirm says the
counts out loud before you press it — "delete user" does not read as
"and their four apps stay up", so it has to be said.

### Three things the page itself had to get right

- **THE LIVE REFRESH STOPS WHILE AN EDITOR IS OPEN.** A redraw rebuilds
  the table, and rebuilding it under somebody who is typing into it
  throws their typing away — which is friend's own reason for moving
  generation detail onto its own page, arriving one layer down.
- **A REFUSED SAVE REDRAWS NOTHING.** The two obvious shapes are both
  wrong: redrawing AFTER the message wipes it (the reload says "") and
  redrawing FIRST throws away what was typed, which for a name that is
  taken or a value that is not JSON is exactly the text the operator
  needs in front of them to fix it. So a refusal leaves the editor, the
  typing and the table exactly as they were, with the reason above
  them. A SUCCESS says its piece after the redraw, or the reload wipes
  that too.
- **NO ABSOLUTE PATHS AND NO HOSTNAME ANYWHERE IN IT.** The page is
  mounted at the world service's own `/admin` and, through a rewrite,
  at `tulip.computer/2/admin`; it works out where it is from
  `location.pathname` and hangs everything off that. `gen.html` does
  the same, stripping its own `/gen/<rid>` to find the root. An
  absolute `/api/` would 404 on the proxied mount — and an absolute
  host would be the one thing on the page that knows where it lives,
  which is what the icons, the screenshots and the downloads get their
  own `/admin` routes for.

`make test-world-api` covers the gate first (a panel that can delete
accounts and answered without a password would be the worst bug in this
repo), then each pane's route, then each write, then the orphan
behaviour from both ends, then the proxy's allowlist and its traversal
guard.

## tulip.computer/2

The web build lives at `tulip2-web.vercel.app` and is served at
**tulip.computer/2** by a REWRITE in the tulipcc repo
(`tulip/web/vercel.json`), which is the project that holds that domain.
Vercel does not do path-based domain assignment, so a proxy is the only
way to put two projects on one hostname — and it is the right one
anyway: a path serving a COPY would be a second deploy somebody has to
remember, which is exactly how a stale wasm shipped once already. The
rewrite means the path is whatever tulip2's own push-to-deploy last
built, with no step in between.

Four things in that file are load-bearing, and each was a way to get it
wrong — two of them found by getting them wrong:

- **`/2` REDIRECTS TO `/2/` BEFORE ANYTHING ELSE.** index.html asks for
  its loader and its wasm by RELATIVE name (`./micropython-<hash>.mjs`),
  so without the trailing slash those resolve against the domain root
  and 404. 307 rather than 308, because a permanent redirect is cached
  by the browser for ever.
- **`:path(.*)`, NEVER `:path*` — THE STARRED FORM DOES NOT MATCH AN
  EMPTY SEGMENT.** With it, `/2/index.html` worked and `/2/` and
  `/2/admin/` fell through to a Vercel 404, which is the shape of this
  bug that looks like the ORIGIN is broken rather than like a rule that
  did not match.
- **THERE ARE NO COMMENTS IN `vercel.json`, and that is enforced.**
  Vercel validates the file against a strict schema and refuses an
  unknown property, so the usual `"//"` key fails the deploy outright
  (`should NOT have additional property "//"`) — it does not warn and
  it does not ignore it. The reasoning lives in `tulip/web/build.sh`,
  beside the line that copies the file into the deploy root.
- **THE ADMIN RULES COME FIRST**, or `/2/:path(.*)` swallows them:
  Vercel takes the first matching rewrite.
- **`/2` IS EXCLUDED FROM THE SITE'S CATCH-ALL `no-cache` HEADER.**
  tulip2's own vercel.json already answers that question for its files
  — index.html `no-store`, the content-stamped
  `micropython-<hash>.{mjs,wasm}` immutable for a year — and those
  headers come through the proxy. A `no-cache` stamped over the top
  would make every visit revalidate 8 MB that is guaranteed by its own
  NAME never to change, which is the whole point of stamping it.

`tulip2-web.vercel.app` goes on working and is still what the deploy
writes to; `/2` is a second front door onto the same bytes.

**A REWRITE CAN BE TESTED WITHOUT TOUCHING THE SITE, and it should be.**
Both of the mistakes above shipped because the config was only ever
going to be exercised by the deploy that serves tulip.computer. The
check is a scratch directory holding that `vercel.json` and a one-line
`index.html`, `vercel deploy` to a throwaway project, and then curl
every path: `/2` for the redirect, `/2/` for the page, the wasm for its
content type and its `immutable` (the headers come through the proxy
from the other project, which is the half nothing else can show), and
`/2/admin*` for the 401 and the challenge. `vercel project rm` afterwards.
It takes a minute and it is the only thing that proves the file before
it is the live one.

## MicroPython's allocator scanned a quarter-table on every rescan

**~1.4 ms of every animating frame on the P4X was the HEAP ALLOCATOR**,
and it looked like the host poll's fault. Profiling track, the "poll"
window cost 2.5 ms while its eleven functions summed to 0.85; the rest
sat on whatever Python ran FIRST after `surfer.tick()` returned
(`_mouse_tick`, then `sync_bar`, then a probe's own call -- it moved
with the probe). Not another task (per-task runtime put it on
`mp_task`), not GC (one collection in 600 frames), not the scheduler or
the GIL (timed in C: zero). It was the first `gc_alloc` after compose:
0.79 ms for one tuple, and allocation overall at 4.6 ms a frame for
~360 allocations, scanning 62 KB of allocation table per frame.

The ESP32 port runs a SPLIT heap (`MICROPY_GC_SPLIT_HEAP_AUTO`): a
64 KB area and then PSRAM areas added as it grows -- six of them by the
time track runs. When `gc_alloc` runs off the end of an area it marks it
full, and py/gc.c did that with

    area->gc_last_free_atb_index = (i + 1) / BLOCKS_PER_ATB;

where `i` is an ATB BYTE index at that point, not a block index -- so
the hint landed a QUARTER of the way in. Every rescan from the first
area (which `gc_free` in another area triggers, ~40 frees a frame) then
re-walked three quarters of every full area's table in PSRAM, cold after
a compose. The fix is `= i`. Measured: first alloc 0.79 -> 0.085 ms,
allocation 4.6 -> 0.88 ms a frame, 62 -> 7.8 KB scanned, the poll window
2.5 -> 0.92 ms. It is every app's Python, not track's.

**CARRIED AS A BUILD-TIME PATCH**, since this repo never commits inside
`micropython/`: `patches/micropython/py-gc-split-heap-full-area-hint.patch`,
applied to the submodule's working tree by `make mpy-patches`, which
every target that compiles MicroPython depends on (mac, web, both device
builds and flashes, iOS) -- so CI and a fresh checkout get it too.
`tools/apply_patches.sh` skips a patch already in and FAILS the build on
one that no longer applies, which is the signal the pin moved or
upstream took it. Upstream master (checked 2026-09-23) still has the
bug; the PR is to be made on MicroPython's own terms, and the patch is
deleted when the pin moves past it. `c_panel` had temporary
`trace()`/`heap()` readers for this investigation; they are gone, and
what they showed is above.

## Build & test

```
make submodules   # one-time after clone -- tools/bootstrap.sh, and see
                  # "Never clone recursively" above
make mac          # mpy-cross + unix port + surfer (SDL2)
make run          # boot tulip mode (on-screen REPL)
make test         # headless: feeds `import gamma9001` to the REPL,
                  # screenshots to build/tulip2_smoke.ppm — the
                  # acceptance test for any change
make test-vt      # the VT parser on its own, which is what an ssh
                  # session is made of -- and it exists because a
                  # terminal fails in a way that STILL LOOKS LIKE TEXT.
                  # An unimplemented final byte draws no error and leaves
                  # no litter: it draws the same words with the gaps
                  # closed up, which reads as a font problem and sends
                  # you to the bake. Twice, here. The literals are real
                  # wire data captured off Claude Code through a pty,
                  # and every assertion is against the shadow buffer
make test-synth   # headless: gamma9001 AND parallax alive at once,
                  # the AMY numbers they got checked for collisions and
                  # a switch cycle checked for symmetry
make test-gamma-export # gamma9001's export: the module it writes,
                  # imported from a scratch dir and driven for real --
                  # no collisions with its maker, import allocates
                  # nothing, stop() mutes only its own slots -- and the
                  # panel through surfer's touch and key queues, the
                  # armed overwrite and ^Q included
make test-rally   # headless: 40 whole games of Rally 1000, both sides
                  # played by its own AI, the deck counted after every card
make test-rally-ui # ... and its HAND, driven by real taps: the two marks
                  # on a picked-up card, the three ways out of it, and a
                  # Coup Fourre offer left standing while the Pilot waits
make test-solitaire # headless: the stock and the waste, off the
                  # framebuffer -- a deal fans three, the short packet at
                  # the end of a pass fans TWO, recycling restores the
                  # stock's order, undo of a deal and of a recycle put it
                  # back -- plus the shuffle chi-squared under the real VM
make test-tracker # headless: the tracker's keyboard (where `1` is a cut
                  # and where it is the digit 1), the slot budget, the
                  # transport, and the two rules it can break in
                  # silence -- backgrounded playback, and every kit
                  # column holding its OWN DrumSynth (a bare patch=384
                  # loses the kit flags and plays pitch, not drums)
make test-settings # headless: the settings app's tabs -- the strip
                  # picks, and the page you are not looking at is really
                  # gone (a control on it cannot be tapped through)
make test-clock   # headless: the two zone behaviours (a host owns its
                  # own, a device keeps UTC and applies an offset) and
                  # the NTP exchange, through a fake socket -- a test
                  # that reaches the internet fails on a train
make test-emoji   # headless: emoji in both text paths. A screenshot
                  # shows none of it -- the wrong atlas draws a
                  # plausible piece of a letter, a wide glyph clipped to
                  # one cell is a convincing narrow picture, and a name
                  # not in the set drawing anything would be undetectable
                  # downstream. Reads the framebuffer for the grid half
make test-pick    # headless: the ONE file picker, driven through
                  # surfer's real touch queue -- a handler on the row's
                  # background rect leaves the name and icon dead and
                  # looks identical in a screenshot, which is how two
                  # apps shipped it
make test-ssh     # the SSH client. The CRYPTO half runs always and
                  # needs no network -- published vectors for X25519,
                  # AES-CTR, HMAC, SHA-512 and ed25519, the negative
                  # cases included, since a verifier that says yes to
                  # everything passes every valid vector. Under the real
                  # MicroPython on purpose: four of these passed under
                  # CPython and died on the VM (no hashlib.sha512, no
                  # int.bit_length, no `del bytearray[:n]`, and a
                  # built-in exception with no __init__). The LIVE half
                  # wants an sshd -- SSH_TEST_HOST=... SSH_TEST_USER=...
                  # SSH_TEST_KEY=... -- and SKIPS with a message without
                  # one, the way test-nes does with no ROM
make test-files   # the file manager, in a SCRATCH DIRECTORY because it
                  # deletes things. Two halves a screenshot cannot show:
                  # the column arithmetic -- an emoji owns two cells and
                  # set_cells advances by one, so an off-by-one draws a
                  # perfectly convincing listing with the first letter of
                  # every name under a picture -- read back out of the
                  # framebuffer; and what is on the DISK after a question
                  # was answered no
make test-taskbar # headless: the bar's slot layout at every app count,
                  # which button is sunken, the close boxes, and that
                  # the launcher dismisses on a tap anywhere else -- AT
                  # THREE SCREEN SHAPES (1024x600, the 8.8" strip, and a
                  # phone held upright, where the bar fits ONE slot and
                  # pages a dozen apps through it). Every number in the
                  # bar is derived now, and a derivation is only as good
                  # as the shapes it was tried on
make test-ticks   # synth.Ticks, the musical-clock callback. It checks
                  # what the app leaning on it cannot: that every tick
                  # handed over is in the FUTURE (a handler writes
                  # events, and an event in the past fires at once),
                  # that the windows tile the timeline exactly once (a
                  # gap is a dropped beat and an overlap a doubled one,
                  # and neither shows in anything but a ledger), and
                  # that a stall drops what it slept through instead of
                  # replaying four bars at you. Plus the one thing no
                  # scenario test can see: that it is polled from the
                  # HOST tick and not from ui.tick(), which is the whole
                  # reason it exists -- read out of the source, the way
                  # test-edit checks pye's `yield from`
make test-devices # the mac Devices menu, and the half of it that is not
                  # AppKit: a device remembered by NAME rather than by
                  # the index amy takes (an index is "whatever is third
                  # today", so a machine would come back with its synth
                  # on the wrong output and look correct doing it), a
                  # saved device that is not here today falling back
                  # WITHOUT being forgotten, and picking an input being
                  # two changes in one device rebuild. It opens a
                  # window: without one install() has nothing to join
                  # and the menu half reports itself as "not a mac
                  # build", which is a test passing on a broken feature
make test-timer   # headless: the screen timers, through the real
                  # ui.tick() with the clock stubbed at ui._frame_dt.
                  # The check that matters is SUSPENSION -- a
                  # backgrounded app's timer neither fires nor counts
                  # down -- plus death with the quit, the no-burst
                  # re-anchor, and an exception PROPAGATING to the
                  # crash handler rather than being swallowed
make test-cc      # the on-machine C compiler: the dialect, the helpers,
                  # the error messages, a shader and an effect run for
                  # real, and the shaders app picking up an edit to
                  # shader.c. The desktop INTERPRETS the RV32 code the
                  # compiler emits, so this checks what the device will
                  # execute -- all but its jump into executable RAM
make test-anim    # headless: the animated-asset FORMAT -- an ordinary
                  # PNG reads as not-an-animation, a tagged one still
                  # decodes in a tool that ignores the chunk (the whole
                  # argument for this container), the frame size is
                  # derived rather than stored, re-tagging replaces
                  # rather than appends, and the alignment arithmetic
make test-track   # the track demo: the lap closes, the cars advance
                  # and their pixels reach the FRAMEBUFFER, a
                  # straightaway costs no re-render, quit tears down
make test-mesh    # surfer.mesh + the lowpoly demo: the binding's
                  # contract against a GLB built in the test, the BAKED
                  # models loading and spinning (a generator bug hands
                  # the loader plausible bytes surfer's own C suite
                  # never sees), and the app reaching the composed
                  # FRAMEBUFFER -- a forgotten damage() is a black
                  # sprite and a green test everywhere short of it
make test-pixie   # headless: which SOURCE PIXEL landed in which cell,
                  # read back out of pixie's own canvas and out of the
                  # framebuffer -- its two draw paths are two separate
                  # pieces of pan arithmetic and an off-by-one in either
                  # draws a convincing grid of the wrong pixels. Plus
                  # the pinch invariant, which reads as slippery rather
                  # than as broken when it is wrong
make test-friend  # headless: everything a screenshot of a chat window
                  # cannot show -- a line typed through surfer's own key
                  # queue reaching the transcript, a wrap that drops no
                  # word and does not eat /help's columns, the scroll
                  # clamped at both ends, and /quit going through the
                  # frame rather than tearing down the group it is in.
                  # Plus the three routes a BROKEN app comes back by: a
                  # launch that throws, a crash on a LATER frame (which
                  # the smoke check runs the app to find), and `fix`
                  # typed at the prompt by somebody who never had friend
                  # open at all
make test-world   # TULIP WORLD end to end, in two stages: the protocol
                  # against a real service from REAL MicroPython (the tar
                  # round trip, a hostile archive, a unicode description),
                  # then the APP booted for real -- a tap reaching a row
                  # through surfer's touch queue, the overwrite confirm
                  # for a file and a folder, and chat wrapping
make test-world-api # TULIP WORLD's server against a temporary store:
                  # every route, plus what an attacker would try -- a
                  # traversing name checked from both ends, a non-PNG
                  # refused by its magic, one person unable to touch
                  # another's item, and the size cap refusing rather
                  # than truncating. AND THE ADMIN PANEL: the gate
                  # first, because a panel that can delete accounts and
                  # answered without a password would be the worst bug
                  # in this repo -- then each pane, each write, the
                  # orphan an account deletion leaves behind, and the
                  # friend proxy's allowlist and traversal guard
make test-api     # every call docs/tulip2_api.md documents, actually
                  # run -- plus every module name the markdown mentions,
                  # checked to exist. A doc whose examples do not run is
                  # a doc you stop trusting; it found two plausible-
                  # looking wrong signatures on its first pass
make test-nodes   # the node editor, through surfer's real touch queue:
                  # a generator dragged out of the palette landing as a
                  # node, a cord rubber-banded port to port, that cord
                  # FOLLOWING the node it is patched to (read out of the
                  # paper's own pixels after a drag), the inspector's knob
                  # and field writing a param, and AMY hearing the osc
                  # only while a path reaches audio out
make test-midicontrol # headless: appdata's round trip and its three
                  # failure modes, that saved data is keyed by app and
                  # not by bar name, and what a screenshot of a control
                  # surface cannot show -- which control a tap on a
                  # readout picked, save vs cancel, the CC reaching the
                  # wire without repeating itself, and "send to apps"
                  # coming back round to a midi.add subscriber
make test-nes     # headless: a NES frame reaching the FRAMEBUFFER (not
                  # just the image -- a missing damage() is a black
                  # window and a green test), a button reaching the
                  # cart, no-cart coming up as a message rather than a
                  # traceback, and quitting freeing the Image twice
                  # over. Needs a ROM: NES_ROM=path, or a .nes in the
                  # user directory; SKIPS with a message where there is
                  # neither, the way test-web does with no browser
make nes-harness  # the NES core with NO MicroPython and no window:
                  # runs N frames of a .nes and writes a PPM. What to
                  # reach for when the window is black -- it clears the
                  # 6502, the palette and the stride in one second and
                  # leaves only the binding a suspect
make test-stdin   # headless: the terminal as a second keyboard. The
                  # thing worth testing is INVISIBLE -- surfer's key
                  # ring is 64 deep and drops silently when full, so an
                  # unmetered paste of 500 characters delivers about 64
                  # of it with no error anywhere. Plus EOF turning the
                  # poll off, which is otherwise a hot loop on every
                  # frame for the rest of the session
make test-crash   # headless: an app that throws from frame() and one
                  # that throws from a touch handler, each checked to
                  # take itself down and nothing else -- and to leave
                  # the machine holding its traceback, which is what
                  # `fix` at the prompt and friend both read
make bench-edit   # what the editor's redraw paths COST on a real file:
                  # a one-line scroll, a page, and the no-scroll floor.
                  # Desktop numbers — read the RATIOS
make lint         # call arity against the defs in the same file; no
                  # build, no run, catches a say(a, b) that is a say(a)
make fontshow     # every font in surfer's registry, paged
make test-fontshow # ... headless, one screenshot per page
make app          # a real .app: build/Tulip 2.app (make app-run opens it)
make esp32-p4     # TULIP_P4  board: chip rev v1.x, IDF v5.5.1, 360 MHz
make esp32-p4x    # TULIP_P4X board: chip rev v3.1, IDF v5.5.3, 400 MHz
                  # ...and PANEL=normal (default) or PANEL=wide picks the
                  # display; see "Which display" below
make web          # tulip mode in a canvas (needs emscripten); tulip2's
                  # own variant, bindings/tulip2/web/
make web-run      # ... served on :8000
make test-web     # ... in a REAL headless Chrome, driven over the
                  # DevTools protocol by node with no npm install:
                  # boots, imports every app the launcher lists, and
                  # fails on the first traceback
```

`make test`, `make test-synth`, `make test-edit`, `make test-rally`,
`make test-rally-ui`, `make test-solitaire`, `make test-taskbar`,
`make test-tracker`,
`make test-friend`, `make test-midicontrol`, `make test-clock`,
`make test-emoji`, `make test-pick`, `make test-files`, `make test-ssh`,
`make test-vt`,
`make test-pixie`, `make test-anim`, `make test-mesh`, `make test-track`,
`make test-nodes`,
`make test-api`,
`make test-crash`,
`make test-stdin`, `make test-nes`, `make test-timer`, `make test-ticks`,
`make test-gamma-export`, `make test-devices`, `make test-cc`
and `make lint` must
stay green (`test-nes` skips itself where there is no ROM).
`make test-web` too, on a machine with a browser and emscripten — it
skips itself with a message where there is no Chrome rather than failing
a build box that has none.

**Every one of them runs on the DESKTOP, so the device boot path has no
test at all**, and that gap has a shape worth knowing: anything the unix
port has and the esp32 port does not will pass the whole suite and then
fail on the glass. `os.getenv` is the one that bit — it exists only on
unix, tulip.py read `SURF_SHOT_FRAME` through it without the guard its
neighbours had, and the board came up on the backlight, threw
`AttributeError` before there was a console to print it to, dropped to
the serial REPL and drew nothing. A green `make test` says nothing about
this; the only check is a flash. When touching code that runs before
`Console` exists, look for the desktop-only call.
Device-only work uses `make esp32-p4-flash PORT=/dev/...` (or
`esp32-p4x-flash`).

## The Devices menu — which audio device, which MIDI port

`make run` and the .app grow a **Devices** menu in the mac menu bar:
four submenus (Audio Output, Audio Input, MIDI In, MIDI Out), each a
list of what is on the desk with a checkmark on the one in use.
`drivers/mac_menu.m` draws it, `python/audiodev.py` decides what a
choice means, and the two halves know almost nothing about each other.

**IT IS NATIVE CHROME AND NOT A TULIP APP, and that is the same call
the web build already made.** The page under the canvas has these very
four controls, for the reason its section gives — *the page reads the
browser, and Tulip is changed through its own API*. Choosing a device
is the HOST's business: on the web the host is a browser and the
control is a `<select>`; here the host is macOS and the control is an
NSMenu. Putting it in settings' tabs instead would have made it the one
tab that is blank on four of the five targets.

**A CLICK MAY ONLY LATCH.** A menu action fires inside SDL's event
pump, which is inside `surfer.tick()`, which is inside the host's
frame — so acting there tears the audio device down from the middle of
a frame that is halfway through composing a screen. It is the
launcher's "a tap ASKS and `frame()` acts" rule arriving from a
direction that has nothing to do with touch, and `audiodev.poll()` sits
in tulip.py's tick beside midi, wifi and net in exactly the shape they
all have.

**A DEVICE IS REMEMBERED BY NAME, NEVER BY THE NUMBER AMY TAKES.**
`config.playback_device_id` is an INDEX into miniaudio's enumeration,
and that enumeration is a fact about what is plugged in at the moment
it is asked: unplug one interface and everything after it moves up a
number. A saved 3 is not a promise, it is "whatever is third today", so
a machine would come back tomorrow with its synth on the wrong output
and look completely correct doing it. The four prefs keys
(`audio_out`, `audio_in`, `midi_in`, `midi_out` — in DEFAULTS, or
`save()` would not write them) hold the name somebody chose.

**AND WHAT IS MISSING IS NOT FORGOTTEN.** A saved name nothing answers
to falls back to the system default for the session, says so once, and
STAYS IN THE PREFS — so plugging the interface back in and restarting
puts the machine where it was. Clearing it would mean an interface left
at the office costs you the setting.

The sentinels are not all the same, because the questions are not: `""`
is the first row of each menu (the system default, or every port), and
**`audio_in` is `None` for OFF, because off is a real state and not a
device**. Opening a capture device is what raises the microphone
permission dialog — and on the .app, what needs
`NSMicrophoneUsageDescription` in the Info.plist, without which macOS
does not refuse the open, it TERMINATES the process. So picking an
input is two changes at once (which device, and that input is on at
all) and goes through ONE `c_amy.audio_device(out, in, on)` call:
miniaudio decides playback-vs-duplex when the device is CREATED, so
each part would otherwise be its own teardown and rebuild — two audible
gaps for one click.

**THE CHECKMARK IS READ FROM AMY, NOT REMEMBERED.** Every open asks
`amy_global.config` and `amy_midi_port_selected()` what is actually in
use, so there is one answer to "which one is on" and the menu cannot
drift out of step with the machine — `hidden` being write-only on a
surfer node is the same lesson one layer up. The lists are rebuilt on
open too (`menuNeedsUpdate:`), so a keyboard plugged in while Tulip is
running is in the menu the next time it is pulled down, with no polling
anywhere.

**Two build facts, each of which fails silently if forgotten.** The
Objective-C is an archive (`build/libmac_menu.a`, AppKit linked)
because MP's rules compile `.c` only — `libamy_macos_midi.a`'s trick —
and the MicroPython module is a SEPARATE `drivers/mac_menu.c` compiled
as a usermod source, for `drivers/nes.c`'s reason: **the QSTR scan only
walks sources**, so a `MP_REGISTER_MODULE` inside the archive would
compile, link, and leave `import c_macmenu` failing with nothing
anywhere to say why. `drivers/mac_menu.h` is the seam.

**WHAT THE MENU DREW IS REPORTABLE**, `taskbar.layout()`'s contract for
`taskbar.layout()`'s reason: an NSMenu cannot be walked from Python, so
a test that recomputed the rows would only ever agree with itself.
`c_macmenu.rows(kind)` runs the delegate's own rebuild and reads the
real items back, checkmarks included, and `c_macmenu.pick(kind, index)`
puts a choice in the very latch a click sets. `-[NSMenu update]` was
the obvious way to force that rebuild and is the WRONG one — it
validates items, while `menuNeedsUpdate:` is only sent when a menu is
about to be DISPLAYED, so through that door every submenu reported
empty while the real ones populated perfectly.

`make test-devices` drives all of it, in its own drawer
(`TULIP_HOME`) because it writes prefs — `make test-gamma-export`'s
lesson. It opens a WINDOW, because without one `install()` has nothing
to join and the menu half quietly reports itself as "not a mac build",
which is the exact shape of a test that passes on a broken feature.

**ON LINUX THERE IS SELECTION BUT NO MENU**, and that is the honest
split rather than an oversight. Everything under the menu works there —
`c_amy.midi_ports()`, `audiodev.choose()`, the prefs, `apply_saved()` at
boot — because none of it is mac-specific; what is missing is only the
chrome, since a Linux desktop has no one menu bar to hang it off. So a
Linux Tulip picks its MIDI port from the prompt
(`audiodev.choose(audiodev.MIDI_IN, 2)` after `audiodev.lists()`), and
it sticks. `libasound2-dev` is what the Linux desktop build wants for it, and it is
**detected rather than required** — `bindings/tulip2/micropython.mk`
compile-tests the header exactly as amy's own Makefile does, and without
it `AMY_ALSA` is unset, `linux_midi.c` is an empty translation unit and
amy keeps the no-op `run_midi` it always had there. That optionality was
learned the hard way: making it mandatory took out **eleven of amy's
twelve CI jobs**, because runners and containers have no libasound and
had built amy perfectly well for years.

### What this cost amy

Three commits, and the first two are surface amy did not have:

- **`amy_audio_device_count/name`.** `config.playback_device_id` is an
  index and `amy_print_devices()` writing the list to stderr was the
  only way to see it — fine for a command line, no use to a menu. Same
  order, so a host can list, pick, and store the index straight into
  the config.
- **`amy_midi_port_count/name/selected/select`.** amy listened to every
  CoreMIDI source and sent to every destination, which is the right
  default and is still what -1 means. The index is resolved ONCE, when
  it is chosen, into CoreMIDI's persistent unique id, and everything
  afterwards asks for that — an index is only true until the next thing
  is plugged in, and a selection that quietly becomes a DIFFERENT
  device is worse than one that goes away. `-2` comes back for a port
  that was chosen and is not on the desk, which is not the same as -1.
  Two things fell out: ONE input port with every source connected and
  tagged (a port per source gave the callback nothing to tell them
  apart by), and reconnection on `kMIDIMsgSetupChanged` — a keyboard
  plugged in after startup was a source nothing was ever connected to,
  invisible while amy took every port and the first thing anybody would
  try with a list in front of them.
- **A guard on the client.** `MIDIGetNumberOfSources()` in a process
  that has never made a MIDI client does not answer, it **BLOCKS** —
  `midi_out()` has carried a guard against exactly this for the same
  reason. The port functions are the first thing a host calls, often
  before `amy_start()`, and without the guard the answer to "what ports
  are there" was a hung machine with no output and no error. Found the
  hard way; with it, no client means no ports, which is also true.
- **Linux MIDI, over ALSA raw MIDI** — amy had none at all
  (`amy_midi.c` said so in a commented-out `fprintf`), so shorepine/amy
  PR #563 (A. Doinel's contribution) is folded in and carries the same
  four calls.

  **A PLATFORM FILE IN AMY GUARDS ITS WHOLE CONTENTS**, and forgetting
  that is what broke CI: the Arduino builds compile every `.c` in
  `src/` whatever the target is, so an unguarded `linux_midi.c` handed
  `<poll.h>` to the Pico, the Teensy and the ESP32-S3. Emscripten was
  the same story one header along — **emcc defines `__linux__`** — so
  the platform macro cannot be the guard. `libminiaudio-audio.c` and
  `macos_midi.m` both wrap themselves; this one now does too, on
  `AMY_ALSA`.

  **-1 CANNOT MEAN THE SAME THING ON THE TWO DESKTOPS.** macOS can hold
  every source and destination open at once, so there -1 is "all of
  them". ALSA raw MIDI is one handle per device and there is no
  listening to everything, so on Linux -1 is the **virtual port**: amy
  appears in the MIDI graph under its own name and anything may connect
  to it with `aconnect`. That is the Linux idiom for "no particular
  device", it is what a soft synth does, and it is what #563 did before
  there was a choice at all — which is why it stays its own code path,
  a single duplex `snd_rawmidi_open(..., "virtual", ...)`, the exact
  call anybody has actually run.

  A selection is pinned by NAME, because ALSA has no equivalent of
  CoreMIDI's unique id: `hw:1,0,0` is a position in a list, so plugging
  a second interface in makes yesterday's string somebody else's
  device. The string is kept only as a hint and the name is what is
  matched — the same guarantee, arrived at differently.

  **The read thread owns the handles**, and a selection only says what
  is WANTED: `snd_rawmidi_read` blocking in one thread while
  `snd_rawmidi_close` runs in another is the shape that crashes rarely
  and unreproducibly. It polls the descriptors ALSA hands out with a
  100 ms timeout rather than #563's tight read-and-`usleep` loop, which
  is also what lets a selection change and a quit take effect at all —
  a blocking read on an idle keyboard waits forever.

  Three things fixed on the way in, each of which would have bitten
  quietly: `midi_out` did not call `midi_out_external_hook`, which
  `amy_midi.h` requires of every implementation and macOS does, so
  amy's external output hook would simply never have fired on Linux; it
  wrote to the tx handle with no NULL check, so a `midi.send()` before
  `run_midi()` was a crash rather than a dropped message (macOS guards
  the same thing); and a port that would not open called `exit(1)`,
  taking down the host application over a missing cable.

## The mac .app

**The desktop boots with `-X heapsize=64m`, and the flag is
load-bearing.** The unix port's default GC heap is 2 MiB, FIXED — while
the device auto-grows into 32 MB of PSRAM
(`MICROPY_GC_SPLIT_HEAP_AUTO`) and the web page passes 64 MiB to
`mp_js_init` — so an unflagged mac Tulip was the smallest-heap Tulip by
thirty times, and a World upload died tarring a modest folder
(`MemoryError: memory allocation failed, allocating 32257 bytes` out of
`worldnet.tar_dir`, which builds the archive in memory, then copies it,
then hands it to net as a body — three copies of the folder alive at
once by design, priced for the device's headroom). The same-answer-on-
every-target rule, applied to the biggest pool there is. It lives in
`MPY_HEAP` in the Makefile — every recipe that RUNS the binary goes
through `MPY_RUN` — in `macos/launch.sh` for the .app, and in the two
test drivers that spawn micropython themselves (test_world,
friend_eval). Stack is the port's default (~80 KB on 64-bit) and has
not needed touching.

**`make run` IS THE APP NOW**: it builds `build/Tulip 2.app` and runs
its executable in the foreground, so the Dock, Cmd-Tab and the menu bar
say "Tulip 2" with the icon while the terminal still gets the output
(and still types, `_Stdin`). It sets `TULIP_DEV=1`, which makes
launch.sh withhold `TULIP_APP_DIR`, so the Update tab treats it as the
checkout it is. `make run-src` is the old bare-binary run off the source
tree. The app menu's **Settings…** (Cmd-,), which SDL adds with nothing
behind it, latches `TULIP_MENU_SETTINGS` in drivers/mac_menu.m and
audiodev.poll() opens the settings app. `CFBundleVersion` is stamped from
build_info's VERSION (`20260925-3` -> `20260925.3`), so About names the
build.

**THE APP TARGETS macOS 15** (`MACOS_MIN`, exported as
`MACOSX_DEPLOYMENT_TARGET`). Left to itself clang targets the machine it
runs on, and the released app was built on a macOS 26 runner: `minos
26.0` in the binary while Info.plist claimed 11.0, so it would not open
on anything older. 15 is the real floor because the bundled SDL is a
Homebrew bottle built for 15. `build/.macos_min` is rewritten only when
the target changes and wipes MicroPython's and surfer's object dirs
then, since neither rebuilds for a changed flag and the runner reuses
its trees.

`make app` assembles `build/Tulip 2.app`. The desktop build is a
MicroPython binary plus a tree of `.py` — nothing is frozen here, unlike
the device — so the bundle carries both, and `macos/launch.sh` (a legal
`CFBundleExecutable`) points MICROPYPATH at the copy in `Resources/lib`
before starting tulip mode. Launched from Finder the working directory is
`/`, which does not matter: fs.py chdirs into the user's own directory at
boot and every path in the launcher is absolute.

SDL2 comes from homebrew, so the bundle copies the dylib into
`Frameworks/` and rewrites the load command — otherwise the .app only
runs on a machine that has brew and the same version of it. That rewrite
invalidates the linker's own signature, and **an unsigned arm64 binary
does not start at all**, so the target re-signs ad-hoc (`codesign -s -`).
That is not the release step: signing with an identity and notarizing is
still to do, and tulipcc's `tulip/macos/package.sh` is the model for it.

The icon is generated, not committed: `tools/gen_icon.py` draws it as
bezier petals and emits an `.iconset` that `iconutil` turns into
`.icns` — so it can be re-cut at any size and restyled by editing three
colours, and it diffs like code. Stdlib only, with its own scanline
filler, because there is no PIL on the build machines.

## Windows and Linux

Both are the DESKTOP build — the same surfer SDL hal, the same amy on
miniaudio, the same Python — packaged the way each platform expects.
Neither needs a line of platform code in an app.

**Linux is an AppImage**, one file, x86_64 and arm64: `make appimage` on
a Linux box, or `make linux-appimage LINUX_ARCH=amd64|arm64` from
anywhere with Docker (`linux/`). The container is Ubuntu 22.04 on
purpose — an AppImage runs on a glibc as new as the one it was built on
or newer, so the OLDEST supported distro is the build machine. The
MicroPython binary and the Python tree go in unfrozen, like the mac
.app; `AppRun` points MICROPYPATH at the copy. Two things it cost:
**linuxdeploy will not exec under emulation** (an x86_64 build on an
arm64 Mac) because its AppImage magic bytes confuse binfmt, so the
script zeroes bytes 8-10 and runs it extracted; and a desktop needs
`libasound2` and the usual X/Wayland client libraries, which the
AppImage deliberately does not carry (the excludelist).

**Windows is MicroPython's own `ports/windows`**, cross-compiled with
MinGW-w64 in Docker (`windows/`, `make windows-zip`), with
`bindings/tulip2/windows` as the variant and everything FROZEN, the
device's shape rather than the desktop's — a folder of `.py` beside an
exe is not something a Windows user should be able to break by tidying.
`win_main.c` is the entry: `-mwindows` (no console window on a
double-click), `AttachConsole` so a launch from a terminal still prints,
and no arguments means `-X heapsize=64m -c "import tulip"` — the unix
port's main is renamed `mp_unix_main` with `-Dmain=`, which is also why
`SDL_MAIN_HANDLED` is set (SDL_main.h redefines `main` otherwise). The
icon and version info are `windows/tulip2.rc`, compiled into the port's
`build/micropython.res` before make runs, so the submodule's own
MicroPython logo never gets built.

**BOTH ARE BUILT ON EVERY RELEASE**, as `release.yml`'s `linux`
(amd64 and arm64) and `windows` jobs: the same `make linux-appimage` /
`make windows-zip` a laptop runs, under Docker Desktop on the
self-hosted `curious` mac (the budget's reason; amd64 through Docker's
x86 emulation). Docker Desktop is an app there and not always running,
so each job starts it and waits -- and runs Docker under a PRIVATE
config with no credential store: the user's names `credsStore: desktop`,
whose keychain read HANGS from the runner's session (the first arm64
run sat 36 minutes in `docker-credential-desktop get`), and every image
here is public anyway. They ship as `tulip2-windows.zip`,
`tulip2-linux-x86_64.AppImage` and `tulip2-linux-aarch64.AppImage`,
with `latest.json` keys `windows` and `linux-<uname -m>` -- the keys
`update.zip_url` asks for, and the Update tab hands either machine a
download link rather than swapping itself.

**The network is WinHTTP, not sockets.** The windows port has no
`socket` or `ssl`, so `drivers/winhttp.c` (`c_winhttp`) runs each request
on a thread of its own with nothing but malloc on it, and `net.py`'s
`_start_win`/`_pump_win` poll it from the host tick — the web branch's
shape (the platform does the HTTP, net.py keeps the contract), so World,
friend, atlas and the update check work unchanged. What does NOT work on
Windows: `ssh` (it needs a raw socket) and MIDI (amy has no Windows MIDI
backend; its functions are stubs there). Audio is miniaudio on WASAPI.

**`fs.setup` walks the root one component at a time and a Windows root
starts with a DRIVE.** `C:/Users/...` rebuilt as `/C:/Users/...` is not a
path, so every mkdir failed and the boot said `files: unavailable
(ENOENT)`. A leading `X:` component is taken as-is and never made.

Portability fixes this needed in surfer, all build-level: `M_PI` has a
fallback where `<math.h>` is strict C11; `posix_memalign` wants
`_POSIX_C_SOURCE` on glibc and does not exist on Windows
(`_aligned_malloc`/`_aligned_free`); `port_sdl.c`'s CPU meter uses
`GetProcessTimes` instead of `getrusage`; and the SDL flags and `AR` are
overridable so a cross build can point at MinGW's. And one here:
`-Wno-implicit-fallthrough`, because GCC enables it under `-Wextra` for
nofrendo where clang does not.

**Testing Windows without Windows**: Wine in an x86_64 container runs the
exe headless — `SDL_VIDEODRIVER=dummy`, `TULIP_HOME=C:/...`,
`SURF_SHOT=Z:/...`, and an ALSA null device (`pcm.!default { type null
}`), because **amy calls `exit(1)` when it cannot open an audio device**
and a container has none. The same asoundrc is what lets the Linux
AppImage run headless. Two harness traps from that session, neither a
platform bug: `$(printf ...)` strips the trailing newline, so the last
fed line is never entered; and gamma9001 (like parallax, voices, pulse,
forest) sees `SURF_SHOT` itself, photographs itself as `<shot>_p1.ppm`
and quits — so the host's own shot shows the REPL and reads as an app
that never presented.

## Which display — `PANEL=wide` / `PANEL=normal`

**Tulip 2 supports ONE resolution, 1024x600** (the final panel will be
about 9", size not yet fixed). `normal` is therefore the default and the
only panel the public docs mention; `wide` and the display-scaling
machinery below (`ui.SCALE`, `WIDE`/`TALL`, `?fit=1`, `TULIP_SCREEN`)
are still in the code for the bench, undocumented to users, and are
candidates for removal.

Two panels share one connector, and which one a build is for is a
BUILD ARGUMENT rather than an edit somebody has to remember:

| | | |
|---|---|---|
| `PANEL=normal` | **the default** | 7" 1024x600, the EV board's own (EK79007) |
| `PANEL=wide` | | 8.8" 1920x480, Waveshare 8.8-DSI-TOUCH-A (OTA7290B) |

```bash
make esp32-p4 PANEL=normal
make esp32-p4-flash PANEL=normal PORT=/dev/cu.usbserial-...
```

It was `#define TULIP_PANEL` in `drivers/port_p4.c` and nothing in the
build ever set it, so switching panels meant editing the driver — which
is exactly the kind of thing that gets left flipped, on the one define
in this tree where being wrong is a **memory** bug rather than a layout
one (surfer composes W-wide rows into the panel's stride, so 1024 into
480 writes 1088 bytes past the end of every row, boots, and dies
seconds later somewhere in the Python heap).

Three decisions, and the first is the one worth carrying:

- **It is a GENERATED HEADER, not a `-D`.** MicroPython's build does
  not rebuild for a flag change — a cmake definition is read at
  CONFIGURE time and cached, so `PANEL=normal` after a wide build would
  relink the previous panel's binary and say nothing. That is the same
  trap the QSTR note and the sdkconfig note already record, and the
  stakes here are higher. `build/gen/tulip_panel.h` is a real file
  dependency: ninja sees it move and rebuilds the driver.
- **Written only when it CHANGES.** The rule is a FORCE prerequisite so
  it re-evaluates every invocation, and rewriting an identical header
  would rebuild port_p4.c and relink on every single build.
- **A name nobody recognises is REFUSED**, not defaulted. The point of
  a knob is that the choice is visible, and a typo that silently kept
  the default is indistinguishable from the flag not being read — the
  failure the whole thing exists to prevent. `tools/gen_panel.py` holds
  the vocabulary, so a third panel is one line there and one `#if` in
  the driver.

The constants are `TULIP_WIDE` and `TULIP_NORMAL` — named for the SHAPE
of the thing on the desk, since that is what somebody picking a build
knows; the controller part numbers stay in the comments beside them.

## The USB gadget — the HS port as a serial, MIDI, audio, disk and camera device

`make esp32-p4x USB=all` (the default; `USB=cdc,midi,audio,msc,uvc` in
any subset, `USB=none`). The P4's **High-Speed OTG port** — the "USB
2.0" Type-C on the EV board, the UTMI PHY — is a DEVICE: plug it into a
computer and the Tulip is a serial port, a MIDI interface, a sound
card, a disk and a camera, on one cable. **What is BUILT is the
ceiling; what is OFFERED is a preference** — settings' Devices tab,
below — so a board built with everything can enumerate as a bare MIDI
interface if that is what somebody wants on their desk. The Full-Speed port on GPIO 26/27 stays the keyboard's HOST
(`usb_input.c`): two controllers, two PHYs, two interrupts, and IDF's
`usb_phy` keeps a context per PHY, so this is the design and not a
coincidence. `drivers/usb_gadget.c` is the driver, `usb_gadget_cfg.h` the
tinyusb configuration, `tools/gen_usb.py` the knob, `c_usb` what Python
can ask.

**IT IS TULIP2'S OWN DEVICE STACK, AND MICROPYTHON'S STAYS OFF.** The
port's `MICROPY_HW_ENABLE_USBDEV` would give CDC for free, on this very
silicon — and it cannot carry the rest, for two reasons that are both
structural. It runs `tud_task()` from the PYTHON SCHEDULER: between
bytecodes on the main task, never during the 16 ms `surfer.tick()`
spends waiting for vsync. A bulk CDC survives that; an isochronous audio
endpoint that has to be re-armed every millisecond does not. And its
configuration descriptor is built from its own CDC+MSC table with no
seam to add an interface from outside. So the gadget owns everything —
descriptors, a FreeRTOS task of its own, the class callbacks — on the
`espressif__tinyusb` component the port ALREADY BUILDS (its class
drivers compile in or out on `CFG_TUD_*`, and until now every one of
them compiled out). Nothing inside `micropython/` is touched;
`MICROPY_HW_ENABLE_USBDEV (0)` is what keeps its copies of the `tud_*`
callbacks out of the link.

**THE CONFIGURATION IS INCLUDED FROM THE BOARD HEADER, and that is the
one place it can be.** The tinyusb library is compiled against
MicroPython's `shared/tinyusb/tusb_config.h` — first on the library's
private include path, so a `tusb_config.h` of ours would never be found
by the one compile that matters. That file is empty for this build, but
it opens with `#include "py/mpconfig.h"`, which reaches
`mpconfigboard.h`, which includes `usb_gadget_cfg.h`, which includes the
generated `tulip_usb.h`. Three compiles read the result — the library
(which class drivers exist), the driver (which interfaces the descriptor
names), and every MicroPython source (which never sees USB at all) —
and a value that reached two of the three is a descriptor naming an
interface no driver answers for, which enumerates and then does
nothing. `micropython.cmake` puts `drivers/` and `build/gen` on the
library's include path so the two includes resolve there too.

**`USB=` IS A GENERATED HEADER, like `PANEL=`, and needed more.** A `-D`
is read at configure time and cached, so `USB=none` after a full build
would relink the previous gadget and say nothing; `build/gen/tulip_usb.h`
is a real file dependency, written only when it changes, and a word the
generator does not know is refused rather than defaulted (`USB=cdc,mid`
building a MIDI-less gadget in silence is the failure the knob exists to
prevent). A PID per COMBINATION of interfaces (`0x4300 | bits`: cdc,
midi, audio, msc, uvc from bit 0), because a host caches the driver it
bound to a VID:PID the first time it saw one: a MIDI-less build
enumerating under a full build's number gets a stale binding and an
interface that does not work. MicroPython does the same. The bits are
what was SWITCHED ON, not what was built, for the same reason one
level down: the descriptor is assembled at `c_usb.start()` from the
prefs, so the same firmware wears a different number with a different
set.

What each class is wired to, and every wire is something the machine
already had:

- **CDC is the USB-Serial-JTAG terminal again, on the other connector.**
  Received bytes go into MicroPython's `stdin_ringbuf` the way that
  driver's do — so `sys.stdin`, and with it `_Stdin`'s pump into the key
  queue, sees them with no code of its own — and ^C becomes the VM
  interrupt before the ring ever sees it, so double-^C bails to the raw
  REPL exactly as on the serial port. Transmit is a C stream object
  registered with `os.dupterm()` at boot (`c_usb.cdc()`, in tulip.py's
  boot beside the console mirror): every stdout write reaches it — the
  console's mirror, a traceback, the raw REPL. **It never blocks and
  never shorts**: nobody at the other end is the normal state of a
  gadget port and must cost a print nothing (no DTR → dropped, the FIFO
  overwritable), a host that stopped reading drops the rest of the line
  rather than stalling the REPL, and the length is reported in full
  because `mp_hal_stdout_tx_strn` takes the MINIMUM over its outputs.
  Only what FITS the 260-byte ring is taken from tinyusb's FIFO; the
  rest waits for the task's next pump, since a paste that outruns the
  ring is exactly the thing worth not losing.
- **MIDI in hands AMY WHOLE MESSAGES, never bytes.** A USB-MIDI packet
  carries its length in the Code Index Number, so each one goes to
  `amy_event_midi_message_received()` — AMY plays it, and the input hook
  fills `midi_q` for `python/midi.py`'s subscribers — rather than to
  amy's byte parser, whose running-status and sysex state is ONE GLOBAL
  the UART task is already feeding. Sysex is dropped and counted, the
  line `midi_q.h` draws. MIDI out is `amy_external_midi_output_hook`,
  CHAINED and taken after `amy_start()` for `midi_q_install()`'s reason,
  so a `midi.send()`, a MIDI oscillator or the sequencer goes up the
  cable as well as out the DIN jack; it may run on AMY's render task,
  and it is a FIFO write plus one mutexed endpoint claim.
- **Audio is one UAC2 function**, 2ch 16-bit at AMY's 44100, with a
  capture and a playback stream and the host's mute and volume on each
  (a feature unit per chain; the volume is applied as a Q15 gain on the
  audio thread, unity taking the copy-only path). **Capture** is the
  block-done hook copying `amy_out_block` — the mix on its way to the
  DAC, the block the tap and the NES already read — into tinyusb's IN
  FIFO. **Playback** is the bus post-process hook reading the OUT FIFO
  and ADDING it to bus 0 before the buses are mixed, so host audio
  arrives at the machine's master volume with no app in the way (the
  ext-input buffer was the other candidate and the NES holds it).
  Both run on AMY's thread and do arithmetic and a copy, nothing else.

**THE CAPTURE WAS CRACKLY UNDER ANY LOAD, AND IT WAS THREE THINGS
(2026-09-15, reported from parallax and from a finger scrolling the
REPL; BENCH.md has the numbers).** Measured by recording the capture on
the Mac while the board played a 750 Hz sine and sizing every glitch by
zero-crossing interval, beside counters the driver did not have:

- **tinyusb makes the IN FIFO OVERWRITABLE, so a full FIFO lied.** A
  write that found no room discarded the OLDEST lap, shoved the read
  index under a reader mid-packet, and returned n -- so the host lost
  a whole FIFO of audio while `cap_dropped` read 0. The hook writes
  only what FITS now (whole frames) and counts the rest. The FIFO went
  8 KB that day (~23 ms of slip room instead of 2 KB's ~6) and is 4 KB
  since 2026-09-22 (~12 ms): the pump's priority was the real cause,
  and half the FIFO is the standing latency a piano key is heard
  through -- measured against the analog jack on one clock, USB
  trailed analog by 17 ms at 8 KB and 6 ms at 4 KB, with cap_over,
  cap_empty and cap_dropped all 0 (BENCH.md 2026-09-22).
- **THE PACKET PUMP WAS BELOW AMY'S RENDER, and that was the whole
  crackle.** Every isochronous IN packet is ARMED from the gadget task
  (tinyusb loads the next one from the tx-done callback, task level),
  once a millisecond; a load after its token is a millisecond the host
  never gets, and nothing on this side counted it. amy's render and
  fill tasks sat at ESP_TASK_PRIO_MAX - 1, the ceiling, one per core,
  so under a chord the pump waited out a block: at 16 DX7 voices the
  loads went late 4,123 times in 17 s and a third of the capture was
  dropped. Moving the task between cores changed nothing. amy.h
  takes the priorities under `#ifndef` (upstream since #1179),
  `micropython.cmake` sets both to
  23, and `tulip_usbd` runs at the ceiling: 16 voices at load 0.88 and
  parallax at 0.40 then arm every packet on time with nothing dropped.
  The pump costs ~8% of a core with both streams open, and above the
  render that now COUNTS in `render_load` (the same 16 voices read
  0.71 before and 0.88 after); amy's own ceiling is where it was.
- **THE FIRST RECORDER WAS LYING.** ffmpeg's avfoundation input drops
  and repeats whole 512-frame buffers of its own -- every one of a
  run's "glitches" sat on a 512-frame grid, and PortAudio recording the
  same tone at the same moment had none. Measure the capture with
  sounddevice; never with ffmpeg.

`c_usb.stats()` carries the counters that settled it: `cap_over`
(writes that met a full FIFO: the pump stalled), `cap_empty` (loads
that found under one packet: AMY's block came late), `cap_gaps_2ms`
(loads late enough to have cost a packet), and two high-water marks
since the last read, `cap_level_max` and `cap_gap_max_us`. A healthy
machine reads zeros with the level near half the FIFO and the gap
near 1 ms. `c_panel.tasks()` is the per-task run time that named the
render task as the thing holding core 0 -- and **`tasks`** (apps/tasks.py,
the launcher's Dev folder) is that readout as an app: every Tulip app
alive, every FreeRTOS task with its core, priority, state and share of
a core over the last half second, and a two-minute graph of the cores'
busy percent with the busiest tasks as named lines. Sampled by an app
timer, drawn into one image at sample rate, never in the frame path; on
a build with no `c_panel` the task panel says so and the graph carries
`surfer.cpu()`.

**THE HOST'S AUDIO IS ALSO THE MACHINE'S INPUT, on a board with no ADC.**
Playback used to reach the mix and nothing else: added to bus 0 after
its effects, where no oscillator could read it and no effect could
touch it. Now the hook ALSO writes each host block, at the host's
volume, into amy's own input block -- the buffer the I2S read fills on
a board with an ADC, the one `AUDIO_IN0`/`AUDIO_IN1` render from -- so
an app that wants the computer's audio as a signal takes it the way it
would take the ADC's, and the two sources are one API. Only where
`features.audio_in` is off: with an ADC the I2S read owns that block
and USB stays a monitor. The direct add is behind a flag,
`c_usb.audio_monitor(on)` -> (monitor, usb_input), and **OFF AT BOOT
(2026-09-17)**: a fresh machine passes no input to its output, from
USB or from an ADC -- amy's own input block reaches the mix only
through an `AUDIO_IN0/1` oscillator (the I2S read fills it and nothing
else touches it), and the host's playback is on exactly that footing,
so an app that wants the computer heard makes an oscillator of it, the
way rack does, and a computer that wants to be heard with no app up
is `c_usb.audio_monitor(True)` at the prompt. An app that has taken
the input turns the monitor off while it is up and puts back what it
found as it leaves, or its own dry path carries the signal twice. `rack` is that app: the input
through a resonant LPF24 and amy's bus distortion, reverb, chorus,
echo and EQ, each a pedal of knobs (a switch where a stage is on or
off), and a dry/wet slider that is the two Groups' bus volumes in an
equal-power crossfade -- dry alone, the pedalboard's output alone, or
both. Measured on the bench with the Mac playing a 1 kHz sine over
USB: the direct path and the wet path at 100% read the same level, a
200 Hz cutoff took it to a seventh, 8x drive into the clipper to 3.5x,
and backgrounding the app handed the direct path back.

**UNITY IN IS UNITY OUT, AND THE TEN IS AMY'S.** Every bus is scaled by
`0.1 x volume` on the way to int16 (amy.c, `volume_scale`; `MAX_VOLUME`
is 11), which is 20 dB of headroom for oscillators that sum and is
right for a synth -- and it meant a computer's audio at full scale
could never leave above 0.1 x master. Spotify's -10 dB peaks landed
near -27 dBFS and were reported as "incredibly quiet, I have to turn
the drive up to hear it". Both external-audio paths compensate exactly
that ten now: the gadget's direct add is x10, and rack's AUDIO_IN oscs
carry `amp=10` over `vel=1`, and the two paths measure the same. **WHAT
UNITY MEANS ON THE P4 IS HALF OF INT16**: amy's ESP output stage drops a
bit after its soft clipper (`uintval >>= 1` under ESP_PLATFORM in
amy.c's render, "to stop hard wrapping on esp"), so nothing this
machine plays -- a Juno, the input, the USB capture the Mac records --
ever leaves above 16383, and the clipper's knee sits at 0.45 of full
scale. A 0.3 sine in reads 0.149 on the tap and 4896 on the Mac's
recording of the capture, both paths, Spotify PAUSED (2026-09-17).
The 0.3-in-0.3-out this file claimed on 09-16 had Spotify playing under
the sine; the recording made that evening with it paused already said
0.149. x10 is still the right number: a full-scale input lands exactly
at the device's ceiling, and Spotify at -1.5 dBFS lands just under the
knee. The master still scales both, so a master above 1 pushes loud
material into the clipper -- the knob's own meaning. `c_usb.stats()['play_peak']` is
the loudest int16 the host sent since the last read, so "what arrives"
is a number rather than a guess. And **amy's bitcrusher is NOT
transparent at 24 bits, rate 1**: enabled there it took the same sine
to 0.054, fifteen dB down, which is what made rack's whole wet path
read a fifth of unity until the crusher was sent as 0 (amy's disable)
unless a knob asks for it. The filter wide open, EQ at 0 dB and the
three time effects at level 0 all pass within measurement noise.

**TWO CLOCKS AND NO RESAMPLER, and the FIFOs are the slip.** The host's
clock and the I2S clock drift, and both directions absorb it with a
FIFO level instead of arithmetic. Capture: tinyusb's flow control sends
44, 45 or 46 frames a packet to hold its IN FIFO at half (it needs four
packets of room, hence 2048 bytes — ~6 ms of standing latency).
Playback: the FEEDBACK endpoint tells the host how fast to send, from
the OUT FIFO's level against half its depth (`AUDIO_FEEDBACK_METHOD_
FIFO_COUNT`) — which is why the audio thread reads that FIFO directly,
at AMY's rate, rather than the USB task draining it: drained on
arrival, the level would read empty for ever and the host would be
told "faster" for ever. 16384 bytes, ~46 ms of standing latency: it
was 4096, ~12 ms, and 2026-09-16's "Spotify is crackly when the tulip
starts" sent it up -- a late render block under boot's PSRAM traffic
leaves the host's next packet nowhere to go, and tinyusb drops it with
no counter anywhere. `play_over` in `c_usb.stats()` counts the reads
that found the FIFO within a packet of full, that drop's shadow.
Measured across a hard reset with Spotify playing at -1.5 dBFS: zero
full FIFOs, 30 underruns at the stream's start (43 ms, the host filling
a FIFO that just appeared) and one more in forty seconds, three late
capture packets. **WHAT IS STILL HEARD FOR ~1.5 s AFTER A RESET IS THE
MAC'S**: a reset re-enumerates the sound card, and Loopback and
CoreAudio re-attach to a device that just reappeared; nothing on the
board runs for that long. **Packets are ONE MILLISECOND on a High-Speed
port** (bInterval 4, 2^3 microframes): the HS norm is a packet every
125 us microframe, which for stereo 44.1k is 8000 tiny transfers a
second per direction, each an interrupt in slave mode; tinyusb sizes
its packets from the interval it reads back off the descriptor, so a
Full-Speed cadence costs an eighth of the interrupts and nothing here
assumes which. The `_Static_assert` on the descriptor's length is the
check that the hand-assembled function and the length promised to the
library agree — the library declares the length up front and there is
no other place they meet.

**The FIFO clears BEFORE the flag goes up.** The audio thread only
touches a FIFO while its stream's flag is set, so a stream opening
(alt 1) clears the FIFO and then raises the flag, which keeps the two
threads off the same indices and stops a stream starting with the
stale tail of the last one. Capture muted sends silence rather than
nothing: an isochronous IN with no data is a dropout at the host, not
quiet.

**One task, on core 0, and its RANK FOLLOWS THE AUDIO STREAMS**
(`gadget_rank()`, 2026-12-26): at the ceiling, above AMY's render, while
a USB capture or playback stream is open (a packet a millisecond, or the
host loses it), and at ESP_TASK_PRIO_MAX - 5, under the render, when
neither is. A camera frame is a packet every 125 us for as long as it
takes to send, and above the render that was crackle on the analog
output. Both at once is the ceiling, and has not been measured. It
runs `tud_task_ext(10 ms)` and then the one thing an
event does not cover, the CDC bytes left behind when the stdin ring was
full. `CFG_TUSB_OS` is FreeRTOS, so the task blocks on the stack's queue
instead of spinning and the class drivers' endpoint claims take a
mutex, which is what makes `tud_cdc_write()` from the MicroPython task
and `tud_midi_stream_write()` from AMY's legal. Slave mode (no DMA),
the port's own proven arrangement on this silicon; DMA with cache
maintenance is the lever if the interrupt load ever shows.

`c_usb.classes()` says what was built, `c_usb.status()` whether a host
is there and at what speed, whether a terminal has the port open, and
which audio streams the host holds open; `c_usb.stats()` is the
counters, and what is worth reading there is what was DROPPED —
`cap_dropped` (a host not taking capture fast enough), `play_underruns`
(AMY blocks that found no host audio waiting), `midi_in_sysex_dropped`.
Every field exists on every build, False or absent-class where the
class is not, so a caller need not know what was compiled.

**MSC IS ONE WRITER, AND THE WRITER IS THE COMPUTER**, over ONE LUN:
the SD card. A FAT with two filesystems writing it — the computer's and
this machine's — is corrupt by the second allocation, because neither
knows what the other just claimed; so the card reports "no medium" to
the host (an empty card reader, which every host understands) until
Python has given up writing it, and the host's EJECT lands as a latch
in C that `usbdisk.poll()` reads from the host tick and answers by
mounting it back read-write. `share` / `unshare` at the prompt
(`share_sd` / `unshare_sd` are the same two words by their older
names), and the Devices tab's button. **The card stays MOUNTED HERE,
READ-ONLY, while it is shared** — CircuitPython's bargain: /sd still
lists, imports and reads, a Tulip-side save onto it fails with EROFS
(the prompt says why under the traceback), and the computer is the only
thing allocating. **And what the computer writes shows up without an
eject**: FatFS caches the FAT and directory sectors it last read, so C
counts the blocks the host writes (`msc_state()`'s fifth element) and
once that count has been still for `QUIET_MS` (500) after moving,
`poll()` remounts /sd read-only, keeping the cwd — measured on the
flash when it was a disk: a file saved from the Mac is in `ls` two
seconds later. A read that lands INSIDE a burst can see a half-written
file (data clusters, then the FAT, then the directory entry), which is
the price of not waiting for the eject; the refresh after the burst is
a consistent view. The card's driver belongs to the gadget's side while it is shared (a card cannot be open
to two drivers at once, and MicroPython's SDCard was torn down to make
room), so `/sd` is mounted here over `c_usb.sd_bdev()`: a read-only
block device whose `readblocks` reads through the GADGET's copy of the
card, under a mutex the USB task's own read10/write10 take too, via a
DMA-capable bounce buffer since a Python buffer may sit anywhere.
Measured: an 11 MB file copied from the Mac was listed, stat'd at its
full size and read back whole on the Tulip before the eject; the eject
brought the ordinary read-write mount back with the file intact.
**THE CARD'S TEARDOWN TAKES THE SAME MUTEX ITS READS DO**, and the
first cut did not: `unshare_sd` typed while the Mac was still reading
the card (Spotlight, a Finder window) tore the slot down under a read10
in flight on the USB task, and the controller the slot shares with the
radio's SDIO took the hosted link with it — a silent `SW_CPU_RESET`,
the `sdmmc_host_deinit()` story's shape again. The medium is marked
absent first, then the slot comes down under the lock, and the
callbacks re-check the medium under it; three rounds of unshare with
the Mac holding the card survived. **AND A DEVICE-SIDE UNSHARE IS A
YANK, AS FAR AS THE MAC IS CONCERNED.** tinyusb answers every command
for an absent medium with NOT READY / MEDIUM NOT PRESENT, which is
what a card reader says when the card is pulled — and macOS does not
drop the volume on that: it keeps the mount and PARKS the I/O. A `cat`
of a file on the unshared card hung for minutes and then completed
the moment the card was shared again, and a write to the unshared
flash landed on it the same way; both volumes stayed in `/Volumes`
throughout (`diskutil unmountDisk force` cleared one). So the eject on
the computer is the clean way back and the prompt says so; `unshare`
is for the cable that is gone or the computer that will not let go.
Re-enumerating the gadget on unshare would make the Mac fail the I/O
at once, at the cost of the CDC port, the sound card and the MIDI
ports blipping for a second — not done, and the trade to weigh if
this comes back as a complaint.
**THE CDC CONSOLE CAN GO SILENT FOR THE SESSION, AND THE REGISTERS SAY
WHY.** Twice on 2026-09-17: DTR seen, receive working, every print
refused, `cdc_tx` frozen, the machine fine over JTAG. Read off the
DWC2 core over JTAG while it was wedged (`machine.mem32` at
0x50000000, the HS core; the CDC IN endpoint is EP2 at +0x940): a
298-byte transfer ENABLED, the endpoint's TX FIFO EMPTY, and
DIEPEMPMSK 0 -- the transfer armed and the TX-FIFO-empty interrupt
that fills it in slave mode masked off, so the host is NAKed for ever.
dcd_dwc2.c sets that mask with a plain `|=` when it schedules and the
ISR clears it with `&=` when a transfer's bytes are written, neither
under a critical section: safe on one core, and NOT across two -- the
ISR is on core 0 with the gadget task, and the MicroPython task on
core 1 was flushing from `cdc_write` on every print. So nothing off
the gadget task touches the DWC2 core any more: `cdc_write` fills the
FIFO and `cdc_tx_watch` flushes it every pass (at most 10 ms late),
and MIDI out from amy's hook -- which runs on the render task, either
core -- goes through a ring `midi_out_pump` drains. That did not end it -- the
bit still goes missing with every flush on the gadget task's own
core, so the mechanism is not only the cross-core one -- and the
watchdog is the net: a leaked claim (tinyusb's `write_flush` asserts
its transfer with no release on the failing path) is released after
200 ms of an idle, unflushable endpoint, and the wedge itself is
matched by its REGISTER SIGNATURE, which no healthy transfer ever
shows -- the endpoint enabled, bytes of the transfer still to be
written (DIEPTSIZ's XferSize counts down as the ISR writes them), and
its DIEPEMPMSK bit clear -- and repaired by putting the bit back, so
the ISR writes the packet and the transfer completes with nothing
lost. The signature matters: a first cut disabled and re-armed any
busy endpoint with no progress for a second, and that fired nine
times in six minutes on a host that had merely stopped reading (a
torture script asleep), dropping a packet each time. `c_usb.stats()`
carries `cdc_tx_refused` (bytes a print offered that the 2 KB FIFO
could not take, which a flood produces by design), `cdc_tx_unwedged`
and `cdc_tx_remasked`. Measured: five minutes of long lines and 6 KB
prints with the capture stream recording and the host reading
continuously -- 10 MB out, two wedges, both remasked, the port
answering at the end. A re-enumeration (`c_usb.start(...)`, or a
flash) also clears it, by resetting endpoint state. And a flood of
typed input is NOT a wedge: the stdin pump meters 24 characters a
frame, so a script that types 60 long lines has given the board a
minute of typing to get through, echoed by the mirror as it goes.

**A shared disk is a computer in the task bar's
tray**, left of the wifi glyph: an emoji label in its own hit group,
whose tap opens settings on the Devices tab; the tray is measured and
it changes the width, so the strip rebuilds on the state's edge, from
the frame tick and never from `refresh_clock()`, which a widget
callback can reach. Espressif's own MSC
examples make the same bargain; the pyboard's manual carries the
warning label for the other choice. The card is brought up ON THE GADGET'S SIDE
with the sdmmc driver while it is shared, because the card struct
MicroPython's `machine.SDCard` holds is private to its object and
nothing on the USB task may call into the VM to ask; Python deinits
its own, C inits its own, and back again.

**THE FLASH DRAWER IS LITTLEFS AND IS NOT A DISK — it was, for a
fortnight, and a crash wiped it twice in an hour.** Sharing the drawer
meant formatting it FAT, and FAT on raw flash (no wear-levelling layer
under it, MicroPython's Partition is a bare block device) rewrites its
directory and allocation sectors IN PLACE: a 4 KiB write is an erase
then a program, and a reset between the two leaves the sector 0xFF. On
2026-09-22 a World download tripped esp_hosted's SDIO reset (see
TULIP WORLD) twice, each time mid-write to `/.wdl.part` in the drawer's
root, and each time the board came back with 128 unreadable root
entries where `tulip_settings.py` and every app had been. LittleFS —
what MicroPython's own `inisetup.py` formats a blank `vfs` partition as
— commits copy-on-write through a two-block metadata pair and mounts at
its last committed state after any crash; at worst the file being
written loses its last change. It also levels wear. No computer mounts
it, so the flash stays the machine's and the CARD is the disk: bigger,
carried between machines, and its own controller handles power loss
sector by sector (a crash mid-write there costs a lost cluster `fsck`
repairs, never a vanished directory). The same stall that made the
crash is still there for any big flash write — an erase parks the other
core in `ipc0` — so nothing streams network data into the flash either.

What the FAT fortnight left behind, all of it gone now: `main.py`
called `usbdisk.fat_by_default()` to reformat a fresh drawer, `share`
had a flash LUN, and `usbdisk.convert()` went LittleFS -> FAT. The
gadget offers ONE LUN (`c_usb.msc(on)`, `msc_state()` one row),
`share("flash")` refuses with the reason, and `convert()` goes the
other way — FAT -> LittleFS, every file carried through RAM (32 MB of
PSRAM against 5 MiB), a person's call and never the boot's, since a
power cut mid-way is somebody's songs. `main.py` prints one serial line
on a drawer still FAT naming it. The partition LABEL stays `vfs` for
the reason it always did: `ffat` would open with 512-byte blocks and
brick an existing 4 KiB-block drawer into MicroPython's "filesystem
corrupted" loop.

**`sdmmc_host_deinit()` RESTARTS THE CHIP, SILENTLY, AND THE REASON IS
THE RADIO.** Found bisecting the SD share path a call at a time over
the gadget's own CDC port: a no-card `share("sd")` came back as a
`SW_CPU_RESET` with no panic and nothing printed, core 0 sitting in
`esp_restart_noos`. The P4's one SDMMC controller has two slots and
the OTHER one is the ESP32-C6, over SDIO (esp_hosted, slot 1 in
`sdkconfig.wifi`): `sdmmc_host_init()` answers "already initialized,
skipping" because the radio has it up, and `sdmmc_host_deinit()` takes
the WHOLE controller down, the hosted transport loses its link, and it
restarts the chip. `sdmmc_host_deinit_slot(0)` drops the card's slot
and leaves the host to the slot still using it — which is what
MicroPython's `machine.SDCard` does too (`SDMMC_HOST_FLAG_DEINIT_ARG`),
and why its no-card path survives where the first cut of this did not.


**THE CAMERA: A WINDOW OF THE SCREEN AS A UVC WEBCAM, MJPEG OUT OF THE
P4'S OWN JPEG ENCODER.** `tulip.usb_display(x, y, w=320, h=240,
quality=75, fps=60)` and a rectangle of this screen is `Tulip 2
Screen` in QuickTime, Zoom, OBS; the app draws into that rectangle with
the ordinary surfer calls and nothing around it goes out. It began as
whole-screen mirroring behind a preference, and that is GONE: a
computer that wants the whole Tulip can run Tulip, and 1024x600 cost
half of every frame at 30 fps. **A WINDOW IS THE INSTRUMENT** — a
video-effect app keeps its controls on the panel and sends the picture
— and it is where the cost goes away: the encoder's time and the wire's
bytes both scale with pixels, so 320x240 is an eighth of the screen:
measured on the P4X, 2026-09-11, **1.7-2.4 ms an encode**, 6 KB a frame
of lifetv's cells and 22-27 KB when the window is over REPL text, no
failures over thousands of frames. The window goes through a STAGING COPY (the
encoder wants contiguous width-by-height RGB565 and a cut-out has the
screen's stride; 150 KB a frame, a fraction of a millisecond, and it
freezes the window at one instant). Its SIZE is in the descriptor the
computer enumerated, so `usb_display` re-enumerates — a second — and a
second call replaces the first, one camera; its POSITION is not, so
`c_usb.video_window(x, y)` moves it live. The size rounds down to the
JPEG engine's 16x8 blocks and `config()` says what was used. The window
belongs to the app on screen when it asked and goes when that app
quits (`_usb_display_poll` in the host tick), so nothing has to
remember to turn it off. `apps/lifetv.py` is the demo: Life in colour
in a 320x240 box, the controls beside it never on camera.

**`hdmi=True` IS FOR A UVC-TO-HDMI CONVERTER, AND IT TURNS MIDI OFF.**
Measured 2027-01-01 on the Elecrow with one converter, a 1 kHz tone
recorded off an HDMI capture dongle, every set started three times:
audio and the camera with any mix of serial and disk play at exactly the
Tulip's level (12 of 12), and any set with MIDI never has its audio
stream opened (6 of 6 silent). Why is unknown; MIDI carries an
AudioControl interface of its own, AHEAD of the sound card's, which is
the first thing to try moving. `_usb_classes()` applies the mode, and
settings' save asks it rather than the prefs. Full screen of text is 15
fps at quality 75 and 27 at 40; `screenshare` has the mode as a toggle.

**AND THE CAPTURE STREAM USED TO BE SILENT ABOUT HALF THE TIME BEHIND
IT, WHICH WAS OURS.** One start each had "shown" that serial and the
disk broke it too. The DWC2 sends an isochronous packet only in a
microframe of the parity its endpoint is set to, tinyusb sets that only
for bInterval 1, and ours is 4: a host polling in the odd ones got
nothing, for the whole stream, with `cap_over` climbing at the rate of
`cap_blocks`. `cap_watch()` in usb_gadget.c moves a packet stuck for
4 ms to the other parity (`cap_reframed` counts). The playback and
feedback endpoints have the same interval and no such net.

What the encoder and the wire are, and why each part is the way it is:

- **MJPEG, because the P4 has a hardware JPEG encoder and the wire
  has not got room for raw.** 1024x600 at 16 bpp is 1.2 MB a frame;
  the HS bulk ceiling is ~40 MB/s and an isochronous alt-1 at 512
  bytes a microframe is 4 MB/s. A frame through `esp_driver_jpeg`
  lands around **53 KB at quality 75** and costs **7.6 ms** of the
  encoder's time, the RGB565 compose buffer straight in and 4:2:2 out.
  So a full-screen frame was a fixed ~8 ms of the MicroPython task
  per frame sent — **45% of a 60 fps frame at 30 camera fps, 23% at
  15, 11% at 7.5**, a game that was at 60 running at ~45 with the
  camera on — which is the measurement that made the window the
  design rather than the whole screen.
- **THE SHUTTER IS THE HOST TICK, after `surfer.tick()`.** The first
  cut grabbed from the USB task, whenever the driver asked for a
  frame, and that was TEARS AND BLACK BANDS: the compose buffer is
  mid-write for most of a frame, and the PPA's output sits in memory
  the CPU's cache has not seen. `tulip.py` calls `c_usb.video_tick()`
  right after the compose, when the buffer is whole and quiescent,
  and the encoder reads it there. What that costs is the shutter
  being tied to the panel's 60 Hz, which is fine — nobody wants a
  camera faster than the screen.
- **PACED, not polled.** The wire is faster than the tick, so the
  driver would take a frame every tick and the encoder would run 60
  times a second whatever the host asked for; `video_tick` sends only
  when the negotiated interval (or the fps setting, whichever is
  slower) has elapsed, and only when the previous frame has left
  (`in_flight`). The host's `dwFrameInterval` from the UVC commit is
  what "negotiated" means, so a host that asks for 10 fps gets 10.
  **THE NEXT FRAME IS OWED AT `due + gap`, NOT `now + gap`.** The
  shutter is the 60 Hz tick, so "33.3 ms since the last frame" is only
  ever true on the THIRD tick (49.5 ms): a host asking 30 fps got 20,
  measured, and at 6 KB frames and 27 KB frames alike -- so it was
  never the wire. Accumulating the due time makes the gaps alternate
  two and three ticks and the average the rate asked for; a stall
  longer than a gap re-anchors rather than banking a burst.
  **AND THE DESCRIPTOR'S INTERVAL RANGE FOLLOWS THE REQUESTED FPS.** It
  was fixed at 30, so a host could pick from 15 to 30 whatever
  `usb_display(fps=60)` said; the fastest interval offered (and the
  default, which is what macOS asks for) is now the requested rate,
  down to 5 fps in steps of it. `c_usb.config()["host_fps"]` says what
  the computer chose, so this is readable next time rather than
  inferred from a frame count.
- **AN ISOCHRONOUS ENDPOINT, AND NOT BULK, FOR A DWC2 REASON.** UVC
  over bulk is the tidier wire (one 53 KB transfer, no per-microframe
  headers) and it worked — once. The DWC2 port in tinyusb 0.18 has
  **no `dcd_edpt_close`**: an endpoint's FIFO and IN slot are never
  freed, so macOS's SET_INTERFACE back to alt 0 and then to alt 1
  re-opened the bulk endpoint on a second FIFO allocation and tripped
  `dfifo_alloc`'s assert. ISO endpoints are the exception the port
  makes (`TUP_DCD_EDPT_ISO_ALLOC`): allocated once, activated per alt,
  so a stream can open and close all day. It also decided the packet:
  512 bytes a microframe, a 12-byte payload header and the rest
  picture, which is why `CFG_TUD_VIDEO_STREAMING_EP_BUFSIZE` is 512.
- **EIGHT IN SLOTS AND EVERY ONE IS SPOKEN FOR.** The DWC2 core has
  8 IN endpoints: EP0, CDC's notification and data, MIDI, audio
  capture and feedback, MSC, video — all of them. The DISC macro in
  tinyusb's video descriptor emits raw varargs and was the first
  descriptor-length mismatch; a CONTINUOUS frame descriptor fits.
  Re-enumeration (`tud_disconnect` / `tud_connect`) is what resets the
  slots, which is what makes a runtime interface set possible at all
  without an `edpt_close`.
- **AND THE STACK'S LOG IS A RING PYTHON CAN READ, ERRORS ONLY.** It
  shipped at `CFG_TUSB_DEBUG 2`, about five `vsnprintf`s a packet, and
  with the task's rank above that cost 16% of the audio while the screen
  was shared (BENCH.md, 2026-12-26). `TULIP_USB_LOG` in
  usb_gadget_cfg.h is the level; 2 is for a bench. A UVC build
  routes tinyusb's printf into `c_usb.log()`,
  because the board's printf never reaches the console in tulip mode
  and a host's camera daemon logs nothing it will show you — this was
  the ONLY window onto the control request macOS was refusing. It is
  filtered (per-transfer chatter and the other classes' lines are
  dropped at the source — the video driver's own `VIDEO xfer
  callback`, one line per ISO packet, thousands a second, included;
  it had filled the whole ring), and it cost a 16 KB stack buffer in
  the first `c_usb.log()` that crashed the MicroPython task — static
  now.

**THE INTERFACE SET IS A PREFERENCE, AND SAVING IT RE-ENUMERATES.**
`usb_cdc`, `usb_midi`, `usb_audio_out`, `usb_audio_in`, `usb_msc` in
prefs; tulip.py calls `c_usb.start(**them)` after `prefs.load()` and the
Devices tab calls the same on save (carrying a live camera window
through unchanged). The camera is not a pref — `tulip.usb_display` is
an APP's request and dies with the app. `start()` rebuilds the configuration descriptor from
the switches (`build_desc()` emitting tinyusb's descriptor macros into
one buffer — the audio function's length is a RUNTIME value the driver
only ever assigns, `tulip_uac_desc_len`, so one or two AS streams are
both legal), drops off the bus for 200 ms and comes back with the new
PID. All switches off is a port that stays off the bus. The Mac sees
the change without a reboot: `Tulip 2 Audio` with input channels only
when `usb_audio_in` is off, the camera present only while an app has
a window up — measured 2026-09-10 through `system_profiler`. MSC is TWO
switches, at two levels: `usb_msc` ("Mount your Tulip SD card on your
computer", default on) is whether the disk interface is in the
descriptor at all, and `share` is the handover that puts the card
behind it — so with the pref off the computer never sees a drive, and
`share` refuses with the reason rather than unmounting a card nobody
can reach.

**THE HOST PORT REPORTS WHAT IS ON IT.** `drivers/usb_input.c` keeps a
registry of every device the FS host enumerated — address, VID:PID,
and a KIND classified off the interface descriptors (keyboard, mouse,
gamepad, HID, MIDI, audio, storage, serial, hub, other) — and
`c_usb.host()` reads it. A device nothing here drives (a mouse) keeps
its handle open so the DEV_GONE event arrives and the row is cleared;
the alternative was a list that only ever grew. That is the Devices
tab's second section, read-only because there is nothing to set.

**AND A USB-MIDI DEVICE ON THE HOST PORT IS DRIVEN, BOTH WAYS.** The
same driver claims the streaming interface (audio class, subclass 3 —
the third thing it looks for, after a boot keyboard and an XInput pad)
and keeps its bulk IN armed; every 4-byte USB-MIDI packet is unpacked
by its Code Index Number and handed to
`amy_event_midi_message_received()` WHOLE, the gadget's rule and for
its reason (amy's byte parser is one global the UART task already
feeds), so a keyboard on this port plays AMY and reaches every
`midi.add` subscriber through midi_q like the DIN jack does. Out is
`amy_external_midi_output_hook` CHAINED behind the gadget's — the hook
may run on AMY's render task, so it packs each message and writes it
into a per-device ring under a critical section, and the driver task
drains the ring into ONE bulk OUT transfer at a time; a full ring drops
and counts. Sysex is dropped both ways, midi_q.h's line. `c_usb.stats()`
carries `host_midi_in`, `host_midi_in_sysex_dropped`, `host_midi_out`
and `host_midi_out_dropped`. `usb_input_amy_up()` is called from
`tulip_amy_start()` after `amy_start()` and after the gadget's own
hook-up, because `amy_start()` overwrites the hook slots — midi_q's
lesson, a third time. A device that only listens (no IN endpoint) is
listed and not driven; one with no OUT endpoint plays and is not
written to.

**AND THE FIRST REAL CONTROLLER NEVER ENUMERATED, AND THE FAULT WAS
A HUB PORT.** An Arturia Minilab 3 on the CH334F hub lit up, listed
nowhere in `c_usb.host()`, and played nothing. Three guesses were
wrong before the log was read, and they are worth keeping because each
was plausible and each cost a flash: IDF's
`CONFIG_USB_HOST_CONTROL_TRANSFER_MAX_SIZE` (256 by default, and a
device whose configuration descriptor is longer is refused outright —
raised to 1024 in `sdkconfig.surfer` ahead of need, since a
class-compliant MIDI descriptor can exceed it, but it was not this);
the reset recovery delays (30 ms; a slow MCU could miss them — not
this either); and power (a bus-powered hub feeding a lit-up
controller — not this). What settled it was READING THE ENUMERATOR
rather than guessing at it: the usb component compiled with
`LOG_LOCAL_LEVEL` at DEBUG and its tags raised at runtime, teed into
the gadget's `c_usb.log()` ring so the first three seconds of a boot
— which are gone before the Mac has re-opened the serial port — are
readable afterwards (`TULIP_USB_HOST_DEBUG` in `usb_input.c` is that
knob, off by default). The ring said: hub port 4 reported a
Full-Speed device, reset it, the enumerator sent the first 8-byte
GET_DESCRIPTOR, and the transfer came back status 1 — a transaction
error, no valid answer, three tries — then `Port disabled, reset
attempts=1` (an INVISIBLE Kconfig option, so it cannot be raised from
sdkconfig). Swapping the Minilab onto the keyboard's port enumerated it
at once as `('midi', 0x1c75, 0x020b, 3)`, and the keyboard on port 4
vanished the same way. The cause, found with a magnifier once the port
was named: **a solder bridge from D- to GND on that port of the CH334F
dev board** (the hub's port 4 in the log, printed 3 on the board).
Power reached the device, its data pair could never carry a packet,
and every host stack's first request timed out. **"Plugged in,
powered, never listed, `USBH: Dev 0 EP 0 Error` at the plug" is a port
or its wiring, not a class the driver lacks** — a device that
enumerates is in the registry whether or not it is driven.

**Measured on the P4X, 2026-09-11**, Minilab 3 on the host port over
the hub: 48 messages in from its keys in ten seconds, `c_amy.levels()`
rising on every one; a note-on and note-off sent from the prompt with
`midi.send` queued to it as two packets, none dropped.

**AND THE I2C BUSES SAY WHO ANSWERED.** `c_amy.i2c_scan()` probes the
shell bus (controller 0, SDA 32 / SCL 33) and `c_panel.touch()` says
which address the touch controller came up at on the panel's own bus
(controller 1). The tab labels what it knows — PCM9211 at 0x40, ADS1015
at 0x48, GP8413 at 0x58, a Qw/ST Pad at 0x21/23/25/27, GT911 at 0x5d
or GT9271 at 0x14 — and says "unknown" for the rest. A shell bus with
nothing on it reads as every address answering (a floating bus with
no pull-ups) and the tab says that rather than listing 112 chips.

**MEASURED ON THE P4X (2026-09-09), the first four classes**, against a
Mac: enumerates at high speed as one composite (VID 0x303A, PID 0x420f,
seven interfaces plus MSC's), `Tulip 2 Audio` in the Sound list with 2
in and 2 out at 44100. CDC: the Mac's second `usbmodem` port is the
console mirror both ways from boot — and it was NOT, for one flash,
because `os` is imported inside functions in tulip.py and the boot-time
`os.dupterm` raised NameError into its own net; the symptom was
`cdc_rx` climbing with `cdc_tx` at 0. MIDI in: notes from the Mac play.
Capture: the peak recorded on the Mac equals `c_amy.levels()` on the
board to four digits — bit-exact, no gain in the path — and a quiet
recording is a quiet machine, not a USB volume (the host's slider IS
a volume request on the capture feature unit; `c_usb.stats()` reports
`cap_vol`). Playback: a 3 s sine at 44100 consumed as 1047 blocks,
3.04 s to the block, with underruns only at the stream's start and
tail. Both LUNs report no medium until shared. MSC (the FLASH LUN,
since removed — see above), on 2026-09-10 after the bench drawer was
converted (59 files, 431 KB, carried through
RAM): the Mac mounts the flash as `TULIP`, FAT12, writable, 4 KiB
device blocks; a file written from the Mac was on the Tulip after the
eject, with the drawer mounted back by the tick and the prompt saying
`flash is back`. The volume's name is written into the boot sector's
BPB field by `usbdisk._set_label`, because this build's `VfsFat` has
no `label` (MICROPY_FATFS_USE_LABEL is off) and mkfs leaves NO NAME.
macOS leaves `._hello.txt` and `.fseventsd` behind, which is the
AppleDouble litter `ui.hidden_name` already exists for. **Two things bit
before any of that ran**: the default `PANEL=wide` where the bench is
`normal` (display init failed; the gadget never started), and the
`os` import above. The camera, 2026-09-10: QuickTime shows the screen
with no tears once the grab moved to the tick; parallax's own counter
reads ~45 fps with the camera streaming at 30 and 60 with it off.

## A Bluetooth keyboard

`python/bt.py` drives a Bluetooth LE keyboard into surfer's key queue —
`bt.pair()` at the prompt, or the Devices tab's **Bluetooth** section
(a checkbox that is a pref applied live, `pair...`, `forget`, and a
status line). OFF by default (`bt_enabled`). It remembers ONE keyboard
and reconnects to it on its own whenever it advertises, so a keyboard
put to sleep and woken comes back without a word. Brought up on an
8BitDo Retro Mechanical Keyboard on the bench P4X, 2026-09-12: paired
from the glass, typed `settings` at the prompt and opened the app.

**THE RADIO IS THE C6, OVER THE SAME SDIO LINK WIFI USES, AND IT IS
BLE ONLY.** NimBLE runs on the P4 over ESP-Hosted's VHCI
(`sdkconfig.wifi` has the five lines and why each is there);
MicroPython's `bluetooth` module sits on it, and bt.py is a state
machine polled from tulip.py's tick beside `wifi.poll()`. No Classic
Bluetooth exists on any ESP but the original ESP32, so an Apple Magic
Keyboard or a Keychron K series NEVER appears — both measured, and
the "Bluetooth 5.1" on the Keychron's box is Classic 5.1. The check
before buying a keyboard for this is a BLE scanner app on a phone.
Measured cost: +122 KB of app image, ~39 KB of internal RAM while the
host is up, NimBLE's pools in PSRAM. **THE HEADROOM IS 562 KB NOW, AND IT IS SURFER'S DOING, NOT A STALE
BUILD** (2026-09-17). surfer 391f8d23 stopped shipping the knob and
selector filmstrips as flash .rodata -- 565 KB of them, baked on the
board at first use into the PSRAM they were being copied to anyway --
and the first tulip2 build after it came out 0x676b00 against
0x6fff90. This file said for an afternoon that the drop was stale
objects in an incremental build; that was wrong, and the record is
here so nobody goes looking for a phantom. The "partition nearly full"
numbers from 09-12 to 09-16 were real.

**IT IS PYTHON FIRST, AND ON PURPOSE.** The write-up in
`docs/bluetooth_exploration.md` recommends a C driver on IDF's HID
host for the long run (mice, MIDI, no VM on the input path) and it
still does; but everything a KEYBOARD needs was proven from Python in
an afternoon, a keyboard sends a few reports a second, and the C
driver replaces this behind the same settings switch when it comes.
The decode is `drivers/usb_input.c`'s tables and rules in Python — the
same usage-to-key map, ctrl+letter as its control character, ^C as the
VM's interrupt (`micropython.schedule` of a raiser, so it reaches a
runaway loop between bytecodes the way the USB driver's does), ctrl or
alt+Tab as `0x1e`, the same 350/55 ms repeat — because a chord that
works over USB and not over Bluetooth is the exact shape of the bug
the USB driver already carries a note about.

Four things the keyboard taught, each of which cost a flash:

- **BOOT PROTOCOL IS A PROMISE SOME KEYBOARDS DO NOT KEEP.** The
  8BitDo offers Protocol Mode and a Boot Keyboard Input report,
  accepts the switch to boot, reads back 0 — and then sends nothing on
  the boot report. In report mode it types. So the module asks for
  REPORT mode and subscribes to every input report (boot included, in
  case a keyboard ever uses it).
- **MicroPython's `gattc_read` IS ONE ATT READ**, cut at MTU−1, and
  this keyboard answers the MTU exchange with the minimum 23 — so its
  Report Map arrives as 22 bytes for ever: the header, and never an
  Input item. The parser is still there for keyboards that allow a
  bigger MTU; when it finds nothing, reports are decoded BY SHAPE — an
  8-byte report is the boot layout, a longer one is a modifier byte and
  a bitmap with bit n meaning usage n (QMK's own NKRO layout, and the
  22 bytes we do get say report 1 opens with the eight modifier bits).
  Verified against a capture of random mashing, which decodes to
  `g h f r j 6 k e u n 7 3 4 2` — the middle of a keyboard.
- **A KEYBOARD CHANGES ITS AIR ADDRESS**, this one on every pairing.
  The bond is stored under the peer's IDENTITY address, taken from the
  key NimBLE hands Python for the peer's security entry (a
  `ble_addr_t`: type byte, then six LSB-first bytes), and the
  reconnect watch is a low-duty passive scan (30 ms in every 640) for
  that address. Bonds live in appdata (`data/bt.py`), because
  MicroPython's module keeps none itself; the first probe lost its
  keys to a file never closed before a hard reset.
- **THE INSTRUCTION GOES ON THE GLASS.** `pair()` puts up `ui.alert`
  ("hold the keyboard's pair button..."), replaced by "connected —
  type away" when the link is ready: pairing is done with a keyboard
  in one hand, looking at the panel, and a sentence in a terminal
  somewhere else is a sentence nobody sees. Brian's rule, stated
  mid-session, and the right one.

Two more from the Mac, for whoever does BLE MIDI next: macOS requires
an AUTHENTICATED link (numeric comparison) for its MIDI characteristic
where a keyboard is content with Just Works; and **MicroPython 1.28
drops `_IRQ_PASSKEY_ACTION` on every connection the board INITIATES**
(the case is only in the callback for the opposite role), so no
authenticated pairing as central can complete — three bench runs
timed out at NimBLE's 30 s before a debug build showed `unknown type
11`. `docs/mpy-1.28-passkey-central.patch` is the fifteen-line fix and
belongs upstream; the keyboard path never needs it.

Known edges, all deliberate for a first cut: one keyboard at a time;
no held-key set into surfer (a game's `pad_pump_keys` sees a USB
keyboard's arrows and not this one's); the passkey-display flow is
unexercised for want of a keyboard that demands it; and `make lint`
is the only test — there is no BLE on the desktop, and the bench
probes in `tools/ble_probe_*.py` are how it was driven.


### ...and a Bluetooth LE mouse, beside it

**`bt.py` remembers ONE KEYBOARD AND ONE MOUSE now**, each a `Peer`
with its own connection, GATT setup ladder and decode, sharing one
scan and one key store. NimBLE here allows four connections. Brought
up on the Microsoft Bluetooth Mouse (RJN-00001), 2026-10-06: BLE only
(retailers say so, and its Windows 10 requirement is the tell), Just
Works pairing, appearance 0x03C2, a random static address that CHANGES
PER PAIRING (c8 then c9 in its fourth byte across two pairings an hour
apart, the 8BitDo's habit), so the identity address from the keys is
what is stored, per peer.

- **ONLY ONE PEER CONNECTS OR SETS UP AT A TIME** (`_st["busy"]`):
  NimBLE takes one pending `gap_connect`, and the keys a pairing writes
  (`_IRQ_SET_SECRET`, which names no connection) are attributed to the
  peer that is pairing. GET_SECRET answers from the shared store.
- **WHAT A PEER IS comes from its Report Map** (Generic Desktop usage 6
  keyboard, 2 mouse), the advertisement's appearance standing in until
  the map is read; the map outranks it. A new device of a kind already
  remembered replaces that one.
- **THE POINTER IS THE USB MOUSE'S, IN C.** `c_panel.mouse_feed(dx, dy,
  buttons, wheel)` moves the same `K.mx/my` the USB driver does and
  `c_panel.mouse_present(on)` counts this mouse in, so `c_panel.mouse()`,
  the arrow, a click as a touch, the right button as a second finger
  and the wheel needed nothing new above drivers/usb_input.c.
- **THE MOUSE ALSO ALLOWS ONLY MTU 23**, so its Report Map comes back
  cut at 22 bytes: enough to say mouse, and that its pointer is report
  id 1 opening with the Button page, and not the field widths. So the
  pointer is decoded BY SHAPE (`_decode_mouse`): its reports are 9
  bytes: buttons (1 / 2 / 4 for left / right / middle), then X, Y,
  the wheel and AC pan, each a signed 16-bit value (a wheel notch is
  `ffff` or `0100`).
  Read off live movement over the serial mirror (`bt.log("mouse")`
  keeps the last raw reports; `bt.LOG_N` widens it), which is the
  check for the next mouse with a different layout.
- **THE POINTER LAGGED, AND IT WAS TWO THINGS** (measured 2026-10-06
  off `bt.log`'s arrival times). First the LINK: with no interval
  given, MicroPython connects at NimBLE's initial 30-50 ms, so reports
  came in clumps with 50 ms gaps -- `gap_connect` now asks for 7.5-15
  ms (`CONN_ITVL_MIN_US`/`MAX_US`), what a mouse is built for. Then the
  GIL: the IRQ is Python, the host loop holds the GIL for all of
  `surfer.tick()` (compose AND vsync wait), so every report waited for
  the frame to end -- arrivals sat exactly 16-19 ms apart, half of them
  in clumps. **The pointer report is decoded IN C now**, by a NimBLE
  GAP listener in drivers/port_p4.c (`c_panel.ble_mouse(conn, attr)`,
  armed by bt.py once setup is done): NimBLE calls listeners for every
  notification BEFORE MicroPython's callback, on its own task, with no
  GIL, so the report reaches `usb_input_mouse_move` the moment it
  lands. **And it then keeps the event from Python**, which the first
  cut did not: listener and MicroPython callback run on the SAME task,
  so passing the event on left the radio task waiting out the frame
  for the GIL before it could take the next report -- still frame
  paced, "better, then worse again". A consumed pointer report is
  relabelled `BLE_GAP_EVENT_DATA_LEN_CHG` in the struct both are
  handed (MicroPython has no case for it and returns without the GIL;
  NimBLE frees the buffer from that struct whatever its type), so
  `log()` no longer sees pointer reports and `c_panel.ble_mouse()`
  counts them. A tulip2-only fix: releasing the GIL across
  the vsync wait would have been a surfer change. And tulip.py moves
  the arrow BEFORE the compose rather than after it, so a frame shows
  where the mouse is, not where it was a frame ago (that one applies to
  the USB mouse too).
- appdata "bt" is `{"devices": [...], "secrets": {...}}` now, each
  device carrying the keys that are its own; the one-keyboard shape is
  read as a keyboard holding every key there was, so an existing bond
  survives the change.

## Two P4 boards, two toolchains — images are NOT interchangeable

Espressif split the P4 at chip revision v3.x (marketed "P4X"): v1.x and
v3.x silicon **cannot share a firmware image**, and IDF < 5.5.3 cannot
build for v3.x at all. So each board gets its own IDF and its own board
def, selected by target:

| target | board | silicon | IDF | CPU |
|---|---|---|---|---|
| `esp32-p4`  | `boards/TULIP_P4/`  | rev v1.x (EV-Board v1.4) | v5.5.1 | 360 MHz |
| `esp32-p4x` | `boards/TULIP_P4X/` | rev v3.1 (P4X EV-Board)  | v5.5.3 | 400 MHz |

Everything except the revision is shared: `TULIP_P4X` references
`TULIP_P4/sdkconfig.surfer` and includes its manifest, so PSRAM/flash/
partitions/USB-hub config and the frozen payload have one source of
truth. Only `sdkconfig.rev1` / `sdkconfig.rev3` differ. **Do not put a
CPU-frequency or revision knob in the shared file** — on IDF ≥ 5.5.3 the
360 MHz option is gated behind `ESP32P4_SELECTS_REV_LESS_V3`, so it would
be silently dropped from the P4X build.

`make esp32-p4-idf` installs the v5.5.3 toolchain (one-time; expects the
repo cloned at `~/esp/esp-idf-v5.5.3`). Override either with
`IDF_V1X=` / `IDF_V3X=`.

**Measured** (BENCH.md; our P4X board reports rev **v3.2**): parallax
mean 51.5 → 60.3 fps (+17%), and compose cost at large damaged areas
fell 42–51% — far more than the 11% clock bump, so the wider PPA SRM
block / 2D-DMA (8×8 → 32×32) is doing real work. The ~85 µs per-op
setup floor is unchanged, so "bake at final size, avoid many small ops"
still holds. **Minimum fps did not improve** (38.0 → 37.3): the worst
frames are bound by something other than compose bandwidth, and that is
the thing to chase next. IDF still has no USB Transaction Translator
even at 6.0 — the FS-OTG host path stays mandatory.

**DSI gotcha, cost a boot loop:** do not set
`.phy_clk_src = MIPI_DSI_PHY_CLK_SRC_DEFAULT` in the DSI bus config. On
IDF ≥ 5.5.3 that name is a compat #define for the *legacy* PLL_F20M
reference, which is illegal on v3.x silicon — it compiles and then
abort()s in the HAL with no message. Leave the field 0 and let
`esp_lcd_new_dsi_bus` choose per revision. Consequence: the PHY PLL
reference is XTAL on v3.x, not PLL_F20M, and the panel runs **60.4 Hz**
there vs 69.7 Hz on v1.x — so never hardcode the refresh, always use the
measured `surfer.frame_rate()` return.

## ELECROW_V1 — the first Tulip 2 board

`make elecrow-v1` builds for Elecrow's board: the 9.0" CrowPanel Advanced
with the AMYboard analog section, from their schematic of 2026-10-13.
`make elecrow-v1-image` writes `build/tulip2-elecrow-v1.bin`, which is
bootloader, partitions, app and drum banks merged into one file flashed
at 0x0 (`esptool.py --chip esp32p4 write_flash 0x0 ...`). That is the
file to send a factory. The silicon is P4X, so the build is TULIP_P4X's
config and toolchain with two things laid on top:

- **`drivers/board.h` is every GPIO that differs**, keyed on
  `TULIP_BOARD_ELECROW_V1`, which micropython.cmake sets from the board
  NAME. A cached cmake define is safe here, and it is not safe for
  PANEL= or USB=, because each board builds in its own `build-<BOARD>`
  directory: the value can never change under a build dir that already
  exists. Python reads its share through `c_amy.pins()` (gate.py's
  pins), so no pin is written down twice.
- **`boards/ELECROW_V1/sdkconfig.elecrow` is the radio.** The C6 is
  wired with its SDIO data lines in REVERSE from the EV board (D0 on 17,
  D3 on 14) and its EN on GPIO 20, not 54. Espressif's Function-EV
  preset locks every one of those pins through its Kconfig ranges, so
  the preset is switched off and the pins are given explicitly. A wrong
  order fails as "no wifi", with nothing saying which line.

What moved, and why each one matters. **THE PINS ARE THE 10-28
SCHEMATIC** (`docs/hardware/elecrow_tulip2_schematic_2026-10-28.pdf`),
traced net by net; the 10-13 sheet this was first written from had BCLK
and DOUT swapped, MIDI in and out-B swapped and the C6's EN on 32, and
the boards that shipped follow 10-28. Those three were the first
sample's silent line out (BCLK read off a pin the PCM9211 does not
drive), and wifi working once from power-up and never after a reset
(hosted toggled 32, which reaches nothing, so the C6 was never reset).

| | EV board | Elecrow | |
|---|---|---|---|
| shared I2C | 32/33 | **45/46** | 32-34 are free here (the 10-08 sheet had the C6's EN on 32) |
| touch | its own bus, 7/8 | **the shared bus**, INT 6 / RST 7 | one bus on the whole board |
| LCD reset / backlight | 5 / 4 | 30 / 31 (PWM into the MT9201) | 29 is the boost's supply FET: unfitted and 0R-bridged, driven high anyway |
| I2S | PROTO, P4 master | **the shell**, P4 slave: LRCK 21, BCLK **23**, DOUT **22**, MCLK in 24, DIN 25 | `amy_hw.h` picks SHELL on this board |
| MIDI | in 46 / out 47 | in **13** / out **12 (TX) + 11 held high** | AMYboard's two-leg TRS, type A (tulipcc's `amyboard_set_midi_out`) |
| gate | out 2 / in 3 | out 47 / in 48 | same ULN2003A polarities; gate in also reaches ADS1015 AIN2 |
| microSD | 39-44 | same, plus card detect on 8 | card VDD is 3V3 direct, so `c_sd.power()`'s LDO4 is harmless and unneeded |

**TOUCH SHARES A BUS WHOSE INTERRUPT IS ON THE OTHER CORE**, which is
i2c_shell.c's post-before-drain race (a reader on the wrong core can
return before the ISR has filled its buffer). The reads come from the
MicroPython task. `shell_i2c_read()` is the answer: it runs the
transaction on a worker pinned to `SHELL_I2C_CORE` and copies the bytes
back afterwards. The PCM9211's boot-time readback uses it too, which was
the one exception the shell rig had always carried.

**FLASH IS 32 MB AND THE BUILD USES 16.** It uses the EV boards'
partition table, with the drums at the same 0xC10000. Mapping above
16 MB on quad flash needs IDF's `BOOTLOADER_CACHE_32BIT_ADDR_QUAD_FLASH`,
which is experimental and vendor-dependent, and nobody has tried this
Zetta part with it. Moving the partitions also reformats the drawer, so
that change wants doing once and on purpose.

**WHAT ELECROW SENT ON 2026-12-14** (`Screen_STC8_Reference`, their v01
test firmware's display and battery code):

- **the panel is an EK79007 too**, a 9.0" M090HKI30-A01 /
  WD090SKM30AC-T2 by its datasheet (Elecrow have not confirmed which
  module is fitted). Their init is Espressif's default table, which is
  what we send; their timings are the 7"'s porches with a 70 px HSYNC
  and a 10-line VSYNC (ours were 10 and 1), at 51 MHz = 55.9 Hz.
  port_p4.c takes their sync widths at **55 MHz** to keep ~60 Hz
  (1414 x 645 x 60.3); 51 is their known-good clock if the glass
  objects. The datasheet's timing table is an image, so nobody here has
  read the maker's own limits.
- **the STC8 battery MCU is 0x2F** and `c_panel.battery()` /
  `tulip.battery()` read it: write 0x00, read 11 bytes -- ADC mV,
  battery mV (both uint32 LE), percent (3500..4200 mV linear, a voltage
  guess), charge state (0 idle, 1 charging, 2 full, 3 not charging,
  4 fault), LED mode (4 = red blinking, which a low battery AND a
  charge fault both produce). The map is the board's STC8 FIRMWARE, not
  the chip; their reference I2C ISR double-increments on send, so a
  sequential read may come back shifted and the binding refuses
  anything out of range rather than report it. MEASURED on the board:
  over half of all reads return ZEROS in bytes 4..10 with the ADC bytes
  intact (the STC8 rewriting its buffer under the read, it looks like),
  so a check retries up to three times, 4 ms apart, with a 10 ms
  timeout each. **THE STC8 SHARES THE BUS WITH THE CV CHIPS, AND THAT
  SETS EVERY NUMBER HERE.** A 50 ms timeout and eight tries once killed
  CV-in for a session: an ADS1015 write waits for the bus inside its
  own 10 ms, four scans failed behind one slow STC8 read, and the CV
  task disabled itself (it now gives up only after 2 s of failures).
  So a C task pinned to SHELL_I2C_CORE checks once every TEN SECONDS --
  the STC8 averages over ~3 s anyway, and the cost is a charging bolt
  that lags a plug or an unplug by up to that -- and
  `c_panel.battery()` answers from that cache (None before the first
  read and when it is >30 s old). WITH NO BATTERY it reads the charger's output -- 4.53 V,
  100%, "full", green LED -- so `tulip.battery()` calls anything over
  4350 mV "no battery" (percent None); no cell sits that high. A read of 0x2F once
  coincided with a USB drop on the bench, unexplained -- worth watching
  the first time this runs.

**NOT KNOWN YET:**

- **`TOUCH_FLIP`**, set to 0 and unverified. A GT911 at 0x5D/0x14 is
  assumed; the reset sequence latches 0x5D.
- the case connector's AUX/INT (51/52) and the card detect (8) are
  wired and not driven.

**THE ON-BOARD HUB IS WATCHED, BECAUSE IT CAN DROP OFF AND STAY GONE.**
After the low-battery test (2026-12-14) the FS host listed nothing, not
even the CH334F, until a reboot, while a deliberate hub reset recovers
on its own in four seconds. IDF's root port has a path with no retry: a
device that connects but fails its reset or enumeration (a hub coming
back on a sagging supply) leaves the port DISABLED with the device still
attached, and only a disconnect moves it on. `hub_watch()` in
usb_input.c: on a board with `BOARD_HUB_RST` (GPIO 28, CH334F RESET#,
now driven high at boot instead of left floating), an empty device list
for 3 s power-cycles the root port and pulses the hub's reset, at most
once per 10 s. The hub itself is in `usb_host_device_addr_list_fill`,
so unplugging every device does not trigger it (checked: keyboard out
30 s, no cycle). `c_usb.stats()['host_hub_recoveries']` counts them.

**ITS FIRST VERSION STRANDED THE PORT, AND THE POWER-ON IS WHY.** It
turned the root port off and back on 50 ms later in one call. Power-off
raises a disconnect event, IDF's `hcd_port_command()` refuses every
command while an event is unhandled, and that event is only handled by
`usb_host_lib_handle_events()` on the NEXT pass of the same task loop. So
the power-on came back INVALID_STATE, the port stayed unpowered (HPRT
PrtPwr 0 at 0x50040440), and every later cycle repeated it: 12 cycles in
128 s, no keyboard all session. Reported as the keyboard dead at boot.
Now it is two phases across loop passes: off + reset low, then at least
200 ms later reset high + on, retried each pass until IDF takes it
(`host_hub_power_fails` counts refusals). A hub never yet seen gets 15 s
at boot before the watchdog acts, not 3.

**AND THE JACKS WERE WIRED TO THE RING (schematic of 2026-10-13).**
Elecrow confirmed that schematic pin 7 is the ring, pin 5 the tip, and
3/6 the switches. Every mono signal (CV in 1, CV out 1, both gates) was
on pin 7 with the tip open, and a mono patch cable's sleeve shorts the
ring to ground. MIDI out's B leg was on pin 6, the tip's switch, which
opens when a plug goes in. Line in/out had L on the ring. All of it is
a board fix, and if a board arrives without it, no firmware can route
around it.

## TAB5 — the M5Stack Tab5

`make tab5` / `make tab5-flash PORT=...` builds for M5Stack's Tab5, and
`make esp32-p4-drums PORT=...` writes its drum banks, same partition
table as the EV boards. Its P4 is **rev v1.3**, so it is TULIP_P4's
config and the v1.x toolchain (`IDF_V1X`; brought up on v5.5.5, the
only IDF on that machine) with `boards/TAB5/sdkconfig.tab5` for the
radio. `drivers/board.h` holds its pins under `TULIP_BOARD_TAB5`,
which micropython.cmake sets from the board NAME (ELECROW_V1's
reasoning). Brought up 2026-12-18 on a v2 board with the keyboard
accessory attached. M5's BSP and tulipcc's `dev_tab5` port were the
references for every pin and register below.

**ITS VERSION COUNTS ROLLING RELEASES, NOT COMMITS.** `tools/tab5_release.sh`
publishes the `tab5-rolling` release, and `tools/tab5_version.sh` names
it `YYYYMMDD-N` with N the release's place in its UTC day, -0 first.
The commit-derived version counts the day's commits, and a rebase
re-dates the whole branch to today, so it read -12 the first time it
was used. `make tab5`/`tab5-flash` stamp the same name (the build_info
rule asks the script for a TAB5 label): a build of the released commit
carries the release's name, a newer one the next release's. A failed
`gh` says nothing, and the build falls back to the commit's version;
the release script refuses to publish then. The override reaches
`gen_build_info.py` as `TULIP_VERSION`.

- **TWO PI4IOE5V6408 EXPANDERS DO WHAT GPIOs DO ELSEWHERE** (0x43,
  0x44 on the one I2C bus, SDA 31 / SCL 32): speaker enable, the panel's
  and touch's resets, the C6's power, USB-A's 5 V, the charger.
  `drivers/tab5.c` sets them up before the panel is reset. 0x44 P4 is
  the power-off pulse and must stay low.
- **THE PANEL IS 720x1280 PORTRAIT, SHOWN AS 1280x720** through the
  hal's `PANEL_ROT 90` (the 8.8"'s mechanism), 294 dpi, so
  `ui.SCALE` is 1.75 and `ui.APP_H` 625. Three panels have shipped in
  Tab5s and this build drives TWO of them, chosen at boot by what
  answers on I2C (`tab5_detect()`): the **v2 ST7121**, panel and touch
  on one die at 0x55, init table vendored from espressif/esp_lcd_st7121;
  and the **v1 ILI9881C + GT911** (touch at 0x14), M5's BSP table
  converted row for row by a script, at the BSP's 1 Gbps / 60 MHz =
  48.2 Hz. The DSI numbers are therefore RUNTIME on this board, not
  defines. A v2 ST7123 prints an error and stays dark. Two v1 facts:
  the GT911's INT pin (GPIO 23) must be driven LOW as an output after
  the reset, or its pull-up stops the chip answering (the BSP's own
  workaround), so v1 touch is polled; and its edges reach the glass, so
  it gets NO stretch -- on the first v1 tested (2026-12-19) taps landed
  2-3 mm down-right of the target, the ordinary finger offset, and the
  top row read y 10.
- **THE TASK BAR IS 36 POINTS HERE, NOT 54.** 54 points is 95 px of a
  720-row screen, 13% of the glass against 9% on the 7", and beside text
  that does not scale it read as far too thick. It went to 44 and then,
  asked for thinner, to 36: 5.7 mm, 63 px, under Apple's 6.9 mm floor,
  and approved on the glass (launcher and tray both answer). The buttons
  it draws shrink with it -- `taskbar.BTN_H` is `min(40 pt, bar - 6 pt)`,
  which is 40 on every other board -- and every hit box is still the
  full strip. `ui._BAR_PT` is the per-board table, keyed on
  `c_amy.pins()["board"]`.
- **THE CONSOLE HAS PAPER UNDER IT.** The grid is whole cells and stops
  short of the bar by what APP_H leaves after the last row (16 px here);
  that strip showed the screen's black and read as part of the bar. A
  rect in the console colour (`Console.paper`) fills it on every target,
  and `Console.set_colors` recolours both, which settings now calls.
- **TOUCH IS THE SAME CHIP AT 0x55**, on the shared bus, so it reads
  through `shell_i2c_read` (BOARD_TOUCH_ON_SHELL): a status word at
  0x0010, seven bytes a slot from 0x0014, the slot count at 0x0009.
- **ITS TOP EDGE READS 5 mm LOW, SO Y IS STRETCHED.** A finger run
  along each edge of the glass reads left x 19, right 1279, bottom y 704
  and TOP y 60, and a crosshair at (640,12) read y 53: no finger centre
  gets nearer the top than that. Twelve taps on 44 px buttons along the
  top of the screen hit 1; with the stretch they hit 12 of 12. The
  ST7121 path maps raw screen y [40, 719] onto [0, 719] (`tcal_axis` in
  port_p4.c), and `c_panel.touch_cal()` reads and sets the four edge
  values -- a different panel or hand is a call, not a rebuild. The
  controller's own resolution registers (0x0005..0x0008) say 720x1280,
  so this is not a scaling mistake; and the binding exists on every
  board because the QSTR scan does not see the board define.
- **AUDIO IS AN ES8388 at 0x10**, the P4 the I2S master with MCLK on
  (`TULIP_AMY_AUDIO_IN`, since the codec runs off it), I2S (Philips)
  format with a 24-bit word; `tab5_codec_init()` runs once AMY is up.
  **THE CODEC'S FORMAT MUST MATCH amy's I2S FRAMING**, and amy changed
  it: until 1.2.203 its ESP path sent MSB-justified slots and the
  ES8388 was told left-justified to match; shorepine/amy 39eb9bd moved
  every ESP target to Philips. Left at left-justified, the one-bit
  shift played the boot sting as near-full-scale noise and the speaker
  browned the Tab5 out within 0.2 s of the prompt, every boot, in a
  loop (found by bisecting amy, 2026-12-21). The ES7210 mic ADC
  (0x40) is NOT initialised yet. No MIDI, no gate, no CV: the CV probe is
  skipped outright because the INA226 battery monitor sits at 0x41 in
  the range the ADS1015 probe would poke.
- **USB-A IS THE HIGH-SPEED CONTROLLER**, as a host (the FS PHY's pins
  are the codec's I2S), so there is no USB gadget (`USB=none`) and the
  host is forced Full-Speed (`force_fs()` in usb_input.c, because IDF's
  hub driver has no transaction translator). VBUS is held off for a
  second at boot and switched on once the host listens, or a device
  plugged in before boot is never seen. `force_fs()` may only run after
  `usb_host_install()`: before it, HPRT is an access fault.
- **THE C6 IS ON SDIO SLOT 1 WITH ITS OWN PINS** (CLK 12, CMD 13, D0-D3
  11/10/9/8, reset 15). Its first scans after `active(True)` come back
  empty for a few seconds; that is the radio starting, not a fault.
- **THE CHARGER IS PAUSED WHILE THE RADIO IS BUSY.** On USB from a
  hub's port (500 mA) the IP2326 took about half of it -- 258 mA into
  the pack at 7.9 V, measured on the INA226 at 0x41 -- and the C6 coming
  up and joining took the rest and more: the machine browned out one to
  three times every boot, in a loop, whether or not the boot sound and
  screen ran. The same three boots with the charger held off had none.
  So the charger starts OFF (`TAB5_CHARGE_AT_BOOT`, drivers/tab5.c),
  `python/wifi.py` pauses it for every join and scan and lets it run
  again 3 s after (`CHARGE_SETTLE_MS`), and `c_panel.charge()` is the
  switch (None on every other board). Ten boots after: no brownout,
  wifi joined, charging resumed at 124 mA. The by-hand version of this
  was unplugging the cable for the join.
  **...AND WHILE ANY NETWORK REQUEST IS IN FLIGHT** (`net.busy()`,
  checked by `wifi.poll()` on its edges). A World download to the SD
  card browned the Tab5 out with the pack FULL -- the INA226 read no
  current into it, so "the charger takes half the port" was not the
  mechanism, yet with the charger enabled a loop of 380 KB downloads
  into MEMORY reset on the 1st and the 3rd, and with it disabled ten
  ran clean; 24 MB written to the card with the radio idle never did
  (2026-12-24). After: twenty downloads, ten of them expanded onto
  the card, none reset, and the charger back on 3 s after the last.
  The cost is that a World app polling its chat barely charges.
- **THE DOCKED KEYBOARD IS A USB KEYBOARD WITH NO USB.** M5's Tab5
  Keyboard is an STM32 at 0x6D on its own bus (controller 1, SDA 0,
  SCL 1, interrupt GPIO 50), read in its HID mode by `drivers/tab5_kbd.c`
  -- registers from tulipcc's port. It sends (modifier, usage) per press
  and (modifier, 0) per release, standard usages (the arrows are 0x4F..
  0x52), so the reader keeps the held set and hands BOOT REPORTS to
  usb_input.c, whose `keyboard_report()` decodes them into a slot of
  their own (`kbd_dock`): ctrl+letter, ^C, ^Tab, the held set and the
  repeat are the USB keyboard's code, not a copy. The reader is its own
  task pinned to core 0 and makes its own bus there (the ISR-core rule
  i2c_shell.c measured); reports cross to the USB task through a ring.
  A release names no key, so the newest press is taken to be the one
  that came up. `c_panel.keyboard()` is (docked, events, errors, drops,
  last 16 (mod, usage) pairs) -- what to read when a key types the wrong
  thing. Verified on the glass: typing, Enter, the arrows, autorepeat
  and ^C.
- **AMY MUST BE AT LEAST b2f9928 FOR A BOOT CRASH** (1.2.226 and up
  contain it): shorepine/amy#1190, which stops
  `amy_event_to_deltas_queue` allocating oscs on the SENDING thread while
  the render thread frees them. Once the brownouts were gone the Tab5
  panicked in 4 boots of 10 -- `reset_osc` storing through a NULL
  `synth[i]` under a patch load, the race that PR describes -- and in 0
  of 10 after the bump. Nothing in it is Tab5's; the Tab5 just loses the
  race often.
- **THE BROWNOUT DETECTOR IS ONE LEVEL LESS SENSITIVE HERE** (7 -> 6,
  `boards/TAB5/sdkconfig.tab5`). With the codec format right and the
  charger paused for the join, the Tab5 still browned out about once in
  a hundred boots (1 in 105, timed stage by stage, 2026-12-21) -- during
  the boot sting with the C6 joining -- and always came back on the next
  boot. Level 6 stops a dip that short from resetting the chip (20 boots
  clean after). It HIDES the dip rather than removing it: if brownouts
  come back on this board, the loads to look at are the speaker and the
  radio starting together.
- **FULL BACKLIGHT PLUS WIFI BROWNS THE P4 OUT.** At 100% duty a scan
  tripped the brownout detector 3 times in 3, measured on USB power from
  a Mac with the battery charging or not; 79% duty (level 0.9) never did.
  So the board caps the duty (`BOARD_BL_DUTY_CAP` 0.75, `BL_TOP` in
  port_p4.c) and brightness 1.0 means the cap; 1.0 then scanned 8 times
  in 8 with no reset.

- **THE CAMERA IS AN SC2356 (SC202CS) ON ONE CSI LANE**, driven by
  `drivers/tab5_cam.c` and read from Python as `c_panel.camera(img)`
  (the newest frame scaled into an RGB565 Image; `reg=`/`val=` reach a
  register, `state=True` reads the loop below, `False` powers it off).
  Its power is the 0x43 expander's P6 and its 24 MHz clock is the SPLL
  divided by 20 on GPIO 36 (`esp_clock_output`); the 1280x720 RAW8 mode
  is esp_cam_sensor's register list, vendored as
  `drivers/sc202cs_720p.h` (Apache-2.0) because that driver is a
  managed component and the micropython submodule's component list may
  not change. CSI and the ISP are IDF's own (`esp_driver_cam`,
  `esp_driver_isp`), and the CSI driver must be built cache-safe
  (`sdkconfig.tab5`) or its context lands in PSRAM, which this build's
  DW-GDMA refuses as a callback context. A RAW sensor has no auto
  anything, so a task (`cam3a`) samples 64x36 points of the ISP's output
  every 100 ms and steers exposure x gain to a mean luma of 118 (lines
  first, up to a whole frame, then analog then digital gain) and the R/B
  gains of the colour matrix to a grey world; it settles in about a
  second. The sensor's black pedestal (16 in RAW8, measured) comes off
  in the per-component GAMMA curves, because IDF refuses the ISP's
  black-level block on a P4 older than v3.0 -- without it every black
  is a grey and the picture looks hazy. IDF's log never reaches the
  serial port in tulip mode, so a failed start reports its step and
  what IDF said in the OSError.
  **An app uses `python/camera.py`**: `start()`/`stop()`, `read(img)`
  (the newest frame into an RGB565 Image, scaled as it copies, or None
  AT ONCE when no new frame has finished -- it belongs in `frame()`),
  `photo(q)` (the full frame as JPEG bytes) and `state()`/`auto()`.
  Capture is TWO buffers: CSI is always handed the one that is not the
  newest finished frame, or not the one a read is copying, so a copy
  never tears and the sensor never waits. A stopped and restarted
  camera starts the 3A loop where it last settled, so coming back from
  the background is not a second of dark. **A PHOTO IS A JPEG FROM THE
  P4's HARDWARE ENCODER, NOT A PNG**: `surfer.write_png` of a 1280x720
  frame wants a 3.7 MB RGBA copy plus zlib's growing buffer, failed
  with the camera running, and with it stopped stb_image_write's
  growth hit an `assert` and RESET THE MACHINE (a surfer encoder bug,
  not fixed here). The JPEG is ~330 KB, encoded straight out of the
  capture buffer; the engine is made at the first camera start and
  kept, for usb_gadget.c's internal-RAM reason. **A PREVIEW IS SMALL,
  AND ENLARGED BY A WHOLE NUMBER**, both measured on the Tab5 with the
  panel and the camera running. A read costs a cold PSRAM row per row
  kept (~35 MB/s against the scan-out and the ISP's writes): 320x180
  13 ms, 640x360 36 ms. The PPA's SRM was tried for that scale and is
  WORSE, 44-49 ms whatever the output size, because it reads the whole
  1.8 MB frame in small blocks, so it is not used. And the compose is
  the bigger bill on this rotated panel: a 320x180 sprite at 2x
  (640x360 on the glass) composes in 28 ms, at 3x 59 ms, and 640x360
  at a FRACTIONAL 1.56x in 76 ms. `viewfinder` (Demos) is the app: a
  320x180 preview at 2x (18 fps) or 3x (`size`, 11 fps), snap (a .jpg
  on the card, else the drawer), mirror, and auto/held exposure; the
  camera is powered only while it is on screen.
Verified on the glass (v2 ST7121, and on a v1 ILI9881C unit 2026-12-19: display, touch, speaker, wifi scan, BLE): display (right way up), single-finger touch,
the speaker, wifi scan, BLE scan, soft reset, and on the v1 unit a USB
mouse on USB-A (a 3151:3020 wireless receiver: move, click, wheel) and
a 05ac:0257 keyboard-and-touchpad receiver (typing, pointer, click,
scroll). `c_panel.power()` reads the pack (INA226) and both expanders'
registers back, for when USB-A or the keyboard connector goes dark.
NOT verified: other USB-A devices, multi-finger touch, the mics, the headphone jack, running on
battery alone. Not done: the INA226 battery reading into
`tulip.battery()`, the keyboard accessory's LED level as a setting, and
the console's mono16, which reads small at 294 dpi (the only bigger
monos are bitmap faces). The apps and their UI faces scale with
`ui.FIT` (1.2 here); see "FIT" under "One machine, several screens".

## Current state

tulip2 owns the **ESP32-P4 device layer**. `make esp32-p4` builds it here
(not by delegating to surfer): `boards/TULIP_P4/` is the board def,
`micropython.cmake` pulls surfer's core/hal/widgets/`surfer` module as a
pure library plus tulip2's own hardware drivers in `drivers/`:

- `drivers/usb_input.c` — USB-host HID keyboard + boot mouse + XInput
  gamepad + USB-MIDI (in to AMY, out from AMY's hook). Reads USB and
  PUSHES abstract input onward: keys and pads into surfer's feed API
  (`surf_key_event`/`surf_key_set_held`, `surf_pad_*`), MIDI into
  AMY, the mouse's wheel into `surf_input_wheel`; surfer never sees
  USB. **A MOUSE IS A POINTER PLUS TWO FINGERS.** The driver holds the
  position (a boot mouse reports deltas; the port hands it the screen
  bounds), `port_p4.c` merges it into BOTH hal touch feeds — the left
  button is a contact at the pointer, the right a second contact at the
  same spot, ids 250/251 above anything the GT911 tracks — so a click
  taps, a drag drags, a right-click is a second finger down for an app
  that reads `surfer.touches()`, and nothing downstream learns it was
  a mouse. tulip.py draws the arrow: one ARGB sprite made at first
  sight from a string bitmap, moved and re-fronted when the pointer
  moves, hidden when the mouse goes, and parked ONE PIXEL down-right of
  the hotspot so the click's own pixel is never the arrow's (a hit
  walks up from the topmost node, and a handlerless sprite under the
  finger would swallow the tap). `c_panel.mouse()` is the read.
  **A MOUSE IS READ IN REPORT PROTOCOL, LAID OUT BY ITS OWN REPORT
  DESCRIPTOR**, what an OS does. A 3151:3020 wireless receiver
  (2026-12-19, Tab5) accepted SET_PROTOCOL(boot) and then sent NOTHING
  -- the IN armed, the channel scheduled every other frame, zero
  completions -- and its reports, once left in report protocol, are
  `id 1, buttons, X int16, Y int16, wheel, pan`, which the boot decode
  would have misread anyway. So a mouse gets SET_IDLE(0) and
  GET_DESCRIPTOR(report); `mouse_layout()` finds the Button page and
  Generic Desktop X/Y/Wheel in the report that carries X, and reports
  are dropped until it lands. A mouse with no readable descriptor falls
  back to SET_PROTOCOL(boot) and the 3-byte layout. **AND A DESCRIPTOR
  CAN LIE**: a 05ac:0257 keyboard-and-touchpad receiver declares report
  id 1 with 16-bit X/Y and sends 4-byte BOOT reports with no id at all.
  So every input report id the descriptor declares is kept, and the
  first report whose first byte is none of them switches that mouse to
  the boot layout for good (0 is never an id, so the first report with
  no button down decides it). Keyboards still get
  SET_PROTOCOL(boot). **ONE DEVICE CAN BE A KEYBOARD AND A MOUSE**, and
  both halves are claimed, a slot each on one handle: that receiver,
  like many mice with macro keys, offers a boot keyboard on interface 0
  and the mouse on 1, and with one interface per device, keyboard first,
  it was a keyboard that never typed. A disconnect releases every slot
  on the handle and closes it once; a dropped mouse half leaves the
  keyboard half driving the row. **A WHEEL NOTCH IS 48 PIXELS**
  (`MOUSE_WHEEL_PX`, the SDL hal's `WHEEL_PX`, same sign), for the USB
  and the Bluetooth mouse alike: the notch count went to
  `surf_input_wheel` raw, a pixel a click. `c_usb.stats()['host_debug']`
  is the host port as text -- every interface of every device, and each
  driven slot's reports in and the last one raw -- which is what found
  all three.
  **THE POINTER LEFT COPIES OF ITSELF ALONG THE LAUNCHER PANEL'S
  EDGE, and that is a P4 hal cache bug, not the mouse's.** Reproduced
  with a driven sprite (re-fronted every move, down the panel's right
  edge, over the console): a trail exactly in the 6 px outside the
  panel, none under it, and NONE on the desktop hal. The mechanism is
  in IDF's PPA driver: before an SRM copy or a fill it INVALIDATES
  (M2C) the output window as WHOLE ROWS, `pic_w` wide, for the block's
  height — and the console grid is painted by the CPU straight into
  the framebuffer, written back only at present. So within one
  compose, textgrid cells the CPU just painted (the erase of the
  sprite's old position) on rows a later opaque PPA copy touches (the
  panel skin) are dropped from cache before they ever reach memory,
  and memory keeps the forward-copied previous frame: the sprite where
  it was. A BLEND is safe because the driver writes back its `in_bg`
  first and that is the framebuffer; a COPY or FILL is not. The fix
  is in surfer's hal (024d1b34: a C2M of the rows the op spans before
  an SRM copy or fill, only while the CPU has written since the last
  present), verified with the driven sprite and then the mouse.
  **AND A MOUSE COSTS TWO HOST CHANNELS THE MINILAB NEEDED.** The
  FS controller has EIGHT (read off GHWCFG2; the HS port, which is
  the gadget, has sixteen), and every device's control pipe plus every
  claimed endpoint spends one: hub 2, keyboard 2, mouse 2, a USB-MIDI
  device with IN and OUT 3. Nine. Driving the mouse turned the
  Minilab -- last to enumerate every boot, by hub port order -- into a
  device that was listed, lit, and played nothing, because its claim
  came back `No more HCD channels available` and the driver gave up
  WITHOUT A WORD (the log ring under `TULIP_USB_HOST_DEBUG` is what
  said it; the knob now raises this file's own tag too). The policy is
  that an instrument outranks a pointer: a MIDI claim refused for
  channels halts and flushes the mouse's IN, releases its interface
  once the cancel lands (from the task loop, never from the callback),
  re-queues the address and claims again; the mouse stays LISTED with
  `idle: the host port is out of channels` as the fifth element of its
  `c_usb.host()` row, which the Devices tab prints, and its pointer
  goes. A keyboard is never dropped. Verified on the bench: keyboard,
  mouse and Minilab on one hub, the Minilab plays. Runs on the P4's **Full-Speed OTG** (peripheral 1, GPIO 26/27) so a
  hub enumerates at FS with no Transaction Translator — keyboard + joystick
  through one hub (see [[p4-usb-host]]; needs the bench rewire: LCD
  backlight/reset moved to GPIO 4/5).
- `drivers/usb_gadget.c` — the OTHER USB port, the High-Speed one, as a
  DEVICE: CDC terminal, USB-MIDI, a UAC2 sound card and MSC (the SD
  card, handed over with `share`) on tinyusb, each a
  `USB=` build choice. Its own section above ("The USB
  gadget") — why MicroPython's own device stack stays off, and why
  the tinyusb configuration lives in the board header.
- `drivers/qwstpad.c` — the Pimoroni **Qw/ST Pad**, an i2c game
  controller: a TCA9555 expander behind a Qwiic/STEMMA-QT plug, ten
  buttons in and four LEDs out. The 4-pin cable has no interrupt line,
  so it POLLS at ~60 Hz and feeds `surf_pad_*` exactly like the USB pad.
  Its four address jumpers (0x21/0x23/0x25/0x27) map onto surfer's four
  pad SLOTS, which is what they are for — local multiplayer for the
  price of a splitter — and each pad lights the LED naming its slot.
  It writes pad **source 0**, the hardware channel, so a pad at the
  default 0x21 and a USB gamepad fight over pad 0; that is the right
  default (both are "player 1's controller") and moving the pad to 0x23
  uses both at once. Source 1 stays surfer's keyboard map, which is
  also why an unplug clears only source 0 rather than calling
  `surf_pad_reset` and dropping the keys with it. Register numbers,
  config/polarity words and button bit positions are Pimoroni's own
  driver (`qwstpad-micropython`, MIT) — the expander is general-purpose,
  so which pin is which button is a fact about the board. Polarity
  inversion is set IN THE CHIP, so a read gives 1 = pressed. A pad is
  reconfigured on every ATTACH, not once at boot: one that was
  unplugged comes back in power-on reset (all inputs, no inversion) and
  would otherwise read as every button held at once.
- `drivers/minijoy.c` — the nulllab **mini-joystick module**
  (github.com/nulllaborg/mini-joystick-module), a CH32V003 behind the
  same Qwiic-shaped plug at 0x5A: one thumbstick with a click and four
  keys. Registers are the vendor's Arduino library's, since the README
  has none — X 0x10, Y 0x11 (0..255, 128 at rest, Y 0 at the TOP), a
  state byte per key at 0x20 (stick click) 0x21 C 0x22 A 0x23 B 0x24 D.
  **POWER IT FROM 3V3, NOT THE 5 V THE README NAMES**: the schematic
  runs the MCU and the bus pull-ups straight off VCC, so a 5 V supply
  is 5 V on the P4's SDA and SCL. It drives pad slot 0 source 0 like
  the Qw/ST Pad: the stick as the LEFT analog stick (Q16, up negative,
  the XInput driver's convention) AND as a d-pad past a threshold with
  hysteresis, the keys as A / B / X (C) / Y (D), and the stick's click
  as A too — the main button, so a thumb on the stick can fire. The key
  byte is a button-library EVENT (0 down, 1 up, 2 repeat, 3 click, 4
  double, 5/6 long) rather than a level, and whether 0 persists is
  undocumented, so the driver keeps its own held bit and turns a click
  that arrives unheld into a one-poll press. Seven one-byte reads a
  poll at 50 Hz (the vendor reads one register at a time; whether the
  part auto-increments is not worth a garbage Y). Probe backoff and
  the read-back-before-believing-an-ACK rule are qwstpad's, for its
  reasons; here "reads back" is the seven bytes making sense together.
  **Measured on the P4X, 2026-09-11, and the vendor's documentation was
  wrong twice.** The README's "Y is 0 at the top" is backwards on the
  board in hand — the stick pushed UP reads 255 — so Y is flipped in
  the driver, and the header's key names are not the keycaps: register
  0x21 ("C") is the key printed A, 0x24 ("D") is X, 0x22 ("A") is Y,
  and only B agrees. Both were found by the first hand on the stick
  (up walked down; A lit X) and both are corrected from what the
  hardware did, not what the files said. Full right reads `lx` 0.99
  and d-pad RIGHT, a 220 ms press stays held (so the firmware does
  persist its press state), and the stick click reads as A.
- `drivers/i2c_shell.c` — **the shared i2c bus** (controller 0, SDA 32 /
  SCL 33). `i2c_new_master_bus` claims the CONTROLLER, so the second
  caller gets nothing — and the order is not fixed: the pad comes up
  inside `surfer.init()` while AMY starts later from tulip.py, so
  whichever ran first would lock the other out. Nobody creates the bus
  now; everybody asks here and the first ask makes it. IDF takes a
  per-bus mutex around every transaction *and* around `i2c_master_probe`,
  so the pad's poll interleaving with AMY's CV writes is safe.
  Controller 1 belongs to the GT911 touch and is not on offer.
  **NOTHING HERE CALLS `i2c_master_probe`, AND THAT IS A CRASH FIX.**
  IDF 5.5.3's probe points the bus at a two-entry op array on its own
  stack and does not reset the last read's cursor, so its completion ISR
  can index past it and store through garbage: `Store access fault` on
  core 1 in `i2c_ll_read_rxfifo`, `ops` in stack RAM, length 1 -- the
  minijoy's one-byte read -- under `run("track")`, 2026-09-23.
  `shell_i2c_ping(dev)` is a zero-length write on a DEVICE handle (same
  START/address/STOP on the wire, through the bus's own op array with
  the cursors reset) and `shell_i2c_probe(addr)` the same through a
  scratch handle, for scans; the touch probe uses ping too. And the
  ISR posts "done" BEFORE it drains the RX FIFO, so a reader on the
  other core can return while the ISR is still writing its buffer: the
  bus is made on `SHELL_I2C_CORE` (the interrupt goes where the bus is
  made) and every task that reads it is pinned there. i2c_shell.c has
  the detail.
- `drivers/port_p4.c` — DSI panel + GT911 i2c touch + USB bringup;
  implements surfer's host/hal port interface. It also publishes
  **`c_panel.ppa()`** — surfer's 2D-engine health counters (timeouts,
  errors, skipped, the one-way `ppa_dead` latch, and the fbcpy pair) —
  plus `ppa_wedge()`/`ppa_last()`, the geometry of the op that wedged
  and the op most recently submitted. All zero on a healthy machine.
  This is how a FROZEN PICTURE is told apart from a dead machine over
  serial, and how the odd-width SRM wedge was found: face_ball off
  World froze the screen within a second of its first ball — music,
  input and ^Q all running on, a slice of stale frame left behind —
  because a ball moving 3 px a frame makes an odd-width damage rect
  every frame, and the P4's SRM engine wedges on odd-width blocks: an
  op IDF's driver accepts and the hardware never completes. The FIX is
  surfer's (`surf_dirty_add` even-aligns every damage rect; surfer's
  CLAUDE.md has the story); the counters stay because the next wedge
  class will also look exactly like a hang in whatever app is on
  screen.

**The boundary rule (now enforced):** surfer is a UI library with an
abstract input-feed API and holds NO usb/i2c/HID/board code; tulip2 owns
the hardware drivers and the board. Input flows driver → `surf_*` feed API
→ the `surfer` Python module. A game reads `surfer.pad(0)` / `surfer.keys()`
and never learns the source (keyboard vs gamepad merge on one pad).

Tulip mode + examples still live in surfer (`bindings/surfer/tulip.py`,
`bindings/surfer/examples/`); the TULIP_P4 manifest freezes them from the
submodule. That application layer is next to migrate here. `make mac` /
`make web` still build surfer's desktop/browser forms (surfer's own SDL
port drives those).

**AMY is live on the mac build too**, through the same `c_amy` module:
`drivers/amy_desktop.c` is the desktop twin of `amy_p4.c`, wired to amy's
miniaudio backend (default output device, 44.1 kHz) instead of I2S, plus
CoreMIDI in via amy's `macos_midi.m`. tulip.py auto-starts it and the
startup bleep tells you the chain works. Gamma 9001's banks are real
here: `amy/build/drums_bin.c` (3.7 MB, generated) links the same bytes
the device mmaps from its `drums` partition, so presets 256+ sound.

`make mac` is driven by **tulip2**, not by surfer's `mpy` target —
`bindings/tulip2/micropython.mk` is the make-side twin of
`micropython.cmake`: it includes surfer's own usermod fragment (with
`USERMOD_DIR` pinned to surfer's dir), then adds amy and our driver.
Three traps, all documented in-file: amy's warning relaxations must ride
`CFLAGS_EXTRA` (the port appends `CFLAGS_USERMOD` *before* its own
`-Werror`, and the last flag wins); `-DMACOS` is what makes amy_midi.h
hand MIDI to the host, without which the link fails on `run_midi`; and
MP's rules compile `.c` only, so the Objective-C MIDI backend is
pre-built into a one-object archive. MP does not rebuild on flag changes
— after touching those defines, delete `micropython/ports/unix/build-standard`.

**AMY is live on device**: the pinned `amy/` submodule compiles
unmodified into both boards, driven by `drivers/amy_p4.c` — the
clean-room replacement for tulipcc's amy_connector. Two bench setups,
selected in `drivers/amy_hw.h` (pin maps in amy_p4.c's header; both use
shell I2C on controller 0 — **controller 1 belongs to touch** — and
MIDI on UART1 46/47):

- **AMY_PROTO (current)**: PCM5101 DAC + PCM1808 ADC + MIDI FeatherWing,
  P4 as I2S master (the amy/docs/arduino.md audio-in rig). CV via the
  AMYboard shell's I2C chips iff the GP8413 answers a probe at start.
  Ear-verified 2026-07-22: audio out + MIDI IN. **MIDI OUT verified
  2026-07-30 by LOOPBACK** — a DIN cable from the wing's OUT into its own
  IN, `midi.send` on one end and a `midi.add` subscriber on the other:
  `B0 01 4C` and `90 40 40` both came back byte for byte, so the P4's TX,
  the OUT circuit, the cable and the IN opto are all good. Unverified:
  PCM1808 audio-in, CV (calibration constants copied from S3, unchecked).

  **The loopback is the test to reach for, and it is worth knowing why.**
  Chasing this the other way — into a USB MIDI interface, reading the
  bytes off MIDI Monitor — burned two wrong theories. Every channel-voice
  status byte (`80`-`EF`) was arriving as `00` while data bytes and every
  system byte (`F0`-`FF`) came through untouched; sysex made the trip
  byte-perfect, including an `F0` whose leading bit pattern is identical
  to the `B0` that never survived. That rules out drive current, opto
  speed and every analog story at once, because nothing analog can
  distinguish two bytes that look the same on the wire. It also could not
  say whose fault it was, which is exactly what the loopback answers in
  one run: it removes the host, the interface and its parser from the
  path and leaves only the board. Reach for it FIRST next time.

  One thing to read correctly when you do: **realtime and sysex come back
  empty over the loopback and that is not a failure.** amy routes those
  away from `amy_event_midi_message_received`, so they never reach a
  `midi.add` subscriber — `F8` and `F0..F7` are exactly the two that DID
  reach the outside world, so between the two directions every message
  type is covered.

  **`tools/midi_bench.py` is the other half**, and reading the port from
  code rather than off a monitor window is the whole point of it: it
  drives the board over serial and watches CoreMIDI itself, both
  directions, every message class, and then drives midicontrol with
  injected touches so the chain from a finger on the glass to a CC on
  this Mac is one run. All green 2026-07-30 — `b0 01 7f` / `b0 01 00` off
  fader 1, `b0 11 4a` off knob 1, `b0 40 6f` after a reassignment. It
  needs python-rtmidi and pyserial in a venv; it is a bench tool, not a
  build dependency, and it says so when they are missing.

  **The fault that started all this never reproduced once the cables were
  re-seated and the port was read from code.** The readings that sent me
  chasing it — every channel-voice status byte arriving as `00`, system
  bytes and data clean — came off a monitor window. The AMYboard web
  editor (WebMIDI) holding the same interface was the leading suspect and
  **it has been tested and did not reproduce it**: the bench ran clean
  three times, once deliberately with the editor open. (Not conclusive —
  nobody confirmed the page had actually opened the port rather than
  merely being on screen.) So what is left is the cabling, which was
  re-seated between the failing reads and the passing ones, and no
  mechanism was ever established.

  The lesson that IS earned, and it is not about MIDI: **the failing
  reports all came through a human reading a window, and the first two
  fixes I proposed were resoldering.** Both cheap ways to remove the
  human — a device loopback, and reading the port from code — were
  available from the first message and would each have localised it in
  one run. Do those before theorising about the wire, and certainly
  before suggesting anyone touch an iron.
- **AMYBOARD_SHELL**: the full AMYboard with its S3 held in reset, P4 as
  I2S slave on the PCM9211's 512·fs clock. Ear-verified 2026-07-21.

tulip.py auto-starts AMY. Test: `import amy;
amy.send(synth=1, vel=1, note=60)`. `c_amy` is the C module (send_wire,
midi_in, cv_out/cv_in, set_cv_from_osc, limits); the frozen `amy` package
binds it. An APP should not send to a hardcoded synth number — see
`synth.py` above.

**FreeRTOS tick is 250 Hz (sdkconfig.surfer), and BOTH ends of the range
are wrong.** It was 1 kHz to work around amy, whose MIDI uart timeout was
`1/portTICK_PERIOD_MS` — integer-zero at MP's default 100 Hz, so the read
never blocked and the MIDI task busy-spun core 0 at priority MAX-2,
starving esp_timer (found as "parallax cpu reads 100%/14%"). amy fixed it
upstream (shorepine/amy#960 floors it at one tick; the obvious patch is
also wrong — `pdMS_TO_TICKS(1)` is `(1*100)/1000 == 0` at 100 Hz too).

But 1 kHz costs ~2 ms on EVERY frame, and 100 Hz breaks the AUDIO: a tick
is then 10 ms against what was then a 5.8 ms AMY block, so anything
pacing on ticks misses every block — ear-verified as clicking,
pitched-down output. Measured on the P4X, tick rate the only variable,
AT THE 256-SAMPLE BLOCK OF THE TIME (the block is 128 now, 2.9 ms, and
a 250 Hz tick is 4 ms — the same "tick longer than a block" relation
that failed at 100 Hz, so this table wants re-taking on the glass; see
"The block is 128 samples" under synth.py):

| | 1000 Hz | 250 Hz | 100 Hz | BENCH.md |
|---|---|---|---|---|
| bare `surfer.tick()`, no damage | 2472 us | 486 us | 518 us | — |
| compose 128x128 | 5157 | 1237 | 1261 | 1208 |
| compose 1024x600 | 22645 | 20382 | 20294 | 20109 |
| audio | clean | clean | **CLICKS** | — |

It is a CLIFF, not a gradient — 250 Hz measures the same as 100 Hz, and
only the 1 ms period is expensive. Mechanism still unknown, so 250 is
empirical: it is the lowest rate tested that keeps the audio, and it
costs nothing measurable. A fixed per-tick cost hits a frame-rate-LOCKED
game and a scrollview alike, which is why 1 kHz showed up as parallax at
~22 fps against its own 30 fps lock AND as slow gamma9001 scrolling.

Two process lessons from finding it, both of which cost real time:
sdkconfig defaults only apply to a FRESH build dir — after changing them
delete `build-*/sdkconfig` or the cached config silently wins — and that
applies to BISECTS: reusing one build dir across checkouts pins every
firmware to the FIRST checkout's config, which silently cleared surfer,
AMY, the drums partition and Voices in turn before the sdkconfig diff
exposed it. Diff the generated sdkconfig against the known-bad build
before believing any bisect verdict.

Build landmines documented in micropython.cmake, learned the hard way:
MP compiles usermod sources into TWO cmake targets in different
directory scopes, so per-file `set_source_files_properties` silently
diverges the copies (use wrapper TUs like `drivers/amy_i2s.c` instead),
and the elf-side compile does not inherit IDF's `ESP_PLATFORM` define
(set via INTERFACE definitions or amy compiles hollow and the link
fails with multiple definitions).
