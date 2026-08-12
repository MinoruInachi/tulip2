/* The shared shell I2C bus — see i2c_shell.h for why this exists. */
#include "i2c_shell.h"

#include "esp_log.h"

static i2c_master_bus_handle_t g_bus;

esp_err_t shell_i2c_bus(i2c_master_bus_handle_t *out)
{
    if (g_bus == NULL) {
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
        esp_err_t err = i2c_new_master_bus(&cfg, &g_bus);
        if (err != ESP_OK) {
            g_bus = NULL;
            return err;
        }
    }
    *out = g_bus;
    return ESP_OK;
}
