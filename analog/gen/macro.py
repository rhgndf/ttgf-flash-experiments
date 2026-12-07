"""fgflash_core: the analog hard macro (flash array + periphery).

Floorplan (macro coordinates, um; W x H = 554.40 x 203.84):

    top edge   118 logic pins (Metal2, x = 0.28 + 0.56 k)
    y 153.86   column periphery: 16 x colgrp (one per IO group; group k < 8
               level-shifts CS[2k], CS[2k+1] onto the CS lines shared by all
               groups), feed-through buses RDEN/VCLAMP/VBP/IOGND/ATB leave on
               the right
    y 33.00    flash array 16 x 256 (fg_array), VSS bar below it
    y 1.68     bottom band: VCG source select, VEE/4 divider, DAC (level
               shifter, 2 x (1 Mohm + 1 pF))
    left       row-driver column (16 x rowdrv_r<r>) carrying 21 M3 feed tracks
               (CGS0-15 from the top pins, VS, VU, VDPWR, VAPWR, VSS)
    right      power drops for the colgrp rails, VEE bus (EG lines), 16 WL feed
               tracks, then bias, comparator, pump drivers, 6 MOM caps and 7
               diode cells of the erase pump
    bottom     UA0 / UA1 (Metal3)

Power: horizontal Metal3 straps (VGND, VDPWR, VAPWR) over the top rows of the
array and over the divider, for the top-level Metal4 stripes. Everything that
is not wired by construction is connected by the grid router.

usage: python3 macro.py OUTDIR [--no-check]
writes OUTDIR/fgflash_core.gds and .spice, then runs DRC and LVS.
"""
import math
import os
import sys

from autocell import label as label_stack
from bitcell import P, array as fg_array, array_netlist, label_array
from blocks import (GROUP_W, VCG_CH, bias, cmp, colgrp, dacls, pdiode, pumpdrv,
                    vcgsel)
from cells5v import RD_TRACKS, RD_W, row_driver2, row_driver2_netlist
from gf180 import Cell, new_layout, write
from passives import hres_chain, hres_netlist, mom, moscap, moscap_netlist
from router import Router

NG = 16                        # IO groups of 16 columns (two banks of 8)
PIN_X0, PIN_P = 0.28, 0.56

# vertical plan
YB0 = 1.68                     # bottom band
YA0 = 33.00                    # array
YC0 = 153.86                   # colgrp row (= 0.14 mod 0.28: its grid on the macro grid)
AX0 = 16.00                    # array / colgrp row x
RDX = 0.34                     # row-driver column x (tracks land on the pin grid)
# right of the array (laid out for 8 groups, shifted for NG): first WL feed
# track (pin grid), right block region (0.28 grid), macro width (x 1.12 um)
_DX = (NG - 8) * GROUP_W
WL_X0 = round(PIN_X0 + math.ceil((256.76 + _DX - PIN_X0) / PIN_P - 1e-6) * PIN_P, 2)
RX0 = round(0.06 + math.ceil((266.06 + _DX - 0.06) / 0.28 - 1e-6) * 0.28, 2)
W = round(math.ceil((RX0 + 54.26) / 1.12 - 1e-6) * 1.12, 2)
H = 203.84

# ---- netlist pins ---------------------------------------------------------------
LOGIC_PINS = (
    [f"WL[{i}]" for i in range(16)] + [f"CGS[{i}]" for i in range(16)]
    + [f"CS[{i}]" for i in range(16)] + [f"PRG[{i}]" for i in range(NG)]
    + ["IOGND", "RDEN"] + [f"IREF[{i}]" for i in range(4)] + [f"CLMP[{i}]" for i in range(2)]
    + [f"SSEL[{i}]" for i in range(4)] + [f"USEL[{i}]" for i in range(4)]
    + ["DACD", "PEN", "PCLK", "PDIS"] + [f"ATEST[{i}]" for i in range(NG + 1)]
    + [f"DOUT[{i}]" for i in range(NG)] + ["VCMP"])


def onx(x):
    """Nearest pin-grid x."""
    return round(PIN_X0 + round((x - PIN_X0) / PIN_P) * PIN_P, 3)


def gx(x):
    """x (rounded down) where an autocell block's grid lands on the macro grid."""
    return round((x - 0.06) // 0.28 * 0.28 + 0.06, 3)


def gy(y):
    return round((y - 0.14) // 0.28 * 0.28 + 0.14, 3)


class Macro:
    def __init__(self):
        self.ly = new_layout()
        self.c = Cell(self.ly, "fgflash_core")
        self.subckts = {}          # name -> spice text
        self.inst = []             # (inst name, subckt, [nets in port order])
        self.nets = {}             # net -> [pins] for the router
        self.pins = {}             # top-level pin -> (layer, box)
        self.keepout = []
        self.top_x = set()         # x of the top-edge pins

    # ---- helpers ---------------------------------------------------------------
    def put(self, cell, x, y, mirror=False):
        self.c.place(cell, x, y, mirror_x=mirror)

    def pin(self, net, layer, box):
        self.nets.setdefault(net, []).append((layer, box))

    def tf(self, box, x, y):
        return (box[0] + x, box[1] + y, box[2] + x, box[3] + y)

    def subckt(self, text):
        name = text.split()[1]
        self.subckts.setdefault(name, text)
        return name

    def instance(self, iname, text, netmap):
        """Instance of the subckt in `text`; its ports are mapped by netmap
        (missing ports keep their own name)."""
        name = self.subckt(text)
        ports = text.splitlines()[0].split()[2:]
        self.inst.append((iname, name, [netmap.get(p, p) for p in ports]))

    def stack_block(self, iname, builder, x, y, netmap=None, prebuilt=None, **kw):
        """Place an autocell block; its ports become router pins of the
        mapped nets (supplies: VSS -> VGND)."""
        netmap = dict(VSS="VGND", **(netmap or {}))
        c, sp = prebuilt or builder(self.ly, **kw)
        self.put(c, x, y)
        for net, pbs in c.info["ports"].items():
            for layer, b in pbs:
                self.pin(netmap.get(net, net), layer, self.tf(b, x, y))
        for net in c.info["supplies"]:
            rails = [("M1", self.tf(b, x, y)) for _, b in rails_of(c, net)]
            gnet = netmap.get(net, net)
            if gnet in ("VGND", "VDPWR", "VAPWR"):
                self.pin(gnet, "ANY", rails)
        self.instance(iname, sp, netmap)
        return c

    # ---- build -----------------------------------------------------------------
    def build(self):
        self.array()
        self.colgrps()
        self.rowdrivers()
        self.right_side()
        self.band()
        self.right_blocks()
        self.top_pins()
        self.route()
        self.c.rect("PR_BNDRY", 0, 0, W, H)

    def array(self):
        p = P()
        self.p = p
        cols = 16 * NG
        arr, info = fg_array(self.ly, p, 16, cols, tun="nnnnpppp")
        # net names inside the array cell: without them LVS has to match the
        # identical bits by topology alone (and never finishes)
        label_array(arr, p, info, 16, cols)
        self.ai = info
        self.put(arr, AX0, YA0)
        self.ax1 = AX0 + info["width"]
        self.ya1 = YA0 + info["height"]
        self.instance("Xarray", array_netlist(p, 16, cols, tun="nnnnpppp"),
                      dict({f"CG{r}": f"CG{r}" for r in range(16)}, VSS="VGND",
                           **{f"EG{r}": "VEE" for r in range(16)},
                           **{f"SL{k}": "VGND" for k in range(cols // 2)},
                           **{f"WL{r}": f"WL[{r}]" for r in range(16)}))
        c = self.c
        # VSS bar under the array: source lines and VSS straps end on it
        yb = (YA0 - 1.6, YA0 - 0.6)
        c.rect("M1", AX0, yb[0], self.ax1, yb[1])
        for xs, w in [(x, 0.38) for x in info["sl_x"]] + [(x, 0.6) for x in info["vss_x"]]:
            x = AX0 + xs
            c.rect("M2", x - w / 2, yb[0], x + w / 2, YA0 + 0.2)
            c.via_col("V1", x, yb[0] + 0.05, yb[1] - 0.05)
        # power straps over the top rows of the array (M3), V2 onto the VSS straps
        y1 = self.ya1
        self.straps_top = {"VGND": (y1 - 9.8, y1 - 7.0), "VDPWR": (y1 - 6.4, y1 - 3.6),
                           "VAPWR": (y1 - 3.0, y1 - 0.2)}
        self.drop_x = {"VGND": (self.ax1 + 0.3, self.ax1 + 0.9),
                       "VDPWR": (self.ax1 + 1.3, self.ax1 + 1.9),
                       "VAPWR": (self.ax1 + 2.3, self.ax1 + 2.9)}
        for net, (s0, s1) in self.straps_top.items():
            box = (14.78, s0, self.ax1 + 2.9, s1)
            c.rect("M3", *box)
            self.pin(net, "M3", box)
            self.power_pin(net, box)
            if net == "VGND":
                for xs in info["vss_x"]:
                    c.via_col("V2", AX0 + xs, s0 + 0.1, s1 - 0.1)

    def power_pin(self, net, box):
        self.pins.setdefault(net, []).append(("M3", box))

    def colgrps(self):
        c = self.c
        p = self.p
        self.cg_ports = {}
        plain = None               # groups 8.. tap the CS lines driven by 0..7
        for k in range(NG):
            if k < 8:
                cell, sp = colgrp(self.ly, k, name=f"colgrp{k}")
            elif plain is None:
                cell, sp = plain = colgrp(self.ly, None)
            else:
                cell, sp = plain
            # net names inside the group: its 16 column switches are alike, so
            # without them LVS pairs the cs/csb/BL pins differently per group
            if k <= 8:
                label_stack(cell)
            x = AX0 + k * GROUP_W
            self.put(cell, x, YC0)
            netmap = dict(VSS="VGND", ATB="UA1", PRG=f"PRG[{k}]", AT=f"ATEST[{k}]",
                          CSI0=f"CS[{2 * k}]", CSI1=f"CS[{2 * k + 1}]", DOUT=f"DOUT[{k}]",
                          **{f"BL{i}": f"BL{16 * k + i}" for i in range(16)},
                          **{f"CS{i}": f"cs{i}" for i in range(16)},
                          **{f"CSB{i}": f"csb{i}" for i in range(16)})
            self.instance(f"Xcg{k}", sp, netmap)
            # top ports: M2 riser + landing pad (the groups are off the 0.28 grid)
            for net in ("PRG", "AT", "CSI0", "CSI1", "DOUT"):
                if net not in cell.info["ports"]:
                    continue
                _, b = cell.info["ports"][net][0]
                xc = x + (b[0] + b[2]) / 2
                yt = YC0 + b[3]
                c.rect("M2", xc - 0.14, yt - 0.2, xc + 0.14, yt + 0.6)
                pad = (xc - 0.42, yt + 0.6, xc + 0.42, yt + 1.2)
                c.rect("M2", *pad)
                self.pin(netmap[net], "M2", pad)
            if k == NG - 1:
                self.cg_cell = cell
        self.yc1 = YC0 + self.cg_cell.info["h"]
        xr = AX0 + NG * GROUP_W
        self.keepout.append((AX0, YA0, self.ax1, self.yc1))      # array + colgrp row
        # bit lines: array top -> colgrp bottom port (ports sit on the colgrp's
        # routing grid, up to 0.14 off the bit line: jog half way)
        yj = (self.ya1 + YC0) / 2
        for i, xb in enumerate(self.ai["bl_x"]):
            k, j = divmod(i, 16)
            _, pb = self.cg_cell.info["ports"][f"BL{j}"][0]
            xa, xp = AX0 + xb, AX0 + k * GROUP_W + (pb[0] + pb[2]) / 2
            c.rect("M2", xa - 0.15, self.ya1 - 0.2, xa + 0.15, yj + 0.14)   # array BL width
            c.rect("M2", min(xa, xp) - 0.14, yj - 0.14, max(xa, xp) + 0.14, yj + 0.14)
            c.rect("M2", xp - 0.14, yj - 0.14, xp + 0.14, YC0 + pb[3])
        # feed-through buses leave on the right (M3 stubs over the power drops)
        for net in ("RDEN", "VCLAMP", "VBP", "IOGND", "ATB"):
            for layer, b in self.cg_cell.info["ports"][net]:
                if layer == "M3" and b[2] >= GROUP_W - 1e-6:
                    y0, y1 = YC0 + b[1], YC0 + b[3]
                    stub = (xr - 0.5, y0, self.ax1 + 4.5, y1)
                    c.rect("M3", *stub)
                    self.pin("UA1" if net == "ATB" else net, "M3",
                             (self.ax1 + 3.4, y0, self.ax1 + 4.5, y1))
        # rails -> power drops (M1 extensions + V1)
        for net, dnet in (("VSS", "VGND"), ("VAPWR", "VAPWR"), ("VDPWR", "VDPWR")):
            d0, d1 = self.drop_x[dnet]
            vy = []                              # via rows >= 0.52 apart (abutting rails)
            for _, b in rails_of(self.cg_cell, net):
                y0, y1 = YC0 + b[1], YC0 + b[3]
                c.rect("M1", xr - 0.3, y0, d1, y1)
                for yy in ((y0 + y1) / 2,) if y1 - y0 < 0.9 else (y0 + 0.3, y1 - 0.3):
                    if all(abs(yy - u) >= 0.52 for u in vy):
                        vy.append(yy)
                        c.via_row("V1", d0 + 0.05, d1 - 0.05, yy)
        top = max(YC0 + b[3] for _, b in rails_of(self.cg_cell, "VSS"))
        for dnet, (d0, d1) in self.drop_x.items():
            s0, s1 = self.straps_top[dnet]
            c.rect("M2", d0, s0, d1, top)
            c.via_col("V2", (d0 + d1) / 2, s0 + 0.1, s1 - 0.1)

    def rowdrivers(self):
        c = self.c
        p = self.p
        cg_y = (p.cg_c0 + p.cg_c1) / 2
        for r in range(16):
            cell = row_driver2(self.ly, r)
            axis = YA0 + p.py + (r // 2) * 2 * p.py
            self.put(cell, RDX, axis, mirror=(r % 2 == 0))
            self.instance(f"Xrd{r}", row_driver2_netlist(r),
                          {f"CGS{r}": f"CGS[{r}]", "CG": f"CG{r}", "VSS": "VGND",
                           "VSSN": "VGND"})
            y = axis + cg_y if r % 2 else axis - cg_y
            c.rect("M1", RDX + RD_W - 0.3, y - 0.17, AX0 + 0.4, y + 0.17)
        self.keepout.append((RDX, YA0, RDX + RD_W, self.ya1))
        tx = {n: RDX + 0.50 + 0.56 * k for k, n in enumerate(RD_TRACKS)}
        self.rd_tx = tx
        for r in range(16):                       # CGS feed tracks up to the pins
            x = tx[f"CGS{r}"]
            c.rect("M3", x - 0.14, self.ya1 - 0.1, x + 0.14, H - 0.2)
            self.top_pin(f"CGS[{r}]", x, via=True)
        for net in ("VS", "VU", "VDPWR", "VAPWR", "VSS"):   # stubs below the column
            x = tx[net]
            box = (x - 0.14, YA0 - 2.8, x + 0.14, YA0 + 0.1)
            c.rect("M3", *box)
            self.pin("VGND" if net == "VSS" else net, "M3", box)

    def right_side(self):
        """VEE bus (EG lines) and the WL feed tracks."""
        c = self.c
        x1 = self.ax1
        vx = (x1 + 3.4, x1 + 4.6)
        c.rect("M2", vx[0], YA0 - 2.8, vx[1], self.ya1 - 0.4)
        self.pin("VEE", "M2", (vx[0], YA0 - 2.8, vx[1], YA0 - 1.0))
        for r, ry in enumerate(self.ai["rows"]):
            y = YA0 + ry["eg"]
            c.rect("M1", x1 - 0.2, y - 0.17, vx[1], y + 0.17)
            c.via_row("V1", vx[0] + 0.1, vx[1] - 0.1, y)
            # WL: M1 extension -> via stack -> M3 track -> top pin
            y = YA0 + ry["wl"]
            x = WL_X0 + 0.56 * r
            c.rect("M1", x1 - 0.2, y - 0.17, x + 0.19, y + 0.17)
            c.rect_c("V1", x, y, 0.26, 0.26)
            c.rect_c("M2", x, y, 0.38, 0.38)
            c.rect_c("V2", x, y, 0.26, 0.26)
            c.rect("M3", x - 0.14, y - 0.19, x + 0.14, H - 0.2)
            self.top_pin(f"WL[{r}]", x, via=True)

    def top_pin(self, name, x, via=False):
        """Logic pin on the top edge (M2, 0.28 x 1.0). via=True: drop a V2 onto
        an M3 feed track ending below it."""
        box = (x - 0.14, H - 1.0, x + 0.14, H)
        self.c.rect("M2", *box)
        self.pins[name] = ("M2", box)
        self.top_x.add(round(x, 3))
        if via:
            self.c.rect_c("V2", x, H - 0.5, 0.26, 0.26)
        else:
            self.pin(name, "M2", box)

    # ---- bottom band -------------------------------------------------------------
    def band(self):
        c = self.c
        # VCG source select (inputs on the right edge, analog nets on top)
        self.stack_block("Xvcg", vcgsel_band, 0.34, YB0 + 0.14,
                         dict({ch[0]: ch[0][:-1] + f"[{ch[0][-1]}]" for ch in VCG_CH},
                              ATEST8=f"ATEST[{NG}]", ATB="UA1"))
        # VEE/4 divider: 20 x 166.78 um strips = 10 Mohm, tap after 15 strips
        div = hres_chain(self.ly, "rdiv", 20, 166.78, taps=(15,))
        dx = 23.52
        self.put(div, dx, YB0)
        self.passive("Xdiv", div, dx, YB0, hres_netlist("rdiv", 20, 166.78, taps=(15,)),
                     dict(A="VEE", T15="VDIV", B="VGND", VSS="VGND"))
        # power straps over the divider
        self.straps_bot = {"VGND": (YB0 + 3.0, YB0 + 5.8), "VDPWR": (YB0 + 6.4, YB0 + 9.2),
                           "VAPWR": (YB0 + 9.8, YB0 + 12.6)}
        for net, (s0, s1) in self.straps_bot.items():
            box = (dx + 2.0, s0, dx + div.info["w"] - 2.0, s1)
            c.rect("M3", *box)
            self.pin(net, "M3", box)
            self.power_pin(net, box)
        # DAC: level shifter -> 1 Mohm -> 1 pF -> 1 Mohm -> 1 pF (VDAC)
        x = 193.54
        self.stack_block("Xdls", dacls, x, YB0 + 0.14, dict(Y="DACY"))
        rdac = hres_chain(self.ly, "rdac", 20, 16.70)
        sp = hres_netlist("rdac", 20, 16.70)
        for k, (rx, a, b) in enumerate(((200.48, "DACY", "DACN1"), (220.08, "DACN1", "VDAC"))):
            self.put(rdac, rx, YB0)
            self.passive(f"Xrdac{k}", rdac, rx, YB0, sp, dict(A=a, B=b, VSS="VGND"))
        cap = moscap(self.ly, "mcap", 24.0, 8.44)
        sp = moscap_netlist("mcap", 24.0, 8.44)
        for k, (cx, g) in enumerate(((240.24, "DACN1"), (260.68, "VDAC"))):
            self.put(cap, cx, YB0 + 0.04)
            self.passive(f"Xcdac{k}", cap, cx, YB0 + 0.04, sp, dict(G=g, VSS="VGND"))

    def passive(self, iname, cell, x, y, sp, netmap):
        for net, (layer, b) in cell.info["ports"].items():
            n = netmap.get(net, net)
            if n == "VGND" and net == "VSS":
                self.pin(n, "ANY", [(layer, self.tf(b, x, y))])
            else:
                self.pin(n, layer, self.tf(b, x, y))
        self.instance(iname, sp, netmap)

    # ---- right blocks --------------------------------------------------------------
    def right_blocks(self):
        yt = H - 4.2
        b = self.stack_block("Xbias", bias, RX0, gy(yt - 24.36),
                             {f"IREF{i}": f"IREF[{i}]" for i in range(4)} |
                             {f"CLMP{i}": f"CLMP[{i}]" for i in range(2)})
        # clamp chain VDPWR - VCLAMP - VA - VB - VC (30k units) and Rb (400k)
        rcl = hres_chain(self.ly, "rclamp", 18, 10.0, taps=(10, 11, 13))
        x = RX0 + b.info["w"] + 1.4
        self.put(rcl, x, yt - rcl.info["h"])
        self.passive("Xrcl", rcl, x, yt - rcl.info["h"],
                     hres_netlist("rclamp", 18, 10.0, taps=(10, 11, 13)),
                     dict(A="VDPWR", T10="VCLAMP", T11="VA", T13="VB", B="VC", VSS="VGND"))
        y = gy(yt - 24.36) - 3.0
        rb = hres_chain(self.ly, "rbias", 10, 13.4)
        self.put(rb, RX0 - 0.06, y - rb.info["h"])
        self.passive("Xrb", rb, RX0 - 0.06, y - rb.info["h"], hres_netlist("rbias", 10, 13.4),
                     dict(A="VDPWR", B="VBN", VSS="VGND"))
        y = gy(y - rb.info["h"] - 2.0 - 16.24)
        self.stack_block("Xcmp", cmp, RX0, y)
        y = gy(y - 2.24 - 16.24)
        self.stack_block("Xpdrv", pumpdrv, RX0, y, dict(N0="PN0", CK="PCK", CKB="PCKB"))
        y -= 2.24
        # pump: 6 x 0.3 pF MOM (2 columns) + 7 diode cells (own n-wells)
        cap = mom(self.ly, "mom", 37, 21.5)
        cw, ch = cap.info["w"], cap.info["h"]
        for k in range(6):
            cx = RX0 - 0.06 + (k % 2) * (cw + 1.4)
            cy = y - (k // 2 + 1) * (ch + 1.4)
            self.put(cap, cx, cy)
            for net, (layer, bb) in cap.info["ports"].items():
                self.pin(f"PN{k + 1}" if net == "A" else ("PCK" if k % 2 == 0 else "PCKB"),
                         layer, self.tf(bb, cx, cy))
        dx = gx(RX0 + 2 * (cw + 1.4) + 0.3)
        dcell = pdiode(self.ly)
        for k in range(7):
            dy = gy(y - (k + 1) * 9.24)
            a, kk = f"PN{k}", ("VEE" if k == 6 else f"PN{k + 1}")
            self.stack_block(f"Xd{k}", None, dx, dy, dict(A=a, K=kk, NW=f"pnw{k}"),
                             prebuilt=dcell)

    def top_pins(self):
        """Pins of everything that is routed (not fed by a track), spread over
        the top edge above the blocks they serve."""
        used = self.top_x

        def free(x):
            x = onx(x)
            while any(abs(x - u) < 0.5 for u in used):
                x += PIN_P
            used.add(x)
            return x
        # colgrp pins right above their landing pads
        for k in range(NG):
            cs = [f"CS[{2 * k}]", f"CS[{2 * k + 1}]"] if k < 8 else []
            for net in [f"PRG[{k}]", f"ATEST[{k}]"] + cs + [f"DOUT[{k}]"]:
                pad = [b for l, b in self.nets[net] if l == "M2"][0]
                self.top_pin(net, free((pad[0] + pad[2]) / 2))
        x = RX0 + 0.5
        for net in (["RDEN", "IOGND"] + [f"IREF[{i}]" for i in range(4)]
                    + [f"CLMP[{i}]" for i in range(2)] + ["PEN", "PCLK", "VCMP", "DACD", "PDIS"]
                    + [f"SSEL[{i}]" for i in range(4)] + [f"USEL[{i}]" for i in range(4)]
                    + [f"ATEST[{NG}]"]):
            x = free(x)
            self.top_pin(net, x)
            x += 2 * PIN_P
        # analog pins at the bottom edge (M3), above ua[0] / ua[1]
        # die x of ua[0] / ua[1] (309.40 / 265.72) minus the macro x (4.48)
        for net, cx in (("UA0", 304.92), ("UA1", 261.24)):   # UA1 = analog test bus
            box = (cx - 1.5, 0.0, cx + 1.5, 1.5)
            self.c.rect("M3", *box)
            self.pins[net] = ("M3", box)
            self.pin(net, "M3", box)

    # ---- routing -------------------------------------------------------------------
    def route(self):
        nets = {n: p for n, p in self.nets.items() if len(p) > 1 and n != "PDIS"}
        rt = Router(self.c, (0.28, 0.28, W - 0.28, H - 0.28), keepout=self.keepout,
                    cost={"M1": (6, 6), "M2": (2, 3), "M3": (3, 2)}, hweight=1.2)
        rt.add_obstacles_from_cell(self.nets)
        sig = sorted((n for n in nets if n not in ("VGND", "VDPWR", "VAPWR")),
                     key=lambda n: -len(nets[n]))
        order = sig + ["VGND", "VDPWR", "VAPWR"]
        rt.route_all(nets, order, tries=int(os.environ.get("MACRO_TRIES", "8")),
                     log=lambda m: print(m, flush=True))
        rt.commit()
        self.rt = rt

    # ---- outputs -------------------------------------------------------------------
    def labels(self):
        for name, v in self.pins.items():
            for layer, b in (v if isinstance(v, list) else [v]):
                self.c.rect(layer + "_LBL", *b)
                self.c.label(layer + "_LBL", name, (b[0] + b[2]) / 2, (b[1] + b[3]) / 2)

    def netlist(self):
        ports = LOGIC_PINS + ["UA0", "UA1", "VDPWR", "VAPWR", "VGND"]
        out = [s for s in self.subckts.values()]
        out.append(".SUBCKT fgflash_core " + " ".join(ports))
        for iname, sub, nets in self.inst:
            out.append(f"{iname} " + " ".join(nets) + f" {sub}")
        out.append(".ENDS")
        return "\n".join(out) + "\n"


def rails_of(cell, net):
    """The full-width M1 supply rails of an autocell block."""
    w = cell.info["w"]
    return [(l, b) for l, b in cell.info["rails"][net]
            if l == "M1" and b[0] <= 1e-6 and b[2] >= w - 1e-6]


def vcgsel_band(ly, name="vcgsel"):
    """vcgsel with its digital inputs on the right edge and the analog nets on
    top (it sits in the bottom-left corner of the band)."""
    import blocks
    orig = blocks.build

    def build(ly_, name_, tiers, ports, **kw):
        ports = {n: ("M2", "r", 1.62 + 2.24 * i) for i, n in
                 enumerate([ch[0] for ch in VCG_CH] + ["VDPWR"])}
        ports.update({n: ("M2", "t", None) for n in ("VS", "VU", "ATB", "VDAC", "UA0")})
        ports["UA0"] = ("M2", "t", None)
        return orig(ly_, name_, tiers, ports, **kw)
    blocks.build = build
    try:
        return blocks.vcgsel(ly, name)
    finally:
        blocks.build = orig


def main():
    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)
    m = Macro()
    m.build()
    m.labels()
    gds = os.path.join(out, "fgflash_core.gds")
    sp = os.path.join(out, "fgflash_core.spice")
    write(m.ly, gds)
    open(sp, "w").write(m.netlist())
    print("wrote", gds)
    if "--no-check" not in sys.argv:
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
        import drc
        import lvs
        drc.run(gds, "fgflash_core", quiet=False)
        lvs.run(gds, sp, "fgflash_core")


if __name__ == "__main__":
    main()
