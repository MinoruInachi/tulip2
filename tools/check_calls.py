"""Call a function with the wrong number of arguments and Python only
finds out when the line runs — which for a touch handler can be months
after you shipped it.

That is what happened to rally: `say()` lost its second line, three call
sites kept passing one, and two of the three only fire on a card you
cannot play. The app crashed on a tap.

So this reads every .py in apps/, python/ and tools/ with the ast module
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
import os
import sys

DIRS = ("apps", "python", "tools")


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


# Characters a string may contain and still be drawable. Every font in
# surfer's registry is a bitmap or an AA bake of PRINTABLE ASCII, so
# anything above 126 comes out as a hole — friend printed "copied
# parallax into myship/ ? it is yours to change", because the em dash it
# was written with is not in the atlas.
#
# DEL is the exception and is deliberate: pye and vt.py carry \x7f as a
# key code, never as something to draw.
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
        bad = sorted({c for c in node.value if ord(c) > 126 and c != "\x7f"})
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
                if d in ("apps", "python"):
                    check_ascii(os.path.join(d, name), out)
    for line in out:
        print(line)
    print("%d files, %d problem%s"
          % (files, len(out), "" if len(out) == 1 else "s"))
    return 1 if out else 0


if __name__ == "__main__":
    sys.exit(main())
