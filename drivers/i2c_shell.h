/* The shell I2C bus (controller 0, SDA 32 / SCL 33) — one bus, several
 * owners.
 *
 * `i2c_new_master_bus` claims the CONTROLLER, so the second caller gets
 * ESP_ERR_INVALID_STATE and no bus at all. That used not to matter when
 * amy_p4.c was the only customer; it matters now that qwstpad.c wants
 * the same two wires, and the ORDER IS NOT FIXED: the pad driver comes
 * up inside `surfer_port_init` (i.e. `surfer.init()`), while AMY starts
 * later, from tulip.py. Whichever ran first would have locked the other
 * out — the failure amy_p4.c's "controller in use?" message was already
 * warning about.
 *
 * So nobody creates the bus for themselves; everybody asks here and the
 * first ask makes it. Add your own device handles to the returned bus.
 * IDF's i2c_master takes a per-bus mutex around every transaction, so
 * separate owners on separate tasks are safe once they have it.
 *
 * Controller 1 belongs to the GT911 touch (port_p4.c) and is not ours
 * to hand out.
 */
#ifndef TULIP_I2C_SHELL_H
#define TULIP_I2C_SHELL_H

#include "driver/i2c_master.h"
#include "esp_err.h"

#define SHELL_I2C_SDA   32          /* J1-26 */
#define SHELL_I2C_SCL   33          /* J1-29 */
#define SHELL_I2C_PORT  I2C_NUM_0
#define SHELL_I2C_HZ    400000

/* The shared bus, made on first call. Returns the same handle after
 * that; on failure *out is untouched and the error is the one
 * i2c_new_master_bus gave. */
esp_err_t shell_i2c_bus(i2c_master_bus_handle_t *out);

#endif /* TULIP_I2C_SHELL_H */
