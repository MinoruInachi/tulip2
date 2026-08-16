/* vim_host.h -- vim, running inside this process, seen as a terminal.
 *
 * The whole surface is "start it, and then move bytes both ways", which is
 * deliberately the same shape drivers/nes_host.h has for an emulator: one
 * file that knows about vim and nothing about MicroPython, so the binding
 * above it (drivers/vim.c) and the app above THAT (apps/vim.py) can be
 * written once and keep working when the backend underneath changes.
 *
 * On the desktop the backend is a pty and a pthread. On the P4 it will be
 * a ring and a FreeRTOS task, because there are no ptys there -- and the
 * point of this header is that only vim_host.c learns about that.
 */
#ifndef TULIP_VIM_HOST_H
#define TULIP_VIM_HOST_H

/* Was a vim linked into this build at all? tools/build_vim.sh makes the
 * archive and the Makefile only hands it to the linker when it exists, so
 * a plain `make mac` on a machine that has never run it still builds --
 * and says so at the app rather than failing to link. */
int vim_host_available(void);

/* Start vim on `file` (NULL for an empty buffer), reading `vimrc` and
 * finding its syntax files under `runtime`. Returns 0, or -1 with a
 * message in vim_host_error(). One session at a time. */
int vim_host_start(const char *file, const char *vimrc, const char *runtime,
                   int cols, int rows);

/* Whatever vim has written since last time; 0 when it has written
 * nothing, which is the normal answer on most frames. Never waits. */
int vim_host_read(char *buf, int max);

/* Keystrokes, as the bytes a terminal would have sent. */
int vim_host_write(const char *buf, int len);

/* The window changed shape. Sets the pty's size AND signals vim, because
 * a pty with no session leader delivers SIGWINCH to nobody. */
void vim_host_resize(int cols, int rows);

/* 1 while vim's own main() is still running. It goes to 0 on :q, and the
 * app quits when the last of the output has been drained after that. */
int vim_host_running(void);

/* The exit code vim asked for -- meaningful once running() is 0. */
int vim_host_exit_code(void);

/* Take it down and give the fds back. Safe to call twice, and safe to
 * call while vim is still running: closing its terminal is exactly what
 * happens to a vim whose terminal window is closed, and it ends. */
void vim_host_stop(void);

/* Why the last start() failed. Never NULL. */
const char *vim_host_error(void);

#endif /* TULIP_VIM_HOST_H */
