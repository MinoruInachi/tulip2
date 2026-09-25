# Tulip 2 for Windows

`make windows-zip` (from the repo root, on a Mac or Linux machine with
Docker) builds `build/windows/Tulip-2-windows.zip`: a `Tulip 2` folder
holding `tulip2.exe` and `SDL2.dll`.

- `Dockerfile` is the build machine: Ubuntu 24.04 with MinGW-w64.
- `build-in-docker.sh` copies the tree to `build/windows-src` (so the
  container's objects never land in this machine's own build) and runs
- `build.sh` inside it: the host tools natively, then surfer and
  MicroPython's `ports/windows` cross-compiled, with
  `bindings/tulip2/windows` as the variant and the whole Python tree
  frozen in.
- `tulip2.rc` is the exe's icon and version info.

What differs from the other desktops is in the top-level CLAUDE.md,
"Windows and Linux".
