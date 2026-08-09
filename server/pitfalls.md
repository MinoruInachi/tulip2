# What generated apps actually get wrong

Appended to the system prompt, and the reason this is a FILE rather than
more lines in `prompt.py`: writing a fact down should be a one-line edit
and a push, not a code change. Everything here was found by generating
apps and running them — `make friend-eval`, or somebody at a Tulip
hitting it for real.

**Each entry is one line, and it names the error text.** A model that
sees `AttributeError: 'Image' object has no attribute 'rect'` in its own
traceback needs to recognise it here; a lesson phrased as advice
("prefer fill") does not match anything.

---

- `surfer.rgb(r, g, b)` takes THREE arguments. `rgb(r, g, b, a)` is a
  TypeError. Alpha rides on the paint: `(surfer.rgb(255, 0, 0), 128)`.
- A node's `x_pos`/`y_pos` are INTEGERS. `n.x_pos += 0.5` gives
  `TypeError: can't convert float to int`. Keep the float in your own
  state and `int()` it on the way out.
- With `ui.App` the hooks are METHODS — `def frame(self)` — and there is
  no `frame_cb` to assign. With a bare `ui.UIScreen`, every callback
  takes the SCREEN: `def frame(scr)`. `def activate():` gives
  `TypeError: activate() takes 1 positional arguments but 2 were
  given`, and it fires when the app is switched AWAY from, not at
  startup, so it reads as a switching bug.
- On a `ui.App` only SIX names are reserved: `ui`, `build`, `frame`,
  `activate`, `deactivate`, `closing`. Everything else is yours —
  `self.name`, `self.game`, `self.group` are your variables, not the
  machine's. The machine is on `self.ui` (`self.ui.name`,
  `self.ui.add`, `self.ui.quit`).
- `surfer.image(png_bytes)` decodes; `surfer.image_new(w, h)` makes a
  blank one. Confusing them gives `TypeError: object with buffer
  protocol required`.
- There is no `assets` module unless you asked for art in an assets
  block. `ImportError: no module named 'assets'` means draw it with
  shapes instead.
- `AttributeError: 'Image' object has no attribute 'rect'` — an image
  has no `rect()`. A filled rectangle inside an image is
  `img.fill(colour, x, y, w, h)`; `surfer.rect(x, y, w, h, colour)` is a
  NODE you add to a screen, which is a different thing.
- `AttributeError: 'Synth' object has no attribute 'note_on'` — a
  `synth.Synth` has no note_on/note_off. Play with
  `sy.send(note=60, vel=1)` and stop with `sy.send(note=60, vel=0)`;
  `sy.all_off()` silences it.
- `AttributeError: 'Node' object has no attribute 'remove'` — a node is
  not removed from its parent. `n.destroy()` frees it, `n.hidden = True`
  hides it, and inside a touch handler you must do NEITHER — set a flag
  and destroy on the next frame.
- A request naming the **joypad, gamepad, controller, d-pad or arrow
  keys** means `surfer.pad(0)`, polled in `frame()` — never four
  tappable rectangles drawn on screen. The keyboard feeds slot 0
  (arrows and WASD), so it works with no controller attached. Measured
  twice in one session: a cat asked to be steered by the joypad got an
  on-screen d-pad, and the follow-up "it doesn't move when I move the
  dpad" changed nothing about the input at all.
- `AttributeError: module 'math' has no attribute 'hypot'` — this is
  MicroPython and its math has no hypot (nor dist/prod/comb). Distance
  is `math.sqrt(dx * dx + dy * dy)`. Seen constantly in generated
  games.
- `AttributeError: module 'random' has no attribute 'shuffle'` — nor
  sample/choices/gauss. Shuffle is two lines of Fisher-Yates with
  `random.randrange(i + 1)`; see the MicroPython section of the system
  prompt for the loop.
