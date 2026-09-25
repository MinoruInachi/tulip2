"""tempo — a light that flashes on every beat of the audio input, and a
kick drum that plays with it.

    run("tempo")             # or the launcher's Music folder

(Not `beats`: that is the name gamma9001 gives an exported pattern
module, and a drawer with one puts it ahead of the frozen apps.)

The tracker is in C (drivers/audio_tap.h, `c_amy.beat()`): onsets from
the input block once per audio block, a tempo by autocorrelation over
the last few seconds, and a beat GRID at that tempo, phase-locked to
the onsets and emitted whether or not the music hits every one. This
app reads that clock once a frame and does two things with it:

- the LIGHT flashes when the beat count moves, then fades over a few
  frames -- a rect recoloured per frame, since a rect can change colour
  and a label cannot;
- the KICK, when the switch is on, is SCHEDULED rather than played:
  the tracker says when the next grid point is in amy's own
  milliseconds, so the drum is written into the C sequencer for that
  tick ahead of time and lands ON the beat, not a frame after the app
  noticed it. One shot per beat index, so a grid nudged by a phase
  correction cannot double a hit.

The input is the board's -- the ADC, or the computer's audio over USB
(the gadget writes the host's playback into amy's input block on a
board with no ADC; see pedals). On the desktop the microphone is the
input once pedals' mic button has opened it. It was written to show what a 64-sample block buys:
an onset reaches the tracker 1.45 ms after it reaches the input.
"""
import surfer

import synth
import ui

try:
    import c_amy
    if not hasattr(c_amy, "beat"):
        c_amy = None
except ImportError:
    c_amy = None

W, H = ui.W, ui.APP_H
C_BG = surfer.rgb(12, 12, 18)
C_OFF = surfer.rgb(40, 24, 24)
C_ON = surfer.rgb(255, 60, 40)
C_INK = surfer.rgb(232, 232, 240)
C_DIM = surfer.rgb(140, 140, 160)
C_HEAD = surfer.rgb(255, 196, 96)
FADE = 8                # frames the light takes to go dark
LEAD_MS = 8             # a hit closer than this to now is too late to schedule

snd = synth.Group("tempo")


def _blend(a, b, t):
    """t of the way from colour a to colour b, in 565"""
    ra, ga, ba = (a >> 11) & 31, (a >> 5) & 63, a & 31
    rb, gb, bb = (b >> 11) & 31, (b >> 5) & 63, b & 31
    return (int(ra + (rb - ra) * t) << 11) | (int(ga + (gb - ga) * t) << 5) | int(ba + (bb - ba) * t)


class Tempo(ui.App):
    def build(self):
        self.ui.add(surfer.rect(0, 0, W, H, C_BG))
        self.ui.add(surfer.label("tempo", 10, 10, C_HEAD, ui.FONT_BIG))
        self.ui.add(surfer.label("a beat tracker on the audio input, in C",
                                 130, 22, C_DIM, ui.FONT_SMALL))
        side = min(W, H) // 2
        self.light = surfer.rect((W - side) // 2, (H - side) // 2 - 10, side, side, C_OFF)
        self.ui.add(self.light)
        self.bpm = surfer.label("", 10, 70, C_INK, ui.FONT_BIG)
        self.ui.add(self.bpm)
        self.info = surfer.label("", 10, 110, C_DIM, ui.FONT_MID)
        self.ui.add(self.info)
        self.ui.add(surfer.label("kick on the beat", W - 200, 74, C_INK, ui.FONT_MID))
        self.kick_box = surfer.checkbox(W - 236, 70)
        self.kick_box.callback = self.set_kick
        self.ui.add(self.kick_box)
        self.note = surfer.label("no beat tracker in this build" if c_amy is None
                                 else "", 10, H - 40, C_DIM, ui.FONT_MID)
        self.ui.add(self.note)

        self.kit = None                           # the GM kit, made when the switch goes on
        self.seq = None                           # ...with a ring of four one-shot slots
        self.slot = 0
        self.kick = False
        self.fade = 0
        self.last_beats = 0
        self.scheduled = -1                       # the beat index a hit is written for
        self.bpm_text = self.info_text = None

    # -- the switch ---------------------------------------------------------

    def set_kick(self, on):
        self.kick = bool(on)
        if self.kick and self.kit is None:
            self.kit = snd.DrumSynth(kit=0)       # 36 is the kick
            self.seq = snd.Seq(4)

    # -- the frame ------------------------------------------------------

    def frame(self):
        if c_amy is None:
            return True
        beats, bpm, conf, last_ms, next_ms, onsets, level, now_ms = c_amy.beat()
        if beats != self.last_beats:
            self.last_beats = beats
            self.fade = FADE
        if self.fade > 0:
            self.light.set_color(_blend(C_OFF, C_ON, self.fade / float(FADE)))
            self.fade -= 1
        elif self.fade == 0:
            self.light.set_color(C_OFF)
            self.fade = -1
        # labels retitle only when their words change: a set_text is a
        # relayout and a damage, and sixty of them a second is a cost
        # for nothing on a line that changes twice a second
        t1 = "%.1f BPM" % bpm if bpm else "listening..."
        if t1 != self.bpm_text:
            self.bpm_text = t1
            self.bpm.set_text(t1)
        t2 = ("beats %d   onsets %d   confidence %.2f   level %.3f"
              % (beats, onsets, conf, level))
        if t2 != self.info_text:
            self.info_text = t2
            self.info.set_text(t2)
        # the kick: written into the sequencer for the NEXT grid point,
        # once per beat index. next_ms is amy's clock; so is now_ms.
        if self.kick and bpm and next_ms and self.scheduled != beats + 1:
            lead = next_ms - now_ms
            if LEAD_MS < lead < 3000:
                tick = synth.seq_tick() + synth.ms_ticks(lead)
                self.seq.oneshot(self.slot, tick, synth=self.kit.number, note=36, vel=1.0)
                self.slot = (self.slot + 1) % 4
                self.scheduled = beats + 1
        return True

    def activate(self):
        snd.unmute()

    def deactivate(self):
        snd.mute()

    def closing(self):
        snd.release()


APP = Tempo()              # on the module, so the prompt can reach it
APP.present()
if __name__ == "__main__":
    ui.run_standalone()
