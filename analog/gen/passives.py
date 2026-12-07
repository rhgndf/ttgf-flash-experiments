"""Passive devices: high-Rs poly resistor chains (ppolyf_u_3k).

A chain is n horizontal poly2 strips of body length l and width w stacked at a
pitch of w + 0.4 um and connected in series by M1 jumpers that alternate between
the right and left ends (a serpentine). Each strip is one ppolyf_u_3k device
(3 kohm/sq), so R ~= n * 3000 * l / w. The cell must sit outside DUALGATE
(the 6 V variant is a different device) on p-substrate (bulk = `sub`).

Layer recipe follows the PDK pcell (draw_ppolyf_u_high_Rs_res): RES_MK = body,
POLY extends 0.64 past it with the contacts at the outer 0.36, PPLUS covers the
ends and overlaps SAB by exactly 0.1, SAB extends 0.1 (length) / 0.28 (width),
RESISTOR encloses RES_MK by 1.04 (length) / 0.4 (width).
"""
from gf180 import Cell, col_span

RSH = 3000.0
EXT = 0.64          # poly past the body
CPAD = 0.36         # contact region at the poly end


def hres_chain(ly, name, n, l, w=1.0, taps=()):
    """Serpentine of n strips. Ports: A (start), B (end) and T<j> for each j in
    taps = the node between strip j-1 and strip j (1 <= j < n). Origin = lower
    left of the RESISTOR layer."""
    c = Cell(ly, name)
    pitch = w + 0.4
    xa = 1.04                       # body left edge
    xb = xa + l                     # body right edge
    y0 = 0.4
    ytop = y0 + (n - 1) * pitch + w
    xl, xr = xa - EXT + CPAD / 2, xb + EXT - CPAD / 2      # contact column x
    c.rect("RESISTOR", 0, 0, xb + 1.04, ytop + 0.4)
    c.rect("SAB", xa - 0.1, y0 - 0.28, xb + 0.1, ytop + 0.28)
    c.rect("PPLUS", xa - EXT - 0.18, y0 - 0.18, xa, ytop + 0.18)
    c.rect("PPLUS", xb, y0 - 0.18, xb + EXT + 0.18, ytop + 0.18)
    m1 = []                          # per strip: (y_lo, y_hi) of the contact M1
    for k in range(n):
        y = y0 + k * pitch
        c.rect("POLY", xa - EXT, y, xb + EXT, y + w)
        c.rect("RES_MK", xa, y, xb, y + w)
        for xc in (xl, xr):
            c.contact_col(xc, y + 0.07, y + w - 0.07, mw=0.34)
        _, lo, hi = col_span(y + 0.07, y + w - 0.07)
        m1.append((lo, hi))
    ports = {}

    def box(x, k0, k1):
        return (x - 0.17, m1[k0][0], x + 0.17, m1[k1][1])

    ports["A"] = ("M1", box(xl, 0, 0))
    for k in range(n - 1):           # node between strip k and k+1
        x = xr if k % 2 == 0 else xl
        b = box(x, k, k + 1)
        c.rect("M1", *b)
        if k + 1 in taps:
            ports[f"T{k + 1}"] = ("M1", b)
    ports["B"] = ("M1", box(xl if n % 2 == 0 else xr, n - 1, n - 1))
    c.info = dict(w=xb + 1.04, h=ytop + 0.4, ports=ports, n=n, l=l, wr=w,
                  r=n * RSH * l / w)
    return c


MOM_P = 0.56        # finger pitch (0.28 wide, 0.28 space) on M1-M3
MOM_BAR = 0.62      # bus bar height (holds a via row)


def mom(ly, name, nf, lf, layers=("M1", "M2", "M3")):
    """Interdigitated metal-oxide-metal capacitor: nf vertical fingers of
    length lf per layer, polarity alternating along x and between layers (so
    lateral and vertical coupling add). Plate A = top bus bar, plate B =
    bottom bus bar (all layers, stacked with via rows). Origin = lower left."""
    c = Cell(ly, name)
    w = (nf - 1) * MOM_P + 0.28
    yb1 = MOM_BAR                     # top of the bottom bar
    yf0, yf1 = yb1 + 0.28, yb1 + 0.28 + lf
    yt0 = yf1 + 0.28                  # bottom of the top bar
    h = yt0 + MOM_BAR
    vias = {("M1", "M2"): "V1", ("M2", "M3"): "V2"}
    for k, lay in enumerate(layers):
        c.rect(lay, 0, 0, w, yb1)
        c.rect(lay, 0, yt0, w, h)
        for i in range(nf):
            x = i * MOM_P
            if (i + k) % 2 == 0:      # plate A: from the top bar down
                c.rect(lay, x, yf0, x + 0.28, yt0)
            else:                     # plate B: from the bottom bar up
                c.rect(lay, x, yb1, x + 0.28, yf1)
    for lo, hi in zip(layers, layers[1:]):
        for cy in (yb1 / 2, (yt0 + h) / 2):
            c.via_row(vias[(lo, hi)], 0.2, w - 0.2, cy)
    c.info = dict(w=w, h=h, ports=dict(A=(layers[-1], (0, yt0, w, h)),
                                       B=(layers[-1], (0, 0, w, yb1))))
    return c


def moscap(ly, name, w, l, nf=2):
    """5 V NMOS capacitor (nfet_05v0, S = D = B = VSS): gate = net G on a
    poly bar along the top, S/D strips tied to the VSS bar (and p-tap) at the
    bottom. Origin = lower left. Ports G and VSS (M1)."""
    from devices import mos, mos_width, mv_region, ptap
    c = Cell(ly, name)
    x0, y0 = 0.6, 1.24
    W = x0 + mos_width(l, nf) + 0.6
    ptap(c, 0.3, 0.06, W - 0.3, 0.42, m1=False)
    c.rect("M1", 0, 0, W, 0.48)
    r = mos(c, x0, y0, w, l=l, nf=nf, kind="n", hv=True, gates="t", bar=True)
    for (bx0, by0, bx1, by1) in r["sdbox"]:
        c.rect("M1", bx0, 0.2, bx1, by1)
    gy = r["gy"][0]
    gbox = (r["g"][0] - 0.16, gy - 0.17, r["g"][-1] + 0.16, gy + 0.17)
    H = gy + 0.18 + 0.4
    mv_region(c, 0, 0, W, H)
    c.info = dict(w=W, h=H, ports=dict(G=("M1", gbox), VSS=("M1", (0, 0, W, 0.48))),
                  nf=nf, wd=w, l=l)
    return c


def moscap_netlist(name, w, l, nf=2):
    L = [f".SUBCKT {name} G VSS"]
    for k in range(nf):
        L.append(f"M{k} VSS G VSS VSS nfet_05v0 W={w}u L={l}u")
    return "\n".join(L + [".ENDS"]) + "\n"


def hres_netlist(name, n, l, w=1.0, taps=(), sub="VSS"):
    nodes = ["A"] + [f"T{j}" if j in taps else f"n{j}" for j in range(1, n)] + ["B"]
    pins = ["A", "B"] + [f"T{j}" for j in sorted(taps)] + [sub]
    L = [f".SUBCKT {name} " + " ".join(pins)]
    for k in range(n):
        L.append(f"R{k} {nodes[k]} {nodes[k + 1]} {sub} ppolyf_u_3k L={l}u W={w}u")
    L.append(".ENDS")
    return "\n".join(L) + "\n"


def sim_netlist(name, n, l, w=1.0, taps=(), sub="VSS"):
    """Same subckt for ngspice (the PDK model is a subckt: X ... r_length/r_width)."""
    s = hres_netlist(name, n, l, w, taps, sub)
    out = []
    for line in s.splitlines():
        if line.startswith("R"):
            p = line.split()
            out.append(f"X{p[0]} {p[1]} {p[2]} {p[3]} ppolyf_u_3k r_length={l}e-6 r_width={w}e-6")
        else:
            out.append(line)
    return "\n".join(out) + "\n"


def label(c, sub="VSS"):
    for net, (layer, (x0, y0, x1, y1)) in c.info["ports"].items():
        c.rect(layer + "_LBL", x0, y0, x1, y1)
        c.label(layer + "_LBL", net, (x0 + x1) / 2, (y0 + y1) / 2)


if __name__ == "__main__":
    import sys
    from gf180 import new_layout, write
    ly = new_layout()
    c = hres_chain(ly, "rtest", 6, 10.0, taps=(2, 4))
    label(c)
    # substrate tap so the bulk terminal has a label
    from devices import ptap
    ptap(c, 0.3, -1.2, c.info["w"] - 0.3, -0.84)
    c.label("M1_LBL", "VSS", 1.0, -1.02)
    write(ly, sys.argv[1])
    open(sys.argv[2], "w").write(hres_netlist("rtest", 6, 10.0, taps=(2, 4)))
