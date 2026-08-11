/* c_sd — power for the SD card slot, and nothing else.
 *
 * WHY THIS EXISTS AT ALL. On the P4 `SOC_SDMMC_IO_POWER_EXTERNAL` is 1:
 * the SDMMC peripheral does not power the card, an external supply does,
 * and on these EV boards that supply is one of the chip's own LDO
 * channels. IDF's answer is `sd_pwr_ctrl_new_on_chip_ldo()` and a
 * `pwr_ctrl_handle` on the host config — and MicroPython's
 * machine_sdcard.c has no notion of either (grep it for pwr_ctrl:
 * nothing). So on a stock build the card simply never gets power.
 *
 * WHAT THAT LOOKS LIKE, because it is not what you would guess:
 * `machine.SDCard(...)` SUCCEEDS and hands back an object. It only sets
 * up the host and the slot — `sdcard_ensure_card_init` is called from
 * the read/write/ioctl paths, never from the constructor — so nothing
 * has yet spoken to the card. The first real transfer is FATFS's, inside
 * `vfs.mount`, and that fails with FR_NOT_READY, which the errno table
 * in vfs_fat_file.c maps to EBUSY. So the symptom is `OSError: 16` out
 * of mount, at every bus width and every clock down to 400 kHz — which
 * reads like a busy device and is actually an unpowered one. An
 * `<SDCard>` object is NOT evidence that a card is present or working.
 *
 * WHY IT IS ONLY THE RAIL, and not a whole SD driver: with the channel
 * up at 3.3 V the card powers on and MicroPython's own driver does the
 * rest, unmodified. What is given up is UHS-I, which needs the host to
 * SWITCH the rail to 1.8 V mid-init through the pwr_ctrl handle — that
 * would mean patching machine_sdcard.c, and high-speed at 3.3 V is
 * already more bandwidth than this slot has ever been asked for.
 *
 * THE CHANNEL NUMBER IS A FACT ABOUT THE BOARD. 4 is what Espressif's
 * own header names ("set to 4 if LDO_VO4 is connected to power the
 * SDMMC IO") and what their P4 board examples use, and it is what is
 * left here: 1 is the flash, 2 is the PSRAM (both in sdkconfig), and 3
 * is the MIPI DSI PHY (port_p4.c). It is an argument anyway, so a board
 * that wires it differently needs no rebuild to find out.
 */
#include "esp_err.h"
#include "esp_ldo_regulator.h"

#include "py/obj.h"
#include "py/runtime.h"

#define SD_LDO_CHAN_DEFAULT  4
#define SD_LDO_MV_DEFAULT    3300

static esp_ldo_channel_handle_t sd_ldo;

/* c_sd.power(on=True, chan=4, mv=3300) -> bool
 *
 * Idempotent both ways: powering an already-powered rail is a no-op
 * rather than a second acquisition, because the handle is the only thing
 * that can release it and there is one of it. */
static mp_obj_t c_sd_power(size_t n_args, const mp_obj_t *args) {
    bool on = (n_args < 1) || mp_obj_is_true(args[0]);
    int chan = (n_args > 1) ? mp_obj_get_int(args[1]) : SD_LDO_CHAN_DEFAULT;
    int mv = (n_args > 2) ? mp_obj_get_int(args[2]) : SD_LDO_MV_DEFAULT;

    if (!on) {
        if (sd_ldo != NULL) {
            esp_ldo_release_channel(sd_ldo);
            sd_ldo = NULL;
        }
        return mp_const_false;
    }
    if (sd_ldo != NULL) {
        return mp_const_true;             /* already up */
    }

    esp_ldo_channel_config_t cfg = {
        .chan_id = chan,
        .voltage_mv = mv,
    };
    esp_err_t err = esp_ldo_acquire_channel(&cfg, &sd_ldo);
    if (err != ESP_OK) {
        sd_ldo = NULL;
        /* Raise rather than return False: a caller about to mount a card
         * needs to know the rail is not up, and "False" reads too much
         * like "this board does not need it". */
        mp_raise_msg_varg(&mp_type_OSError,
                          MP_ERROR_TEXT("sd: LDO channel %d at %d mV failed (%d)"),
                          chan, mv, (int)err);
    }
    return mp_const_true;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_sd_power_obj, 0, 3, c_sd_power);

/* c_sd.powered() -> bool, so Python need not shadow the C state. */
static mp_obj_t c_sd_powered(void) {
    return sd_ldo != NULL ? mp_const_true : mp_const_false;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_sd_powered_obj, c_sd_powered);

static const mp_rom_map_elem_t c_sd_globals_table[] = {
    {MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_c_sd)},
    {MP_ROM_QSTR(MP_QSTR_power),    MP_ROM_PTR(&c_sd_power_obj)},
    {MP_ROM_QSTR(MP_QSTR_powered),  MP_ROM_PTR(&c_sd_powered_obj)},
};
static MP_DEFINE_CONST_DICT(c_sd_module_globals, c_sd_globals_table);

const mp_obj_module_t c_sd_module = {
    .base = {&mp_type_module},
    .globals = (mp_obj_dict_t *)&c_sd_module_globals,
};
MP_REGISTER_MODULE(MP_QSTR_c_sd, c_sd_module);
