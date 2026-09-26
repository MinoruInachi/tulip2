# The rank ($2a716): from tb_welkin.sav, dump the player's cell ring
# (-$80/-$40 of $2023c, index $68) and rating ($72), then stand still
# and read the rating ($202ae) and rank ($202b4) for a while; then pace.
send('hatari-debug m $201bc 128'); send('hatari-debug m $202a4 2')
send('hatari-debug m $202ae 2'); send('hatari-debug m $20256 4')
for i in range(40):
    send('hatari-debug m $202ae 2')
for i in range(40):
    send('hatari-event keydown %d' % (77 if (i // 4) % 2 == 0 else 75))
    send('hatari-debug m $202ae 2')
    send('hatari-event keyup %d' % (77 if (i // 4) % 2 == 0 else 75))
