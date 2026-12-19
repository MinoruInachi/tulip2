"""cvbench -- a synth played from GATE IN and CV IN 1, and the latency of
that path measured against the same key arriving as USB MIDI.

    import cvbench            # or the launcher's Dev folder

THE RIG: a MIDI keyboard into a MIDI->CV converter, whose GATE goes to
this machine's gate in (GPIO 3) and whose 1V/oct CV goes to CV in 1 --
while the same keyboard, or the converter's THRU, also reaches the
Tulip as MIDI over the USB gadget port. One key press then arrives
twice, and this app puts the two arrivals on one clock and reports
what each one cost.

TWO SYNTHS, ONE PER PATH, and both are ordinary amy:

  - the MIDI path is amy's boot Juno on channel 1 (synth 1), which
    plays MIDI exactly as it always has;
  - the CV path is a synth of this app's own with amy's cv_trigger on
    it (src/cv_trigger.c, `Synth.cv_gate()` here): gate in is amy's
    CV input 2, read as 0 or 5 V straight off the pin once per
    rendered block, and a rise past 2.5 V fires a note-on pitched
    `24 + 12 * volts` off CV input 0 -- the same 1V/oct convention as
    amy's note_output, so a loopback round-trips a note unchanged.
    The fall sends all-notes-off. Nothing in Python is in the path.

FOUR STAMPS, ALL esp_timer MICROSECONDS, and each is taken by C where
the event actually happens, never by a frame that noticed it later:

  midi      the note-on's arrival off the USB gadget (drivers/midi_q.h,
            on the USB task, before the ring)
  gate      the physical edge on GPIO 3, from a GPIO ISR
            (drivers/amy_p4.c gate_in_isr)
  msnd      "MIDI sounded": the block amy APPLIED the MIDI note-on in
  csnd      "CV sounded": ...and the block it applied the cv_trigger's in

The last two are the part that needed a trick: a note-on has no
timestamp of its own once it is in amy's delta queue, and both paths
end there. So each synth is given a NOTE OUTPUT (shorepine/amy#1172),
which amy drives from its render thread as the note event is applied,
and drivers/amy_p4.c stamps every write it is handed. THE SOUNDED
STAMP IS THE VELOCITY OUTPUT, aimed at a PHANTOM channel (4 and 5:
nothing behind them, a stamp and no pin): amy writes it on every
note-on and never on a release, where the gate stays high through a
legato press and the pitch is rewritten on a legato release -- so
"no msnd" on a legato row was the gate's blind spot, not the machine's.
Pitch and gate go to the real jacks only with `echo out` on (below).

WHAT THE TABLE SAYS, per key, in milliseconds:

  gate-midi   when the gate edge landed relative to the MIDI note-on:
              the converter's own latency (positive = gate later)
  midi>snd    MIDI arrival to the block that played it
  gate>snd    gate edge to the block that played it: the CV path
  cv-midi     the CV note sounding relative to the MIDI note (positive
              = CV later); the number a player hears
  midi / cv   the note MIDI carried and the note the CV decoded to, and
              the difference in semitones -- calibration and staleness
              in one column. The ADC scans at 250 Hz, so a pitch read
              up to 4 ms stale is the thing to watch for here.

The 1V/oct OFFSET is adjustable (an octave and a semitone either way)
because converters disagree about which C is 0 V -- and `cal` MEASURES
it: the mean semitone error over the rows on screen is folded into the
offset, exactly, fractions included, and the offset is kept in appdata
so the next run starts calibrated. The cv column is decoded from the
ADC's own reading rather than from the note output's byte, which is
what makes the fraction available: a 0.25 V error is 3.0 semitones and
not 3 or 4 depending on the key, and once folded in every note lands on
an integer. A Kenton Pro Solo on the bench read a constant -15 against
the C1-at-0 V default (2026-09-22): an octave of origin plus three
semitones of ADC calibration. `hear` picks which path sounds, so the two Junos can
be heard flanging against each other, or one at a time. `echo out`
(off by default, remembered) aims the two synths' pitch and gate at the
REAL jacks -- the MIDI synth to CV out 1 and gate out, so a scope beside
the converter's own gate shows the MIDI path as two edges, the CV
synth's decoded pitch to CV out 2 for a meter -- and off it parks them
on phantom outputs, because a modular patched to those jacks is
otherwise a third voice playing every key.

The app is a TEXTGRID because the answer is a table of numbers, and a
row of widgets could not hold one. Partial rows are kept: a key that
arrived on one path only says so, which is the first thing to know when
a cable is out.
"""
import surfer

import synth        # before amy: synth claims the `tulip` name amy's import wants
import amy
import gate
import ui

try:
    import c_amy
except ImportError:
    c_amy = None

W, H = ui.W, ui.APP_H
F = ui.fit        # a length from the 1024x546 layout, on this screen
C_BG = surfer.rgb(18, 20, 26)
C_HEAD = surfer.rgb(120, 200, 255)
C_INK = surfer.rgb(228, 230, 236)
C_DIM = surfer.rgb(140, 144, 156)
C_WARN = surfer.rgb(252, 176, 60)
C_GRID_BG = surfer.rgb(12, 13, 17)
C_MIDI = surfer.rgb(120, 180, 250)
C_CV = surfer.rgb(70, 240, 120)

# amy's control outputs, as drivers/amy_p4.c publishes them: the two
# DACs, the two gates, and PHANTOMS that stamp and drive nothing.
OUT_CV1, OUT_CV2, OUT_GATE, OUT_GATE2 = 0, 1, 2, 3
OUT_PH_MVEL, OUT_PH_CVEL = 4, 5          # each synth's velocity: the sounded stamps
OUT_PH_MPITCH, OUT_PH_MGATE = 6, 7       # ...and where the MIDI synth parks
OUT_PH_CPITCH = 8                        # ...and the CV synth, with echo off
# amy's CV inputs: the two ADC jacks, then gate in.
IN_CV1, IN_CV2 = 0, 1
IN_GATE = gate.CV_IN

MIDI_CHAN = 1                    # amy's boot Juno answers channel 1 as synth 1
SEMIS_PER_VOLT = 12.0
DEFAULT_OFFSET = 24.0            # C1 at 0 V, amy's note_output default too

MAX_ROWS = 200                   # kept in memory; the grid shows the tail
CLOSE_FRAMES = 6                 # ~100 ms: a press missing a stamp by then is partial
HEAR = ("both", "midi only", "cv only", "neither")

BTN_Y = F(60)
BTN_H = F(40)


def _ms(us):
    return "%7.2f" % (us / 1000.0)


class Cvbench(ui.App):
    def build(self):
        self.ui.add(surfer.rect(0, 0, W, H, C_BG))
        self.ui.add(surfer.label("cvbench", F(16), F(10), C_HEAD, ui.FONT_BIG))
        self.ui.add(surfer.label("gate in + CV in 1 playing a synth, timed "
                                 "against the same key over USB MIDI",
                                 F(190), F(22), C_DIM, ui.FONT_SMALL))

        self.err = None
        saved = self.ui.load_data({})
        try:
            self.offset = float(saved.get("offset", DEFAULT_OFFSET))
        except (TypeError, ValueError):
            self.offset = DEFAULT_OFFSET
        self.hear = 0
        self.echo = bool(saved.get("echo", False))   # the jacks, or phantoms
        self.rows = []               # closed presses, oldest first
        self.press = None            # the one being assembled
        self.press_age = 0
        self.seen = None             # the counters as last read
        self.stats = None            # cv_stats, refreshed on a divider
        self.divider = 0
        self.shown = {}

        self.snd = synth.Group("cvbench")
        self.midi = None
        self.cv = None

        x = F(16)
        for legend, fn in (("hear", self._hear),
                           ("echo out", self._echo),
                           ("oct -", lambda: self._offset(-12)),
                           ("oct +", lambda: self._offset(12)),
                           ("semi -", lambda: self._offset(-1)),
                           ("semi +", lambda: self._offset(1)),
                           ("cal", self._calibrate),
                           ("clear", self._clear)):
            b = surfer.button(x, BTN_Y, F(96), BTN_H, legend)
            b.callback = (lambda f: (lambda _v: f()))(fn)
            self.ui.add(b)
            x += F(106)
        # a button's legend is baked, so what `hear` picked is a label
        self.hear_lbl = surfer.label("hearing: both", x + F(8), BTN_Y + F(11),
                                     C_INK, ui.FONT_MID)
        self.ui.add(self.hear_lbl)
        self.dirty = True

        cell = surfer.font(ui.FONT_MONO)
        self.cols = W // cell.cell_w
        top = BTN_Y + BTN_H + F(12)
        self.grows = (H - top) // cell.cell_h
        self.grid = surfer.textgrid(self.cols, self.grows, C_INK, C_GRID_BG,
                                    ui.FONT_MONO)
        self.grid.y_pos = top
        self.ui.add(self.grid)
        self.blank = " " * self.cols

        self._setup()
        self._draw_all()

    # -- the two synths -------------------------------------------------

    def _setup(self):
        if c_amy is None or not hasattr(c_amy, "gate_in_pin"):
            self.err = ("this build has no gate in -- the bench needs the "
                        "P4X and a c_amy with gate_in_pin")
            return
        if not hasattr(amy, "NOTE_OUTPUT_CV_GATE"):
            self.err = "this build's AMY has no note_output"
            return
        try:
            # gate.py owns both pins: this configures gate OUT low and
            # tells C its number (so the MIDI synth's gate output moves
            # a real jack), and gate IN as an input with C's ISR on it.
            gate.out(False)
            gate.in_state()
            # The MIDI path: amy's own channel-1 Juno, borrowed, with a
            # note output that lands on the real jacks.
            self.midi = synth.adopt(MIDI_CHAN, tag="cvbench")
            # The CV path: our own Juno.
            self.cv = self.snd.Synth(polyphony=1, patch=0)
            self._route()
            self._arm()
            c_amy.note_out_reset()
            gate.reset()
            self.seen = self._read()
        except Exception as e:
            self.err = "could not set up: %s" % e

    def _route(self):
        """Both synths' note outputs. The VELOCITY always goes to a phantom
        output: that write is the one amy makes on every note-on and never
        on a release, so it is the "sounded" stamp -- the gate stays high
        through legato and would miss every overlapped key. Pitch and gate
        go to the REAL jacks only with `echo out` on (the MIDI synth to CV
        out 1 and gate out, so a scope beside the converter's gate sees
        the MIDI path as two edges; the CV synth's decoded pitch to CV out
        2 for a meter). Off, they park on phantoms, since a modular
        patched to those jacks would otherwise be a third voice."""
        if self.echo:
            m_pitch, m_gate, c_pitch = OUT_CV1, OUT_GATE, OUT_CV2
        else:
            m_pitch, m_gate, c_pitch = OUT_PH_MPITCH, OUT_PH_MGATE, OUT_PH_CPITCH
        self.cv_pitch_ch = c_pitch
        self.midi.send(note_output="%d,%d,%d,%d,%g,%g"
                       % (amy.NOTE_OUTPUT_CV_GATE, m_pitch, m_gate,
                          OUT_PH_MVEL, SEMIS_PER_VOLT, DEFAULT_OFFSET))
        self.cv.send(note_output="%d,%d,%d,%d,%g,%g"
                     % (amy.NOTE_OUTPUT_CV_GATE, c_pitch, OUT_GATE2,
                        OUT_PH_CVEL, SEMIS_PER_VOLT, DEFAULT_OFFSET))
        if not self.echo and gate.supported():
            gate.out(False)             # a gate left high by the old route
        self.dirty = True

    def _echo(self):
        if self.cv is None:
            return
        self.echo = not self.echo
        self._route()
        self.ui.save_data({"offset": self.offset, "echo": self.echo})

    def _arm(self):
        self.cv.cv_gate(gate_cv=IN_GATE, pitch_cv=IN_CV1,
                        scale=SEMIS_PER_VOLT, offset=self.offset)

    def _trigger_wire(self):
        specs = synth.cv_triggers()
        if self.cv is None or self.cv.number not in specs:
            return "-"
        return synth.cv_trigger_wires(self.cv.number)[0]

    # -- the stamps -----------------------------------------------------

    def _read(self):
        """Everything C has stamped, in one shape:
        (midi (n, us, note, chan), gate (rises, rise_us),
         midi snd (n, us), cv snd (n, us), cv pitch (n, us, volts))"""
        m = c_amy.midi_noteon()
        g = gate.in_state()
        ms = c_amy.note_out_state(OUT_PH_MVEL)   # every MIDI note-on, legato too
        cs = c_amy.note_out_state(OUT_PH_CVEL)   # ...and every CV-triggered one
        cp = c_amy.note_out_state(self.cv_pitch_ch)   # the pitch the CV path decoded
        return (m, (g[2], g[4]), (ms[0], ms[1]), (cs[0], cs[1], cs[3]), cp)

    def _poll(self):
        now = self._read()
        was = self.seen
        self.seen = now
        new = {}
        if now[0][0] != was[0][0]:
            new["midi"] = now[0][1]
            new["midi_note"] = now[0][2]
            new["chan"] = now[0][3]
        if now[1][0] != was[1][0]:
            new["gate"] = now[1][1]
        if now[2][0] != was[2][0]:
            new["msnd"] = now[2][1]
        if now[3][0] != was[3][0]:
            new["csnd"] = now[3][1]
            # the pitch write lands in the same block, just before the
            # gate: read it here rather than keying on its own count
            new["cv_note"] = DEFAULT_OFFSET + SEMIS_PER_VOLT * now[4][2]
            # ...and how old CV in 1's sample was at that moment. Older
            # than the gate edge means the trigger decoded the PREVIOUS
            # key's voltage, which reads as a wrong note, not a late one.
            new["cv_age"] = now[3][2]
            # the ADC's own reading, fraction and all: the key is still
            # held, so this is the voltage the trigger decoded (unless
            # the star says it read the previous one)
            try:
                new["cv_live"] = self.offset + SEMIS_PER_VOLT * c_amy.cv_in(IN_CV1)
            except Exception:
                pass
        if not new and self.press is None:
            return
        self.dirty = True
        if self.press is not None:
            self.press_age += 1
            # a stamp this press already holds is the NEXT key: close
            for k in new:
                if k in self.press:
                    self._close()
                    break
        if self.press is None and new:
            self.press = {}
            self.press_age = 0
        if new:
            self.press.update(new)
        if self.press is not None:
            have = [k for k in ("midi", "gate", "msnd", "csnd") if k in self.press]
            if len(have) == 4 or self.press_age >= CLOSE_FRAMES:
                self._close()

    def _close(self):
        if self.press is None:
            return
        self.rows.append(self.press)
        if len(self.rows) > MAX_ROWS:
            del self.rows[0]
        self.press = None
        self.press_age = 0

    # -- the buttons ----------------------------------------------------

    def _hear(self):
        self.hear = (self.hear + 1) % len(HEAR)
        self.hear_lbl.set_text("hearing: %s" % HEAR[self.hear])
        if self.midi is not None:
            self.midi.send(synth_level=1.0 if self.hear in (0, 1) else 0.0)
        self.snd.volume(1.0 if self.hear in (0, 2) else 0.0)

    def _set_offset(self, offset):
        if self.cv is None:
            return
        self.offset = max(-48.0, min(96.0, offset))
        self._arm()
        self.ui.save_data({"offset": self.offset, "echo": self.echo})
        self.dirty = True

    def _offset(self, d):
        self._set_offset(self.offset + d)

    def _calibrate(self):
        """Fold the measured error into the offset: the mean of (cv - midi)
        over every row that has both and was not a stale read. The rows
        are cleared, since they were measured against the old offset."""
        diffs = [p["cv_live"] - p["midi_note"] for p in self.rows
                 if "cv_live" in p and "midi_note" in p and not self._stale(p)]
        if not diffs:
            return
        self._set_offset(self.offset - sum(diffs) / len(diffs))
        self._clear()

    def _stale(self, p):
        return ("cv_age" in p and "csnd" in p and "gate" in p
                and (p["csnd"] - p["cv_age"]) < p["gate"])

    def _clear(self):
        self.rows = []
        self.press = None
        self.press_age = 0
        self.dirty = True

    # -- drawing --------------------------------------------------------

    def _put(self, r, text, fg=None):
        if r < 0 or r >= self.grows:
            return
        text = text[:self.cols]
        if self.shown.get(r) == (text, fg):
            return
        self.shown[r] = (text, fg)
        self.grid.set_row(r, self.blank)
        if fg is None:
            self.grid.set_row(r, text)
        else:
            self.grid.set_cells(0, r, text, fg, C_GRID_BG)

    def _live(self):
        if self.err is not None:
            self._put(0, self.err, C_WARN)
            self._put(1, "nothing to measure on this build.", C_DIM)
            return 3
        try:
            v1 = c_amy.cv_in(IN_CV1)
        except Exception:
            v1 = None
        g = self.seen[1]
        lvl = gate.read()
        if v1 is None:
            cvs = "CV in 1: no ADC"
            nowcv = ""
        else:
            cvs = "CV in 1 %+6.2f V" % v1
            nowcv = "  -> note %6.1f at offset %.2f" % (self.offset + SEMIS_PER_VOLT * v1,
                                                        self.offset)
        scan = ""
        if self.stats is not None:
            scan = "   ADC scan %.0f Hz, %d kicked by the gate" % (
                self.stats.get("scan_hz", 0), self.stats.get("kicks", 0))
        self._put(0, "%s   gate in %s  (%d rises)%s%s"
                  % (cvs, "HIGH" if lvl else "low ", g[0], nowcv, scan))
        chan = self.seen[0][3]
        warn = ("" if chan in (0, MIDI_CHAN)
                else "  !! keyboard is on ch %d, this synth answers ch %d" % (chan, MIDI_CHAN))
        self._put(1, "MIDI  synth %d ch %d  note_output -> %s     CV  synth %d  "
                  "cv_trigger '%s'%s"
                  % (MIDI_CHAN, MIDI_CHAN,
                     "CV out 1 + gate out (echo ON)" if self.echo
                     else "nowhere (echo out is off)",
                     self.cv.number, self._trigger_wire(), warn),
                  C_WARN if warn else C_DIM)
        self._put(2, "   #  midi   cv   d.semi  gate-midi   midi>snd   "
                  "gate>snd    cv-midi   pitch age  (ms; * = read before the gate)",
                  C_HEAD)
        return 3

    def _row_text(self, i, p):
        midi_note = p.get("midi_note")
        cv_note = p.get("cv_live", p.get("cv_note"))
        f = []
        f.append("%4d" % i)
        f.append("  %3s" % (midi_note if midi_note is not None else "-"))
        f.append(" %5s" % ("%5.1f" % cv_note if cv_note is not None else "-"))
        if midi_note is not None and cv_note is not None:
            f.append(" %+6.1f" % (cv_note - midi_note))
        else:
            f.append("      -")
        def d(a, b):
            if a in p and b in p:
                return " " + _ms(p[a] - p[b]) + "  "
            return "        -  "
        f.append(d("gate", "midi"))
        f.append(d("msnd", "midi"))
        f.append(d("csnd", "gate"))
        f.append(d("csnd", "msnd"))
        if "cv_age" in p and "csnd" in p:
            f.append(" " + _ms(p["cv_age"]) + ("*" if self._stale(p) else " "))
        else:
            f.append("        -  ")
        missing = [k for k, name in (("midi", "midi"), ("gate", "gate"),
                                     ("msnd", "midi snd"), ("csnd", "cv snd"))
                   if k not in p]
        if missing:
            f.append("  no " + ", ".join(missing))
        return "".join(f)

    def _summary(self):
        cols = (("gate-midi", "gate", "midi"), ("midi>snd", "msnd", "midi"),
                ("gate>snd", "csnd", "gate"), ("cv-midi", "csnd", "msnd"))
        lines = []
        for name, a, b in cols:
            vals = [p[a] - p[b] for p in self.rows if a in p and b in p]
            if not vals:
                continue
            mean = sum(vals) / len(vals)
            lines.append("%-10s n=%-4d mean %s  min %s  max %s"
                         % (name, len(vals), _ms(mean).strip(),
                            _ms(min(vals)).strip(), _ms(max(vals)).strip()))
        ages = [p["cv_age"] for p in self.rows if "cv_age" in p]
        if ages:
            stale = sum(1 for p in self.rows if self._stale(p))
            lines.append("%-10s n=%-4d mean %s  min %s  max %s   %d read before "
                         "the gate edge (stale)"
                         % ("pitch age", len(ages), _ms(sum(ages) / len(ages)).strip(),
                            _ms(min(ages)).strip(), _ms(max(ages)).strip(), stale))
        semis = [p.get("cv_live", p["cv_note"]) - p["midi_note"] for p in self.rows
                 if "cv_note" in p and "midi_note" in p and not self._stale(p)]
        if semis:
            mean = sum(semis) / len(semis)
            lines.append("cv - midi note: mean %+.2f semitones  (min %+.1f  "
                         "max %+.1f) -- `cal` folds the mean into the offset "
                         "(now %.2f)" % (mean, min(semis), max(semis), self.offset))
        return lines

    def _draw_all(self):
        top = self._live()
        if not self.dirty:
            return
        self.dirty = False
        summary = self._summary() if self.rows else []
        room = self.grows - top - (len(summary) + 1 if summary else 0)
        if room < 1:
            room = 1
        tail = self.rows[-room:]
        first = len(self.rows) - len(tail) + 1
        r = top
        for i, p in enumerate(tail):
            self._put(r, self._row_text(first + i, p))
            r += 1
        if self.press is not None and r < self.grows:
            self._put(r, self._row_text(len(self.rows) + 1, self.press), C_DIM)
            r += 1
        if not self.rows and self.err is None:
            self._put(r, "press a key. each press is a row once both "
                      "paths have landed (or ~100 ms has gone by).", C_DIM)
            r += 1
        if summary:
            base = self.grows - len(summary)
            while r < base:
                self._put(r, "")
                r += 1
            for i, line in enumerate(summary):
                self._put(base + i, line, C_WARN if line.startswith("cv - midi")
                          else C_CV)
        else:
            while r < self.grows:
                self._put(r, "")
                r += 1

    # -- hooks ----------------------------------------------------------

    def frame(self):
        if self.err is None:
            self._poll()
            self.divider += 1
            if self.divider % 60 == 0:
                try:
                    self.stats = c_amy.cv_stats()
                except Exception:
                    self.stats = None
        self._draw_all()
        return True

    def closing(self):
        # Quit means the jacks go quiet and the borrowed Juno is handed
        # back as it was: no note output, its level restored.
        try:
            if self.midi is not None:
                self.midi.send(vel=0)
                self.midi.send(note_output="%d" % amy.NOTE_OUTPUT_OFF)
                self.midi.send(synth_level=1.0)
            if self.cv is not None:
                self.cv.cv_gate_off()
                self.cv.send(vel=0)
            self.snd.release()
        except Exception:
            pass
        try:
            if gate.supported():
                gate.out(False)
        except Exception:
            pass


if __name__ == "__main__":
    surfer.init(ui.W, ui.H)
Cvbench().present()
if __name__ == "__main__":
    ui.run_standalone()
