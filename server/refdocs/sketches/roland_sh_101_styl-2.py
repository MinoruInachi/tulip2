# AMYboard Sketch
# DESCRIPTION: Roland SH-101 style monophonic analog synth with 8-knob rotary encoder control for realtime parameter adjustment.
import amy, sequencer, amyboard

sequencer.tempo(120)

amy.send(synth=1, num_voices=1, oscs_per_voice=4)

# LFO: triangle wave with fade-in delay
amy.send(synth=1, osc=1, wave=amy.TRIANGLE, freq=0.5, amp=1)
amy.send(synth=1, osc=1, bp1='200,0,3000,1.0,5000,0')

# SILENT control osc: applies VCA envelope + 24dB LPF to chained oscs
amy.send(synth=1, osc=0, wave=amy.SILENT, chained_osc=2,
         mod_source=1,
         filter_type=amy.FILTER_LPF24,
         filter_freq={'const': 900, 'eg1': 2.5},
         resonance=1.8,
         amp={'const': 0.72, 'vel': 1, 'eg0': 1},
         bp0='5,1,80,0.65,300,0')

# VCF envelope on osc 0 via bp1
amy.send(synth=1, osc=0, bp1='5,1,200,0.25,400,0')

# OSC A: Sawtooth
amy.send(synth=1, osc=2, wave=amy.SAW_UP,
         amp={'const': 0.8, 'note': 0, 'vel': 0, 'eg0': 0, 'eg1': 0, 'mod': 0},
         freq={'const': 440, 'note': 1, 'mod': 0.02, 'bend': 1},
         mod_source=1,
         chained_osc=3)

# OSC B: Pulse with PWM driven by LFO
amy.send(synth=1, osc=3, wave=amy.PULSE,
         amp={'const': 0.55, 'note': 0, 'vel': 0, 'eg0': 0, 'eg1': 0, 'mod': 0},
         freq={'const': 440, 'note': 1, 'mod': 0.015, 'bend': 1},
         duty={'const': 0.5, 'mod': 0.28},
         mod_source=1)

# Portamento (glide)
amy.send(synth=1, portamento=60)

# Subtle chorus and reverb
amy.send(chorus='0.5,1,0.25,0.4')
amy.send(reverb='0.3,0.5,0.1')

# MIDI CC mappings
amy.send(synth=1, midi_cc='74,1,100,8000,0,i%iv0F%v')
amy.send(synth=1, midi_cc='71,0,0.5,6.0,0,i%iv0R%v')
amy.send(synth=1, midi_cc='76,0,0.1,8,0,i%iv1f%v')
amy.send(synth=1, midi_cc='65,0,0,500,0,i%iL%v')

# Encoder setup
# Encoder 0: Filter cutoff  (100 .. 8000 Hz)
# Encoder 1: Resonance      (0.5 .. 6.0)
# Encoder 2: LFO rate       (0.1 .. 8.0 Hz)
# Encoder 3: LFO vibrato depth (0.0 .. 0.1)
# Encoder 4: Portamento     (0 .. 500 ms)
# Encoder 5: OSC B amp mix  (0.0 .. 1.2)
# Encoder 6: VCA sustain    (0.0 .. 1.0)
# Encoder 7: Pulse width    (0.05 .. 0.95)

enc = amyboard.encoder()

_filter_freq = 900.0
_resonance   = 1.8
_lfo_rate    = 0.5
_lfo_depth   = 0.02
_portamento  = 60.0
_oscb_amp    = 0.55
_vca_sus     = 0.65
_pulse_width = 0.5

_last = [enc.read(i) for i in range(enc.encoders)]

_LED_COLORS = [
    (0,   80,  80),
    (0,   0,   120),
    (80,  0,   80),
    (60,  60,  0),
    (0,   80,  0),
    (120, 40,  0),
    (80,  0,   0),
    (40,  40,  80),
]

for _i in range(min(enc.encoders, enc.leds)):
    _r, _g, _b = _LED_COLORS[_i]
    enc.led(_i, _r, _g, _b)


def _clamp(val, lo, hi):
    if val < lo:
        return lo
    if val > hi:
        return hi
    return val


def loop():
    global _filter_freq, _resonance, _lfo_rate, _lfo_depth
    global _portamento, _oscb_amp, _vca_sus, _pulse_width, _last

    for i in range(enc.encoders):
        pos = enc.read(i)
        delta = pos - _last[i]
        _last[i] = pos
        if delta == 0:
            continue

        if i == 0:
            _filter_freq = _clamp(_filter_freq + delta * 50.0, 100.0, 8000.0)
            amy.send(synth=1, osc=0, filter_freq={'const': _filter_freq, 'eg1': 2.5})

        elif i == 1:
            _resonance = _clamp(_resonance + delta * 0.1, 0.5, 6.0)
            amy.send(synth=1, osc=0, resonance=_resonance)

        elif i == 2:
            _lfo_rate = _clamp(_lfo_rate + delta * 0.1, 0.1, 8.0)
            amy.send(synth=1, osc=1, freq=_lfo_rate)

        elif i == 3:
            _lfo_depth = _clamp(_lfo_depth + delta * 0.002, 0.0, 0.1)
            amy.send(synth=1, osc=2,
                     freq={'const': 440, 'note': 1, 'mod': _lfo_depth, 'bend': 1})

        elif i == 4:
            _portamento = _clamp(_portamento + delta * 10.0, 0.0, 500.0)
            amy.send(synth=1, portamento=int(_portamento))

        elif i == 5:
            _oscb_amp = _clamp(_oscb_amp + delta * 0.05, 0.0, 1.2)
            amy.send(synth=1, osc=3,
                     amp={'const': _oscb_amp, 'note': 0, 'vel': 0,
                          'eg0': 0, 'eg1': 0, 'mod': 0})

        elif i == 6:
            _vca_sus = _clamp(_vca_sus + delta * 0.02, 0.0, 1.0)
            sus_str = '{:.3f}'.format(_vca_sus)
            amy.send(synth=1, osc=0, bp0='5,1,80,' + sus_str + ',300,0')

        elif i == 7:
            _pulse_width = _clamp(_pulse_width + delta * 0.02, 0.05, 0.95)
            amy.send(synth=1, osc=3, duty={'const': _pulse_width, 'mod': 0.28})

        if i < enc.leds:
            _r, _g, _b = _LED_COLORS[i]
            enc.led(i, min(255, _r * 3), min(255, _g * 3), min(255, _b * 3))