#--------------------------------------------------------------------------
# AMYboard Sketch
# DESCRIPTION: 2x FM 6op for a VOX Continental organ "impression"
#              with 6 drawbars and vibrato
#
# - drawbars can be CC controlled (see vox_cc[] to change them,
#   they're set to whatever my X-Touch mini was configured
#
# - modwheel controls vibrato activation (as an ON/OFF switch only)
# - vibrato rate and depth can be adjusted by the two rightmost knobs
#
# NOTE: I gave up referencing a real emulation plugin, maybe it is
#       simply not possible to get the right sound with 2op stacks
#--------------------------------------------------------------------------

#import amy, midi, plugname
import amy, midi

PLUG_SELF = 10
DEF_VOLUME = 1.0
MAX_VOLUME = 4.0

amy.reset()
amy.send(synth=1, num_voices=0)
midi.MIDI_CALLBACKS.clear()

#--------------------------------------------------------------------------
FM_BIAS    = 1.88e-04
MIN_DB_VAL = 5.00e-05

CC_N0 = 3.92156863e-03  #  [0.0, 127.0]  => [0.0, 0.25, 0.5] linear
CC_N1 = 7.87401575e-03  #  [0.0, 127.0]  => [0.0, 0.50, 1.0] linear
CC_N2 = 1.57480315e-02  #  [0.0, 127.0]  => [0.0, 1.00, 2.0] linear
CC_N3 = 1.53787005e-05  # [0.0, 65025.0] => [0.0, 0.25. 1.0] arg=2*x^2

_curr_prog = 0
_vib_curr =  0
_vib_prev = -1

SQRT2 = 1.41421456237
HSRT2 = 0.70710678119

#--------------------------------------------------------------------------
MOD_NDX_BASE = 0.009
MOD_NDX_DIFF = 0.533

DEBUG_MIX = False

DEF_VIB_SPEED = 6.817
DEF_VIB_DEPTH = 0.400

#--------------------------------------------------------------------------
vox_cc = [
     72,  95, 113,  28,  74,  71,  47,  70,
    116, 112, 114,  29,  85,  86,  87,  88,
]

vox_db = [
    0.0, 1.0, 1.0, 1.0, 0.5, 1.0, 0.5, 0.5,
    0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5,
]

db_name = [
    "[ 16']", "[ 8' ]", "[ 4' ]", "[ IV ]",
    "[ S  ]", "[ M  ]", "[rate]", "[dpth]",
    "[mmin]", "[mmax]", "[xMRx]", "{ b4 }",
    "{ b5 }", "{ b6 }", "{ b7 }", "{ b8 }",
]

#--------------------------------------------------------------------------
#def _switch_plug_specific_extras():
#    return
#
#def switch_plug(n):
#    global PLUG_SELF
#    if n == PLUG_SELF:
#        print("plugin %03d is already running!" % n)
#        return
#    elif n == 99:
#        fname = "/user/current/reboot.py"
#    else:
#        _switch_plug_specific_extras()
#        fname = plugname.get(n)
#    print("loading plugin \'%s\'..." % fname, end='')
#    try:
#        globs = { "__name__": "__main__", "__file__": fname }
#        with open(fname, "r") as f:
#            code = f.read()
#        exec(code, globs)
#    except:
#        print("FAILED")
#        n = PLUG_SELF
#        PLUG_SELF = -1
#        print("re", end='')
#        switch_plug(n)
def switch_plug(n):
    # do nothing but print
    print("+++ bank hi : %d" % n)

#--------------------------------------------------------------------------
def set_proto(n):
    # FIXME: using the patch store/retrieve seems to break everything
    # now sending them raw to i1 (truth is I don't know WTF I'm doing LOL)
    ##amy.start_store_patch()
    amy.send_raw( "i1v1a2.00,0,0,1,0,0.001A0,0.000188,3,1,1,0.000188L7I2.0Z")
    amy.send_raw( "i1v2a0.11,0,0,1,0,0.001A0,0.000188,2,1,2,0.000188L7I4.0Z")
    amy.send_raw( "i1v3a2.00,0,0,1,0,0.001A0,0.000188,2,1,2,0.000188L7I1.0Z")
    amy.send_raw( "i1v4a0.11,0,0,1,0,0.001A0,0.000188,1,1,3,0.000188L7I2.0Z")
    amy.send_raw( "i1v5a2.00,0,0,1,0,0.001A0,0.000188,1,1,3,0.000188L7I0.5Z")
    amy.send_raw( "i1v6a0.11,0,0,1,0,0.001A0,0.000188,0,1,4,0.000188L7I1.0Z")
    amy.send_raw( "i1v7w0a0.5f6.817P0.33Z")
    amy.send_raw( "i1v8w0a0.5f6.817P0.00Z")
    amy.send_raw( "i1v0w8a1,0,0,0,0,0f0,1,0,1,0,0.04,0A0,1,0,1,0,1,0,1,731,1L8c10O6,5,4,3,2,1o5b0.02Z")
    amy.send_raw("i1v11a0.33,0,0,1,0,0.001A0,0.000188,4,1,0,0.000188L9I8.0Z")
    amy.send_raw("i1v12a0.40,0,0,1,0,0.001A0,0.000188,4,1,0,0.000188L9I5.0Z")
    amy.send_raw("i1v13a0.50,0,0,1,0,0.001A0,0.000188,4,1,0,0.000188L9I4.0Z")
    amy.send_raw("i1v14a0.13,0,0,1,0,0.001A0,0.000188,3,1,1,0.000188L9I8.0Z")
    amy.send_raw("i1v15a0.67,0,0,1,0,0.001A0,0.000188,4,1,0,0.000188L9I3.0Z")
    amy.send_raw("i1v16a0.17,0,0,1,0,0.001A0,0.000188,3,1,1,0.000188L9I6.0Z")
    amy.send_raw( "i1v9w0a0.5f6.817P0.67Z")
    amy.send_raw("i1v17w0a0.5f6.817P0.00Z")
    amy.send_raw("i1v10w8a1,0,0,0,0,0f0,1,0,1,0,0.04,0A 0,1,0,1,0,1,0,1,731,1L17O16,15,14,13,12,11o29b0.01Z")
    amy.send_raw("k0Z")
    ##amy.stop_store_patch(n)

def vox_refresh(n):
    amy_send_raw("i%dO1,2,3,4,5,6o5c10" % n);
    amy_send_raw("i%dO11,12,13,14,15,16o29", n);

def _op_level(n, val):
    msg = "i1v%da" % n + str(val + FM_BIAS) + "Z"
    amy.send_raw(msg)

def _op_pitch(n, val):
    msg = "i1v%df" % n + str(val) + "Z"
    amy.send_raw(msg)

def _op_ratio(n, val):
    msg = "i1v%dI" % n + str(val) + "Z"
    amy.send_raw(msg)

#--------------------------------------------------------------------------
#def _ratio_update(mrt):
#    _op_ratio( 2, 2.0 * mrt)       #   4'
#    _op_ratio( 4, 1.0 * mrt)       #   8'
#    _op_ratio( 6, 0.5 * mrt)       #  16'
#    _op_ratio(14, 4.0 * mrt)       #   2'   \_IV
#    _op_ratio(16, 3.0 * mrt)       # 2-2/3' /

def vibrato_update(rate, dpth):
    for i in range(0, 3):
        _op_pitch(7+i, rate)
        _op_level(7+i, dpth)
    _op_pitch(17, rate)
    _op_level(17, dpth)

def _sqrt(x):
    return x ** 0.5

def _pow2(x):
    return x ** 2.0

def vox_model_update():
    global _vib_curr
    # t0 = vox_db[10] * 127.0
    # t0 = 0.5 * (1.0 + (t0 // 8))
    #_ratio_update(t0)
    t0 = 0 # <- too lazy to remove one of the "print" below
#___________________________________________________________
    t1 = MOD_NDX_BASE * vox_db[8]
    t2 = MOD_NDX_DIFF * vox_db[9]
    t3 = t1 + t2
    lns = ( _sqrt(vox_db[4]) + _sqrt(vox_db[5]) ) * 0.5
    brt = vox_db[5] / ( 1 + vox_db[4] + vox_db[5] )
    ndx = t1 + (t2 * brt)
    tmp = vox_db[3] * lns   # common for IV
#___________________________________________________________
    if DEBUG_MIX:
        print(" loudness=%.3f"   % lns, end='')
        print(" brightness=%.3f" % brt, end='')
        print(" min_index=%.3f" % t1, end='')
        print(" max_index=%.3f" % t3, end='')
        print(" mod_index=%.3f"  % ndx, end='')
        print(" ratio=%.1f" % t0, end='')
        print(" mix_common=%.3f"  % tmp)
#___________________________________________________________
    # set carrier levels
    _op_level( 1, vox_db[2] * lns)  #   4'
    _op_level( 3, vox_db[1] * lns)  #   8'
    _op_level( 5, vox_db[0] * lns)  #  16'
    _op_level(11, 0.467 * tmp)      #   1'   \
    _op_level(12, 0.483 * tmp)      # 1-3/5' |_IV
    _op_level(13, 0.517 * tmp)      #   2'   |
    _op_level(15, 0.533 * tmp)      # 2-2/3' /
    # set modulator levels
    _op_level( 2, 0.96 * ndx)       #   4'
    _op_level( 4, 0.98 * ndx)       #   8'
    _op_level( 6, 0.99 * ndx)       #  16'
    _op_level(14, 0.92 * ndx)       #   2'   \_IV
    _op_level(16, 0.93 * ndx)       # 2-2/3' /
    # FIXME: something is not quite right in S vs M interaction
    # TODO: feedback proportional to ndx ?
    # TODO: maybe reverb control ?
    # MAYBE: some detune control ?
    # MAYBE: make min and max mod index tunable?
    if _vib_curr:
        vrate = vox_db[8] * 2.0 * DEF_VIB_SPEED
        vdpth = vox_db[9] * 2.0 * DEF_VIB_DEPTH
    else:
        vrate = 0.0
        vdpth = MIN_DB_VAL
    vibrato_update(vrate, vdpth)

#--------------------------------------------------------------------------
def midi_cb(m):
    global _vib_curr, _vib_prev
    global _curr_prog
    if not m or len(m) < 3:
        return
    cmd = m[0] & 0xF0
    chn = m[0] & 0x0F
    key, vel = m[1], m[2]
    if cmd == 0x90 and vel == 0x00:
        cmd, vel = 0x80, 0x40
    #________________
    if   cmd == 0xB0:
        n = -1
        if   key ==   0:
            print("--- bank_hi: %d" % vel)
            #switch_plug(vel)
        elif key ==   1:
            if   vel >= 68:
                _vib_curr = 1
            elif vel <  60:
                _vib_curr = 0
            if _vib_curr != _vib_prev:
                if _vib_curr:
                    print(">>> vibrato ON")
                else:
                    print(">>> vibrato OFF")
                vox_model_update()
                _vib_prev = _vib_curr
        elif key == 7:
            fvol = (vel * MAX_VOLUME) / 127.0
            print("+++ volume: %.2f" % fvol)
            amy.send(volume=fvol)
        elif key == 53:
            # this will switch program (some day)
            _curr_prog = vel
        elif key == 64:
            # sustain pedal - it's managed directly
            # ...but should be <64 OFF and >=64 ON !
            msg = "ON" if vel > 0 else "OFF"
            print(">>> sustain: %s" % msg)
        else: # 6 drawbars + 2 controls from vox_cc[] table
            n = -1
            for i in range(0, 16):
                if key == vox_cc[i]:
                    n = i
                    break
            if n >= 0:
                if n < 6:   # only proper drawbars, keep the rest linear?
                    t = (vel * 2) + 1   # to 1..255 range, step 2
                    t = t * t * CC_N3   # quadratic and back to 0.0..1.0
                else:       # other are just ctrls managed by same table
                    t = vel * CC_N1
                if t < MIN_DB_VAL:  # avoid falling to 0.0 - it kills the
                    t = MIN_DB_VAL  # "all DBs 0, push key, pull DB" move
                vox_db[n] = t
                print("+++ drawbar " + db_name[n] + " (%d)" % n, end='')
                print(" = %.2f" % vox_db[n] + " (%d)" % vel)
                vox_model_update()
            else:
                print("*** unknown CC %d:" % key + " %d\n" % vel)
                # getting spurious CCs when abundantly moving controls
                # with heavy debug output going, at the moment this is
                # a sign that we missed something in the input stream!
                # for good measure, shut off all active notes:
                print(">>> ALL NOTES OFF <<<")
                for i in range(36, 96):
                    amy.send(synth=1, note=i, vel=0)


#--------------------------------------------------------------------------
print("OK")

amy.send(synth=1, num_voices=4, oscs_per_voice=18)
set_proto(1024)
##amy.send(synth=1, patch=1024)
vox_model_update()

amy.send(reverb="0.4,0.75,0.4")
amy.send(volume=DEF_VOLUME)
midi.add_callback(midi_cb)

#--------------------------------------------------------------------------
def loop():
    pass

#--------------------------------------------------------------------------

# Do not edit. Set automatically by the knobs on AMYboard Online.
_auto_generated_knobs = """

"""
