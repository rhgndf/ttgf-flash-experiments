"""Netlist-driven cell generator: place MOSFETs in one NMOS and one PMOS row of a
fixed template and connect them with the grid router.

Template (heights in um, router grid pitch 0.28 with origin (GX0, GY0)):

    VDD rail (M1) + n-tap       y >= YRAIL
    PMOS row                    y = YP .. YP + WMAX, gate pads on top (YGP)
    n-well from                 y = NW0
    NMOS gate pads              y = YGN
    NMOS row                    y = YN .. YN + WMAX
    VSS rail (M1) + p-tap       y = 0 .. 0.6

Every S/D strip and gate pad sits on the router grid, which keeps the routed
wires centred on the device terminals.

A device is Dev(name, kind, w, l, sd, g): `sd` lists the nf+1 S/D nets from left
to right, `g` the nf gate nets. Bulk is VSS (NMOS) / the VDD net (PMOS).
"""
from dataclasses import dataclass, field

from devices import LMIN, SD_END, mos, mv_region, ntap, ptap
from gf180 import Cell
from router import Router

PITCH = 0.28
GX0, GY0 = 0.22, 0.30
YN = 1.00
WMAX = 1.9
YGN = 3.38                     # NMOS gate pad row (0.24 below PMOS end caps)
NW0 = 3.60
YP = 4.20
YGP = 6.74                     # PMOS gate pad row
NTAP = (7.22, 7.58)
YRAIL = 7.20
H = 8.12


@dataclass
class Dev:
    name: str
    kind: str                  # "n" or "p"
    w: float
    l: float
    sd: list
    g: list
    hv: bool = True
    m: int = 1                 # informational (netlist multiplier = separate devices)

    @property
    def nf(self):
        return len(self.g)


def grid(v):
    return round((v - GX0) / PITCH) * PITCH + GX0


def _place_row(c, devs, kind, y, x_start):
    """Place devices of one row left to right; returns {name: mos dict}, x_end."""
    out = {}
    x = x_start
    for d in devs:
        end = SD_END[d.hv]
        off = end - 0.26                     # COMP edge -> first S/D contact centre
        sd0 = grid(x + off + 0.139)          # first grid point with x0 >= x
        x0 = sd0 - off
        step = d.l + 0.52
        assert abs(step / PITCH - round(step / PITCH)) < 1e-6, f"{d.name}: L={d.l} off grid"
        r = mos(c, x0, y, d.w, l=d.l, nf=d.nf, kind=kind, hv=d.hv, gates="t",
                gyt=(YGN if kind == "n" else YGP))
        out[d.name] = r
        x = r["comp"][2] + (0.36 if d.hv else 0.28)
    return out, x


def autocell(ly, name, devs, ports, vdd="VAPWR", vss="VSS", width=None, hv=True,
             route_order=None, layers=("M1", "M2", "M3"), cost=None, slack=0.0):
    """Build the cell. ports = {net: (layer, side, pos)}, side in "tblr", pos =
    coordinate along that edge (None = left/bottom-most free). Returns Cell
    with .info = dict(w, h, ports={net: (layer, box)}, devs)."""
    c = Cell(ly, name)
    nd = [d for d in devs if d.kind == "n"]
    pd = [d for d in devs if d.kind == "p"]
    for d in devs:
        assert d.w <= WMAX + 1e-9, d.name
        assert d.l >= LMIN[(d.kind, d.hv)] - 1e-9, d.name
    nres, xn = _place_row(c, nd, "n", YN, 0.60)
    pres, xp = _place_row(c, pd, "p", YP, 0.60)
    W = width or grid(max(xn, xp) + 0.6 + 0.14 + slack)
    # frame
    c.rect("M1", 0, 0, W, 0.60)
    c.rect("M1", 0, YRAIL, W, H)
    ptap(c, 0.30, 0.12, W - 0.30, 0.48, m1=False)
    c.rect("NWELL", 0, NW0, W, H)
    ntap(c, 0.30, NTAP[0], W - 0.30, NTAP[1], m1=False)
    if hv:
        mv_region(c, 0, 0, W, H)
    if nd:
        c.rect("NPLUS", 0.14, YN - 0.23, W - 0.14, YN + max(d.w for d in nd) + 0.23)
    if pd:
        c.rect("PPLUS", 0.14, YP - 0.23, W - 0.14, YP + max(d.w for d in pd) + 0.23)
    # pins of every net
    pins = {}
    for d in devs:
        r = (nres if d.kind == "n" else pres)[d.name]
        for k, net in enumerate(d.sd):
            pins.setdefault(net, []).append(("M1", r["sdbox"][k]))
        for k, net in enumerate(d.g):
            xg, yg = r["g"][k], r["gy"][k]
            pins.setdefault(net, []).append(("M1", (xg - 0.16, yg - 0.23, xg + 0.16, yg + 0.23)))
    pins.setdefault(vss, []).append(("M1", (0, 0, W, 0.60)))
    pins.setdefault(vdd, []).append(("M1", (0, YRAIL, W, H)))
    # ports at the cell edge (a short wire stub on the given layer)
    port_boxes = {}
    used = {}
    for net, (layer, side, pos) in ports.items():
        if net in (vss, vdd):
            continue
        if side in "tb":
            x = grid(pos) if pos is not None else None
            if x is None:
                x = GX0 + 4 * PITCH + PITCH * 4 * used.get(side, 0)
                used[side] = used.get(side, 0) + 1
            y0, y1 = (H - 0.56, H) if side == "t" else (0, 0.56)
            box = (x - 0.14, y0, x + 0.14, y1)
        else:
            y = grid(pos - GY0 + GX0) - GX0 + GY0 if pos is not None else YGN
            x0, x1 = (0, 0.56) if side == "l" else (W - 0.56, W)
            box = (x0, y - 0.14, x1, y + 0.14)
        port_boxes[net] = (layer, box)
    rt = Router(c, (GX0, GY0, W - 0.1, H - 0.1), layers=layers, cost=cost)
    allpins = {n: list(p) for n, p in pins.items()}
    for net, pb in port_boxes.items():
        allpins.setdefault(net, []).append(pb)
    rt.add_obstacles_from_cell(allpins)
    for net, (layer, box) in port_boxes.items():   # port stubs are obstacles for others
        rt.add_obstacle(layer, box, net)
    routed = {n: p for n, p in allpins.items() if len(p) > 1 or n in port_boxes}
    order = route_order or sorted(routed, key=lambda n: (n not in port_boxes, -len(routed[n])))
    rt.route_all(routed, [n for n in order if n in routed] + [n for n in routed if n not in order])
    rt.commit()
    for net, (layer, box) in port_boxes.items():
        c.rect(layer, *box)
    c.info = dict(w=W, h=H, ports=port_boxes, devs=devs, rt=rt)
    return c


def autocell_fit(ly, name, devs, ports, **kw):
    """autocell() with increasing extra width until routing succeeds."""
    from router import RouteError
    for slack in (0.0, 0.56, 1.12, 2.24, 3.36, 4.48):
        tmp = ly.cell_by_name(name) if ly.has_cell(name) else None
        if tmp is not None:
            ly.delete_cell(tmp)
        try:
            return autocell(ly, name, devs, ports, slack=slack, **kw)
        except RouteError as e:
            last = e
    raise last


def netlist(name, devs, ports, vdd="VAPWR", vss="VSS"):
    """SPICE subckt matching autocell(); port order = ports + vss + vdd."""
    pn = [p for p in ports if p not in (vss, vdd)] + [vss, vdd]
    L = [f".SUBCKT {name} " + " ".join(pn)]
    for d in devs:
        model = {("n", True): "nfet_05v0", ("p", True): "pfet_05v0",
                 ("n", False): "nfet_03v3", ("p", False): "pfet_03v3"}[(d.kind, d.hv)]
        b = vss if d.kind == "n" else vdd
        for k in range(d.nf):
            L.append(f"M{d.name}_{k} {d.sd[k]} {d.g[k]} {d.sd[k + 1]} {b} {model} "
                     f"W={d.w}u L={d.l}u")
    L.append(".ENDS")
    return "\n".join(L) + "\n"


def label(c, vss="VSS", vdd="VAPWR"):
    for net, (layer, (x0, y0, x1, y1)) in c.info["ports"].items():
        c.rect(layer + "_LBL", x0, y0, x1, y1)
        c.label(layer + "_LBL", net, (x0 + x1) / 2, (y0 + y1) / 2)
    c.label("M1_LBL", vss, 0.3, 0.3)
    c.label("M1_LBL", vdd, 0.3, (YRAIL + H) / 2)
