/* The shared shell I2C bus — see i2c_shell.h for why this exists.
 *
 * TWO IDF BUGS LIVE UNDER THIS BUS, and both are in i2c_master.c's
 * completion ISR (v5.5.3), which on the P4 runs the !SOC_I2C_STOP_
 * INDEPENDENT branch of `i2c_isr_receive_handler`: it copies the RX FIFO
 * into `i2c_trans.ops[read_buf_pos].data`, for `read_len_static` bytes,
 * whenever `contains_read` is set -- and nothing about that is checked
 * against the transaction actually in flight.
 *
 * 1. i2c_master_probe() IS A STORE THROUGH GARBAGE. It points
 *    `i2c_trans.ops` at a TWO-entry array on its own stack and, unlike
 *    every device transaction, does NOT reset `read_buf_pos` or
 *    `read_len_static`. Follow any 2-byte read (the ADS1015 at 250 Hz, a
 *    pad at 60) with a probe while the read's flag is still up, and the
 *    ISR indexes ops[3] of that 2-entry array -- the probing task's stack
 *    -- and stores one byte through whatever is there. Measured,
 *    2026-09-23, run("track") on the bench P4X: Store access fault on
 *    core 1, MEPC in i2c_ll_read_rxfifo (i2c_master.c:769), `ops` in
 *    internal stack RAM (0x4ff9a050), destination 0x7534, length 1 --
 *    the ADS read's read_len_static. qwstpad.c's earlier "probe stores
 *    to address zero" crash was this bug with a different stack under it.
 *    So nothing here probes: `shell_i2c_ping` is a ZERO-LENGTH WRITE on
 *    a device handle -- the same START, address, STOP on the wire, but
 *    through a device transaction, which copies its ops into the bus's
 *    own array and resets both cursors before it starts.
 *
 * 2. THE ISR POSTS "DONE" BEFORE IT DRAINS THE FIFO. The event goes on
 *    the queue first and the bytes are copied after, so a reader on the
 *    OTHER core wakes, returns and pops its stack frame while the ISR is
 *    still about to write into it: a stale reading at best, two bytes of
 *    somebody else's stack at worst. On one core it cannot happen -- an
 *    ISR is not preempted by the task it wakes. So the bus is MADE on
 *    SHELL_I2C_CORE (the interrupt is allocated on the creating core),
 *    and every reading task is pinned there: the pads, the joystick, and
 *    amy's CV tasks. The MicroPython task (core 1) only probes and
 *    writes, apart from the PCM9211's boot-time reads on the shell rig.
 */
#include "i2c_shell.h"

#include <string.h>

#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/task.h"
#include "esp_log.h"

static i2c_master_bus_handle_t g_bus;
static i2c_master_dev_handle_t g_scratch;   /* shell_i2c_probe's handle */

/* One lock for making the bus and for the scratch handle's address.
 * Installed under a spinlock, because the first two askers are the pad and
 * joystick tasks, started back to back -- and a second
 * i2c_new_master_bus on a claimed controller fails, which would have
 * disabled whichever of them lost. */
static SemaphoreHandle_t g_lock;
static portMUX_TYPE g_lock_mux = portMUX_INITIALIZER_UNLOCKED;

static SemaphoreHandle_t lock(void)
{
    if (g_lock == NULL) {
        SemaphoreHandle_t m = xSemaphoreCreateMutex();
        portENTER_CRITICAL(&g_lock_mux);
        if (g_lock == NULL) {
            g_lock = m;
            m = NULL;
        }
        portEXIT_CRITICAL(&g_lock_mux);
        if (m != NULL)
            vSemaphoreDelete(m);     /* somebody else's got there first */
    }
    return g_lock;
}

static esp_err_t g_make_err;
static SemaphoreHandle_t g_made;
static StaticSemaphore_t g_made_buf;

static void make_bus(void)
{
    /* A NACK on this bus is an EXPECTED answer — the pad scan asks
     * absent addresses by design, and a CV chip on flying leads can
     * come and go — and every caller here checks the esp_err_t and
     * acts on it. IDF's driver additionally dumps THREE error lines
     * per failed transaction, which on a 115200-baud console is
     * ~24 ms of blocking UART charged to whatever task asked, on
     * the machine's audio-adjacent bus. The return codes are the
     * error reporting; the log is noise with a real cost. */
    esp_log_level_set("i2c.master", ESP_LOG_NONE);
    i2c_master_bus_config_t cfg = {
        .i2c_port = SHELL_I2C_PORT,
        .sda_io_num = SHELL_I2C_SDA,
        .scl_io_num = SHELL_I2C_SCL,
        .clk_source = I2C_CLK_SRC_DEFAULT,
        .glitch_ignore_cnt = 7,
        /* the shell has its own pullups on the chip bus, but the
         * flying leads are long — internal pullups in parallel only
         * help. A Qwiic pad on the same wires carries its own too. */
        .flags.enable_internal_pullup = true,
    };
    g_make_err = i2c_new_master_bus(&cfg, &g_bus);
    if (g_make_err != ESP_OK)
        g_bus = NULL;
}

static void maker_task(void *arg)
{
    (void)arg;
    make_bus();
    xSemaphoreGive(g_made);
    vTaskDelete(NULL);
}

esp_err_t shell_i2c_bus(i2c_master_bus_handle_t *out)
{
    esp_err_t err = ESP_OK;
    xSemaphoreTake(lock(), portMAX_DELAY);
    if (g_bus == NULL) {
        if (xPortGetCoreID() == SHELL_I2C_CORE) {
            make_bus();
        } else {
            /* the interrupt goes on the core that makes the bus */
            if (g_made == NULL)
                g_made = xSemaphoreCreateBinaryStatic(&g_made_buf);
            if (xTaskCreatePinnedToCore(maker_task, "i2c_shell_mk", 4096,
                                        NULL, tskIDLE_PRIORITY + 5, NULL,
                                        SHELL_I2C_CORE) == pdPASS)
                xSemaphoreTake(g_made, portMAX_DELAY);
            else
                g_make_err = ESP_ERR_NO_MEM;
        }
        err = g_make_err;
    }
    if (g_bus != NULL)
        *out = g_bus;
    xSemaphoreGive(g_lock);
    return err;
}

esp_err_t shell_i2c_ping(i2c_master_dev_handle_t dev, int timeout_ms)
{
    if (dev == NULL)
        return ESP_ERR_INVALID_ARG;
    /* one empty buffer: IDF skips it, leaving START(+address) and STOP */
    i2c_master_transmit_multi_buffer_info_t none = {
        .write_buffer = NULL, .buffer_size = 0,
    };
    return i2c_master_multi_buffer_transmit(dev, &none, 1, timeout_ms);
}

esp_err_t shell_i2c_probe(uint16_t addr, int timeout_ms)
{
    i2c_master_bus_handle_t bus;
    esp_err_t err = shell_i2c_bus(&bus);
    if (err != ESP_OK)
        return err;
    xSemaphoreTake(g_lock, portMAX_DELAY);
    if (g_scratch == NULL) {
        i2c_device_config_t d = {.dev_addr_length = I2C_ADDR_BIT_LEN_7,
                                 .device_address = addr,
                                 .scl_speed_hz = SHELL_I2C_HZ};
        err = i2c_master_bus_add_device(bus, &d, &g_scratch);
        if (err != ESP_OK)
            g_scratch = NULL;
    } else {
        err = i2c_master_device_change_address(g_scratch, addr, timeout_ms);
    }
    if (err == ESP_OK)
        err = shell_i2c_ping(g_scratch, timeout_ms);
    xSemaphoreGive(g_lock);
    return err;
}

/* ---- reads from the wrong core: run them on the right one ------------
 *
 * One worker, made on first use and pinned to SHELL_I2C_CORE, takes one
 * request at a time (the mutex) and hands the result back by semaphore.
 * Its own buffer is static and it is on the ISR's core, so by the time
 * it runs again after "done" the ISR has drained the FIFO into it -- an
 * ISR is not preempted by the task it wakes. The caller's buffer is only
 * written after that, by the caller. One context switch each way; the
 * touch poll that uses it reads ~80 bytes a frame. */

#define XFER_MAX 96                       /* a GT911's 10 contacts x 8, plus slack */

static struct {
    i2c_master_dev_handle_t dev;
    const uint8_t *tx;
    size_t txlen, rxlen;
    int timeout_ms;
    esp_err_t err;
    uint8_t rx[XFER_MAX];
} g_x;
static SemaphoreHandle_t g_x_lock, g_x_go, g_x_done;
static TaskHandle_t g_x_task;

static void xfer_task(void *arg)
{
    (void)arg;
    for (;;) {
        xSemaphoreTake(g_x_go, portMAX_DELAY);
        g_x.err = i2c_master_transmit_receive(g_x.dev, g_x.tx, g_x.txlen,
                                              g_x.rx, g_x.rxlen,
                                              g_x.timeout_ms);
        xSemaphoreGive(g_x_done);
    }
}

esp_err_t shell_i2c_read(i2c_master_dev_handle_t dev, const uint8_t *tx,
                         size_t txlen, uint8_t *rx, size_t rxlen,
                         int timeout_ms)
{
    if (dev == NULL)
        return ESP_ERR_INVALID_ARG;
    if (xPortGetCoreID() == SHELL_I2C_CORE)
        return i2c_master_transmit_receive(dev, tx, txlen, rx, rxlen,
                                           timeout_ms);
    if (rxlen > XFER_MAX)
        return ESP_ERR_INVALID_SIZE;

    xSemaphoreTake(lock(), portMAX_DELAY);
    if (g_x_task == NULL) {
        g_x_lock = xSemaphoreCreateMutex();
        g_x_go = xSemaphoreCreateBinary();
        g_x_done = xSemaphoreCreateBinary();
        if (g_x_lock && g_x_go && g_x_done)
            xTaskCreatePinnedToCore(xfer_task, "i2c_shell_rd", 3072, NULL,
                                    tskIDLE_PRIORITY + 6, &g_x_task,
                                    SHELL_I2C_CORE);
    }
    xSemaphoreGive(g_lock);
    if (g_x_task == NULL)
        return ESP_ERR_NO_MEM;

    xSemaphoreTake(g_x_lock, portMAX_DELAY);
    g_x.dev = dev;
    g_x.tx = tx;
    g_x.txlen = txlen;
    g_x.rxlen = rxlen;
    g_x.timeout_ms = timeout_ms;
    xSemaphoreGive(g_x_go);
    xSemaphoreTake(g_x_done, portMAX_DELAY);
    esp_err_t err = g_x.err;
    if (err == ESP_OK)
        memcpy(rx, g_x.rx, rxlen);
    xSemaphoreGive(g_x_lock);
    return err;
}
