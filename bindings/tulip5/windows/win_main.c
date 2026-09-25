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
 * It is a GUI program (-mwindows), so there is no console window -- and
 * that means a DOUBLE-CLICKED one starts with no stdin, stdout or stderr
 * at all. That is not harmless: MicroPython writes straight to fd 1
 * (windows_mphal.c, and sys.stdout is a stream on the same fd), so the
 * boot banner's print raised OSError on a descriptor that does not exist,
 * out through `import tulip`, and the program exited 1 before a window
 * appeared -- no crash, nothing in the event log. It ran perfectly from a
 * terminal, which is where every test had started it.
 *
 * So every one of the three descriptors gets a home before MicroPython
 * starts: the console of whoever launched us when there is one (prints
 * and tracebacks land in that terminal, as on the other desktops), NUL
 * when there is not. A descriptor that is already valid -- output
 * redirected to a file, a pipe -- is left exactly where it points.
 */
#include <fcntl.h>
#include <io.h>
#include <stdio.h>
#include <windows.h>

#undef main
int mp_unix_main(int argc, char **argv);

/* A descriptor is only as good as the handle under it. The CRT answers -2
 * for a GUI app's missing ones, but a handle can also EXIST and be dead
 * (Wine hands one over for a closed descriptor, and a parent can leave a
 * stale one) -- so ask Windows what the handle is: GetFileType answers
 * FILE_TYPE_UNKNOWN with an error for a handle that goes nowhere. */
static int fd_ok(int fd)
{
    intptr_t h = _get_osfhandle(fd);
    if (h == -1 || h == -2 || h == 0)
        return 0;
    /* keep only what a descriptor can really be: a redirect to a file, a
     * pipe, or a console. Anything else -- no answer, or an error -- goes
     * to NUL, which costs nothing when we guessed wrong and is the whole
     * difference between a window and an exit when we did not. */
    DWORD t = GetFileType((HANDLE)h);
    if (t != FILE_TYPE_DISK && t != FILE_TYPE_PIPE && t != FILE_TYPE_CHAR)
        return 0;
    /* ...and an OUTPUT has to take a write: a handle opened for reading
     * (Wine's stand-in for a closed descriptor is exactly that) passes
     * every test above and then fails the banner's print with EBADF. A
     * zero-byte WriteFile asks without writing anything. Not on a pipe,
     * where the reader at the other end may take an empty write for
     * end-of-file. */
    if (fd > 0 && t != FILE_TYPE_PIPE) {
        DWORD n;
        if (!WriteFile((HANDLE)h, "", 0, &n, NULL))
            return 0;
    }
    return 1;
}

/* Open `path` and make it `fd`. Called for 0, 1, 2 IN ORDER, so the lower
 * slots are filled first and _open never hands back a lower one we still
 * need. */
static void give(int fd, const char *path, int flags)
{
    int f = _open(path, flags);
    if (f < 0)
        return;
    if (f != fd) {
        _dup2(f, fd);
        _close(f);
    }
}

int main(int argc, char **argv)
{
    int console = 0;
    if (!fd_ok(0) || !fd_ok(1) || !fd_ok(2))
        console = AttachConsole(ATTACH_PARENT_PROCESS);
    for (int fd = 0; fd <= 2; fd++) {
        if (fd_ok(fd))
            continue;
        if (console)
            give(fd, fd == 0 ? "CONIN$" : "CONOUT$",
                 fd == 0 ? _O_RDONLY : _O_WRONLY);
        if (!fd_ok(fd))
            give(fd, "NUL", fd == 0 ? _O_RDONLY : _O_WRONLY);
    }
    if (console) {
        /* the C library's own FILEs, for printf in amy and the drivers;
         * any descriptor they land on is above 2 now */
        freopen("CONOUT$", "w", stdout);
        freopen("CONOUT$", "w", stderr);
    }
    if (argc > 1)
        return mp_unix_main(argc, argv);
    char *boot[] = {argv[0], "-X", "heapsize=64m", "-c", "import tulip", NULL};
    return mp_unix_main(5, boot);
}
