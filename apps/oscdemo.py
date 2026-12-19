"""oscdemo -- a small choir, sung by a C oscillator.

examples/osc.c in the drawer is an oscillator written in C, compiled on
the machine by `cc` (docs/c_cc.md): a voice that makes vowels, which is a
sound AMY's own waves do not have. This compiles it, gives it six voices,
a slow envelope and a reverb, and walks it through four chords.

    edit("examples/osc.c")      change it, save, come back and press r

Notes already sounding carry on with the new code, so the edit is heard
at once. A file that will not compile leaves the last good one singing
and shows the line and the reason.

    space: pause   r: recompile   ^Q: quit
"""

import surfer
import synth
import ui
import cc

BEAT_MS = 2600                      # one chord
CHORDS = (                          # D minor, Bb, F, C -- low and wide
    (38, 50, 57, 62, 65),
    (34, 46, 53, 58, 62),
    (41, 48, 53, 57, 60),
    (36, 48, 55, 60, 64),
)
snd = synth.Group("oscdemo")
F = ui.fit        # a length from the 1024x546 layout, on this screen


class Oscdemo(ui.App):
    def build(self):
        self.step = 0
        self.held = ()
        self.playing = True
        self.voice = None
        ink = surfer.rgb(230, 232, 240)
        dim = surfer.rgb(150, 154, 168)
        self.ui.add(surfer.rect(0, 0, ui.W, ui.APP_H, surfer.rgb(24, 22, 40)))
        self.ui.add(surfer.label("a choir, sung by examples/osc.c",
                                 F(30), F(30), ink, ui.FONT_BIG))
        self.ui.add(surfer.label(
            "space pauses.  edit(\"examples/osc.c\"), save, come back, press r.",
            F(30), F(80), dim, ui.FONT_MID))
        self.status = surfer.label(" " * 70, F(30), F(120), ink, ui.FONT_MID)
        self.ui.add(self.status)
        self.compile()
        if self.voice is not None:
            snd.fx(reverb="0.7,0.9,0.4,3000")
            self.chord()
            self.ui.every(BEAT_MS, self.chord)

    def compile(self):
        """Compile osc.c into slot 0. A file that will not compile leaves
        the last good one singing and says which line."""
        try:
            prog = cc.osc(cc.example("osc.c"))
        except Exception as e:
            self.say(str(e))
            return
        if self.voice is None:
            # AMY's envelope goes round the C: a slow swell, a long tail
            self.voice = snd.Synth(
                polyphony=6,
                patch_string=cc.patch(bp0="400,1,1500,0.8,1800,0"))
        self.say("compiled: %d bytes of code, %s" % (
            prog.size()[0],
            "native" if cc.native() else "interpreted"))

    def say(self, text):
        self.status.set_text(text[:70])

    def chord(self):
        if not self.playing or self.voice is None:
            return True
        for n in self.held:
            self.voice.send(note=n, vel=0)
        self.held = CHORDS[self.step % len(CHORDS)]
        for n in self.held:
            self.voice.send(note=n, vel=0.5)
        self.step += 1
        return True

    def frame(self):
        for k in surfer.keys():
            if k[0] != surfer.KEY_TEXT:
                continue
            if k[1] == " ":
                self.playing = not self.playing
                if not self.playing and self.voice is not None:
                    self.voice.all_off()
                    self.held = ()
                self.say("playing" if self.playing else "paused")
            elif k[1] == "r":
                self.compile()
        return True

    def deactivate(self):
        snd.mute()

    def activate(self):
        snd.unmute()

    def closing(self):
        snd.release()
        cc.osc_off()


Oscdemo().present()
