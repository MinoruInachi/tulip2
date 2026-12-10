/* Two things the Bluetooth host needs on a P4, whose radio is the C6.
 *
 * 1. THE C6'S BLUETOOTH IS OFF UNTIL THE HOST ASKS, since ESP-Hosted
 *    2.5.2 (so its MAC can be set first). Nothing in NimBLE or
 *    MicroPython asks: the host stack came up, its first HCI command
 *    was never answered and BLE().active(True) timed out. The C6 on the
 *    EV boards runs older firmware, which has it on, so it worked there
 *    and not on the Elecrow. The version is asked first, since the old
 *    firmware does not know the request and would sit out its timeout.
 *
 * 2. ...AND THE SECOND BLE().active(True) HUNG THE CHIP. IDF 5.5's
 *    esp_nimble_deinit() only lets go of the default event queue when
 *    the controller is on this chip (CONFIG_BT_CONTROLLER_ENABLED), and
 *    then frees the pool it came from. The next init keeps the stale
 *    pointer, posts to whatever is there now, and spins on a lock that
 *    is not one until the interrupt watchdog fires. Switching Bluetooth
 *    off and on was enough; so was (1), since bt.py retries. Released
 *    here, after the deinit, the way IDF does it when it remembers to.
 *
 * Both are --wrap'ed in micropython.cmake: nothing in IDF or
 * MicroPython changes. Measured on the Elecrow prototype, 2026-12-10.
 */
#include <stdbool.h>

#include "esp_err.h"
#include "esp_hosted.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"

esp_err_t __real_nimble_port_init(void);
esp_err_t __real_nimble_port_deinit(void);

/* struct ble_npl_eventq * -- whose one member is a pointer to a block
 * whose one member is the FreeRTOS queue (npl_freertos.h) */
void *nimble_port_get_dflt_eventq(void);

static void c6_bluetooth_on(void)
{
    static bool on;             /* the C6 is reset with the P4, never alone */
    if (on || esp_hosted_connect_to_slave() != ESP_OK)
        return;
    esp_hosted_coprocessor_fwver_t v = {0};
    if (esp_hosted_get_coprocessor_fwversion(&v) != ESP_OK)
        return;
    uint32_t ver = ESP_HOSTED_VERSION_VAL(v.major1, v.minor1, v.patch1);
    if (ver >= ESP_HOSTED_VERSION_VAL(2, 5, 2)) {
        if (esp_hosted_bt_controller_init() != ESP_OK
                || esp_hosted_bt_controller_enable() != ESP_OK)
            return;
    }
    on = true;
}

esp_err_t __wrap_nimble_port_init(void)
{
    c6_bluetooth_on();
    return __real_nimble_port_init();
}

esp_err_t __wrap_nimble_port_deinit(void)
{
    void **evq = nimble_port_get_dflt_eventq();
    QueueHandle_t q = *evq ? *(QueueHandle_t *)*evq : NULL;
    esp_err_t r = __real_nimble_port_deinit();
    if (r == ESP_OK && *evq) {
        *evq = NULL;
        if (q)
            vQueueDelete(q);
    }
    return r;
}
