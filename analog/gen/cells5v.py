"""5 V periphery cells: level shifter + CG row driver.

All cells use the same 6.72 um row template (equal to the bitcell row pitch):

    y 6.00..6.72  VAPWR rail (M1) over the n-well tap
    y 3.70..      PMOS (n-well from y = 3.10)
    y 2.92..3.28  gate contacts of shared N/P poly fingers
    y 1.00..2.50  NMOS
    y 0.00..0.60  VSS rail (M1) over the substrate tap

Level shifter (3.3 V -> VAPWR), pass-gate input so no 3.3 V inverter is needed:
    MN1 OB <- IN (gate) ; MN2 O <- IN (source), gate = VDPWR ; MP1/MP2 cross-coupled.
    O follows IN with a 0/VAPWR swing, OB is its complement.
"""
from bitcell import P
from devices import mos, mv_region, ptap, ntap
from gf180 import Cell, R
from router import Router

H = P().py                      # array row pitch (7.49)
YN, WN = 1.00, 1.5              # NMOS row
YP = 3.70                       # PMOS row bottom
NW0 = 3.10                      # n-well bottom
YG = 3.10                       # shared-gate contact row
GX0, GY0 = 0.22, 0.30           # router grid origin (pitch 0.28)
RAIL_VSS = (0.0, 0.60)
RAIL_VAA = (6.00, H)


def _frame(c, w):
    """Rails, taps, wells and 5 V marker layers for a cell of width w."""
    c.rect("M1", 0, RAIL_VSS[0], w, RAIL_VSS[1])
    c.rect("M1", 0, RAIL_VAA[0], w, RAIL_VAA[1])
    ptap(c, 0.30, 0.0, w - 0.30, 0.48, m1=False)    # merges with a mirrored neighbour's
    c.rect("NWELL", 0, NW0, w, H)
    ntap(c, 0.30, 6.05, w - 0.30, 6.41, m1=False)
    mv_region(c, 0, 0, w, H)
    # continuous implant bands (avoid narrow NPLUS/PPLUS gaps between devices)
    c.rect("NPLUS", 0.14, YN - 0.23, w - 0.14, YN + WN + 0.23)
    c.rect("PPLUS", 0.14, YP - 0.23, w - 0.14, YP + WN + 0.23)


def _sd(d, k):
    """Pin box (the M1 strip) of S/D column k of device d."""
    return ("M1", d["sdbox"][k])


def _pad(x, y):
    return ("M1", (x - 0.16, y - 0.23, x + 0.16, y + 0.23))


def _shared_gate(c, x, l, y0, y1):
    """Poly finger from NMOS to PMOS with a contact in the middle row."""
    c.rect("POLY", x - l / 2, y0, x + l / 2, y1)
    c.rect("POLY", x - max(l, 0.36) / 2, YG - 0.18, x + max(l, 0.36) / 2, YG + 0.18)
    c.contact(x, YG, m1=False)
    c.rect_c("M1", x, YG, 0.32, 0.46)


def row_driver(ly, name="rowdrv"):
    """Level shifter + two transmission gates.

    CGS=1 -> CG = VS (VCG_SEL bus), CGS=0 -> CG = VU (VCG_UNSEL bus).
    Pins: CGS (3.3 V in), VDPWR (bias), VS, VU, CG, VSS, VAPWR.
    """
    c = Cell(ly, name)
    W = 9.24
    _frame(c, W)
    # device x0 = 0.04 (mod 0.28) and L = 0.6 put every S/D strip and gate on the
    # router grid (origin GX0, GY0)
    mn2 = mos(c, 0.60, YN, WN, kind="n", gates="t", gyt=YG)          # [IN | VDPWR | O]
    mpc = mos(c, 1.72, YP, 0.5, l=0.6, nf=2, kind="p", gates="t", gyt=4.78)  # [O|OB|VAA|O|OB]
    mn1 = mos(c, 3.96, YN, WN, kind="n", gates="t", gyt=YG)          # [OB | IN | VSS]
    tgn = mos(c, 5.92, YN, WN, nf=2, kind="n", gates="n")            # [VS | O | CG | OB | VU]
    tgp = mos(c, 5.92, YP, WN, l=0.6, nf=2, kind="p", gates="n")     # [VU | O | CG | OB | VS]
    for xg in tgn["g"]:
        _shared_gate(c, xg, 0.6, YN + WN, YP)
    # direct M1 connections
    c.rect("M1", 1.90 - 0.16, YN + 0.5, 1.90 + 0.16, YP + 0.3)     # O: MN2 D - MP S/D0
    c.rect("M1", 4.14 - 0.16, YN + 0.5, 4.14 + 0.16, YP + 0.3)     # OB: MN1 D - MP S/D2
    xcg = tgn["sd"][1]
    c.rect("M1", xcg - 0.16, YN + 0.5, xcg + 0.16, YP + 0.5)       # CG
    c.rect("M1", 3.02 - 0.16, YP + 0.2, 3.02 + 0.16, RAIL_VAA[0] + 0.1)  # MP source
    c.rect("M1", 5.26 - 0.16, RAIL_VSS[1] - 0.1, 5.26 + 0.16, YN + 0.5)  # MN1 source
    pins = {
        "O": [_sd(mn2, 1), _sd(mpc, 0), _pad(mpc["g"][1], mpc["gy"][1]), _pad(tgn["g"][0], YG)],
        "OB": [_sd(mn1, 0), _sd(mpc, 2), _pad(mpc["g"][0], mpc["gy"][0]), _pad(tgn["g"][1], YG)],
        "IN": [_sd(mn2, 0), _pad(mn1["g"][0], mn1["gy"][0])],
        "VS": [_sd(tgn, 0), _sd(tgp, 2)],
        "VU": [_sd(tgn, 2), _sd(tgp, 0)],
    }
    rt = Router(c, (GX0, GY0, W - 0.2, H - 0.2), layers=("M1", "M2", "M3"),
                cost={"M3": (8, 8)})
    rt.add_obstacles_from_cell(pins)
    rt.route_all(pins, ("VS", "VU", "O", "OB", "IN"))
    rt.commit()
    c.info = dict(w=W, pins=pins, rt=rt,
                  ports=dict(CGS=pins["IN"][0], VDPWR=_pad(mn2["g"][0], mn2["gy"][0]),
                             VS=pins["VS"][0], VU=pins["VU"][0], CG=_sd(tgn, 1)))
    return c


def row_driver_netlist(name="rowdrv", cgs="CGS"):
    """VSSN: source of the input NMOS, tied to VSS only in the parent (the cell
    has no substrate tap, so its bulk VSS and VSSN are separate nets in it)."""
    m = "nfet_05v0", "pfet_05v0"
    return f""".SUBCKT {name} {cgs} VDPWR VS VU CG VSS VAPWR VSSN
MMN2 O VDPWR {cgs} VSS {m[0]} W=1.5u L=0.6u
MMN1 OB {cgs} VSSN VSS {m[0]} W=1.5u L=0.6u
MMP1 O OB VAPWR VAPWR {m[1]} W=0.5u L=0.6u
MMP2 OB O VAPWR VAPWR {m[1]} W=0.5u L=0.6u
MTN1 VS O CG VSS {m[0]} W=1.5u L=0.6u
MTN2 CG OB VU VSS {m[0]} W=1.5u L=0.6u
MTP1 VU O CG VAPWR {m[1]} W=1.5u L=0.6u
MTP2 CG OB VS VAPWR {m[1]} W=1.5u L=0.6u
.ENDS
"""


TRK0, TRK_P = 0.50, 0.56          # M3 feed tracks over the row-driver column
RD_TRACKS = [f"CGS{r}" for r in range(16)] + ["VS", "VU", "VDPWR", "VAPWR", "VSS"]
RD_W = 12.04


def trk_x(net):
    return TRK0 + TRK_P * RD_TRACKS.index(net)


def row_driver2(ly, row, name=None, cg_y=None):
    """Row driver for the array's left edge (one row pitch high): same devices
    as row_driver, plus 21 vertical M3 tracks running through the cell (CGS0-15,
    VS, VU, VDPWR, VAPWR, VSS) that abut into a column. The cell taps CGS<row>,
    VS, VU and VDPWR, ties its rails to the VAPWR/VSS tracks, and drives CG
    on a right-edge M1 port at y = cg_y (the array's CG line)."""
    from bitcell import P
    p = P()
    cg_y = cg_y if cg_y is not None else (p.cg_c0 + p.cg_c1) / 2
    c = Cell(ly, name or f"rowdrv_r{row}")
    W = RD_W
    _frame(c, W)
    mn2 = mos(c, 0.60, YN, WN, kind="n", gates="t", gyt=YG)
    mpc = mos(c, 1.72, YP, 0.5, l=0.6, nf=2, kind="p", gates="t", gyt=4.78)
    mn1 = mos(c, 3.96, YN, WN, kind="n", gates="t", gyt=YG)
    tgn = mos(c, 5.92, YN, WN, nf=2, kind="n", gates="n")
    tgp = mos(c, 5.92, YP, WN, l=0.6, nf=2, kind="p", gates="n")
    for xg in tgn["g"]:
        _shared_gate(c, xg, 0.6, YN + WN, YP)
    c.rect("M1", 1.90 - 0.16, YN + 0.5, 1.90 + 0.16, YP + 0.3)
    c.rect("M1", 4.14 - 0.16, YN + 0.5, 4.14 + 0.16, YP + 0.3)
    xcg = tgn["sd"][1]
    c.rect("M1", xcg - 0.16, YN + 0.5, xcg + 0.16, YP + 0.5)
    c.rect("M1", 3.02 - 0.16, YP + 0.2, 3.02 + 0.16, RAIL_VAA[0] + 0.1)
    c.rect("M1", 5.26 - 0.16, RAIL_VSS[1] - 0.1, 5.26 + 0.16, YN + 0.5)
    tracks = {}
    for net in RD_TRACKS:
        x = trk_x(net)
        tracks[net] = ("M3", (x - 0.14, 0, x + 0.14, H))
        c.rect("M3", *tracks[net][1])
    for net, yc in (("VAPWR", (RAIL_VAA[0] + H) / 2), ("VSS", 0.30)):   # rail -> track
        x = trk_x(net)
        c.rect_c("V1", x, yc, 0.26, 0.26)
        c.rect_c("V2", x, yc, 0.26, 0.26)
        c.rect_c("M2", x, yc, 0.38, 0.38)
    x = trk_x("VSS")                    # pad reaches y = 0: merges with a mirrored neighbour's
    c.rect("M2", x - 0.19, 0.0, x + 0.19, 0.30)
    cgport = ("M1", (W - 0.6, cg_y - 0.2, W, cg_y + 0.2))
    c.rect("M1", *cgport[1])
    pins = {
        "O": [_sd(mn2, 1), _sd(mpc, 0), _pad(mpc["g"][1], mpc["gy"][1]), _pad(tgn["g"][0], YG)],
        "OB": [_sd(mn1, 0), _sd(mpc, 2), _pad(mpc["g"][0], mpc["gy"][0]), _pad(tgn["g"][1], YG)],
        "IN": [_sd(mn2, 0), _pad(mn1["g"][0], mn1["gy"][0]), tracks[f"CGS{row}"]],
        "VS": [_sd(tgn, 0), _sd(tgp, 2), tracks["VS"]],
        "VU": [_sd(tgn, 2), _sd(tgp, 0), tracks["VU"]],
        "VDPWR": [_pad(mn2["g"][0], mn2["gy"][0]), tracks["VDPWR"]],
        "CG": [_sd(tgn, 1), cgport],
    }
    allp = dict(pins)
    for net, t in tracks.items():
        if net not in ("VS", "VU", "VDPWR", f"CGS{row}"):
            allp.setdefault(net, []).append(t)
    rt = Router(c, (GX0, GY0, W - 0.2, H - 0.2), layers=("M1", "M2", "M3"),
                cost={"M3": (16, 8)})
    rt.add_obstacles_from_cell(allp)
    rt.route_all(pins, ("VS", "VU", "CG", "O", "OB", "IN", "VDPWR"))
    rt.commit()
    c.info = dict(w=W, h=H, pins=pins, rt=rt, cg=cgport, tracks=tracks)
    return c


def row_driver2_netlist(row, name=None):
    return row_driver_netlist(name or f"rowdrv_r{row}", f"CGS{row}")


def label_ports(c, ports, extra=()):
    for net, (layer, (x0, y0, x1, y1)) in ports.items():
        c.rect(layer + "_LBL", x0, y0, x1, y1)
        c.label(layer + "_LBL", net, (x0 + x1) / 2, (y0 + y1) / 2)
    for net, layer, x, y in extra:
        c.label(layer + "_LBL", net, x, y)


if __name__ == "__main__":
    import sys
    from gf180 import new_layout, write
    ly = new_layout()
    c = row_driver(ly)
    label_ports(c, c.info["ports"], [("VSS", "M1", 0.3, 0.3), ("VAPWR", "M1", 0.3, 6.36)])
    write(ly, sys.argv[1])
    open(sys.argv[2], "w").write(row_driver_netlist())
