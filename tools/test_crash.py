"""A Python exception in an app must not take the machine down.

Run by `make test-crash`. Unlike the other headless tests this one does
NOT run as a script: it is EXEC'd at the tulip prompt, because the thing
under test is tulip's own host loop and the only honest way to reach it
is from inside a running Tulip. The Makefile feeds

    exec(open("tools/test_crash.py").read())

through SURF_REPL_FEED, exactly the way `make test` feeds `import
gamma9001`.

What went wrong to make this exist: rally called a one-argument `say()`
with two, from a touch handler, and the whole window vanished — the
traceback came out of surfer.tick() (which is where surfer dispatches
touches), straight past _frame and out of main(). One typo in one app,
and the REPL, the other running apps and anything unsaved went with it.

BOTH ways an app's code gets called are tested, because they arrive at
the host by different routes and only the first is obvious: a frame()
by way of ui.tick(), and a TOUCH HANDLER, which surfer dispatches from
inside its own C. The second is the one that shipped.

The checks, in order of what actually matters:

  * the loop KEEPS RUNNING. That is the screenshot the Makefile looks
    for, taken several frames after the first crash: no loop, no file.
  * the app that threw is GONE — not merely hidden, out of ui.running.
    A dead app left in the task bar is a button that crashes on sight.
  * the REPL is back on screen, since that is where the traceback went.
  * a bystander app is untouched. Blame is per-app, and an unrelated
    music box should still be playing.
"""
import sys
import time

import surfer

import ui

_t = sys.modules["tulip"]
_s = {"step": 0, "fails": [], "victim": None, "toucher": None}


def _fail(msg):
    _s["fails"].append(msg)
    sys.stdout.write("FAIL: %s\n" % msg)


def _gone(name, scr, how):
    if name in ui.running:
        _fail("%s: %s still running" % (how, name))
    if scr.running:
        _fail("%s: %s screen still marked running" % (how, name))
    if "bystander" not in ui.running:
        _fail("%s: the bystander was taken down with it" % how)
    if ui.current() is not _t.repl_screen:
        _fail("%s: the REPL is not on screen" % how)
    # ...AND THE MACHINE REMEMBERS WHAT DIED. The traceback used to go
    # to the console and nowhere else, so the app that WROTE the broken
    # line — friend, in the next window along — never heard about it.
    # This is what `fix` at the prompt and friend's own crash notice
    # both read.
    crash = ui.last_crash()
    if crash is None:
        _fail("%s: nothing recorded in ui.last_crash()" % how)
    elif crash["app"] != name:
        _fail("%s: last_crash says %r, not %r" % (how, crash["app"], name))
    elif "Traceback" not in crash["tb"]:
        _fail("%s: the record has no traceback in it" % how)


def _boom(_scr):
    # the shape of the original: a call the author got wrong, raising
    # from Python the host called
    raise TypeError("say() takes 2 positional arguments but 3 were given")


def _check():
    """Driven by tulip as app_frame, once a frame. A step machine, since
    the interesting moments are all "the frame AFTER something"."""
    _s["step"] += 1
    step = _s["step"]

    # THE STEPS ARE PACKED, and the packing is load-bearing: a scripted
    # run exits at the end of any frame past the tenth that finds the
    # REPL current — which is exactly what every recovery makes true,
    # ON the crash frame itself (app_frame is skipped there, the whole
    # _tick aborted). So the last crash has to land by frame 10 or its
    # verification never runs. No idle steps.
    if step == 1:                       # frame() crashed last frame
        _gone("crasher", _s["victim"], "frame")
        # now the touch path: a full-screen rect whose handler throws
        scr = ui.UIScreen("toucher")
        _s["toucher"] = scr
        r = surfer.rect(0, 0, ui.W, ui.APP_H, 0x0F0F)
        r.on_touch = _boom_touch
        scr.add(r)
        scr.present()
    elif step == 2:
        # dispatched synchronously, so this raises right here — out of
        # app_frame instead of out of surfer.tick(), but into the same
        # try, which is the whole point of catching it at the host.
        surfer._touch(ui.W // 2, ui.APP_H // 2, surfer.TOUCH_DOWN)
        _fail("touch: the handler did not raise")
    elif step == 3:
        _gone("toucher", _s["toucher"], "touch")
        # THE RECOVERY ITSELF must survive a broken app: the handler
        # puts the REPL back through present(), present() runs the dead
        # app's deactivate hook, and a hook that throws there used to
        # escape through the handler and take the machine with it —
        # burying the ORIGINAL traceback under the secondary one. The
        # shape reported: a generated app whose build() died before
        # `self.snd` existed, throwing AttributeError out of its own
        # deactivate during the crash handler's cleanup.
        # ...AND ITS QUIT HOOK THROWS TOO, which is one crash frame for
        # two nets and has to be, since the run exits at the first frame
        # past the tenth that finds the REPL current and every crash
        # spends one. It is also the reported app exactly: face_ball died
        # in frame() with an attribute it had never set, and `closing`
        # then released `self.snd`, which it had never set either.
        scr = ui.UIScreen("hooky", frame=_boom, deactivate=_boom_deact,
                          quit=_boom_quit)
        _s["hooky"] = scr
        scr.present()
    elif step == 4:
        _gone("hooky", _s["hooky"], "hook")
        # A QUIT HOOK THAT THROWS IS NOT A REFUSAL — only False is that
        # — and it used to stop the teardown where it stood: before
        # running.pop, before _order.remove, before the group was freed.
        # So the crash handler's own scr.quit() gave up half way and the
        # app KEPT ITS SLOT, where the red x ran the same broken hook
        # again, and again. THE BAR IS THE REPORT, so the bar is what is
        # asked: nodes cannot be walked from Python, and taskbar.layout()
        # is the only thing that can tell a slot that is gone from one
        # merely off the page.
        import taskbar
        if any(b[0] == "hooky" for b in taskbar.layout()):
            _fail("quit hook: hooky still has a slot on the task bar")
        # ...AND THE RED X ITSELF, which is the same ui.quit() with no
        # crash in front of it — the path somebody takes to close an app
        # that has not thrown yet. No frame() here, so it costs the
        # budget above nothing.
        scr = ui.UIScreen("quitty", quit=_boom_quit)
        _s["quitty"] = scr
        scr.present()
        scr.quit()
        if "quitty" in ui.running or scr.running:
            _fail("red x: a throwing closing hook kept the app alive")
        if any(b[0] == "quitty" for b in taskbar.layout()):
            _fail("red x: quitty still has a slot on the task bar")
        # ...and it is really dead rather than refusing: quitting a
        # screen that has already gone is a no-op, not another crash.
        scr.quit()
        # ^C AND THE APP THAT CLAIMS IT. The drivers schedule the VM
        # interrupt for every ctrl-C (the runaway-loop rescue), and the
        # host loop re-injects it as a KEY for a screen that set
        # `wants_interrupt` — raising KeyboardInterrupt from app_frame
        # rides the identical wire, so this is the real path end to
        # end. Note the frame-10 exit does not bite here: the machine
        # stays on wanty, never the REPL.
        scr = ui.UIScreen("wanty")
        scr.wants_interrupt = True
        _s["wanty"] = scr
        scr.present()
    elif step == 5:
        surfer.keys()                   # a clean queue for the check
        raise KeyboardInterrupt
    elif step == 6:
        if ui.current() is not _s["wanty"]:
            _fail("claim: ^C left the app that claimed it")
        got = [k for k in surfer.keys()]
        if not any(k[0] == surfer.KEY_TEXT and k[1] == "\x03"
                   for k in got):
            _fail("claim: the chord was not re-injected: %r" % (got,))
        # SPACED PAST THE DOUBLE-TAP WINDOW, or the second interrupt
        # below reads as the panic double-press and exits to serial.
        t0 = time.ticks_ms()
        while time.ticks_diff(time.ticks_ms(), t0) < 1600:
            pass
        ui.running["bystander"].present()    # no claim on this one
    elif step == 7:
        raise KeyboardInterrupt
    elif step == 8:
        if ui.current() is not _t.repl_screen:
            _fail("no claim: ^C did not hand back the REPL")
        sys.stdout.write("CRASH-TEST %s\n"
                         % ("OK" if not _s["fails"] else "FAIL"))
        return False                    # ... and hand the loop back
    return True


def _boom_touch(_phase, _x, _y):
    raise ValueError("a touch handler is app code too")


def _boom_deact(_scr):
    raise AttributeError("'FaceBall' object has no attribute 'snd'")


def _boom_quit(_scr):
    # The reported one, word for word: an app that crashed in frame()
    # before `self.snd` was ever set, releasing it in `closing`.
    raise AttributeError("'FaceBall' object has no attribute 'snd'")


ui.UIScreen("bystander")
_s["victim"] = ui.UIScreen("crasher", frame=_boom)
_s["victim"].present()
# tulip calls this every frame, after the app's own frame() — so it runs
# on the frame AFTER the one a crash aborted.
_t.app_frame = _check
