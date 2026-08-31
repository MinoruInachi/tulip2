"""Drive the bench P4X over serial with nobody at the desk.

    from p4x_serial import Board
    b = Board()                  # reach a serial REPL from ANY state
    b.hard_reboot()              # hermetic fresh boot (esptool)
    out, err, wedged = b.raw("import ui; print(ui.W)")

The Board gets you MicroPython's raw REPL on a running Tulip: double-^C
bails tulip's loop (the documented panic path), `raw()` runs a block and
returns its output, and `tulip.frame()` then steps the REAL host loop by
hand — which with `surfer._touch`, `pad.set_dpad()` and `surfer.fb_read`
is a whole app driven and verified with no human at the bench. The
face_ball PPA-wedge hunt was done entirely through this.

Rules this file exists to remember, each paid for in bench time:

- NEVER touch DTR/RTS. On USB-Serial/JTAG those lines ARE the reset
  circuit: pyserial's open/close transitions reboot the chip or drop it
  into the ROM downloader depending on driver timing, and the esptool
  4-step "reset" sequence is DOWNLOAD MODE entry. RawSerial below is
  os-level (open/termios/select) and never asserts a modem line —
  which also dodges a macOS CDC driver hang in those very ioctls.
- Resets go through esptool (`--after hard_reset`), the one reset that
  is deterministic here. `soft_reboot` (^D) is faster and keeps the USB
  session, but C-side state leaks across many of them (a boot arrived
  with `taskbar: node pool exhausted` after a dozen); `hard_reboot`
  between trials is the hermetic choice.
- ONE process on the port. A killed harness leaves an orphan python
  holding the fd, every later open then reads nothing, and a SIGKILLed
  holder can wedge the CDC driver until the stuck opener dies too.
- os.write on the non-blocking fd SHORT-WRITES; the loop in
  RawSerial.write is why pushed files arrive whole.
- `raw()` on a wedged board times out, sends ^C and returns what came
  back with wedged=True — a KeyboardInterrupt traceback names a Python
  wedge; silence means C.
"""
import shutil
import subprocess
import sys
import time
import glob


def esptool_cmd():
    """esptool, wherever this machine keeps it: the espressif venv
    FIRST — `shutil.which` on this bench finds a pyenv SHIM that then
    exits 127 at exec time ("command exists in these Python versions:
    tulipcc"), so a which() hit is not proof of an executable. The
    venv python -m esptool is what every flash already runs, so it is
    the one path known to work; the bare name is the fallback for a
    machine with no espressif install at all."""
    import glob as _g
    for py in sorted(_g.glob(_os.path.expanduser(
            "~/.espressif/python_env/*/bin/python")), reverse=True):
        return [py, "-m", "esptool"]
    return ["esptool.py"]


import os as _os
import termios as _termios
import select as _select


class RawSerial:
    """os-level serial: no modem-line ioctls, ever. pyserial's open
    sets DTR/RTS, which is the ESP32 reset circuit AND hangs when the
    macOS CDC driver is grumpy; this touches neither."""

    def __init__(self, port):
        self.fd = _os.open(port, _os.O_RDWR | _os.O_NONBLOCK |
                           _os.O_NOCTTY)
        a = _termios.tcgetattr(self.fd)
        a[0] = 0; a[1] = 0
        a[2] = _termios.CREAD | _termios.CLOCAL | _termios.CS8
        a[3] = 0
        a[4] = a[5] = _termios.B115200
        _termios.tcsetattr(self.fd, _termios.TCSANOW, a)

    def read(self, n):
        r, _, _ = _select.select([self.fd], [], [], 0.2)
        if not r:
            return b""
        try:
            return _os.read(self.fd, n)
        except (BlockingIOError, OSError):
            return b""

    def write(self, data):
        # O_NONBLOCK: os.write can short-write or EAGAIN; loop it all out
        mv = memoryview(bytes(data))
        while mv:
            try:
                n = _os.write(self.fd, mv)
                mv = mv[n:]
            except BlockingIOError:
                _select.select([], [self.fd], [], 0.2)
            except OSError:
                return

    def flush(self):
        pass

    def close(self):
        try:
            _os.close(self.fd)
        except OSError:
            pass


def find_port():
    p = sorted(glob.glob("/dev/cu.usbmodem*"))
    if not p:
        sys.exit("no usbmodem port")
    return p[0]


class Board:
    def __init__(self, port=None, verbose=True):
        self.port = port or find_port()
        self.verbose = verbose
        self._open()
        self.ensure_repl()

    def log(self, *a):
        if self.verbose:
            print("[%s]" % " ".join(str(x) for x in a), flush=True)

    def _open(self):
        for _ in range(40):
            try:
                self.s = RawSerial(self.port)
                time.sleep(0.8)
                self.s.read(65536)
                return
            except Exception:
                time.sleep(0.5)
        sys.exit("port never came back")

    def _drain(self, sec):
        t0, buf = time.time(), b""
        while time.time() - t0 < sec:
            buf += self.s.read(4096)
        return buf

    def _bail_once(self):
        """double-^C; True if a >>> answered.

        The ^B first EXITS RAW REPL: a previous session that ended
        inside raw mode (every `raw()` leaves the board there) answers
        ^C with a bare `>`, which this probe does not recognise — so a
        new Board() attaching to a raw-parked board burned all four
        esptool recovery rounds on a machine that was fine. Harmless
        at the friendly prompt and in tulip's loop."""
        self.s.write(b"\x03")
        self.s.flush()
        time.sleep(0.4)
        self.s.write(b"\x02\x03\r\n")
        self.s.flush()
        return b">>>" in self._drain(1.5)

    def ensure_repl(self):
        """Reach >>> from any state; esptool-recover a silent board."""
        for round_ in range(4):
            for _ in range(6):
                if self._bail_once():
                    self.log("at serial repl")
                    return
            self.log("silent; esptool hard-reset recovery, round", round_)
            try:
                self.s.close()
            except Exception:
                pass
            time.sleep(2.5)
            r = subprocess.run(
                esptool_cmd() + ["--port", self.port, "--after",
                                 "hard_reset", "read_mac"],
                capture_output=True, timeout=90)
            self.log("esptool rc", r.returncode)
            time.sleep(2)
            self._open()
            # our own open may have reset it again; give boot time
            # while WATCHING — the banner tells us when tulip is up
            self.wait_boot(20)
        sys.exit("board unreachable after 4 recovery rounds")

    def wait_boot(self, timeout):
        """Watch serial for the tulip banner (or just wait it out)."""
        t0, buf = time.time(), b""
        while time.time() - t0 < timeout:
            buf += self.s.read(4096)
            if b"Welcome to Tulip 5" in buf:
                self.log("saw boot banner")
                time.sleep(2)          # let the rest of boot settle
                return True
        return False

    def hard_reboot(self):
        """Hermetic fresh machine: esptool hard reset. Slower than ^D
        but nothing survives it — repeated soft reboots leak C-side
        state (node pool exhaustion was observed after many)."""
        try:
            self.s.close()
        except Exception:
            pass
        time.sleep(2.5)
        r = subprocess.run(esptool_cmd() + ["--port", self.port, "--after",
                                        "hard_reset", "read_mac"],
                           capture_output=True, timeout=90)
        self.log("hard reset esptool rc", r.returncode)
        time.sleep(14)
        self._open()
        for _ in range(10):
            if self._bail_once():
                self.log("fresh machine (hard), at serial repl")
                return
        sys.exit("no repl after hard reboot")

    def soft_reboot(self):
        """Fresh machine: ^D at the REPL, tulip boots again, bail back.
        No USB re-enumeration, so this is deterministic."""
        self.s.write(b"\x02")           # make sure: friendly repl
        self.s.flush()
        time.sleep(0.3)
        self._drain(0.5)
        self.s.write(b"\x04")
        self.s.flush()
        self.log("soft reboot")
        if not self.wait_boot(40):
            self.log("no banner after soft reboot; trying repl anyway")
        for _ in range(8):
            if self._bail_once():
                self.log("fresh machine, at serial repl")
                return
        sys.exit("no repl after soft reboot")

    def raw(self, code, timeout=30):
        """Run a block in raw REPL; (stdout, stderr, wedged)."""
        self.s.write(b"\r\x01")
        self.s.flush()
        time.sleep(0.2)
        self.s.read(65536)
        data = code.encode()
        for i in range(0, len(data), 256):
            self.s.write(data[i:i + 256])
        self.s.write(b"\x04")
        self.s.flush()
        buf, end = b"", time.time() + timeout
        while time.time() < end:
            buf += self.s.read(4096)
            if buf.count(b"\x04") >= 2 and buf.endswith(b">"):
                break
        else:
            # wedged: interrupt, collect the traceback, return raw
            self.s.write(b"\x03")
            self.s.flush()
            buf += self._drain(6)
            self.s.write(b"\x02")
            self.s.flush()
            return buf.decode("utf-8", "replace"), "", True
        out = buf.decode("utf-8", "replace")
        if out.startswith("OK"):
            out = out[2:]
        parts = out.split("\x04")
        return (parts[0] if parts else out,
                parts[1] if len(parts) > 1 else "", False)

    def stage(self, name, code, timeout=30):
        print("=== %s" % name, flush=True)
        out, err, wedged = self.raw(code, timeout)
        if out.strip():
            print(out.strip(), flush=True)
        if err.strip():
            print("[stderr]", err.strip(), flush=True)
        if wedged:
            print("[WEDGED - interrupted; traceback above if python]",
                  flush=True)
        return out, err, wedged
