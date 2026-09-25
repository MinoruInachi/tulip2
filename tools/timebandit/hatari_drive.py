"""Drive Hatari from a script: keys in, screenshots and RAM dumps out.

The analysis half of the Time Bandit port -- a real ST running the real
disk, so a question about the game ("what is in RAM in the hub?") is
answered by looking rather than by guessing. Dev machine only; nothing
here goes near a Tulip. Needs `brew install hatari` (its bundled EmuTOS
is enough).

    python3 tools/timebandit/hatari_drive.py disk.stx outdir steps.py \
        [extra hatari options...]

`--state file.sav` restores a snapshot made with
`send("hatari-debug statesave /abs/path.sav")` before the steps run, so a
run starts at the title screen in a second instead of sitting through
the ~20 s disk load. Save one once, after pressing F1 so bandit 1 is on
the keyboard (arrow keys; right Ctrl is not fire there, see NOTES.md).

`--joy1 keys` puts joystick port 1 (the game's default "JOYSTICK 2",
bandit 1's) on the cursor keys, with right Ctrl as fire.

steps.py is exec'd with key(scancode), snap(name, ram=False), send(cmd)
and time in scope. Scancodes are the ST's: space 57, '1' 2, '2' 3,
cursor up/down/left/right 72/80/75/77, return 28. A dump is all of
0..$100000, so `dump[0x20000:]` lines up with extract.py's image.
"""
import os
import socket
import subprocess
import sys
import time

disk, outdir, steps = sys.argv[1:4]
outdir = os.path.abspath(outdir)
extra = sys.argv[4:]
state = None
if "--state" in extra:
    i = extra.index("--state")
    state = os.path.abspath(extra[i + 1])
    del extra[i:i + 2]
sock = "/tmp/tb_hatari_%d.sock" % os.getpid()   # AF_UNIX paths are short
if os.path.exists(sock):
    os.unlink(sock)
srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
srv.bind(sock)
srv.listen(1)
proc = subprocess.Popen(
    ["hatari", "--control-socket", sock, "--machine", "st",
     "--memsize", "1024", "--tos", "/opt/homebrew/share/hatari/tos.img",
     "--disk-a", disk, "--sound", "off", "--confirm-quit", "false"]
    + extra,
    stdout=open(os.path.join(outdir, "hatari.log"), "w"),
    stderr=subprocess.STDOUT)
conn, _ = srv.accept()


def send(msg):
    conn.sendall((msg + "\n").encode())
    time.sleep(0.3)


def key(code, hold=0.15):
    send("hatari-event keydown %s" % code)
    time.sleep(hold)
    send("hatari-event keyup %s" % code)


def snap(name, ram=False):
    send("hatari-debug screenshot %s/%s.png" % (outdir, name))
    if ram:
        send("hatari-debug savebin %s/%s.bin 0 $100000" % (outdir, name))


if state:
    send("hatari-debug stateload %s" % state)
    time.sleep(1)
try:
    exec(open(steps).read())
finally:
    send("hatari-debug quit")
    time.sleep(1)
    proc.kill()
    os.unlink(sock)
