"""Periphery cells built with autocell.stack (netlist-driven place & route).

Every builder returns (Cell, spice_subckt). 3.3 V inputs from the controller
are level shifted to 0/VAPWR where they control 5 V nodes.
"""
from autocell import Dev, fit, netlist, stack

L5 = 0.6            # 5 V minimum L on the placement grid
LL = 2.28           # long L for mirrors (0.60 + 0.56 k keeps gates on grid)


def ls_devs(p, inp, o, ob):
    """Pass-gate input level shifter: o follows inp (0/VAPWR), ob = !o."""
    return [Dev(f"{p}n2", "n", 1.5, L5, [inp, o], ["VDPWR"]),
            Dev(f"{p}n1", "n", 1.5, L5, [ob, "VSS"], [inp]),
            Dev(f"{p}p", "p", 0.5, L5, [o, "VAPWR", ob], [ob, o])]


def build(ly, name, tiers, ports, width=None, **kw):
    from router import RouteError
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


GROUP_W = 29.2                 # one IO group of the array: 2.0 strap + 16 x 1.70
CH_Y0 = 8.82                   # first channel line (on the router grid)
CH_P = 0.84                    # line pitch (a via pad on an M3 line needs 0.61)
CH_GAP = 14.0                  # channel height between the mux tier and the SA tier


def bl_x(p):
    """x of the 16 bit lines inside a group (origin = left edge of its strap)."""
    out = []
    for q in range(8):
        out += [2.0 + 3.4 * q + 0.36, 2.0 + 3.4 * q + 3.04]
    return out


def colgrp(ly, k, name=None):
    """Column periphery of IO group k (array columns 16k..16k+15), bottom-up:
    T0 column mux (TG per column, gates CS/CSB), routing channel with the
    global CS (M3) / CSB (M1) lines, T2 sense amp (VDPWR), T3 program PMOS /
    IO ground / ATEST switch, T4 level shifters (PRG, ATEST, CS[2k], CS[2k+1]).
    """
    name = name or f"colgrp{k}"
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
    ca, cb = 2 * k, 2 * k + 1
    t4 = (ls_devs("lp", "PRG", "PO", "POB") + ls_devs("la", "AT", "AO", "AOB")
          + ls_devs("lc0", "CSI0", "C0", "C0B") + ls_devs("lc1", "CSI1", "C1", "C1B")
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
    ports = {f"BL{i}": ("M2", "b", x) for i, x in enumerate(bl_x(None))}
    for net, x in (("PRG", 3.86), ("AT", 9.46), ("CSI0", 15.06), ("CSI1", 20.66),
                   ("DOUT", 26.26)):
        ports[net] = ("M2", "t", x)
    # PMOS mux gates are reachable only from straight above: route them first
    order = [f"CSB{i}" for i in range(16)] + [f"CS{i}" for i in range(16)] + ["IO"]
    return build(ly, name, tiers, ports, width=W, lines=lines, route_order=order,
                 cost={"M2": (3, 1), "M3": (1, 3)})


if __name__ == "__main__":
    import os
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
    from autocell import label
    from gf180 import new_layout, write
    import drc
    import lvs
    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)
    which = sys.argv[2:] or ["ls2", "lsw"]
    for nm in which:
        ly = new_layout()
        c, sp = (colgrp(ly, int(nm[6:])) if nm.startswith("colgrp") else globals()[nm](ly))
        label(c)
        g = os.path.join(out, nm + ".gds")
        write(ly, g)
        open(os.path.join(out, nm + ".spice"), "w").write(sp)
        print(nm, "size", c.info["w"], c.info["h"])
        drc.run(g, nm, quiet=False)
        lvs.run(g, os.path.join(out, nm + ".spice"), nm)
