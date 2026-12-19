# hwtest -- the factory test for a Tulip 2 board.
#
# One page per piece of hardware, down the left, each with a green or red
# dot once it has been judged. A test that can grade itself does: the
# LOOPBACKS (line out -> line in, gate out -> gate in, CV out -> CV in,
# MIDI out -> MIDI in) drive one jack and read the other, so a factory
# with a handful of patch cables and no audio equipment can still prove
# every analog path. What only a person can judge -- colours, a dead
# pixel, how a tone sounds -- gets PASS and FAIL buttons.
#
# The results persist (appdata), and the Report page writes them to the
# SD card and to the serial console, keyed by the chip's unique id, so a
# batch of boards leaves a file per board behind it.
#
# docs/hardware/elecrow_factory_test.md is the operator's side of this:
# what to plug where, and what a pass looks like.
import os
import sys
import time

import surfer

import synth
import ui

W, H = ui.W, ui.APP_H
F = ui.fit        # a length from the 1024x546 layout, on this screen

BG = surfer.rgb(18, 20, 28)
SIDE = surfer.rgb(30, 34, 46)
SEL = surfer.rgb(52, 60, 84)
INK = surfer.rgb(232, 236, 244)
DIM = surfer.rgb(140, 148, 168)
GOOD = surfer.rgb(70, 210, 110)
BAD = surfer.rgb(235, 70, 60)
NONE = surfer.rgb(80, 86, 100)
BUSY = surfer.rgb(240, 190, 60)

SIDE_W = F(220)
ROW_H = F(37)
PX = SIDE_W + F(14)          # the page's left edge
PW = W - PX - F(12)
BTN_H = F(40)

# I2C addresses this board should answer at, and what each one is
I2C_WANT = {0x40: "PCM9211 audio codec", 0x48: "ADS1015 CV in",
            0x58: "GP8413 CV out"}
I2C_TOUCH = {0x5D: "GT911 touch", 0x14: "GT911/GT9271 touch"}

CV_POINTS = (-4.0, -2.0, 0.0, 2.0, 4.0)
CV_TOL = 0.25                # volts, loopback through two converters
GATE_PULSES = 20
AUDIO_MIN = 0.03             # a driven input channel must reach this peak
AUDIO_XTALK = 0.25           # the other channel may carry this fraction
AUDIO_NOISE = 0.02           # input peak with nothing playing

snd = synth.Group("hwtest")


def _try(fn, *args):
    try:
        return fn(*args)
    except Exception:
        return None


def _c(name):
    try:
        return __import__(name)
    except ImportError:
        return None


c_amy = _c("c_amy")
c_panel = _c("c_panel")
c_usb = _c("c_usb")


def chip_id():
    try:
        import machine
        return "".join("%02x" % b for b in machine.unique_id())
    except Exception:
        return "desktop"


class Page:
    """One test. `key` names its result; `auto` is a generator method
    the app steps a frame at a time (yield = milliseconds to wait)."""
    key = ""
    title = ""
    help = ()
    manual = True             # does it have PASS / FAIL buttons?

    def __init__(self, app):
        self.app = app
        self.g = surfer.group(PX, 0)
        self.g.add(surfer.label(self.title, 0, F(12), INK, ui.FONT_BIG))
        y = F(56)
        for line in self.help:
            self.g.add(surfer.label(line, 0, y, DIM, ui.FONT_SMALL))
            y += F(20)
        self.top = y + F(10)
        self.buttons_y = H - BTN_H - F(10)
        self.status = surfer.label("", 0, self.buttons_y - F(30), INK,
                                   ui.FONT_MID)
        self.g.add(self.status)
        x = 0
        if hasattr(self, "auto"):
            self.button(x, self.buttons_y, F(170), "Run test",
                        lambda: app.run(self))
            x += F(184)
        if self.manual:
            self.button(x, self.buttons_y, F(110), "PASS",
                        lambda: app.judge(self.key, True, "operator"))
            self.button(x + F(124), self.buttons_y, F(110), "FAIL",
                        lambda: app.judge(self.key, False, "operator"))
        self.build()

    def button(self, x, y, w, text, fn):
        b = surfer.button(x, y, w, BTN_H, text)
        b.callback = lambda _v: self.app.todo.append(fn)
        self.g.add(b)
        return b

    def line(self, x, y, text="", color=INK, font=None):
        lb = surfer.label(text, x, y, color, font or ui.FONT_MID)
        self.g.add(lb)
        return lb

    def say(self, text):
        self.status.set_text(text)

    def build(self):
        pass

    def enter(self):
        pass

    def leave(self):
        pass

    def tick(self, n):
        pass


# ---------------------------------------------------------------- info

class Info(Page):
    key, title = "info", "Board"
    help = ("What this board says about itself. Write the chip id on the "
            "board's label.",)
    manual = False

    def build(self):
        self.lines = [self.line(0, self.top + i * F(28)) for i in range(9)]

    def enter(self):
        rows = []
        board = "desktop"
        if c_amy and hasattr(c_amy, "pins"):
            board = c_amy.pins().get("board", "?")
        rows.append("board: %s" % board)
        try:
            import build_info
            rows.append("firmware: %s  (%s)" % (
                getattr(build_info, "VERSION", "?"),
                getattr(build_info, "COMMIT", "?")))
        except ImportError:
            rows.append("firmware: unknown build")
        rows.append("chip id: %s" % chip_id())
        panel = _try(c_panel.size) if c_panel else None
        rows.append("screen: %dx%d framebuffer%s" % (
            ui.W, ui.H, "" if panel is None else
            ", panel reports %dx%d" % tuple(panel[:2])))
        mac = None
        try:
            import network
            mac = network.WLAN(network.STA_IF).config("mac")
        except Exception:
            pass
        rows.append("wifi mac: %s" % (":".join("%02x" % b for b in mac)
                                      if mac else "-"))
        try:
            import esp
            rows.append("flash: %d MB" % (esp.flash_size() // (1 << 20)))
        except Exception:
            pass
        try:
            import gc
            gc.collect()
            rows.append("python heap free: %d KB" % (gc.mem_free() // 1024))
        except Exception:
            pass
        cv = _try(c_amy.cv_present) if c_amy and hasattr(c_amy, "cv_present") \
            else None
        rows.append("CV chips: %s" % ("-" if cv is None else
                                      "DAC %s, ADC %s" % (
                                          "ok" if cv[0] else "MISSING",
                                          "ok" if cv[1] else "MISSING")))
        for lb, t in zip(self.lines, rows + [""] * 9):
            lb.set_text(t)
        ok = (ui.W, ui.H) == (1024, 600) and board == "ELECROW_V1"
        self.app.judge(self.key, ok, "%s %dx%d" % (board, ui.W, ui.H))
        self.say("ok" if ok else "expected ELECROW_V1 at 1024x600")


# -------------------------------------------------------------- screen

def _patterns():
    return ("red", "green", "blue", "white", "black", "ramps", "bars", "grid")


class Screen(Page):
    key, title = "screen", "Screen"
    help = ("Shows full-screen colours, then ramps, colour bars and a grid.",
            "Tap anywhere to go to the next one. Look for dead or stuck "
            "pixels on red,",
            "green, blue, white and black; smooth ramps with no bands or "
            "missing colours;",
            "and a white 1-pixel border on all four edges of the grid "
            "page.",
            "Then judge the backlight at each brightness.")

    def build(self):
        y = self.top + F(10)
        self.button(0, y, F(260), "Show test patterns", self.app.show_patterns)
        y += F(64)
        self.line(0, y + F(10), "Backlight:", DIM)
        for i, (lab, v) in enumerate((("10%", 0.1), ("50%", 0.5),
                                      ("100%", 1.0))):
            self.button(F(120) + i * F(110), y, F(96), lab,
                        lambda v=v: self.bright(v))
        self.now = self.line(F(470), y + F(10), "", DIM)

    def bright(self, v):
        if c_panel and hasattr(c_panel, "brightness"):
            got = c_panel.brightness(v)
            self.now.set_text("set %d%%" % int(got * 100 + 0.5))
        else:
            self.now.set_text("no backlight control on this build")

    def leave(self):
        if c_panel and hasattr(c_panel, "brightness"):
            c_panel.brightness(1.0)


class Patterns:
    """The full-screen overlay: one image repainted per pattern."""

    def __init__(self, app):
        self.app = app
        self.i = 0
        self.img = surfer.image_new(ui.W, ui.H)
        self.g = surfer.group(0, 0)
        self.g.set_clip(ui.W, ui.H)
        self.spr = surfer.sprite(self.img, 0, 0)
        self.g.add(self.spr)
        self.cap = surfer.label("", F(40), F(40), INK, ui.FONT_BIG)
        self.g.add(self.cap)
        self.g.on_touch = self.touch
        surfer.screen().add(self.g)
        self.paint()

    def touch(self, phase, _x, _y):
        if phase == surfer.TOUCH_UP:
            self.app.todo.append(self.next)

    def next(self):
        self.i += 1
        if self.i >= len(_patterns()):
            self.close()
            self.app.overlay = None
            self.app.pages[self.app.cur].say("Now press PASS or FAIL.")
        else:
            self.paint()

    def close(self):
        self.g.destroy()
        self.img.destroy()

    def paint(self):
        img, w, h = self.img, ui.W, ui.H
        name = _patterns()[self.i]
        cap = ""
        solid = {"red": (255, 0, 0), "green": (0, 255, 0),
                 "blue": (0, 0, 255), "white": (255, 255, 255),
                 "black": (0, 0, 0)}
        if name in solid:
            img.fill(surfer.rgb(*solid[name]))
        elif name == "ramps":
            band = h // 4
            for x in range(w):
                v = x * 255 // (w - 1)
                for k, c in enumerate(((v, v, v), (v, 0, 0), (0, v, 0),
                                       (0, 0, v))):
                    img.fill(surfer.rgb(*c), x, k * band, 1, band)
        elif name == "bars":
            cols = ((255, 255, 255), (255, 255, 0), (0, 255, 255),
                    (0, 255, 0), (255, 0, 255), (255, 0, 0), (0, 0, 255),
                    (0, 0, 0))
            bw = w // len(cols)
            for k, c in enumerate(cols):
                img.fill(surfer.rgb(*c), k * bw, 0, w - k * bw, h)
        else:
            img.fill(surfer.rgb(0, 0, 0))
            grey = surfer.rgb(70, 70, 70)
            for x in range(0, w, 64):
                img.fill(grey, x, 0, 1, h)
            for y in range(0, h, 64):
                img.fill(grey, 0, y, w, 1)
            white = surfer.rgb(255, 255, 255)
            img.fill(white, 0, 0, w, 1)
            img.fill(white, 0, h - 1, w, 1)
            img.fill(white, 0, 0, 1, h)
            img.fill(white, w - 1, 0, 1, h)
            cap = "%d x %d   - a white line on every edge" % (w, h)
        img.flush()
        self.spr.damage()
        self.cap.set_text(cap)


# --------------------------------------------------------------- touch

TOUCH_BOX = F(90)


class Touch(Page):
    key, title = "touch", "Touchscreen"
    help = ("Tap every square, right into the corners. Then put five "
            "fingers on the",
            "screen at once: each finger gets a dot. Press done when "
            "finished.",)
    manual = False

    def build(self):
        self.button(0, self.top + F(10), F(260), "Start touch test",
                    self.app.show_touch)


class TouchOverlay:
    def __init__(self, app):
        self.app = app
        w, h, b = ui.W, ui.H, TOUCH_BOX
        self.g = surfer.group(0, 0)
        self.g.set_clip(w, h)
        self.g.add(surfer.rect(0, 0, w, h, BG))
        self.boxes = []
        for fy in (0, 0.5, 1):
            for fx in (0, 0.5, 1):
                x, y = int((w - b) * fx), int((h - b) * fy)
                if (fx, fy) == (0.5, 0.5):
                    continue            # the middle holds the readout
                r = surfer.rect(x, y, b, b, BAD)
                self.g.add(r)
                self.boxes.append([x, y, r, False])
        self.info = surfer.label("", w // 2 - F(200), h // 2 - F(60), INK,
                                 ui.FONT_MID)
        self.g.add(self.info)
        self.dots = []
        for _ in range(10):
            d = surfer.rect(0, 0, F(24), F(24), BUSY)
            d.hidden = True
            self.g.add(d)
            self.dots.append(d)
        done = surfer.button(w // 2 - F(70), h // 2 + F(10), F(140), F(48),
                             "done")
        done.callback = lambda _v: app.todo.append(self.finish)
        self.g.add(done)
        self.g.on_touch = lambda *_a: None
        surfer.screen().add(self.g)
        self.most = 0

    def tick(self):
        ts = surfer.touches()
        self.most = max(self.most, len(ts))
        for i, d in enumerate(self.dots):
            if i < len(ts):
                d.x_pos, d.y_pos = ts[i][1] - F(12), ts[i][2] - F(12)
                d.hidden = False
            else:
                d.hidden = True
        for bx in self.boxes:
            if bx[3]:
                continue
            for _id, x, y in ts:
                if bx[0] <= x < bx[0] + TOUCH_BOX and \
                        bx[1] <= y < bx[1] + TOUCH_BOX:
                    bx[3] = True
                    bx[2].set_color(GOOD)
        left = sum(1 for bx in self.boxes if not bx[3])
        self.info.set_text("squares left: %d    fingers now: %d   most: %d"
                           % (left, len(ts), self.most))

    def finish(self):
        left = sum(1 for bx in self.boxes if not bx[3])
        ok = left == 0 and self.most >= 5
        note = "corners %s, max fingers %d" % (
            "ok" if left == 0 else "%d missed" % left, self.most)
        self.g.destroy()
        self.app.overlay = None
        self.app.judge("touch", ok, note)
        self.app.pages[self.app.cur].say(note)


# --------------------------------------------------------------- audio

class Audio(Page):
    key, title = "audio", "Audio in / out"
    help = ("LISTEN: headphones or a speaker on LINE OUT. Left tone is "
            "low (440 Hz),",
            "right tone is high (660 Hz). Check each is only on its own "
            "side, and clean.",
            "LOOPBACK: a STEREO (TRS) cable from LINE OUT to LINE IN, "
            "then Run test.",
            "The meters below show what LINE IN hears, live.")

    def build(self):
        y = self.top + F(10)
        self.button(0, y, F(150), "Left tone", lambda: self.tone(0))
        self.button(F(164), y, F(150), "Right tone", lambda: self.tone(1))
        self.button(F(328), y, F(110), "Stop", self.quiet)
        self.meter = self.line(0, y + F(70), "")
        self.osc = None

    def oscs(self):
        if self.osc is None:
            self.osc = snd.Oscs(2)
        return self.osc

    def tone(self, ch):
        self.quiet()
        o = self.oscs()
        o.send(ch, wave=synth.amy.SINE, freq=(440, 660)[ch],
               pan=float(ch), vel=1)
        self.say(("left", "right")[ch] + " tone playing")

    def quiet(self):
        if self.osc is not None:
            self.osc.off(0)
            self.osc.off(1)

    def enter(self):
        if c_amy and hasattr(c_amy, "tap_source"):
            c_amy.tap_source(1)
            c_amy.levels()

    def leave(self):
        self.quiet()
        if c_amy and hasattr(c_amy, "tap_source"):
            c_amy.tap_source(0)

    def tick(self, n):
        if n % 6 == 0 and c_amy and not self.app.job and \
                hasattr(c_amy, "tap_source") and c_amy.tap_source() == 1:
            lv = c_amy.levels()
            self.meter.set_text("LINE IN   L %.3f   R %.3f" % lv)

    def peaks(self, src, ms):
        c_amy.tap_source(src)
        c_amy.levels()
        yield ms
        return c_amy.levels()

    def auto(self):
        if not (c_amy and hasattr(c_amy, "tap_source")):
            return False, "no audio tap on this build"
        self.quiet()
        yield 200
        noise = yield from self.peaks(1, 400)
        got = []
        for ch in (0, 1):
            self.tone(ch)
            yield 200
            out = yield from self.peaks(0, 300)     # where AMY put it
            inn = yield from self.peaks(1, 400)     # where it came back
            self.quiet()
            yield 150
            side = 0 if out[0] >= out[1] else 1
            got.append((side, inn))
        c_amy.tap_source(1)
        bad = []
        if max(noise) > AUDIO_NOISE:
            bad.append("noisy input %.3f" % max(noise))
        for ch, (side, inn) in enumerate(got):
            name = ("left", "right")[ch]
            if side != ch:
                bad.append("%s tone came out on the other side" % name)
            hit, other = inn[ch], inn[1 - ch]
            if hit < AUDIO_MIN:
                bad.append("%s: nothing at LINE IN (%.3f)" % (name, hit))
            elif other > hit * AUDIO_XTALK:
                bad.append("%s leaks to the other side (%.3f/%.3f)"
                           % (name, other, hit))
        note = "L %.3f/%.3f  R %.3f/%.3f  noise %.3f" % (
            got[0][1][0], got[0][1][1], got[1][1][1], got[1][1][0],
            max(noise))
        return not bad, "; ".join(bad) or note


# ---------------------------------------------------------------- gate

class Gate(Page):
    key, title = "gate", "Gate in / out"
    help = ("A patch cable from GATE OUT to GATE IN, then Run test.",
            "With a multimeter: Gate on puts about +5 V on GATE OUT's tip, "
            "Gate off 0 V.",
            "Test it once with a MONO cable as well: the signal must be on "
            "the TIP.")

    def build(self):
        y = self.top + F(10)
        self.button(0, y, F(150), "Gate on", lambda: self.set(True))
        self.button(F(164), y, F(150), "Gate off", lambda: self.set(False))
        self.live = self.line(0, y + F(70), "")
        self.gate = _c("gate")

    def set(self, on):
        if self.gate:
            try:
                self.gate.out(on)
                self.say("gate out " + ("ON" if on else "off"))
            except Exception as e:
                self.say("no gate: %s" % e)

    def tick(self, n):
        if n % 4 or not self.gate:
            return
        try:
            self.live.set_text("GATE IN: %s    edges counted: %d" % (
                "HIGH" if self.gate.read() else "low",
                self.gate.edges()[0]))
        except Exception as e:
            self.live.set_text("no gate on this build (%s)" % e)

    def leave(self):
        self.set(False)

    def auto(self):
        g = self.gate
        if not g:
            return False, "no gate module"
        try:
            g.out(False)
        except Exception as e:
            return False, "no gate on this build: %s" % e
        yield 60
        low = g.read()
        g.out(True)
        yield 60
        high = g.read()
        g.out(False)
        yield 60
        e0 = g.edges()[0]
        for _ in range(GATE_PULSES):
            g.pulse(5)
            yield 25
        yield 80
        n = g.edges()[0] - e0
        bad = []
        if low:
            bad.append("reads HIGH with gate out off")
        if not high:
            bad.append("reads low with gate out on")
        if n != GATE_PULSES:
            bad.append("%d of %d pulses arrived" % (n, GATE_PULSES))
        return not bad, "; ".join(bad) or "%d/%d pulses" % (n, GATE_PULSES)


# ------------------------------------------------------------------ cv

class CV(Page):
    key, title = "cv", "CV in / out"
    help = ("CV OUT 1 -> CV IN 1 with a patch cable. CV OUT 2 -> CV IN 2 "
            "on the inside",
            "header H1, with one jumper wire. Then Run test (checks -4 to "
            "+4 V on both).",
            "With a multimeter, the buttons hold both CV outs at a voltage. "
            "Expect it",
            "within 0.1 V. CV IN reads -5 to +5 V; beyond that it "
            "stays at the end.",
            "Test once with a MONO cable as well: the signal must be on the "
            "TIP.")

    def build(self):
        y = self.top + F(10)
        for i, v in enumerate((-10, -5, 0, 5, 10)):
            self.button(i * F(112), y, F(100), "%+d V" % v if v else "0 V",
                        lambda v=v: self.hold(v))
        self.live = self.line(0, y + F(70), "")

    def hold(self, v):
        try:
            import tulip
            tulip.cv_out(v, 0)
            tulip.cv_out(v, 1)
            self.say("both CV outs at %+.1f V" % v)
        except Exception as e:
            self.say("no CV: %s" % e)

    def read(self, ch):
        import tulip
        return tulip.cv_in(ch)

    def tick(self, n):
        if n % 6 or self.app.job:
            return
        try:
            self.live.set_text("CV IN 1: %+.2f V    CV IN 2: %+.2f V" % (
                self.read(0), self.read(1)))
        except Exception as e:
            self.live.set_text("no CV on this build (%s)" % e)

    def leave(self):
        self.hold(0)

    def auto(self):
        try:
            import tulip
            tulip.cv_out(0, 0)
        except Exception as e:
            return False, "no CV: %s" % e
        worst = [0.0, 0.0]
        bad = []
        for ch in (0, 1):
            for v in CV_POINTS:
                tulip.cv_out(v, ch)
                yield 150
                acc = 0.0
                for _ in range(4):
                    acc += self.read(ch)
                    yield 20
                err = acc / 4 - v
                worst[ch] = max(worst[ch], abs(err))
                if abs(err) > CV_TOL:
                    bad.append("ch%d %+.0fV read %+.2f" % (ch + 1, v,
                                                           acc / 4))
            tulip.cv_out(0, ch)
        note = "worst error ch1 %.2f V, ch2 %.2f V" % tuple(worst)
        return not bad, ("; ".join(bad[:4]) + " - " if bad else "") + note


# ---------------------------------------------------------------- midi

class Midi(Page):
    key, title = "midi", "MIDI in / out"
    help = ("A STEREO (TRS) cable from MIDI OUT to MIDI IN, then Run test.",
            "Also: a MIDI keyboard into MIDI IN (with a TRS type A "
            "adapter) shows its",
            "notes below; MIDI OUT into a synth plays a note on Send note.")

    def build(self):
        y = self.top + F(10)
        self.button(0, y, F(180), "Send note", self.send_note)
        self.log = [self.line(0, y + F(64) + i * F(24), "", DIM, ui.FONT_SMALL)
                    for i in range(8)]
        self.got = []
        self.shown = []
        self.midi = _c("midi")

    def hear(self, m):
        self.got.append(bytes(m.data))
        self.shown = ([repr(m)] + self.shown)[:8]
        for lb, t in zip(self.log, self.shown):
            lb.set_text(t)

    def enter(self):
        if self.midi:
            self.midi.add(self.hear)

    def leave(self):
        if self.midi:
            self.midi.remove(self.hear)

    def send_note(self):
        if self.midi:
            self.midi.send(bytes((0x90, 60, 100)))
            self.app.ui.after(300, self.midi.send, bytes((0x80, 60, 0)))
            self.say("sent note 60 on channel 1")

    def auto(self):
        if not self.midi:
            return False, "no midi module"
        want = [bytes((0x90, 60, 100)), bytes((0xB0, 7, 64)),
                bytes((0xC0, 5)), bytes((0x80, 60, 0))]
        self.got = []
        for m in want:
            if not self.midi.send(m):
                return False, "MIDI out is not available on this build"
            yield 40
        yield 300
        got = [g for g in self.got if g[0] & 0xF0 != 0xF0]
        # a note-off may come back as a note-on with velocity 0
        norm = [bytes((0x80, g[1], 0)) if g[0] == 0x90 and g[2] == 0 else g
                for g in got]
        if norm == want:
            return True, "4/4 messages came back"
        return False, "sent 4, got %d: %s" % (
            len(got), " | ".join(" ".join("%02x" % b for b in g)
                                 for g in got[:4]))


# ----------------------------------------------------------- usb host

class UsbHost(Page):
    key, title = "usbhost", "USB keyboard and mouse"
    help = ("Plug a USB keyboard and a USB mouse into the USB host ports. "
            "Try each port",
            "(both USB-C host ports, and ports 3 and 4 on header H2). Type "
            "some letters,",
            "move the mouse, and click left and right. It passes by itself "
            "when all are seen.")
    manual = False

    def build(self):
        y = self.top
        self.devs = [self.line(0, y + i * F(24), "", DIM, ui.FONT_SMALL)
                     for i in range(5)]
        y += 5 * F(24) + F(16)
        self.typed = self.line(0, y, "typed: ")
        self.mouse = self.line(0, y + F(34), "mouse: none")
        self.pad = self.line(0, y + F(68), "gamepad: -")
        self.text = ""
        self.clicks = 0

    def enter(self):
        self.text = ""
        self.clicks = 0

    def keys(self, ks):
        for kind, text, _shift, _ctrl in ks:
            if kind == surfer.KEY_TEXT and text >= " ":
                self.text = (self.text + text)[-40:]
            elif kind == surfer.KEY_BACKSPACE:
                self.text = self.text[:-1]
        self.typed.set_text("typed: " + self.text + "_")

    def tick(self, n):
        m = _try(c_panel.mouse) if c_panel and hasattr(c_panel, "mouse") \
            else None
        if m:
            self.clicks |= m[2] & 3
            self.mouse.set_text("mouse: %d, %d   buttons %s   seen: %s%s" % (
                m[0], m[1], bin(m[2]), "L" if self.clicks & 1 else "-",
                "R" if self.clicks & 2 else "-"))
        p = surfer.pad(0)
        held = [a for a in ("up", "down", "left", "right", "a", "b", "x",
                            "y", "start", "select") if getattr(p, a)]
        self.pad.set_text("gamepad: " + (" ".join(held) or "-"))
        if n % 30 == 0:
            rows = _try(c_usb.host) if c_usb and hasattr(c_usb, "host") \
                else None
            rows = rows or []
            for i, lb in enumerate(self.devs):
                if i < len(rows):
                    r = rows[i]
                    lb.set_text("%s  %04x:%04x  addr %d  %s" % r)
                elif i == 0:
                    lb.set_text("no USB devices on the host port")
                else:
                    lb.set_text("")
        if self.text and self.clicks == 3 and \
                self.app.results.get(self.key, (None,))[0] is not True:
            self.app.judge(self.key, True, "keyboard typed, mouse L+R")
            self.say("keyboard and mouse ok")


# --------------------------------------------------------- usb device

class UsbDev(Page):
    key, title = "usbdev", "USB to a computer"
    help = ("Connect the USB2.0 port to a computer. It passes when the "
            "computer sees",
            "the Tulip at high speed. The computer should list a 'Tulip 2' "
            "sound device",
            "(2 in, 2 out), Tulip 2 MIDI ports and a serial port.",
            "The UART0 port (CH340) is checked separately: see the test "
            "document.")
    manual = False

    def build(self):
        self.live = self.line(0, self.top + F(10), "")

    def tick(self, n):
        if n % 15:
            return
        st = _try(c_usb.status) if c_usb and hasattr(c_usb, "status") \
            else None
        if st is None:
            self.live.set_text("no USB device stack on this build")
            return
        self.live.set_text("connected: %s   speed: %s   serial open: %s   "
                           "midi: %s" % (st.get("mounted"), st.get("speed"),
                                         st.get("cdc"), st.get("midi")))
        if st.get("mounted") and st.get("speed") == "high" and \
                self.app.results.get(self.key, (None,))[0] is not True:
            self.app.judge(self.key, True, "high speed")
            self.say("computer connected at high speed")


# ------------------------------------------------------------- micro SD

class SD(Page):
    key, title = "sd", "microSD card"
    help = ("Put a FAT32 microSD card in the slot, then Run test. It "
            "writes 1 MB,",
            "reads it back, checks it and deletes it.")
    manual = False

    def auto(self):
        try:
            import sd
        except ImportError:
            return False, "no sd module on this build"
        if not sd.mounted():
            _try(sd.mount)
            yield 100
        if not sd.mounted():
            return False, "no card found"
        total, free = sd.info()
        path = sd.path() + "/hwtest.bin"
        chunk = bytes(range(256)) * 64          # 16 KB
        t0 = time.ticks_ms()
        with open(path, "wb") as f:
            for i in range(64):
                f.write(chunk)
        t1 = time.ticks_ms()
        yield 10
        ok = True
        with open(path, "rb") as f:
            for i in range(64):
                if f.read(len(chunk)) != chunk:
                    ok = False
                    break
        t2 = time.ticks_ms()
        _try(os.remove, path)
        note = "%d MB card, write %d KB/s, read %d KB/s" % (
            total // (1 << 20), 1024 * 1000 // max(1, t1 - t0),
            1024 * 1000 // max(1, t2 - t1))
        return ok, note if ok else "read back WRONG; " + note


# ---------------------------------------------------------------- wifi

class Wifi(Page):
    key, title = "wifi", "Wi-Fi radio"
    help = ("Scans for Wi-Fi networks. It passes if it hears at least one. "
            "Takes a second.",)
    manual = False

    def build(self):
        self.nets = [self.line(0, self.top + F(40) + i * F(24), "", DIM,
                               ui.FONT_SMALL) for i in range(6)]

    def auto(self):
        try:
            import wifi
        except ImportError:
            return False, "no wifi module"
        self.say("scanning...")
        yield 30
        nets = wifi.scan()
        for i, lb in enumerate(self.nets):
            lb.set_text("%s  %d dBm" % nets[i][:2] if i < len(nets) else "")
        if not nets:
            return False, "no networks heard (or no radio)"
        return True, "%d networks, best %d dBm" % (len(nets), nets[0][1])


# ----------------------------------------------------------------- i2c

class I2C(Page):
    key, title = "i2c", "I2C chips"
    help = ("Looks for the chips on the board's I2C bus: the audio codec, "
            "the CV",
            "converters and the touch controller.")
    manual = False

    def build(self):
        self.rows = [self.line(0, self.top + F(30) + i * F(26), "", DIM)
                     for i in range(8)]

    def auto(self):
        if not (c_amy and hasattr(c_amy, "i2c_scan")):
            return False, "no I2C scan on this build"
        yield 10
        found = c_amy.i2c_scan()
        if len(found) > 20:
            return False, "%d addresses answered: the bus is floating or " \
                          "shorted" % len(found)
        rows, bad = [], []
        for a, name in I2C_WANT.items():
            ok = a in found
            rows.append("0x%02x  %-22s %s" % (a, name, "ok" if ok else
                                               "MISSING"))
            if not ok:
                bad.append(name)
        # only the Elecrow puts touch on this bus; the EV board gives it
        # a controller of its own, which a scan here cannot see
        shared = c_amy.pins().get("board") == "ELECROW_V1" \
            if hasattr(c_amy, "pins") else True
        touch = [a for a in I2C_TOUCH if a in found]
        if touch or shared:
            rows.append("0x%02x  touch controller       %s" % (
                touch[0] if touch else 0x5D, "ok" if touch else "MISSING"))
        if shared and not touch:
            bad.append("touch")
        for a in found:
            if a not in I2C_WANT and a not in I2C_TOUCH:
                rows.append("0x%02x  (other)" % a)
        for lb, t in zip(self.rows, rows + [""] * 8):
            lb.set_text(t)
        return not bad, ("missing " + ", ".join(bad)) if bad else \
            "found " + " ".join("%02x" % a for a in found)


# -------------------------------------------------------------- report

class Report(Page):
    key, title = "report", "Report"
    help = ("Every result. Save writes it to the SD card (or the internal "
            "drawer) and",
            "prints it on the serial port. The file is named after the "
            "chip id.")
    manual = False

    def build(self):
        y = self.top + F(4)
        self.button(0, y, F(170), "Save report", self.save)
        self.button(F(184), y, F(170), "Clear all", self.app.clear)
        self.rows = []
        for i in range(12):
            ry = y + F(58) + i * F(22)
            self.rows.append((self.line(0, ry, "", INK, ui.FONT_SMALL),
                              self.line(F(56), ry, "", DIM, ui.FONT_SMALL),
                              self.line(F(260), ry, "", DIM, ui.FONT_SMALL)))

    def text(self):
        out = ["Tulip 2 hardware test", "chip id: " + chip_id()]
        try:
            import build_info
            out.append("firmware: %s" % getattr(build_info, "VERSION", "?"))
        except ImportError:
            pass
        for p in self.app.pages:
            if p.key == "report":
                continue
            r = self.app.results.get(p.key)
            res = "----" if r is None else ("PASS" if r[0] else "FAIL")
            out.append("%-4s  %-24s %s" % (res, p.title,
                                           "" if r is None else r[1]))
        return out

    def enter(self):
        pages = [p for p in self.app.pages if p.key != "report"]
        for (res, name, note), p in zip(self.rows, pages):
            r = self.app.results.get(p.key)
            res.set_text("----" if r is None else
                         ("PASS" if r[0] else "FAIL"))
            name.set_text(p.title)
            note.set_text("" if r is None else r[1][:70])

    def save(self):
        lines = self.text()
        body = "\n".join(lines) + "\n"
        sys.stdout.write(body)
        where = None
        try:
            import sd
            if sd.mounted():
                where = sd.path() + "/hwtest_%s.txt" % chip_id()
        except ImportError:
            pass
        if where is None:
            where = "hwtest_%s.txt" % chip_id()
        try:
            with open(where, "w") as f:
                f.write(body)
            try:
                import fs
                fs.sync()
            except Exception:
                pass
            self.say("saved " + where)
        except OSError as e:
            self.say("could not save: %s" % e)


PAGES = (Info, Screen, Touch, Audio, Gate, CV, Midi, UsbHost, UsbDev, SD,
         Wifi, I2C, Report)


class Hwtest(ui.App):
    def build(self):
        surfer.frame_rate(60)
        self.todo = []
        self.job = None
        self.job_page = None
        self.wake = 0
        self.overlay = None
        self.n = 0
        self.results = self.ui.load_data({})
        self.ui.add(surfer.rect(0, 0, W, H, BG))
        self.ui.add(surfer.rect(0, 0, SIDE_W, H, SIDE))
        self.ui.add(surfer.label("Hardware test", F(14), F(10), INK,
                                 ui.FONT_MID))
        self.sel = surfer.rect(0, 0, SIDE_W, ROW_H, SEL)
        self.ui.add(self.sel)
        self.pages, self.dots = [], []
        for i, cls in enumerate(PAGES):
            p = cls(self)
            p.g.hidden = True
            self.ui.add(p.g)
            self.pages.append(p)
            y = F(44) + i * ROW_H
            row = surfer.group(0, y)
            row.set_clip(SIDE_W, ROW_H)
            d = surfer.rect(F(14), (ROW_H - F(14)) // 2, F(14), F(14), NONE)
            row.add(d)
            row.add(surfer.label(p.title, F(38), F(8), INK, ui.FONT_SMALL))
            row.on_touch = (lambda i: lambda ph, _x, _y: (
                ph == surfer.TOUCH_UP and self.todo.append(
                    lambda: self.show(i))))(i)
            self.ui.add(row)
            self.dots.append(d)
        self.cur = -1
        self.paint_dots()
        self.show(0)

    def show(self, i):
        if self.job:
            return                      # a test is running: stay put
        if 0 <= self.cur < len(self.pages):
            self.pages[self.cur].leave()
            self.pages[self.cur].g.hidden = True
        self.cur = i
        p = self.pages[i]
        p.g.hidden = False
        self.sel.y_pos = F(44) + i * ROW_H
        r = self.results.get(p.key)
        p.say("" if r is None else "%s - %s" % ("PASS" if r[0] else "FAIL",
                                                r[1]))
        p.enter()

    def paint_dots(self):
        for p, d in zip(self.pages, self.dots):
            r = self.results.get(p.key)
            d.set_color(NONE if r is None else (GOOD if r[0] else BAD))

    def judge(self, key, ok, note):
        self.results[key] = (bool(ok), note)
        self.ui.save_data(self.results)
        self.paint_dots()
        p = self.pages[self.cur]
        if p.key == key:
            p.say("%s - %s" % ("PASS" if ok else "FAIL", note))
        sys.stdout.write("hwtest %s %s %s\n" % (key, "PASS" if ok else "FAIL",
                                                note))

    def clear(self):
        self.results = {}
        self.ui.save_data(self.results)
        self.paint_dots()
        self.pages[self.cur].enter()
        self.pages[self.cur].say("cleared")

    def run(self, page):
        if self.job:
            return
        page.say("running...")
        self.dots[self.pages.index(page)].set_color(BUSY)
        self.job = page.auto()
        self.job_page = page
        self.wake = 0

    def step_job(self):
        if time.ticks_diff(time.ticks_ms(), self.wake) < 0:
            return
        p = self.job_page
        try:
            ms = next(self.job)
            self.wake = time.ticks_add(time.ticks_ms(), ms or 0)
            return
        except StopIteration as e:
            res = e.value
        except Exception as e:
            sys.print_exception(e)
            res = (False, "error: %s" % e)
        self.job = None
        if res is None:
            res = (False, "no result")
        self.judge(p.key, res[0], res[1])

    def show_patterns(self):
        if self.overlay is None:
            self.overlay = Patterns(self)

    def show_touch(self):
        if self.overlay is None:
            self.overlay = TouchOverlay(self)

    def frame(self):
        self.n += 1
        while self.todo:
            self.todo.pop(0)()
        ks = surfer.keys()
        page = self.pages[self.cur]
        if isinstance(page, UsbHost) and ks:
            page.keys(ks)
        if self.job:
            self.step_job()
        if isinstance(self.overlay, TouchOverlay):
            self.overlay.tick()
        page.tick(self.n)
        return True

    def deactivate(self):
        if 0 <= self.cur < len(self.pages):
            self.pages[self.cur].leave()

    def activate(self):
        if 0 <= self.cur < len(self.pages):
            self.pages[self.cur].enter()

    def closing(self):
        if self.overlay is not None:
            if isinstance(self.overlay, Patterns):
                self.overlay.close()
            else:
                self.overlay.g.destroy()
            self.overlay = None
        if 0 <= self.cur < len(self.pages):
            self.pages[self.cur].leave()
        snd.release()


Hwtest().present()
if __name__ == "__main__":
    ui.run_standalone()
