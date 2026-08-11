/* Tulip 5 on iOS — the app's entry point, and all of it.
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
    int rc = mp_ios_main(5, args);
    printf("tulip ios: mp_ios_main returned %d\n", rc);
    return rc;
}

int main(int argc, char *argv[]) {
    return SDL_UIKitRunApp(argc, argv, tulip_main);
}
