/* The Devices menu in the mac menu bar — see drivers/mac_menu.m for the
 * design. This header is the seam between the Objective-C that owns the
 * NSMenu and the plain C that binds it into MicroPython
 * (drivers/mac_menu.c), which have to be different translation units:
 * the QSTR scan only walks .c, and the AppKit side reaches the link as a
 * pre-built archive it never sees.
 */
#ifndef TULIP_MAC_MENU_H
#define TULIP_MAC_MENU_H

#include <stdbool.h>
#include <stdint.h>

/* Which list a menu item belongs to. Mirrored in python/audiodev.py,
 * which is the only reader — four small integers against a whole
 * enumeration binding, for a fact that never changes. */
#define TULIP_MENU_AUDIO_OUT 0
#define TULIP_MENU_AUDIO_IN  1
#define TULIP_MENU_MIDI_IN   2
#define TULIP_MENU_MIDI_OUT  3
/* Not a list: the application menu's own "Settings…" item, which SDL
 * puts there with nothing behind it. Clicked, it latches this kind and
 * python/audiodev.py opens the settings app. */
#define TULIP_MENU_SETTINGS  4

/* AFTER surfer.init(): there is no mac menu bar to insert into until SDL
 * has brought the video subsystem up. Does nothing where there is none,
 * which is a headless run rather than a failure. */
void tulip_menu_install(void);
bool tulip_menu_installed(void);

/* What was clicked since the last ask; false if nothing was. Reading it
 * clears it — a choice is acted on once. */
bool tulip_menu_taken(int32_t *kind, int32_t *index);

/* WHAT THE MENU ACTUALLY HOLDS, for taskbar.layout()'s reason: an NSMenu
 * cannot be walked from Python, so a test that recomputed the rows would
 * only ever agree with itself. row_count() runs the delegate's own
 * rebuild -- the same method AppKit sends when a menu is about to be
 * displayed -- and row() then reads back what is really in the NSMenu
 * afterwards, checkmarks included. Ask for the count before the rows;
 * 0 rows means there is no menu at all.
 */
uint32_t tulip_menu_row_count(int32_t kind);
bool tulip_menu_row(int32_t kind, uint32_t i, char *buf, uint32_t buflen,
                    bool *checked, bool *enabled);

/* Put a choice in the latch as though the menu had been clicked. The
 * menu itself is AppKit's and cannot be driven from a headless test;
 * this is the seam that lets everything downstream of it be. */
void tulip_menu_pick(int32_t kind, int32_t index);

#endif /* TULIP_MAC_MENU_H */
