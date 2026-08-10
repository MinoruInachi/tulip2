/* Pimoroni Qw/ST Pad — an I2C game controller — on Tulip 5.
 *
 * The whole product is a TCA9555 16-bit I/O expander behind a Qwiic /
 * STEMMA-QT connector: ten buttons in (a d-pad, an A/B/X/Y diamond, and
 * the two small + and - keys), four LEDs out, and NOTHING else. The
 * 4-pin cable carries no interrupt line, so this POLLS — there is no
 * edge to wait on.
 *
 * It reads the expander and pushes abstract pad state into surfer's
 * feed API, the same boundary usb_input.c sits on: a driver says
 * "button A down", never "register 0x00 bit 14". A game reads
 * `surfer.pad(0)` and cannot tell this from the XInput pad.
 *
 * FOUR PADS, FOUR SLOTS. The board's address jumpers give 0x21, 0x23,
 * 0x25 and 0x27, and that maps straight onto surfer's four pad slots
 * (0x21 -> pad 0 ... 0x27 -> pad 3). Local multiplayer on a two-wire
 * bus is the point of the product, and it costs a splitter cable. Each
 * pad lights the LED that says which slot it got, which is Pimoroni's
 * own convention (`show_address`) and the quickest way to see that the
 * jumpers are what you think they are.
 *
 * It writes pad SOURCE 0, the hardware channel — so a Qw/ST Pad at the
 * default 0x21 and a USB gamepad both drive pad 0 and will fight over
 * it (each write replaces the field). That is the right default: both
 * are "the controller for player 1". Move the pad to 0x23 to use both
 * at once. Source 1 is surfer's keyboard map and is left alone.
 *
 * The register numbers, the config/polarity words and the button bit
 * positions are Pimoroni's own driver (qwstpad-micropython,
 * src/qwstpad.py, MIT) — the expander is general-purpose, so which pin
 * is which button is a fact about the BOARD and not guessable.
 */
#include <stdio.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include "driver/i2c_master.h"
#include "esp_err.h"

#include "surfer.h"        /* surf_pad_* feed API */
#include "i2c_shell.h"
#include "qwstpad.h"

/* TCA9555 registers. Each is a PAIR (port0 then port1), so a 16-bit
 * little-endian write from the port0 address sets both: bits 0..7 are
 * expander pins 0..7, bits 8..15 are pins 8..15. */
#define TCA_INPUT_PORT0     0x00
#define TCA_OUTPUT_PORT0    0x02
#define TCA_POLARITY_PORT0  0x04
#define TCA_CONFIG_PORT0    0x06

/* Which expander pin each control sits on. */
#define BIT_UP      1
#define BIT_LEFT    2
#define BIT_RIGHT   3
#define BIT_DOWN    4
#define BIT_MINUS   5
#define BIT_PLUS    11
#define BIT_B       12
#define BIT_Y       13
#define BIT_A       14
#define BIT_X       15

/* Config: 1 = input. Buttons in (0..5, 11..15), LEDs out (6, 7, 9, 10).
 * Polarity: invert every button pin. The buttons pull their pin to
 * ground, so inverting IN THE CHIP means a read gives 1 = pressed and
 * this file needs no inversion of its own. LEDs are active low, so the
 * idle output word has all four LED pins high. */
#define CFG_WORD    0xF93F
#define POL_WORD    0xF83F
#define LEDS_OFF    0x06C0

#define POLL_MS     16     /* ~60 Hz — a frame, so a game never reads a
                            * pad state older than the one it draws */
/* Probe for a pad plugged in since boot -- BACKED OFF while the bus has
 * answered nothing at all, and that is a crash fix rather than tidiness.
 *
 * A probe of an address with nothing on it NAKs, and IDF tears the
 * transaction down on the NAK. Its ISR does not check what it is tearing
 * down: `i2c_isr_receive_handler` (esp_driver_i2c/i2c_master.c:769)
 * stores the RX FIFO into `i2c_trans.ops[read_buf_pos].data` through a
 * bare `for (i..) ptr[i] = ..` with no NULL test, and the op list
 * `i2c_master_probe` installs is two command-only entries carrying no
 * `.data` at all. So an RX interrupt landing on a probe's torn-down
 * transaction stores to address ZERO.
 *
 * Measured, twice, on a machine with NO PAD PLUGGED IN: `Store access
 * fault` on core 1, MEPC in i2c_ll_read_rxfifo, destination pointer 0,
 * length a garbage 227, peripheral 0x500C4000 -- I2C0, this bus. Probing
 * four absent addresses every second, for ever, is a race run 345,600
 * times a day in exchange for a feature nobody is using, and it took the
 * whole machine down twice in half an hour.
 *
 * So: back off to RESCAN_MAX_MS while the bus is silent, and go straight
 * back to RESCAN_MS the moment anything answers or anything is unplugged
 * -- somebody with their hands on the hardware should not wait thirty
 * seconds. With a pad ALREADY in there is no backoff at all: the bus has
 * a device on it, somebody is plainly using pads, and a second player
 * joining should be found in a second. That is also the case that costs
 * nothing to keep, since a present pad is already being read at 60 Hz.
 *
 * The real bug is IDF's and is worth reporting; this is how tulip5 stops
 * standing in front of it. */
#define RESCAN_MS      1000
#define RESCAN_MAX_MS  30000
#define MISS_MAX    3      /* dropped reads before calling it unplugged */
#define IO_TIMEOUT  50

static const uint8_t ADDRS[QWSTPAD_MAX]   = {0x21, 0x23, 0x25, 0x27};
static const uint8_t LED_BIT[QWSTPAD_MAX] = {6, 7, 9, 10};

static struct {
    i2c_master_dev_handle_t dev;
    bool    present;
    bool    drove;   /* have we ever pushed real state into this slot? */
    uint8_t miss;
} P[QWSTPAD_MAX];

static int n_present;

/* ------------------------------------------------------------------ */

static esp_err_t reg_write16(i2c_master_dev_handle_t d, uint8_t reg, uint16_t v)
{
    uint8_t b[3] = {reg, (uint8_t)(v & 0xff), (uint8_t)(v >> 8)};
    return i2c_master_transmit(d, b, sizeof b, IO_TIMEOUT);
}

static esp_err_t reg_read16(i2c_master_dev_handle_t d, uint8_t reg, uint16_t *out)
{
    uint8_t rd[2];
    esp_err_t err = i2c_master_transmit_receive(d, &reg, 1, rd, sizeof rd,
                                                IO_TIMEOUT);
    if (err == ESP_OK)
        *out = (uint16_t)rd[0] | ((uint16_t)rd[1] << 8);
    return err;
}

/* Set the expander up and light this slot's LED. Run on every ATTACH,
 * not once at boot: a pad that was unplugged comes back in power-on
 * reset — all pins inputs, no polarity inversion — and reads as every
 * button held down at once.
 *
 * AN ACK IS NOT A PAD, so this READS THE CONFIG BACK and insists on the
 * word it just wrote. That is not belt-and-braces; it is the whole
 * defence against a bus that lies. A FLOATING SDA reads back its own
 * last driven level and fake-ACKs EVERY address in a scan (the bench
 * note this cost an evening to learn), so `i2c_master_probe` can answer
 * yes for all four jumper addresses with nothing plugged in at all —
 * and these writes then "succeed" too, because a write's only evidence
 * is an ACK. A read is different: the expander has to reproduce a
 * specific 16-bit word (0xF93F), which a stuck line cannot do, since
 * whatever it echoes is 0x0000 or 0xFFFF or the last byte WE drove.
 *
 * What that phantom cost is in pad_release below: a slot claimed and
 * then dropped again once a second, wiping the d-pad and buttons of the
 * USB gamepad that genuinely owns pad 0 — reported as a controller
 * whose d-pad and face buttons die about a second into being held while
 * the analog sticks stay perfect, which is exactly the fingerprint of a
 * writer that touches the digital fields and not the axes. */
static esp_err_t pad_configure(int slot)
{
    i2c_master_dev_handle_t d = P[slot].dev;
    esp_err_t err = reg_write16(d, TCA_CONFIG_PORT0, CFG_WORD);
    if (err == ESP_OK)
        err = reg_write16(d, TCA_POLARITY_PORT0, POL_WORD);
    if (err != ESP_OK)
        return err;

    uint16_t back = 0;
    err = reg_read16(d, TCA_CONFIG_PORT0, &back);
    if (err != ESP_OK)
        return err;
    if (back != CFG_WORD)
        return ESP_ERR_NOT_FOUND;      /* something ACKed; it is not a pad */

    return reg_write16(d, TCA_OUTPUT_PORT0,
                       (uint16_t)(LEDS_OFF & ~(1u << LED_BIT[slot])));
}

static void push_state(int slot, uint16_t s)
{
    uint8_t dpad = 0;
    if (s & (1u << BIT_UP))    dpad |= SURF_DPAD_UP;
    if (s & (1u << BIT_DOWN))  dpad |= SURF_DPAD_DOWN;
    if (s & (1u << BIT_LEFT))  dpad |= SURF_DPAD_LEFT;
    if (s & (1u << BIT_RIGHT)) dpad |= SURF_DPAD_RIGHT;

    uint16_t btn = 0;
    if (s & (1u << BIT_A))     btn |= SURF_BTN_A;
    if (s & (1u << BIT_B))     btn |= SURF_BTN_B;
    if (s & (1u << BIT_X))     btn |= SURF_BTN_X;
    if (s & (1u << BIT_Y))     btn |= SURF_BTN_Y;
    if (s & (1u << BIT_PLUS))  btn |= SURF_BTN_START;
    if (s & (1u << BIT_MINUS)) btn |= SURF_BTN_SELECT;

    surf_pad_set_dpad_src(slot, 0, dpad);
    surf_pad_set_buttons_src(slot, 0, btn);
}

/* Let go of source 0 ONLY. surf_pad_reset() would clear the slot's
 * other source too — that is surfer's keyboard map, and a pad coming
 * unplugged is no reason to drop the keys out from under a game.
 *
 * AND ONLY IF WE WERE EVER DRIVING IT. Source 0 is SHARED with the USB
 * gamepad by design (a Qw/ST Pad at 0x21 and an XInput pad are both
 * "player 1"), so zeroing it is a claim on somebody else's state — fine
 * for a pad that really was there and has really gone, and destructive
 * for one that never existed. A slot we attached to but never read a
 * single state from is exactly that second case, and the fake-ACK note
 * on pad_configure is how it arises. Leave the fields alone: whoever
 * owns them keeps them. */
static void pad_release(int slot)
{
    if (!P[slot].drove)
        return;
    P[slot].drove = false;
    surf_pad_set_dpad_src(slot, 0, 0);
    surf_pad_set_buttons_src(slot, 0, 0);
}

/* ------------------------------------------------------------------ */

static void qwstpad_task(void *arg)
{
    (void)arg;
    i2c_master_bus_handle_t bus;
    if (shell_i2c_bus(&bus) != ESP_OK) {
        printf("qwstpad: no shell i2c bus, pad disabled\n");
        vTaskDelete(NULL);
        return;
    }

    i2c_device_config_t d = {.dev_addr_length = I2C_ADDR_BIT_LEN_7,
                             .scl_speed_hz = SHELL_I2C_HZ};
    for (int i = 0; i < QWSTPAD_MAX; i++) {
        d.device_address = ADDRS[i];
        if (i2c_master_bus_add_device(bus, &d, &P[i].dev) != ESP_OK)
            P[i].dev = NULL;
    }

    int since_scan = RESCAN_MS;   /* scan on the first pass */
    int rescan_ms  = RESCAN_MS;
    for (;;) {
        if ((since_scan += POLL_MS) >= rescan_ms) {
            since_scan = 0;
            bool found = false;
            for (int i = 0; i < QWSTPAD_MAX; i++) {
                if (P[i].present || P[i].dev == NULL)
                    continue;
                if (i2c_master_probe(bus, ADDRS[i], 20) != ESP_OK)
                    continue;
                if (pad_configure(i) != ESP_OK)
                    continue;
                P[i].present = true;
                P[i].miss = 0;
                P[i].drove = false;   /* nothing pushed into the slot yet */
                n_present++;
                found = true;
                printf("qwstpad: pad %d at 0x%02x\n", i, ADDRS[i]);
            }
            /* Silence is what gets backed off; an answer -- or a pad
             * already in -- goes straight back to the fast cadence. */
            if (found || n_present > 0) {
                rescan_ms = RESCAN_MS;
            } else if (rescan_ms < RESCAN_MAX_MS) {
                rescan_ms *= 2;
                if (rescan_ms > RESCAN_MAX_MS)
                    rescan_ms = RESCAN_MAX_MS;
            }
        }

        for (int i = 0; i < QWSTPAD_MAX; i++) {
            if (!P[i].present)
                continue;
            uint16_t s;
            if (reg_read16(P[i].dev, TCA_INPUT_PORT0, &s) == ESP_OK) {
                P[i].miss = 0;
                P[i].drove = true;    /* now the slot's digital state is ours */
                push_state(i, s);
            } else if (++P[i].miss >= MISS_MAX) {
                P[i].present = false;
                n_present--;
                pad_release(i);
                /* Hands on the hardware: scan fast again, so putting it
                 * back in -- or swapping which address it is strapped to
                 * -- is found in a second rather than in thirty. */
                rescan_ms = RESCAN_MS;
                since_scan = RESCAN_MS;
                printf("qwstpad: pad %d (0x%02x) gone\n", i, ADDRS[i]);
            }
        }
        vTaskDelay(pdMS_TO_TICKS(POLL_MS));
    }
}

void qwstpad_init(void)
{
    static bool started;
    if (started)      /* surfer_port_init runs again on every soft reset */
        return;
    started = true;
    xTaskCreate(qwstpad_task, "tulip_qwstpad", 3072, NULL, 4, NULL);
}

int qwstpad_count(void)
{
    return n_present;
}
