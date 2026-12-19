# Settings — fonts, colours, the synth, wifi and the clock, on TABS.
#
# What it changes is `prefs`, which is one file of plain Python in the
# user's own directory, read at boot. Everything here applies LIVE where
# that is possible, because a settings screen you have to reboot to
# believe is a settings screen you stop trusting:
#
#   fonts      the four slots take effect for anything drawn AFTER the
#              change (surfer bakes a label's face when the node is made),
#              so the picker previews every face in itself and the REPL
#              catches up on the next boot
#   colour     immediately: the console grid recolours under you
#   volume     immediately: one machine-wide AMY message
#   time       the zone is device-only (clock.py); where the host owns it
#              the row says so and offers nothing
#   wifi       device only: the fields are what wifi.start() reads at boot
#   update     asks the firmware mirror what is newest (python/update.py
#              is the protocol) and offers whatever THIS machine can do
#              about it: web reloads, a mac .app downloads and swaps
#              itself, a board is handed the zip URL for a USB flash
#
# Save writes the file. Nothing is written until you do.
#
# THE CATEGORIES ARE A COLUMN DOWN THE LEFT and the page is the rest.
# All of this used to be on ONE screen: four panels tiled into 1024x546
# with the save row squeezed under them, and every new setting made the
# fit worse — the time row went in at 34px tall because that was the gap
# left. Then it was eight TABS across the top (surfer's `tabs` widget,
# which this app is why exists), and a ninth would not have fit the
# strip at a readable width. A column takes a new category as one more
# row — nine fit with room for several more — and it is the shape every
# settings app a person already knows has. `Sidebar` below is the
# column: it keeps the tabs widget's SURFACE (`.value`, `.page(i)`, a
# callback) so nothing on a page had to learn it changed.
#
# The sidebar owns the showing and hiding — `page(i)` is a group, and
# nothing on a page ever touches `hidden`. That matters more than it
# sounds: `hidden` is write-only on a node, so a page doing this by hand
# keeps its own shadow of which page is up and gets it wrong the first
# time a page is added later.
#
# The three buttons that act on the WHOLE FILE — reboot, defaults, save —
# stay outside the pages, at the top right. They are not a setting; they
# are what you do to the settings, and a save button living on one page
# reads as saving that page.
import sys

import surfer

import panel
import splash
import stings
import prefs
import clock
import wifi
import synth
import ui
import update
try:
    import c_usb            # the gadget port: device only
except ImportError:
    c_usb = None

# The blurb's ceiling, and it is the SERVER's — a field that let you
# type past what the service will take is a save that fails after the
# typing. worldnet carries the number so both ends read one.
import worldnet as _wn
ABOUT_MAX = _wn.MAX_ABOUT

# The screen an app gets. NOT the panel: the task bar owns the bottom
# ui.BAR_H of it permanently, and anything drawn below APP_H is behind
# it. surfer.init() below still takes the physical ui.H.
W, H = ui.W, ui.APP_H
F = ui.fit        # a length from the 1024x546 layout, on this screen

FONT_SMALL, FONT_MID, FONT_BIG = ui.FONT_SMALL, ui.FONT_MID, ui.FONT_BIG

BG = surfer.rgb(22, 22, 28)
PANEL = surfer.rgb(34, 34, 42)
TAB_DIM = surfer.rgb(24, 24, 30)     # the tabs you are not on
INK = surfer.rgb(228, 230, 236)
DIM = surfer.rgb(140, 144, 156)
ACCENT = surfer.rgb(252, 211, 77)    # the Taskbar tab's picked-up app
SEL_INK = surfer.rgb(24, 24, 30)     # ...and readable lettering on it
ACC = surfer.rgb(120, 200, 255)
OK = surfer.rgb(90, 230, 130)
WARN = surfer.rgb(240, 150, 120)
ROWH = F(26)
REBOOT_ARM = 240      # frames the reboot button stays armed (~4s at 60)

# the category column down the left, and the page beside it
SIDE_X, SIDE_Y = F(16), F(60)
SIDE_W = F(172)
SIDE_ROW = F(40)              # 6.0 mm on the panel: a row a finger can pick
PAGE_X, PAGE_Y = SIDE_X + SIDE_W + F(8), SIDE_Y
PAGE_W, PAGE_H = W - PAGE_X - F(16), H - PAGE_Y - F(12)
CATEGORIES = ("Fonts", "Colours", "Synth", "Startup", "WiFi & Time",
              "World", "Taskbar", "Update", "Devices")

# What `ui.open_settings(page)` may name — the words a CALLER uses, so
# they are short and stable rather than the row's display string, which
# is a wording choice this table exists to insulate against.
PAGE_INDEX = {"fonts": 0, "colours": 1, "synth": 2, "startup": 3,
              "wifi": 4, "time": 4, "world": 5, "taskbar": 6, "update": 7,
              "devices": 8}


class Sidebar:
    """The category column, and the page each row shows.

    surfer.tabs' surface -- `.value` (an index, settable), `.page(i)` (a
    group to build into, positioned at the page's own origin so content
    is laid out from 0,0), `.callback(i)` on a tap -- over a column of
    rows, so the pages built for the tab strip did not have to change.
    A row is a GROUP with the handler on the group (the font list's
    rule: a handler on the rect under a label is dead where the label
    is); the selected one wears the page's own colour with an accent bar
    down its left edge, so the row and the page read as one piece, the
    tab-strip join by other means."""

    def __init__(self, root, names):
        self.names = names
        self.pages = []
        self.rows = []
        self.callback = None
        self._value = -1
        root.add(surfer.rect(SIDE_X, SIDE_Y, SIDE_W, PAGE_H, TAB_DIM))
        for i, name in enumerate(names):
            g = surfer.group(SIDE_X, SIDE_Y + i * SIDE_ROW)
            g.set_clip(SIDE_W, SIDE_ROW)
            bg = surfer.rect(0, 0, SIDE_W, SIDE_ROW, TAB_DIM)
            g.add(bg)
            mark = surfer.rect(0, 0, F(5), SIDE_ROW, ACC)
            g.add(mark)
            lb = surfer.label(name, F(18), 0, INK, FONT_MID)
            lb.y_pos = (SIDE_ROW - lb.h) // 2
            g.add(lb)
            g.on_touch = self._tap(i)
            root.add(g)
            self.rows.append((g, bg, mark))
            p = surfer.group(PAGE_X, PAGE_Y)
            p.set_clip(PAGE_W, PAGE_H)
            root.add(p)
            self.pages.append(p)
        self.value = 0

    def _tap(self, i):
        def on(phase, _x, _y):
            if phase == surfer.TOUCH_DOWN and i != self._value:
                self.value = i
                if self.callback is not None:
                    self.callback(i)
        return on

    def page(self, i):
        return self.pages[i]

    @property
    def value(self):
        return self._value

    @value.setter
    def value(self, i):
        i = int(i) % len(self.pages)
        self._value = i
        for j, (g, bg, mark) in enumerate(self.rows):
            sel = j == i
            bg.set_color(PANEL if sel else TAB_DIM)
            mark.hidden = not sel
            self.pages[j].hidden = not sel

    def row_rect(self, i):
        """Where row i is on the screen, for a test's finger."""
        return (SIDE_X, SIDE_Y + i * SIDE_ROW, SIDE_W, SIDE_ROW)

# the four font slots, in the order they are shown
SLOTS = (("font_small", "labels"), ("font_mid", "body"),
         ("font_big", "titles"), ("font_mono", "console"))


class Settings(ui.App):

    @property
    def focused(self):
        """The field with the keyboard -- the ring's, read here for the
        tests that ask the app."""
        return self.ring.focused

    def build(self):
        root = self.ui
        root.add(surfer.rect(0, 0, W, H, BG))
        root.add(surfer.label("Settings", F(24), F(12), INK, FONT_BIG))
        note = surfer.label("", F(200), F(22), DIM, FONT_SMALL)
        root.add(note)

        def say(msg):
            note.set_text(msg)

        # ---------------------------------------------------- the whole file
        #
        # Reboot / defaults / save, top right and OUTSIDE the tabs: they act
        # on every page at once. Reboot keeps its distance from the other two
        # because it is the one button here you cannot take back.
        reboot_b = surfer.button(W - F(380), F(14), F(110), F(32), "reboot")
        reset_b = surfer.button(W - F(244), F(14), F(110), F(32),
                                "defaults")
        save_b = surfer.button(W - F(124), F(14), F(110), F(32), "save")
        for b in (reboot_b, reset_b, save_b):
            root.add(b)

        # THE SELECTED ROW IS DRAWN IN THE PAGE'S OWN COLOUR, which is what
        # makes the column and the page read as one piece rather than a
        # list standing near a panel. PANEL goes to the sidebar and to
        # the page rects both.
        tabs = Sidebar(root, CATEGORIES)
        (fonts_p, colour_p, synth_p, start_p, net_p, world_p,
         tb_p, upd_p, dev_p) = (tabs.page(i) for i in range(len(CATEGORIES)))
        for p in (fonts_p, colour_p, synth_p, start_p, net_p, world_p, tb_p,
                  upd_p, dev_p):
            p.add(surfer.rect(0, 0, PAGE_W, PAGE_H, PANEL))

        # ------------------------------------------------------- text fields
        #
        # ONE FOCUSED FIELD, AND THE APP DECIDES WHICH. surfer's
        # `ti.focus()` only sets the draw-the-caret flag — `ti.key()`
        # types into the field regardless — so "feed every field and let
        # focus sort it out" types every keystroke into ALL of them at
        # once. That is exactly how this app shipped: reported as all
        # three World fields filling with the same characters. The world
        # app never had the bug because it does what this now does —
        # track the focused field itself and feed keys to it alone.
        #
        # The plate is a GROUP with the handler on the group (the font
        # list's own rule, three paragraphs up): a handler on the rect
        # would be dead under the textinput drawn over it, and a bare
        # textinput takes no taps at all — which is why tapping these
        # fields used to do nothing.
        #
        # ui.Fields is that tracking, and Tab: it walks the fields on the
        # page that is up, top to bottom, and wraps -- ssid, Tab,
        # password. A field is LIVE only while its own tab is showing,
        # so Tab from the wifi password never lands in the World tab's
        # e-mail box.
        FIELD = surfer.rgb(18, 18, 24)
        FIELD_ON = surfer.rgb(44, 54, 78)      # the focused one, visibly so
        self.ring = ui.Fields(on=FIELD_ON, off=FIELD)
        pages = (fonts_p, colour_p, synth_p, start_p, net_p, world_p, tb_p,
                 upd_p, dev_p)

        def on_page(parent):
            for i, p in enumerate(pages):
                if p is parent:
                    return lambda i=i: self.tabs.value == i
            return None

        def focus_field(ti):
            self.ring.focus(ti)
        self.focus_field = focus_field

        def field_at(parent, x, y, w, text="", mask=None):
            g = surfer.group(x, y)
            g.set_clip(w, F(30))
            bg = surfer.rect(0, 0, w, F(30), FIELD)
            g.add(bg)
            ti = surfer.textinput(F(6), F(6), w - F(12), INK, FONT_SMALL)
            ti.text = text
            if mask:
                ti.mask = mask
            g.add(ti)

            def hit(phase, _x, _y, ti=ti):
                # A recolour and a flag — no node is made or destroyed,
                # so acting inside the touch dispatch is legal here.
                if phase == surfer.TOUCH_DOWN:
                    focus_field(ti)
            # ON BOTH NODES. The textinput has a C touch handler of its
            # own (a tap places the caret), so a tap on the text row is
            # dispatched THERE and a handler on the group below it never
            # fires — the group only catches the plate's margins. The
            # binding chains a Python on_touch after the caret move, so
            # this is the supported way to hear those taps.
            ti.on_touch = hit
            g.on_touch = hit
            parent.add(g)
            self.ring.add(ti, plate=bg, where=g, live=on_page(parent))
            return ti

        # ------------------------------------------------------------ fonts
        # One list of every face, drawn in ITSELF — the only honest way to
        # pick a font — and four slot buttons saying where the next pick
        # goes. Four dropdowns would have been the obvious build, but the
        # registry has 44 faces and a 44-item popup is taller than the screen.
        fonts_p.add(surfer.label("pick a slot, then a face", F(20), F(14),
                                 DIM, FONT_SMALL))

        armed = ["font_small"]
        slot_btns = {}
        for i, (key, label) in enumerate(SLOTS):
            b = surfer.button(F(20 + i * 116), F(36), F(108), F(28), "")
            fonts_p.add(b)
            slot_btns[key] = b

        slot_now = surfer.label("", F(20), F(72), INK, FONT_SMALL)
        fonts_p.add(slot_now)

        def slot_text():
            # the button says only which SLOT it is: putting the face name in
            # there wrapped the button open the moment someone picked ui48
            for key, label in SLOTS:
                slot_btns[key].label = ("[%s]" % label) if armed[0] == key else label
            slot_now.set_text("  ".join("%s %s" % (lab, prefs.get(k))
                                        for k, lab in SLOTS))

        mono_only = surfer.label("", F(20), F(90), DIM, FONT_SMALL)
        fonts_p.add(mono_only)
        SEL_BG = surfer.rgb(52, 84, 120)
        SEL_EDGE = surfer.rgb(120, 200, 255)

        # A page is as wide as the screen now, so the list is too: the
        # specimen has room to be a sentence rather than a word.
        LIST_W = PAGE_W - F(60)
        LIST_H = PAGE_H - F(120)
        sv = surfer.scrollview(F(16), F(110), LIST_W, LIST_H)
        fonts_p.add(sv)
        bar = surfer.scrollbar(PAGE_W - F(36), F(110), LIST_H)
        fonts_p.add(bar)
        rows = []
        row_of = {}          # face name -> (background rect, its plain colour)
        edges = []           # the accent bar down the selected row

        def fill_list():
            """Rebuild the face list. The console slot takes mono only — a
            textgrid sizes its cell from 'M' and surfer refuses anything
            proportional, so offering the rest would be offering an error."""
            for r in rows:
                r.detach()
            del rows[:]
            mono = armed[0] == "font_mono"
            names = surfer.fonts(True) if mono else surfer.fonts()
            mono_only.set_text("monospace only, for the console"
                               if mono else "%d faces" % len(names))
            y = 0
            for i, name in enumerate(names):
                # the row is as tall as the face needs: ui48 has a 65px line
                # and a fixed row height had it writing over its neighbours
                try:
                    h = max(ROWH, surfer.font(name).cell_h + F(4))
                except Exception:
                    continue                  # a face the binding will not take
                plain = (surfer.rgb(44, 44, 54) if i % 2
                         else surfer.rgb(38, 38, 47))
                # A GROUP per row, and the handler goes on THAT. The obvious
                # build — a handler on the background rect, with the name and
                # the specimen drawn over it — is unclickable where it counts:
                # a hit walks UP from the topmost node, and those labels are
                # the rect's SIBLINGS, so tapping the text finds nobody. You
                # end up hunting for the bare strip between them.
                row = surfer.group(0, y)
                row.set_clip(LIST_W - F(16), h)  # a group needs a size
                sv.add(row)
                rows.append(row)
                bgr = surfer.rect(0, 0, LIST_W - F(16), h - F(2), plain)
                row.add(bgr)
                row_of[name] = (bgr, plain)
                edge = surfer.rect(0, 0, F(4), h - F(2), SEL_EDGE)
                edge.hidden = True
                row.add(edge)
                edges.append((name, edge))
                nl = surfer.label(name, F(10), h // 2 - F(6), DIM,
                                  FONT_SMALL)
                if ui.FIT != 1.0:
                    nl.y_pos = (h - nl.h) // 2   # centred, past the design
                row.add(nl)

                row.add(surfer.label("Handgloves 123", F(120), F(2), INK,
                                     name))
                tap(row, name)
                y += h
            bar.set_range(y, LIST_H, 0)
            sv.scroll_to(0, 0)
            mark_selected()

        def mark_selected():
            """Show which face the armed slot is using. The button used to be
            the only feedback, which meant reading the far side of the panel
            to see the effect of a tap on this side."""
            cur = prefs.get(armed[0])
            for name, (bgr, plain) in row_of.items():
                bgr.set_color(SEL_BG if name == cur else plain)
            for name, edge in edges:
                edge.hidden = name != cur

        def tap(node, name):
            """A tap is a press and release without much travel. The bound is
            the scrollview's: it steals a gesture after 8px along the axis it
            scrolls, so anything looser here would be a tap the list has
            already turned into a scroll."""
            down = [0, 0]

            def touch(phase, x, y):
                if phase == surfer.TOUCH_DOWN:
                    down[0], down[1] = x, y
                elif phase == surfer.TOUCH_UP:
                    dx, dy = x - down[0], y - down[1]
                    if dx * dx + dy * dy < 64:
                        choose(name)
            node.on_touch = touch

        def choose(name):
            prefs.set(armed[0], name)
            setattr(ui, armed[0].upper(), name)
            if armed[0] == "font_small":
                surfer.widget_font(name)      # chrome built from here on
            slot_text()
            mark_selected()
            say("%s = %s  (existing text keeps its face until reboot)"
                % (armed[0], name))

        def arm(key):
            armed[0] = key
            slot_text()
            fill_list()
        for key, _label in SLOTS:
            slot_btns[key].callback = lambda _v, k=key: arm(k)

        bar.callback = lambda pos: sv.scroll_to(0, int(pos))

        # ----------------------------------------------------------- colour
        #
        # ONE picker, two targets. It was one because a second would not fit
        # beside it; it stays one now that there is room, because the two
        # buttons under it say which pref is being edited and a screen with
        # two identical pickers on it asks you to work out which is which.
        col_head = surfer.label("console background", F(20), F(14), ACC,
                                FONT_MID)
        colour_p.add(col_head)
        cp = surfer.colorpicker(F(20), F(48), F(200))
        colour_p.add(cp)
        # the picker is size + 6 + hue strip wide (231 for a 200 square), so
        # the swatch starts clear of it rather than on top of it
        swatch = surfer.rect(F(280), F(48), F(300), F(200),
                             surfer.rgb(36, 26, 62))
        colour_p.add(swatch)
        swatch_lbl = surfer.label("", F(280), F(256), DIM, FONT_SMALL)
        colour_p.add(swatch_lbl)

        # which pref the picker writes: "console_bg" or "taskbar_bg"
        col_target = ["console_bg"]

        def set_bg(col):
            key = col_target[0]
            prefs.set(key, col)
            swatch.set_color(col)
            swatch_lbl.set_text("0x%04x" % col)
            # live, both of them — a colour you have to reboot to see is one
            # you stop trusting.
            #
            # sys.modules, NOT `import tulip`: importing that name BOOTS a
            # Tulip (CLAUDE.md, "import tulip is a name amy also wants"), and
            # this runs from a touch handler — so `micropython
            # apps/settings.py` answered its first tap on the picker by
            # building a second machine on top of the first, screen and all.
            # The reboot button below already knew this; the picker did not.
            try:
                if key == "console_bg":
                    host = sys.modules.get("tulip")
                    if host is None:
                        say("colour: console is tulip's (standalone run)")
                        return
                    host.CONSOLE_BG = col
                    host.console.set_colors(surfer.rgb(255, 255, 255), col)
                else:
                    import taskbar
                    taskbar.set_color(col)
            except Exception as e:
                say("colour: %s" % e)
        cp.callback = set_bg

        def col_arm(key, text):
            col_target[0] = key
            col_head.set_text(text)
            cur = prefs.get(key)
            if cur is None:
                # never set: show what the thing is actually drawing now
                if key == "taskbar_bg":
                    import taskbar
                    cur = surfer.rgb(*taskbar.DEFAULT_BG)
                else:
                    cur = surfer.rgb(36, 26, 62)
            cp.value = cur
            swatch.set_color(cur)
            swatch_lbl.set_text("0x%04x" % cur)

        con_btn = surfer.button(F(20), F(264), F(100), F(30), "console")
        colour_p.add(con_btn)
        con_btn.callback = lambda _v: col_arm("console_bg", "console background")
        tb_btn = surfer.button(F(128), F(264), F(100), F(30), "taskbar")
        colour_p.add(tb_btn)
        tb_btn.callback = lambda _v: col_arm("taskbar_bg", "taskbar colour")

        # ------------------------------------------------------------ synth
        synth_p.add(surfer.label("volume", F(20), F(14), ACC, FONT_MID))
        vol_lbl = surfer.label("", F(200), F(18), DIM, FONT_SMALL)
        synth_p.add(vol_lbl)
        # wider than tall, so surfer gives a horizontal one
        vol = surfer.slider(F(20), F(48), F(420), F(44))
        synth_p.add(vol)
        synth_p.add(surfer.label("machine-wide and live: one AMY message, not "
                                 "a per-app setting", F(20), F(104), DIM,
                                 FONT_SMALL))

        def set_vol(v):
            # 0..2, so 1.0 (the default) sits in the middle of the throw
            value = round(v * 2.0, 2)
            prefs.set("volume", value)
            vol_lbl.set_text("%.2f   (1.00 is unity)" % value)
            synth.send(volume=value)
        vol.callback = set_vol

        # --------------------------------------------------------- startup
        # The sting and the screen, each its own switch: a machine on a
        # desk at 7 a.m. may want the picture and not the chord. Prefs,
        # so they ride the save button like everything else here. "try
        # it" runs the whole startup over this app with the switches as
        # they stand, from frame() -- it adds a group over everything,
        # which a touch handler may not.
        start_p.add(surfer.label("startup", F(20), F(14), ACC, FONT_MID))
        start_p.add(surfer.label("what Tulip 2 does as it comes up", F(120),
                                 F(18), DIM, FONT_SMALL))
        self.boot_boxes = {}
        by = F(52)
        for key, text in (("boot_sound", "play the startup sound"),
                          ("boot_screen", "show the startup screen")):
            cb = surfer.checkbox(F(20), by)
            start_p.add(cb)
            start_p.add(surfer.label(text, F(56), by + F(2), INK, FONT_SMALL))

            def on_boot(v, key=key):
                prefs.set(key, bool(v))
            cb.callback = on_boot
            cb.value = bool(prefs.get(key, True))
            self.boot_boxes[key] = cb
            by += F(34)
        start_p.add(surfer.label("the sound is the '%s' sting (python/stings.py) "
                                 "and the screen draws the tulip in time with it"
                                 % stings.STARTUP, F(20), by + F(6), DIM,
                                 FONT_SMALL))
        start_p.add(surfer.label("tune the sting in the sting app, in the Dev "
                                 "folder; its splash button runs the whole thing",
                                 F(20), by + F(26), DIM, FONT_SMALL))
        self.try_boot = False
        try_b = surfer.button(F(20), by + F(56), F(110), F(34), "try it")

        def ask_try(_v):
            self.try_boot = True
        try_b.callback = ask_try
        start_p.add(try_b)

        # ------------------------------------------------------ the mixer
        #
        # ONE ROW PER BUS, DRAWN FROM THE REGISTRY: every app that makes a
        # sound holds a bus (synth.py's rule), so what is playing on this
        # machine is a question the registry answers and the page only
        # draws. A slider per row is that app's own level under the
        # master above -- Group.volume() from a settings page -- and the
        # LED on the left is green while something under the tag LISTENS
        # to the audio input (pedals' AUDIO_IN0/1 oscs), which is the one
        # fact about a bus you cannot hear: a silent pedalboard and a
        # quiet one look the same.
        #
        # It is polled, not pushed: synth.py has no callback for "a bus
        # was allocated" and should not grow one for a settings page.
        # The set of (name, bus) is compared on a slow cadence while the
        # tab is up; a change REBUILDS the rows (from frame(), never from
        # a handler -- the taskbar tab's rule), and anything else is a
        # value written into a widget that already exists.
        MIX_Y = F(126)
        MIX_TOP = MIX_Y + F(28)
        MIX_ROW = F(34)
        MIX_COL = (PAGE_W - F(40)) // 2
        MIX_PER_COL = (PAGE_H - MIX_TOP - F(4)) // MIX_ROW
        synth_p.add(surfer.label("apps on the mixer", F(20), MIX_Y, ACC,
                                 FONT_MID))
        mix_note = surfer.label("", F(230), MIX_Y + F(4), DIM, FONT_SMALL)
        synth_p.add(mix_note)
        GREEN = surfer.rgb(70, 240, 120)
        mix = {"nodes": [], "key": None, "sliders": {}, "leds": {},
               "vals": {}, "shown": {}, "rects": {}, "n": 0, "bus0": None}

        def mix_monitor():
            """the USB monitor: the computer's audio added straight onto
            bus 0, which is the one input path no app's tag can own"""
            try:
                return bool(c_usb is not None and c_usb.audio_monitor()[0])
            except Exception:
                return False

        def mix_set(name, v):
            value = round(v * 2.0, 2)       # the master's throw: unity mid
            mix["vals"][name] = value
            synth.bus_volume(name, value)
            l = mix["shown"].get(name)
            if l is not None:
                l.set_text("%.2f" % value)

        def mix_build(rows):
            for n in mix["nodes"]:
                (n.node if hasattr(n, "node") else n).destroy()
            mix["nodes"] = []
            mix["sliders"] = {}
            mix["leds"] = {}
            mix["shown"] = {}
            mix["vals"] = {}
            mix["rects"] = {}       # each slider, in SCREEN coords, for a test

            def put(n):
                synth_p.add(n)
                mix["nodes"].append(n)
                return n

            # bus 0 first: the prompt, a MIDI keyboard, amy's defaults --
            # no slider, because the master above IS its level
            y = MIX_TOP
            led = put(surfer.led(F(22), y + F(9), GREEN))
            mix["bus0"] = led
            led.value = mix_monitor()
            put(surfer.label("shared bus 0", F(46), y + F(8), INK,
                             FONT_SMALL))
            put(surfer.label("the prompt, MIDI keyboards, amy's defaults;"
                             " the master is its level", F(150), y + F(8),
                             DIM, FONT_SMALL))
            i = 1
            for r in rows[:2 * MIX_PER_COL - 1]:
                col, k = divmod(i, MIX_PER_COL)
                x = F(20) + col * MIX_COL
                y = MIX_TOP + k * MIX_ROW
                name = r["name"]
                led = put(surfer.led(x + F(2), y + F(9), GREEN))
                led.value = r["input"]
                mix["leds"][name] = led
                put(surfer.label(name[:16], x + F(26), y + F(8), INK,
                                 FONT_SMALL))
                sub = "bus %d" % r["bus"]
                if r["muted"]:
                    sub += ", muted"
                put(surfer.label(sub, x + F(160), y + F(8), DIM, FONT_SMALL))
                sl = put(surfer.slider(x + MIX_COL - F(226), y + F(4),
                                       F(190), F(26)))
                sl.value = min(1.0, r["volume"] / 2.0)
                sl.callback = (lambda v, n=name: mix_set(n, v))
                mix["sliders"][name] = sl
                mix["rects"][name] = (PAGE_X + x + MIX_COL - F(226),
                                      PAGE_Y + y + F(4), F(190), F(26))
                mix["vals"][name] = r["volume"]
                mix["shown"][name] = put(surfer.label(
                    "%.2f" % r["volume"], x + MIX_COL - F(32), y + F(8), INK,
                    FONT_SMALL))
                i += 1
            if not rows:
                mix_note.set_text("nothing else is playing - a green light "
                                  "means that app hears the audio input")
            else:
                mix_note.set_text("%d app%s on %d of 15 buses; green means"
                                  " it hears the audio input"
                                  % (len(rows), "" if len(rows) == 1
                                     else "s", len(rows)))

        def mix_show():
            """rebuild when the SET of buses moved; refresh the rest"""
            rows = synth.mixer()
            key = tuple((r["name"], r["bus"], r["muted"]) for r in rows)
            if key != mix["key"]:
                mix["key"] = key
                mix_build(rows)
                return
            if mix["bus0"] is not None:
                mix["bus0"].value = mix_monitor()
            for r in rows:
                name = r["name"]
                led = mix["leds"].get(name)
                if led is not None:
                    led.value = r["input"]
                # an app moving its own volume (a fade, a knob) shows
                # here; a slider mid-drag is left alone, since the value
                # it just reported is the one the registry holds
                if abs(mix["vals"].get(name, r["volume"]) - r["volume"]) > 0.005:
                    mix["vals"][name] = r["volume"]
                    sl = mix["sliders"].get(name)
                    if sl is not None:
                        sl.value = min(1.0, r["volume"] / 2.0)
                    l = mix["shown"].get(name)
                    if l is not None:
                        l.set_text("%.2f" % r["volume"])

        def mix_frame():
            mix["n"] += 1
            if self.tabs.value != PAGE_INDEX["synth"]:
                return
            if mix["n"] % 20 == 0:
                mix_show()
        self.mix_show = mix_show
        self.mix_frame = mix_frame
        self.mix = mix
        mix_show()

        # ------------------------------------------------- the backlight
        #
        # ON THE SCREEN'S OWN PAGE would be nicer, but a fifth tab for one
        # slider is worse than a row on Colours — which is where you
        # already come to change how the machine LOOKS.
        #
        # DEVICE ONLY, and it says so rather than offering a dead control:
        # a laptop's screen belongs to the host OS and a browser has no
        # such notion. Same shape the wifi and timezone rows use.
        colour_p.add(surfer.label("screen brightness", F(20), F(308), ACC,
                                  FONT_MID))
        if not panel.supported():
            colour_p.add(surfer.label(
                "this screen is the host's to dim, not Tulip's",
                F(20), F(342), DIM, FONT_SMALL))
        else:
            bri_lbl = surfer.label("", F(250), F(312), DIM, FONT_SMALL)
            colour_p.add(bri_lbl)
            bri = surfer.slider(F(20), F(340), F(420), F(44))
            colour_p.add(bri)
            colour_p.add(surfer.label(
                "the slider runs from the dimmest this panel can light to "
                "full — it never goes dark, because a screen you cannot "
                "read is one you cannot find this control on",
                F(20), F(396), DIM, FONT_SMALL))

            def set_bri(v):
                # THE SLIDER'S TRAVEL IS THE USABLE RANGE, not 0..1. The
                # panel goes dark below ~0.2 (measured), so a raw 0..1
                # slider would spend its bottom fifth doing nothing —
                # and a dead zone reads as a broken control. from_slider
                # maps onto [floor, 1], with the floor coming from the
                # driver rather than a number copied into the app.
                #
                # THE SCREEN FOLLOWS THE FINGER, the file does not: this
                # runs on every frame of a drag, and prefs.set is memory
                # only — `save` at the top writes it.
                got = panel.brightness(round(panel.from_slider(v), 3))
                prefs.set("brightness", got)
                bri_lbl.set_text("%d%%%s" % (int(got * 100 + 0.5),
                                             "" if panel.pwm()
                                             else "   (on/off only)"))
            bri.callback = set_bri
            bri.value = panel.to_slider(prefs.get("brightness"))
            set_bri(bri.value)

        # ------------------------------------------------------------- time
        #
        # TWO MACHINES, and the page says which one you are on rather than
        # offering the same control to both. A laptop and a browser get the
        # zone from the host OS and there is nothing here to set — an offset
        # applied on top of a clock that is already local would just make it
        # wrong. The device keeps UTC and has no tz database, so its zone is
        # a number: minutes east, stepped in half hours because Kolkata and
        # Adelaide are not on the hour. See python/clock.py.
        net_p.add(surfer.label("time", F(20), F(14), ACC, FONT_MID))
        tz_lbl = surfer.label("", F(90), F(18), DIM, FONT_SMALL)
        net_p.add(tz_lbl)

        def _bar_refresh():
            """The bar reads the clock once a minute; a zone change or a sync
            is a change to the ANSWER rather than to the time, so it has to
            be told."""
            try:
                import taskbar
                taskbar.refresh_clock()
            except Exception as e:
                say("clock: %s" % e)

        def tz_show():
            t = clock.local()
            if clock.host_zone():
                # ASCII only in anything DRAWN: an em dash is not in the ui
                # faces and comes out as a missing-glyph box.
                tz_lbl.set_text("%02d:%02d  from the host" % (t[3], t[4]))
            else:
                tz_lbl.set_text("%02d:%02d   %s   %s"
                                % (t[3], t[4], clock.offset_text(),
                                   "synced" if clock.synced() else "not synced"))

        if not clock.host_zone():
            def tz_bump(by):
                clock.set_offset(clock.offset() + by)
                tz_show()
                _bar_refresh()

            tz_minus = surfer.button(F(430), F(10), F(44), F(30), "-")
            tz_plus = surfer.button(F(480), F(10), F(44), F(30), "+")
            tz_sync = surfer.button(F(534), F(10), F(110), F(30), "sync now")
            for b in (tz_minus, tz_plus, tz_sync):
                net_p.add(b)
            tz_minus.callback = lambda _v: tz_bump(-30)
            tz_plus.callback = lambda _v: tz_bump(30)

            # The button does not wait: clock.sync() sends one datagram and
            # returns, and the answer lands in a later tick — which is the
            # whole reason clock.py exists rather than a call to ntptime.
            def synced(_ok):
                tz_show()
                _bar_refresh()
            tz_sync.callback = lambda _v: clock.sync(done=synced)
        tz_show()

        # ------------------------------------------------------------- wifi
        _wifi_msg = [None]      # last string drawn; a label costs a repaint
        y = F(70)
        net_p.add(surfer.label("wifi", F(20), y, ACC, FONT_MID))
        if prefs.wifi_supported():
            # Live status, polled in frame() below. It is polled rather than
            # pushed because associating happens over SECONDS in wifi.poll()
            # on the host's tick, and a callback into a screen that may have
            # been quit by then is a worse bargain than reading a string.
            wstat = surfer.label("", F(90), y + F(4), DIM, FONT_SMALL)
            net_p.add(wstat)
            fields = {}
            for i, (key, label, mask) in enumerate((("wifi_ssid", "network", None),
                                                    ("wifi_password", "password",
                                                     "*"))):
                ry = y + F(40 + i * 40)
                net_p.add(surfer.label(label, F(20), ry + F(6), DIM,
                                       FONT_SMALL))
                fields[key] = field_at(net_p, F(120), ry, F(500),
                                       text=prefs.get(key) or "", mask=mask)

            def join(_pressed):
                """Save what is typed, then start associating. Returns at
                once — wifi.connect does not block, so the page stays live
                and the status label tells the story."""
                for k, f in fields.items():
                    prefs.set(k, f.text)
                prefs.save()
                wifi.connect(prefs.get("wifi_ssid"), prefs.get("wifi_password"))

            b = surfer.button(F(120), y + F(130), F(120), F(30), "connect")
            b.callback = join
            net_p.add(b)
            b2 = surfer.button(F(250), y + F(130), F(120), F(30), "forget")
            b2.callback = lambda _p: wifi.forget()
            net_p.add(b2)

            def wifi_frame():
                st = wifi.status()
                if st == "on":
                    msg = "connected: %s" % (wifi.ip() or "?")
                elif st == "connecting":
                    msg = "connecting..."
                elif st == "failed":
                    msg = "failed: %s" % (wifi.error() or "no reason given")
                else:
                    msg = "not connected"
                if msg != _wifi_msg[0]:
                    _wifi_msg[0] = msg
                    wstat.set_text(msg)
        else:
            net_p.add(surfer.label("device-only: this build uses the host's own "
                                   "networking", F(90), y + F(4), DIM,
                                   FONT_SMALL))
            fields = {}

            def wifi_frame():
                return

        # ------------------------------------------------------------ world
        #
        # THE MACHINE'S TULIP WORLD ACCOUNT, and the one place it is made
        # or entered. It used to be a dialog inside the world app, which
        # was the wrong drawer twice over: the token is a PREF (the
        # machine's credential, beside the wifi password), and a game
        # that wants "log in to save your high score" should be able to
        # send somebody HERE — `ui.world_login()` opens this app on this
        # tab — rather than growing a sign-in dialog of its own or
        # knowing the world app exists.
        #
        # These fields are DELIBERATELY NOT in `fields`: that dict is
        # "textinput per pref key" and do_save writes every entry to
        # prefs, which would put a plaintext password in
        # tulip_settings.py. The token lands in prefs by worldnet's own
        # hand, on a successful answer, and only the token.
        import worldnet
        world_p.add(surfer.label("tulip world account", F(20), F(14), ACC,
                                 FONT_MID))
        self.w_who = surfer.label("", F(260), F(18), DIM, FONT_SMALL)
        self.w_who_text = ""
        world_p.add(self.w_who)

        # NO EXPLAINER PARAGRAPH. There were two — what an account is
        # for, and what `about` is for — and between them they cost 60
        # rows of a 434-row page, which is what pushed the buttons off
        # the bottom once the blurb went in. A settings tab is a form
        # somebody came here on purpose to fill in; the labels beside
        # the fields already say what each one is, and "(public)" says
        # the one thing that is not obvious.
        # REPORTED, because a test cannot ask a node where it is on the
        # screen — `y_pos` is relative to the tabs page and nothing in
        # Python walks up to add the rest. taskbar.layout()'s contract,
        # and the reason it exists: the tap test used to carry its own
        # copy of this number and silently started tapping the wrong
        # field the moment the page was re-laid-out.
        self.world_tis = []
        # The label column is MEASURED past FIT 1.0: "about you (public)"
        # in the scaled face is wider than the 1024 column, so the
        # fields move right by what it needs. 0 at FIT 1.0.
        about_l = surfer.label("about you (public)", F(20), 0, DIM,
                               FONT_SMALL)
        WX = 0 if ui.FIT == 1.0 else max(0, F(30) + about_l.w - F(120))
        wy = F(48)
        self.world_field_y = []
        for key, label, mask in (("name", "username", None),
                                 ("pw", "password", "*"),
                                 ("email", "e-mail", None)):
            world_p.add(surfer.label(label, F(20), wy + F(6), DIM,
                                     FONT_SMALL))
            ti = field_at(world_p, WX + F(120), wy, F(500), mask=mask)
            setattr(self, "w_" + key, ti)
            self.world_tis.append(ti)
            self.world_field_y.append(wy)
            wy += F(36)

        self.w_mail = surfer.checkbox(WX + F(120), wy)
        world_p.add(self.w_mail)
        world_p.add(surfer.label("send me the occasional tulip e-mail",
                                 WX + F(156), wy + F(2), DIM, FONT_SMALL))
        wy += F(38)

        # ABOUT: THE PUBLIC HALF OF AN ACCOUNT, and the counterweight to
        # the e-mail two rows up. That address is private and stays
        # private — the server has one route that ever returns one and
        # it is gated on your own token — so this is where somebody puts
        # what they DO want a stranger who tapped their name to read. An
        # address included, if they want it known: theirs to write and
        # theirs to delete. "(public)" is in the LABEL because that is
        # the fact somebody needs before they type, not after.
        about_l.y_pos = wy + F(6)
        world_p.add(about_l)
        # `surfer.textarea` — a REAL multiline field, proportional and
        # wrapped by the same layout walker every label uses. This was a
        # textgrid with a caret painted into it by hand, which is
        # monospaced by construction and re-wrapped in Python on every
        # keystroke; it came back from the bench as "a bit nasty" and it
        # was.
        self.w_about = surfer.textarea(WX + F(126), wy + F(4), F(488), 5,
                                       INK, FONT_SMALL)
        # MEASURED, NOT ASSUMED: the box is five lines of whatever face
        # this build's FONT_SMALL is, and a face is a PREFERENCE. Every
        # row below is placed from what it turned out to be, which is
        # what stops this page running off the bottom again the next
        # time somebody changes the house font.
        abh = self.w_about.h + F(8)
        abg = surfer.rect(WX + F(120), wy, F(500), abh, FIELD)
        world_p.add(abg)
        world_p.add(self.w_about)
        self.ring.add(self.w_about, plate=abg, live=on_page(world_p))
        self.world_tis.append(self.w_about)

        def about_tap(phase, _x, _y):
            if phase == surfer.TOUCH_DOWN:
                focus_field(self.w_about)
        # ON BOTH, the one-line fields' own split: the textarea has a C
        # touch handler of its own (a tap places the caret) which runs
        # first, so the plate only ever catches the margins.
        self.w_about.on_touch = about_tap
        abg.on_touch = about_tap
        wy += abh + F(10)

        # Mirrored beside the node, the world app's rule: a surfer label
        # is write-only, so the sentence somebody actually reads has to
        # be kept where a test can read it too.
        self.w_note_text = ""
        self.w_note = surfer.label("", F(20), wy, WARN, FONT_SMALL)
        world_p.add(self.w_note)

        def wnote(s):
            self.w_note_text = s
            self.w_note.set_text(s[:80])

        def w_about_landed(r):
            wnote("saved" if r.ok else worldnet.why(r))

        def w_do_about(_v=None):
            if not worldnet.signed_in():
                return wnote("sign in first, then this is yours to edit")
            wnote("saving ...")
            worldnet.set_about(self.w_about.text, done=w_about_landed)
        self._w_do_about = w_do_about

        def world_show():
            me = worldnet.whoami()
            self.w_who_text = ("signed in as %s" % me) if me \
                else "not signed in"
            self.w_who.set_text(self.w_who_text)
            # PREFILLED FROM THE SERVER, never from a local copy. The
            # blurb is not a pref — it lives on the account, so a second
            # Tulip signing in to the same account has to see what was
            # written on the first. Fired on every show, which is what
            # `ui.world_login()` and the tab's own activate both reach.
            if me:
                worldnet.me(done=_about_landed)
            else:
                self.w_about.text = ""

        def _about_landed(r):
            d = worldnet._json(r) or {}
            if r.ok:
                self.w_about.text = d.get("about") or ""
                return
            # A FAILURE HERE USED TO SAY NOTHING AT ALL, and that is the
            # shape of the bug reported from the web build: "I am logged
            # in and the about box is empty". `signed in as X` is read
            # from a PREF, so it is true about this machine's memory and
            # says nothing about whether the token still works — and if
            # it does not, `/me` 401s, this returned silently, and an
            # empty box is indistinguishable from an empty blurb.
            #
            # It does not clear the box: whatever is in it may be
            # something the person is halfway through typing, and
            # throwing that away because a request failed is the worse
            # of the two mistakes.
            wnote("could not read your account: %s" % worldnet.why(r))

        self._world_show = world_show
        self._tab_was = -1          # so the first frame on World loads it

        def w_landed(r):
            if r.ok:
                wnote("")
                world_show()
                say("welcome, %s" % worldnet.whoami())
            else:
                # The server's own sentence: it knows whether the name
                # was taken or the password wrong, and inventing a second
                # wording here could only disagree with it.
                wnote(worldnet.why(r))

        def w_register(_v):
            n, p = self.w_name.text or "", self.w_pw.text or ""
            if len(n) < 2 or len(p) < 8:
                return wnote("a username, and a password of at least "
                             "8 characters")
            wnote("making the account ...")
            worldnet.register(n, p, self.w_email.text or "",
                              bool(self.w_mail.value),
                              about=self.w_about.text, done=w_landed)

        def w_login(_v):
            wnote("signing in ...")
            worldnet.login(self.w_name.text or "", self.w_pw.text or "",
                           done=w_landed)

        def w_logout(_v):
            was = worldnet.whoami()
            worldnet.logout()
            world_show()
            wnote(("goodbye, %s" % was) if was else "")

        # The handlers by name as well as on the buttons, because a
        # surfer button cannot be asked for its callback — the same
        # reporting rule as w_note_text, and what lets a test drive a
        # sign-in without inventing button coordinates.
        self.w_do_register, self.w_do_login, self.w_do_logout = (
            w_register, w_login, w_logout)

        wy += F(26)
        wb = surfer.button(WX + F(120), wy, F(160), F(34), "make an account")
        wb.callback = w_register
        world_p.add(wb)
        wb2 = surfer.button(WX + F(290), wy, F(110), F(34), "sign in")
        wb2.callback = w_login
        world_p.add(wb2)
        wb3 = surfer.button(WX + F(410), wy, F(110), F(34), "sign out")
        wb3.callback = w_logout
        world_p.add(wb3)
        # `save about` on the SAME ROW as the rest, because it is the
        # fourth thing you can do to an account and a button on a row of
        # its own reads as belonging to whatever is above it.
        wb4 = surfer.button(WX + F(530), wy, F(120), F(34), "save about")
        wb4.callback = lambda _v: self._w_do_about()
        world_p.add(wb4)
        world_show()

        # ---------------------------------------------------------- taskbar
        #
        # WHERE EVERY SHIPPED APP FILES in the launcher: a column for
        # the root panel and one per folder. Tap an app to pick it up,
        # tap a column to put it there — tap-picks-tap-drops rather
        # than a drag, which is the gesture a drag ENDS with anyway,
        # and one a test's finger can drive. Every move applies LIVE
        # (the launcher reads the pref on every open); `save` up top
        # makes it stick, prefs' one rule.
        #
        # The redraw is DEFERRED through self.ui.soon: a tapped row is
        # inside the very tree the redraw destroys, and a timer
        # callback is the one place that destruction is safe.
        tb = self.tb = {"sel": None, "nodes": [], "cols": {}, "rows": {}}
        TB_TITLES = (["Yours", ""]
                     + [t for t, _m in ui.LAUNCHER_GROUPS])

        def tb_scan():
            return [n for n in ui.modules() if ui.is_app(n)]
        TB_X, TB_Y = F(14), F(14)
        COL_W = (PAGE_W - 2 * TB_X - F(8)) // len(TB_TITLES)
        TB_ROW = F(26)
        PG_OX, PG_OY = PAGE_X, PAGE_Y        # page origin, screen coords
        TB_FOOT = F(34)                      # the hint line under the columns
        tb_p.add(surfer.label("tap an app, then tap the column it should "
                              "live in - save makes it stick", TB_X,
                              PAGE_H - F(26), DIM, ui.FONT_SMALL))

        def tb_move(name, title):
            place = ui.launcher_place(tb_scan())
            place[name] = title
            blob = {}
            for n, t in place.items():
                blob.setdefault(t or "Root", []).append(n)
            for t in blob:
                blob[t].sort()
            prefs.set("launcher_groups", blob)

        def tb_redraw():
            for n in tb["nodes"]:
                (n.node if hasattr(n, "node") else n).destroy()
            del tb["nodes"][:]
            tb["cols"].clear()
            tb["rows"].clear()
            place = ui.launcher_place(tb_scan())
            for i, title in enumerate(TB_TITLES):
                x = TB_X + i * COL_W
                # THE COLUMN IS THE DROP TARGET, the whole of it: a
                # group with the handler, rows added after so a tap on
                # a row finds the row first (siblings, topmost wins).
                col = surfer.group(x, TB_Y)
                cw = COL_W - F(8)
                col.set_clip(cw, PAGE_H - TB_Y - TB_FOOT)
                col.add(surfer.rect(0, 0, cw, PAGE_H - TB_Y - TB_FOOT,
                                    TAB_DIM))
                col.add(surfer.rect(0, 0, cw, TB_ROW + F(4),
                                    PANEL if tb["sel"] else TAB_DIM))
                hd = surfer.label(title or "Root", 0, F(8),
                                  INK if tb["sel"] else DIM, ui.FONT_SMALL)
                hd.x_pos = (cw - hd.w) // 2
                col.add(hd)
                col.on_touch = (lambda ph, _x, _y, t=title:
                                tb_tap_col(ph, t))
                tb_p.add(col)
                tb["nodes"].append(col)
                tb["cols"][title] = (PG_OX + x, PG_OY + TB_Y,
                                     cw, PAGE_H - TB_Y - TB_FOOT)
                y = TB_ROW + F(8)
                for name in sorted(n for n, t in place.items()
                                   if t == title):
                    rw, rh = COL_W - F(12), TB_ROW - F(2)
                    row = surfer.group(x + F(2), TB_Y + y)
                    row.set_clip(rw, rh)
                    row.add(surfer.rect(0, 0, rw, rh,
                                        ACCENT if name == tb["sel"]
                                        else PANEL))
                    row.add(surfer.label(name[:14], F(8), F(5),
                                         SEL_INK if name == tb["sel"]
                                         else INK, ui.FONT_SMALL))
                    row.on_touch = (lambda ph, _x, _y, n=name:
                                    tb_tap_row(ph, n))
                    tb_p.add(row)
                    tb["nodes"].append(row)
                    tb["rows"][name] = (PG_OX + x + F(2), PG_OY + TB_Y + y,
                                        rw, rh)
                    y += TB_ROW

        def tb_tap_row(phase, name):
            if phase != surfer.TOUCH_UP:
                return
            tb["sel"] = None if tb["sel"] == name else name
            self.ui.soon(tb_redraw)

        def tb_tap_col(phase, title):
            if phase != surfer.TOUCH_UP or tb["sel"] is None:
                return
            tb_move(tb["sel"], title)
            tb["sel"] = None
            self.ui.soon(tb_redraw)

        tb_redraw()

        # ----------------------------------------------------------- update
        #
        # Whether a newer Tulip exists, and this machine's way of taking
        # it. The PROTOCOL is python/update.py (one GET of the firmware
        # mirror's latest.json, ui.version_tuple both sides); this page
        # is only the asking and the showing, and what the action button
        # DOES depends on the machine: web reloads (a reload IS the
        # upgrade there — armed like reboot, since it loses the same
        # things), a mac running from the .app downloads the notarized
        # zip with a progress bar and swaps itself, and everything else
        # is told the honest sentence instead (a checkout git-pulls, a
        # board flashes over USB, an iPhone waits on TestFlight).
        UP_X = F(24)
        upd_p.add(surfer.label("this tulip", UP_X, F(22), DIM, FONT_SMALL))
        upd_p.add(surfer.label(update.build_line(), UP_X, F(44), INK,
                               FONT_MID))
        upd_chk = surfer.button(UP_X, F(90), F(210), F(38),
                                "check for updates")
        upd_p.add(upd_chk)
        upd_act = surfer.button(UP_X + F(230), F(90), F(310), F(38), "")
        upd_act.node.hidden = True
        upd_p.add(upd_act)
        upd_note = surfer.label("checks %s" % update.ORIGIN, UP_X, F(150),
                                DIM, FONT_SMALL)
        upd_p.add(upd_note)
        # THE PROGRESS BAR IS ONE IMAGE, REPAINTED — a rect cannot be
        # resized (rally's note) and this changes at percent rate, not
        # frame rate. gamma9001's capsule, straightened out.
        UPD_BAR_W, UPD_BAR_H = F(500), F(14)
        upd_bar = surfer.image_new(UPD_BAR_W, UPD_BAR_H, 0)
        upd_bar.fill(FIELD, 0, 0, UPD_BAR_W, UPD_BAR_H)
        # In the PAGE group, so the tabs widget hides it with the page —
        # a bar on root would ride over every other tab.
        upd_bar_sp = surfer.sprite(upd_bar, UP_X, F(180))
        upd_bar_sp.hidden = True
        upd_p.add(upd_bar_sp)
        upd = {"man": None, "req": None, "latest": "", "pct": -1, "armed": 0}

        def unote(s):
            self.upd_note_text = s
            upd_note.set_text(s[:110])

        def upd_bar_show(on):
            upd_bar_sp.hidden = not on
            self.upd_bar_on = on

        def upd_checked(info):
            man = info["manifest"]
            upd["man"] = man
            upd["latest"] = info["latest"]
            upd_act.node.hidden = True
            self.upd_action = None
            if not info["ok"]:
                unote("could not check: %s" % info["error"])
                return
            if not info["newer"]:
                if not ui.version_tuple(info["mine"]):
                    unote("unstamped dev build - the mirror has %s"
                          % info["latest"])
                else:
                    unote("up to date (%s)" % info["mine"])
                return
            base = "%s is available - you have %s" % (info["latest"],
                                                      info["mine"])
            # WHAT THE BUTTON OFFERS IS WHAT THIS MACHINE CAN DO, and a
            # machine that can only be told a sentence gets the sentence
            # with no button — a control that can only do nothing is
            # worse than no control (the bar's own rule).
            if sys.platform == "webassembly":
                self.upd_action = "reload"
                upd_act.label = "reload into %s" % info["latest"]
                upd_act.node.hidden = False
                unote(base)
            elif sys.platform == "darwin" and update.app_dir():
                self.upd_action = "install"
                upd_act.label = "download and install (restarts)"
                upd_act.node.hidden = False
                unote(base)
            elif sys.platform == "darwin":
                unote(base + " - this is a checkout: git pull && make run")
            elif update.target() == "windows" and update.zip_url(man):
                # an .exe cannot replace itself while it runs; a link
                unote(base + " - download the new version: %s"
                      % update.zip_url(man))
            elif update.target() == "linux" and update.zip_url(man):
                # an AppImage cannot swap itself out from under a running
                # process on every distro, so this one is a download link
                unote(base + " - download the new AppImage: %s"
                      % update.zip_url(man))
            elif sys.platform == "linux":
                unote(base + " - this is a checkout: git pull && make run-src")
            elif update.zip_url(man):
                unote(base + " - flash over USB: %s"
                      % update.zip_url(man))
            else:
                unote(base)

        def upd_check(_v=None):
            if upd["req"] is not None:
                return                       # a download is in flight
            unote("checking ...")
            update.check(upd_checked)
        upd_chk.callback = upd_check

        def upd_landed(r):
            upd["req"] = None
            if not r.ok:
                upd_bar_show(False)
                unote("download failed: %s" % (r.error or r.status))
                upd_act.node.hidden = False
                return
            unote("verifying and installing %s ..." % upd["latest"])
            # Does not return when it works: it stages the swap script
            # and raises SystemExit, which passes the crash handler's
            # net (Exception, deliberately) and unwinds the process —
            # the script is waiting for exactly that.
            err = update.install_macos(upd["man"])
            upd_bar_show(False)
            unote(err)
            upd_act.node.hidden = False

        def upd_act_cb(_v=None):
            if upd["man"] is None or upd["req"] is not None:
                return
            if self.upd_action == "reload":
                # reboot's own two-tap, for reboot's reason: a reload
                # loses the REPL, every app and anything unsaved.
                if not upd["armed"]:
                    upd["armed"] = REBOOT_ARM
                    upd_act.label = "sure? unsaved work is lost"
                    return
                upd["armed"] = 0
                host = sys.modules.get("tulip")
                if host is None:
                    unote("reload: only from tulip")
                    return
                msg = host.reboot()      # does not come back on web
                unote("reload: %s" % msg)
            elif self.upd_action == "install":
                upd_act.node.hidden = True
                upd["pct"] = -1
                upd_bar_show(True)
                upd_bar.fill(FIELD, 0, 0, UPD_BAR_W, UPD_BAR_H)
                upd_bar_sp.damage()
                unote("downloading %s ..." % upd["latest"])
                upd["req"] = update.download(upd["man"], upd_landed)
        upd_act.callback = upd_act_cb

        def upd_frame():
            r = upd["req"]
            if r is not None and not r.finished:
                got, total = r.progress()
                pct = (got * 100 // total) if total else -1
                if pct != upd["pct"]:
                    upd["pct"] = pct
                    if total:
                        upd_bar.fill(FIELD, 0, 0, UPD_BAR_W, UPD_BAR_H)
                        upd_bar.fill(ACC, 0, 0,
                                     UPD_BAR_W * got // total, UPD_BAR_H)
                        upd_bar_sp.damage()
                        unote("downloading %s   %d%%  (%d of %d KB)"
                              % (upd["latest"], pct, got // 1024,
                                 total // 1024))
            if upd["armed"]:
                upd["armed"] -= 1
                if not upd["armed"]:
                    upd_act.label = "reload into %s" % upd["latest"]

        self.upd_frame = upd_frame
        self.upd = upd
        self.upd_note_text = ""
        self.upd_action = None
        self.upd_bar_on = False
        self.upd_checked = upd_checked   # a test's way in, net-free

        # ----------------------------------------------------------- reboot
        #
        # Two taps, not one: a hard reset loses the REPL, every running app
        # and anything unsaved, and this button is on a touchscreen next to
        # "save". The arm lapses on its own after a few seconds (counted in
        # step below) so a stray tap does not leave it cocked.
        reboot_armed = [0]

        def do_reboot(_v=None):
            if not reboot_armed[0]:
                reboot_armed[0] = REBOOT_ARM
                reboot_b.label = "sure?"
                say("tap again to restart - unsaved settings will be lost")
                return
            reboot_armed[0] = 0
            reboot_b.label = "reboot"
            # sys.modules, NOT `import tulip`: importing that name BOOTS a
            # Tulip (CLAUDE.md, "import tulip is a name amy also wants"), so
            # a standalone `micropython apps/settings.py` would answer the
            # reboot button by building a second machine on top of the first.
            # Nothing to reboot when we are not running under one anyway.
            host = sys.modules.get("tulip")
            if host is None:
                say("reboot: only from tulip (this is a standalone run)")
                return
            msg = host.reboot()         # does not come back when it works
            say("reboot: %s" % msg)
        reboot_b.callback = do_reboot

        def do_save(_v=None):
            for key, ti in fields.items():
                prefs.set(key, ti.text)
            if prefs.save():
                say("written to %s" % prefs.path())
            else:
                say("could not write %s" % prefs.path())
            # the gadget port offers what was just saved: a re-enumeration,
            # so the computer at the other end sees the new set now
            try:
                self.usb_apply()
            except Exception as e:      # noqa: BLE001 -- say it, keep the save
                say("usb: %s" % e)
        save_b.callback = do_save

        def do_reset(_v=None):
            for k, v in prefs.DEFAULTS.items():
                prefs.set(k, v)
            for key, ti in fields.items():
                ti.text = prefs.get(key) or ""
            slot_text()
            fill_list()
            cp.value = surfer.rgb(36, 26, 62)
            vol.value = 0.5
            set_vol(0.5)
            tz_show()
            self.usb_show()
            say("defaults restored - not saved until you press save")
        reset_b.callback = do_reset
        slot_text()
        fill_list()
        col_arm("console_bg", "console background")
        v = prefs.get("volume") or 1.0
        vol.value = min(1.0, v / 2.0)
        vol_lbl.set_text("%.2f   (1.00 is unity)" % v)
        say("settings live in %s" % prefs.path())

        # what the frame loop needs to reach
        self.fields = fields
        self.wifi_frame = wifi_frame
        self.reboot_armed = reboot_armed
        self.reboot_b = reboot_b
        self.say = say
        self.tabs = tabs
        # surfer nodes cannot be walked from Python, so the app says what it
        # drew: the tabs widget itself and the page groups behind it. The
        # same answer taskbar.layout() gives to the same problem.

        # ------------------------------------------------------- devices
        #
        # THREE THINGS PLUGGED INTO THIS MACHINE, and only the first is
        # settable: the GADGET port (what a computer sees when the Tulip
        # is plugged into it -- drivers/usb_gadget.c), the HOST port (what
        # is plugged into the Tulip: the keyboard's), and the i2c buses.
        # The gadget switches are prefs; save() hands them to
        # c_usb.start(), which rebuilds the port's descriptor and
        # re-enumerates, so the computer sees the new set without a
        # reboot. The camera is NOT one of them: tulip.usb_display. The other two sections only READ, refreshed on a slow
        # cadence: what is on a bus is not something this app changes.
        # None of it exists on the desktop or the web, and every section
        # says so rather than drawing dead controls. The gadget column is
        # the left half, the two reports the right.
        DV_X, DR_X = F(24), PAGE_W // 2 + F(44)   # the page's two columns
        dev_p.add(surfer.label("Tulip USB devices", DV_X, F(8), INK,
                               FONT_MID))
        usb_rows = (("usb_cdc", "Serial (CDC) - REPL"),
                    ("usb_midi", "MIDI: Your computer sees Tulip MIDI ports"),
                    ("usb_audio_out", "Audio out from Tulip to your computer"),
                    ("usb_audio_in", "Audio in from your computer to Tulip"),
                    ("usb_msc", "Mount your Tulip SD card on your computer"))
        self.usb_boxes = {}
        uy = F(40)
        for key, text in usb_rows:
            cb = surfer.checkbox(DV_X, uy)
            dev_p.add(cb)
            dev_p.add(surfer.label(text, DV_X + F(36), uy + F(2), INK,
                                   FONT_SMALL))

            def on_box(v, key=key):
                prefs.set(key, bool(v))
            cb.callback = on_box
            self.usb_boxes[key] = cb
            uy += F(30)
        # THE CAMERA IS NOT HERE, on purpose: it is an app's request for
        # a window of its own screen (tulip.usb_display), not a setting
        # about the machine -- whole-screen mirroring costs half a frame
        # and a computer that wants Tulip can run Tulip.
        dev_p.add(surfer.label("video: an app asks for it (tulip.usb_display)",
                               DV_X, uy + F(2), DIM, FONT_SMALL))

        # ---- Bluetooth: a keyboard over the C6's radio (python/bt.py).
        # The switch is a pref applied LIVE -- the host stack comes up or
        # goes down on the tap, and save() only makes it stick. `pair...`
        # starts a scan for a keyboard in pairing mode and connects to
        # the first one seen; the status line under it says what the
        # machine is doing, on the tab's slow cadence. BLE only: no
        # Magic Keyboard, no Keychron K series (both measured).
        try:
            import bt
        except ImportError:
            bt = None
        # LAID OUT IN ROWS OF ITS OWN: a switch and its two buttons, the
        # status under them the full width of the column, then the MIDI
        # switch and its status. The status used to share a row with
        # `forget` and ran under it. COL_CH is what fits the column in
        # the small face before the right-hand column starts.
        BT_Y = uy + F(28)
        COL_CH = 50
        bt_l = surfer.label("Keyboard and mouse (LE only)", DV_X + F(36),
                            BT_Y + F(30), INK, FONT_SMALL)
        # the buttons clear the label in the scaled face; 0 at FIT 1.0
        BT_DX = 0 if ui.FIT == 1.0 else max(0, F(44) + bt_l.w - F(244))
        dev_p.add(surfer.label("Bluetooth", DV_X, BT_Y, INK, FONT_MID))
        bt_cb = surfer.checkbox(DV_X, BT_Y + F(28))
        dev_p.add(bt_cb)
        dev_p.add(bt_l)
        bt_pair = surfer.button(DV_X + F(244) + BT_DX, BT_Y + F(26), F(76),
                                F(28), "pair...")
        bt_forget = surfer.button(DV_X + F(326) + BT_DX, BT_Y + F(26), F(76),
                                  F(28), "forget")
        bt_status = surfer.label("", DV_X + F(36), BT_Y + F(58), DIM,
                                 FONT_SMALL)
        dev_p.add(bt_status)
        dev_p.add(bt_pair)
        dev_p.add(bt_forget)
        self.bt_text = ""
        # Bluetooth MIDI (python/btmidi.py): the Tulip as a BLE MIDI
        # device for a Mac, iPhone or iPad. Its own pref, applied live
        # the same way; the two share the one radio.
        bt_midi_cb = surfer.checkbox(DV_X, BT_Y + F(84))
        dev_p.add(bt_midi_cb)
        dev_p.add(surfer.label('MIDI: a Mac, iPhone or iPad connects to "Tulip 2"',
                               DV_X + F(36), BT_Y + F(86), INK, FONT_SMALL))
        bt_midi_status = surfer.label("", DV_X + F(36), BT_Y + F(114), DIM,
                                      FONT_SMALL)
        dev_p.add(bt_midi_status)
        self.bt_midi_text = ""

        def bt_show():
            if bt is None or not bt.supported():
                text = "not on this build (your computer pairs keyboards and mice itself)"
            elif not prefs.get("bt_enabled"):
                text = "off"
            else:
                st = bt.state()
                text = bt.status()
                if st["found"] and st["status"] == "scanning":
                    text += " - seen: " + ", ".join(
                        n or a.hex() for a, n, r, t in st["found"][:3])
                elif st["bond"]["addr"] and st["status"] != "ready":
                    # only where the status has not already named them
                    names = [d[0] for d in st.get("devices", ()) if d[0] not in text]
                    if names:
                        text += " (remembers %s)" % ", ".join(names)
            if len(text) > COL_CH:
                text = text[:COL_CH - 3] + "..."
            self.bt_text = text
            bt_status.set_text(text)
            if bt is None or not bt.supported():
                mtext = "not on this build"
            elif not prefs.get("bt_midi"):
                mtext = "off"
            else:
                import btmidi
                mtext = btmidi.status()
                if mtext == "off":
                    mtext = "starting"
            self.bt_midi_text = mtext
            bt_midi_status.set_text(mtext)

        def on_bt_box(v):
            prefs.set("bt_enabled", bool(v))
            if bt is not None and bt.supported():
                bt.apply()
            bt_show()
        bt_cb.callback = on_bt_box
        bt_cb.value = bool(prefs.get("bt_enabled"))

        def on_pair(*a):
            if bt is None or not bt.supported():
                return
            if not prefs.get("bt_enabled"):
                prefs.set("bt_enabled", True)
                bt_cb.value = True
                bt.apply()
            bt.pair()
            bt_show()
        bt_pair.callback = on_pair

        def on_forget(*a):
            if bt is not None and bt.supported():
                bt.forget()
            bt_show()
        bt_forget.callback = on_forget

        def on_bt_midi_box(v):
            prefs.set("bt_midi", bool(v))
            if bt is not None and bt.supported():
                bt.apply()
            bt_show()
        bt_midi_cb.callback = on_bt_midi_box
        bt_midi_cb.value = bool(prefs.get("bt_midi"))
        bt_show()
        self.bt_show = bt_show
        uy = BT_Y + F(114)

        # ---- the disks: share / unshare, and which state they are in.
        # An ACTION, not a pref -- it happens on the tap, and the label
        # follows the machine on the tab's slow cadence, so a `share`
        # typed at the prompt or an eject on the computer shows here
        # too. Two buttons, one hidden: a button's legend is baked.
        try:
            import usbdisk
        except ImportError:
            usbdisk = None
        # One row per disk, and the card is the only one: the flash
        # drawer is LittleFS so it survives a crash, and no computer
        # mounts that (python/usbdisk.py). A row rather than a lone
        # button so a second disk, if one ever comes, has its place.
        DK_Y = uy + F(30)
        dev_p.add(surfer.label("Disks", DV_X, DK_Y, INK, FONT_MID))
        DISKS = (("sd", "SD card"),)
        BTN_X = DV_X + F(272)
        self.disk_text = {}

        disk_rows = {}
        for i, (key, name) in enumerate(DISKS):
            ry = DK_Y + F(30 + i * 38)
            lbl = surfer.label("", DV_X, ry + F(8), INK, FONT_SMALL)
            dev_p.add(lbl)
            sh = un = None
            if usbdisk is not None:
                sh = surfer.button(BTN_X, ry, F(150), F(30), "share")
                un = surfer.button(BTN_X, ry, F(150), F(30), "unshare")
                dev_p.add(sh)
                dev_p.add(un)
            disk_rows[key] = (name, lbl, sh, un)
        # FORMAT, two taps and the second somewhere else: `format...`
        # puts `erase it all` where share was and `cancel` under the
        # finger that just tapped, so a double tap changes nothing.
        self.fmt_arm = False
        fmt_b = yes_b = no_b = None
        if usbdisk is not None:
            # BESIDE share, not under it: a second row ran off the foot
            # of the page. It reaches into the right-hand column, which
            # is clear this far down (the I2C list ends above it).
            fy = DK_Y + F(30)
            FX = BTN_X + F(158)
            fmt_b = surfer.button(FX, fy, F(150), F(30), "format...")
            no_b = surfer.button(FX, fy, F(150), F(30), "cancel")
            yes_b = surfer.button(BTN_X, fy, F(150), F(30), "erase it all")
            for b in (fmt_b, no_b, yes_b):
                dev_p.add(b)

        def disk_show(notes=None):
            notes = notes or {}
            shared = () if usbdisk is None else usbdisk.shared()
            for key, (name, lbl, sh, un) in disk_rows.items():
                busy = False
                if usbdisk is None:
                    text, on = "%s: not on this build" % name, False
                else:
                    import sd
                    on = key in shared
                    busy, pct, err = sd.format_state()
                    if busy:
                        text = "%s: formatting, %d%% - leave it in" % (name, pct)
                    elif self.fmt_arm:
                        text = "%s: erase EVERYTHING on it?" % name
                    elif err and not sd.mounted():
                        text = "%s: format: %s" % (name, err)
                    else:
                        text = notes.get(key) or (
                            "%s: on your computer (read-only here)" % name if on
                            else "%s: mounted here" % name if sd.mounted()
                            else "%s: none, or it needs formatting" % name)
                self.disk_text[key] = text
                lbl.set_text(text)
                if sh is not None:
                    quiet = busy or self.fmt_arm
                    sh.node.hidden = on or quiet
                    un.node.hidden = quiet or not on
                    fmt_b.node.hidden = quiet or on
                    yes_b.node.hidden = no_b.node.hidden = not self.fmt_arm
        self.disk_show = disk_show

        def disk_toggle(key, on):
            try:
                if on:
                    usbdisk.share(key)
                else:
                    usbdisk.unshare(key)
                disk_show()
            except Exception as e:      # noqa: BLE001 -- the reason is the row
                disk_show({key: "%s: %s" % (disk_rows[key][0], e)})

        def fmt_ask(on):
            self.fmt_arm = on
            disk_show()

        def fmt_go():
            self.fmt_arm = False
            import sd
            try:
                sd.format()     # the cadence below draws it
                disk_show()
            except Exception as e:      # noqa: BLE001 -- the reason is the row
                disk_show({"sd": "SD card: %s" % e})
        if fmt_b is not None:
            fmt_b.callback = lambda *a: fmt_ask(True)
            no_b.callback = lambda *a: fmt_ask(False)
            yes_b.callback = lambda *a: fmt_go()
        for key, (name, lbl, sh, un) in disk_rows.items():
            if sh is not None:
                sh.callback = lambda *a, k=key: disk_toggle(k, True)
                un.callback = lambda *a, k=key: disk_toggle(k, False)
        disk_show()

        def usb_show():
            """the prefs into the widgets (at build, and after defaults)"""
            for key, cb in self.usb_boxes.items():
                cb.value = bool(prefs.get(key))
        usb_show()

        def usb_apply():
            """after a save: the port re-enumerates with the saved set"""
            if c_usb is None:
                return
            # the camera, if an app has one up, survives the switch: its
            # window is what the host was told, and start() keeps it
            cfg = c_usb.config()
            c_usb.start(cdc=bool(prefs.get("usb_cdc")),
                        midi=bool(prefs.get("usb_midi")),
                        audio_out=bool(prefs.get("usb_audio_out")),
                        audio_in=bool(prefs.get("usb_audio_in")),
                        msc=bool(prefs.get("usb_msc")),
                        video=bool(cfg.get("video")), quality=cfg.get("quality") or 75,
                        fps=cfg.get("fps") or 30, x=cfg.get("x") or 0, y=cfg.get("y") or 0,
                        w=cfg.get("w") or 320, h=cfg.get("h") or 240)
        self.usb_apply = usb_apply

        # ---- the HOST port: read only
        dev_p.add(surfer.label("Tulip USB host", DR_X, F(8), INK, FONT_MID))
        HOST_ROWS = 4
        host_lbls = [surfer.label("", DR_X, F(44 + i * 20), INK, FONT_SMALL)
                     for i in range(HOST_ROWS)]
        for l in host_lbls:
            dev_p.add(l)
        HOST_WORDS = {"keyboard": "keyboard", "gamepad": "gamepad (XInput)",
                      "mouse": "mouse (pointer; left = touch, right = second finger)",
                      "midi": "MIDI device (plays AMY; hears MIDI out)",
                      "hid": "HID device (not a boot keyboard)",
                      "audio": "audio device", "storage": "storage device",
                      "serial": "serial device", "hub": "hub", "other": "device"}

        def host_show():
            if c_usb is None:
                rows = ["not on this build"]
            else:
                rows = ["%s  %04x:%04x%s" % (HOST_WORDS.get(k, k), vid, pid,
                                              (" - " + row[4]) if len(row) > 4 and row[4] else "")
                        for row in c_usb.host()
                        for k, vid, pid in (row[:3],)] or ["nothing plugged in"]
            self.host_rows = rows
            for i, l in enumerate(host_lbls):
                l.set_text(rows[i] if i < len(rows) else "")

        # ---- i2c: read only, scanned when the tab is opened
        I2C_Y = F(44 + HOST_ROWS * 20 + 16)
        dev_p.add(surfer.label("I2C", DR_X, I2C_Y, INK, FONT_MID))
        I2C_ROWS = 9
        i2c_lbls = [surfer.label("", DR_X, I2C_Y + F(36 + i * 20), INK,
                                 FONT_SMALL)
                    for i in range(I2C_ROWS)]

        for l in i2c_lbls:
            dev_p.add(l)
        I2C_NAMES = {0x40: "PCM9211 codec (AMYboard shell)", 0x48: "ADS1015 CV ADC",
                     0x58: "GP8413 CV DAC", 0x21: "Qw/ST Pad (slot 1)",
                     0x23: "Qw/ST Pad (slot 2)", 0x25: "Qw/ST Pad (slot 3)",
                     0x27: "Qw/ST Pad (slot 4)", 0x5a: "mini-joystick (nulllab)",
                     0x5d: "GT911 touch", 0x2f: "battery monitor (STC8)",
                     0x14: "GT9271 touch"}

        def i2c_show():
            rows = []
            try:
                import c_amy
                found = c_amy.i2c_scan()
                if len(found) > 20:
                    rows.append("shell bus: floating, nothing on it")
                elif found:
                    rows.append("shell bus:")
                    for a in found:
                        rows.append("    0x%02x  %s" % (a, I2C_NAMES.get(a, "unknown")))
                else:
                    rows.append("shell bus: nothing")
            except Exception as e:      # noqa: BLE001 -- the reason is the row
                # an AttributeError is a c_amy without the probe: a build
                # with no shell bus, which is a sentence and not a traceback
                msg = "%s" % e
                if not msg or "attribute" in msg:
                    msg = "not on this build"
                rows.append("shell bus: %s" % msg)
            try:
                import c_panel
                a = c_panel.touch()
                # a board with ONE bus has already listed the touch above
                if not (a and any(r.startswith("    0x%02x" % a) for r in rows)):
                    rows.append("panel bus: 0x%02x  %s" % (a, I2C_NAMES.get(a, "touch"))
                                if a else "panel bus: no touch controller answered")
            except Exception:           # noqa: BLE001 -- desktop
                rows.append("panel bus: not on this build")
            self.i2c_rows = rows
            for i, l in enumerate(i2c_lbls):
                l.set_text(rows[i] if i < len(rows) else "")
        self.i2c_rows = []
        self.host_rows = []
        self._dev_n = 0

        def dev_frame():
            """the host list, on a slow cadence"""
            self._dev_n += 1
            if self.tabs.value != PAGE_INDEX["devices"]:
                return
            if self._dev_n % 30 == 0:
                host_show()
                disk_show()
                bt_show()
        self.dev_frame = dev_frame

        def dev_opened():
            host_show()
            i2c_show()
            bt_show()
            disk_show()
        self.dev_opened = dev_opened
        self.usb_show = usb_show

        self.ui.view = {"tabs": tabs, "names": CATEGORIES,
                        "pages": (fonts_p, colour_p, synth_p, start_p, net_p,
                                  world_p, tb_p, upd_p, dev_p)}
        # A caller may have asked for a particular page BEFORE this app
        # existed — ui.world_login() from a game that has never seen
        # settings running. activate() below covers the ask that arrives
        # while it already is.
        self._goto_asked()

    def _goto_asked(self):
        """Honour ui.open_settings(page). Checked in build() (the ask
        that arrived before this app existed) and every frame() — not
        activate(), because present() on the app already on screen
        returns early and never fires it, which is exactly the case of
        settings asking for its own page. One dict read a frame."""
        page = ui.settings_page_asked()
        if page in PAGE_INDEX:
            self.tabs.value = PAGE_INDEX[page]

    def activate(self):
        # Whoever signed in or out elsewhere (the prompt's world.logout(),
        # a fresh boot) — the tab tells the truth on every visit.
        self._world_show()

    def frame(self):
        self._goto_asked()
        if self.try_boot:
            self.try_boot = False
            splash.start(stings.preset(stings.STARTUP),
                         sound=bool(prefs.get("boot_sound", True)),
                         screen=bool(prefs.get("boot_screen", True)), bg=BG)
        # THE TAB IS WHAT SOMEBODY OPENS, and `activate` is not it.
        # activate fires when the APP is presented; tapping through to
        # World inside a settings that was already up fires nothing, so
        # the account line and the about box were whatever they had been
        # when the app was last presented. Reported as "go to settings
        # -> world and the about box is empty" — which on a fresh open
        # it is not, because there activate had just run, and that is
        # exactly the kind of half-working that makes a bug hard to
        # describe.
        #
        # Edge-triggered on the tab BECOMING the world one, so it is one
        # comparison a frame and not a request a frame.
        if self.tabs.value != self._tab_was:
            self._tab_was = self.tabs.value
            if self._tab_was == PAGE_INDEX["world"]:
                self._world_show()
            elif self._tab_was == PAGE_INDEX["devices"]:
                self.dev_opened()
            elif self._tab_was == PAGE_INDEX["synth"]:
                self.mix_show()
        # THE FOCUSED FIELD ALONE gets the keyboard. `ti.key()` types
        # whether or not the caret is drawn — focus is a display flag,
        # not a filter — so feeding every field here is how one
        # keystroke landed in all three World boxes at once. The ring
        # feeds the focused field only, and takes Tab to move between
        # them.
        for k in surfer.keys():
            self.ring.key(k)
        self.wifi_frame()
        self.upd_frame()
        self.dev_frame()
        self.mix_frame()
        if self.reboot_armed[0]:
            self.reboot_armed[0] -= 1
            if not self.reboot_armed[0]:
                self.reboot_b.label = "reboot"
                self.say("reboot: cancelled")
        return True


if __name__ == "__main__":
    surfer.init(ui.W, ui.H)
Settings().present()
if __name__ == "__main__":
    ui.run_standalone()
