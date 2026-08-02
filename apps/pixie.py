"""pixie — a pixel image editor. NOT WRITTEN YET.

    import pixie

This is a placeholder with a real app's shape, so that atlas's Edit
button has somewhere to go today and the thing that replaces it is a
`build()` rather than a new file, a launcher entry, an icon and a task
bar slot.

**THE HANDOVER IS ALREADY REAL**, and that is the part worth having
early. atlas writes what you selected through `appdata` — path, name,
size and the service to fetch it from — and pixie reads it here. A file
rather than a module-level handshake, because the two are separate
screens with separate lifetimes: pixie must come up the same whether
atlas is still running, has quit, or was never open in this session
(`import pixie` at the prompt is a perfectly good way in). So this
screen already tells you what it WOULD open, which is the half that
proves the wire works.
"""
import surfer

import appdata
import ui

W, H = ui.W, ui.APP_H

C_BG = surfer.rgb(18, 22, 30)
C_TOP = surfer.rgb(38, 48, 66)
C_TEXT = surfer.rgb(226, 232, 240)
C_DIM = surfer.rgb(148, 163, 184)
C_ACC = surfer.rgb(252, 211, 77)


class Pixie(ui.App):
    def build(self):
        root = self.ui
        root.add(surfer.rect(0, 0, W, H, C_BG))
        root.add(surfer.rect(0, 0, W, 44, C_TOP))
        root.add(surfer.label("Pixie", 16, 10, C_TEXT, ui.FONT_BIG))

        title = surfer.label("coming soon", 0, H // 2 - 60, C_ACC,
                             ui.FONT_BIG)
        # Centred by MEASURING it — a label carries the width of its own
        # text once built, and an estimate in characters drifts the moment
        # the house font changes underneath. ui.py's rule.
        title.x_pos = (W - title.w) // 2
        root.add(title)

        sub = surfer.label("a pixel editor for Tulip", 0, H // 2 - 10, C_DIM,
                           ui.FONT_MID)
        sub.x_pos = (W - sub.w) // 2
        root.add(sub)

        # What atlas handed over, if anything did. Reported rather than
        # drawn, because there is nothing yet to draw it INTO.
        d = appdata.load("pixie", {}) or {}
        if d.get("path"):
            line = "waiting for you: %s  %sx%s" % (d.get("name", "?"),
                                                   d.get("w", "?"),
                                                   d.get("h", "?"))
            info = surfer.label(line, 0, H // 2 + 40, C_TEXT, ui.FONT_MID)
        else:
            info = surfer.label("pick a sprite in atlas and press Edit", 0,
                                H // 2 + 40, C_DIM, ui.FONT_MID)
        info.x_pos = (W - info.w) // 2
        root.add(info)

    def frame(self):
        return True


if __name__ == "__main__":
    surfer.init(ui.W, ui.H)
Pixie().present()
if __name__ == "__main__":
    ui.run_standalone()
