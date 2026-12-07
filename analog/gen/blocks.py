"""Periphery cells built with autocell.stack (netlist-driven place & route).

Every builder returns (Cell, spice_subckt). 3.3 V inputs from the controller
are level shifted to 0/VAPWR where they control 5 V nodes.
"""
from autocell import Dev, fit, netlist, stack
from bitcell import P

L5 = 0.6            # 5 V minimum L on the placement grid
LL = 2.28           # long L for mirrors (0.60 + 0.56 k keeps gates on grid)


def ls_devs(p, inp, o, ob):
    """Pass-gate input level shifter: o follows inp (0/VAPWR), ob = !o."""
    return [Dev(f"{p}n2", "n", 1.5, L5, [inp, o], ["VDPWR"]),
            Dev(f"{p}n1", "n", 1.5, L5, [ob, "VSS"], [inp]),
            Dev(f"{p}p", "p", 0.5, L5, [o, "VAPWR", ob], [ob, o])]


def build(ly, name, tiers, ports, width=None, **kw):
    if width:                     # fixed width: no slack to add
        c = stack(ly, name, tiers, ports, width=width, **kw)
    else:
        c = fit(stack, ly, name, tiers, ports, **kw)
    devs = [d for t in tiers for d in t["devs"]]
    return c, netlist(name, devs, list(c.info["ports"]), c.info["supplies"])


def ls2(ly, name="ls2"):
    """Level shifter with buffered outputs: Y = IN (0/VAPWR), YB = !IN."""
    devs = ls_devs("", "IN", "O", "OB") + [
        Dev("in", "n", 1.0, L5, ["Y", "VSS", "YB"], ["OB", "O"]),
        Dev("ip", "p", 1.9, L5, ["Y", "VAPWR", "YB"], ["OB", "O"])]
    ports = {"IN": ("M2", "t", 1.0), "VDPWR": ("M2", "t", 2.4),
             "Y": ("M2", "b", None), "YB": ("M2", "b", None)}
    return build(ly, name, [dict(devs=devs)], ports)


def lsw(ly, name="lsw"):
    """Level-shifted transmission gate: A-B closed when IN = 1."""
    devs = ls_devs("", "IN", "O", "OB") + [
        Dev("tn", "n", 1.9, L5, ["A", "B", "A"], ["O", "O"]),
        Dev("tp", "p", 1.9, L5, ["A", "B", "A"], ["OB", "OB"])]
    ports = {"IN": ("M2", "t", 1.0), "VDPWR": ("M2", "t", 2.4),
             "A": ("M2", "b", None), "B": ("M2", "b", None)}
    return build(ly, name, [dict(devs=devs)], ports)


GROUP_W = 2.0 + 16 * P().px    # one IO group of the array: 2.0 strap + 16 columns
CH_Y0 = 8.82                   # first channel line (on the router grid)
CH_P = 0.84                    # line pitch (a via pad on an M3 line needs 0.61)
CH_GAP = 14.0                  # channel height between the mux tier and the SA tier


def bl_x():
    """x of the 16 bit lines inside a group (origin = left edge of its strap)."""
    p = P()
    return [2.0 + 2 * p.px * q + x for q in range(8) for x in (p.bl_x, 2 * p.px - p.bl_x)]


def colgrp(ly, k, name=None):
    """Column periphery of IO group k (array columns 16k..16k+15), bottom-up:
    T0 column mux (TG per column, gates CS/CSB), routing channel with the
    global CS (M3) / CSB (M1) lines, T2 sense amp (VDPWR), T3 program PMOS /
    IO ground / ATEST switch, T4 level shifters (PRG, ATEST, CS[2k], CS[2k+1]).
    k = None: no CS level shifters (the group only taps the global CS lines).
    """
    name = name or (f"colgrp{k}" if k is not None else "colgrp_tap")
    t0 = []
    for q in range(8):
        a, b = 2 * q, 2 * q + 1
        x = 1.7 + 3.4 * q                   # under its bit-line pair
        t0 += [Dev(f"mn{q}", "n", 1.9, L5, [f"BL{a}", "IO", f"BL{b}"], [f"CS{a}", f"CS{b}"], x=x),
               Dev(f"mp{q}", "p", 1.9, L5, [f"BL{a}", "IO", f"BL{b}"], [f"CSB{a}", f"CSB{b}"], x=x)]
    t2 = [Dev("cl", "n", 1.9, L5, ["SN", "IO"], ["VCLAMP"]),
          Dev("ivn", "n", 1.0, L5, ["DOUT", "VSS"], ["SN"]),
          Dev("ld", "p", 1.9, LL, ["SN", "VDPWR", "SN", "VDPWR", "SN"], ["VBP"] * 4),
          Dev("pu", "p", 0.5, L5, ["SN", "VDPWR"], ["RDEN"]),
          Dev("ivp", "p", 1.0, L5, ["DOUT", "VDPWR"], ["SN"])]
    t3 = [Dev("iog", "n", 1.9, L5, ["IO", "VSS"], ["IOGND"]),
          Dev("atn", "n", 1.9, L5, ["IO", "ATB", "IO"], ["AO", "AO"]),
          Dev("prg", "p", 1.9, L5, ["VAPWR", "IO", "VAPWR"], ["POB", "POB"]),
          Dev("atp", "p", 1.9, L5, ["IO", "ATB", "IO"], ["AOB", "AOB"])]
    t4 = ls_devs("lp", "PRG", "PO", "POB") + ls_devs("la", "AT", "AO", "AOB")
    if k is not None:
        ca, cb = 2 * k, 2 * k + 1
        t4 += (ls_devs("lc0", "CSI0", "C0", "C0B") + ls_devs("lc1", "CSI1", "C1", "C1B")
               + [Dev("bn", "n", 1.0, L5, [f"CS{ca}", "VSS", f"CSB{ca}"], ["C0B", "C0"]),
                  Dev("bm", "n", 1.0, L5, [f"CS{cb}", "VSS", f"CSB{cb}"], ["C1B", "C1"]),
                  Dev("bp", "p", 1.9, L5, [f"CS{ca}", "VAPWR", f"CSB{ca}"], ["C0B", "C0"]),
                  Dev("bq", "p", 1.9, L5, [f"CS{cb}", "VAPWR", f"CSB{cb}"], ["C1B", "C1"])])
    tiers = [dict(devs=t0),
             dict(devs=t2, vdd="VDPWR", mirror=True, gap=CH_GAP),
             dict(devs=t3),
             dict(devs=t4, mirror=True)]
    W = GROUP_W
    lines = []
    for i in range(16):
        y = CH_Y0 + CH_P * i
        lines.append((f"CS{i}", "M3", (0, y - 0.14, W, y + 0.14)))
        lines.append((f"CSB{i}", "M1", (0, y - 0.14, W, y + 0.14)))
    for net, y in (("RDEN", 23.66), ("VCLAMP", 26.18), ("VBP", 28.70),
                   ("IOGND", 31.78), ("ATB", 34.30)):
        lines.append((net, "M3", (0, y - 0.14, W, y + 0.14)))
    ports = {f"BL{i}": ("M2", "b", x) for i, x in enumerate(bl_x())}
    for net, x in (("PRG", 3.86), ("AT", 9.46), ("CSI0", 15.06), ("CSI1", 20.66),
                   ("DOUT", 26.26)):
        if k is not None or not net.startswith("CSI"):
            ports[net] = ("M2", "t", x)
    # PMOS mux gates are reachable only from straight above: route them first
    order = [f"CSB{i}" for i in range(16)] + [f"CS{i}" for i in range(16)] + ["IO"]
    return build(ly, name, tiers, ports, width=W, lines=lines, route_order=order,
                 cost={"M2": (3, 1), "M3": (1, 3)}, edge_implants=True)


# ---- bottom-band blocks -------------------------------------------------------
# VCG_SEL (VS) / VCG_UNSEL (VU) sources and the VDAC -> analog test bus switch
VCG_CH = [("SSEL0", "VS", "VSS"), ("SSEL1", "VS", "VAPWR"), ("SSEL2", "VS", "VDAC"),
          ("SSEL3", "VS", "UA0"), ("USEL0", "VU", "VSS"), ("USEL1", "VU", "VAPWR"),
          ("USEL2", "VU", "VDAC"), ("USEL3", "VU", "UA0"), ("ATEST8", "ATB", "VDAC")]


def vcgsel(ly, name="vcgsel", per_tier=3):
    """Nine level-shifted transmission gates (one per VCG_CH entry), per_tier
    per tier. Digital inputs on the right edge, analog nets on the top edge (it
    sits in the bottom-left corner of the macro's band)."""
    tiers = []
    n = len(VCG_CH)
    for t in range((n + per_tier - 1) // per_tier):
        devs = []
        for k in range(per_tier * t, min(n, per_tier * t + per_tier)):
            inp, a, b = VCG_CH[k]
            devs += ls_devs(f"l{k}", inp, f"O{k}", f"OB{k}")
            devs += [Dev(f"tn{k}", "n", 1.9, L5, [a, b, a], [f"O{k}"] * 2),
                     Dev(f"tp{k}", "p", 1.9, L5, [a, b, a], [f"OB{k}"] * 2)]
        tiers.append(dict(devs=devs, mirror=(t % 2 == 1)))
    ports = {n: ("M2", "r", 1.62 + 2.24 * i)
             for i, n in enumerate([ch[0] for ch in VCG_CH] + ["VDPWR"])}
    ports.update({n: ("M2", "t", None) for n in ("VS", "VU", "ATB", "VDAC", "UA0")})
    return build(ly, name, tiers, ports)


def bias(ly, name="bias"):
    """Sense reference: I_u = (VDPWR - Vgs) / Rb into the NMOS diode (VBN), legs
    x1 (RDEN) + x1/x2/x4/x8 (IREF) summed into the PMOS diode VBP (the SA load
    gate). Clamp switches for the VCLAMP divider (resistors are separate
    cells: Rb VDPWR-VBN, chain VDPWR-VCLAMP-VA-VB-VC). RDEN=0: VBP = VDPWR
    (loads off) and VCLAMP = 0 (clamps off)."""
    def alt(a, b, n):
        return [a if i % 2 == 0 else b for i in range(n + 1)]
    legs = [Dev("nd", "n", 1.9, LL, alt("VEN", "VBN", 4), ["VBN"] * 4),
            Dev("l0", "n", 1.9, LL, ["VBP", "S0"], ["VBN"]),
            Dev("l1", "n", 1.9, LL, ["VBP", "S1"], ["VBN"]),
            Dev("l2", "n", 1.9, LL, alt("S2", "VBP", 2), ["VBN"] * 2),
            Dev("l3", "n", 1.9, LL, alt("S3", "VBP", 4), ["VBN"] * 4),
            Dev("l4", "n", 1.9, LL, alt("S4", "VBP", 8), ["VBN"] * 8)]
    sw = [Dev("en", "n", 1.9, L5, ["VEN", "VSS"], ["RDEN"]),
          Dev("s0", "n", 1.9, L5, ["S0", "VSS"], ["RDEN"]),
          Dev("s1", "n", 1.9, L5, ["S1", "VSS"], ["IREF0"]),
          Dev("s2", "n", 1.9, L5, ["S2", "VSS"], ["IREF1"]),
          Dev("s3", "n", 1.9, L5, ["S3", "VSS"], ["IREF2"]),
          Dev("s4", "n", 1.9, L5, ["S4", "VSS"], ["IREF3"]),
          Dev("ca", "n", 1.9, L5, ["VCLAMP", "VA"], ["CLMP0"]),
          Dev("cb", "n", 1.9, L5, ["VA", "VB"], ["CLMP1"]),
          Dev("ce", "n", 1.9, L5, ["VC", "VSS"], ["RDEN"]),
          Dev("cz", "n", 1.0, L5, ["VCLAMP", "VSS"], ["RDENB"]),
          Dev("iv", "n", 1.0, L5, ["RDENB", "VSS"], ["RDEN"]),
          Dev("pd", "p", 1.9, LL, alt("VBP", "VDPWR", 4), ["VBP"] * 4),
          Dev("po", "p", 0.5, L5, ["VBP", "VDPWR"], ["RDEN"]),
          Dev("ip", "p", 1.0, L5, ["RDENB", "VDPWR"], ["RDEN"])]
    tiers = [dict(devs=legs[:4], vdd="VDPWR"), dict(devs=legs[4:], vdd="VDPWR", mirror=True),
             dict(devs=sw, vdd="VDPWR")]
    ports = {n: ("M2", "t", None) for n in ("RDEN", "IREF0", "IREF1", "IREF2", "IREF3",
                                             "CLMP0", "CLMP1", "VBP", "VCLAMP")}
    for n in ("VBN", "VA", "VB", "VC"):
        ports[n] = ("M2", "b", None)
    return build(ly, name, tiers, ports)


def cmp(ly, name="cmp"):
    """VEE regulation comparator: VCMP = 1 when VDIV (= VEE/4) > VDAC.
    5 V two-stage comparator (long-L tails gated by PEN), 5 V inverter, then a
    VDPWR inverter for the 3.3 V output."""
    LT = 4.52
    t5 = [Dev("t1", "n", 0.5, LT, ["TAIL", "T1"], ["PEN"]),
          Dev("t2", "n", 0.5, LT, ["T1", "T2"], ["PEN"]),
          Dev("t3", "n", 0.5, LT, ["T2", "VSS"], ["PEN"]),
          Dev("m1", "n", 1.9, 1.16, ["X", "TAIL", "X"], ["VDAC"] * 2),
          Dev("m2", "n", 1.9, 1.16, ["O1", "TAIL", "O1"], ["VDIV"] * 2),
          Dev("k1", "n", 0.5, LT, ["O2", "K1"], ["PEN"]),
          Dev("k2", "n", 0.5, LT, ["K1", "K2"], ["PEN"]),
          Dev("k3", "n", 0.5, LT, ["K2", "VSS"], ["PEN"]),
          Dev("pz", "n", 0.5, L5, ["O2", "VSS"], ["PENB"]),
          Dev("i1n", "n", 0.5, L5, ["O3", "VSS"], ["O2"]),
          Dev("p1", "p", 1.9, 1.16, ["X", "VAPWR"], ["X"]),
          Dev("p2", "p", 1.9, 1.16, ["O1", "VAPWR"], ["X"]),
          Dev("ps", "p", 1.9, L5, ["O2", "VAPWR"], ["O1"]),
          Dev("i1p", "p", 1.0, L5, ["O3", "VAPWR"], ["O2"])]
    t3 = [Dev("i2n", "n", 0.5, L5, ["VCMP", "VSS"], ["O3"]),
          Dev("ibn", "n", 0.5, L5, ["PENB", "VSS"], ["PEN"]),
          Dev("i2p", "p", 1.0, L5, ["VCMP", "VDPWR"], ["O3"]),
          Dev("ibp", "p", 1.0, L5, ["PENB", "VDPWR"], ["PEN"])]
    tiers = [dict(devs=t3, vdd="VDPWR", mirror=True), dict(devs=t5)]
    ports = {"PEN": ("M2", "t", None), "VCMP": ("M2", "t", None),
             "VDAC": ("M2", "b", None), "VDIV": ("M2", "b", None)}
    return build(ly, name, tiers, ports)


def pumpdrv(ly, name="pumpdrv"):
    """Pump clock drivers (VDPWR: CK = PCLK, CKB = !PCLK) and the pump input
    switch VAPWR -> N0 (PMOS, on while PEN = 1)."""
    t0 = [Dev("an", "n", 1.0, L5, ["A", "VSS"], ["PCLK"]),
          Dev("bn", "n", 1.9, L5, ["B", "VSS"], ["A"]),
          Dev("cn", "n", 1.9, L5, ["CK", "VSS", "CK", "VSS", "CK"], ["A"] * 4),
          Dev("dn", "n", 1.9, L5, ["CKB", "VSS", "CKB", "VSS", "CKB"], ["B"] * 4),
          Dev("ap", "p", 1.9, L5, ["A", "VDPWR"], ["PCLK"]),
          Dev("bp", "p", 1.9, L5, ["B", "VDPWR", "B"], ["A"] * 2),
          Dev("cp", "p", 1.9, L5, ["CK", "VDPWR", "CK", "VDPWR", "CK", "VDPWR", "CK"], ["A"] * 6),
          Dev("dp", "p", 1.9, L5, ["CKB", "VDPWR", "CKB", "VDPWR", "CKB", "VDPWR", "CKB"], ["B"] * 6)]
    t1 = ls_devs("l", "PEN", "O", "OB") + [
        Dev("sw", "p", 1.9, L5, ["N0", "VAPWR", "N0"], ["OB", "OB"])]
    tiers = [dict(devs=t0, vdd="VDPWR", mirror=True), dict(devs=t1)]
    ports = {"PCLK": ("M2", "t", None), "PEN": ("M2", "t", None),
             "CK": ("M2", "b", None), "CKB": ("M2", "b", None), "N0": ("M2", "b", None)}
    return build(ly, name, tiers, ports)


def pdiode(ly, name="pdiode"):
    """Pump diode A -> K: PMOS with gate = K, in its own n-well (net NW) that
    two small PMOS switch to max(A, K) (no forward-biased well junctions)."""
    devs = [Dev("m", "p", 1.9, L5, ["A", "K"], ["K"]),
            Dev("b1", "p", 0.5, L5, ["A", "NW"], ["K"]),
            Dev("b2", "p", 0.5, L5, ["K", "NW"], ["A"])]
    ports = {"A": ("M2", "t", None), "K": ("M2", "t", None)}
    return build(ly, name, [dict(devs=devs, vdd="NW")], ports)


def dacls(ly, name="dacls"):
    """DAC input stage: DACD level shifted to a 0/VAPWR square wave (Y)."""
    devs = ls_devs("", "DACD", "O", "OB") + [
        Dev("in", "n", 1.0, L5, ["Y", "VSS"], ["OB"]),
        Dev("ip", "p", 1.9, L5, ["Y", "VAPWR"], ["OB"])]
    ports = {"DACD": ("M2", "t", None), "VDPWR": ("M2", "t", None),
             "Y": ("M2", "b", None)}
    return build(ly, name, [dict(devs=devs)], ports)


if __name__ == "__main__":
    import os
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
    from autocell import label
    from gf180 import new_layout, write
    import drc
    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)
    which = sys.argv[2:] or ["ls2", "lsw"]
    for nm in which:
        ly = new_layout()
        c, sp = (colgrp(ly, None if nm == "colgrp_tap" else int(nm[6:]))
                 if nm.startswith("colgrp") else globals()[nm](ly))
        label(c)
        g = os.path.join(out, nm + ".gds")
        write(ly, g)
        open(os.path.join(out, nm + ".spice"), "w").write(sp)
        print(nm, "size", c.info["w"], c.info["h"])
        drc.check(g, os.path.join(out, nm + ".spice"), nm)
