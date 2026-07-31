# Settings — fonts, the console's colour, volume, and (on device) WiFi.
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
#   wifi       device only, and not wired to a radio yet — the fields are
#              here so the settings file has somewhere to keep them
#
# Save writes the file. Nothing is written until you do.
import sys

import surfer

import prefs
import clock
import wifi
import synth
import ui

# The screen an app gets. NOT the panel: the task bar owns the bottom
# ui.BAR_H of it permanently, and anything drawn below APP_H is behind
# it. surfer.init() below still takes the physical ui.H.
W, H = ui.W, ui.APP_H

FONT_SMALL, FONT_MID, FONT_BIG = ui.FONT_SMALL, ui.FONT_MID, ui.FONT_BIG

BG = surfer.rgb(22, 22, 28)
PANEL = surfer.rgb(34, 34, 42)
INK = surfer.rgb(228, 230, 236)
DIM = surfer.rgb(140, 144, 156)
ACC = surfer.rgb(120, 200, 255)
OK = surfer.rgb(90, 230, 130)
ROWH = 26
REBOOT_ARM = 240      # frames the reboot button stays armed (~4s at 60)

# the four font slots, in the order they are shown
SLOTS = (("font_small", "labels"), ("font_mid", "body"),
         ("font_big", "titles"), ("font_mono", "console"))


def main():
    scr = ui.UIScreen("settings")
    root = scr
    root.add(surfer.rect(0, 0, W, H, BG))
    root.add(surfer.label("Settings", 24, 12, INK, FONT_BIG))
    note = surfer.label("", 200, 22, DIM, FONT_SMALL)
    root.add(note)

    def say(msg):
        note.set_text(msg)

    # ------------------------------------------------------------ fonts
    # One list of every face, drawn in ITSELF — the only honest way to
    # pick a font — and four slot buttons saying where the next pick
    # goes. Four dropdowns would have been the obvious build, but the
    # registry has 44 faces and a 44-item popup is taller than the screen.
    root.add(surfer.rect(24, 56, 470, 480, PANEL))
    root.add(surfer.label("fonts", 40, 66, ACC, FONT_MID))
    root.add(surfer.label("pick a slot, then a face", 120, 70, DIM, FONT_SMALL))

    armed = ["font_small"]
    slot_btns = {}
    for i, (key, label) in enumerate(SLOTS):
        b = surfer.button(40 + i * 112, 92, 104, 26, "")
        root.add(b)
        slot_btns[key] = b

    slot_now = surfer.label("", 40, 122, INK, FONT_SMALL)
    root.add(slot_now)

    def slot_text():
        # the button says only which SLOT it is: putting the face name in
        # there wrapped the button open the moment someone picked ui48
        for key, label in SLOTS:
            slot_btns[key].label = ("[%s]" % label) if armed[0] == key else label
        slot_now.set_text("  ".join("%s %s" % (lab, prefs.get(k))
                                    for k, lab in SLOTS))

    mono_only = surfer.label("", 40, 138, DIM, FONT_SMALL)
    root.add(mono_only)
    SEL_BG = surfer.rgb(52, 84, 120)
    SEL_EDGE = surfer.rgb(120, 200, 255)

    sv = surfer.scrollview(36, 156, 440, 366)
    root.add(sv)
    bar = surfer.scrollbar(480, 156, 366)
    root.add(bar)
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
                h = max(ROWH, surfer.font(name).cell_h + 4)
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
            row.set_clip(424, h)          # a group needs a size to be hit
            sv.add(row)
            rows.append(row)
            bgr = surfer.rect(0, 0, 424, h - 2, plain)
            row.add(bgr)
            row_of[name] = (bgr, plain)
            edge = surfer.rect(0, 0, 4, h - 2, SEL_EDGE)
            edge.hidden = True
            row.add(edge)
            edges.append((name, edge))
            row.add(surfer.label(name, 10, h // 2 - 6, DIM, FONT_SMALL))
            row.add(surfer.label("Handgloves 123", 120, 2, INK, name))
            tap(row, name)
            y += h
        bar.set_range(y, 366, 0)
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

    # ------------------------------------------------------ colour
    #
    # ONE picker, two targets. A second picker would not fit beside this
    # one and a second panel would push volume off the screen, so the two
    # buttons underneath say which pref the picker is editing.
    root.add(surfer.rect(516, 56, 484, 240, PANEL))
    col_head = surfer.label("console background", 532, 66, ACC, FONT_MID)
    root.add(col_head)
    cp = surfer.colorpicker(532, 96, 150)
    root.add(cp)
    # the picker is size + 6 + hue strip wide (181 for a 150 square), so
    # the swatch starts clear of it rather than on top of it
    swatch = surfer.rect(736, 96, 240, 96, surfer.rgb(36, 26, 62))
    root.add(swatch)
    swatch_lbl = surfer.label("", 736, 198, DIM, FONT_SMALL)
    root.add(swatch_lbl)

    # which pref the picker writes: "console_bg" or "taskbar_bg"
    col_target = ["console_bg"]

    def set_bg(col):
        key = col_target[0]
        prefs.set(key, col)
        swatch.set_color(col)
        swatch_lbl.set_text("0x%04x" % col)
        # live, both of them — a colour you have to reboot to see is one
        # you stop trusting
        try:
            if key == "console_bg":
                import tulip
                tulip.CONSOLE_BG = col
                tulip.console.grid.set_colors(surfer.rgb(255, 255, 255), col)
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

    con_btn = surfer.button(532, 250, 92, 26, "console")
    root.add(con_btn)
    con_btn.callback = lambda _v: col_arm("console_bg", "console background")
    tb_btn = surfer.button(632, 250, 92, 26, "taskbar")
    root.add(tb_btn)
    tb_btn.callback = lambda _v: col_arm("taskbar_bg", "taskbar colour")

    # ------------------------------------------------------ volume
    root.add(surfer.rect(516, 308, 484, 76, PANEL))
    root.add(surfer.label("volume", 532, 314, ACC, FONT_MID))
    vol_lbl = surfer.label("", 700, 318, DIM, FONT_SMALL)
    root.add(vol_lbl)
    # wider than tall, so surfer gives a horizontal one
    vol = surfer.slider(532, 340, 300, 36)
    root.add(vol)

    def set_vol(v):
        # 0..2, so 1.0 (the default) sits in the middle of the throw
        value = round(v * 2.0, 2)
        prefs.set("volume", value)
        vol_lbl.set_text("%.2f   (1.00 is unity)" % value)
        synth.send(volume=value)
    vol.callback = set_vol

    # ------------------------------------------------------ time
    #
    # TWO MACHINES, and the panel says which one you are on rather than
    # offering the same control to both. A laptop and a browser get the
    # zone from the host OS and there is nothing here to set — an offset
    # applied on top of a clock that is already local would just make it
    # wrong. The device keeps UTC and has no tz database, so its zone is
    # a number: minutes east, stepped in half hours because Kolkata and
    # Adelaide are not on the hour. See python/clock.py.
    root.add(surfer.rect(516, 392, 484, 34, PANEL))
    root.add(surfer.label("time", 532, 398, ACC, FONT_MID))
    tz_lbl = surfer.label("", 588, 402, DIM, FONT_SMALL)
    root.add(tz_lbl)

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

        tz_minus = surfer.button(792, 396, 40, 26, "-")
        tz_plus = surfer.button(836, 396, 40, 26, "+")
        tz_sync = surfer.button(884, 396, 100, 26, "sync now")
        for b in (tz_minus, tz_plus, tz_sync):
            root.add(b)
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

    # ------------------------------------------------------ wifi
    _wifi_msg = [None]      # last string drawn; a label costs a repaint
    y = 430
    if prefs.wifi_supported():
        root.add(surfer.rect(516, y, 484, 92, PANEL))
        root.add(surfer.label("wifi", 532, y + 8, ACC, FONT_MID))
        # Live status, polled in frame() below. It is polled rather than
        # pushed because associating happens over SECONDS in wifi.poll()
        # on the host's tick, and a callback into a screen that may have
        # been quit by then is a worse bargain than reading a string.
        wstat = surfer.label("", 580, y + 12, DIM, FONT_SMALL)
        root.add(wstat)
        fields = {}
        for i, (key, label, mask) in enumerate((("wifi_ssid", "network", None),
                                                ("wifi_password", "password",
                                                 "*"))):
            root.add(surfer.label(label, 532, y + 34 + i * 26, DIM, FONT_SMALL))
            root.add(surfer.rect(600, y + 30 + i * 26, 380, 22,
                                 surfer.rgb(18, 18, 24)))
            ti = surfer.textinput(605, y + 33 + i * 26, 370, INK, FONT_SMALL)
            ti.text = prefs.get(key) or ""
            if mask:
                ti.mask = mask
            root.add(ti)
            fields[key] = ti

        def join(_pressed):
            """Save what is typed, then start associating. Returns at
            once — wifi.connect does not block, so the panel stays live
            and the status label tells the story."""
            for k, f in fields.items():
                prefs.set(k, f.text)
            prefs.save()
            wifi.connect(prefs.get("wifi_ssid"), prefs.get("wifi_password"))

        b = surfer.button(600, y + 62, 110, 24, "connect")
        b.callback = join
        root.add(b)
        b2 = surfer.button(720, y + 62, 110, 24, "forget")
        b2.callback = lambda _p: wifi.forget()
        root.add(b2)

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
        scr.frame_cb = lambda _s: wifi_frame()
    else:
        root.add(surfer.label("wifi is device-only (this build has none)",
                              532, y + 8, DIM, FONT_SMALL))
        fields = {}

    # ------------------------------------------------------ save
    #
    # y=526 clears the wifi panel, which on DEVICE runs 430..522 — at 516
    # these sat on top of it, and only on device, which is the kind of
    # thing you find on hardware a month later.
    save_b = surfer.button(820, 526, 110, 30, "save")
    root.add(save_b)
    reset_b = surfer.button(700, 526, 110, 30, "defaults")
    root.add(reset_b)
    # ...and reboot is off on its own at the far left of the row, because
    # it is the one button here you cannot take back.
    reboot_b = surfer.button(516, 526, 110, 30, "reboot")
    root.add(reboot_b)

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
        say("defaults restored - not saved until you press save")
    reset_b.callback = do_reset

    # ------------------------------------------------------ keys
    def step(_s):
        # the wifi fields want the keyboard; whichever was tapped last
        # keeps it, which is what focus() already tracks per node
        for k in surfer.keys():
            for ti in fields.values():
                ti.key(k)
        if reboot_armed[0]:
            reboot_armed[0] -= 1
            if not reboot_armed[0]:
                reboot_b.label = "reboot"
                say("reboot: cancelled")
        return True

    slot_text()
    fill_list()
    col_arm("console_bg", "console background")
    v = prefs.get("volume") or 1.0
    vol.value = min(1.0, v / 2.0)
    vol_lbl.set_text("%.2f   (1.00 is unity)" % v)
    say("settings live in %s" % prefs.path())

    scr.frame_cb = step
    scr.present()
    if __name__ == "__main__":
        ui.run_standalone()


if __name__ == "__main__":
    surfer.init(ui.W, ui.H)
main()
