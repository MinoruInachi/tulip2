# AMYboard Sketch
# DESCRIPTION: MIDI debug monitor. Shows every incoming MIDI message
# (raw bytes + decoded status/channel/data) on the OLED as a scrolling
# log, so you can see exactly what the Minilab is actually sending.
import amy, midi, amyboard

MAX_LINES = 8       # how many messages to keep on screen at once
LINE_HEIGHT = 15

log_lines = []
display_dirty = True

# Keep AMY quiet-ish so it's obvious this sketch is just about MIDI,
# but still leave channel 1 alive so you can confirm notes work too.
amy.send(synth=1, patch=128, num_voices=6)

amyboard.init_display()


def status_name(status_nibble):
    return {
        0x80: "NoteOff",
        0x90: "NoteOn",
        0xA0: "PolyAT",
        0xB0: "CC",
        0xC0: "ProgCh",
        0xD0: "ChanAT",
        0xE0: "PitchB",
    }.get(status_nibble, "0x%02X" % status_nibble)


def format_msg(m):
    if not m:
        return "(empty)"
    raw = " ".join("%02X" % b for b in m)
    status = m[0] & 0xF0
    chan = (m[0] & 0x0F) + 1
    name = status_name(status)

    if status == 0xB0 and len(m) >= 3:
        return "ch%d CC%d=%d  [%s]" % (chan, m[1], m[2], raw)
    elif status == 0xC0 and len(m) >= 2:
        return "ch%d PC=%d  [%s]" % (chan, m[1], raw)
    elif status in (0x80, 0x90) and len(m) >= 3:
        return "ch%d %s n%d v%d [%s]" % (chan, name, m[1], m[2], raw)
    else:
        return "ch%d %s [%s]" % (chan, name, raw)


def draw():
    d = amyboard.display
    d.fill(0)
    d.text("MIDI MONITOR", 0, 0, 200)
    y = 12
    # show most recent messages, most recent at bottom
    for line in log_lines[-MAX_LINES:]:
        d.text(line[:21], 0, y, 255)   # truncate to fit 128px width
        y += LINE_HEIGHT
    amyboard.display_refresh()


draw()


def midi_cb(m):
    global display_dirty
    text = format_msg(m)
    print("MIDI:", text)   # also visible over serial/REPL if connected
    log_lines.append(text)
    if len(log_lines) > MAX_LINES:
        del log_lines[0]
    display_dirty = True


midi.add_callback(midi_cb)


def loop():
    global display_dirty
    if display_dirty:
        display_dirty = False
        draw()

# Do not edit. Set automatically by the knobs on AMYboard Online.
_auto_generated_knobs = """

"""
