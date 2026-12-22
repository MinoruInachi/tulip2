# Voices — Tulip 2's synth playground. A multitouch piano across the
# bottom; above it the Juno-6 and DX7 patch banks as scrolling lists and
# a MIDI channel selector. Tap a patch, play.
#
# The keyboard is NOT built from widgets: it reads surfer.touches() —
# the multitouch poll API (GT911 track ids on device, the held mouse on
# desktop) — and diffs contacts against last frame. A finger sliding
# from key to key retriggers; sliding or lifting OFF the keyboard is a
# note-off (contact-id diffing makes that free); several fingers on one
# key refcount so no note sticks. amy.send(synth=channel, ...) plays.
import time

import surfer

import ui

# The screen an app gets. NOT the panel: the task bar owns the bottom
# ui.BAR_H of it permanently, and anything drawn below APP_H is behind
# it. surfer.init() below still takes the physical ui.H.
W, H = ui.W, ui.APP_H
F = ui.fit          # a length from the 1024x546 layout, on this screen

# tulip2's UI faces, surfer built-ins by name (see tulip.py): Adobe X11
# Helvetica, a real bitmap face at each designed size.
FONT_SMALL, FONT_BIG = ui.FONT_SMALL, ui.FONT_BIG
# keyboard occupies KB_Y..H. The white keys' black-free strip is what a
# finger aims at, and it ends on the task bar: at 380 and 58% it was
# 70 px on the 7" and a finger reaching for it often landed on the bar.
KB_Y = F(340)
KB_H = H - KB_Y
NWHITE = 21                   # 3 octaves
BLACK_H = int(KB_H * 0.54)
VEL = 0.9
NUM_VOICES = 8

try:
    import c_amy
    import amy
    SND = c_amy.start()
except ImportError:
    SND = False

try:
    from voices_patches import PATCHES
except ImportError:
    PATCHES = ["patch %d" % i for i in range(256)]

# ---- the house purple (same family as gamma9001) ----
C_BG = surfer.rgb(26, 18, 38)
C_TOP = surfer.rgb(68, 52, 101)
C_PANEL = surfer.rgb(45, 33, 74)
C_TEXT = surfer.rgb(232, 224, 244)
C_DIM = surfer.rgb(202, 191, 228)
C_TITLE = surfer.rgb(255, 177, 77)
C_LIST = surfer.rgb(23, 16, 43)
C_SEL = surfer.rgb(255, 140, 26)
C_MARK = surfer.rgb(122, 107, 163)
C_WHITE = surfer.rgb(232, 228, 240)
C_WHITE_ON = surfer.rgb(255, 177, 77)
C_BLACK = surfer.rgb(23, 16, 43)
C_BLACK_ON = surfer.rgb(255, 140, 26)

state = {"channel": 1, "patch": 0, "octave": 3}   # octave = MIDI C octave


# ------------------------------------------------------------------ sound
def apply_patch():
    if SND:
        amy.send(synth=state["channel"], patch=state["patch"],
                 num_voices=NUM_VOICES)


def note_on(midi):
    if SND:
        amy.send(synth=state["channel"], note=midi, vel=VEL)


def note_off(midi):
    if SND:
        amy.send(synth=state["channel"], note=midi, vel=0)


def all_off():
    if SND:
        # no note: note=0, vel=0 forgets the notes without stopping them
        amy.send(synth=state["channel"], vel=0)


# ------------------------------------------------------------------ keyboard
# geometry: NWHITE white keys across the full width; black keys sit
# between whites in the 2-3 pattern, hit-tested first (they're on top)
WHITE_SEMIS = [0, 2, 4, 5, 7, 9, 11]
BLACK_AFTER = {0: 1, 1: 3, 3: 6, 4: 8, 5: 10}   # white idx in octave -> semi


def white_x(i):
    return i * W // NWHITE


def key_at(x, y):
    """(x, y) -> MIDI note, or None when outside the keyboard."""
    if y < KB_Y or y >= H or x < 0 or x >= W:
        return None
    base = (state["octave"] + 1) * 12          # C of the base octave
    if y < KB_Y + BLACK_H:                     # black keys first (on top)
        for i in range(NWHITE):
            oi = i % 7
            if oi in BLACK_AFTER and i + 1 < NWHITE:
                bx = white_x(i + 1) - W // (NWHITE * 3)
                bw = 2 * W // (NWHITE * 3)
                if bx <= x < bx + bw:
                    return base + (i // 7) * 12 + BLACK_AFTER[oi]
    wi = x * NWHITE // W
    return base + (wi // 7) * 12 + WHITE_SEMIS[wi % 7]


class Keyboard:
    """Draws the keys and turns surfer.touches() into note on/offs."""

    def __init__(self, parent):
        self.white = []
        self.black = {}                        # midi-offset-in-view -> rect
        for i in range(NWHITE):
            x = white_x(i)
            w = white_x(i + 1) - x
            r = surfer.rect(x + 1, KB_Y, w - 2, KB_H, C_WHITE)
            parent.add(r)
            self.white.append(r)
        for i in range(NWHITE):
            oi = i % 7
            if oi in BLACK_AFTER and i + 1 < NWHITE:
                bx = white_x(i + 1) - W // (NWHITE * 3)
                bw = 2 * W // (NWHITE * 3)
                r = surfer.rect(bx, KB_Y, bw, BLACK_H, C_BLACK)
                parent.add(r)
                self.black[(i // 7) * 12 + BLACK_AFTER[oi]] = r
        self.held = {}                         # contact id -> midi note
        self.count = {}                        # midi note -> finger count

    def _paint(self, midi, on):
        base = (state["octave"] + 1) * 12
        off = midi - base
        if off in self.black:
            self.black[off].set_color(C_BLACK_ON if on else C_BLACK)
            return
        octv, semi = off // 12, off % 12
        if semi in WHITE_SEMIS:
            wi = octv * 7 + WHITE_SEMIS.index(semi)
            if 0 <= wi < NWHITE:
                self.white[wi].set_color(C_WHITE_ON if on else C_WHITE)

    def _press(self, midi):
        n = self.count.get(midi, 0)
        self.count[midi] = n + 1
        if n == 0:
            note_on(midi)
            self._paint(midi, True)

    def _release(self, midi):
        n = self.count.get(midi, 0) - 1
        if n <= 0:
            self.count.pop(midi, None)
            note_off(midi)
            self._paint(midi, False)
        else:
            self.count[midi] = n

    def frame(self, pts):
        """pts: iterable of (id, x, y). The whole multitouch engine:
        new contact on a key -> on; contact moved to another key ->
        off+on (glide); moved off the keyboard or lifted -> off."""
        seen = {}
        for cid, x, y in pts:
            seen[cid] = key_at(x, y)
        for cid, midi in list(self.held.items()):
            now = seen.get(cid)
            if now != midi:
                self._release(midi)
                del self.held[cid]
        for cid, midi in seen.items():
            if midi is not None and self.held.get(cid) != midi:
                self.held[cid] = midi
                self._press(midi)

    def silence(self):
        for midi in list(self.count):
            note_off(midi)
            self._paint(midi, False)
        self.count.clear()
        self.held.clear()


# ------------------------------------------------------------------ ui
def tappable(node, fn):
    down = [0, 0]

    def touch(phase, x, y):
        if phase == surfer.TOUCH_DOWN:
            down[0], down[1] = x, y
        elif phase == surfer.TOUCH_UP:
            dx, dy = x - down[0], y - down[1]
            if dx * dx + dy * dy < 36:
                fn()
    node.on_touch = touch


ROWH = F(30)


def patch_list(root, x, w, title, base, count, on_pick):
    """One scrolling patch bank; returns the select-highlight setter."""
    root.add(surfer.rect(x, F(52), w, KB_Y - F(60), C_PANEL))
    root.add(surfer.label(title, x + F(12), F(60), C_TITLE, FONT_SMALL))
    sv = surfer.scrollview(x + F(6), F(86), w - F(12), KB_Y - F(100))
    root.add(sv)
    rows = []
    for i in range(count):
        r = surfer.rect(F(2), i * ROWH + 1, w - F(32), ROWH - 2, C_LIST)
        sv.add(r)
        lb = surfer.label(PATCHES[base + i][:24], F(12), i * ROWH + F(8),
                          C_TEXT,
                         FONT_SMALL)
        sv.add(lb)
        rows.append(r)
        # the label overlays the rect as a SIBLING: a tap on the text
        # hits the label and bubbles to the scrollview, not the rect —
        # both need the handler or taps on text land nowhere
        tappable(r, lambda p=base + i: on_pick(p))
        tappable(lb, lambda p=base + i: on_pick(p))
    def mark(patch):
        for i, r in enumerate(rows):
            r.set_color(C_SEL if base + i == patch else C_LIST)
    return mark


class Voices(ui.App):
    def build(self):
        root = self.ui
        root.add(surfer.rect(0, 0, W, H, C_BG))
        root.add(surfer.rect(0, 0, W, F(48), C_TOP))
        root.add(surfer.label("Voices", F(16), F(8), C_TEXT, FONT_BIG))
        self.patch_lbl = surfer.label(PATCHES[0][:32], F(140), F(14),
                                      C_TITLE,
                                      FONT_SMALL)
        root.add(self.patch_lbl)

        self.kb = Keyboard(root)
        self.marks = []
        self.marks.append(patch_list(root, F(8), F(330), "Juno-6", 0, 128,
                                     self.pick))
        self.marks.append(patch_list(root, F(346), F(330), "DX7", 128, 128,
                                     self.pick))

        # ---- right panel: MIDI channel + octave
        px = self.px = F(684)
        root.add(surfer.rect(px, F(52), W - px - F(8), KB_Y - F(60),
                             C_PANEL))
        root.add(surfer.label("MIDI channel", px + F(12), F(60), C_TITLE,
                              FONT_SMALL))
        self.ch_mark = surfer.rect(px + F(10), F(86), F(74), F(32), C_MARK)
        root.add(self.ch_mark)

        for i in range(16):
            b = surfer.button(px + F(12 + (i % 4) * 78),
                              F(88 + (i // 4) * 40),
                              F(70), F(28), str(i + 1) + (" dr" if i + 1 == 10
                                                    else ""))
            root.add(b)
            b.callback = lambda _v, c=i + 1: self.set_channel(c)

        root.add(surfer.label("octave", px + F(12), F(262), C_DIM,
                              FONT_SMALL))
        # the octave sits centred between its two buttons, by measuring
        # the label (its width changes with the text and the face)
        self.oct_cx = px + (F(12) + F(60) + F(210)) // 2
        self.oct_cy = F(284) + F(30) // 2
        self.oct_lbl = surfer.label("C%d" % state["octave"], 0, 0, C_TEXT,
                                    FONT_BIG)
        root.add(self.oct_lbl)
        self._place_oct()

        down_b = surfer.button(px + F(12), F(284), F(60), F(30), "oct -")
        up_b = surfer.button(px + F(210), F(284), F(60), F(30), "oct +")
        root.add(down_b)
        root.add(up_b)
        down_b.callback = lambda _v: self.shift_oct(-1)
        up_b.callback = lambda _v: self.shift_oct(1)

        apply_patch()

        try:
            import os
            self.shot = os.getenv("SURF_SHOT")
        except (ImportError, AttributeError):
            self.shot = None
        self.frames = 0

    def pick(self, p):
        state["patch"] = p
        self.patch_lbl.set_text(PATCHES[p][:32])
        self.kb.silence()
        apply_patch()
        for m in self.marks:
            m(p)

    def set_channel(self, ch):
        self.kb.silence()
        state["channel"] = ch
        self.ch_mark.x_pos = self.px + F(10 + ((ch - 1) % 4) * 78)
        self.ch_mark.y_pos = F(86 + ((ch - 1) // 4) * 40)
        apply_patch()

    def shift_oct(self, d):
        o = max(0, min(6, state["octave"] + d))
        if o != state["octave"]:
            self.kb.silence()
            state["octave"] = o
            self.oct_lbl.set_text("C%d" % o)
            self._place_oct()

    def _place_oct(self):
        n = self.oct_lbl
        n.x_pos = self.oct_cx - n.w // 2
        n.y_pos = self.oct_cy - n.h // 2

    def silence(self, release=False):
        """deactivate: stop the notes. quit: hand the voices back too —
        every MIDI channel you touched has 8 of AMY's oscillators
        allocated to it, and they are not freed by falling silent."""
        self.kb.silence()
        all_off()
        if release and SND:
            for ch in range(1, 17):
                amy.send(synth=ch, num_voices=0)

    # deactivate as well as closing: a held note would sustain for as
    # long as you were away, since AMY keeps sounding whatever it was
    # last told.
    def deactivate(self):
        self.silence()

    def closing(self):
        self.silence(release=True)

    def frame(self):
        for _k in surfer.keys():
            pass
        self.kb.frame(surfer.touches())

        if self.shot:
            self.frames += 1
            kb = self.kb
            if self.frames == 4:
                # keyboard engine self-test with synthetic contacts:
                # press C, glide to D, drag off the bottom edge is
                # impossible (edge of screen) so drift above the keys
                kb.frame([(7, white_x(0) + 10, KB_Y + KB_H - 10)])
                ok1 = len(kb.count) == 1
                kb.frame([(7, white_x(1) + 10, KB_Y + KB_H - 10)])
                ok2 = len(kb.count) == 1        # glid, old note released
                kb.frame([(7, white_x(1) + 10, KB_Y - 40)])
                ok3 = len(kb.count) == 0        # dragged off -> note off
                kb.frame([(1, white_x(2) + 5, H - 9),
                          (2, white_x(4) + 5, H - 9)])
                ok4 = len(kb.count) == 2        # two fingers, two notes
                kb.frame([])
                ok5 = len(kb.count) == 0        # both lifted
                print("kb engine:", "OK" if all((ok1, ok2, ok3, ok4, ok5))
                      else "FAIL %s" % [ok1, ok2, ok3, ok4, ok5])
            elif self.frames == 10:
                surfer.screenshot(self.shot + "_voices.ppm")
                return False
        return True


# Only bring the screen up when we ARE the program. Imported by a host
# (tulip mode: `import voices` at the REPL) the screen is already live,
# and surfer.init() on a live scene is the SOFT-RESET path — it
# invalidates every node the host still holds, tulip's console included.
if __name__ == "__main__":
    surfer.init(ui.W, ui.H)
Voices().present()
if __name__ == "__main__":
    ui.run_standalone()
