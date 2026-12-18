/* M5Stack Tab5 Keyboard -- see tab5_kbd.h.
 *
 * The part's registers and its HID mode are from tulipcc's Tab5 port
 * (boards/TAB5/keyboard_tab5.c), which took them from M5Stack's
 * M5Tab5-Keyboard-Internal-FW:
 *
 *   0x00 interrupt enable   (0x02 = HID events)
 *   0x01 interrupt status   (write 0 to clear)
 *   0x02 queued event count (write 0 to clear)
 *   0x03 LED brightness     0..100, the two indicator LEDs
 *   0x10 mode               0 raw matrix, 1 HID, 2 characters
 *   0x30 next HID event     2 bytes: modifier, usage (0 = a release)
 *   0xFE firmware version
 *
 * HID mode rather than characters because only HID reports RELEASES, and
 * a held set is what surfer's keys_held() and every game reading the
 * keyboard as a pad need. Its one weakness is that a release names no
 * key, so the most recent press is taken to be the one that came up --
 * releases usually go in reverse order, and a wrong guess clears itself
 * the moment every key is up.
 *
 * THE READER IS ITS OWN TASK, PINNED, AND MAKES ITS OWN BUS. An I2C
 * master's interrupt lands on the core that created the bus, and IDF's
 * ISR posts "done" before it has drained the RX FIFO, so a reader on the
 * other core can return with its buffer half written (i2c_shell.c has
 * the measurement). Creating the bus inside a task pinned to one core
 * keeps the two together. The decode stays with the USB task: reports
 * cross over through a small ring, and nothing else is shared. */
#include "tab5_kbd.h"
#include "board.h"

#if TULIP_BOARD_TAB5

#include <string.h>
#include "driver/gpio.h"
#include "driver/i2c_master.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

static const char *TAG = "tab5_kbd";

#define KB_PORT       I2C_NUM_1      /* the touch is on the shared bus */
#define KB_SDA        0
#define KB_SCL        1
#define KB_INT        50
#define KB_ADDR       0x6D
#define KB_HZ         400000
#define KB_CORE       0

#define REG_INT_CFG   0x00
#define REG_INT_STAT  0x01
#define REG_COUNT     0x02
#define REG_LED       0x03
#define REG_MODE      0x10
#define REG_EVENT     0x30
#define REG_VERSION   0xFE
#define INT_HID       0x02
#define MODE_HID      0x01
#define LED_LEVEL     5              /* it powers up at 20: distracting */

#define RING          16             /* reports, not keys */

static i2c_master_bus_handle_t bus;
static i2c_master_dev_handle_t dev;
static volatile bool connected;
static uint8_t held[6];
static uint8_t nheld;
static uint8_t mods;
static uint8_t ring[RING][8];
static volatile uint8_t rh, rt;
static portMUX_TYPE ring_mux = portMUX_INITIALIZER_UNLOCKED;
static uint32_t n_events, n_errors, n_drops;
#define RECENT 16
static uint8_t recent[RECENT][2];     /* for c_panel.keyboard(): what the part sent */
static uint8_t nrecent;

static esp_err_t rd(uint8_t reg, uint8_t *b, size_t n)
{
    return i2c_master_transmit_receive(dev, &reg, 1, b, n, 20);
}

static esp_err_t wr(uint8_t reg, uint8_t v)
{
    uint8_t b[2] = {reg, v};
    return i2c_master_transmit(dev, b, 2, 20);
}

static void publish(void)
{
    uint8_t r[8] = {mods, 0};
    memcpy(r + 2, held, nheld);
    portENTER_CRITICAL(&ring_mux);
    uint8_t next = (uint8_t)((rh + 1) % RING);
    if (next == rt) {
        n_drops++;
    } else {
        memcpy(ring[rh], r, 8);
        rh = next;
    }
    portEXIT_CRITICAL(&ring_mux);
}

/* NOT i2c_master_probe: on IDF 5.5 it can store through a stale op
 * pointer from its ISR (i2c_shell.c). A version read is a probe that
 * also says something. */
static bool configure(void)
{
    if (!dev) {
        i2c_device_config_t cfg = {
            .dev_addr_length = I2C_ADDR_BIT_LEN_7,
            .device_address = KB_ADDR,
            .scl_speed_hz = KB_HZ,
        };
        if (i2c_master_bus_add_device(bus, &cfg, &dev) != ESP_OK)
            return false;
    }
    uint8_t ver = 0;
    if (rd(REG_VERSION, &ver, 1) != ESP_OK)
        return false;
    if (wr(REG_MODE, MODE_HID) != ESP_OK ||
        wr(REG_COUNT, 0) != ESP_OK ||
        wr(REG_INT_STAT, 0) != ESP_OK ||
        wr(REG_INT_CFG, INT_HID) != ESP_OK ||
        wr(REG_LED, LED_LEVEL) != ESP_OK)
        return false;
    ESP_LOGI(TAG, "keyboard docked, firmware 0x%02x", ver);
    return true;
}

static bool drain(void)
{
    uint8_t st = 0, count = 0;
    if (rd(REG_INT_STAT, &st, 1) != ESP_OK)
        return false;
    if (!(st & INT_HID))
        return true;
    if (rd(REG_COUNT, &count, 1) != ESP_OK)
        return false;
    if (count > 32)
        count = 32;
    for (uint8_t i = 0; i < count; i++) {
        uint8_t e[2];
        if (rd(REG_EVENT, e, 2) != ESP_OK)
            return false;
        if (e[0] == 0xFF && e[1] == 0xFF)       /* the queue ran dry */
            break;
        n_events++;
        if (nrecent == RECENT) {
            memmove(recent[0], recent[1], (RECENT - 1) * 2);
            nrecent--;
        }
        recent[nrecent][0] = e[0];
        recent[nrecent][1] = e[1];
        nrecent++;
        mods = e[0];
        if (e[1] == 0) {
            if (nheld)
                nheld--;                         /* see the top of the file */
        } else {
            bool have = false;
            for (uint8_t j = 0; j < nheld; j++)
                have |= held[j] == e[1];
            if (!have && nheld < 6)
                held[nheld++] = e[1];
        }
        publish();
    }
    return wr(REG_INT_STAT, 0) == ESP_OK;
}

static void forget(void)
{
    nheld = 0;
    mods = 0;
    publish();                                   /* everything up */
}

static void task(void *arg)
{
    (void)arg;
    i2c_master_bus_config_t bc = {
        .i2c_port = KB_PORT,
        .sda_io_num = KB_SDA,
        .scl_io_num = KB_SCL,
        .clk_source = I2C_CLK_SRC_DEFAULT,
        .glitch_ignore_cnt = 7,
        .flags.enable_internal_pullup = true,
    };
    if (i2c_new_master_bus(&bc, &bus) != ESP_OK) {
        ESP_LOGE(TAG, "keyboard i2c bus");
        vTaskDelete(NULL);
        return;
    }
    gpio_config_t ic = {
        .pin_bit_mask = 1ULL << KB_INT,
        .mode = GPIO_MODE_INPUT,
        .pull_up_en = GPIO_PULLUP_ENABLE,
    };
    gpio_config(&ic);

    uint8_t streak = 0;
    for (;;) {
        if (!connected) {
            connected = configure();
            streak = 0;
            /* an undocked keyboard costs one failed read a second */
            vTaskDelay(pdMS_TO_TICKS(connected ? 10 : 1000));
            continue;
        }
        if (gpio_get_level(KB_INT) == 0) {
            if (drain()) {
                streak = 0;
            } else {
                n_errors++;
                if (++streak >= 3) {
                    connected = false;
                    forget();
                    ESP_LOGW(TAG, "keyboard gone");
                }
            }
        }
        vTaskDelay(pdMS_TO_TICKS(8));
    }
}

void tab5_kbd_start(void)
{
    static bool started;
    if (started)
        return;
    started = true;
    xTaskCreatePinnedToCore(task, "tab5_kbd", 3072, NULL, 5, NULL, KB_CORE);
}

bool tab5_kbd_take(uint8_t report[8])
{
    bool got = false;
    portENTER_CRITICAL(&ring_mux);
    if (rt != rh) {
        memcpy(report, ring[rt], 8);
        rt = (uint8_t)((rt + 1) % RING);
        got = true;
    }
    portEXIT_CRITICAL(&ring_mux);
    return got;
}

bool tab5_kbd_connected(void) { return connected; }

int tab5_kbd_recent(uint8_t *pairs, int max)
{
    int n = nrecent < max ? nrecent : max;
    memcpy(pairs, recent[nrecent - n], (size_t)n * 2);
    return n;
}

void tab5_kbd_stats(uint32_t *events, uint32_t *errors, uint32_t *drops)
{
    *events = n_events;
    *errors = n_errors;
    *drops = n_drops;
}

#else

void tab5_kbd_start(void) {}
bool tab5_kbd_take(uint8_t report[8]) { (void)report; return false; }
bool tab5_kbd_connected(void) { return false; }
int tab5_kbd_recent(uint8_t *pairs, int max) { (void)pairs; (void)max; return 0; }
void tab5_kbd_stats(uint32_t *e, uint32_t *r, uint32_t *d) { *e = *r = *d = 0; }

#endif
