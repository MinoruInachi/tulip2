# tulip5 board benchmark

`import bench` from the on-screen REPL (or over serial after Ctrl-C).
Frozen into both boards, so the two run byte-identical code.

Why it is built the way it is:

- **No vsync.** parallax normally locks to 30 fps, which any board fast
  enough reports as "30" — the lock would hide the whole difference.
  `frame_rate(0)` unlocks. On the P4 this is a real measurement: three
  buffers mean present never blocks (`hal_p4.c`, `h_present`) and a
  divisor of 0 skips the vsync wait, so nothing clamps to panel rate.
  The max below (70.9 fps) sitting *above* the 69.7 Hz panel is the
  evidence.
- **No human.** A fixed script drives the controller through parallax's
  `parallax_auto` hook: the ship sweeps the full x range (frame cost
  tracks x) and fires on 2 of every 3 frames. Hand flying is not
  reproducible, and min/max would be noise.
- **The run validates itself.** It counts drive calls against target and
  prints `*** TRUNCATED` if the loop stopped early, so a short run can
  never be mistaken for a comparable one. (`SURF_SHOT` in the
  environment makes parallax stop itself at frame 75 — that is what the
  check is for.)

## Baseline: ESP32-P4-Function-EV-Board v1.4 (chip rev v1.x)

IDF v5.5.1, 360 MHz, 32MB hex PSRAM @200MHz, EK79007 1024x600 @ 69.7 Hz.
`make esp32-p4` + `import bench`, 30 warmup + 600 measured frames,
630/630 drive calls both runs.

```
                run 1    run 2
  min fps        37.9     38.0      (26.4 / 26.3 ms)
  median         51.3     51.4
  mean           51.5     51.5      (19.42 / 19.40 ms)
  max            70.2     70.9      (14.2 / 14.1 ms)
  cpu (2 cores)  4%/24%   0%/25%
```

Run-to-run spread on the mean is under 0.1 fps, so a P4X difference
above ~1% is real signal rather than noise.

### Compose cost vs damaged area (same runs)

One opaque sprite, damaged and ticked 40x per size.

```
    size       run 1 us   run 2 us   us/kpx
    64x64          796.7      588.5    ~144-195
   128x128        2490.2     2490.9     152
   256x256        8231.0     7829.7    ~119-126
   512x512       14823.3    14830.0      56.6
  1024x600       34588.5    34575.9      56.3
```

Read this with two caveats:

1. **Large areas are solid, small areas are not.** 512x512 and 1024x600
   repeat to within 0.05%; 64x64 varies 26% between runs (few reps, and
   at that size scheduling dominates). Only the bottom two rows are
   worth comparing between boards.
2. **It is not an isolated blit.** The parallax scene is still attached
   when this phase runs, so a tick recomposites whatever intersects the
   damage rect. The test sprite is opaque and on top, so the compositor's
   occlusion early-out should skip the layers underneath — and a run
   started from a genuine reboot (no parallax scene) measured 512x512 at
   14854.7 us, within 0.2% of the numbers above, which supports that.
   That reboot run then crashed on an unrelated REPL paste, so treat it
   as supporting evidence, not proof.

The flattening to ~56 us/kpx at the top two sizes is the bandwidth
floor; the higher per-pixel cost at small sizes is the fixed per-op
overhead (the ~85 us PPA floor) spread over fewer pixels.

## What to expect from the P4X (chip rev v3.1)

Rev v3.1 changes two things that both push this number up, which is why
the second phase is here at all — mean fps alone cannot separate them:

- **CPU 360 -> 400 MHz** (+11%). The parallax game loop is MicroPython
  and the textgrid cell composer is a per-pixel CPU path, so this lifts
  phase 1 roughly in proportion.
- **PPA SRM block 8x8 -> 32x32, 2D-DMA widened to match.** This should
  show up as *lower us/kpx at the large areas* in phase 2 while the
  small-area rows stay put (the per-op setup floor is unchanged).

So: if phase 1 improves ~10% and phase 2's bottom rows do not move, the
gain is just the clock. If the 512x512 and 1024x600 rows drop
materially, the wider block is doing real work.

Not expected to change: the panel. MIPI DSI is untouched in rev v3.x, so
`frame_rate(0)` should still report ~69.7 Hz.

## Running it

```
make esp32-p4-flash  PORT=/dev/cu.usbserial-XXXX    # rev v1.x board
make esp32-p4x-flash PORT=/dev/cu.usbserial-XXXX    # rev v3.1 board
```

Then Ctrl-C on the serial console and `import bench`. Takes ~40 s.
`bench.run(frames=200)` for a shorter one; `bench.blits()` for phase 2
alone.

Gotcha that cost an hour: macOS will report the port as unopenable
(`termios.error (22, Invalid argument)`) if another app holds the USB
device. Check with
`ioreg -l -w 0 -r -n "CP2102N USB to UART Bridge Controller" -d 8 | grep IOUserClientCreator`
— a Chrome tab using Web Serial will show up there. Close it or replug.
