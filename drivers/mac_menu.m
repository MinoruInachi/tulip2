/* The Devices menu — Tulip's one piece of native macOS chrome.
 *
 * Four submenus in the mac menu bar (audio out, audio in, MIDI in, MIDI
 * out), each a list of what is on the desk with a checkmark on the one
 * in use. Everything else about this machine is drawn by Tulip in
 * Tulip's own window; this is not, and the reason is that CHOOSING A
 * DEVICE IS THE HOST'S BUSINESS. On the web build the same four live in
 * the page under the canvas, for exactly this reason and with exactly
 * this split: the browser knows what ports there are and the page draws
 * them, while what Tulip does about it goes through Tulip's own API.
 * Here the host is macOS, so the list is an NSMenu.
 *
 * WHAT THIS FILE DOES NOT DO IS DECIDE ANYTHING. A click sets a LATCH
 * and returns; python/audiodev.py picks it up on the next frame and
 * applies it. Two reasons, and the first is not a style preference:
 *
 *  - A MENU ACTION FIRES INSIDE SDL's EVENT PUMP, which is inside
 *    `surfer.tick()`, which is inside the host's frame. Acting there
 *    means tearing the audio device down from inside a Python call that
 *    is halfway through composing a screen — the launcher's "a tap ASKS
 *    and frame() acts" rule, arriving from a direction that has nothing
 *    to do with touch.
 *  - What a choice MEANS — that it is remembered between boots, that
 *    picking an input switches input on, what a saved name does when the
 *    device it named is unplugged — is policy, and policy is Python's
 *    here. This file would be a second copy of it.
 *
 * The lists are rebuilt on every open (`menuNeedsUpdate:`) rather than
 * at install, so a keyboard plugged in while Tulip is running is in the
 * menu the next time it is pulled down, with no polling anywhere.
 *
 * The CHECKMARK is read from amy each time rather than remembered here,
 * so there is one answer to "what is in use" and this file cannot drift
 * out of step with the machine — `hidden` being write-only on a surfer
 * node taught the same lesson one layer up.
 *
 * The MicroPython module is drivers/mac_menu.c and not this file, for
 * the reason drivers/nes.c is a usermod source: the QSTR scan only walks
 * .c, and an Objective-C translation unit reaches the link as a
 * pre-built archive it never sees. So this end is plain C entry points
 * and no MicroPython at all.
 */
#import <AppKit/AppKit.h>

#include <string.h>

#include "amy.h"
#include "amy_midi.h"
#include "mac_menu.h"

#define KINDS 4
#define NAME_MAX_LEN 256

/* -1 is "the system default" for audio and "every port" for MIDI, and
 * both are the first row of their menu. NSMenuItem.tag is an NSInteger,
 * so the kind and the index ride in one: index + 1 keeps -1 out of the
 * sign bit and leaves 0 meaning "no tag". */
#define TAG(kind, index) (((NSInteger)(kind) << 16) | ((index) + 1))
#define TAG_KIND(t)      ((int)((t) >> 16))
#define TAG_INDEX(t)     ((int)((t) & 0xffff) - 1)

/* THE LATCH. One slot: a menu closes as soon as something in it is
 * clicked, so two choices cannot be made inside one frame — and if the
 * impossible happened, the later one is the one somebody meant. */
static int32_t pending_kind = -1;
static int32_t pending_index;

static bool installed;
/* NSMenu carries no tag of its own (NSMenuItem does), so which of the
 * four a delegate callback is about is answered by identity. */
static NSMenu *submenu[KINDS];


/* What is in use right now, asked of amy rather than remembered here.
 *   audio: the ids amy will actually open (-1 = system default)
 *   midi:  amy's own answer, where -2 means "chosen, and not here" */
static int current_for(int kind)
{
    switch (kind) {
    case TULIP_MENU_AUDIO_OUT:
        return amy_global.config.playback_device_id;
    case TULIP_MENU_AUDIO_IN:
        /* Input OFF is a real state and not a device, so it is its own
         * row — and while it is off no device row is checked, because
         * nothing is open. -2 rather than -1 so it cannot be confused
         * with "the default input device". */
        return amy_global.config.features.audio_in
                   ? amy_global.config.capture_device_id : -2;
    case TULIP_MENU_MIDI_IN:
        return amy_midi_port_selected(AMY_MIDI_PORT_IN);
    case TULIP_MENU_MIDI_OUT:
        return amy_midi_port_selected(AMY_MIDI_PORT_OUT);
    }
    return -1;
}

static uint32_t list_count(int kind)
{
    switch (kind) {
    case TULIP_MENU_AUDIO_OUT: return amy_audio_device_count(AMY_AUDIO_DEVICE_OUT);
    case TULIP_MENU_AUDIO_IN:  return amy_audio_device_count(AMY_AUDIO_DEVICE_IN);
    case TULIP_MENU_MIDI_IN:   return amy_midi_port_count(AMY_MIDI_PORT_IN);
    case TULIP_MENU_MIDI_OUT:  return amy_midi_port_count(AMY_MIDI_PORT_OUT);
    }
    return 0;
}

static void list_name(int kind, uint32_t i, char *buf, uint32_t len)
{
    if (len) buf[0] = 0;
    switch (kind) {
    case TULIP_MENU_AUDIO_OUT: amy_audio_device_name(AMY_AUDIO_DEVICE_OUT, i, buf, len); break;
    case TULIP_MENU_AUDIO_IN:  amy_audio_device_name(AMY_AUDIO_DEVICE_IN, i, buf, len); break;
    case TULIP_MENU_MIDI_IN:   amy_midi_port_name(AMY_MIDI_PORT_IN, i, buf, len); break;
    case TULIP_MENU_MIDI_OUT:  amy_midi_port_name(AMY_MIDI_PORT_OUT, i, buf, len); break;
    }
}

/* The first row of every menu, which is not a device: the thing to pick
 * when you want the machine's own answer rather than a particular box. */
static NSString *first_row(int kind)
{
    switch (kind) {
    case TULIP_MENU_AUDIO_OUT: return @"System default";
    case TULIP_MENU_AUDIO_IN:  return @"Off";
    default:                   return @"All ports";
    }
}


@interface TulipDevicesMenu : NSObject <NSMenuDelegate>
@end

static TulipDevicesMenu *delegate_obj;

@implementation TulipDevicesMenu

- (void)menuNeedsUpdate:(NSMenu *)menu
{
    int kind = -1;
    for (int i = 0; i < KINDS; i++)
        if (submenu[i] == menu) { kind = i; break; }
    if (kind < 0) return;

    [menu removeAllItems];

    int current = current_for(kind);

    NSMenuItem *any = [[NSMenuItem alloc] initWithTitle:first_row(kind)
                                                 action:@selector(pick:)
                                          keyEquivalent:@""];
    any.target = self;
    any.tag = TAG(kind, -1);
    any.state = (current == (kind == TULIP_MENU_AUDIO_IN ? -2 : -1))
                    ? NSControlStateValueOn : NSControlStateValueOff;
    [menu addItem:any];

    uint32_t n = list_count(kind);
    if (n) [menu addItem:[NSMenuItem separatorItem]];

    char buf[NAME_MAX_LEN];
    for (uint32_t i = 0; i < n; i++) {
        list_name(kind, i, buf, sizeof(buf));
        NSString *title = buf[0] ? [NSString stringWithUTF8String:buf]
                                 : [NSString stringWithFormat:@"device %u", (unsigned)i];
        NSMenuItem *it = [[NSMenuItem alloc] initWithTitle:title
                                                    action:@selector(pick:)
                                             keyEquivalent:@""];
        it.target = self;
        it.tag = TAG(kind, (int)i);
        it.state = ((int)i == current) ? NSControlStateValueOn : NSControlStateValueOff;
        [menu addItem:it];
    }

    if (n == 0) {
        /* An empty list is a fact worth stating. MIDI has none until
         * something is plugged in, and a menu that opens onto a single
         * row reads as broken rather than as empty. */
        NSMenuItem *none = [[NSMenuItem alloc] initWithTitle:@"(none found)"
                                                      action:nil
                                               keyEquivalent:@""];
        none.enabled = NO;
        [menu addItem:none];
    }
}

- (void)settings:(id)sender
{
    (void)sender;
    pending_kind = TULIP_MENU_SETTINGS;      /* asked; the host tick acts */
    pending_index = 0;
}

- (void)pick:(NSMenuItem *)item
{
    /* ASK ONLY. See the note at the top of the file: this runs inside
     * SDL's event pump, inside the host's own frame. */
    pending_kind = TAG_KIND(item.tag);
    pending_index = TAG_INDEX(item.tag);
}

@end



void tulip_menu_install(void)
{
    if (installed) return;
    NSMenu *bar = [NSApp mainMenu];
    /* Nothing to join yet — the mac menu bar is made by SDL when the
     * video subsystem comes up, so this is a machine running headless
     * rather than an error. */
    if (bar == nil) return;

    delegate_obj = [[TulipDevicesMenu alloc] init];

    NSMenuItem *top = [[NSMenuItem alloc] initWithTitle:@"Devices"
                                                 action:nil
                                          keyEquivalent:@""];
    NSMenu *devices = [[NSMenu alloc] initWithTitle:@"Devices"];
    /* The bar's title comes from the SUBMENU, not from the item. */
    top.submenu = devices;

    NSString *titles[KINDS];
    titles[TULIP_MENU_AUDIO_OUT] = @"Audio Output";
    titles[TULIP_MENU_AUDIO_IN]  = @"Audio Input";
    titles[TULIP_MENU_MIDI_IN]   = @"MIDI In";
    titles[TULIP_MENU_MIDI_OUT]  = @"MIDI Out";

    for (int kind = 0; kind < KINDS; kind++) {
        NSMenuItem *item = [[NSMenuItem alloc] initWithTitle:titles[kind]
                                                      action:nil
                                               keyEquivalent:@""];
        NSMenu *sub = [[NSMenu alloc] initWithTitle:titles[kind]];
        /* Rebuilt on every open, so the list is what is plugged in NOW
         * rather than what was there at boot. autoenablesItems OFF, or
         * AppKit walks the responder chain looking for a validator and
         * greys out every row we just added. */
        sub.delegate = delegate_obj;
        sub.autoenablesItems = NO;
        submenu[kind] = sub;
        item.submenu = sub;
        [devices addItem:item];
        if (kind == TULIP_MENU_AUDIO_IN) [devices addItem:[NSMenuItem separatorItem]];
    }

    /* THE APP MENU'S "Settings…" (Cmd-,). SDL's Cocoa driver adds it
     * with an action nothing answers, so it sat greyed out in every
     * Tulip; pointing it at us makes it the Mac-shaped way into the
     * settings app. Found by prefix, because older macOS says
     * "Preferences…". */
    NSMenu *appmenu = bar.numberOfItems > 0 ? [bar itemAtIndex:0].submenu : nil;
    for (NSMenuItem *it in appmenu.itemArray) {
        if ([it.title hasPrefix:@"Settings"] || [it.title hasPrefix:@"Preferences"]) {
            it.target = delegate_obj;
            it.action = @selector(settings:);
            it.enabled = YES;
            break;
        }
    }

    /* After the application menu, before whatever SDL put next. */
    [bar insertItem:top atIndex:(bar.numberOfItems > 0 ? 1 : 0)];
    installed = true;
}

bool tulip_menu_installed(void)
{
    return installed;
}

bool tulip_menu_taken(int32_t *kind, int32_t *index)
{
    if (pending_kind < 0) return false;
    *kind = pending_kind;
    *index = pending_index;
    pending_kind = -1;     /* a choice is acted on once */
    return true;
}

uint32_t tulip_menu_row_count(int32_t kind)
{
    if (kind < 0 || kind >= KINDS || submenu[kind] == nil) return 0;
    /* THE DELEGATE METHOD, called by hand. -[NSMenu update] was the
     * obvious thing and is the wrong one: it validates items, and
     * `menuNeedsUpdate:` is only sent when a menu is about to be
     * DISPLAYED — so through that door this reported every submenu as
     * empty while the real ones populate perfectly. What is counted
     * afterwards is still the real NSMenu's real items; only the moment
     * of the rebuild is ours. */
    [delegate_obj menuNeedsUpdate:submenu[kind]];
    return (uint32_t)[submenu[kind] numberOfItems];
}

bool tulip_menu_row(int32_t kind, uint32_t i, char *buf, uint32_t buflen,
                    bool *checked, bool *enabled)
{
    if (buflen) buf[0] = 0;
    if (kind < 0 || kind >= KINDS || submenu[kind] == nil) return false;
    if (i >= (uint32_t)[submenu[kind] numberOfItems]) return false;
    NSMenuItem *it = [submenu[kind] itemAtIndex:(NSInteger)i];
    /* A separator has no title and is still a row -- reported as one, so
     * an index here means the same thing it means to AppKit. */
    const char *t = it.isSeparatorItem ? "-" : [it.title UTF8String];
    if (t && buflen) {
        strncpy(buf, t, buflen - 1);
        buf[buflen - 1] = 0;
    }
    if (checked) *checked = (it.state == NSControlStateValueOn);
    if (enabled) *enabled = it.isEnabled ? true : false;
    return true;
}

void tulip_menu_pick(int32_t kind, int32_t index)
{
    pending_kind = kind;
    pending_index = index;
}
