"""Has this disk actually survived a restart?

`durable()` — in both stores — tests the PATH: not under /tmp, so it is
meant to be a volume. That is the CONFIGURATION, and configuration is
the thing a deploy gets wrong. A volume that fails to mount leaves an
ordinary container directory at the same path, so the check passes, the
health endpoint says `durable: true`, and every deploy silently eats
the board — which is precisely the failure that check exists to make
visible. It cannot see it, because it is asking about a string.

This asks the empirical question, and the whole of it is a COUNTER: a
file in the directory holding how many times a store here has started.
On a real volume it climbs. On a disk that is thrown away it reads 1
for ever.

**ONE FOR EVER IS THE ALARM, and that is why it is a count rather than
a flag.** A "did anything survive?" boolean is false on a brand new
volume that is perfectly healthy, so it would have to be reported as a
third "unknown" state that nobody reads. A count needs no such state:
`boots: 1` on a service that has plainly been redeployed five times is
self-evidently wrong, and `boots: 47` is self-evidently fine.

Shared by both stores rather than written twice. They already carry a
`durable()` each, and this repo's manifest section is the standing
lesson about what two copies of one fact do next.

The file is plain text and hand-editable on purpose: it is operational
state, not data, and being able to reset it after moving a volume is
worth more than a format nobody can read.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

NAME = "volume.txt"


def _path(directory) -> Path:
    return Path(directory) / NAME


def read(directory) -> dict:
    """What the marker says, or a zero record if there is none."""
    out = {"boots": 0, "first": 0}
    try:
        with open(_path(directory)) as f:
            for line in f:
                key, _, val = line.partition("=")
                if key.strip() in out:
                    out[key.strip()] = int(val.strip() or 0)
    except (OSError, ValueError):
        # UNREADABLE IS THE SAME AS ABSENT. A half-written marker after a
        # crash would otherwise raise on every boot from here on, and a
        # store that will not start because its diagnostic is corrupt has
        # the diagnostic doing more damage than the fault it looks for.
        return {"boots": 0, "first": 0}
    return out


def note_boot(directory) -> dict:
    """Count this start, and answer with the record INCLUDING it.

    Written through a temporary file and renamed, so a crash halfway
    cannot leave a marker that reads as a fresh disk — which would be a
    false alarm about the one thing this exists to report truthfully.
    """
    rec = read(directory)
    rec["boots"] += 1
    if not rec["first"]:
        rec["first"] = int(time.time() * 1000)
    p = _path(directory)
    try:
        Path(directory).mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        with open(tmp, "w") as f:
            f.write("# how many times a store here has started, and when\n"
                    "# it first did. See server/volume.py -- `boots` stuck\n"
                    "# at 1 across real redeploys means this disk is not\n"
                    "# surviving them.\n"
                    "boots=%d\nfirst=%d\n" % (rec["boots"], rec["first"]))
        os.replace(tmp, p)
    except OSError:
        # A READ-ONLY DISK MUST NOT STOP THE SERVICE. This is a report
        # about storage, and refusing to boot over it would turn a
        # warning into the outage.
        pass
    return rec
