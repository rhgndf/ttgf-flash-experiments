"""Single-poly floating-gate flash bitcell and array for GF180MCU-D.

Cell (one bit), all thin-oxide (3.3 V, 8 nm) devices, no Dualgate:

    CG  -||- FG          control gate: FG plate over P+ COMP in the row's CG n-well
    EG  -||- FG          tunnel cap:   FG stem over a COMP strip in the shared EG n-well
                         variant "p": P+ strip (PMOS-like, P+ poly FG emitter)
                         variant "n": N+ strip (n-well varactor, N+ poly FG emitter,
                         lower FN barrier -> faster erase at lower EG voltage)
    BL --[ FG ]--+--[ WL ]-- SL      read NMOS (gate = FG) + select NMOS (gate = WL)

Program: CHE in the read NMOS (CG ~5 V, BL ~5 V, WL on).
Erase:   Fowler-Nordheim from FG to EG (EG pumped to 6..9 V, CG = 0); rows whose
         CG is held at 5 V are inhibited.
Read:    CG = VREAD, WL on, BL clamped low, cell current vs reference.

Geometry: a "row unit" spans y = 0 (EG n-well centre line, mirror axis) to y = PY
(half the CG-to-CG n-well gap above the CG well). Two columns are mirrored about
x = PX so they share the SL contact; BL and SL run vertically on Metal2; CG, WL
and EG run horizontally on Metal1.
"""
from dataclasses import dataclass

from gf180 import Cell, R, snap


@dataclass
class P:
    px: float = 1.70          # column pitch
    l_fg: float = 0.30        # read transistor L (FG stem width)
    l_sel: float = 0.28       # select transistor L
    w: float = 0.50           # read/select channel width
    h_cg: float = 2.40        # CG COMP height (coupling cap W)
    h_t: float = 0.45         # tunnel COMP height (tunnel cap W)
    island: float = 0.52      # P+ island between FG plates (holds a contact)
    eg_sp: float = 1.20       # EG n-well (up to ~15 V) to NMOS active: wider than
                              # the 3.3 V rule (0.43) against punch-through

    # derived ------------------------------------------------------------------
    def __post_init__(self):
        s = self
        s.eg_c0 = 0.34                       # EG COMP bottom (half of 0.68 gap)
        s.eg_c1 = s.eg_c0 + s.h_t            # EG COMP top
        s.eg_nw1 = s.eg_c1 + R["nw_enc_pcomp_lv"]
        s.act0 = s.eg_nw1 + s.eg_sp         # NMOS active bottom
        s.act1 = s.act0 + s.w
        s.sel_pad0 = s.act1 + R["poly_endcap"]   # SEL contact pad
        s.sel_pad1 = s.sel_pad0 + R["co"] + 2 * R["co_enc_poly"]
        s.cg_c0 = snap(s.sel_pad1 + R["poly_sp"] + R["poly_endcap"])
        s.cg_c1 = s.cg_c0 + s.h_cg
        s.cg_nw0 = s.cg_c0 - R["nw_enc_pcomp_lv"]
        s.cg_nw1 = s.cg_c1 + R["nw_enc_pcomp_lv"]
        s.py = snap(s.cg_nw1 + R["nw_sp_lv"] / 2)
        assert s.cg_nw0 - s.act1 >= R["nw_ncomp_lv"] - 1e-9
        # x positions inside the left half (0..px) of a column pair
        s.a0 = 0.18                          # active start (0.36 gap between pairs)
        s.bl_x = s.a0 + R["co_enc_comp"] + R["co"] / 2
        s.fg0 = s.bl_x + R["co"] / 2 + R["co_gate"]
        s.fg1 = s.fg0 + s.l_fg
        s.sel0 = s.fg1 + R["poly_sp"]
        s.sel1 = s.sel0 + s.l_sel
        s.sl_x = s.px                        # shared source contact (pair centre)
        assert s.sl_x - R["co"] / 2 - R["co_gate"] >= s.sel1 - 1e-9, "px too small"
        s.plate0 = s.island / 2
        s.plate1 = s.px - s.island / 2
        s.pad_x0 = s.sel0                    # SEL pad keeps poly_sp from FG stem
        s.pad_x1 = s.sel0 + R["co"] + 2 * R["co_enc_poly"]
        s.np_lo = s.act0 - 0.45              # N+/P+ implant boundaries
        s.np_hi = s.cg_c0 - 0.40


def half_cell(c: Cell, p: P, x0: float, flip: bool):
    """Draw the per-bit shapes of one column (left half, or mirrored right half)."""

    def X(a, b):  # map local x interval to absolute, mirrored for the right half
        if not flip:
            return x0 + a, x0 + b
        return x0 + 2 * p.px - b, x0 + 2 * p.px - a

    # FG: stem from below the tunnel COMP up into the CG plate
    fx0, fx1 = X(p.fg0, p.fg1)
    c.rect("POLY", fx0, p.eg_c0 - R["poly_endcap"], fx1, p.cg_c0 - R["poly_endcap"])
    px0, px1 = X(p.plate0, p.plate1)
    c.rect("POLY", px0, p.cg_c0 - R["poly_endcap"], px1, p.cg_c1 + R["poly_endcap"])
    # select gate stem + contact pad
    sx0, sx1 = X(p.sel0, p.sel1)
    c.rect("POLY", sx0, p.act0 - R["poly_endcap"], sx1, p.sel_pad0)
    qx0, qx1 = X(p.pad_x0, p.pad_x1)
    c.rect("POLY", qx0, p.sel_pad0, qx1, p.sel_pad1)
    c.contact((qx0 + qx1) / 2, (p.sel_pad0 + p.sel_pad1) / 2, m1=False)
    # BL contact + via to the Metal2 bit line
    bx = X(p.bl_x, p.bl_x)[0]
    ay = (p.act0 + p.act1) / 2
    c.contact(bx, ay, m1=False)
    c.rect_c("M1", bx, ay, 0.38, 0.38)
    c.rect_c("V1", bx, ay, 0.26, 0.26)


def row_unit(ly, p: P, tun="p", name=None):
    """Two bits (one column pair) of one row, y in [0, PY]. tun = tunnel variant."""
    c = Cell(ly, name or f"fg_pair_{tun}")
    W = 2 * p.px
    half_cell(c, p, 0.0, False)
    half_cell(c, p, 0.0, True)

    # NMOS active shared by both bits, N+ implant
    c.rect("COMP", p.a0, p.act0, W - p.a0, p.act1)
    c.rect("NPLUS", 0, p.np_lo, W, p.np_hi)
    ay = (p.act0 + p.act1) / 2
    # SL contact at the pair centre
    c.contact(p.sl_x, ay, m1=False)
    c.rect_c("M1", p.sl_x, ay, 0.38, 0.38)
    c.rect_c("V1", p.sl_x, ay, 0.26, 0.26)

    # tunnel (EG) COMP strip, P+ implant, island contacts at x=0 and x=px
    c.rect("COMP", 0, p.eg_c0, W, p.eg_c1)
    c.rect("PPLUS" if tun == "p" else "NPLUS", 0, 0, W, p.np_lo)
    c.rect("NWELL", 0, 0, W, p.eg_nw1)
    ey = (p.eg_c0 + p.eg_c1) / 2
    for x in (0.0, p.px):
        c.rect_c("CONT", x, ey, R["co"], R["co"])
    c.rect("M1", 0, ey - 0.17, W, ey + 0.17)            # EG line

    # control gate COMP strip, P+ implant, n-well, island contacts
    c.rect("COMP", 0, p.cg_c0, W, p.cg_c1)
    c.rect("PPLUS", 0, p.np_hi, W, p.py)
    c.rect("NWELL", 0, p.cg_nw0, W, p.cg_nw1)
    cy = (p.cg_c0 + p.cg_c1) / 2
    for x in (0.0, p.px):
        c.rect_c("CONT", x, cy, R["co"], R["co"])
    c.rect("M1", 0, cy - 0.17, W, cy + 0.17)            # CG line

    # word line on Metal1 over the select pads
    wy = (p.sel_pad0 + p.sel_pad1) / 2
    c.rect("M1", 0, wy - 0.17, W, wy + 0.17)

    # bit lines and source line on Metal2 (full height so they abut)
    for x in (p.bl_x, 2 * p.px - p.bl_x):
        c.rect("M2", x - 0.15, 0, x + 0.15, p.py)
    c.rect("M2", p.sl_x - 0.19, 0, p.sl_x + 0.19, p.py)
    return c


def quad(ly, p: P, unit, name):
    """2 columns x 2 rows: unit mirrored about the shared EG n-well axis."""
    c = Cell(ly, name)
    c.place(unit, 0, 0)
    c.place(unit, 0, 0, mirror_x=True)
    return c


def strap_unit(ly, p: P, ws=2.0, left=True, right=True, tun="p", name=None):
    """Tap column for one row unit: n-well taps for CG/EG, substrate tap, VSS M2.

    `left`/`right` say whether a bit pair abuts that side (then the P+ island
    and its contact at the shared boundary are completed here)."""
    c = Cell(ly, name or f"fg_strap_{tun}{int(left)}{int(right)}")
    ey = (p.eg_c0 + p.eg_c1) / 2
    cy = (p.cg_c0 + p.cg_c1) / 2
    ay = (p.act0 + p.act1) / 2
    wy = (p.sel_pad0 + p.sel_pad1) / 2
    stub = p.island / 2
    # wells continue through the strap
    c.rect("NWELL", 0, 0, ws, p.eg_nw1)
    c.rect("NWELL", 0, p.cg_nw0, ws, p.cg_nw1)
    t0, t1 = 0.62, ws - 0.62            # tap COMP x range
    for (c0, c1, yline) in ((p.eg_c0, p.eg_c1, ey), (p.cg_c0, p.cg_c1, cy)):
        if left:
            c.rect("COMP", 0, c0, stub, c1)
            c.rect_c("CONT", 0, yline, R["co"], R["co"])
        if right:
            c.rect("COMP", ws - stub, c0, ws, c1)
        # N+ well tap
        c.rect("COMP", t0, c0, t1, c1)
        c.contact_row(t0 + 0.07, t1 - 0.07, yline, m1=False)
    # implants: P+ everywhere (stubs, substrate tap) except N+ over the well taps
    np0, np1 = t0 - 0.2, t1 + 0.2
    for (y0, y1) in ((0, p.np_lo), (p.np_hi, p.py)):
        if y0 == 0 and tun == "n":        # n-variant EG band is N+ throughout
            c.rect("NPLUS", 0, y0, ws, y1)
            continue
        c.rect("NPLUS", np0, y0, np1, y1)
        c.rect("PPLUS", 0, y0, np0, y1)
        c.rect("PPLUS", np1, y0, ws, y1)
    c.rect("PPLUS", 0, p.np_lo, ws, p.np_hi)
    # substrate tap in the NMOS band
    c.rect("COMP", t0, p.act0, t1, p.act1)
    c.contact_row(t0 + 0.07, t1 - 0.07, ay, m1=False)
    c.rect("M1", t0, ay - 0.17, t1, ay + 0.17)
    c.via_row("V1", t0, t1, ay, lo="M1", hi="M2")
    c.rect("M2", ws / 2 - 0.3, 0, ws / 2 + 0.3, p.py)   # VSS strap
    # horizontal M1 lines continue
    for y in (ey, cy, wy):
        c.rect("M1", 0, y - 0.17, ws, y + 0.17)
    return c


def array(ly, p: P, rows, cols, strap_every=8, ws=2.0, tun=None, name="fg_array"):
    """rows x cols bits. rows must be even, cols a multiple of 2*strap_every.
    tun: tunnel variant per row pair (string of "p"/"n", default all "p").

    Returns (cell, info) where info has the x of every bit line and the y of
    every row's CG/WL/EG lines (relative to the array origin at the bottom-left).
    """
    assert rows % 2 == 0 and cols % (2 * strap_every) == 0
    nq = rows // 2
    tun = tun or "p" * nq
    assert len(tun) == nq
    parts = {}
    for t in set(tun):
        parts[t] = dict(
            q=quad(ly, p, row_unit(ly, p, t), f"fg_quad_{t}"),
            mid=quad(ly, p, strap_unit(ly, p, ws, True, True, t), f"fg_strap_q{t}11"),
            l=quad(ly, p, strap_unit(ly, p, ws, False, True, t), f"fg_strap_q{t}01"),
            r=quad(ly, p, strap_unit(ly, p, ws, True, False, t), f"fg_strap_q{t}10"))
    c = Cell(ly, name)
    npairs = cols // 2
    nseg = npairs // strap_every
    x = 0.0
    bl_x, vss_x = [], []
    for s in range(nseg + 1):
        kind = "l" if s == 0 else ("r" if s == nseg else "mid")
        for qi, t in enumerate(tun):     # quad origin is its EG axis
            c.place(parts[t][kind], x, p.py + qi * 2 * p.py)
        vss_x.append(x + ws / 2)
        x += ws
        if s == nseg:
            break
        for qi, t in enumerate(tun):
            c.place_array(parts[t]["q"], x, p.py + qi * 2 * p.py, strap_every, 1,
                          2 * p.px, 2 * p.py)
        for k in range(strap_every):
            bl_x += [x + 2 * k * p.px + p.bl_x, x + 2 * k * p.px + 2 * p.px - p.bl_x]
        x += strap_every * 2 * p.px
    qy0 = p.py
    rows_y = []
    for r in range(rows):
        axis = qy0 + (r // 2) * 2 * p.py
        sgn = 1 if r % 2 else -1     # even rows are the mirrored (lower) unit
        f = lambda v: axis + sgn * v
        rows_y.append(dict(
            cg=f((p.cg_c0 + p.cg_c1) / 2),
            wl=f((p.sel_pad0 + p.sel_pad1) / 2),
            eg=f((p.eg_c0 + p.eg_c1) / 2),
        ))
    info = dict(width=x, height=rows * p.py, bl_x=bl_x, vss_x=vss_x, rows=rows_y,
                sl_x=[b + (p.px - p.bl_x) for b in bl_x[0::2]])
    return c, info


def label_array(c: Cell, p: P, info, rows, cols):
    """Pin labels on the array edges (for LVS and for the macro assembler)."""
    for r, y in enumerate(info["rows"]):
        for key, name in (("cg", f"CG{r}"), ("wl", f"WL{r}"), ("eg", f"EG{r}")):
            c.rect("M1_LBL", 0.0, y[key] - 0.17, 0.4, y[key] + 0.17)
            c.label("M1_LBL", name, 0.2, y[key])
    for i, x in enumerate(info["bl_x"]):
        c.rect("M2_LBL", x - 0.15, 0, x + 0.15, 0.4)
        c.label("M2_LBL", f"BL{i}", x, 0.2)
    for i, x in enumerate(info["sl_x"]):
        c.rect("M2_LBL", x - 0.19, 0, x + 0.19, 0.4)
        c.label("M2_LBL", f"SL{i}", x, 0.2)
    for x in info["vss_x"]:
        c.rect("M2_LBL", x - 0.3, 0, x + 0.3, 0.4)
        c.label("M2_LBL", "VSS", x, 0.2)


def array_netlist(p: P, rows, cols, tun=None, name="fg_array"):
    """Reference SPICE netlist of the array, for LVS. The n-variant tunnel
    varactor (N+ poly over N+ in n-well, no MOS-cap marker) is not an extracted
    device, so it does not appear here."""
    tun = tun or "p" * (rows // 2)
    pins = ([f"CG{r}" for r in range(rows)] + [f"WL{r}" for r in range(rows)]
            + [f"EG{r}" for r in range(rows)] + [f"BL{c}" for c in range(cols)]
            + [f"SL{k}" for k in range(cols // 2)] + ["VSS"])
    L = [f".SUBCKT {name} " + " ".join(pins)]
    wp = p.plate1 - p.plate0
    for r in range(rows):
        eg = f"EG{r - r % 2}"   # the two rows sharing an EG n-well are one net
        for c in range(cols):
            fg, x = f"fg_{r}_{c}", f"x_{r}_{c}"
            L.append(f"Mrd_{r}_{c} BL{c} {fg} {x} VSS nfet_03v3 W={p.w}u L={p.l_fg}u")
            L.append(f"Msl_{r}_{c} {x} WL{r} SL{c // 2} VSS nfet_03v3 W={p.w}u L={p.l_sel}u")
            L.append(f"Mcg_{r}_{c} CG{r} {fg} CG{r} CG{r} pfet_03v3 W={p.h_cg}u L={wp:.3f}u")
            if tun[r // 2] == "p":
                L.append(f"Meg_{r}_{c} {eg} {fg} {eg} {eg} pfet_03v3 W={p.h_t}u L={p.l_fg}u")
    L.append(".ENDS")
    return "\n".join(L) + "\n"
