/* The Tab5's camera: an SC2356 (sold as the SC202CS) on one MIPI CSI
 * lane, through the P4's CSI receiver and ISP into an RGB565 frame.
 *
 * The sensor sends RAW8 Bayer (BGGR) at 1280x720, 30 fps, 576 Mbps on
 * one lane -- esp_cam_sensor's MIPI_1lane_24Minput_RAW8_1280x720_30fps
 * mode, whose register list is drivers/sc202cs_720p.h. The ISP
 * demosaics it to RGB565 on the way to memory, so the frame buffer is
 * pixels a surfer Image can take as they are.
 *
 * TWO BUFFERS, CAPTURED CONTINUOUSLY. The CSI driver asks for a buffer
 * at every frame start (on_get_new_trans) and is handed whichever one
 * is NOT the newest finished frame -- or, while tab5_cam_grab is copying
 * one out, whichever one it is not copying. So the newest whole frame
 * is always kept, a copy never tears, and the sensor never waits.
 *
 * EXPOSURE AND WHITE BALANCE ARE A LOOP OF OUR OWN (cam3a below), on
 * the frame the ISP has already finished: a sensor that sends RAW has no
 * auto anything, and at its register list's exposure a room is black.
 * The ISP's gamma curve makes the output look like a photograph rather
 * than a linear light meter. The power, the 24 MHz clock and register
 * access are tab5.c's. */

#include "board.h"
#include "tab5.h"

#if TULIP_BOARD_TAB5

#include <string.h>
#include <stdio.h>
#include <stdarg.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_check.h"
#include "esp_log.h"
#include "esp_heap_caps.h"
#include "esp_cache.h"
#include "esp_timer.h"
#include "esp_cam_ctlr.h"
#include "esp_cam_ctlr_csi.h"
#include "driver/isp.h"
#include "driver/jpeg_encode.h"
#include <math.h>
#include "sc202cs_720p.h"

#define TAG "tab5_cam"

#define CAM_W        1280
#define CAM_H        720
#define CAM_LANE_MBPS 576

static struct {
    esp_cam_ctlr_handle_t ctlr;
    isp_proc_handle_t isp;
    uint16_t *buf[2];
    size_t len;
    volatile uint32_t frames;     /* frames finished since start */
    volatile int ready;           /* the buffer holding the newest frame, or -1 */
    volatile int reading;         /* the buffer grab is copying, or -1 */
    volatile uint32_t ready_frame; /* the frame number `ready` holds */
    uint32_t copied;              /* the last frame grab handed out */
    bool running;
    const char *step;             /* where the last start failed, or NULL */
} C;

/* ESP_GOTO_ON_ERROR, remembering WHICH step failed: the log goes to a
 * UART nobody reads in tulip mode, so tab5_cam_why() is how Python
 * finds out. */
#define STEP(x, name) do { ret = (x); if (ret != ESP_OK) { C.step = (name); \
                           goto fail; } } while (0)

/* WHAT IDF SAID while it was starting, since its log does not reach the
 * serial port in tulip mode: esp_log is pointed here for the length of
 * tab5_cam_start and handed back after. The last 480 bytes are kept. */
static char cam_log[480];
static size_t cam_log_n;

static int cam_vprintf(const char *fmt, va_list ap)
{
    char line[160];
    int n = vsnprintf(line, sizeof line, fmt, ap);
    if (n <= 0)
        return n;
    size_t k = (size_t)n < sizeof line ? (size_t)n : sizeof line - 1;
    if (cam_log_n + k >= sizeof cam_log) {           /* keep the tail */
        size_t drop = cam_log_n + k - (sizeof cam_log - 1);
        if (drop > cam_log_n)
            drop = cam_log_n;
        memmove(cam_log, cam_log + drop, cam_log_n - drop);
        cam_log_n -= drop;
    }
    memcpy(cam_log + cam_log_n, line, k);
    cam_log_n += k;
    cam_log[cam_log_n] = 0;
    return n;
}

const char *tab5_cam_why(void) { return C.step; }
const char *tab5_cam_log(void) { return cam_log; }

static portMUX_TYPE cam_lock = portMUX_INITIALIZER_UNLOCKED;

static bool IRAM_ATTR on_new(esp_cam_ctlr_handle_t h, esp_cam_ctlr_trans_t *t,
                             void *u)
{
    (void)h; (void)u;
    portENTER_CRITICAL_ISR(&cam_lock);
    int keep = C.reading >= 0 ? C.reading : C.ready;
    int i = keep == 0 ? 1 : 0;
    portEXIT_CRITICAL_ISR(&cam_lock);
    t->buffer = C.buf[i];
    t->buflen = C.len;
    return false;
}

static bool IRAM_ATTR on_done(esp_cam_ctlr_handle_t h, esp_cam_ctlr_trans_t *t,
                              void *u)
{
    (void)h; (void)u;
    portENTER_CRITICAL_ISR(&cam_lock);
    C.frames++;
    if (t->buffer == C.buf[0] || t->buffer == C.buf[1]) {
        C.ready = t->buffer == C.buf[0] ? 0 : 1;
        C.ready_frame = C.frames;
    }
    portEXIT_CRITICAL_ISR(&cam_lock);
    return false;
}

static esp_err_t sensor_init(void)
{
    ESP_RETURN_ON_ERROR(tab5_cam_power(true), TAG, "power");
    const sc202cs_reginfo_t *r = sc202cs_mipi_1lane_24Minput_1280x720_raw8_30fps;
    for (; r->reg != SC202CS_REG_END; r++) {
        if (r->reg == SC202CS_REG_DELAY) {
            vTaskDelay(pdMS_TO_TICKS(r->val));
            continue;
        }
        ESP_RETURN_ON_ERROR(tab5_cam_write(r->reg, r->val), TAG,
                            "reg 0x%04x", r->reg);
        if (r->reg == 0x0103)                 /* soft reset: the driver's 5 ms */
            vTaskDelay(pdMS_TO_TICKS(5));
    }
    return ESP_OK;
}

/* ---- auto exposure and white balance --------------------------------
 *
 * Every A_PERIOD_MS a task samples 64x36 points of the newest frame --
 * the ISP's OUTPUT, after the white-balance matrix and the gamma curve,
 * so what it steers is what a picture looks like -- and moves two
 * things a step towards the target:
 *
 * - EXPOSURE x GAIN towards a mean luma of A_TARGET. Exposure first, up
 *   to a whole frame (VTS 1250 - 6 lines; more would stretch the frame
 *   and drop the 30 fps), and gain only past that, because gain is
 *   noise. Gain is the sensor's: analog 1/2/4/8/16x first, then digital
 *   1..~4x (esp_cam_sensor's ANA_GAIN_PRIORITY table, as arithmetic).
 * - R and B gains towards a grey world: the mean of the pixels that are
 *   neither near black nor near clipping should have R = G = B. Applied
 *   as the diagonal of the ISP's colour matrix.
 *
 * Both steps are damped (a fractional power of the error) so a scene
 * change settles in a second or so rather than hunting, and both have a
 * dead band so a still scene stops writing registers. The sensor takes
 * a new exposure a frame or two after it is written, which A_PERIOD_MS
 * (three frames) waits out. */
#define A_PERIOD_MS   100
#define A_TARGET      118          /* mean luma, 0..255, after gamma */
#define A_LINES_MAX   1244         /* VTS - 6 */
#define A_GAIN_MAX    (63 * 128)   /* gain in 1/128 */
#define A_BLACK       16           /* the sensor's pedestal in RAW8: measured,
                                    * the darkest 1% of a room read 74/255
                                    * after gamma, which is ~17 linear */
#define A_GX          64           /* sample grid */
#define A_GY          36

static struct {
    TaskHandle_t task;
    volatile bool quit;
    volatile bool on;              /* tab5_cam_auto */
    uint32_t lines, gain;          /* what the sensor holds; gain in 1/128 */
    float rg, bg;                  /* the matrix's R and B gains */
    uint8_t y;                     /* the last mean luma measured */
} A = { .on = true };

static esp_err_t set_gamma(void);

static esp_err_t set_exposure(uint32_t lines, uint32_t gain)
{
    /* analog: the largest power of two the gain covers, up to 16x */
    uint32_t a = 1, areg = 0x00;
    while (a < 16 && gain >= a * 2 * 128) {
        a *= 2;
        areg = (areg << 1) | 1;          /* 0x00 0x01 0x03 0x07 0x0f */
    }
    uint32_t rem = gain / a;             /* 128..~512, digital in 1/128 */
    uint32_t dcoarse = rem >= 256 ? 1 : 0;
    uint32_t fine = rem >> dcoarse;
    if (fine < 0x80) fine = 0x80;
    if (fine > 0xfc) fine = 0xfc;
    esp_err_t e = tab5_cam_write(0x3812, 0x00);          /* group hold */
    e |= tab5_cam_write(0x3e00, (lines >> 12) & 0x0f);
    e |= tab5_cam_write(0x3e01, (lines >> 4) & 0xff);
    e |= tab5_cam_write(0x3e02, (lines & 0x0f) << 4);
    e |= tab5_cam_write(0x3e09, areg);
    e |= tab5_cam_write(0x3e06, dcoarse);
    e |= tab5_cam_write(0x3e07, fine);
    e |= tab5_cam_write(0x3812, 0x30);                   /* ...release */
    if (e == ESP_OK) {
        A.lines = lines;
        A.gain = gain;
    }
    return e;
}

static esp_err_t set_wb(float rg, float bg)
{
    esp_isp_ccm_config_t m = {
        .matrix = {{rg, 0, 0}, {0, 1.0f, 0}, {0, 0, bg}},
        .saturation = true,
    };
    esp_err_t e = esp_isp_ccm_configure(C.isp, &m);
    if (e == ESP_OK) {
        A.rg = rg;
        A.bg = bg;
        e = set_gamma();          /* the pedestal moved with the gains */
    }
    return e;
}

/* BLACK LEVEL. The sensor holds black at a pedestal so noise below it is
 * not clipped, and unless something takes it back off, every black is
 * A_BLACK -- which the gamma curve then lifts to a grey: a picture
 * through haze. The ISP's own black-level block would be the place, and
 * IDF refuses it on a P4 older than v3.0 (the Tab5's is v1.3). So it
 * comes off in the GAMMA curve instead: gamma runs after the colour
 * matrix and takes a curve per component, so each one subtracts the
 * pedestal as that component's white-balance gain has scaled it, then
 * stretches the rest to full scale and applies 1/2.2. Rebuilt whenever
 * the gains move. */
static uint32_t black = A_BLACK;
static float g_off;                  /* the curve being built's pedestal */

static uint32_t gamma_curve(uint32_t x)
{
    if (x >= 256)
        return 256;
    float v = ((float)x - g_off) / (256.0f - g_off);
    if (v <= 0.0f)
        return 0;
    uint32_t y = (uint32_t)(255.0f * powf(v, 1.0f / 2.2f) + 0.5f);
    return y > 255 ? 255 : y;
}

static esp_err_t set_gamma(void)
{
    const float gain[3] = {A.rg, 1.0f, A.bg};
    esp_err_t e = ESP_OK;
    for (int c = 0; e == ESP_OK && c < 3; c++) {
        g_off = (float)black * gain[c];
        if (g_off > 128.0f)
            g_off = 128.0f;
        isp_gamma_curve_points_t pts;
        e = esp_isp_gamma_fill_curve_points(gamma_curve, &pts);
        if (e == ESP_OK)
            e = esp_isp_gamma_configure(C.isp, (color_component_t)(COLOR_COMPONENT_R + c), &pts);
    }
    return e;
}

static esp_err_t set_black(uint32_t level)
{
    black = level;
    return set_gamma();
}

static void measure(uint32_t *luma, uint32_t rgb[3], uint32_t *n_grey)
{
    uint64_t ysum = 0;
    uint32_t rs = 0, gs = 0, bs = 0, n = 0;
    for (int j = 0; j < A_GY; j++) {
        const uint16_t *row = C.buf[C.ready < 0 ? 0 : C.ready]
                              + (size_t)((j * CAM_H + CAM_H / 2) / A_GY) * CAM_W;
        /* the ISP wrote memory behind the cache: drop this row's lines */
        esp_cache_msync((void *)row, CAM_W * 2, ESP_CACHE_MSYNC_FLAG_DIR_M2C);
        for (int i = 0; i < A_GX; i++) {
            uint16_t p = row[(i * CAM_W + CAM_W / 2) / A_GX];
            uint32_t r = ((p >> 11) & 31) * 255 / 31;
            uint32_t g = ((p >> 5) & 63) * 255 / 63;
            uint32_t b = (p & 31) * 255 / 31;
            uint32_t y = (r * 77 + g * 150 + b * 29) >> 8;
            ysum += y;
            uint32_t mx = r > g ? (r > b ? r : b) : (g > b ? g : b);
            if (y > 24 && mx < 235) {      /* neither near black nor clipped */
                rs += r; gs += g; bs += b; n++;
            }
        }
    }
    *luma = (uint32_t)(ysum / (A_GX * A_GY));
    rgb[0] = rs; rgb[1] = gs; rgb[2] = bs;
    *n_grey = n;
}

static void cam3a(void *arg)
{
    (void)arg;
    uint32_t seen = C.frames;
    while (!A.quit) {
        vTaskDelay(pdMS_TO_TICKS(A_PERIOD_MS));
        if (!A.on || !C.running || C.frames == seen)
            continue;
        seen = C.frames;
        uint32_t luma, rgb[3], n;
        measure(&luma, rgb, &n);
        A.y = (uint8_t)luma;

        /* exposure: damped, with a dead band of +-8% */
        float err = (float)A_TARGET / (float)(luma ? luma : 1);
        if (err < 0.92f || err > 1.08f) {
            float step = powf(err, 0.6f);
            if (step > 2.0f) step = 2.0f;
            if (step < 0.5f) step = 0.5f;
            float e = (float)A.lines * (float)A.gain / 128.0f * step;
            uint32_t lines = e > A_LINES_MAX ? A_LINES_MAX : (uint32_t)(e + 0.5f);
            if (lines < 1)
                lines = 1;
            float g = e / (float)lines * 128.0f;
            uint32_t gain = g < 128 ? 128 : g > A_GAIN_MAX ? A_GAIN_MAX
                                              : (uint32_t)(g + 0.5f);
            if (lines != A.lines || gain != A.gain)
                set_exposure(lines, gain);
        }

        /* white balance: grey world over the usable pixels, damped */
        if (n > (A_GX * A_GY) / 20 && rgb[0] && rgb[2]) {
            float rg = A.rg * powf((float)rgb[1] / (float)rgb[0], 0.5f);
            float bg = A.bg * powf((float)rgb[1] / (float)rgb[2], 0.5f);
            rg = rg < 0.5f ? 0.5f : rg > 3.9f ? 3.9f : rg;
            bg = bg < 0.5f ? 0.5f : bg > 3.9f ? 3.9f : bg;
            if (fabsf(rg - A.rg) > 0.01f * A.rg || fabsf(bg - A.bg) > 0.01f * A.bg)
                set_wb(rg, bg);
        }
    }
    A.task = NULL;
    vTaskDelete(NULL);
}

static esp_err_t a_start(void)
{
    /* where the loop begins: where it last settled, so a camera stopped
     * and started again (an app backgrounded, a photo encoded) comes back
     * looking as it did instead of dark for a second; the first time, the
     * register list's own exposure (0x3dc lines) at unity gain and a
     * neutral matrix */
    uint32_t lines = A.lines ? A.lines : 0x3dc;
    uint32_t gain = A.gain ? A.gain : 128;
    float rg = A.rg > 0 ? A.rg : 1.0f, bg = A.bg > 0 ? A.bg : 1.0f;
    esp_err_t e = set_exposure(lines, gain);
    if (e != ESP_OK)
        return e;
    A.rg = rg;
    A.bg = bg;
    e = set_gamma();
    if (e == ESP_OK)
        e = esp_isp_gamma_enable(C.isp);
    if (e == ESP_OK)
        e = set_wb(rg, bg);
    if (e == ESP_OK)
        e = esp_isp_ccm_enable(C.isp);
    if (e != ESP_OK)
        return e;
    A.quit = false;
    if (A.task == NULL &&
        xTaskCreatePinnedToCore(cam3a, "cam3a", 3072, NULL, 2, &A.task, 0) != pdPASS)
        return ESP_ERR_NO_MEM;
    return ESP_OK;
}

static void a_stop(void)
{
    A.quit = true;
    for (int i = 0; A.task != NULL && i < 50; i++)
        vTaskDelay(pdMS_TO_TICKS(10));
}

void tab5_cam_auto(bool on) { A.on = on; }

esp_err_t tab5_cam_black(int level)
{
    if (!C.running)
        return ESP_ERR_INVALID_STATE;
    return set_black(level < 0 ? 0 : level > 255 ? 255 : (uint32_t)level);
}

void tab5_cam_state(int *lines, int *gain, int *rg, int *bg, int *luma, bool *on)
{
    *lines = (int)A.lines;
    *gain = (int)A.gain;
    *rg = (int)(A.rg * 1000.0f + 0.5f);
    *bg = (int)(A.bg * 1000.0f + 0.5f);
    *luma = A.y;
    *on = A.on;
}

void tab5_cam_stop(void)
{
    a_stop();
    if (C.running) {
        tab5_cam_write(SC202CS_REG_SLEEP_MODE, 0x00);
        esp_cam_ctlr_stop(C.ctlr);
        C.running = false;
    }
    if (C.ctlr) {
        esp_cam_ctlr_disable(C.ctlr);
        esp_cam_ctlr_del(C.ctlr);
        C.ctlr = NULL;
    }
    if (C.isp) {
        esp_isp_disable(C.isp);
        esp_isp_del_processor(C.isp);
        C.isp = NULL;
    }
    for (int i = 0; i < 2; i++) {
        heap_caps_free(C.buf[i]);
        C.buf[i] = NULL;
    }
    tab5_cam_power(false);
}

/* THE JPEG ENGINE IS MADE ONCE, AT THE FIRST START, AND KEPT. It wants
 * under a kilobyte of INTERNAL RAM, which a machine that has been running
 * a while may not have -- usb_gadget.c's UVC camera learned that on the
 * Elecrow -- so it is made where the camera comes up rather than on the
 * first photo, and never given back. */
static jpeg_encoder_handle_t jpeg_enc;

static esp_err_t jpeg_up(void)
{
    if (jpeg_enc)
        return ESP_OK;
    jpeg_encode_engine_cfg_t eng = {.intr_priority = 0, .timeout_ms = 500};
    esp_err_t e = jpeg_new_encoder_engine(&eng, &jpeg_enc);
    if (e != ESP_OK)
        jpeg_enc = NULL;
    return e;
}

/* how long the last read's copy took, and how many reads there have
 * been: tab5_cam_stats() */
static struct { uint32_t us, reads; } G;

void tab5_cam_stats(uint32_t *us, uint32_t *reads)
{
    *us = G.us;
    *reads = G.reads;
}

static esp_err_t cam_start(void)
{
    if (C.running)
        return ESP_OK;
    esp_err_t ret = ESP_OK;
    C.step = NULL;
    STEP(jpeg_up(), "jpeg encoder");
    C.len = CAM_W * CAM_H * 2;
    for (int i = 0; i < 2; i++)
        C.buf[i] = heap_caps_aligned_calloc(64, 1, C.len,
                                            MALLOC_CAP_SPIRAM | MALLOC_CAP_DMA);
    STEP(C.buf[0] && C.buf[1] ? ESP_OK : ESP_ERR_NO_MEM, "frame buffers");
    C.ready = C.reading = -1;
    C.ready_frame = C.copied = 0;

    STEP(sensor_init(), "sensor");

    esp_cam_ctlr_csi_config_t csi = {
        .ctlr_id = 0,
        .h_res = CAM_W,
        .v_res = CAM_H,
        .lane_bit_rate_mbps = CAM_LANE_MBPS,
        .input_data_color_type = CAM_CTLR_COLOR_RAW8,
        .output_data_color_type = CAM_CTLR_COLOR_RGB565,
        .data_lane_num = 1,
        .byte_swap_en = false,
        .queue_items = 1,
    };
    STEP(esp_cam_new_csi_ctlr(&csi, &C.ctlr), "csi");
    esp_cam_ctlr_evt_cbs_t cbs = {
        .on_get_new_trans = on_new,
        .on_trans_finished = on_done,
    };
    STEP(esp_cam_ctlr_register_event_callbacks(C.ctlr, &cbs, NULL), "csi cbs");
    STEP(esp_cam_ctlr_enable(C.ctlr), "csi enable");

    esp_isp_processor_cfg_t isp = {
        .clk_hz = 80 * 1000 * 1000,
        .input_data_source = ISP_INPUT_DATA_SOURCE_CSI,
        .input_data_color_type = ISP_COLOR_RAW8,
        .output_data_color_type = ISP_COLOR_RGB565,
        .has_line_start_packet = false,
        .has_line_end_packet = false,
        .h_res = CAM_W,
        .v_res = CAM_H,
        .bayer_order = COLOR_RAW_ELEMENT_ORDER_BGGR,
    };
    STEP(esp_isp_new_processor(&isp, &C.isp), "isp");
    STEP(esp_isp_enable(C.isp), "isp enable");

    C.frames = 0;
    STEP(esp_cam_ctlr_start(C.ctlr), "csi start");
    C.running = true;
    STEP(tab5_cam_write(SC202CS_REG_SLEEP_MODE, 0x01), "stream on");
    STEP(a_start(), "auto exposure");
    return ESP_OK;
fail:
    tab5_cam_stop();
    return ret;
}

esp_err_t tab5_cam_start(void)
{
    if (C.running)
        return ESP_OK;
    cam_log_n = 0;
    cam_log[0] = 0;
    vprintf_like_t old = esp_log_set_vprintf(cam_vprintf);
    esp_log_level_t lvl = esp_log_level_get("*");
    esp_log_level_set("*", ESP_LOG_DEBUG);
    esp_err_t ret = cam_start();
    esp_log_level_set("*", lvl);
    esp_log_set_vprintf(old);
    return ret;
}

/* Copy the newest frame into dst (RGB565, w x h, stride in bytes), the
 * whole frame scaled to fill it: a straight copy at 1280x720, nearest
 * pixel at any other size (up to 2048 wide). A frame already handed out
 * is not handed out again: with timeout_ms 0 that answers
 * ESP_ERR_NOT_FOUND at once, which is what an app's frame() wants;
 * otherwise it waits up to timeout_ms for a new one (ESP_ERR_TIMEOUT).
 *
 * THE COST IS READING PSRAM, AND IT IS PAID PER SOURCE ROW. Measured on
 * the Tab5 (2026-12-24) with the camera and the panel both running:
 * 640x360 takes 36 ms, 320x180 13 ms -- a cold 2560-byte row for every
 * row kept, ~35 MB/s against the panel's scan-out and the ISP's writes.
 * The PPA's SRM was tried for the scale and is WORSE: 44-49 ms whatever
 * the output size, because it reads the whole 1.8 MB source in small
 * blocks. So the CPU scales, reading only the rows it keeps, and a
 * preview should be small and let the sprite enlarge it. A per-pixel
 * loop, but in a driver, on a call the app makes, never in surfer's
 * frame path -- c_nes's blit is the same shape. */
esp_err_t tab5_cam_grab(uint16_t *dst, int w, int h, int stride,
                        int timeout_ms, uint32_t *frames)
{
    ESP_RETURN_ON_ERROR(tab5_cam_start(), TAG, "start");
    TickType_t until = xTaskGetTickCount() + pdMS_TO_TICKS(timeout_ms);
    while (C.ready < 0 || C.ready_frame == C.copied) {
        if (timeout_ms <= 0)
            return ESP_ERR_NOT_FOUND;
        if ((int32_t)(xTaskGetTickCount() - until) >= 0)
            return ESP_ERR_TIMEOUT;
        vTaskDelay(1);
    }
    portENTER_CRITICAL(&cam_lock);
    int r = C.ready;
    uint32_t f = C.ready_frame;
    C.reading = r;                 /* on_new leaves this one alone */
    portEXIT_CRITICAL(&cam_lock);
    const uint16_t *buf = C.buf[r];
    int64_t t0 = esp_timer_get_time();

    if (w == CAM_W && h == CAM_H) {
        /* the ISP wrote memory behind the cache */
        esp_cache_msync((void *)buf, C.len, ESP_CACHE_MSYNC_FLAG_DIR_M2C);
        for (int y = 0; y < h; y++)
            memcpy((uint8_t *)dst + (size_t)y * stride,
                   buf + (size_t)y * CAM_W, CAM_W * 2);
    } else {
        static uint16_t xs[2048];
        if (w > 2048)
            w = 2048;
        for (int x = 0; x < w; x++)
            xs[x] = (uint16_t)((x * CAM_W + CAM_W / 2) / w);
        for (int y = 0; y < h; y++) {
            const uint16_t *src = buf + (size_t)((y * CAM_H + CAM_H / 2) / h) * CAM_W;
            esp_cache_msync((void *)src, CAM_W * 2, ESP_CACHE_MSYNC_FLAG_DIR_M2C);
            uint16_t *d = (uint16_t *)((uint8_t *)dst + (size_t)y * stride);
            for (int x = 0; x < w; x++)
                d[x] = src[xs[x]];
        }
    }
    G.us = (uint32_t)(esp_timer_get_time() - t0);
    G.reads++;
    C.reading = -1;
    C.copied = f;
    if (frames)
        *frames = f;
    return ESP_OK;
}

void tab5_cam_size(int *w, int *h) { *w = CAM_W; *h = CAM_H; }

/* The next frame at full size, as a JPEG, by the P4's hardware encoder:
 * a photo. Encoded straight out of the capture buffer -- it is already
 * width x height of contiguous RGB565, which is what the encoder takes,
 * and grab's `reading` keeps the sensor off it meanwhile -- into an
 * output buffer allocated for the call. *out is the caller's to free()
 * (heap_caps_free); 1280x720 at quality 90 is a few hundred KB and tens
 * of milliseconds, where a PNG of the same frame wanted ~6 MB of working
 * memory and a second or more. */
esp_err_t tab5_cam_jpeg(int quality, uint8_t **out, size_t *len)
{
    *out = NULL;
    *len = 0;
    ESP_RETURN_ON_ERROR(tab5_cam_start(), TAG, "start");
    ESP_RETURN_ON_ERROR(jpeg_up(), TAG, "jpeg engine");
    TickType_t until = xTaskGetTickCount() + pdMS_TO_TICKS(1000);
    uint32_t seen = C.ready_frame;
    while (C.ready < 0 || C.ready_frame == seen) {
        if ((int32_t)(xTaskGetTickCount() - until) >= 0)
            return ESP_ERR_TIMEOUT;
        vTaskDelay(1);
    }
    jpeg_encode_memory_alloc_cfg_t mem = {.buffer_direction = JPEG_ENC_ALLOC_OUTPUT_BUFFER};
    size_t cap = 0;
    uint8_t *buf = jpeg_alloc_encoder_mem(CAM_W * CAM_H, &mem, &cap);
    if (!buf)
        return ESP_ERR_NO_MEM;
    portENTER_CRITICAL(&cam_lock);
    int r = C.ready;
    C.reading = r;
    portEXIT_CRITICAL(&cam_lock);
    if (quality < 1)
        quality = 1;
    if (quality > 100)
        quality = 100;
    jpeg_encode_cfg_t cfg = {
        .src_type = JPEG_ENCODE_IN_FORMAT_RGB565,
        .sub_sample = JPEG_DOWN_SAMPLING_YUV422,
        .image_quality = (uint32_t)quality,
        .width = CAM_W,
        .height = CAM_H,
    };
    uint32_t n = 0;
    esp_err_t e = jpeg_encoder_process(jpeg_enc, &cfg, (const uint8_t *)C.buf[r],
                                       (uint32_t)C.len, buf, (uint32_t)cap, &n);
    C.reading = -1;
    if (e != ESP_OK || n == 0) {
        heap_caps_free(buf);
        return e != ESP_OK ? e : ESP_FAIL;
    }
    *out = buf;
    *len = n;
    return ESP_OK;
}

#else  /* not a Tab5 */

esp_err_t tab5_cam_start(void) { return ESP_ERR_NOT_SUPPORTED; }
void tab5_cam_auto(bool on) { (void)on; }
esp_err_t tab5_cam_black(int level) { (void)level; return ESP_ERR_NOT_SUPPORTED; }
void tab5_cam_state(int *lines, int *gain, int *rg, int *bg, int *luma, bool *on)
{
    *lines = *gain = *rg = *bg = *luma = 0;
    *on = false;
}
void tab5_cam_stop(void) {}
esp_err_t tab5_cam_grab(uint16_t *dst, int w, int h, int stride,
                        int timeout_ms, uint32_t *frames)
{
    (void)dst; (void)w; (void)h; (void)stride; (void)timeout_ms;
    (void)frames;
    return ESP_ERR_NOT_SUPPORTED;
}
void tab5_cam_size(int *w, int *h) { *w = *h = 0; }
void tab5_cam_stats(uint32_t *us, uint32_t *reads)
{
    *us = *reads = 0;
}
esp_err_t tab5_cam_jpeg(int quality, uint8_t **out, size_t *len)
{
    (void)quality;
    *out = NULL;
    *len = 0;
    return ESP_ERR_NOT_SUPPORTED;
}
const char *tab5_cam_why(void) { return NULL; }
const char *tab5_cam_log(void) { return ""; }

#endif
