"""elecrow_lowbat -- reproduce Elecrow's low-battery supply failure.

Wilson, 2026-11-18: "when the battery voltage drops below 3.8 V ... the
MT2492 at U22 stops working, and the inductor at U18 produces audible
whining." U22 makes +3V3 for the audio section's DIGITAL side (PCM9211,
PCM5101 DVDD, H11L1, the GP8413's logic); U18 (HX3608) boosts VSYS to
13.5 V for the +/-12 V analog rails under the line and CV stages. This
app runs the board from its battery with both loaded and says, once a
second, whether each still works -- and records the battery voltage at
which each FIRST went wrong. That voltage is the repro.

SETUP (all three, before Run):
  - a stereo TRS cable from LINE OUT to LINE IN
  - a mono cable from CV OUT 1 to CV IN 1
  - a battery on J3 (or a bench supply set to 4.2 V, current-limited to
    ~2 A, on J3's + and -), and then USB unplugged, so the board runs on
    it. Turn the supply down 0.05 V at a time, or let the battery run
    down; listen near L7/U18 for the whine.

What each check means when it fails:
  codec    c_amy.limits()["codec_resets"] went up: the PCM9211 lost its
           registers -- +3V3 (U22) dipped or stopped
  i2c      a chip stopped answering on the shared bus: 0x40 PCM9211 and
           0x58 GP8413 are on +3V3 (U22); 0x48 ADS1015, 0x2F STC8
  line     the 1 kHz tone looped LINE OUT -> LINE IN fell more than 20%
           below its level at the start: the analog rails or the codec
  cv       CV OUT 1 driven to +4 V and -4 V, read back on CV IN 1, off by
           more than 0.3 V: a +/-12 V rail sagging (-12 V first, we expect)

The log is a CSV on the SD card (/sd/lowbat.csv) or in the drawer, one
row a second, appended -- so a brown-out reboot leaves the rows before
it, and the next run starts with a "start" row. Copy it off afterwards.

Not shipped: copy it to the board (see below) and run("elecrow_lowbat").
"""

import sys
import time

import surfer
import synth
import ui

amy = synth.amy

W, H = ui.W, ui.APP_H
BG = surfer.rgb(16, 18, 24)
INK = surfer.rgb(225, 225, 225)
DIM = surfer.rgb(130, 135, 145)
OK = surfer.rgb(60, 200, 90)
BAD = surfer.rgb(235, 60, 50)
BIG, MID, SMALL = ui.FONT_BIG, ui.FONT_MID, ui.FONT_SMALL

TONE_AMP = 6.0          # amp=10 is full scale at volume 1; leave headroom
LINE_DROP = 0.80        # fail below 80% of the starting loopback level
CV_V = 4.0              # inside CV IN's +/-5.1 V window
CV_TOL = 0.3
I2C_WANT = {0x40: "PCM9211", 0x58: "GP8413", 0x48: "ADS1015",
            0x2F: "STC8"}
CHECKS = ("codec", "i2c", "line", "cv")


def _tulip():
    return sys.modules.get("tulip")


def _c_amy():
    try:
        import c_amy
        return c_amy
    except ImportError:
        return None


def _log_path():
    import os
    try:
        if "sd" in os.listdir("/"):
            return "/sd/lowbat.csv"
    except OSError:
        pass
    return "lowbat.csv"


class Elecrow_lowbat(ui.App):
    def build(self):
        self.ui.add(surfer.rect(0, 0, W, H, BG))
        self.ui.add(surfer.label("Low-battery repro (Elecrow, U22 / U18)",
                                 20, 14, INK, MID))
        self.batl = surfer.label("battery  --", 20, 52, INK, BIG)
        self.ui.add(self.batl)
        self.rows = {}
        y = 112
        for k in CHECKS:
            lb = surfer.label("%-6s  waiting" % k, 20, y, DIM, MID)
            self.ui.add(lb)
            fl = surfer.label("", 560, y, DIM, MID)
            self.ui.add(fl)
            self.rows[k] = (lb, fl)
            y += 40
        self.note = surfer.label("", 20, y + 10, INK, MID)
        self.ui.add(self.note)
        self.hint = surfer.label(
            "LINE OUT->LINE IN, CV OUT 1->CV IN 1, battery on J3, "
            "then unplug USB.  ^Q quits.", 20, H - 30, DIM, SMALL)
        self.ui.add(self.hint)

        self.ca = _c_amy()
        self.t0 = time.ticks_ms()
        self.first = {}          # check -> (seconds, mv) of first failure
        self.base = None         # loopback level at the start
        self.codec0 = self._codec()
        self.cv_phase = 0
        self.cv_err = None
        self.cv_ok = False
        self.resets_seen = 0
        self.i2c_missing = []
        self.n = 0
        self.path = _log_path()
        self._write("start,%s,,,,,,,,\n" % self.path)
        self._write("sec,mv,percent,state,codec_resets,line_l,line_r,"
                    "cv_err,i2c_missing,failing\n")

        self.snd = synth.Group("elecrow_lowbat")
        self.osc = self.snd.Oscs(2)
        for i in (0, 1):
            self.osc.send(i, wave=amy.SINE, freq=1000, amp=TONE_AMP,
                          vel=1, pan=float(i))
        if self.ca is not None and hasattr(self.ca, "tap_source"):
            self.ca.tap_source(1)        # levels() now reads LINE IN
            self.ca.levels()
        self.ui.every(500, self._cv_step)
        self.ui.every(1000, self._sample)

    # ---------------------------------------------------------- probes
    def _codec(self):
        try:
            return self.ca.limits().get("codec_resets", 0)
        except Exception:
            return 0

    def _battery(self):
        t = _tulip()
        try:
            return t.battery() if t is not None else None
        except Exception:
            return None

    def _cv_step(self):
        """+4 V, then read it back half a second later, then -4 V."""
        t = _tulip()
        if t is None:
            return True
        try:
            want = CV_V if self.cv_phase % 2 == 0 else -CV_V
            if self.cv_phase:
                prev = -want
                got = t.cv_in(0)
                e = abs(got - prev)
                self.cv_err = e if self.cv_err is None else max(self.cv_err, e)
            t.cv_out(want, 0)
            self.cv_phase += 1
        except Exception:
            self.cv_err = 99.0
        return True

    def _i2c(self):
        try:
            seen = set(self.ca.i2c_scan())
        except Exception:
            return list(I2C_WANT.values())
        return [n for a, n in I2C_WANT.items() if a not in seen]

    # ---------------------------------------------------------- sample
    def _sample(self):
        self.n += 1
        sec = time.ticks_diff(time.ticks_ms(), self.t0) // 1000
        b = self._battery()
        mv = b["mv"] if b else 0
        pct = b.get("percent") if b else None
        state = b.get("state") if b else "?"
        self.batl.set_text("battery  %.3f V   %s   %s" % (
            mv / 1000.0, "--" if pct is None else "%d%%" % pct, state))

        resets = self._codec() - self.codec0
        new_reset = resets > self.resets_seen      # one reset, one bad second
        self.resets_seen = resets
        lv = (0.0, 0.0)
        if self.ca is not None:
            try:
                lv = self.ca.levels()
            except Exception:
                pass
        if self.n % 5 == 1:
            self.i2c_missing = self._i2c()
        cv_err, self.cv_err = self.cv_err, None

        if self.base is None and self.n >= 3 and min(lv) > 0.01:
            self.base = (lv[0], lv[1])
        # ARMED only once both loopbacks have read right: a cable that is
        # not patched must not be logged as the supply failing at 4.1 V
        if cv_err is not None and cv_err <= CV_TOL:
            self.cv_ok = True
        armed = self.base is not None and self.cv_ok

        bad = {
            "codec": new_reset,
            "i2c": bool(self.i2c_missing),
            "line": self.base is not None and (
                lv[0] < self.base[0] * LINE_DROP or
                lv[1] < self.base[1] * LINE_DROP),
            "cv": cv_err is not None and cv_err > CV_TOL,
        }
        text = {
            "codec": "resets %d" % resets,
            "i2c": "missing " + ",".join(self.i2c_missing)
                   if self.i2c_missing else "all answer",
            "line": ("L %.3f  R %.3f" % lv) + (
                "  (start %.3f / %.3f)" % self.base if self.base
                else "  (no loopback yet)"),
            "cv": "--" if cv_err is None else "off by %.2f V" % cv_err,
        }
        for k in CHECKS:
            lb, fl = self.rows[k]
            if armed and bad[k] and k not in self.first:
                self.first[k] = (sec, mv)
            lb.set_text("%-6s  %s" % (k, text[k]))
            if k in self.first:
                s, v = self.first[k]
                fl.set_text("FIRST FAILED at %.3f V (%ds)" % (v / 1000.0, s))
        # a label's colour is baked when it is made, so the state is in
        # the words; the FIRST FAILED column says what this run found
        failing = "+".join(k for k in CHECKS if bad[k])
        if not armed:
            need = [w for w, ok in (("LINE OUT -> LINE IN", self.base),
                                    ("CV OUT 1 -> CV IN 1", self.cv_ok))
                    if not ok]
            self.note.set_text("not armed yet, patch: " + ", ".join(need))
        else:
            self.note.set_text(("NOW FAILING: " + failing) if failing
                               else "armed: all checks pass")
        self._write("%d,%d,%s,%s,%d,%.4f,%.4f,%s,%s,%s\n" % (
            sec, mv, "" if pct is None else pct, state, resets, lv[0], lv[1],
            "" if cv_err is None else "%.3f" % cv_err,
            "|".join(self.i2c_missing),
            failing if armed else "not armed"))
        return True

    def _write(self, line):
        try:
            with open(self.path, "a") as f:
                f.write(line)
        except OSError:
            pass

    def closing(self):
        t = _tulip()
        try:
            if t is not None:
                t.cv_out(0, 0)
        except Exception:
            pass
        if self.ca is not None and hasattr(self.ca, "tap_source"):
            self.ca.tap_source(0)
        self.snd.release()


Elecrow_lowbat().present()
