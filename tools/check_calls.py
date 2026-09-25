"""Call a function with the wrong number of arguments and Python only
finds out when the line runs — which for a touch handler can be months
after you shipped it.

That is what happened to rally: `say()` lost its second line, three call
sites kept passing one, and two of the three only fire on a card you
cannot play. The app crashed on a tap.

So this reads every .py in apps/, python/, tools/ and worldapps/ with the ast module
and checks direct calls to functions defined in the same file against
their signatures. It is deliberately CONSERVATIVE — a false alarm here
would cost more than it saves — so it says nothing about:

  * a name defined more than once in the file (which def is live at the
    call is a question about scope, and this tool does not do scope),
  * methods and anything reached through an attribute (`self.f(x)`),
  * calls with *args or **kwargs, or a callee taking *args.

That leaves plain `f(a, b)` against a plain `def f(...)`, which is the
whole of the class that bit us. Run by `make lint`. Stdlib CPython, no
third-party imports — same rule as the other tools here.

Prints one line per problem and exits non-zero if there were any.
"""
import ast
import re
import os
import sys

DIRS = ("apps", "python", "tools", "worldapps")


def signatures(tree):
    """name -> (required, maximum or None) for every def, dropping any
    name defined twice: two defs mean scope, and scope means guessing."""
    sigs = {}
    for n in ast.walk(tree):
        if not isinstance(n, ast.FunctionDef):
            continue
        a = n.args
        pos = len(getattr(a, "posonlyargs", [])) + len(a.args)
        sig = (pos - len(a.defaults), None if a.vararg else pos)
        sigs[n.name] = None if n.name in sigs else sig
    return sigs


def check(path, out):
    with open(path) as f:
        src = f.read()
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        out.append("%s:%s: does not parse: %s" % (path, e.lineno, e.msg))
        return
    sigs = signatures(tree)
    for n in ast.walk(tree):
        if not isinstance(n, ast.Call) or not isinstance(n.func, ast.Name):
            continue
        sig = sigs.get(n.func.id)
        if sig is None:                       # unknown, or defined twice
            continue
        if any(isinstance(x, ast.Starred) for x in n.args):
            continue
        if any(k.arg is None for k in n.keywords):
            continue
        req, mx = sig
        given = len(n.args) + len(n.keywords)
        if given < req or (mx is not None and len(n.args) > mx):
            want = ("%d" % req if mx == req else
                    "%d..%s" % (req, mx if mx is not None else "any"))
            out.append("%s:%d: %s() takes %s, called with %d"
                       % (path, n.lineno, n.func.id, want, given))


# Characters a string may contain and still be drawable. A codepoint the
# atlas lacks renders as '?', which is the nastiest kind of wrong because
# it looks like a font that HAS '?' there: friend printed "copied
# parallax into myship/ ? it is yours to change", because the em dash it
# was written with was not baked.
#
# The set is READ FROM surfer's own bake range rather than written down
# here — gen_amy_kwmap.py's rule, for its reason. This used to hardcode
# "> 126" and went stale the day the fonts gained Latin-1, flagging an em
# dash that is now in every atlas.
#
# BASE, not MONO: a string can be drawn in ANY face and only the
# monospace ones carry CP437, so a box-drawing character in a shared
# string is still a hole waiting to happen. An app that knows it is
# drawing into a mono face is the exception, and there is not one yet.
#
# DEL is the exception and is deliberate: pye and vt.py carry \x7f as a
# key code, never as something to draw.
def drawable():
    """The codepoints every surfer face carries.

    SURF_RANGE_BASE is what a FACE is baked with; the emoji set is what
    every face FALLS BACK to, so a codepoint in either one draws. Both
    are read from surfer rather than written down here, gen_amy_kwmap's
    rule — this check went stale once already, when the fonts gained
    Latin-1 and it was still hardcoding "> 126".
    """
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    fb = os.path.join(root, "surfer", "tools", "fontbake.c")
    try:
        src = open(fb, encoding="utf-8").read()
    except OSError:
        return None                      # no surfer checkout: skip the check
    m = re.search(r'#define\s+SURF_RANGE_BASE\s+((?:"[^"]*"\s*)+)', src)
    if not m:
        return None
    spec = "".join(re.findall(r'"([^"]*)"', m.group(1)))
    ok = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            ok.update(range(int(a), int(b) + 1))
        else:
            ok.add(int(part))

    # ...plus every emoji surfer bakes. A literal 🔥 in a string is fine
    # now and the lint must not call it a hole; one that is NOT in the
    # set still is, which is the whole point of reading the file.
    try:
        with open(os.path.join(root, "surfer", "assets", "emoji", "set.txt"),
                  encoding="utf-8") as f:
            for line in f:
                line = line.split("#")[0].split()
                if len(line) == 2:
                    ok.add(int(line[1], 16))
    except OSError:
        pass                                 # no set: base range only
    return ok


DRAWABLE = drawable()
def check_ascii(path, out):
    src = open(os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), path), encoding="utf-8").read()
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return
    # A docstring is for a reader of the source, not for the screen.
    docs = set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef,
                             ast.ClassDef)) and body:
            first = body[0]
            if isinstance(first, ast.Expr) and \
                    isinstance(first.value, ast.Constant) and \
                    isinstance(first.value.value, str):
                docs.add(id(first.value))
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Constant)
                and isinstance(node.value, str)) or id(node) in docs:
            continue
        if DRAWABLE is None:
            return
        # Still only ABOVE 126: a control character is a key code or an
        # escape (vt.py is full of them), never something drawn, and that
        # was true before the range widened and is true now.
        bad = sorted({c for c in node.value
                      if ord(c) > 126 and ord(c) not in DRAWABLE
                      and c != "\x7f"})
        if bad:
            out.append("%s:%d: %s in a string the fonts cannot draw: %r"
                       % (path, node.lineno, "".join(bad),
                          node.value.strip()[:50]))


def main():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    out = []
    files = 0
    for d in DIRS:
        p = os.path.join(root, d)
        if not os.path.isdir(p):
            continue
        for name in sorted(os.listdir(p)):
            if name.endswith(".py"):
                files += 1
                check(os.path.join(d, name), out)
                if d in ("apps", "python", "worldapps"):
                    check_ascii(os.path.join(d, name), out)
    for line in out:
        print(line)
    print("%d files, %d problem%s"
          % (files, len(out), "" if len(out) == 1 else "s"))
    return 1 if out else 0


if __name__ == "__main__":
    sys.exit(main())
