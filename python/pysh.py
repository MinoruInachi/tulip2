"""pysh — ls, cd, cat and friends at the Tulip prompt.

Adapted from MicroPython's upysh (micropython-lib, MIT), which is what
tulipcc froze. One change matters: tulip's REPL is a Python-level console
on a textgrid, and its `print` is bound only inside the REPL's namespace —
a library that calls the builtin print writes to the serial terminal
instead, and the glass shows nothing. So everything here goes through
`echo`, which tulip.py rebinds to the console writer at boot.

The upysh idiom survives: `ls` bare is an object whose __repr__ does the
work and returns "", so the REPL evaluating it prints a listing.
"""
import os

echo = print                 # tulip.py swaps in the console writer

_DIR = 0x4000                # stat.S_IFDIR


def _entries(path):
    """(name, is_dir, size) sorted dirs-first, then names."""
    out = []
    try:
        listing = os.ilistdir(path)
    except AttributeError:                    # no ilistdir: stat each name
        listing = [(n, 0, 0) for n in os.listdir(path)]
    for e in listing:
        name = e[0]
        mode = e[1] if len(e) > 1 else 0
        size = e[3] if len(e) > 3 else -1
        # FAT's ilistdir hands back the size; the unix port's returns
        # (name, type, inode) only, so stat what's missing rather than
        # print a listing with an empty size column.
        if not mode or size < 0:
            try:
                st = os.stat(path + "/" + name)
                mode, size = st[0], st[6]
            except OSError:
                pass
        out.append((name, mode & _DIR != 0, size))
    out.sort(key=lambda e: ((0 if e[1] else 1), e[0]))
    return out


class _LS:
    def __repr__(self):
        self.__call__()
        return ""

    def __call__(self, path="."):
        for name, is_dir, size in _entries(path):
            if is_dir:
                echo("    <dir> %s" % name)
            elif size < 0:
                echo("          %s" % name)
            else:
                echo("%9d %s" % (size, name))


class _PWD:
    def __repr__(self):
        return os.getcwd()

    def __call__(self):
        return os.getcwd()


def head(path, n=10):
    with open(path) as f:
        for _ in range(n):
            line = f.readline()
            if not line:
                break
            echo(line.rstrip("\n"))


def cat(path):
    head(path, 1 << 30)


def cp(src, dst):
    try:
        if os.stat(dst)[0] & _DIR:            # cp file dir/ -> dir/file
            dst = dst.rstrip("/") + "/" + src.split("/")[-1]
    except OSError:
        pass
    buf = bytearray(512)
    mv_buf = memoryview(buf)
    with open(src, "rb") as s:
        with open(dst, "wb") as d:
            while True:
                n = s.readinto(buf)
                if not n:
                    break
                d.write(mv_buf[:n])


def rm(path, recursive=False):
    """Remove a file, or a tree with recursive=True."""
    try:
        if os.stat(path)[0] & _DIR:
            if not recursive:
                echo("%s is a directory (rm(path, True) to remove it)" % path)
                return
            for name, _is_dir, _size in _entries(path):
                rm(path.rstrip("/") + "/" + name, True)
            os.rmdir(path)
        else:
            os.remove(path)
    except OSError as e:
        echo("rm %s: %s" % (path, e))


def _human(n):
    """Bytes as B/K/M/G — a 6 MiB flash partition and a 2 TB disk both
    have to read sensibly."""
    for unit in ("B", "K", "M", "G"):
        if n < 1024 or unit == "G":
            return "%d%s" % (n, unit)
        n //= 1024


class _DF:
    """Free space where `path` lives — the number you want before writing
    a sample set to a 6 MiB flash partition. Bare `df` works."""

    def __repr__(self):
        self.__call__()
        return ""

    def __call__(self, path="."):
        # f_frsize x f_bavail, NOT f_bsize: on the unix port f_bsize is a
        # 1 MiB hint while the real fragment size is 4 K, and multiplying
        # by the wrong one overstated a laptop disk by 1024x.
        st = os.statvfs(path)
        echo("%s free of %s" % (_human(st[1] * st[4]), _human(st[1] * st[2])))


class _Man:
    def __repr__(self):
        return """pysh: files at the Tulip prompt

  ls            ls('dir')       list (bare word works)
  pwd           cd('dir')       where am I / go there
  cat('f')      head('f', 20)   show a file
  cp('a','b')   mv('a','b')     copy / rename
  rm('f')       rm('d', True)   delete file / tree
  mkdir('d')    rmdir('d')      make / remove a directory
  df            man             free space / this text"""


ls = _LS()
pwd = _PWD()
man = _Man()
df = _DF()

cd = os.chdir
mkdir = os.mkdir
mv = os.rename
rmdir = os.rmdir
