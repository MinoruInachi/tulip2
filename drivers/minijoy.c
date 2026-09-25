/* nulllab "mini-joystick module" — an I2C thumbstick with four keys —
 * on Tulip 2. https://github.com/nulllaborg/mini-joystick-module
 *
 * The board is a CH32V003 reading one analog stick (with a click) and
 * four tact switches, and answering I2C at 0x5A with a register a byte
 * each: 0x10 X and 0x11 Y (0..255, 128 at rest; the README says Y is
 * 0 at the top and the board says 255 -- see push_state), and a STATE
 * byte per key at 0x20 (the stick click, "OK") and 0x21..0x24, whose
 * vendor names do not match the keycaps (see BTN_BIT). Those numbers
 * are the vendor's own Arduino library (JoystickHandle.h in the V1.0.0
 * release); the README carries no register map, and nothing else does.
 *
 * IT IS POWERED FROM 3.3 V HERE, WHATEVER THE README SAYS. The schematic
 * puts VCC straight on the CH32V003's VDD with no regulator (the part
 * runs 2.7..5.5 V) and hangs the bus pull-ups off the same VCC -- so
 * "5 V supply" means SDA and SCL pulled to 5 V, on a P4 whose pins are
 * 3.3 V only. Off 3V3 it runs and the bus sits at 3.3 V. Same shared
 * shell bus as the Qw/ST Pad (controller 0, SDA 32 / SCL 33), same
 * 4-pin connector order (G, V, SDA, SCL).
 *
 * WHAT IT DRIVES: pad slot 0, source 0, exactly the Qw/ST Pad's claim
 * and for its reason (both are "player 1's controller"; it shares the
 * slot with a USB gamepad by design). The stick is the LEFT ANALOG
 * STICK (Q16 both axes, up negative -- screen coordinates, the XInput
 * driver's convention) AND the d-pad past a threshold with hysteresis,
 * so a game written for either reads it. The keys are the face diamond
 * as PRINTED on the board (A, B, X, Y -- see BTN_BIT for the register
 * order, which is not the vendor's) and the stick's click is A as well,
 * the main button, so a thumb that never leaves the stick can still fire.
 *
 * THE KEY BYTE IS AN EVENT, NOT A LEVEL, and that decides the reader.
 * The module's firmware reports a button-library state machine: 0
 * press-down, 1 press-up, 2 repeat, 3 single click, 4 double click, 5
 * long-press start, 6 long-press hold, 8 none. Whether "0" persists for
 * the whole press or fires once is not documented, so the driver keeps
 * its own held bit: set by 0/2/5/6, cleared by 1/8, and a 3 or 4 that
 * arrives with the bit clear (a tap the firmware collapsed into a
 * click after release) is pushed as a one-poll press so a short tap is
 * never lost. Either firmware behaviour reads right.
 *
 * Seven one-byte reads a poll, because the vendor library reads one
 * register at a time and whether the part auto-increments is not
 * something to find out by getting a garbage Y. ~2 ms of a 400 kHz bus
 * at 50 Hz, under the shared bus's own mutex.
 *
 * The probe cadence, its backoff while the bus is silent, and the
 * READ-BACK-BEFORE-BELIEVING-AN-ACK rule are the Qw/ST Pad driver's,
 * for the two reasons its file spells out: an absent-address probe can
 * store to address zero inside IDF's I2C ISR, and a floating SDA
 * fake-ACKs every address. Here "reads back" is the seven registers
 * making sense together -- every key byte a legal state and the seven
 * not all one value -- since a stuck line echoes one level and a real
 * module does not. */
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include "driver/i2c_master.h"
#include "esp_err.h"

#include "surfer.h"        /* surf_pad_* feed API */
#include "i2c_shell.h"
#include "minijoy.h"

#define JOY_ADDR    0x5A
#define REG_X       0x10
#define REG_Y       0x11
#define REG_BTN     0x20   /* OK, C, A, B, D at 0x20..0x24 */
#define N_BTN       5

/* the vendor firmware's key states */
#define ST_DOWN     0
#define ST_UP       1
#define ST_REPEAT   2
#define ST_CLICK    3
#define ST_DCLICK   4
#define ST_LONG     5
#define ST_HOLD     6
#define ST_NONE     8

/* which surfer bit each key register drives, 0x20..0x24 in order. THE
 * VENDOR HEADER'S NAMES ARE NOT THE KEYCAPS: measured on the bench,
 * the register it calls C (0x21) is the key printed A, its D (0x24) is
 * the key printed X, and its A (0x22) is the key printed Y; only B
 * agrees. The stick click (0x20) is the MAIN button for now, the same
 * bit as A. */
static const uint16_t BTN_BIT[N_BTN] = {SURF_BTN_A, SURF_BTN_A, SURF_BTN_Y,
                                        SURF_BTN_B, SURF_BTN_X};

#define SLOT        0      /* player 1, the Qw/ST Pad's and the USB pad's slot */
#define POLL_MS     20     /* 50 Hz */
#define RESCAN_MS      1000
#define RESCAN_MAX_MS  30000
#define MISS_MAX    3
#define IO_TIMEOUT  50
#define DPAD_ON     48     /* stick travel off centre that makes a d-pad bit... */
#define DPAD_OFF    32     /* ...and how far back it has to come to clear it */

static struct {
    i2c_master_dev_handle_t dev;
    bool    present;
    bool    drove;
    uint8_t miss;
    bool    held[N_BTN];
    uint8_t dpad;
} J;

static esp_err_t reg_read(uint8_t reg, uint8_t *out)
{
    return i2c_master_transmit_receive(J.dev, &reg, 1, out, 1, IO_TIMEOUT);
}

/* X, Y and the five key states; false on a bus error */
static bool read_all(uint8_t *x, uint8_t *y, uint8_t st[N_BTN])
{
    if (reg_read(REG_X, x) != ESP_OK || reg_read(REG_Y, y) != ESP_OK)
        return false;
    for (int i = 0; i < N_BTN; i++)
        if (reg_read((uint8_t)(REG_BTN + i), &st[i]) != ESP_OK)
            return false;
    return true;
}

static bool legal_state(uint8_t s)
{
    return s <= ST_HOLD || s == ST_NONE;
}

/* an ACK is not a joystick: the seven bytes have to look like one */
static bool looks_like_joystick(void)
{
    uint8_t x, y, st[N_BTN];
    if (!read_all(&x, &y, st))
        return false;
    bool same = x == y;
    for (int i = 0; i < N_BTN; i++) {
        if (!legal_state(st[i]))
            return false;
        same = same && st[i] == x;
    }
    return !same;
}

static void push_state(uint8_t x, uint8_t y, const uint8_t st[N_BTN])
{
    /* the stick: Q16, full travel at the byte's ends, up NEGATIVE
     * (screen coordinates, the XInput driver's convention). The README
     * says Y is 0 at the top; the module on the bench reads 255 with
     * the stick pushed up, so Y is flipped here -- measured, not read. */
    int32_t ax = ((int32_t)x - 128) * (SURF_ONE / 128);
    int32_t ay = (128 - (int32_t)y) * (SURF_ONE / 128);
    surf_pad_set_axis(SLOT, 0, 0, ax);
    surf_pad_set_axis(SLOT, 0, 1, ay);
    /* ...and as a d-pad, with hysteresis so a stick resting near the
     * threshold does not chatter */
    int dx = (int)x - 128, dy = 128 - (int)y;
    uint8_t d = J.dpad;
    #define EDGE(bit, v) do { \
        if ((v) > DPAD_ON) d |= (bit); \
        else if ((v) < DPAD_OFF) d &= (uint8_t)~(bit); } while (0)
    EDGE(SURF_DPAD_RIGHT, dx);
    EDGE(SURF_DPAD_LEFT, -dx);
    EDGE(SURF_DPAD_DOWN, dy);
    EDGE(SURF_DPAD_UP, -dy);
    #undef EDGE
    J.dpad = d;
    surf_pad_set_dpad_src(SLOT, 0, d);

    uint16_t btn = 0;
    for (int i = 0; i < N_BTN; i++) {
        uint8_t s = st[i];
        bool pulse = false;
        if (s == ST_DOWN || s == ST_REPEAT || s == ST_LONG || s == ST_HOLD)
            J.held[i] = true;
        else if (s == ST_UP || s == ST_NONE)
            J.held[i] = false;
        else if (s == ST_CLICK || s == ST_DCLICK)
            pulse = !J.held[i];   /* a tap already over: one poll of it */
        if (J.held[i] || pulse)
            btn |= BTN_BIT[i];
    }
    surf_pad_set_buttons_src(SLOT, 0, btn);
}

/* let go of what we drove and nothing else -- the Qw/ST Pad's rule:
 * source 0 is shared with the USB pad, and source 1 is the keyboard */
static void joy_release(void)
{
    if (!J.drove)
        return;
    J.drove = false;
    J.dpad = 0;
    for (int i = 0; i < N_BTN; i++)
        J.held[i] = false;
    surf_pad_set_dpad_src(SLOT, 0, 0);
    surf_pad_set_buttons_src(SLOT, 0, 0);
    surf_pad_set_axis(SLOT, 0, 0, 0);
    surf_pad_set_axis(SLOT, 0, 1, 0);
}

static void minijoy_task(void *arg)
{
    (void)arg;
    i2c_master_bus_handle_t bus;
    if (shell_i2c_bus(&bus) != ESP_OK) {
        printf("minijoy: no shell i2c bus, joystick disabled\n");
        vTaskDelete(NULL);
        return;
    }
    i2c_device_config_t d = {.dev_addr_length = I2C_ADDR_BIT_LEN_7,
                             .device_address = JOY_ADDR,
                             .scl_speed_hz = SHELL_I2C_HZ};
    if (i2c_master_bus_add_device(bus, &d, &J.dev) != ESP_OK) {
        printf("minijoy: could not add 0x%02x to the bus\n", JOY_ADDR);
        vTaskDelete(NULL);
        return;
    }
    int since_scan = RESCAN_MS;
    int rescan_ms  = RESCAN_MS;
    for (;;) {
        if (!J.present && (since_scan += POLL_MS) >= rescan_ms) {
            since_scan = 0;
            if (shell_i2c_ping(J.dev, 20) == ESP_OK && looks_like_joystick()) {
                J.present = true;
                J.miss = 0;
                J.drove = false;
                rescan_ms = RESCAN_MS;
                printf("minijoy: joystick at 0x%02x\n", JOY_ADDR);
            } else if (rescan_ms < RESCAN_MAX_MS) {
                rescan_ms *= 2;
                if (rescan_ms > RESCAN_MAX_MS)
                    rescan_ms = RESCAN_MAX_MS;
            }
        }
        if (J.present) {
            uint8_t x, y, st[N_BTN];
            if (read_all(&x, &y, st)) {
                J.miss = 0;
                J.drove = true;
                push_state(x, y, st);
            } else if (++J.miss >= MISS_MAX) {
                J.present = false;
                joy_release();
                rescan_ms = RESCAN_MS;
                since_scan = RESCAN_MS;
                printf("minijoy: joystick gone\n");
            }
        }
        vTaskDelay(pdMS_TO_TICKS(POLL_MS));
    }
}

void minijoy_init(void)
{
    static bool started;
    if (started)
        return;
    started = true;
    /* on the bus's own core: see i2c_shell.c */
    xTaskCreatePinnedToCore(minijoy_task, "tulip_joy", 3072, NULL, 4, NULL,
                            SHELL_I2C_CORE);
}

bool minijoy_present(void)
{
    return J.present;
}
