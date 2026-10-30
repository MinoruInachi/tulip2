/* The shell I2C bus (controller 0; SDA/SCL from board.h) — one bus,
 * several owners.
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
 * to hand out -- on the EV boards. On the Elecrow there is one bus and
 * the touch controller is on it (BOARD_TOUCH_ON_SHELL).
 */
#ifndef TULIP_I2C_SHELL_H
#define TULIP_I2C_SHELL_H

#include "driver/i2c_master.h"
#include "esp_err.h"
#include "board.h"

/* 32/33 on the EV boards (J1-26/J1-29), 45/46 on the Elecrow, where it
 * is the ONLY bus and touch is on it too (board.h) */
#define SHELL_I2C_SDA   BOARD_I2C_SDA
#define SHELL_I2C_SCL   BOARD_I2C_SCL
#define SHELL_I2C_PORT  I2C_NUM_0
#define SHELL_I2C_HZ    400000

/* The core the bus's interrupt lives on, and the core every task that
 * READS from the bus is pinned to. See i2c_shell.c: IDF's ISR posts
 * "done" before it drains the RX FIFO, so a reader on the other core
 * can return while the ISR is still writing into its buffer. */
#define SHELL_I2C_CORE  0

/* The shared bus, made on first call. Returns the same handle after
 * that; on failure *out is untouched and the error is the one
 * i2c_new_master_bus gave. */
esp_err_t shell_i2c_bus(i2c_master_bus_handle_t *out);

/* NEVER call i2c_master_probe() on this bus -- use these. IDF's probe
 * installs a stack op list and leaves the last read's cursor in place,
 * and the completion ISR then stores through garbage (i2c_shell.c).
 *
 * ping: does anything ACK at this device handle's address? (Any bus --
 *       the touch bus on controller 1 uses it too.)
 * probe: the same for a bare address (a scan), through a scratch handle.
 * ESP_OK means an ACK; anything else means no. */
esp_err_t shell_i2c_ping(i2c_master_dev_handle_t dev, int timeout_ms);
esp_err_t shell_i2c_probe(uint16_t addr, int timeout_ms);

/* A READ from a task that is not on SHELL_I2C_CORE. The transaction is
 * run by a worker pinned there and the bytes copied back after it has
 * returned, so the post-before-drain race above cannot reach the
 * caller's buffer. On the core already it is a plain
 * i2c_master_transmit_receive. The Elecrow's touch is the caller: its
 * reads come from the MicroPython task, and its bus is this one. */
esp_err_t shell_i2c_read(i2c_master_dev_handle_t dev, const uint8_t *tx,
                         size_t txlen, uint8_t *rx, size_t rxlen,
                         int timeout_ms);

#endif /* TULIP_I2C_SHELL_H */
