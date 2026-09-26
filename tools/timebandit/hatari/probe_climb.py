# How fast the rank's rating ($202ae) moves against the VBL clock ($462):
# from tb_welkin.sav at 21,41 (open to 40,41), pace right and left,
# then stand still.
def rd():
    send('hatari-debug m $202ae 2'); send('hatari-debug m $462 4'); send('hatari-debug m $20256 4')
send('hatari-debug w $20256 0 21 0 41'); time.sleep(0.3)
send('hatari-debug w $2025e 0 84 0 164 0 84 0 164'); time.sleep(0.5)
rd()
for leg in range(6):
    k = 77 if leg % 2 == 0 else 75
    send('hatari-event keydown %d' % k)
    for i in range(3):
        rd()
    send('hatari-event keyup %d' % k)
for i in range(6):
    rd()
