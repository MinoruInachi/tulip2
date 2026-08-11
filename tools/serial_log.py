"""An always-on serial log: the board's console, kept, whether or not
anybody is watching.

A panic on the device prints its Guru Meditation and its backtrace to the
serial console and then RESETS, which closes the CDC device -- so the
moment worth recording is exactly the moment a `cat` or an `idf.py
monitor` dies. Unless somebody happened to be looking at that terminal,
the only evidence of why a board rebooted is gone. There is no coredump
partition on these boards to fall back on (the table is nvs / phy_init /
factory / vfs / drums, and 16MiB is fully allocated -- adding one would
reformat the board), so the console IS the record.

This reopens across the reset and keeps writing, with a timestamp on
every line, so "it rebooted twice this afternoon" becomes a file you can
read afterwards.

    python3 tools/serial_log.py                    # follow, printing too
    python3 tools/serial_log.py --quiet            # what the LaunchAgent runs
    python3 tools/serial_log.py --serial E8:F6:..  # pin one of two boards
    python3 tools/serial_log.py --port /dev/...    # force a node, or a pty

Three things it deliberately does NOT do:

- **It never writes to the port.** On the device `sys.stdin` IS the
  serial console MicroPython's own REPL reads, so a logger that echoed
  anything would be typing at somebody's prompt.
- **It never touches DTR or RTS.** Those lines are how an ESP32 is put
  into reset and into the bootloader -- pyserial asserts both on open,
  which is why the first cut of this rebooted the board every time it
  attached (`rst:0x17 CHIP_USB_UART_RESET`). Opening the fd directly and
  configuring termios with HUPCL cleared leaves the modem control lines
  alone, so attaching is invisible to the board. That also drops the
  pyserial dependency, which matters for something meant to run out of
  launchd against the system python.
- **It yields the port on demand.** esptool cannot flash a board whose
  port somebody else is holding, and a logger you have to remember to
  turn off is one that eats a flash at the worst moment. Touch the pause
  file and this closes the port within a second; remove it and the port
  comes back. `make esp32-p4x-flash` does both for you.
"""
import errno
import os
import plistlib
import subprocess
import sys
import termios
import time

# WHICH BOARD, and this is not a nicety: /dev/cu.usb* is every phone, hub
# and dev board on the desk, and a logger that grabs the first one
# alphabetically is one holding somebody's iPhone open and reporting
# nothing about the Tulip. So the port is found by USB IDENTITY.
#
# TWO KINDS OF CONSOLE, because the two boards do not expose theirs the
# same way. The P4X talks over the chip's own USB Serial/JTAG peripheral
# and enumerates as usbmodem-; the older P4-Function-EV-Board has a
# CP2102N UART bridge on it instead and enumerates as usbserial-. The
# first cut filtered on the Espressif ids alone, which found the P4X and
# was STRUCTURALLY BLIND to the P4 -- a logger reporting nothing looks
# exactly like a board with nothing to say.
#
# The device NAME is not a pin either way: it is assigned per port and per
# enumeration, so it moves when the cable moves. The USB SERIAL NUMBER
# does not, which is what --serial pins when two boards are plugged in.
CONSOLE_IDS = {
    (0x303A, 0x1001): "Espressif USB JTAG/serial",
    (0x10C4, 0xEA60): "CP2102N UART bridge",
}
# The console rate, matching CONFIG_ESP_CONSOLE_UART_BAUDRATE in the board
# def. Only the UART-bridge boards care; on USB Serial/JTAG it is ignored.
BAUD = termios.B115200

LOG_DIR = os.path.expanduser("~/Library/Logs/tulip5")
LOG = os.path.join(LOG_DIR, "serial.log")
PAUSE = "/tmp/tulip5-serial-log.pause"

# A pause EXPIRES, and that is the whole reason it is a file with an mtime
# rather than a flag. `make esp32-p4x-flash` touches it and removes it
# afterwards -- but a build that fails stops make where it stands and the
# remove never runs, which would leave the logger silently off until
# somebody noticed there was no log. Silence is the one failure mode this
# tool cannot afford, so an old pause is ignored: the worst a dead flash
# can do is cost ten minutes of console.
PAUSE_MAX = 600.0

# Rotate at 8 MB and keep one generation back. A board that is panicking in
# a loop can produce a lot of console, and a log that fills the disk is a
# worse problem than the one it was opened to solve.
MAX_BYTES = 8 << 20

# A line with no newline behind it is flushed once the port has been quiet
# this long. THE LAST LINE BEFORE A RESET IS EXACTLY THAT LINE -- the board
# dies mid-sentence -- and it is frequently the most informative one in the
# whole log, so it must not sit in a buffer waiting for a newline that is
# never coming. Half a second is far longer than any gap inside a real
# burst of console output and far shorter than anybody's patience.
IDLE_FLUSH = 0.5

ECHO = True


def stamp(log, s):
    line = "[%s] %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), s)
    log.write(line)
    if ECHO:
        sys.stdout.write(line)
        sys.stdout.flush()


def rotate(log):
    """Return the log handle to write to, rotating if it has grown."""
    if log.tell() < MAX_BYTES:
        return log
    log.close()
    try:
        os.replace(LOG, LOG + ".1")
    except OSError:
        pass
    return open(LOG, "a", buffering=1)


_expired = False


def paused(log):
    """True while somebody else wants the port -- see PAUSE_MAX."""
    global _expired
    try:
        age = time.time() - os.stat(PAUSE).st_mtime
    except OSError:
        _expired = False
        return False
    if age <= PAUSE_MAX:
        return True
    if not _expired:
        _expired = True
        stamp(log, "=== pause file is %.0fs old -- ignoring it and "
                   "reattaching ===" % age)
    return False


def usb_consoles():
    """[(callout_device, usb_serial, product)] for every ESP console attached.

    Read out of the IORegistry as a plist rather than scraped from ioreg's
    text: the text form is an indented tree where a device's vid/pid sit
    several lines away from the tty node they belong to, and pairing them
    up by eye is how you end up logging the wrong board.
    """
    try:
        raw = subprocess.run(["ioreg", "-a", "-r", "-c", "IOUSBHostDevice", "-l"],
                             capture_output=True, timeout=10).stdout
        tree = plistlib.loads(raw) if raw else []
    except Exception:
        return []

    found = []

    def walk(node, vid=None, pid=None, name=None, serial=None):
        vid = node.get("idVendor", vid)
        pid = node.get("idProduct", pid)
        name = node.get("USB Product Name", name)
        serial = node.get("USB Serial Number", serial)
        dev = node.get("IOCalloutDevice")      # /dev/cu.* -- see open_raw
        if dev and (vid, pid) in CONSOLE_IDS:
            found.append((dev, serial, name))
        for child in node.get("IORegistryEntryChildren", []):
            walk(child, vid, pid, name, serial)

    for n in tree:
        walk(n)
    return found


_said_many = None


def find_port(log):
    global _said_many
    if "--port" in sys.argv:
        return sys.argv[sys.argv.index("--port") + 1], None
    want = (sys.argv[sys.argv.index("--serial") + 1]
            if "--serial" in sys.argv else None)

    boards = usb_consoles()
    if want:
        others = [b[1] for b in boards if b[1] != want]
        boards = [b for b in boards if b[1] == want]
        # "no ESP console" would be a LIE with the other board sitting
        # there -- say which one is missing and what is present instead,
        # or a pinned logger looks broken rather than pinned.
        if not boards and others:
            key = ("seen",) + tuple(sorted(others))
            global _said_many
            if _said_many != key:
                _said_many = key
                stamp(log, "=== waiting for board %s; ignoring %s ==="
                           % (want, ", ".join(sorted(others))))
            return None, None
    if not boards:
        return None, None
    if len(boards) > 1:
        key = tuple(sorted(b[1] or "?" for b in boards))
        if _said_many != key:
            _said_many = key
            stamp(log, "=== %d ESP consoles attached (%s) -- logging the "
                       "first; --serial pins one ===" % (len(boards),
                                                         ", ".join(key)))
    else:
        _said_many = None
    dev, serial, _name = boards[0]
    return dev, serial


def open_raw(path):
    """Open the console read-only without disturbing the board.

    O_NONBLOCK so the open itself cannot hang on a port with no carrier,
    then termios with HUPCL cleared -- HUPCL drops DTR on the last close,
    which on an ESP32 is a reset every time this process exits.
    """
    fd = os.open(path, os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        attrs = termios.tcgetattr(fd)
        iflag, oflag, cflag, lflag, ispeed, ospeed, cc = attrs
        # raw: no translation, no echo, no signals, no flow control
        iflag = 0
        oflag = 0
        lflag = 0
        cflag = (cflag | termios.CREAD | termios.CLOCAL) & ~termios.HUPCL
        cflag = (cflag & ~termios.CSIZE) | termios.CS8      # 8N1
        cflag &= ~(termios.PARENB | termios.CSTOPB)
        # AND THE BAUD, which the first cut left at whatever the port
        # happened to hold. On the P4X's USB Serial/JTAG that is harmless
        # -- there is no UART in the path and the rate means nothing. On
        # the P4's CP2102N bridge there very much is one, and the result
        # was a log full of mojibake that reads like a board talking
        # nonsense rather than like a logger set up wrong.
        ispeed = ospeed = BAUD
        cc = list(cc)
        cc[termios.VMIN] = 0
        cc[termios.VTIME] = 0
        termios.tcsetattr(fd, termios.TCSANOW,
                          [iflag, oflag, cflag, lflag, ispeed, ospeed, cc])
    except termios.error:
        # A USB-Serial-JTAG device does not always accept a full termios
        # set; it is already raw, so a refusal here is not a reason to
        # give up on the port.
        pass
    return fd


def main():
    global ECHO
    ECHO = "--quiet" not in sys.argv

    os.makedirs(LOG_DIR, exist_ok=True)
    log = open(LOG, "a", buffering=1)
    stamp(log, "=== serial_log started (pid %d) ===" % os.getpid())

    fd = None
    port = None
    buf = b""
    last_rx = time.time()
    last_probe = 0.0
    said_waiting = False
    said_paused = False

    while True:
        log = rotate(log)

        if paused(log):
            if fd is not None:
                stamp(log, "=== paused, releasing %s ===" % port)
                os.close(fd)
                fd, buf = None, b""
            if not said_paused:
                said_paused = True
            time.sleep(0.5)
            continue
        if said_paused:
            said_paused = False
            stamp(log, "=== resumed ===")

        if fd is None:
            port, serial = find_port(log)
            if port is None:
                if not said_waiting:
                    stamp(log, "=== no console attached -- waiting for a "
                               "board ===")
                    said_waiting = True
                time.sleep(1.0)
                continue
            try:
                fd = open_raw(port)
            except OSError as e:
                if not said_waiting:
                    stamp(log, "=== cannot open %s (%s) -- retrying ===" % (port, e))
                    said_waiting = True
                time.sleep(1.0)
                continue
            said_waiting = False
            # Name the BOARD, not just the device node: the node moves when
            # the cable moves and two boards look identical in a log.
            stamp(log, "=== attached to %s (board %s) ==="
                       % (port, serial or "unknown"))

        why = None
        chunk = b""
        try:
            chunk = os.read(fd, 4096)
        except OSError as e:
            if e.errno not in (errno.EAGAIN, errno.EWOULDBLOCK):
                why = str(e)              # ENXIO/EIO: gone

        # AN EMPTY READ IS NOT A HANGUP. On a non-blocking tty with
        # VMIN=VTIME=0 an idle port returns b"" rather than EAGAIN, so
        # treating that as a disconnect made this close and reopen the port
        # every half second for ever -- fourteen "port lost" lines a minute
        # against a board that was sitting perfectly happily at its REPL.
        #
        # What a reset actually looks like from here is the DEVICE NODE
        # going away: the USB CDC endpoint detaches with the chip. That is
        # a stat, so it is throttled rather than run on every empty read.
        if why is None and not chunk and time.time() - last_probe > 0.5:
            last_probe = time.time()
            if not os.path.exists(port):
                why = "device node gone"

        if chunk:
            last_rx = time.time()
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                stamp(log, line.decode("utf-8", "replace").rstrip("\r"))

        # Flush a line the board never finished -- on idle, and always
        # before letting go of a port.
        if buf and (why or time.time() - last_rx > IDLE_FLUSH):
            stamp(log, buf.decode("utf-8", "replace"))
            buf = b""

        if why:
            stamp(log, "=== port lost (%s) -- board reset or unplugged ===" % why)
            try:
                os.close(fd)
            except OSError:
                pass
            fd = None
            time.sleep(0.3)
            continue

        if not chunk:
            time.sleep(0.02)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
