#!/usr/bin/env python3
"""Placeholder fgflash_core hard macro (GDS + LEF) for the top-level flow.

usage: macro_stub.py [--width 554.4] [--height 203.84] [--out analog/build]

Draws only what the top level sees of the real macro, following the pin
convention the hardening flow expects (see flow/README.md):

  * PR_bndry (0/0) from (0, 0) to (W, H)
  * 118 logic pins on Metal2 at the TOP edge: 0.28 x 1.0 um, on the 0.56 um
    routing grid (x = 0.28 + k*0.56), pitch --pin-pitch, in blackbox order
  * UA0 / UA1 on Metal3 at the BOTTOM edge, 3.0 x 1.5 um, centred at
    --ua0-x / --ua1-x (defaults sit right above ua[0]/ua[1] when the macro
    is placed at x = 4.48 um, as for the real macro)
  * VGND / VDPWR / VAPWR: horizontal Metal3 straps spanning the macro width,
    one set near the bottom and one near the top edge; the top-level Metal4
    stripes cross them and drop Via3 arrays
  * a little internal Metal1/Metal2 so the abstract has obstructions
  * nothing on Metal4 / Metal5

Then writes the LEF with lef_from_gds.py (directions from flow/stub/fgflash_core.v).
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)

from gf180 import Cell, new_layout, snap, write  # noqa: E402
import lef_from_gds  # noqa: E402

TRACK0, PITCH = 0.28, 0.56  # Metal1-4 routing grid of the TT GF180 tiles

# logic pins along the top edge, left to right
LOGIC_PINS = (
    [f"WL[{i}]" for i in range(16)]
    + [f"CGS[{i}]" for i in range(16)]
    + [f"CS[{i}]" for i in range(16)]
    + [f"PRG[{i}]" for i in range(16)]
    + ["IOGND", "RDEN"]
    + [f"IREF[{i}]" for i in range(4)]
    + [f"CLMP[{i}]" for i in range(2)]
    + [f"SSEL[{i}]" for i in range(4)]
    + [f"USEL[{i}]" for i in range(4)]
    + ["DACD", "PEN", "PCLK", "PDIS"]
    + [f"ATEST[{i}]" for i in range(17)]
    + [f"DOUT[{i}]" for i in range(16)]
    + ["VCMP"]
)


def on_track(x):
    return snap(TRACK0 + round((x - TRACK0) / PITCH) * PITCH)


def build(w, h, pin_pitch, ua0_x, ua1_x, strap_w):
    ly = new_layout()
    c = Cell(ly, "fgflash_core")
    c.rect("PR_BNDRY", 0, 0, w, h)

    # logic pins: Metal2, top edge, centred on the macro
    n = len(LOGIC_PINS)
    span = (n - 1) * pin_pitch
    x0 = on_track(w / 2 - span / 2)
    pw, ph = 0.28, 1.0
    for i, name in enumerate(LOGIC_PINS):
        cx = snap(x0 + i * pin_pitch)
        c.pin("M2", name, cx - pw / 2, h - ph, cx + pw / 2, h)
        c.rect("M2", cx - pw / 2, h - 6.0, cx + pw / 2, h)  # internal wire stub
    assert x0 - pw / 2 > 1.0 and x0 + span + pw / 2 < w - 1.0, "pins do not fit"

    # analog pins: Metal3, bottom edge
    for name, cx in (("UA0", ua0_x), ("UA1", ua1_x)):
        c.pin("M3", name, cx - 1.5, 0.0, cx + 1.5, 1.5)
        c.rect("M2", cx - 1.5, 0.0, cx + 1.5, 1.5)  # landing on M2 inside
        c.via_row("V2", cx - 1.3, cx + 1.3, 0.75)

    # power straps: Metal3, full width minus 1 um each side
    g = 2.0
    y = 8.0
    for net in ("VGND", "VDPWR", "VAPWR"):
        c.pin("M3", net, 1.0, y, w - 1.0, y + strap_w)
        y += strap_w + g
    y = h - 8.0
    for net in ("VGND", "VDPWR", "VAPWR"):
        c.pin("M3", net, 1.0, y - strap_w, w - 1.0, y)
        y -= strap_w + g

    # token internal metal (array area)
    c.rect("M1", 20.0, 50.0, w - 20.0, 52.0)
    return ly


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--width", type=float, default=554.4)
    ap.add_argument("--height", type=float, default=203.84)
    ap.add_argument("--pin-pitch", type=float, default=2.24)
    ap.add_argument("--ua0-x", type=float, default=304.92, help="UA0 centre, macro coords")
    ap.add_argument("--ua1-x", type=float, default=261.24, help="UA1 centre, macro coords")
    ap.add_argument("--strap-width", type=float, default=5.0)
    ap.add_argument("--out", default=os.path.join(REPO, "analog", "build"))
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    gds = os.path.join(a.out, "fgflash_core.gds")
    lef = os.path.join(a.out, "fgflash_core.lef")
    ly = build(a.width, a.height, a.pin_pitch, a.ua0_x, a.ua1_x, a.strap_width)
    write(ly, gds)
    print(f"wrote {gds}")
    lef_from_gds.write_lef(gds, lef, "fgflash_core", os.path.join(REPO, "flow", "stub", "fgflash_core.v"))


if __name__ == "__main__":
    main()
