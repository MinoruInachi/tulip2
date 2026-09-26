# Scenarios from the walkthrough (tb.pdf), for tests/walk.py. Levels:
# 1 Greymoon, 3 King's Crown, 7 Excalibur, 10 Cheops' Curse, 12 The
# Guardian, 13 The Sentinel, 16 Ghost Town. Variant = (n-1)*4 + ABCD.
# ("@", v) moves to another stage of the land, ("@", (level, v)) to
# another land, state kept either way.
V = lambda s: (int(s[0]) - 1) * 4 + "ABCD".index(s[1])

WALK = [
    ("KING'S CROWN 1A: Zardoz scroll, TEN warps to 3D", 3, V("1A"),
     [("SPIRITS OF ZARDOZ", ["TEN"])]),
    ("KING'S CROWN 4D: the crown, then the King at the gate, YES", 3, V("4D"), [
        ("IN SEARCH OF THE KING'S CROWN", []),
        ("THE KING MEETS YOU AT THE GATE", ["YES"]),
    ]),
    ("GREYMOON: the Mad Hermit, 1C to 4C", 1, V("1C"), [
        ("YELLOW-EYED HERMIT", ["YES", "YES"]),
        ("THE TORCH?  GOOD CHOICE", ["YES"]),
        ("@", V("2C")),
        ("GET WINE", ["GET WINE"]),
        ("A YOUNG SHEPHERD GREETS YOU", ["BUSINESS", "WINE", "YES", "YES"]),
        ("IS HEARTS, SYMBOL OF BLOOD", ["YES", "BLOOD"]),
        ("@", V("3C")),
        ("STANDING ON A PILE OF RUBBLE", ["GET RUBBLE"]),
        ("STANDING ON A FRESH GRAVE", ["GET DIRT", "ME", "USE RUBBLE"]),
        ("SPADES, SYMBOL OF TOOLS AND DIRT", ["YES", "GRAVE-DIRT"]),
        ("@", V("4C")),
        ("TREASURE CHEST", ["OPEN CHEST", "BLUE CRYSTALS"]),
        ("THE SUIT IS DIAMONDS", ["YES", "DIAMOND"]),
        ("CALL IN THE SORCERESS", ["NO", "NO", "NO", "YOU"]),
    ]),
    ("GREYMOON 4A: chest, IRON PELLETS = invincible", 1, V("4A"),
     [("TREASURE CHEST", ["OPEN CHEST", "IRON PELLETS"])]),
    ("GREYMOON 4B: chest, GREEN PAPER = 2500", 1, V("4B"),
     [("TREASURE CHEST", ["OPEN CHEST", "GREEN PAPER"])]),
    ("SENTINEL 2A ankh, then GUARDIAN 2A scroll, 2C scepter", 13, V("2A"), [
        ("GET ANKH", ["GET ANKH"]),
        ("@", (12, V("2A"))),
        ("QUEST OF THE TWO LOCKS", []),
        ("@", V("2C")),
        ("A SMALL GOLDEN SCEPTER", ["GET SCEPTER"]),
    ]),
]

WALK += [
    ("GHOST TOWN: bury all four, 1500 at the last; the tar pit's word", 16, V("1C"), [
        (14, ["GET REMAINS"]),                     # Molly
        ("NAME MOLLY WHITMAN", ["BURY MOLLY"]),
        ("@", V("2C")),
        (16, ["GET REMAINS"]),                     # Ellen
        ("NAME ELLEN SELLECK", ["BURY ELLEN"]),
        ("@", V("3A")),
        (22, ["GET REMAINS"]),                     # Luke
        ("NAME LUKE SELLECK", ["BURY LUKE"]),
        ("@", V("3C")),
        (26, ["GET REMAINS"]),                     # Tom
        ("NAME TOM VERN", ["BURY TOM"]),
        ("@", V("4C")),
        ("A SMALL BOX SITS BEFORE YOU", [lambda G: G.item_strs.get(19, b"").decode()]),
        ("5000 CUBITS!!", []),
    ]),
    ("CHEOPS 3A with no scepter: turned back, then hurt and turned back", 10, V("3A"), [
        (1, []),
        ("@", (10, V("3A"))),
        (1, []),
    ]),
    ("GUARDIAN 2C scepter, SENTINEL 2A ankh, CHEOPS 3A entry, 4A altars", 12, V("2C"), [
        ("A SMALL GOLDEN SCEPTER", ["GET SCEPTER"]),
        ("@", (13, V("2A"))),
        ("GET ANKH", ["GET ANKH"]),
        ("@", (10, V("3A"))),
        (1, []),
        ("@", V("4A")),
        ("USE SCEPTER", ["USE SCEPTER"]),
        ("USE ANKH", ["USE ANKH"]),
        ("7500 CUBITS!!", []),                     # the golden mask
    ]),
]

WALK += [
    ("EXCALIBUR 1A: security door DEATH", 7, V("1A"), [("PASSWORD OR DIE", ["DEATH"])]),
    ("EXCALIBUR 2B: security door DESTROY", 7, V("2B"), [("PASSWORD OR DIE", ["DESTROY"])]),
    ("EXCALIBUR 3C: security door DECAY", 7, V("3C"), [("PASSWORD OR DIE", ["DECAY"])]),
    ("EXCALIBUR 4D: security door DECIMATE", 7, V("4D"), [("PASSWORD OR DIE", ["DECIMATE"])]),
    ("EXCALIBUR 1A: security door, wrong word", 7, V("1A"), [("PASSWORD OR DIE", ["DESTROY"])]),
    ("EXCALIBUR 1A: leave by the exit, the next visit's stage", 7, V("1A"), [
        ("BEFORE YOU REACH THE EXIT, THE CAPTAIN", []),
        (lambda G: sys_out("    next Excalibur stage: %s\n" % LABEL(G.visits.get(7, 0))), []),
    ]),
    ("EXCALIBUR 4D: wire, ring, crate pin, charm, Moore, phasers, exit", 7, V("4D"), [
        ("GET WIRE", ["GET WIRE"]),
        ("RING LODGED BETWEEN THE SEAT CUSHIONS", ["USE WIRE"]),
        ("AT THE SECURITY DOOR, YOU HEAR A WOMAN", ["USE RING"]),
        ("GET CRYSTALS", ["GET CRYSTALS"]),
        ("THE CRYSTAL TANKS ARE OPEN, AND EMPTY", ["USE CRYSTALS"]),
        ("CONTROL PINS", ["OPEN CRATE", "GET PIN"]),
        ("MOVING THIS ASIDE, YOU SEE A LOOSE PANEL", ["OPEN PANEL", "GET CHARM", "USE WIRE"]),
        ("I'M LOOKING FOR MY LUCKY RABBIT", ["YES"]),
        ("USE PIN", ["USE PIN", "USE PHASERS"]),
        ("BEFORE YOU REACH THE EXIT, THE CAPTAIN", []),
    ]),
]

import sys as _sys
def sys_out(s):
    _sys.stdout.write(s)
LABEL = lambda v: "%d%s" % (v // 4 + 1, "ABCD"[v % 4])

WALK += [
    ("EXCALIBUR entered at 1B: its setup should carry you on to 2B", 7, V("1B"),
     [(lambda G: sys_out("    now at %s %s\n" % (G.L.NAME, G.L.LABEL)), [])]),
    ("EXCALIBUR entered at 2C: on to 3C", 7, V("2C"),
     [(lambda G: sys_out("    now at %s %s\n" % (G.L.NAME, G.L.LABEL)), [])]),
    ("EXCALIBUR entered at 3D: on to 4D", 7, V("3D"),
     [(lambda G: sys_out("    now at %s %s\n" % (G.L.NAME, G.L.LABEL)), [])]),
]

def at_starbase_shields_down(G):
    """What the heading, the distress code and the Klingon terminals
    leave behind: the helm at Starbase-4 (item 7 = item 9) and the
    Klingon shields down (var 31)."""
    G.item_strs[7] = G.item_strs.get(9, b"")
    G.vars[31] = 1

def no_cheat(G):
    G.set_invincible(False)
    G.lives = 14

WALK += [
    ("EXCALIBUR 4D: crystals twice, charm to Moore, phasers, the captain", 7, V("4D"), [
        ("GET WIRE", ["GET WIRE"]),
        ("GET CRYSTALS", ["GET CRYSTALS"]),
        ("THE CRYSTAL TANKS ARE OPEN, AND EMPTY", ["USE CRYSTALS"]),
        ("GET CRYSTALS", ["GET CRYSTALS"]),
        ("CONTROL PINS", ["OPEN CRATE", "GET PIN"]),
        ("PASSWORD OR DIE", ["DECIMATE"]),
        ("MOVING THIS ASIDE, YOU SEE A LOOSE PANEL", ["OPEN PANEL", "GET CHARM", "USE WIRE"]),
        (24, ["YES"]),                       # back past the door: Lt. Moore
        (at_starbase_shields_down, []),
        ("USE PIN", ["USE PIN", "USE PHASERS"]),
        ("BEFORE YOU REACH THE EXIT, THE CAPTAIN", []),
    ]),
    ("EXCALIBUR 1A: charm to Moore, then phasers (no patch below 4D)", 7, V("1A"), [
        ("GET WIRE", ["GET WIRE"]),
        ("GET CRYSTALS", ["GET CRYSTALS"]),
        ("THE CRYSTAL TANKS ARE OPEN, AND EMPTY", ["USE CRYSTALS"]),
        ("CONTROL PINS", ["OPEN CRATE", "GET PIN"]),
        ("PASSWORD OR DIE", ["DEATH"]),
        ("MOVING THIS ASIDE, YOU SEE A LOOSE PANEL", ["OPEN PANEL", "GET CHARM"]),
        (24, ["YES"]),
        (at_starbase_shields_down, []),
        ("USE PIN", ["USE PIN", "USE PHASERS"]),
    ]),
    ("EXCALIBUR 4D: keep the charm, then phasers", 7, V("4D"), [
        ("GET CRYSTALS", ["GET CRYSTALS"]),
        ("THE CRYSTAL TANKS ARE OPEN, AND EMPTY", ["USE CRYSTALS"]),
        ("CONTROL PINS", ["OPEN CRATE", "GET PIN"]),
        ("PASSWORD OR DIE", ["DECIMATE"]),
        ("MOVING THIS ASIDE, YOU SEE A LOOSE PANEL", ["OPEN PANEL", "GET CHARM"]),
        (24, ["NO"]),
        (at_starbase_shields_down, []),
        ("USE PIN", ["USE PIN", "USE PHASERS"]),
    ]),
    ("CHEOPS 3A, no scepter, not invincible: second visit costs lives", 10, V("3A"), [
        (no_cheat, []),
        (1, []),
        ("@", (10, V("3A"))),
        (1, []),
    ]),
]

WALK += [
    ("SHADOWLAND 4D: the prize cell, the ghost artifact", 5, V("4D"), [(0, [])]),
    ("EXCALIBUR 4D: the firing pin's 999 holes, no right answer", 7, V("4D"), [
        ("GET WIRE", ["GET WIRE"]),
        ("999 NUMBERED WIRING HOLES", ["FIX PIN", "USE WIRE", "1"]),
        ("999 NUMBERED WIRING HOLES", ["FIX PIN", "USE WIRE", "500"]),
        ("999 NUMBERED WIRING HOLES", ["FIX PIN", "USE WIRE", "999"]),
    ]),
]

def all_lands_done(G):
    for k in range(9, 25):
        G.vars[k] = 0xFFFF          # every gate closed: "no longer exists"
    G.vars[6] = 0xFF
    G.vars[3] = 0                   # the hub's setup runs again
    G.tick_script(); G.end_script()
    sys_out("    var43 %d\n" % G.vars[43])

WALK += [
    ("THE END: every land closed, the journal", 0, 0, [
        (all_lands_done, []),
        (0, []),
    ]),
]
