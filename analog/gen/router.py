"""Small grid router (A*) on Metal1-Metal3 for the analog periphery.

Wires are 0.28 um, via landing pads 0.38 um, on a square grid (default pitch
0.28 um). Existing layout shapes are obstacles; shapes that belong to a net (its
pins) do not block that net. Spacing between routed nets is enforced with claim
radii (in grid steps) derived from the layer spacing rules.

usage:
    rt = Router(cell, (x0, y0, x1, y1), layers=("M1", "M2", "M3"))
    rt.add_obstacles_from_cell()           # everything already drawn
    rt.route("O", [("M1", box), ("M1", box2), ...])
    rt.commit()                            # draw all routed nets into the cell
"""
import heapq
import math
import itertools

import klayout.db as db

from gf180 import DBU

PITCH = 0.28
WW = 0.28                      # wire width
VP = 0.38                      # via landing pad
SP = {"M1": 0.23, "M2": 0.28, "M3": 0.28, "M4": 0.28}
VIA = {("M1", "M2"): "V1", ("M2", "M3"): "V2", ("M3", "M4"): "V3"}
# step costs: (horizontal, vertical) per layer
COST = {"M1": (4, 4), "M2": (1, 3), "M3": (3, 1), "M4": (2, 2)}
VIA_COST = 6


class RouteError(Exception):
    pass


class Router:
    def __init__(self, cell, area, layers=("M1", "M2", "M3"), pitch=PITCH, cost=None,
                 keepout=(), hweight=1.0):
        self.c = cell
        self.layers = list(layers)
        self.pitch = pitch
        self.cost = dict(COST, **(cost or {}))
        # A* heuristic per grid step: cheapest step cost (admissible) x weight
        self.hstep = hweight * min(min(self.cost[l]) for l in layers)
        x0, y0, x1, y1 = area
        self.x0, self.y0 = x0, y0
        self.nx = int((x1 - x0) / pitch) + 1
        self.ny = int((y1 - y0) / pitch) + 1
        # per layer: dict node -> set(owner) for wire- and via-blocking
        self.wblk = [dict() for _ in self.layers]
        self.vblk = [dict() for _ in self.layers]
        # nodes where a via pad would overlap a net's existing metal
        self.vovl = [dict() for _ in self.layers]
        self.owner = [dict() for _ in self.layers]   # routed wire nodes: node -> net
        self.vowner = [dict() for _ in self.layers]  # routed via nodes: node -> net
        self.vl = [dict() for _ in self.layers]      # vias li -> li+1: node -> net
        self.routes = {}                              # net -> (nodes set, vias set)
        self.owned = {}                    # (net, layer) -> existing metal of that net
        # keepout boxes (um): no routing nodes inside, on any layer
        self.keepout = [tuple(keepout_box) for keepout_box in keepout]
        self.ko = [(int((a - x0) / pitch) - 1, int((b - y0) / pitch) - 1,
                    int((c - x0) / pitch) + 1, int((d - y0) / pitch) + 1)
                   for a, b, c, d in self.keepout]
        self.pins = {}                                # net -> pin boxes
        def rad(d):
            return max(0, math.ceil(d / pitch - 1e-9) - 1)
        # via landing pads: 0.28 x 0.38 along the layer's preferred direction
        # (V*.3d/4c: 0.01 side overlap needs 0.06 on the adjacent edges), square
        # 0.38 on M1 (its 0.23 spacing allows it on a 0.56 track pitch)
        self.pad = []
        for l in self.layers:
            ch, cv = self.cost[l]
            if l == "M1" or ch == cv:
                self.pad.append((VP / 2, VP / 2))
            elif ch < cv:
                self.pad.append((0.26, WW / 2))       # 0.52 x 0.28 >= min area
            else:
                self.pad.append((WW / 2, 0.26))
        # claim radii per layer: wire-wire (square), via-wire and via-via (x, y)
        self.rww = [rad(WW + SP[l]) for l in self.layers]
        self.rvw = [(rad(hx + WW / 2 + SP[l]), rad(hy + WW / 2 + SP[l]))
                    for l, (hx, hy) in zip(self.layers, self.pad)]
        self.rvv = [(rad(2 * hx + SP[l]), rad(2 * hy + SP[l]))
                    for l, (hx, hy) in zip(self.layers, self.pad)]

    # ---- geometry helpers --------------------------------------------------
    def xy(self, i, j):
        return self.x0 + i * self.pitch, self.y0 + j * self.pitch

    def _nodes_in(self, x0, y0, x1, y1):
        """Grid nodes inside the closed box."""
        p = self.pitch
        i0 = max(0, math.ceil((x0 - self.x0) / p - 1e-9))
        j0 = max(0, math.ceil((y0 - self.y0) / p - 1e-9))
        i1 = min(self.nx - 1, math.floor((x1 - self.x0) / p + 1e-9))
        j1 = min(self.ny - 1, math.floor((y1 - self.y0) / p + 1e-9))
        for i in range(i0, i1 + 1):
            for j in range(j0, j1 + 1):
                yield i, j

    def add_obstacle(self, layer, box, owner=None):
        """box = (x0, y0, x1, y1) in um. owner=None blocks every net."""
        if layer not in self.layers:
            return
        li = self.layers.index(layer)
        x0, y0, x1, y1 = box
        sp = SP[layer]
        hx, hy = self.pad[li]
        for blk, bx, by in ((self.wblk[li], WW / 2, WW / 2), (self.vblk[li], hx, hy)):
            bx, by = sp + bx - 1e-6, sp + by - 1e-6
            for n in self._nodes_in(x0 - bx, y0 - by, x1 + bx, y1 + by):
                blk.setdefault(n, set()).add(owner)
        if owner is not None:
            for n in self._nodes_in(x0 - hx, y0 - hy, x1 + hx, y1 + hy):
                self.vovl[li].setdefault(n, set()).add(owner)

    def add_obstacles_from_cell(self, pins=None):
        """All metal shapes in the cell (flattened) become anonymous obstacles,
        except shapes that coincide with a pin box given in `pins`
        ({net: [(layer, box)]}), which get that net as owner."""
        pinmap = {}
        self.owned = {}
        for net, plist in (pins or {}).items():
            for layer, box in _flat(plist):
                pinmap.setdefault(layer, []).append((box, net))
        ly = self.c.ly
        for layer in self.layers:
            li = ly.layer(*{"M1": (34, 0), "M2": (36, 0), "M3": (42, 0), "M4": (46, 0)}[layer])
            reg = db.Region(self.c.c.begin_shapes_rec(li)).merged()
            for poly in reg.each():
                # a merged polygon is one piece of metal: it belongs to the net
                # of any pin box it overlaps
                boxes = []
                for b in db.Region(poly).decompose_trapezoids_to_region().each():
                    bx = b.bbox()
                    box = (bx.left * DBU, bx.bottom * DBU, bx.right * DBU, bx.top * DBU)
                    if not any(k[0] <= box[0] and k[1] <= box[1] and box[2] <= k[2]
                               and box[3] <= k[3] for k in self.keepout):
                        boxes.append(box)
                owner = None
                for box in boxes:
                    for pbox, net in pinmap.get(layer, []):
                        if _overlap(box, pbox):
                            owner = net
                            break
                    if owner:
                        break
                for box in boxes:
                    self.add_obstacle(layer, box, owner)
                if owner:
                    self.owned.setdefault((owner, layer), db.Region()).insert(poly)

    def _near(self, table, n, r, net):
        """True if some node within radius r (int, or (rx, ry)) is owned by
        another net."""
        rx, ry = (r, r) if isinstance(r, int) else r
        for di in range(-rx, rx + 1):
            for dj in range(-ry, ry + 1):
                o = table.get((n[0] + di, n[1] + dj))
                if o is not None and o != net:
                    return True
        return False

    def _free(self, li, n, net, via=False):
        if not (0 <= n[0] < self.nx and 0 <= n[1] < self.ny):
            return False
        for i0, j0, i1, j1 in self.ko:
            if i0 <= n[0] <= i1 and j0 <= n[1] <= j1:
                return False
        blk = (self.vblk if via else self.wblk)[li].get(n)
        if blk and (blk - {net}):
            return False
        # a via pad near the net's own existing metal must overlap it (a
        # diagonal near miss is a spacing violation that closing cannot merge)
        if via and blk and net not in self.vovl[li].get(n, ()):
            return False
        if via:
            return not (self._near(self.owner[li], n, self.rvw[li], net)
                        or self._near(self.vowner[li], n, self.rvv[li], net))
        return not (self._near(self.owner[li], n, self.rww[li], net)
                    or self._near(self.vowner[li], n, self.rvw[li], net))

    # ---- routing -------------------------------------------------------------
    def _targets(self, net, pin, inset=0.1):
        """Access points of a pin: grid nodes whose centre lies inside the pin box
        shrunk by `inset` (so wires/pads land centred on the pin, no slivers).
        A pin ("ANY", [pins]) is reached through any one of its members.
        Sorted, so the routing does not depend on the string hash seed."""
        if pin[0] == "ANY":
            return sorted({t for p in pin[1] for t in self._targets(net, p, inset)})
        layer, (x0, y0, x1, y1) = pin
        if x1 - x0 < 2 * inset:
            x0 = x1 = (x0 + x1) / 2
        if y1 - y0 < 2 * inset:
            y0 = y1 = (y0 + y1) / 2
        box = (x0 + inset if x1 > x0 else x0, y0 + inset if y1 > y0 else y0,
               x1 - inset if x1 > x0 else x1, y1 - inset if y1 > y0 else y1)
        box = (box[0] - 0.02, box[1] - 0.02, box[2] + 0.02, box[3] + 0.02)
        out = set()
        if layer in self.layers:
            li = self.layers.index(layer)
            for n in self._nodes_in(*box):
                if self._free(li, n, net):
                    out.add((li, n))
        up = self._up(layer)
        if up is not None:
            li = self.layers.index(layer)
            lu = self.layers.index(up)
            for n in self._nodes_in(*box):
                if (self._free(li, n, net, via=True) and self._free(lu, n, net, via=True)
                        and self._vok(li, n, net)):
                    out.add((lu, n, "down", li))
        return sorted(out)

    def _vok(self, li, n, net=None):
        """No via (any net) between li and li+1 at a neighbouring node, and no
        same-net via whose pads would sit closer than the metal spacing:
        same-net shapes are not caught by the claim radii."""
        t = self.vl[li]
        if any((n[0] + di, n[1] + dj) in t
               for di in (-1, 0, 1) for dj in (-1, 0, 1) if di or dj):
            return False
        return not any(t.get((n[0] + di, n[1] + dj)) == net
                       and self._via_clash(li, n, (n[0] + di, n[1] + dj))
                       for di in range(-2, 3) for dj in range(-2, 3))

    def _via_clash(self, li, a, b):
        """Two vias between li and li+1 at nodes a != b: too close for the via
        spacing, or landing pads that neither overlap nor keep the metal
        spacing (closing only repairs parallel gaps over a full wire width)."""
        di, dj = abs(a[0] - b[0]), abs(a[1] - b[1])
        if di <= 1 and dj <= 1:
            return True
        dx, dy = di * self.pitch, dj * self.pitch
        for k in (li, li + 1):
            hx, hy = self.pad[k]
            gx, gy = dx - 2 * hx, dy - 2 * hy
            sp = SP[self.layers[k]] - 1e-9
            if gx < 0 and gy < 0:
                continue
            if gx >= 0 and gy >= 0:
                if math.hypot(gx, gy) < sp:
                    return True
            else:
                gap, ovl = (gx, -gy) if gx >= 0 else (gy, -gx)
                if gap < sp and ovl < WW - 1e-9:
                    return True
        return False

    def _up(self, layer):
        order = ["M1", "M2", "M3", "M4"]
        k = order.index(layer)
        if k + 1 < len(order) and order[k + 1] in self.layers:
            return order[k + 1]
        return None

    def route(self, net, pins, max_expand=400000):
        """Connect all pins of `net` (list of (layer, box)). Pins already routed
        in a previous call for the same net are kept."""
        self.pins.setdefault(net, [])
        self.pins[net] += [p for p in pins if p not in self.pins[net]]
        nodes, vias = self.routes.get(net, (set(), set()))
        tlists = [self._targets(net, p) for p in pins]
        for k, t in enumerate(tlists):
            if not t:
                raise RouteError(f"{net}: pin {pins[k]} has no free access point")
        srcmap = {n: None for n in nodes}
        plist = list(pins)
        if not nodes:
            plist.pop(0)
            for t in sorted(tlists.pop(0), key=len, reverse=True):
                srcmap[_tnode(t)] = t          # plain-wire targets win (shorter tuple)
            nodes, vias = set(), set()
        for pin in plist:
            # recomputed: vias this net placed since may have invalidated some
            t = self._targets(net, pin)
            if not t:
                raise RouteError(f"{net}: pin {pin} has no free access point")
            hit = [x for x in t if _tnode(x) in srcmap]
            if hit:
                self._take(net, hit[0], nodes, vias)
                if srcmap.get(_tnode(hit[0])) is not None:
                    self._take(net, srcmap[_tnode(hit[0])], nodes, vias)
                srcmap = {n: None for n in nodes}
                continue
            path = self._astar(net, srcmap, t, max_expand)
            if path is None:
                raise RouteError(f"{net}: cannot reach pin {pin}")
            for st in path:
                self._take(net, st, nodes, vias)
            srcmap = {n: None for n in nodes}
        self.routes[net] = (nodes, vias)
        return self.routes[net]

    def _take(self, net, st, nodes, vias):
        """Claim a path element: (li, n) wire node, (li, n, 'via') via from li to li+1,
        or a target tuple (lu, n, 'down', li) = via from li up to lu."""
        if len(st) == 2:
            li, n = st
            nodes.add((li, n))
            self.owner[li][n] = net
        elif st[2] == "via":
            li, n = st[0], st[1]
            self._via(net, li, n, nodes, vias)
        elif st[2] == "down":
            lu, n, _, li = st
            nodes.add((lu, n))
            self.owner[lu][n] = net
            self._via(net, li, n, nodes, vias)

    def _via(self, net, li, n, nodes, vias):
        vias.add((li, n))
        self.vl[li][n] = net
        for l2 in (li, li + 1):
            nodes.add((l2, n))
            self.owner[l2][n] = net
            self.vowner[l2][n] = net

    def _astar(self, net, srcmap, targets, max_expand):
        tset = {}
        for t in targets:
            tset.setdefault(_tnode(t), []).append(t)
        tx = [n for (_, n) in tset]
        if len(tx) > 64:                   # big pins: bounding box distance
            xs = [a[0] for a in tx]
            ys = [a[1] for a in tx]
            bx0, bx1, by0, by1 = min(xs), max(xs), min(ys), max(ys)
            tx = None
        hs = self.hstep
        memo = {}                          # the tables do not change during a search

        def free(li, n, via=False):
            k = (li, n, via)
            r = memo.get(k)
            if r is None:
                r = memo[k] = self._free(li, n, net, via)
            return r

        def h(n):
            if tx is None:
                return hs * (max(bx0 - n[0], 0, n[0] - bx1) + max(by0 - n[1], 0, n[1] - by1))
            return hs * min(abs(n[0] - a[0]) + abs(n[1] - a[1]) for a in tx)
        cnt = itertools.count()
        openq = []
        g = {}
        prev = {}
        for s in srcmap:
            g[s] = 0
            heapq.heappush(openq, (h(s[1]), next(cnt), s))
            prev[s] = None
        expanded = 0
        while openq:
            f, _, cur = heapq.heappop(openq)
            if cur in tset:
                # prefer a plain wire target over a down-via target; a down via
                # must not sit next to a via this path just made
                ok = [x for x in tset[cur] if len(x) == 2
                      or not self._recent_via(prev, srcmap, cur, x[3], x[1])]
                if not ok:
                    ok = None
            if cur in tset and ok:
                path = []
                t = min(ok, key=len)
                path.append(t)
                s = prev[cur]
                c2 = cur
                while s is not None:
                    if s[0] != c2[0]:
                        path.append((min(s[0], c2[0]), s[1], "via"))
                    else:
                        path.append(s)
                    c2 = s
                    s = prev[s]
                if srcmap.get(c2) is not None:     # started on a pin access point
                    path.append(srcmap[c2])
                return path
            expanded += 1
            if expanded > max_expand:
                return None
            li, n = cur
            lname = self.layers[li]
            ch, cv = self.cost[lname]
            for di, dj, cst in ((1, 0, ch), (-1, 0, ch), (0, 1, cv), (0, -1, cv)):
                m = (n[0] + di, n[1] + dj)
                if free(li, m):
                    self._relax(g, prev, openq, cnt, cur, (li, m), g[cur] + cst, h)
            if not free(li, n, True):
                continue
            for l2 in (li - 1, li + 1):
                if 0 <= l2 < len(self.layers):
                    if (free(l2, n, True) and self._vok(min(li, l2), n, net)
                            and not self._recent_via(prev, srcmap, cur, min(li, l2), n)):
                        self._relax(g, prev, openq, cnt, cur, (l2, n), g[cur] + VIA_COST, h)
        return None

    def _recent_via(self, prev, srcmap, cur, lo, n, depth=6):
        """True if the last `depth` steps to `cur` (or the pin via the search
        started from) hold a via between lo and lo+1 that clashes with one at n."""
        def near(m):
            return m != n and self._via_clash(lo, n, m)
        a = cur
        for _ in range(depth):
            b = prev.get(a)
            if b is None:
                t = srcmap.get(a)
                return t is not None and len(t) == 4 and t[3] == lo and near(t[1])
            if b[0] != a[0] and min(a[0], b[0]) == lo and near(a[1]):
                return True
            a = b
        return False

    @staticmethod
    def _relax(g, prev, openq, cnt, cur, nxt, cost, h):
        if cost < g.get(nxt, 1e18):
            g[nxt] = cost
            prev[nxt] = cur
            heapq.heappush(openq, (cost + h(nxt[1]), next(cnt), nxt))

    def reset(self):
        for t in self.owner + self.vowner + self.vl:
            t.clear()
        self.routes = {}

    def route_all(self, netpins, order=None, tries=60, seed=1, log=None):
        """Route {net: pins}. Each pass routes every net; the nets that failed
        move to the front for the next pass (after `tries`//2 passes the rest
        of the order is also shuffled)."""
        import random
        rnd = random.Random(seed)
        order = list(order or netpins)
        last = None
        for k in range(tries):
            self.reset()
            bad = []
            for net in order:
                try:
                    self.route(net, netpins[net])
                except RouteError as e:
                    bad.append(net)
                    last = e
            if log:
                log(f"pass {k}: {len(bad)} failed {bad[:8]}")
            if not bad:
                return order
            rest = [n for n in order if n not in bad]
            if k >= tries // 2:
                rnd.shuffle(rest)
            order = bad + rest
        raise RouteError(f"gave up after {tries} passes: {last}")

    # ---- output ----------------------------------------------------------------
    def commit(self, close=0.15):
        """Draw all routed nets. Per net and layer, the routed shapes plus the
        pins they touch are merged and closed (size +close/-close) so that
        same-net notches and slivers narrower than 2*close disappear."""
        for net, (nodes, vias) in self.routes.items():
            shapes = self.shapes(nodes, vias)
            for lname, boxes in shapes.items():
                if lname not in self.layers:
                    for b in boxes:
                        self.c.rect(lname, *b)
                    continue
                reg = db.Region()
                for b in boxes:
                    reg.insert(_dbox(b))
                pins = db.Region()
                for pl, pb in _flat(self.pins.get(net, [])):
                    if pl == lname:
                        pins.insert(_dbox(pb))
                # same-net metal next to the route: close notches against it too
                own = self.owned.get((net, lname))
                if own is not None:
                    pins += own.interacting(reg.sized(int(0.3 / DBU)))
                allr = (reg + pins).merged()
                d = int(close / DBU)
                closed = allr.sized(d).sized(-d)
                # opening: drop thin bridges the closing made between pads
                o = int(0.13 / DBU)
                closed = closed.sized(-o).sized(o) | allr
                new = (closed - pins) | reg
                li = self.c.li(lname)
                self.c.c.shapes(li).insert(new.merged())

    def shapes(self, nodes, vias):
        """{layer: [boxes]} for a routed net."""
        out = {}
        h = WW / 2
        for (li, n) in nodes:
            x, y = self.xy(*n)
            lname = self.layers[li]
            out.setdefault(lname, []).append((x - h, y - h, x + h, y + h))
            for dn in ((1, 0), (0, 1)):
                m = (n[0] + dn[0], n[1] + dn[1])
                if (li, m) in nodes:
                    x2, y2 = self.xy(*m)
                    out[lname].append((x - h, y - h, x2 + h, y2 + h))
        for (li, n) in vias:
            x, y = self.xy(*n)
            lo, hi = self.layers[li], self.layers[li + 1]
            out.setdefault(VIA[(lo, hi)], []).append((x - 0.13, y - 0.13, x + 0.13, y + 0.13))
            for k in (li, li + 1):
                hx, hy = self.pad[k]
                out.setdefault(self.layers[k], []).append((x - hx, y - hy, x + hx, y + hy))
        return out


def _dbox(b):
    return db.Box(int(round(b[0] / DBU)), int(round(b[1] / DBU)),
                  int(round(b[2] / DBU)), int(round(b[3] / DBU)))


def _flat(pins):
    for p in pins:
        if p[0] == "ANY":
            yield from p[1]
        else:
            yield p


def _tnode(t):
    return (t[0], t[1])


def _overlap(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]
