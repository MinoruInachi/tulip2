/* Tulip 2 for Windows: the program's entry point.
 *
 * MicroPython's own main (ports/unix/main.c, which the windows port
 * compiles) is renamed mp_unix_main by this variant's -Dmain=, and this is
 * the real one. Double-clicked, a program gets no arguments -- so it hands
 * MicroPython the command line that boots Tulip, the one every other
 * desktop build runs: `-X heapsize=64m -c "import tulip"` (the heap flag
 * for macos/launch.sh's reason). Started WITH arguments, from a console,
 * they pass straight through, which is how to reach a plain REPL or run a
 * script.
 *
 * It is a GUI program (-mwindows), so there is no console window -- but
 * one started FROM a console attaches to it, so prints and tracebacks land
 * in the terminal that launched it, as on the other desktops.
 */
#include <stdio.h>
#include <windows.h>

#undef main
int mp_unix_main(int argc, char **argv);

int main(int argc, char **argv)
{
    if (AttachConsole(ATTACH_PARENT_PROCESS)) {
        freopen("CONOUT$", "w", stdout);
        freopen("CONOUT$", "w", stderr);
    }
    if (argc > 1)
        return mp_unix_main(argc, argv);
    char *boot[] = {argv[0], "-X", "heapsize=64m", "-c", "import tulip", NULL};
    return mp_unix_main(5, boot);
}
