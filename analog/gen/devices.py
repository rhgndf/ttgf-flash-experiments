"""Parametric MOSFETs and helpers for the periphery (GF180MCU-D).

Devices are drawn with vertical gate fingers over a horizontal COMP strip.
`hv=True` gives 5 V devices (nfet_05v0 / pfet_05v0: Dualgate + V5_XTOR, drawn by
the caller around a group of devices with `mv_region`); `hv=False` gives 3.3 V
devices. Wells, taps and the Dualgate region are added by the enclosing cell.
"""
from gf180 import R, col_span, snap

LMIN = {("n", True): 0.6, ("p", True): 0.5, ("n", False): 0.28, ("p", False): 0.28}
SD_END = {True: 0.44, False: 0.37}     # COMP overhang past the outer gate (>= DF.6)
SD_IN = 0.52                           # S/D width between fingers (2 x CO.7 + CO)
PO_COMP = {True: 0.30, False: 0.10}    # field poly to related COMP (PL.5b)
L5_EXTRA = "V5_XTOR"


def mos(c, x, y, w, l=None, nf=1, kind="n", hv=True, gates="t", bar=False, gyt=None, gyb=None):
    """Draw a MOSFET whose COMP lower-left corner is at (x, y).

    gates: per-finger gate contact side, cycled: "t" top, "b" bottom, "n" none
    (the poly just gets its end caps; the caller extends/connects it).
    bar=True joins all fingers with one poly bar on side gates[0].
    gyt/gyb override the y centre of top/bottom gate pads (must keep >= 0.3 um
    from the COMP), e.g. to put them on a routing grid.
    Returns a dict: sd = x of the nf+1 S/D contact columns (left to right),
    g = finger x centres, gy = per-finger contact y (None if "n"),
    comp = (x0, y0, x1, y1), poly = list of (y0, y1) per finger, l, w.
    """
    l = l or LMIN[(kind, hv)]
    end, cap = SD_END[hv], R["poly_endcap"]
    bh = R["co"] + 2 * R["co_enc_poly"]          # contact pad height 0.36
    sd, g = [], []
    sd.append(x + end - R["co_gate"] - R["co"] / 2)
    xg = x + end
    for i in range(nf):
        g.append(xg + l / 2)
        xg += l
        if i < nf - 1:
            sd.append(xg + SD_IN / 2)
            xg += SD_IN
    sd.append(xg + R["co_gate"] + R["co"] / 2)
    x1 = xg + end
    c.rect("COMP", x, y, x1, y + w)
    imp = "NPLUS" if kind == "n" else "PPLUS"
    c.rect(imp, x - R["imp_enc_comp"], y - R["imp_enc_gate"],
           x1 + R["imp_enc_comp"], y + w + R["imp_enc_gate"])
    for xs in sd:
        c.contact_col(xs, y + R["co_enc_comp"], y + w - R["co_enc_comp"], mw=0.32)
    gy, poly = [], []
    top_pad = (y + w + PO_COMP[hv], y + w + PO_COMP[hv] + bh)
    bot_pad = (y - PO_COMP[hv] - bh, y - PO_COMP[hv])
    if gyt is not None:
        assert gyt - bh / 2 >= top_pad[0] - 1e-9
        top_pad = (gyt - bh / 2, gyt + bh / 2)
    if gyb is not None:
        assert gyb + bh / 2 <= bot_pad[1] + 1e-9
        bot_pad = (gyb - bh / 2, gyb + bh / 2)
    for i, xg_ in enumerate(g):
        side = gates[0] if bar else gates[i % len(gates)]
        p0, p1 = y - cap, y + w + cap
        if side == "t":
            p1 = top_pad[1]
            gy.append(sum(top_pad) / 2)
        elif side == "b":
            p0 = bot_pad[0]
            gy.append(sum(bot_pad) / 2)
        else:
            gy.append(None)
        c.rect("POLY", xg_ - l / 2, p0, xg_ + l / 2, p1)
        poly.append((p0, p1))
        if gy[-1] is not None and not bar:
            c.rect("POLY", xg_ - max(l, bh) / 2, gy[-1] - bh / 2, xg_ + max(l, bh) / 2, gy[-1] + bh / 2)
            c.contact(xg_, gy[-1], m1=False)
            c.rect_c("M1", xg_, gy[-1], 0.32, 0.46)
    if bar and gy[0] is not None:
        c.rect("POLY", g[0] - l / 2, gy[0] - bh / 2, g[-1] + l / 2, gy[0] + bh / 2)
        for xg_ in g:
            c.contact(xg_, gy[0], m1=False)
        c.rect("M1", g[0] - 0.16, gy[0] - 0.17, g[-1] + 0.16, gy[0] + 0.17)
    _, m0, m1 = col_span(y + R["co_enc_comp"], y + w - R["co_enc_comp"])
    return dict(sd=sd, g=g, gy=gy, comp=(x, y, x1, y + w), poly=poly, l=l, w=w,
                sdbox=[(xs - 0.16, m0, xs + 0.16, m1) for xs in sd])


def mos_width(l, nf=1, hv=True):
    """COMP length of a device drawn by mos()."""
    return 2 * SD_END[hv] + nf * l + (nf - 1) * SD_IN


def mv_region(c, x0, y0, x1, y1):
    """Dualgate + V5_XTOR around 5 V devices (caller adds the 0.24/0.4 margins)."""
    c.rect("DUALGATE", x0, y0, x1, y1)
    c.rect(L5_EXTRA, x0, y0, x1, y1)


def ptap(c, x0, y0, x1, y1, m1=True):
    """P+ substrate tap COMP with a contact row/col and M1."""
    c.rect("COMP", x0, y0, x1, y1)
    c.rect("PPLUS", x0 - 0.16, y0 - 0.16, x1 + 0.16, y1 + 0.16)
    _tap_contacts(c, x0, y0, x1, y1, m1)


def ntap(c, x0, y0, x1, y1, m1=True):
    """N+ well tap COMP (inside an n-well drawn by the caller)."""
    c.rect("COMP", x0, y0, x1, y1)
    c.rect("NPLUS", x0 - 0.16, y0 - 0.16, x1 + 0.16, y1 + 0.16)
    _tap_contacts(c, x0, y0, x1, y1, m1)


def _tap_contacts(c, x0, y0, x1, y1, m1):
    e = R["co_enc_comp"]
    if x1 - x0 >= y1 - y0:
        c.contact_row(x0 + e, x1 - e, (y0 + y1) / 2, m1=False)
        if m1:
            c.rect("M1", x0, (y0 + y1) / 2 - 0.17, x1, (y0 + y1) / 2 + 0.17)
    else:
        c.contact_col((x0 + x1) / 2, y0 + e, y1 - e, m1=False)
        if m1:
            c.rect("M1", (x0 + x1) / 2 - 0.17, y0, (x0 + x1) / 2 + 0.17, y1)


def wire(c, layer, pts, w):
    """Manhattan path through pts (list of (x, y)) as rectangles of width w."""
    for (xa, ya), (xb, yb) in zip(pts, pts[1:]):
        if abs(xa - xb) > 1e-9 and abs(ya - yb) > 1e-9:
            raise ValueError("non-manhattan segment")
        c.rect(layer, min(xa, xb) - w / 2, min(ya, yb) - w / 2,
               max(xa, xb) + w / 2, max(ya, yb) + w / 2)


def snapc(v):
    return snap(v)
