#!/usr/bin/env python3
"""Put the README's "What's new" table into the web build's FAQ page.

    python3 tools/web_faq.py build/web/faq.html

The table lives in README.md and nowhere else; this renders it where
faq.html has its marker. Run by `make web`. Stdlib only.
"""
import html
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HEADING = "## What's new since the first Tulip"
MARK = "<!-- differences -->"


def inline(s):
    s = html.escape(s.strip(), quote=False)
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    return re.sub(r"\[(.+?)\]\((https?://[^)]+)\)", r'<a href="\2">\1</a>', s)


def table():
    with open(os.path.join(ROOT, "README.md"), encoding="utf-8") as f:
        md = f.read()
    if HEADING not in md:
        sys.exit("web_faq: README.md has no %r" % HEADING)
    rows = []
    for line in md.split(HEADING, 1)[1].splitlines():
        if line.startswith("|"):
            rows.append([inline(c) for c in line.strip().strip("|").split("|")])
        elif rows:
            break
    if len(rows) < 3:
        sys.exit("web_faq: no table under %r" % HEADING)
    out = ["<tr>%s</tr>" % "".join("<th>%s</th>" % c for c in rows[0])]
    out += ["<tr>%s</tr>" % "".join("<td>%s</td>" % c for c in r)
            for r in rows[2:]]             # rows[1] is the |---| line
    return '<div class="wide"><table>\n%s\n</table></div>' % "\n".join(out)


def main(path):
    with open(path, encoding="utf-8") as f:
        page = f.read()
    if MARK not in page:
        sys.exit("web_faq: %s has no %s" % (path, MARK))
    with open(path, "w", encoding="utf-8") as f:
        f.write(page.replace(MARK, table()))


if __name__ == "__main__":
    main(sys.argv[1])
