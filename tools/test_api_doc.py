"""Every call docs/tulip5_api.md documents, actually executed.

Run by `make test-api`. A doc whose examples do not run is worse than no
doc — it is a doc you stop trusting, and then stop reading. Writing this
found two wrong signatures in the first draft, both of which read
perfectly plausibly: `node.hits()` is node-vs-node OVERLAP and not the
point test it looks like, and `image.bezier()` takes 3 or 4 (x, y)
POINTS rather than the flat coordinate list every other shape call
suggests.

TWO checks, because they fail in opposite directions:

  1. every module attribute the doc NAMES exists — read out of the
     markdown, so a call renamed or deleted out from under the doc shows
     up here with no effort;
  2. every call the doc SHOWS runs, which is hand-written below and has
     to be kept in step by hand. That is the honest cost of checking
     semantics rather than spelling.
"""
import os
import sys

import surfer


def _raise(msg):
    raise AssertionError(msg)


def _raises(fn):
    """True iff fn() raised — for the calls the doc promises REFUSE."""
    try:
        fn()
    except Exception:
        return True
    raise AssertionError("it was accepted")

# This runs as a SCRIPT, not under `import tulip`, so there is no host to
# have made a scene: without init() the node pool does not exist and the
# first UIScreen raises "node pool exhausted". And save_data writes a
# real file, so move somewhere disposable first -- a test must not write
# the USER's app data.
_repo = sys.argv[0].rsplit("/", 2)[0]
for _d in (_repo + "/build", _repo + "/build/apidata"):
    try:
        os.mkdir(_d)
    except OSError:
        pass
os.chdir(_repo + "/build/apidata")

import appdata
import appicon
import appshot
import art
import fs
import gate
import midi
import net
import prefs
import synth
import task
import ui
import wifi

surfer.init(ui.W, ui.H)


bad = []


def _png(data):
    """A PNG, or raise. `ok()` only sees exceptions, so an assertion in
    here is the only way a check can say the ANSWER was wrong rather
    than that the call did not throw."""
    if not data or data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG: %r" % (data[:8] if data else data,))
    return data


def _bad(why):
    raise ValueError(why)


def ok(what, fn):
    try:
        fn()
    except Exception as e:
        bad.append("%s -> %r" % (what, e))

scr = ui.UIScreen("apicheck")
W, H = ui.W, ui.APP_H

# --- nodes
ok("rgb", lambda: surfer.rgb(1, 2, 3))
ok("rect", lambda: scr.add(surfer.rect(0, 0, W, H, surfer.rgb(1, 2, 3))))
g = surfer.group(0, 0); ok("group.set_clip", lambda: g.set_clip(10, 10))
scr.add(g)
lbl = surfer.label("hi", 4, 4, surfer.rgb(9, 9, 9), ui.FONT_BIG)
scr.add(lbl)
ok("label.set_text", lambda: lbl.set_text("yo"))
ok("label .w", lambda: lbl.w)
# Chunky text: the doc's bake-and-scale example, run for real — and the
# bake must actually contain INK, since an empty transparent image is a
# perfectly plausible-looking failure.
_ti = surfer.text_image("BIG", surfer.rgb(255, 200, 40), ui.FONT_BIG)
_tm = memoryview(_ti)
ok("surfer.text_image bakes ink",
   lambda: ([None for y in range(_ti.h) for x in range(_ti.w)
             if _tm[y * _ti.stride + x * 4 + 3]] or 1/0) and None)
_ts = surfer.sprite(_ti, 0, 0)
ok("...and the sprite scales it", lambda: setattr(_ts, "scale", 4.0))
_ts.destroy()
_ti.destroy()
r2 = surfer.rect(0, 0, 4, 4, 0); scr.add(r2)
ok("rect.set_color", lambda: r2.set_color(surfer.rgb(2, 2, 2)))
ok("node.x_pos set", lambda: setattr(r2, "y_pos", 12))
ok("node.hidden set", lambda: setattr(r2, "hidden", True))
ok("node.damage", lambda: r2.damage())
ok("node.hits", lambda: r2.hits(g))
ok("node.on_touch", lambda: setattr(g, "on_touch", lambda p, x, y: None))
sv = surfer.scrollview(0, 0, 40, 40); scr.add(sv)

# --- images + shapes
img = surfer.image_new(32, 32, True)
ok("image .w/.h", lambda: (img.w, img.h))
ok("image.fill", lambda: img.fill(surfer.rgb(0, 0, 0)))
# COLOUR then an optional WIDTH, and these read the wrong way round
# until 2026-08-01: the doc had `(…, width, color)` and this test copied
# it. Both arguments are ints and the arity was legal, so every call
# RAN — `circle(cx, cy, r, 0, colour)` paints with paint 0 (black) and
# takes the colour as a stroke width. Executing a documented call proves
# it exists; it does not prove it means what the line above it says.
# Found because Tulip Friend followed the doc and drew a black square.
ok("image.line", lambda: img.line(0, 0, 10, 10, surfer.rgb(255, 0, 0), 2))
ok("image.lines", lambda: img.lines([(0, 0), (5, 5), (9, 2)], surfer.rgb(0, 255, 0), 1))
ok("image.circle", lambda: img.circle(16, 16, 6, surfer.rgb(0, 0, 255)))
ok("image.ellipse", lambda: img.ellipse(16, 16, 8, 4, surfer.rgb(9, 9, 9), 1))
ok("image.bezier", lambda: img.bezier([(0,0),(4,8),(12,8),(16,0)], surfer.rgb(1,1,1), 1))
img2 = surfer.image_new(8, 8)
ok("image.blit", lambda: img.blit(img2, 0, 0))
ok("image_new A8", lambda: surfer.image_new(8, 8, surfer.A8))
sp = surfer.sprite(img, 0, 0); scr.add(sp)
ok("sprite.set_src", lambda: sp.set_src(0, 0, 8, 8))
ok("sprite.scale", lambda: setattr(sp, "scale", 2.0))
ok("sprite.rot", lambda: setattr(sp, "rot", 90))
ok("sprite.mirror_x", lambda: setattr(sp, "mirror_x", True))
ok("sprite.opacity", lambda: setattr(sp, "opacity", 0.4))
ok("...reads back", lambda: 0.3 < sp.opacity < 0.5 or _raise("got %r" % sp.opacity))
ok("sprite.fade_out", lambda: sp.fade_out(300))
ok("sprite.fading", lambda: sp.fading or _raise("not fading"))
ok("sprite.fade_in", lambda: sp.fade_in(300))
ok("sprite.fade_to", lambda: sp.fade_to(0.4, 200))
ok("sprite.fade_cancel", lambda: sp.fade_cancel())
# a DIRECT write cancels a running fade -- the doc says so, and a tween
# that survived it would make `opacity = 1` in mid-fade silently do
# nothing, which is the whole reason the rule exists
ok("...and a direct write cancels a fade",
   lambda: (sp.fade_out(300), setattr(sp, "opacity", 1.0),
            sp.fading and _raise("fade survived a direct write"))[-1] is False
           or True)
# A GROUP RAISES. The doc promises this loudly, and a silent no-op here
# is exactly the failure that promise exists to prevent.
ok("a group refuses opacity",
   lambda: _raises(lambda: setattr(surfer.group(0, 0), "opacity", 0.5)))
ok("...and refuses fade_out",
   lambda: _raises(lambda: surfer.group(0, 0).fade_out(100)))
ok("a label fades", lambda: surfer.label("x", 0, 0, 0xffff).fade_out(200))
ok("sprite.tween x_pos", lambda: sp.tween("x_pos", 40, 200))
# 3.0, not 2.0: the doc set .scale = 2.0 above, and a tween whose
# from == to correctly lands at once and takes no slot
ok("sprite.tween scale + ease", lambda: sp.tween("scale", 3.0, 200, ease="out"))
ok("sprite.tween start=", lambda: sp.tween("y_pos", 9, 200, start=3))
ok("...several at once on one node",
   lambda: sp.tweening("x_pos") and sp.tweening("scale")
           or _raise("a second tween replaced the first"))
ok("sprite.tweening", lambda: sp.tweening())
ok("sprite.tween_cancel one", lambda: sp.tween_cancel("x_pos"))
ok("sprite.tween_cancel all", lambda: sp.tween_cancel())
ok("a group tweens a position", lambda: surfer.group(0, 0).tween("x_pos", 5, 10))
ok("...and refuses scale",
   lambda: _raises(lambda: surfer.group(0, 0).tween("scale", 2.0, 10)))
ok("rot cannot tween", lambda: _raises(lambda: sp.tween("rot", 90, 100)))
ok("an unknown ease is refused",
   lambda: _raises(lambda: sp.tween("x_pos", 1, 10, ease="bouncy")))
ok("layer", lambda: scr.add(surfer.layer(img, 0, 0, 16)))

# --- fonts + textgrid
ok("fonts()", lambda: surfer.fonts())
ok("fonts(True)", lambda: surfer.fonts(True))
f = surfer.font(ui.FONT_MONO)
ok("font cell", lambda: (f.cell_w, f.cell_h))
ok("widget_font", lambda: surfer.widget_font(ui.FONT_SMALL))
tg = surfer.textgrid(20, 4, surfer.rgb(9, 9, 9), surfer.rgb(0, 0, 0), ui.FONT_MONO)
scr.add(tg)
ok("set_cell", lambda: tg.set_cell(0, 0, "x", surfer.rgb(9, 9, 9), 0))
ok("set_cells", lambda: tg.set_cells(0, 1, "a run", surfer.rgb(9, 9, 9), 0))
ok("set_colors", lambda: tg.set_colors(surfer.rgb(9, 9, 9), 0))
ok("grid_scroll", lambda: tg.grid_scroll(1))
ok("scrollback", lambda: tg.scrollback(4))
ok("view/history", lambda: (tg.view(), tg.history()))

# --- widgets
b = surfer.button(0, 0, 80, 40, "label"); scr.add(b)
ok("button.label", lambda: setattr(b, "label", "other"))
ok("button.callback", lambda: setattr(b, "callback", lambda v: None))
cb = surfer.checkbox(0, 0); scr.add(cb)
ok("checkbox.value", lambda: setattr(cb, "value", True))
sl = surfer.slider(0, 0, 40, 200); scr.add(sl)
ok("slider.value", lambda: setattr(sl, "value", 0.5))
ok("slider.color", lambda: setattr(sl, "color", surfer.rgb(1, 2, 3)))
kn = surfer.knob(0, 0, 40); scr.add(kn)
ok("knob.value", lambda: setattr(kn, "value", 0.5))
dd = surfer.dropdown(0, 0, 90, ["a", "b"]); scr.add(dd)
ok("dropdown.value", lambda: setattr(dd, "value", 1))
ok("scrollbar", lambda: scr.add(surfer.scrollbar(0, 0, 100, True)))
ti = surfer.textinput(0, 0, 100, surfer.rgb(9, 9, 9), ui.FONT_MID); scr.add(ti)
ok("textinput.text", lambda: setattr(ti, "text", "hi"))
ok("textinput.mask", lambda: setattr(ti, "mask", "*"))
ok("textinput.focus", lambda: ti.focus(True))
ok("textinput.key", lambda: ti.key((surfer.KEY_TEXT, "a", False)))
ld = surfer.led(0, 0, surfer.rgb(255, 0, 0)); scr.add(ld)
ok("led.value", lambda: setattr(ld, "value", 0.5))
se = surfer.selector(0, 0, 4); scr.add(se)
ok("selector.value", lambda: setattr(se, "value", 2))
cp = surfer.colorpicker(0, 0, 100); scr.add(cp)
ok("colorpicker.value", lambda: setattr(cp, "value", surfer.rgb(1, 2, 3)))
ok("widget .node", lambda: setattr(sl.node, "hidden", False))

# --- input
ok("keys", lambda: surfer.keys())
ok("keys_held", lambda: surfer.keys_held())
ok("touches", lambda: surfer.touches())
ok("has_touch", lambda: surfer.has_touch())
ok("pad", lambda: [getattr(surfer.pad(0), n) for n in
                   ("up", "down", "left", "right", "a", "b", "x", "y",
                    "start", "select", "l", "r", "lx", "ly", "rx", "ry")])
ok("pad_keys", lambda: surfer.pad_keys(0))
ok("PadCursor", lambda: ui.PadCursor().poll())
ok("frame_rate", lambda: surfer.frame_rate(0))
ok("cpu", lambda: surfer.cpu())
ok("screen", lambda: surfer.screen())

# --- app model
ok("scr.app/name", lambda: (scr.app, scr.name))
ok("save_data", lambda: scr.save_data({"a": 1}))
ok("load_data", lambda: scr.load_data({}))
ok("retitle", lambda: scr.retitle("sub"))
ok("holds_quit_key", lambda: setattr(scr, "holds_quit_key", lambda: False))
# the screen timers — semantics are make test-timer's job; this is the
# doc's signatures, actually called
ok("scr.after", lambda: scr.after(500, lambda: None))
ok("scr.soon", lambda: scr.soon(lambda: None))
ok("scr.every+cancel", lambda: scr.every(1000, lambda: None).cancel())
ok("timer.active", lambda: scr.after(500, lambda: None).active)
ok("scr.cooldown", lambda: scr.cooldown("apicheck", 300))
ok("ui.current", lambda: ui.current())
ok("ui.apps", lambda: ui.apps())
ok("ui.available", lambda: ui.available())
ok("ui.modules", lambda: ui.modules())
ok("ui.is_app", lambda: ui.is_app("tracker"))
ok("appdata.path", lambda: appdata.path("apicheck"))
ok("appdata.apps", lambda: appdata.apps())
ok("appdata.forget", lambda: appdata.forget("apicheck"))

# --- an app's icon. `node` returns None where there is no atlas (a build
# that never ran the generator), which is not a failure — the check is
# that the call works, not that this checkout has art.
ok("appicon.SIZE", lambda: appicon.SIZE)
ok("appicon.have", lambda: appicon.have("solitaire"))
ok("appicon.node", lambda: appicon.node("solitaire", 8, 8))
ok("appicon.node default", lambda: appicon.node("nosuch", 8, 8, default=True))

# The multiline field, which is surfer's now rather than a textgrid with
# a caret drawn into it by hand.
_ta = surfer.textarea(0, 0, 200, 4, 0xffff, "ui12")
ok("surfer.textarea", lambda: _ta.rows == 4 or _bad("rows"))
ok("textarea.key", lambda: _ta.key((surfer.KEY_TEXT, "hi", False, False)))
ok("textarea.text", lambda: _ta.text == "hi" or _bad(repr(_ta.text)))
ok("textarea.lines", lambda: _ta.lines >= 1 or _bad("lines"))
ok("textarea.focus", lambda: _ta.focus(True))
ok("textarea.scroll_y", lambda: _ta.scroll_y == 0 or _bad("scroll"))

# The screenshot path, end to end and for real: a PNG has to come out
# with PNG's own first eight bytes on it, or every documented call above
# "returns bytes" and none of them returns a picture.
surfer.tick()
ok("surfer.fb_image", lambda: surfer.fb_image().destroy())
ok("surfer.fb_image region", lambda: surfer.fb_image(0, 0, 32, 24).destroy())
ok("appshot.capture", lambda: _png(appshot.capture()))
ok("appshot.capture scaled", lambda: _png(appshot.capture(max_w=64)))
ok("appshot.looks_like_app", lambda: appshot.looks_like_app("nosuchfolder"))
# ...and the one it must say NO to without running anything.
ok("appshot.looks_like_app on a file",
   lambda: appshot.looks_like_app("apicheck.py") and _bad("a file is an app"))

# --- sound
snd = synth.Group("apicheck")
sy = snd.Synth(polyphony=2, patch=1)
dr = snd.DrumSynth(kit=0)
os_ = snd.Oscs(4)
sq = snd.Seq(8)
ok("Synth.send", lambda: sy.send(note=60, vel=1))
ok("Synth.all_off", lambda: sy.all_off())
ok("Synth.set_level", lambda: sy.set_level(0.8))
# played from the jacks: the wire amy parses, both shapes, and the clear
ok("Synth.cv_gate", lambda: sy.cv_gate(gate_cv=2, pitch_cv=0))
ok("Synth.cv_gate drum", lambda: sy.cv_gate(gate_cv=2, pitch_cv=None, note=36))
ok("synth.cv_trigger_wires", lambda: 1 / 0
   if synth.cv_trigger_wires(sy.number)[0] != "2,2.5,1,i%dn36l1" % sy.number
   else None)
ok("Synth.cv_gate_off", lambda: (sy.cv_gate_off(),
                                 1 / 0 if sy.number in synth.cv_triggers() else None))
ok("DrumSynth.send", lambda: dr.send(note=36, vel=1))
ok("DrumSynth.set_kit", lambda: dr.set_kit(1))
ok("DrumSynth fold", lambda: 1/0 if synth.DrumSynth._fold(384) != 384
   or synth.DrumSynth._fold(0) != 384 or synth.DrumSynth._fold(1) != 385
   or synth.DrumSynth._fold(258) != 258 else None)
ok("Oscs.send", lambda: os_.send(0, wave=synth.amy.NOISE, freq=200))
ok("Oscs.off", lambda: os_.off(0))
ok("Oscs.all_off", lambda: os_.all_off())
ok("Seq.set", lambda: sq.set(0, tick=0, period=16, note=36, vel=1))
ok("Seq.oneshot", lambda: sq.oneshot(1, synth.seq_tick() + 48, note=36, vel=1))
ok("Seq.clear", lambda: sq.clear(0))
ok("Seq.clear_all", lambda: sq.clear_all())
_win = []
tk = snd.Ticks(lambda t0, t1: _win.append((t0, t1)), ahead=48)
ok("Group.Ticks", lambda: tk)
ok("Ticks window is in the future",
   lambda: (synth.tick_poll(),
            1 / 0 if _win and _win[0][0] <= synth.seq_tick() else None)[1])
ok("Ticks.mute/unmute", lambda: (tk.mute(), tk.unmute()))
ok("synth.tick_poll", lambda: synth.tick_poll())
ok("Ticks.release", lambda: tk.release())
ok("Group mute/unmute", lambda: (snd.mute(), snd.unmute()))
ok("synth.send", lambda: synth.send(volume=1.0))
ok("synth.tempo", lambda: synth.tempo())
ok("synth.adopt", lambda: synth.adopt(10))
ok("synth.report", lambda: synth.report())
ok("ticks/seq_tick", lambda: (synth.ticks_ms(), synth.seq_tick()))
ok("live/limits", lambda: (synth.live(), synth.limits()))
# Scheduling a SOUND EFFECT. soon() is checked for the property the doc
# promises rather than a value: strictly ahead of the clock, because an
# event written AT the current tick is silently dropped.
ok("synth.soon", lambda: 1 / 0 if synth.soon() <= synth.seq_tick()
   else None)
ok("synth.soon offset", lambda: 1 / 0
   if synth.soon(9) - synth.soon() != 9 else None)
ok("synth.ms_ticks", lambda: 1 / 0 if synth.ms_ticks(45) < 1 else None)
# reading a bus back off AMY. A rendered block has to have happened for
# the value to be current (amy applies messages at render time), so this
# checks the SHAPE rather than a level -- the level is what make
# test-synth asserts, where the clock is driven.
ok("synth.amy_state", lambda: 1 / 0
   if not isinstance(synth.amy_state(sy.number), list) else None)
ok("synth.bus_line", lambda: 1 / 0
   if not isinstance(synth.bus_line(sy.number), str) else None)
ok("synth.fx_level", lambda: synth.fx_level(sy.number))
ok("synth.patch", lambda: 1 / 0
   if synth.patch(dict(osc=0, wave=synth.amy.PCM, preset=3)) != "v0w7p3Z"
   else None)
# ...and the effect the doc shows, built and played through the group.
# SENT IMMEDIATELY here, not scheduled: `snd.release()` below happens a
# few lines later and long before a `soon()` tick would come round, so
# scheduled events would fire at a synth that no longer exists and amy
# would print `synth 19 not defined` four times into a passing test.
# The SCHEDULED form has its own coverage in make test-synth, which
# drives the clock rather than racing it.
_coin = synth.Synth(polyphony=1, tag=snd.name,
                    patch_string=synth.patch(
                        dict(osc=0, wave=synth.amy.PULSE),
                        dict(osc=0, bp0="0,1,40,0.6,90,0")))
ok("a sound effect plays", lambda: (_coin.send(note=83, vel=0.6),
                                    _coin.send(note=83, vel=0)))
ok("Group.release", lambda: snd.release())

# --- midi
_h = lambda m: None
ok("midi.add", lambda: midi.add(_h))
ok("midi.cc_bytes", lambda: midi.cc_bytes(74, 100, chan=1))
ok("midi.send", lambda: midi.send(midi.cc_bytes(74, 100, 1)))
ok("midi.inject", lambda: midi.inject(midi.cc_bytes(74, 100, 1)))
ok("midi.poll", lambda: midi.poll())
ok("midi.remove", lambda: midi.remove(_h))
ok("midi.Message", lambda: (midi.Message(b"\xb0\x01\x40").cc,
                            midi.Message(b"\x90\x40\x40").note))

# --- fs / prefs
ok("fs.root", lambda: fs.root())
ok("fs.exists", lambda: fs.exists("."))
ok("fs.sync", lambda: fs.sync())
ok("prefs.get/all", lambda: (prefs.get("volume"), prefs.all()))


# --- slow work
task.reset()
ok("task.after", lambda: task.after(0, lambda: None))
ok("task.soon", lambda: task.soon(lambda: None))
_h = task.every(1000, lambda: False)
ok("task.every/cancel", lambda: task.cancel(_h))
ok("task.wait is yieldable",
   lambda: (task.wait(1).done(), task.wait(1).value()))
ok("task.pending", lambda: task.pending())


def _demo():
    yield task.wait(1)
    return 1


_t = task.run(_demo())
ok("task.run/then", lambda: _t.then(lambda r: None))
ok("task.poll", lambda: task.poll())
task.reset()

# --- the World kv store. Stood-in offline (test-clock's rule: a test
# that reaches the internet fails on a train), which is ALSO the
# documented contract worth proving — offline, both calls answer their
# callback immediately, before the call even returns.
import worldnet                                     # noqa: E402
_off = worldnet._offline
worldnet._offline = lambda: True
_kv = []
ok("scr.kv_get", lambda: scr.kv_get("high_scores",
                                    done=lambda v, e: _kv.append((v, e))))
ok("scr.kv_set", lambda: scr.kv_set("high_scores", {"a": 1},
                                    done=lambda e: _kv.append(e)))
# kv_get is offline; kv_set never got that far — no token in this
# harness, and "not signed in" is checked first, with no round trip.
if _kv != [(None, "not connected"), "not signed in"]:
    bad.append("kv did not fast-fail: %r" % (_kv,))
worldnet._offline = _off
ok("ui.world_user", lambda: ui.world_user())
# world_login/open_settings DEFER an app start through task.soon; the
# ask and the timer are both taken back so nothing fires later.
ok("ui.world_login", lambda: ui.world_login())
ok("ui.open_settings", lambda: ui.open_settings())
ui.settings_page_asked()
task.reset()

# --- wifi (no radio on the desktop: every call is a documented no-op)
ok("wifi.supported", lambda: wifi.supported())
ok("wifi.scan", lambda: wifi.scan())
ok("wifi.status/ip/error",
   lambda: (wifi.status(), wifi.ip(), wifi.error()))
ok("wifi.poll", lambda: wifi.poll())
ok("wifi.forget", lambda: wifi.forget())

# --- net. A bad scheme fails synchronously, which is the one path that
# needs no network to exercise; the real fetch is covered on hardware.
_r = net.get("ftp://nope")
ok("net.get returns a Request", lambda: _r.done() and _r.error)
ok("net Request surface",
   lambda: (_r.ok, _r.status, _r.text, _r.headers, _r.value(), repr(_r)))
ok("net.get done= callback", lambda: net.get("ftp://nope", done=lambda r: None))
ok("net.post", lambda: net.post("ftp://nope", body=b"x"))
ok("net.poll", lambda: net.poll())
ok("net.pending", lambda: net.pending())

# ---- and every name the doc mentions, read out of the markdown itself
DOC = sys.argv[1] if len(sys.argv) > 1 else "docs/tulip5_api.md"
md = ""
try:
    md = open(DOC).read()
except OSError as e:
    bad.append("cannot read %s (%r)" % (DOC, e))
mods = {"surfer": surfer, "ui": ui, "synth": synth, "midi": midi,
        "appdata": appdata, "appshot": appshot, "art": art, "fs": fs,
        "gate": gate,
        "prefs": prefs, "task": task, "net": net, "wifi": wifi}
# MicroPython's `re` is the minimal one and has no findall, so scan by
# hand. Note str has isalpha and isdigit but NOT isalnum here.
SKIP = ("py", "c", "h", "md")      # ...the doc talks about ui.py as a FILE


def _ident(s, i):
    j = i
    while j < len(s) and (s[j].isalpha() or s[j].isdigit() or s[j] == "_"):
        j += 1
    return s[i:j], j


named = 0
for m in mods:
    i = 0
    while True:
        i = md.find(m + ".", i)
        if i < 0:
            break
        before = md[i - 1] if i else " "
        if before.isalpha() or before.isdigit() or before in "._":
            i += 1
            continue
        attr, i = _ident(md, i + len(m) + 1)
        if not attr or attr in SKIP:
            continue
        named += 1
        if not hasattr(mods[m], attr):
            bad.append("doc names %s.%s, which does not exist" % (m, attr))
print("  %d module names checked against the doc" % named)

print()
if bad:
    print("BROKEN: %d" % len(bad))
    for x in bad:
        print("  " + x)
    sys.exit(1)
print("API DOC OK - every documented call runs, every name exists")
