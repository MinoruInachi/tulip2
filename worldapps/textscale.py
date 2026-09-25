"""textscale — surfer.text_image, watched working.

Three strings baked once and SCALED every frame: the proportional house
face, the fixed-width one, and a line of emoji — which ride the bake the
same way they ride a label, as fallback-face glyphs, so a picture scales
beside the letters with no code knowing the difference.

The demo is the API's whole argument in motion: nothing re-renders per
frame. Each row is one bake at the face's own size and one sprite whose
`.scale` breathes — the compositor's transform (the PPA's SRM block on
the device), so the per-frame cost is three attribute writes and the
recentring arithmetic. A label could never do this: text nodes have no
transform, which is WHY text_image exists.

The readout labels update only when their one-decimal value moves —
set_text re-lays text, and sixty identical relayouts a second is work
nobody sees.
"""
import math

import surfer

import ui

W, H = ui.W, ui.APP_H

C_BG = surfer.rgb(16, 18, 26)
C_DIM = surfer.rgb(148, 163, 184)
C_ACC = surfer.rgb(252, 211, 77)

# (caption, face, text, colour) — one row each. The emoji row bakes at
# MID, whose fallback pictures are 16 px; at the top of the sweep they
# draw at ~96 px, which is the "does a picture survive scaling" half of
# the demo.
ROWS = (
    ("ui28 - the proportional house face", ui.FONT_BIG,
     "Chunky!", surfer.rgb(255, 120, 90)),
    ("mono16 - fixed width", ui.FONT_MONO,
     "SCALE ME", surfer.rgb(120, 230, 140)),
    ("emoji ride the bake like any glyph", ui.FONT_MID,
     surfer.emoji("fire") + " " + surfer.emoji("rocket") + " "
     + surfer.emoji("check"), surfer.rgb(235, 238, 245)),
)

S_MID, S_AMP = 3.2, 2.6          # the sweep: 0.6x .. 5.8x


class Textscale(ui.App):
    def build(self):
        self.t = 0.0
        self.rows = []
        self.ui.add(surfer.rect(0, 0, W, H, C_BG))
        band = (H - 56) // len(ROWS)
        y = 8
        for i, (cap, face, text, colour) in enumerate(ROWS):
            self.ui.add(surfer.label(cap, 16, y, C_DIM, ui.FONT_SMALL))
            img = surfer.text_image(text, colour, face)
            sp = surfer.sprite(img, 0, 0)
            self.ui.add(sp)
            ro = surfer.label("", W - 90, y, C_ACC, ui.FONT_SMALL)
            self.ui.add(ro)
            self.rows.append({"img": img, "sp": sp, "ro": ro,
                              "cy": y + 24 + (band - 24) // 2,
                              "shown": "", "phase": i * 2.1})
            y += band
        self.ui.add(surfer.label(
            "one bake, one sprite, .scale per frame - "
            "whole multiples stay crisp", 16, H - 26, C_DIM,
            ui.FONT_SMALL))

    def frame(self):
        self.t += 0.025
        for r in self.rows:
            s = S_MID + S_AMP * math.sin(self.t + r["phase"])
            sp, img = r["sp"], r["img"]
            sp.scale = s
            # Centred at every size: the node's own w/h track the
            # scale, but the anchor is the top-left, so the maths is
            # ours to do.
            sp.x_pos = int(W // 2 - img.w * s / 2)
            sp.y_pos = int(r["cy"] - img.h * s / 2)
            now = "%.1fx" % s
            if now != r["shown"]:
                r["shown"] = now
                r["ro"].set_text(now)
        return True

    def closing(self):
        # Sprites first, then images — a sprite outliving its pixels
        # draws from freed memory and exits with status 0, no traceback.
        for r in self.rows:
            r["sp"].destroy()
            r["img"].destroy()
        del self.rows[:]


if __name__ == "__main__":
    surfer.init(ui.W, ui.H)
Textscale().present()
if __name__ == "__main__":
    ui.run_standalone()
