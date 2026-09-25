/* Tulip 2 on iOS — the app's entry point, and all of it.
 *
 * SDL owns app startup on iOS: nothing SDL can run before
 * UIApplicationMain, so main() hands straight to SDL_UIKitRunApp, which
 * starts the UIKit app and calls tulip_main back once it is up. The
 * whole build carries -DSDL_MAIN_HANDLED so SDL_main.h never renames
 * anybody's main — the unix port's own main() is renamed to mp_ios_main
 * by -Dmain=... instead, and the two macros must not both exist
 * (SDL_main.h's redefinition is a -Werror in the port's build).
 *
 * An iOS app bundle is FLAT — the executable and its resources sit side
 * by side in Foo.app/ — so the Python tree is found relative to the
 * executable and handed over through MICROPYPATH, the same way the
 * desktop Makefile does it.
 */
#include <SDL.h>
#include <SDL_main.h>
#include <errno.h>
#include <libgen.h>
#include <mach-o/dyld.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int mp_ios_main(int argc, char **argv);

/* drivers/ios_bar.m: the machine asked to come back the other way up,
 * and the key bar's view belongs to a window that is about to go. */
extern int tulip_ios_rebooting;
void tulip_ios_bar_forget(void);

/* ios_prefix.h routes ports/unix/modos.c's system() call here — the SDK
 * marks the real one __IOS_PROHIBITED. */
int mp_ios_system(const char *cmd) {
    (void)cmd;
    errno = ENOTSUP;
    return -1;
}

static int tulip_main(int argc, char *argv[]) {
    (void)argc;
    (void)argv;

    /* An iOS app's stdout goes nowhere useful; the machine's console is
     * on the glass anyway, so route the underlying stdio to a file in
     * Documents where it can actually be read (and shows in the Files
     * app beside the user's Tulip directory). Line-buffered so a crash
     * loses at most one line. */
    char logp[1024];
    snprintf(logp, sizeof(logp), "%s/Documents/console.txt", getenv("HOME"));
    FILE *lf = freopen(logp, "w", stdout);
    if (lf) setvbuf(stdout, NULL, _IOLBF, 0);
    if (freopen(logp, "a", stderr)) setvbuf(stderr, NULL, _IONBF, 0);
    printf("tulip ios: starting\n");

    char exe[2048];
    uint32_t n = sizeof(exe);
    if (_NSGetExecutablePath(exe, &n) != 0) {
        fprintf(stderr, "tulip: executable path longer than %u\n", n);
        return 1;
    }
    char *dir = dirname(exe);   /* the .app directory */

    char path[8192];
    snprintf(path, sizeof(path),
             ".frozen:%s/py/amy:%s/py/python:%s/py/apps:"
             "%s/py/gen:%s/py/surferbind:%s/py/examples",
             dir, dir, dir, dir, dir, dir);
    setenv("MICROPYPATH", path, 1);
    printf("tulip ios: MICROPYPATH=%s\n", path);

    static char *args[] = {
        "tulip", "-X", "heapsize=64m", "-c", "import tulip", NULL,
    };
    /* THE REBOOT IS THIS LOOP. A phone turned on its side wants the
     * machine laid out the other way up, and every layout number in the
     * system — ui.W, the bar's height, an app's own constants — was
     * computed when its module was imported. So the honest way to
     * relay it out is a FRESH VM: mp_ios_main returns when the machine
     * raises SystemExit (c_ios.reboot), and going round again re-imports
     * everything, which asks c_ios.screen() again and lands surfer.init
     * on the new size.
     *
     * Nothing else restarts. AMY guards its own start and keeps
     * playing; surfer gives its display back and makes a new one only
     * because the size changed (modsurfer's re-init branch). The key
     * bar is dropped by hand — its view belongs to the SDL window that
     * is about to be destroyed.
     *
     * And it has to be a loop rather than a return, because SDL
     * DELIBERATELY does not exit when this function returns ("we don't
     * actually exit to support applications that do setup in their main
     * function", SDL_uikitappdelegate.m) — returning leaves a live app
     * with a dead machine on the glass. */
    for (;;) {
        int rc = mp_ios_main(5, args);
        if (!tulip_ios_rebooting) {
            printf("tulip ios: mp_ios_main returned %d\n", rc);
            return rc;
        }
        tulip_ios_rebooting = 0;
        tulip_ios_bar_forget();
        printf("tulip ios: rebooting\n");
    }
}

int main(int argc, char *argv[]) {
    return SDL_UIKitRunApp(argc, argv, tulip_main);
}
