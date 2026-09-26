# sample the palette-cycle phase and the live palette, 6 times 0.5 s apart
for i in range(6):
    send('hatari-debug m $24c66 2'); send('hatari-debug m $24c40 16'); time.sleep(0.5)
