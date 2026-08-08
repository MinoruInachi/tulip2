# AMYboard Sketch
# DESCRIPTION: Conway's Game of Life on the OLED display. Born cells make a bright
# percussive click, dying cells make a soft noise thud, both pitched by Y position.
# Updates every 8th note (every 4 loop() calls). Sounds boosted for audibility.

import amy, amyboard, random, sequencer

sequencer.tempo(120)

# --- Display setup ---
COLS = 16
ROWS = 16
CELL_W = 4 #128 // COLS  # 4 pixels wide
CELL_H = 4 # 128 // ROWS  # 4 pixels tall
CELL_X = 32
CELL_Y = 32
d = amyboard.display
d.fill(0)
d.show()

# --- Game of Life state ---
def make_grid():
    return [[0] * COLS for _ in range(ROWS)]

grid = make_grid()
next_grid = make_grid()

# Random initial seed
def randomize():
    for r in range(ROWS):
        for c in range(COLS):
            grid[r][c] = 1 if random.random() < 0.3 else 0

randomize()

def count_neighbors(g, r, c):
    total = 0
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            if dr == 0 and dc == 0:
                continue
            nr = (r + dr) % ROWS
            nc = (c + dc) % COLS
            total += g[nr][nc]
    return total

# --- Sound synths ---
# Synth 17: birth sound (bright, short percussive click) - boosted velocity + amp
amy.send(synth=17, num_voices=8, oscs_per_voice=1)
amy.send(synth=17, osc=0, wave=amy.SINE,
         amp={'const': 1, 'vel': 1, 'eg0': 1},
         bp0='2,1,60,0,20,0',
         filter_type=amy.FILTER_HPF, filter_freq=600, resonance=2.0)

# Synth 18: death sound (noise thud, lower) - boosted velocity + amp, longer envelope
amy.send(synth=18, num_voices=8, oscs_per_voice=1)
amy.send(synth=18, osc=0, wave=amy.NOISE,
         amp={'const':1 , 'vel': 1, 'eg0': 1},
         bp0='5,1,150,0,50,0',
         filter_type=amy.FILTER_LPF, filter_freq=800, resonance=1.5)

# Reverb for atmosphere
amy.send(reverb="0.4,0.5,0.15")

# Map row (0..ROWS-1) to MIDI note range (60..96 for birth, 36..60 for death)
def row_to_birth_note(r):
    # Higher row (lower on screen) = lower pitch
    return int(96 - (r / (ROWS - 1)) * 36)

def row_to_death_note(r):
    return int(60 - (r / (ROWS - 1)) * 24)

# --- Generation counter and stagnation detection ---
gen = 0
last_population = 0
stagnation_count = 0
MAX_STAGNATION = 8

step = 0

def loop():
    global gen, last_population, stagnation_count, step
    step += 1
    # Run GOL every 8 loop() calls (every 8 thirty-second notes = every 4th note)
    if step % 8 != 0:
        return

    # Compute next generation and collect events
    births = []
    deaths = []
    for r in range(ROWS):
        for c in range(COLS):
            n = count_neighbors(grid, r, c)
            alive = grid[r][c]
            if alive:
                if n < 2 or n > 3:
                    next_grid[r][c] = 0
                    deaths.append(r)
                else:
                    next_grid[r][c] = 1
            else:
                if n == 3:
                    next_grid[r][c] = 1
                    births.append(r)
                else:
                    next_grid[r][c] = 0

    # Copy next -> grid
    for r in range(ROWS):
        for c in range(COLS):
            grid[r][c] = next_grid[r][c]

    # Play sounds: batch by row, limit to avoid overloading voices
    # Birth sounds - louder velocity
    played_birth = set()
    for r in births:
        if r not in played_birth:
            note = row_to_birth_note(r)
            amy.send(synth=17, note=note, vel=1.0)
            played_birth.add(r)
            if len(played_birth) >= 4:
                break

    # Death sounds - louder velocity
    played_death = set()
    for r in deaths:
        if r not in played_death:
            note = row_to_death_note(r)
            amy.send(synth=18, note=note, vel=1.0)
            played_death.add(r)
            if len(played_death) >= 4:
                break

    # Draw grid to OLED
    d.fill(0)
    for r in range(ROWS):
        for c in range(COLS):
            if grid[r][c]:
                x = c * CELL_W
                y = r * CELL_H
                d.fill_rect(x+CELL_X, y+CELL_Y, CELL_W - 1, CELL_H - 1, 255)
    d.show()

    gen += 1

    # Stagnation detection: if population barely changes, re-seed
    population = sum(grid[r][c] for r in range(ROWS) for c in range(COLS))
    if abs(population - last_population) <= 2:
        stagnation_count += 1
    else:
        stagnation_count = 0
    last_population = population

    if stagnation_count >= MAX_STAGNATION or population == 0:
        randomize()
        gen = 0
        stagnation_count = 0

# Do not edit. Set automatically by the knobs on AMYboard Online.
_auto_generated_knobs = """

"""
