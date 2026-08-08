# AMYboard Sketch
# DESCRIPTION: Live oscilloscope waveform on the OLED display with a random Juno-6 preset loaded at boot.
import amy, amyboard, struct, random, tulip
from patches import patches as PRESET_NAMES

# The two oscs aren't chained, so every per-osc setting has to be sent to each osc.
# AMY's default volume (1) attenuates the output by -20dB for synth headroom. Rather than turn up
# the global volume (which would affect everything), give each AUDIO_IN osc a fixed 10x gain (amp=10)
# to reach unity, leaving vel for note dynamics.
amy.send(synth=18, num_voices=1, oscs_per_voice=2)
amy.send(synth=18, osc=0, wave=amy.AUDIO_IN0, pan=0, amp=10)
amy.send(synth=18, osc=1, wave=amy.AUDIO_IN1, pan=1, amp=10)
# Turn on a note on each osc so both channels sound. The note number is required but ignored.
amy.send(synth=18, osc=0, vel=1, note=60)
amy.send(synth=18, osc=1, vel=1, note=60)

# Set up the display
amyboard.init_display()
d = amyboard.display

WAVEFORM_MAX = 32767.0
W = 128
H = 64
SCOPE_TOP = 32

def draw_waveform():
    if d is None or not d.available:
        return
    raw = tulip.amy_get_output_buffer()
    if not raw or len(raw) < 4:
        return
    num_samples = len(raw) // 2
    waveform = struct.unpack('<' + str(num_samples) + 'h', raw)
    stereo_len = num_samples // 2

    # Find a rising zero crossing for trigger stability
    search_end = stereo_len - W
    if search_end < 1:
        search_end = 1
    start = 0
    for i in range(1, min(search_end, stereo_len - 1)):
        prev = (waveform[2 * (i - 1)] + waveform[2 * (i - 1) + 1]) // 2
        curr = (waveform[2 * i] + waveform[2 * i + 1]) // 2
        if prev <= 0 < curr:
            start = i
            break

    # Clear scope area
    d.fill_rect(0, SCOPE_TOP, W, H, 0)

    # Draw centre line dim
    mid_y = SCOPE_TOP + H // 2
    d.line(0, mid_y, W - 1, mid_y, 3)

    # Plot waveform
    last_x = 0
    last_y = mid_y
    for x in range(W):
        idx = start + x
        if idx >= stereo_len:
            break
        sample = (waveform[2 * idx] + waveform[2 * idx + 1]) // 2
        y = SCOPE_TOP + int((H // 2) * (1.0 - float(sample) / WAVEFORM_MAX))
        if y < SCOPE_TOP:
            y = SCOPE_TOP
        if y > SCOPE_TOP + H - 1:
            y = SCOPE_TOP + H - 1
        if x > 0:
            d.line(last_x, last_y, x, y, 15)
        last_x = x
        last_y = y

    amyboard.display_refresh()

def loop():
    draw_waveform()

# Do not edit. Set automatically by the knobs on AMYboard Online.
_auto_generated_knobs = """

"""
