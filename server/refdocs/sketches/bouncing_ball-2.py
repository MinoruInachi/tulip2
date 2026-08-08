# AMYboard Sketch
# DESCRIPTION: Bouncing ball animation on the OLED display. Encoder controls bounce speed.
import amyboard, amy, tulip

SEESAW = 0x36
BTN_PIN = 24

# Display dimensions (128x64 typical SH1107)
DISP_W = 128
DISP_H = 64
BALL_R = 4

# Ball state
bx = DISP_W // 2
by = DISP_H // 2
bdx = 2
bdy = 2

# Encoder state
enc_offset = amyboard.read_encoder(seesaw_dev=SEESAW)

# Button setup
amyboard.init_buttons(pins=(BTN_PIN,), seesaw_dev=SEESAW)

# Display setup
amyboard.init_display()

# Synth: default Juno patch, MIDI-playable
amy.send(synth=1, patch=0, num_voices=6)
amy.send(synth=1, filter_freq={'const': 300, 'ext0': 0.25}, filter_type=amy.FILTER_LPF24)

def draw_ball(x, y, speed):
    d = amyboard.display
    d.fill(0)
    # Draw the ball as a filled square (no circle primitive in basic framebuf)
    for dy in range(-BALL_R, BALL_R + 1):
        for dx in range(-BALL_R, BALL_R + 1):
            if dx * dx + dy * dy <= BALL_R * BALL_R:
                px = x + dx
                py = y + dy
                if 0 <= px < DISP_W and 0 <= py < DISP_H:
                    d.pixel(px, py, 255)
    d.text("spd:%d" % speed, 0, 0, 255)
    amyboard.display_refresh()

draw_ball(bx, by, 2)

def loop():
    global bx, by, bdx, bdy, enc_offset

    # Read encoder: map to speed 1..8
    raw = enc_offset - amyboard.read_encoder(seesaw_dev=SEESAW)
    speed = max(1, min(8, 1 + (raw % 8)))

    # Move ball
    bx += bdx * speed
    by += bdy * speed

    # Bounce off walls
    if bx - BALL_R <= 0:
        bx = BALL_R
        bdx = 1
    elif bx + BALL_R >= DISP_W - 1:
        bx = DISP_W - 1 - BALL_R
        bdx = -1

    if by - BALL_R <= 0:
        by = BALL_R
        bdy = 1
    elif by + BALL_R >= DISP_H - 1:
        by = DISP_H - 1 - BALL_R
        bdy = -1

    draw_ball(bx, by, speed)