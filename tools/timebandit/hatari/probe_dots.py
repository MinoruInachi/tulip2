# SHADOWLAND: what does the 181st dot do? Walk in (seq28's route), set
# the dot count ($24722) to 180, step onto a dot, and look: which level
# ($24756), var 6 (the artifacts, $20664), the score, the screen.
key('1'); time.sleep(3)
send('hatari-debug w $20256 0 12 0 10'); time.sleep(0.3)
send('hatari-debug w $2025e 0 48 0 40 0 48 0 40'); time.sleep(0.5)
send('hatari-event keydown 80'); time.sleep(0.5); send('hatari-event keyup 80')
time.sleep(5)
send('hatari-event keydown 57'); time.sleep(0.1); send('hatari-event keyup 57'); time.sleep(2)
snap('in')
send('hatari-debug w $24722 0 180'); time.sleep(0.3)
send('hatari-debug m $24756 2'); send('hatari-debug m $24722 2')
# one short step at a time, stopping the moment a dot is eaten (the
# counter leaves 180), so nothing walks back into the gate afterwards
import re
def count():
    send('hatari-debug m $24722 2'); time.sleep(0.3)
    lines=[l for l in open(outdir+'/hatari.log', errors='ignore') if l.startswith('00024722')]
    b=lines[-1].split()[1:3]; return int(b[0]+b[1],16)
done = False
for k in (72, 75, 77, 80, 72, 75, 77, 80):
    send('hatari-event keydown %d' % k); time.sleep(0.25); send('hatari-event keyup %d' % k)
    time.sleep(0.6)
    if count() != 180:
        done = True
        break
time.sleep(4)
send('hatari-debug m $24756 2'); send('hatari-debug m $20874 17'); send('hatari-debug m $20256 4')
snap('after')
