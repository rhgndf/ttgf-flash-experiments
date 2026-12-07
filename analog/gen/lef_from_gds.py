#!/usr/bin/env python3
"""Abstract (LEF) generator for a GF180MCU-D hard macro, derived from its GDS.

usage: lef_from_gds.py <macro.gds> [-c CELL] [-v blackbox.v] [-o out.lef]
                       [--gate-area 0.15] [--obs hide|exact]

What it reads from the GDS (top cell only, subcells are ignored for pins):
  * size      : the PR_bndry (0/0) shape of the top cell; it must start at (0, 0).
                Falls back to the cell bounding box (with a warning).
  * pins      : every text label on a pin-label layer (Metal1..Metal4_Label =
                34/10, 36/10, 42/10, 46/10). The pin geometry is the label-layer
                polygon(s) containing the text origin (decomposed into
                rectangles). If there is none, the drawn-metal polygon under the
                text is used. A name may be labelled several times (e.g. one
                label per power strap); all shapes go into one PORT.
  * obstructions: for every metal layer the macro draws on, either
       hide  (default) the whole macro area minus the pins (bloated by the
             layer spacing), i.e. the top level never routes over the macro on
             that layer; or
       exact the drawn shapes themselves (bloated by the spacing), minus pins.
    Metal4 is always written 'exact' so that a macro without Metal4 leaves
    Metal4 completely free for the top-level power stripes.

Pin directions come from the Verilog blackbox (-v, `input/output/inout`
declarations, preprocessor lines ignored so `ifdef USE_POWER_PINS ports count).
USE POWER / GROUND is derived from the names (VDPWR/VAPWR/VPWR/VDD...,
VGND/VSS/GND). Every port of the blackbox must have a pin in the GDS; extra GDS
labels are reported and skipped.

ANTENNAGATEAREA (--gate-area, um^2) is written on every input pin so that the
top-level antenna repair protects the macro gates; use 0 to omit it.
"""
import argparse
import os
import re
import sys

import klayout.db as db

# (drawing, label) GDS layers per LEF routing layer, and min spacing (um)
METALS = {
    "Metal1": ((34, 0), (34, 10), 0.23),
    "Metal2": ((36, 0), (36, 10), 0.28),
    "Metal3": ((42, 0), (42, 10), 0.28),
    "Metal4": ((46, 0), (46, 10), 0.28),
}
WIDE_SP = 0.30      # M1.2b/M2.2b/M3.2b: spacing to metal wider than 10 um
FORBIDDEN = {"Metal5": [(81, 0), (81, 10)]}
PR_BNDRY = (0, 0)

POWER_NAMES = {"VDPWR", "VAPWR", "VPWR", "VDD", "VCC", "VDDA", "VAA"}
GROUND_NAMES = {"VGND", "VSS", "GND", "VSSA"}


def parse_blackbox(path, module=None):
    """Return {bit_name: direction} and the module name from a Verilog blackbox."""
    text = open(path).read()
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"//[^\n]*", "", text)
    text = "\n".join(l for l in text.splitlines() if not l.strip().startswith("`"))
    mods = list(re.finditer(r"\bmodule\s+(\w+)(.*?)\bendmodule\b", text, flags=re.S))
    if module:
        mods = [m for m in mods if m.group(1) == module]
    if not mods:
        raise SystemExit(f"{path}: module {module or '(any)'} not found")
    name, body = mods[0].group(1), mods[0].group(2)
    dirs = {}
    decl = re.compile(
        r"\b(input|output|inout)\b\s*(?:wire|reg|logic|tri)?\s*(?:signed\s*)?"
        r"(\[\s*(\d+)\s*:\s*(\d+)\s*\])?\s*([\w\s,]+?)(?=[;)]|\b(?:input|output|inout)\b)",
        flags=re.S,
    )
    lefdir = {"input": "INPUT", "output": "OUTPUT", "inout": "INOUT"}
    for m in decl.finditer(body):
        d, rng, msb, lsb, names = m.groups()
        for n in [x.strip() for x in names.split(",")]:
            if not n:
                continue
            if rng:
                lo, hi = sorted((int(msb), int(lsb)))
                for i in range(lo, hi + 1):
                    dirs[f"{n}[{i}]"] = lefdir[d]
            else:
                dirs[n] = lefdir[d]
    return name, dirs


# the macro's blackbox: pin names, directions and the order of the logic pins
MACRO_BB = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "flow", "stub", "fgflash_core.v")


def logic_pins(path=MACRO_BB):
    """The input/output (not inout) pins of a blackbox, in declaration order."""
    return [n for n, d in parse_blackbox(path)[1].items() if d != "INOUT"]


def pin_use(name):
    base = re.sub(r"\[\d+\]$", "", name)
    if base in POWER_NAMES:
        return "POWER"
    if base in GROUND_NAMES:
        return "GROUND"
    return "SIGNAL"


def natural_key(name):
    m = re.match(r"(.*?)\[(\d+)\]$", name)
    return (m.group(1), int(m.group(2))) if m else (name, -1)


def rects(region):
    """Manhattan region -> list of db.Box (non-overlapping)."""
    out = []
    for p in region.merged().decompose_trapezoids_to_region().each():
        b = p.bbox()
        if p.area() != b.area():
            raise SystemExit(f"non-Manhattan shape in pin/obstruction geometry: {p}")
        out.append(b)
    return out


def extract(gds, cell_name=None):
    ly = db.Layout()
    ly.read(gds)
    if cell_name:
        top = ly.cell(cell_name)
        if top is None:
            raise SystemExit(f"{gds}: cell {cell_name} not found")
    else:
        tops = ly.top_cells()
        if len(tops) != 1:
            raise SystemExit(f"{gds}: {len(tops)} top cells, pass -c")
        top = tops[0]
    dbu = ly.dbu

    for lname, lds in FORBIDDEN.items():
        for ln, dt in lds:
            li = ly.find_layer(ln, dt)
            if li is not None and not db.Region(top.begin_shapes_rec(li)).is_empty():
                raise SystemExit(f"{gds}: forbidden layer {lname} ({ln}/{dt}) used")

    # size from PR boundary
    li = ly.find_layer(*PR_BNDRY)
    bnd = db.Region(top.shapes(li)) if li is not None else db.Region()
    if bnd.is_empty():
        box = top.bbox()
        print(f"WARNING: no PR_bndry in {top.name}, using bbox {box}", file=sys.stderr)
    else:
        box = bnd.bbox()
    if box.left != 0 or box.bottom != 0:
        raise SystemExit(f"{top.name}: boundary must start at (0,0), got {box}")
    allbox = top.bbox()
    if not box.contains(allbox.p1) or not box.contains(allbox.p2):
        print(f"WARNING: shapes outside the PR boundary: bbox {allbox} vs {box}", file=sys.stderr)

    pins = {}  # name -> {layer: Region}
    drawn = {}
    drawn_m = {}
    for lname, (dr, lb, _sp) in METALS.items():
        li_d = ly.find_layer(*dr)
        li_l = ly.find_layer(*lb)
        drawn[lname] = db.Region(top.begin_shapes_rec(li_d)) if li_d is not None else db.Region()
        drawn_m[lname] = drawn[lname].merged()
        if li_l is None:
            continue
        lbl_polys = db.Region(top.shapes(li_l)).merged()
        for s in top.shapes(li_l).each():
            if not s.is_text():
                continue
            t = s.text
            pt = db.Point(t.x, t.y)
            probe = db.Region(db.Box(pt.x - 1, pt.y - 1, pt.x + 1, pt.y + 1))
            hit = lbl_polys.interacting(probe)
            if hit.is_empty():
                hit = drawn_m[lname].interacting(probe)
                if not hit.is_empty():
                    print(f"WARNING: pin {t.string} on {lname}: no label-layer shape, "
                          f"using drawn metal", file=sys.stderr)
            if hit.is_empty():
                print(f"WARNING: label {t.string} on {lname} at ({t.x*dbu},{t.y*dbu}) "
                      f"has no shape under it, skipped", file=sys.stderr)
                continue
            pins.setdefault(t.string, {}).setdefault(lname, db.Region())
            pins[t.string][lname] += hit
    # NB: the regions reference `ly` lazily, so the caller must keep it alive
    return ly, top.name, box, dbu, pins, drawn


def fmt(v):
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return s if s not in ("-0", "") else "0"


def write_lef(gds, out, cell=None, blackbox=None, gate_area=0.15, obs_mode="hide"):
    ly, name, box, dbu, pins, drawn = extract(gds, cell)
    dirs = {}
    if blackbox:
        bb_name, dirs = parse_blackbox(blackbox, name)
        missing = [p for p in dirs if p not in pins]
        if missing:
            raise SystemExit(f"pins of {bb_name} missing in {gds}: {', '.join(sorted(missing, key=natural_key))}")
        extra = [p for p in pins if p not in dirs]
        for p in extra:
            print(f"WARNING: GDS label {p} is not a port of {bb_name}, skipped", file=sys.stderr)
            del pins[p]

    def um(v):
        return fmt(v * dbu)

    L = []
    L += ["VERSION 5.7 ;", 'NOWIREEXTENSIONATPIN ON ;', 'DIVIDERCHAR "/" ;', 'BUSBITCHARS "[]" ;']
    L += [f"MACRO {name}", "  CLASS BLOCK ;", f"  FOREIGN {name} ;", "  ORIGIN 0 0 ;",
          f"  SIZE {um(box.width())} BY {um(box.height())} ;", "  SYMMETRY X Y ;"]
    for pname in sorted(pins, key=natural_key):
        use = pin_use(pname)
        d = dirs.get(pname, "INOUT" if use != "SIGNAL" else "INPUT")
        L.append(f"  PIN {pname}")
        L.append(f"    DIRECTION {d} ;")
        L.append(f"    USE {use} ;")
        if use == "SIGNAL" and d == "INPUT" and gate_area > 0:
            L.append(f"    ANTENNAGATEAREA {fmt(gate_area)} ;")
        if use != "SIGNAL":
            L.append("    SHAPE ABUTMENT ;")
        L.append("    PORT")
        for lname in METALS:
            if lname not in pins[pname]:
                continue
            L.append(f"      LAYER {lname} ;")
            for b in rects(pins[pname][lname]):
                L.append(f"        RECT {um(b.left)} {um(b.bottom)} {um(b.right)} {um(b.top)} ;")
        L.append("    END")
        L.append(f"  END {pname}")

    # obstructions
    obs_lines = []
    full = db.Region(box)
    for lname, (_dr, _lb, sp) in METALS.items():
        if drawn[lname].is_empty():
            continue
        pin_r = db.Region()
        for p in pins.values():
            if lname in p:
                pin_r += p[lname]
        if obs_mode == "hide" and lname != "Metal4":
            # the blanket OBS is wide metal: keep the >10 um-wide spacing (0.30)
            obs = full - pin_r.sized(int(round(max(sp, WIDE_SP) / dbu)))
        else:
            keep_out = pin_r.sized(int(round(sp / dbu)))
            obs = (drawn[lname] - pin_r).sized(int(round(sp / dbu))) - keep_out
            obs &= full
        rs = rects(obs)
        if rs:
            obs_lines.append(f"    LAYER {lname} ;")
            for b in rs:
                obs_lines.append(f"      RECT {um(b.left)} {um(b.bottom)} {um(b.right)} {um(b.top)} ;")
    if obs_lines:
        L += ["  OBS"] + obs_lines + ["  END"]
    L += [f"END {name}", "END LIBRARY", ""]
    with open(out, "w") as f:
        f.write("\n".join(L))
    npins = len(pins)
    print(f"wrote {out}: {name} {um(box.width())} x {um(box.height())} um, {npins} pins")
    return name


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("gds")
    ap.add_argument("-c", "--cell")
    ap.add_argument("-v", "--verilog", help="Verilog blackbox of the macro (pin directions)")
    ap.add_argument("-o", "--out")
    ap.add_argument("--gate-area", type=float, default=0.15)
    ap.add_argument("--obs", choices=["hide", "exact"], default="hide")
    a = ap.parse_args()
    out = a.out or os.path.splitext(a.gds)[0] + ".lef"
    write_lef(a.gds, out, a.cell, a.verilog, a.gate_area, a.obs)
