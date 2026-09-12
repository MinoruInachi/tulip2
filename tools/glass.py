"""Type lines at the ON-GLASS REPL over the JTAG port's serial mirror
(tulip's _Stdin: a second keyboard) and read the mirrored console back.
Does NOT bail Tulip. Usage: glass.py <seconds> <line> [<line> ...]"""
import sys, time, re
sys.path.insert(0, "tools")
from p4x_serial import RawSerial
PORT = "/dev/cu.usbmodem3114101"
secs = float(sys.argv[1]); lines = sys.argv[2:]
s = RawSerial(PORT); time.sleep(0.5); s.read(65536)
for line in lines:
    data = (line + "\r").encode()
    for i in range(0, len(data), 40):       # the device's stdin ring is small
        s.write(data[i:i + 40]); s.flush(); time.sleep(0.08)
    time.sleep(0.4)
t0 = time.time(); buf = b""
while time.time() - t0 < secs:
    buf += s.read(4096); time.sleep(0.05)
s.close()
txt = buf.decode("utf-8", "replace")
txt = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", txt)      # strip CSI
txt = txt.replace("\r", "")
print(txt)
