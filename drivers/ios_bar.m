/* The iOS key bar: the keys a soft keyboard has not got.
 *
 * A phone keyboard has no Tab, no arrows and no Ctrl, and those are
 * exactly what a REPL and an editor are made of — ^C, ^S, ^Q, Tab
 * completion, arrowing through history. So the host draws a strip of
 * them, in UIKit, and feeds them into surfer's key queue exactly as
 * drivers/usb_input.c feeds a USB keyboard: `surf_key_event`, and
 * nothing downstream learns where the keystroke came from.
 *
 * WHY NATIVE, AND NOT DRAWN IN THE FRAMEBUFFER. Everything else the
 * machine shows is inside one 1024x600 image that is scaled to fit, so
 * a strip drawn there would cost app pixels for ever (the task bar's
 * own trade, and it already costs 54 of the 600) and would shrink on
 * a phone exactly where there is least room. This is HOST chrome, like
 * the web build's MIDI strip: it sits outside the machine's screen, at
 * the device's own resolution, and it reports its height so the view
 * fits above it. tulip5 owns it, which is also the boundary rule —
 * surfer is a UI library and knows nothing about iOS chrome.
 *
 * The exported ints are the whole interface to the rest of the system:
 *   surf_host_chrome_q16 how much of the window the bar takes, Q16 —
 *                        a FRACTION, computed here where both numbers
 *                        are UIKit's own, because SDL's window height
 *                        disagrees with UIKit in landscape on a phone
 *                        and dividing by it put the bar on the machine
 *   surf_host_ctrl_latch a Ctrl waiting for a letter — the hal turns
 *                        the next typed character into its control
 *                        character, which is how ^C reaches an app
 *                        from a keyboard with no ctrl key
 *   tulip_ios_pad_taps   the pad button's presses, polled by Python
 *                        (drivers/ios_ui.c -> c_ios) because the
 *                        virtual pad is vpad.py and lives up there
 */
#import <UIKit/UIKit.h>
#include "surfer.h"

/* surfer's own hooks, weak-zero in its core and defined HERE for real:
 * how much room this bar wants kept clear, and a one-shot Ctrl for the
 * next character. Overriding them is the whole wiring — surfer needs no
 * iOS knowledge and this file needs no surfer changes. */
int surf_host_chrome_q16 = 0;
int surf_host_ctrl_latch = 0;
/* ...and two of tulip5's own, polled from Python by c_ios. */
int tulip_ios_pad_taps = 0;
int tulip_ios_reboot_asked = 0;
/* ...and the one main_ios.c reads: the machine is going round again
 * rather than going away. */
int tulip_ios_rebooting = 0;

/* WHICH WAY UP THE MACHINE WAS BUILT. surfer's framebuffer is allocated
 * once, at the size ui.py asked for, and every layout number in every
 * app came from it — so the shape the machine booted in is the shape it
 * is, and SDL agrees: with no SDL_HINT_ORIENTATIONS and a window that is
 * not resizable, UIKit_GetSupportedOrientations derives the allowed
 * orientations from the WINDOW'S OWN ASPECT (SDL_uikitwindow.m). A
 * portrait framebuffer is therefore a portrait app, and turning the
 * phone does nothing at all — which is right, and is also completely
 * silent, which is not. The bar grows a reboot key when the device is
 * held the other way, and that key is the whole answer to it. */
static int bootLandscape = -1;

/* SDL's own export: the keyboard frame's top, 0 when it is down. The
 * bar rides just above it. */
extern int SDL_tulip_kb_top_pt;

#define BAR_H 46.0
#define KEY_H 36.0
#define GAP   6.0

enum {                       /* what a button does; tag on the UIButton */
    K_CTRL = 1, K_TAB, K_ESC, K_LEFT, K_RIGHT, K_UP, K_DOWN, K_KBD, K_PAD,
    K_REBOOT,
};

@interface TulipBar : UIView
@property(nonatomic, strong) UIButton *ctrlBtn;
- (void)syncCtrl;
@end

static TulipBar *bar;
static UIWindow *barWindow;

static void feed(surfer_key_kind kind, const char *text, bool ctrl)
{
    surfer_key k = {0};
    k.kind = (uint8_t)kind;
    k.ctrl = ctrl;
    if (text) {
        strncpy(k.utf8, text, sizeof(k.utf8) - 1);
    }
    surf_key_event(&k);
}

@implementation TulipBar

- (void)tapped:(UIButton *)b
{
    switch (b.tag) {
    case K_CTRL:
        /* LATCHES rather than being held: one thumb, two keys. The hal
         * consumes it on the next character and un-latches, and a second
         * press cancels — a modifier you cannot turn off is a machine
         * that has stopped taking letters. */
        surf_host_ctrl_latch = !surf_host_ctrl_latch;
        [self syncCtrl];
        return;
    /* Tab as TEXT, the way a terminal delivers it and the way surfer's
     * SDL hal already pushes it — tulip's REPL expands it to spaces and
     * the editor indents. */
    case K_TAB:   feed(SURFER_KEY_TEXT, "\t", false); break;
    case K_ESC:   feed(SURFER_KEY_ESC, NULL, false);  break;
    case K_LEFT:  feed(SURFER_KEY_LEFT, NULL, false);  break;
    case K_RIGHT: feed(SURFER_KEY_RIGHT, NULL, false); break;
    case K_UP:    feed(SURFER_KEY_UP, NULL, false);    break;
    case K_DOWN:  feed(SURFER_KEY_DOWN, NULL, false);  break;
    case K_KBD:   surf_screen_keyboard(SDL_tulip_kb_top_pt > 0 ? 0 : 1); break;
    case K_PAD:   tulip_ios_pad_taps++; break;
    case K_REBOOT: tulip_ios_reboot_asked = 1; break;
    }
    /* Ctrl applies to the LETTER after it, so any other key clears it —
     * except Ctrl itself, which returned above. */
    if (b.tag != K_KBD && b.tag != K_PAD && surf_host_ctrl_latch) {
        surf_host_ctrl_latch = 0;
        [self syncCtrl];
    }
}

- (void)syncCtrl
{
    BOOL on = surf_host_ctrl_latch != 0;
    self.ctrlBtn.backgroundColor = on ? [UIColor systemBlueColor]
                                      : [UIColor colorWithWhite:0.22 alpha:1.0];
}
@end

static UIButton *make_button(TulipBar *parent, NSString *title, int tag,
                             CGFloat w)
{
    UIButton *b = [UIButton buttonWithType:UIButtonTypeSystem];
    b.tag = tag;
    [b setTitle:title forState:UIControlStateNormal];
    [b setTitleColor:[UIColor whiteColor] forState:UIControlStateNormal];
    b.titleLabel.font = [UIFont systemFontOfSize:17
                                     weight:UIFontWeightMedium];
    b.backgroundColor = [UIColor colorWithWhite:0.22 alpha:1.0];
    b.layer.cornerRadius = 6.0;
    b.frame = CGRectMake(0, 0, w, KEY_H);   /* laid out below */
    [b addTarget:parent action:@selector(tapped:)
        forControlEvents:UIControlEventTouchUpInside];
    [parent addSubview:b];
    return b;
}

/* Lay the buttons out for the CURRENT width — ONE run, left to right,
 * with any slack spent as a gap before the two toggles rather than as
 * per-key padding. The first cut pinned the toggles to the right edge
 * and laid the typing keys from the left independently, which is fine
 * on an iPad and OVERLAPS on a phone: nine keys want more than 402pt
 * and the two runs marched into each other. Sizing every key from the
 * width there IS makes that unrepresentable. */
static void layout_buttons(TulipBar *b)
{
    CGFloat w = b.bounds.size.width;
    CGFloat inset = b.safeAreaInsets.left, rinset = b.safeAreaInsets.right;
    CGFloat avail = w - inset - rinset - 2 * GAP;
    NSMutableArray<UIView *> *keys = [NSMutableArray array];
    for (UIView *v in b.subviews)
        if (!v.hidden)
            [keys addObject:v];      /* the reboot key is usually not up */
    int n = (int)keys.count;
    if (n < 1 || avail <= 0)
        return;
    /* ctrl carries a word rather than a glyph, so it gets 1.3 keys. */
    CGFloat unit = (avail - (n - 1) * GAP) / (n + 0.3);
    if (unit > 48) unit = 48;                  /* a key, not a paddle */
    CGFloat cw = unit * 1.3;
    CGFloat used = cw + (n - 1) * unit + (n - 1) * GAP;
    CGFloat slack = avail - used;              /* an iPad's spare room */
    CGFloat y = (BAR_H - KEY_H) / 2;
    CGFloat x = inset + GAP;
    for (UIView *v in keys) {
        UIButton *btn = (UIButton *)v;
        if (btn.tag == K_KBD && slack > 0) {   /* the toggles sit apart */
            x += slack;
            slack = 0;
        }
        CGFloat bw = (btn.tag == K_CTRL) ? cw : unit;
        btn.frame = CGRectMake(x, y, bw, KEY_H);
        x += bw + GAP;
    }
}

/* Which way the DEVICE is being held, as against which way the machine
 * was built. UIDevice answers even before there is a window, which is
 * what tulip_ios_screen needs; face-up, face-down and unknown all
 * report neither, so they leave the answer as it was. */
static BOOL device_landscape(BOOL fallback)
{
    UIDeviceOrientation o = UIDevice.currentDevice.orientation;
    if (UIDeviceOrientationIsLandscape(o))
        return YES;
    if (UIDeviceOrientationIsPortrait(o))
        return NO;
    return fallback;            /* flat on a table, or not yet known */
}

/* Where the bar sits: directly above the keyboard when one is up, on
 * the bottom of the screen when none is — and BELOW the safe area's
 * bottom inset either way, so the home indicator does not sit on the
 * keys. */
static void place_bar(void)
{
    if (!bar || !barWindow)
        return;
    CGRect screen = barWindow.bounds;
    CGFloat safe_b = barWindow.safeAreaInsets.bottom;
    CGFloat h = BAR_H + (SDL_tulip_kb_top_pt > 0 ? 0 : safe_b);
    CGFloat top = (SDL_tulip_kb_top_pt > 0) ? SDL_tulip_kb_top_pt - BAR_H
                                            : screen.size.height - h;
    bar.frame = CGRectMake(0, top, screen.size.width, h);
    layout_buttons(bar);
    /* What the machine's view must keep clear, as a FRACTION of the
     * screen — both numbers measured here, in UIKit's own points, so
     * nothing downstream needs a coordinate space it might have wrong.
     * With the keyboard up its own frame covers the rest, so this is
     * only ever the strip itself. */
    CGFloat sh = screen.size.height;
    surf_host_chrome_q16 = sh > 0 ? (int)((h * 65536.0) / sh) : 0;
    /* ...and the ISLAND at the other end, measured in the same breath
     * and in the same coordinate space. surfer keeps that band clear
     * when it fits the machine, which is the only thing that works
     * with a KEYBOARD UP: there is no slack to centre with then, so a
     * framebuffer merely asked for shorter still lands hard against
     * the top of the screen and under the island — which is exactly
     * how this was reported from a real phone. Re-measured on every
     * re-place, so a rotation moves it; in landscape the island is at
     * the side and this is 0. */
    CGFloat safe_t = barWindow.safeAreaInsets.top;
    surf_host_chrome_top_q16 = sh > 0 ? (int)((safe_t * 65536.0) / sh) : 0;
}

/* THE SCREEN, IN POINTS, AND BEFORE ANYTHING IS DRAWN ON IT.
 *
 * `ui.py` asks this (through c_ios.screen) to size the machine itself,
 * so it runs BEFORE surfer.init and therefore before SDL has made its
 * window. UIKit has: the app is already up — main_ios.c hands to
 * SDL_UIKitRunApp and MicroPython starts from its callback — so a
 * window exists for the launch screen even though SDL's is not made
 * yet. Its safe-area insets are the ones that matter, and UIScreen
 * carries none, hence the walk before the fallback.
 *
 * WHAT IS SUBTRACTED IS WHAT THE MACHINE WILL NOT GET: this bar, the
 * home indicator under it, and the island at the top. That is not
 * tidiness — surfer FITS the framebuffer into what is left and scales
 * by whole multiples where it can (hal_sdl's update_view). Ask for the
 * whole 402x874 of an iPhone and the fit lands on 2.72x, which is
 * nearest-neighbour: some rows of a glyph three pixels tall and some
 * four, on every letter on the screen. Ask for what is actually free
 * and it lands on exactly 3, which is the difference between a crisp
 * machine and a slightly smeared one.
 */
/* THE SAFE AREA, BEFORE THERE IS A WINDOW TO ASK.
 *
 * `UIScreen` carries bounds and no insets, and at the moment this runs
 * the scene exists with NO WINDOWS IN IT — measured on an iPhone 16
 * Pro: `scenes=1 wins=0`, so a walk of the scene's windows finds
 * nothing and every inset reads 0. That is exactly the answer that
 * puts the machine's first line under the Dynamic Island.
 *
 * So make one. A UIWindow on the scene, given a root controller and
 * shown, has real insets the moment it is in the hierarchy — the same
 * measurement returns 62/34 — and hiding it again leaves SDL's own
 * window to become key a moment later. It is kept in a static rather
 * than released: under ARC the local would be the last reference, and
 * a window that has been key is not something to deallocate out from
 * under UIKit to save one allocation at boot. */
static UIWindow *probeWindow;

static UIEdgeInsets safe_insets(void)
{
    for (UIScene *s in UIApplication.sharedApplication.connectedScenes) {
        if (![s isKindOfClass:[UIWindowScene class]])
            continue;
        for (UIWindow *cand in ((UIWindowScene *)s).windows) {
            UIEdgeInsets in = cand.safeAreaInsets;
            if (in.top > 0 || in.bottom > 0)
                return in;              /* a real one, already up */
        }
        if (!probeWindow) {
            probeWindow = [[UIWindow alloc]
                           initWithWindowScene:(UIWindowScene *)s];
            probeWindow.frame = UIScreen.mainScreen.bounds;
            probeWindow.rootViewController = [UIViewController new];
            [probeWindow makeKeyAndVisible];
        }
        UIEdgeInsets in = probeWindow.safeAreaInsets;
        probeWindow.hidden = YES;
        return in;
    }
    return UIEdgeInsetsZero;            /* no scene at all: assume none */
}

void tulip_ios_screen(int *w, int *h)
{
    CGRect b = UIScreen.mainScreen.bounds;
    UIEdgeInsets safe = safe_insets();
    /* THE TOP INSET IS PAID ONCE, because surfer RESERVES that band
     * now (`surf_host_chrome_top_q16`, set in place_bar). It used to be
     * doubled: surfer centres what it fits, so clearance at the top had
     * to be bought with slack and slack is split. That cost 62 points
     * at the bottom for 62 at the top — and then did not work anyway on
     * a real phone, because with the keyboard up the fit is against the
     * short band above it, there is no slack at all, and the machine
     * landed under the island regardless. */
    /* THE ORIENTATION AT LAUNCH IS THE MACHINE'S SHAPE. Held upright,
     * a phone boots a 402-wide Tulip; held sideways it boots an
     * 874-wide one. UIDevice is asked rather than the bounds, because
     * with no window yet there is no interface orientation to read and
     * the bounds are whatever iOS defaults to.
     *
     * The insets move with it. In portrait the island is at the TOP and
     * the home indicator at the bottom; turn the phone and the island
     * is at one SIDE — which side depending on which way you turned —
     * so its inset comes off the WIDTH, twice, and the machine is
     * centred between them. The top band has a reservation of its own
     * and needs no such trick; a side one does, since surfer reserves
     * nothing horizontally and centring is what clears both edges. */
    CGFloat lo = b.size.width < b.size.height ? b.size.width : b.size.height;
    CGFloat hi = b.size.width < b.size.height ? b.size.height : b.size.width;
    BOOL land = device_landscape(b.size.width > b.size.height);
    bootLandscape = land ? 1 : 0;
    if (land) {
        /* THE ISLAND MOVES TO THE SIDE, AND SO DOES ITS INSET. Turned,
         * UIKit reports top=0 and left/right=62 — so subtracting
         * safe.top here subtracts nothing and the island sits on the
         * machine, which is what the first landscape boot did. It is
         * the LARGER of the two sides, doubled: the island is only on
         * one of them, but surfer centres what it fits, so clearing it
         * costs the same on the other. */
        CGFloat side = safe.left > safe.right ? safe.left : safe.right;
        if (side <= 0)
            side = safe.top;    /* insets not resolved: portrait's answer */
        *w = (int)(hi - 2 * side);
        *h = (int)(lo - BAR_H - safe.bottom);
    } else {
        *w = (int)lo;
        *h = (int)(hi - BAR_H - safe.bottom - safe.top);
    }
    if (*h < 120 || *w < 120)   /* a screen this small is a wrong answer */
        *w = (int)b.size.width, *h = (int)b.size.height;
}

/* Take the bar down between VM runs, so the next one builds its own.
 *
 * IT MUST LEAVE THE VIEW HIERARCHY, not just be forgotten. This first
 * dropped the pointers alone, on the reasoning that the window was
 * about to be destroyed and would take its subviews with it — which
 * was true only while a resize meant tearing the display down. surfer
 * re-shapes in place now, the window SURVIVES, and a forgotten bar is
 * a live one: after a rotate-and-reboot the machine came up with TWO
 * key bars, the old one stranded wherever it last placed itself, with
 * the reboot key still lit on it. */
void tulip_ios_bar_forget(void)
{
    [bar removeFromSuperview];
    bar = nil;
    barWindow = nil;
}

void tulip_ios_bar_show(void)
{
    if (bar)
        return;
    UIWindow *w = nil;
    for (UIScene *s in UIApplication.sharedApplication.connectedScenes) {
        if ([s isKindOfClass:[UIWindowScene class]]) {
            for (UIWindow *cand in ((UIWindowScene *)s).windows) {
                if (cand.isKeyWindow) { w = cand; break; }
            }
            if (!w) w = ((UIWindowScene *)s).windows.firstObject;
        }
    }
    if (!w)
        return;                 /* SDL has not made its window yet */
    barWindow = w;
    /* ASK UIKIT TO THINK AGAIN ABOUT WHICH WAY UP THIS APP GOES.
     * SDL derives the allowed orientations from its window's aspect
     * (SDL_uikitwindow.c) and the hal has just told the window a new
     * one — but nothing asks a view controller to re-evaluate that on
     * its own, so a machine that rebooted into landscape would sit
     * locked to portrait until something else happened to trigger a
     * rotation. This runs on the first frame after a boot, which is
     * exactly when the answer has just changed. */
    UIViewController *vc = w.rootViewController;
    if ([vc respondsToSelector:
            @selector(setNeedsUpdateOfSupportedInterfaceOrientations)])
        [vc setNeedsUpdateOfSupportedInterfaceOrientations];
    else
        [UIViewController attemptRotationToDeviceOrientation];
    bar = [[TulipBar alloc] initWithFrame:CGRectZero];
    bar.backgroundColor = [UIColor colorWithWhite:0.08 alpha:0.96];

    bar.ctrlBtn = make_button(bar, @"ctrl", K_CTRL, 52);
    make_button(bar, @"tab", K_TAB, 40);
    make_button(bar, @"esc", K_ESC, 40);
    make_button(bar, @"←", K_LEFT, 40);
    make_button(bar, @"↓", K_DOWN, 40);
    make_button(bar, @"↑", K_UP, 40);
    make_button(bar, @"→", K_RIGHT, 40);
    make_button(bar, @"⌨", K_KBD, 40);
    make_button(bar, @"pad", K_PAD, 40);
    /* Hidden until the device is turned. It is the one key here that is
     * not a keystroke, so it is coloured and it says a word. */
    UIButton *rb = make_button(bar, @"↻", K_REBOOT, 40);
    rb.backgroundColor = [UIColor systemOrangeColor];
    rb.hidden = YES;

    [w addSubview:bar];
    place_bar();
}

/* Called from the frame loop: the keyboard moves and the device rotates
 * without telling anybody, and both change where this goes. Cheap — two
 * integer compares in the common case. */
void tulip_ios_bar_tick(void)
{
    if (!bar) {
        tulip_ios_bar_show();
        return;
    }
    static int last_kb = -1;
    static CGFloat last_w = -1, last_h = -1;
    CGRect s = barWindow.bounds;
    if (SDL_tulip_kb_top_pt != last_kb ||
        s.size.width != last_w || s.size.height != last_h) {
        last_kb = SDL_tulip_kb_top_pt;
        last_w = s.size.width;
        last_h = s.size.height;
        place_bar();
        [barWindow bringSubviewToFront:bar];
    }
    /* THE LAMP FOLLOWS THE LATCH, WHOEVER CLEARED IT. The hal consumes
     * it on the next character and cannot reach UIKit to say so, which
     * left ctrl lit over a latch that was already spent — a modifier
     * that lies about being armed is worse than none. One compare a
     * frame. */
    static int lit = -1;
    if (surf_host_ctrl_latch != lit) {
        lit = surf_host_ctrl_latch;
        [bar syncCtrl];
    }

    /* THE REBOOT KEY, and it exists because the alternative is silence.
     * Turning the phone does nothing — the framebuffer is the shape it
     * booted and SDL locks the app to it — so without this the machine
     * simply ignores you, which is indistinguishable from a machine
     * that has hung. The key appears when the device is held the other
     * way and goes again if you turn it back. */
    static int shown = -1;
    int want = bootLandscape >= 0 &&
               device_landscape(bootLandscape) != (bootLandscape != 0);
    if (want != shown) {
        shown = want;
        for (UIView *v in bar.subviews)
            if (((UIButton *)v).tag == K_REBOOT)
                v.hidden = !want;
        layout_buttons(bar);
    }
}
