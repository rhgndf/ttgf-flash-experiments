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
import math
from dataclasses import dataclass, field

from devices import LMIN, SD_END, mos, mv_region, ntap, ptap
from gf180 import Cell
from router import Router

PITCH = 0.28
GX0, GY0 = 0.22, 0.42            # GY0 = half pitch: mirrored tiers stay on grid
YN = 1.00
WMAX = 1.9
YGN = 3.50                     # NMOS gate pad row (0.30 below PMOS end caps)
NW0 = 3.60
YP = 4.20
YGP = 6.58                     # PMOS gate pad row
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
    bulk: str = "VAPWR"        # PMOS n-well net (= the tier's VDD rail)
    x: float = None            # optional minimum x of the device's COMP

    @property
    def nf(self):
        return len(self.g)


def grid(v):
    return round((v - GX0) / PITCH) * PITCH + GX0


def _row_x(devs, x_start, gap=0.0):
    """COMP x0 of every device of a row (S/D strips on the grid) and the x
    after the last one (incl. its 0.36 spacing). `gap` = extra space added
    before every device (spreads a row over a wider cell)."""
    xs = []
    x = x_start
    for d in devs:
        x += gap
        if d.x is not None:
            x = max(x, d.x)
        off = SD_END[d.hv] - 0.26           # COMP edge -> first S/D contact centre
        x0 = grid(x + off + 0.139) - off     # first grid point with x0 >= x
        xs.append(x0)
        nf = d.nf
        x = x0 + 2 * SD_END[d.hv] + nf * d.l + (nf - 1) * 0.52 + (0.36 if d.hv else 0.28)
    return xs, x


def _place_row(c, devs, kind, y, x_start, gap=0.0):
    """Place devices of one row left to right; returns {name: mos dict}, x_end."""
    out = {}
    xs, xe = _row_x(devs, x_start, gap)
    for d, x0 in zip(devs, xs):
        # S/D strips and gate pads on the grid: L = 0.60 + 0.56 k
        assert abs((d.l - 0.6) / 0.56 - round((d.l - 0.6) / 0.56)) < 1e-6, \
            f"{d.name}: L={d.l} off grid (use 0.60 + 0.56 k)"
        yd = y
        if d.w < 1.0:                        # short S/D strips: centre them on the grid
            yc = y + d.w / 2
            yd = y + (math.ceil((yc - GY0) / PITCH - 1e-9) * PITCH + GY0 - yc)
        r = mos(c, x0, yd, d.w, l=d.l, nf=d.nf, kind=kind, hv=d.hv, gates="t",
                gyt=(YGN if kind == "n" else YGP))
        out[d.name] = r
    return out, xe


def _tier_width(devs):
    """Natural width of a tier (devices packed to the left)."""
    xe = [_row_x([d for d in devs if d.kind == k], 0.60)[1] for k in "np"]
    return max(xe) - 0.36 + 0.6 + 0.14


def _tier(ly, name, devs, W=None):
    """Devices of one template tier (frame drawn later by _frame). With the
    cell width W, each row is spread evenly over it."""
    c = Cell(ly, name)
    nd = [d for d in devs if d.kind == "n"]
    pd = [d for d in devs if d.kind == "p"]
    for d in devs:
        assert d.w <= WMAX + 1e-9, d.name
        assert d.l >= LMIN[(d.kind, d.hv)] - 1e-9, d.name
    gaps = []
    for row in (nd, pd):
        if W is None or not row or any(d.x is not None for d in row):
            gaps.append(0.0)
        else:
            slack = W - 0.74 - (_row_x(row, 0.60)[1] - 0.36)
            gaps.append(max(0.0, slack / (len(row) + 1) - 0.14))
    nres, xn = _place_row(c, nd, "n", YN, 0.60, gaps[0])
    pres, xp = _place_row(c, pd, "p", YP, 0.60, gaps[1])
    pins = {}
    for d in devs:
        r = (nres if d.kind == "n" else pres)[d.name]
        for k, net in enumerate(d.sd):
            pins.setdefault(net, []).append(("M1", r["sdbox"][k]))
        for k, net in enumerate(d.g):
            xg, yg = r["g"][k], r["gy"][k]
            pins.setdefault(net, []).append(("M1", (xg - 0.16, yg - 0.23, xg + 0.16, yg + 0.23)))
    return c, pins, max(xn, xp), nd, pd


def _frame(c, W, nd, pd, hv, edge=False):
    c.rect("M1", 0, 0, W, 0.60)
    c.rect("M1", 0, YRAIL, W, H)
    ptap(c, 0.30, 0.0, W - 0.30, 0.48, m1=False)    # merges with an abutting tier's tap
    c.rect("NWELL", 0, NW0, W, H)
    ntap(c, 0.30, NTAP[0], W - 0.30, NTAP[1], m1=False)
    if hv:
        mv_region(c, 0, 0, W, H)
    e = 0.0 if edge else 0.14            # edge: implants merge with an abutting cell's
    if edge:                             # tap implants too
        c.rect("PPLUS", 0, -0.16, W, 0.64)
        c.rect("NPLUS", 0, NTAP[0] - 0.16, W, NTAP[1] + 0.16)
    if nd:
        c.rect("NPLUS", e, YN - 0.23, W - e, YN + max(d.w for d in nd) + 0.23)
    if pd:
        c.rect("PPLUS", e, YP - 0.23, W - e, YP + max(d.w for d in pd) + 0.23)


def stack(ly, name, tiers, ports, width=None, lines=(), route_order=None,
          layers=("M1", "M2", "M3"), cost=None, slack=0.0, edge_implants=False):
    """Cell made of template tiers stacked bottom-up and routed as one.

    tiers: list of dict(devs=[Dev], vdd="VAPWR", vss="VSS", hv=True,
           mirror=False, gap=0.0). A mirrored tier has its VDD rail at the
           bottom; `gap` leaves a routing channel below the tier. Abutting
           rails must belong to the same net.
    ports: {net: (layer, side, pos)} or a list of such tuples; side in "tblr",
           pos = coordinate along that edge (None = next free slot on t/b).
    lines: [(net, layer, box)] pre-drawn wires (e.g. feedthrough buses) that
           count as pins of their net; those touching the cell edge are ports.
    Returns Cell with .info = dict(w, h, ports={net: [(layer, box)]}, devs).
    """
    for t in tiers:
        for d in t["devs"]:
            if d.kind == "p":
                d.bulk = t.get("vdd", "VAPWR")
    W = width or grid(max(_tier_width(t["devs"]) for t in tiers) + slack)
    subs = []
    for k, t in enumerate(tiers):
        tc, tp, xe, nd, pd = _tier(ly, f"{name}_t{k}", t["devs"], W)
        subs.append((tc, tp, xe, nd, pd))
    c = Cell(ly, name)
    pins = {}
    y = 0.0
    edges = []                                  # (y, net) of every rail edge
    for t, (tc, tp, xe, nd, pd) in zip(tiers, subs):
        assert xe - 0.36 + 0.6 <= W + 1e-9, f"{name}: tier {tc.name} needs W={xe + 0.24:.2f} > {W}"
        hv = t.get("hv", True)
        vdd, vss = t.get("vdd", "VAPWR"), t.get("vss", "VSS")
        _frame(tc, W, nd, pd, hv, edge_implants)
        y += t.get("gap", 0.0)
        mir = t.get("mirror", False)
        c.place(tc, 0, y + H if mir else y, mirror_x=mir)

        def tf(b, y=y, mir=mir):
            x0, y0, x1, y1 = b
            return (x0, y + H - y1, x1, y + H - y0) if mir else (x0, y + y0, x1, y + y1)
        for net, pl in tp.items():
            pins.setdefault(net, []).extend((l, tf(b)) for l, b in pl)
        pins.setdefault(vss, []).append(("M1", tf((0, 0, W, 0.60))))
        pins.setdefault(vdd, []).append(("M1", tf((0, YRAIL, W, H))))
        lo, hi = (vdd, vss) if mir else (vss, vdd)
        edges.append((y, lo, t.get("gap", 0.0)))
        edges.append((y + H, hi, None))
        y += H
    Htot = y
    for (ya, na, _), (yb, nb, gap) in zip(edges[1::2], edges[2::2]):
        assert gap or na == nb, f"{name}: abutting rails {na}/{nb} at y={ya}"
    # ports
    port_boxes = {}
    used = {}
    for net, specs in ports.items():
        for layer, side, pos in (specs if isinstance(specs, list) else [specs]):
            if side in "tb":
                if pos is None:
                    x = GX0 + 4 * PITCH + PITCH * 4 * used.get(side, 0)
                    used[side] = used.get(side, 0) + 1
                else:
                    x = grid(pos)
                y0, y1 = (Htot - 0.56, Htot) if side == "t" else (0, 0.56)
                box = (x - 0.14, y0, x + 0.14, y1)
            else:
                yy = grid(pos - GY0 + GX0) - GX0 + GY0
                x0, x1 = (0, 0.56) if side == "l" else (W - 0.56, W)
                box = (x0, yy - 0.14, x1, yy + 0.14)
            port_boxes.setdefault(net, []).append((layer, box))
    for net, layer, box in lines:
        c.rect(layer, *box)
        pins.setdefault(net, []).append((layer, box))
        if box[0] <= 1e-6 or box[2] >= W - 1e-6 or box[1] <= 1e-6 or box[3] >= Htot - 1e-6:
            port_boxes.setdefault(net, []).append((layer, box))
    rt = Router(c, (GX0, GY0, W - 0.1, Htot - 0.1), layers=layers, cost=cost)
    allpins = {n: list(p) for n, p in pins.items()}
    for net, pbs in port_boxes.items():
        for pb in pbs:
            if pb not in allpins.setdefault(net, []):
                allpins[net].append(pb)
    rt.add_obstacles_from_cell(allpins)
    for net, pbs in port_boxes.items():          # port stubs block other nets
        for layer, box in pbs:
            rt.add_obstacle(layer, box, net)
    routed = {n: p for n, p in allpins.items() if len(p) > 1}
    order = route_order or sorted(routed, key=lambda n: (n not in port_boxes, -len(routed[n])))
    rt.route_all(routed, [n for n in order if n in routed] + [n for n in routed if n not in order])
    rt.commit()
    for net, pbs in port_boxes.items():
        for layer, box in pbs:
            c.rect(layer, *box)
    devs = [d for t in tiers for d in t["devs"]]
    supplies = []
    for t in tiers:
        for n in (t.get("vss", "VSS"), t.get("vdd", "VAPWR")):
            if n not in supplies:
                supplies.append(n)
    c.info = dict(w=W, h=Htot, ports=port_boxes, devs=devs, rt=rt, supplies=supplies,
                  rails=pins)
    return c


def autocell(ly, name, devs, ports, vdd="VAPWR", vss="VSS", width=None, hv=True,
             route_order=None, layers=("M1", "M2", "M3"), cost=None, slack=0.0):
    """Single-tier cell (see stack())."""
    return stack(ly, name, [dict(devs=devs, vdd=vdd, vss=vss, hv=hv)], ports, width=width,
                 route_order=route_order, layers=layers, cost=cost, slack=slack)


def fit(build, ly, name, *args, **kw):
    """build(ly, name, ...) with increasing extra width until routing succeeds."""
    from router import RouteError
    for slack in (0.0, 0.56, 1.12, 2.24, 3.36, 4.48):
        for n in [name] + [f"{name}_t{k}" for k in range(16)]:
            if ly.has_cell(n):
                ly.delete_cell(ly.cell_by_name(n))
        try:
            return build(ly, name, *args, slack=slack, **kw)
        except RouteError as e:
            last = e
    raise last


def autocell_fit(ly, name, devs, ports, **kw):
    return fit(autocell, ly, name, devs, ports, **kw)


def netlist(name, devs, ports, supplies=("VSS", "VAPWR")):
    """SPICE subckt matching the cell; port order = ports + supplies.
    Bulk: VSS for NMOS, the `bulk` attribute (default VAPWR) for PMOS."""
    pn = [p for p in ports if p not in supplies] + list(supplies)
    L = [f".SUBCKT {name} " + " ".join(pn)]
    for d in devs:
        model = {("n", True): "nfet_05v0", ("p", True): "pfet_05v0",
                 ("n", False): "nfet_03v3", ("p", False): "pfet_03v3"}[(d.kind, d.hv)]
        b = "VSS" if d.kind == "n" else d.bulk
        for k in range(d.nf):
            L.append(f"M{d.name}_{k} {d.sd[k]} {d.g[k]} {d.sd[k + 1]} {b} {model} "
                     f"W={d.w}u L={d.l}u")
    L.append(".ENDS")
    return "\n".join(L) + "\n"


def label(c):
    """Text labels on every port (one per net) and on the supply rails."""
    for net, pbs in c.info["ports"].items():
        layer, (x0, y0, x1, y1) = pbs[0]
        c.rect(layer + "_LBL", x0, y0, x1, y1)
        c.label(layer + "_LBL", net, (x0 + x1) / 2, (y0 + y1) / 2)
    for net in c.info["supplies"]:
        layer, (x0, y0, x1, y1) = c.info["rails"][net][0]
        c.label("M1_LBL", net, x0 + 0.3, (y0 + y1) / 2)
