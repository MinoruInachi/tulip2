// voice.c -- a singing voice with a mouth you can move.
//
// Every cycle of the note is one puff of air from the throat, and the
// mouth rings after each puff at three frequencies, its FORMANTS. Which
// vowel you hear is where the first two are, whatever the note. So: three
// sines that restart on every cycle and die away before the next.
//
// The app calls mouth() to say where the formants should be. Every note
// glides there, the way a mouth moves.

int want1;                      // the first two formants, in Hz
int want2;
int want3;

int mouth(int f1, int f2, int f3) {
    want1 = f1;
    want2 = f2;
    want3 = f3;
    return 0;
}

int render(int *buf, int frames, int *p) {
    int *s = p + P_STATE * 4;   // this note's own eight ints (bytes, so * 4)
    if (p[P_NOTE_ON]) {
        s[0] = (1 << 30) - 1;   // so the first sample starts a cycle
        s[1] = 0;
        s[2] = want1 << 8;      // a new note starts on the vowel it finds
        s[3] = want2 << 8;
        s[7] = 0;
    }
    int c = s[0];               // how far through the cycle: 0 .. 1 << 30
    int vib = s[1];
    int a = s[4];               // the phase of each formant, 2^32 a cycle
    int b = s[5];
    int d = s[6];
    int ring = s[7];            // how loud they still ring, 1.0 is 1 << 30
    int amp = p[P_AMP0];

    // glide about a twentieth of the way each block: 30 ms or so
    s[2] += ((want1 << 8) - s[2]) / 20;
    s[3] += ((want2 << 8) - s[3]) / 20;

    // phase to add per sample for one Hz, and from it each formant's
    int hz = (1 << 30) / p[P_SR] * 4;
    // a note higher than the first formant takes it along, as a singer does
    int low = s[2];
    if (low < p[P_FREQ] >> 8) low = p[P_FREQ] >> 8;
    int ia = fxmul(low, hz, 8);
    int ib = fxmul(s[3], hz, 8);
    int id = want3 * hz;
    // a bandwidth of 70 Hz is what makes it ring and not buzz
    int fade = (1 << 30) - 3373259 / (p[P_SR] / 1000) * 70;

    // vibrato, growing over the first second
    int depth = p[P_T] >> 8;
    if (depth > 160) depth = 160;
    int step = p[P_STEP] >> 2;
    step += fxmul(step, isin(vib >> 16) * depth, 29);

    for (int i = 0; i < frames; i++) {
        c += step;
        if (c >= (1 << 30)) {
            // a new puff. It began part way between two samples; starting
            // the sines that far in is what keeps high notes clean
            c -= 1 << 30;
            int late = (c >> 7) / ((step >> 15) + 1);       // 0..255
            a = (ia >> 8) * late;
            b = (ib >> 8) * late;
            d = (id >> 8) * late;
            ring = 1 << 30;
        }
        int e = ring >> 15;                 // the first formant: 70 Hz wide
        int e2 = (e * (e >> 1)) >> 14;      // the others die twice as fast
        int v = fxmul(isin(a >> 16), e, 15)
              + fxmul(isin(b >> 16), e2, 16)
              + fxmul(isin(d >> 16), e2, 17);
        // and fade to nothing by the end of the cycle, so there is no click
        int end = 32767 - (c >> 15);
        v = fxmul(v, 32767 - fxmul(32767 - end, 32767 - end, 15), 15);
        buf[i] = fxmul(v, amp, 16);
        a += ia;
        b += ib;
        d += id;
        ring = fxmul(ring, fade, 30);
        amp += p[P_AMP_INC];
    }
    s[0] = c;
    s[1] = vib + 535000 * frames;           // 5.5 times a second
    s[4] = a;
    s[5] = b;
    s[6] = d;
    s[7] = ring;
    return 0;
}
