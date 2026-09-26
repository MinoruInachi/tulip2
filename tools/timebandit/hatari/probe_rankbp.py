# Every call of the rank's step lookup ($2a776: d0 = the lingering, d1
# = the step before 9 -> 4), with the player struct beside it (the ring
# at -$80/-$40 is $201bc..$2023b), while he paces 21,41 <-> 37,41 in
# Welkin. BP_INI is a debugger file: "r" and "m $201bc 384".
send('hatari-debug w $20256 0 21 0 41'); time.sleep(0.3)
send('hatari-debug w $2025e 0 84 0 164 0 84 0 164'); time.sleep(0.5)
send('hatari-debug b pc = $2a776 :trace :quiet :file %s' % os.environ["BP_INI"])
for leg in range(4):
    k = 77 if leg % 2 == 0 else 75
    send('hatari-event keydown %d' % k)
    time.sleep(1.1)
    send('hatari-event keyup %d' % k)
send('hatari-debug b all')
