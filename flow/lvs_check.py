#!/usr/bin/env python3
"""Cell-level LVS fallback: compare the connectivity Magic extracted from the
final layout (SPICE, std cells and the analog macro as subcircuit instances)
with the PnR netlist (powered Verilog).

flow/harden.sh uses it instead of LibreLane's Netgen.LVS when no usable
Open Circuit Design `netgen` is on PATH (nixpkgs' `netgen` is the NETGEN mesh
generator; Debian's netgen-lvs 1.5.133 misparses escaped names in bus
concatenations and reports false mismatches). With std cells and the macro as
black boxes, netgen's LVS of this design is exactly this comparison.

Checks: same instances with the same cell types; for every instance terminal
(power pins included), the same set of other terminals on its net; every top
level port connects to the same terminals.

usage: lvs_check.py EXTRACTED.spice NETLIST.v CELLS.spice [CELLS.spice...] -t TOP
exit status 0 = match, 1 = mismatch.
"""
import argparse
import re
import sys
from collections import defaultdict


def spice_cards(path):
    cards = []
    for line in open(path, errors="replace"):
        line = line.rstrip("\n")
        if line.startswith("+") and cards:
            cards[-1] += " " + line[1:]
        elif line.strip() and not line.startswith("*"):
            cards.append(line)
    return cards


def read_spice(top, paths):
    """-> ({cell: [pins]}, top ports, {inst: (cell, {pin: net})})"""
    pins, ports, insts = {}, [], {}
    cur = None
    for path in paths:
        for card in spice_cards(path):
            t = card.split()
            key = t[0].lower()
            if key == ".subckt":
                pins.setdefault(t[1], [p for p in t[2:] if "=" not in p])
                cur = t[1]
                if cur == top:
                    ports = [p for p in t[2:] if "=" not in p]
            elif key == ".ends":
                cur = None
            elif cur == top and key.startswith("x"):
                nodes = [p for p in t[1:] if "=" not in p]
                insts[t[0][1:]] = (nodes[-1], nodes[:-1])
    out = {}
    for inst, (cell, nets) in insts.items():
        if cell not in pins:
            sys.exit(f"lvs_check: no subcircuit for cell {cell}")
        out[inst] = (cell, dict(zip(pins[cell], nets)))
    return ports, out


def strip_escape(name):
    name = name.strip()
    return name[1:] if name.startswith("\\") else name


def split_top(text):
    """Split on commas that are not inside braces or parentheses."""
    parts, depth, cur = [], 0, ""
    for ch in text:
        if ch in "({":
            depth += 1
        elif ch in ")}":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    if cur.strip():
        parts.append(cur)
    return parts


def read_verilog(top, path):
    """-> (ports, {inst: (cell, {pin: net})}, [(a, b) aliases])"""
    src = open(path).read()
    src = re.sub(r"//[^\n]*", "", src)
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    m = re.search(r"\bmodule\s+%s\b(.*?)\bendmodule\b" % re.escape(top), src, re.S)
    if not m:
        sys.exit(f"lvs_check: module {top} not found in {path}")
    body = m.group(1)
    widths = {}
    ports = []
    for d in re.finditer(r"\b(input|output|inout|wire)\s+(?:\[(\d+):(\d+)\]\s*)?([^;]+);", body):
        kind, msb, lsb, names = d.groups()
        for n in names.split(","):
            n = strip_escape(n)
            if msb is not None:
                widths[n] = (int(msb), int(lsb))
            if kind != "wire":
                if msb is None:
                    ports.append(n)
                else:
                    lo, hi = sorted((int(msb), int(lsb)))
                    ports += [f"{n}[{i}]" for i in range(lo, hi + 1)]

    def bits(expr):
        expr = expr.strip()
        if expr.startswith("{"):
            return [b for e in split_top(expr[1:-1]) for b in bits(e)]
        name = strip_escape(expr)
        if name in widths and not name.endswith("]"):
            msb, lsb = widths[name]
            step = -1 if msb >= lsb else 1
            return [f"{name}[{i}]" for i in range(msb, lsb + step, step)]
        return [name]

    insts = {}
    stmt_re = re.compile(r"(\\\S+|\w+)\s+(\\\S+|\w+)\s*\((\s*\..*?)\)\s*;", re.S)
    for s in stmt_re.finditer(body):
        cell, inst, conns = s.groups()
        if cell in ("module", "input", "output", "inout", "wire", "assign"):
            continue
        conn = {}
        for c in split_top(conns):
            cm = re.match(r"\s*\.(\w+)\s*\((.*)\)\s*$", c, re.S)
            if not cm or not cm.group(2).strip():
                continue
            pin, expr = cm.groups()
            b = bits(expr)
            if len(b) == 1:
                conn[pin] = b[0]
            else:
                for i, net in enumerate(b):
                    conn[f"{pin}[{len(b) - 1 - i}]"] = net
        insts[strip_escape(inst)] = (strip_escape(cell), conn)
    aliases = []
    for a in re.finditer(r"\bassign\s+([^=]+?)\s*=\s*([^;]+?)\s*;", body):
        lhs, rhs = bits(a.group(1)), bits(a.group(2))
        if len(lhs) != len(rhs):
            sys.exit(f"lvs_check: cannot parse assign {a.group(0)}")
        aliases += list(zip(lhs, rhs))
    return ports, insts, aliases


def partition(insts, aliases=()):
    """-> ({terminal: net id}, {net id: set(terminals)}, {net name: net id})"""
    parent = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b in aliases:
        parent[find(a)] = find(b)
    term_net = {}
    for inst, (_, conn) in insts.items():
        for pin, net in conn.items():
            term_net[(inst, pin)] = find(net)
    groups = defaultdict(set)
    for t, n in term_net.items():
        groups[n].add(t)
    return term_net, groups, find


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("spice")
    ap.add_argument("verilog")
    ap.add_argument("cells", nargs="+", help="SPICE subcircuits of the std cells")
    ap.add_argument("-t", "--top", required=True)
    ap.add_argument("--power", nargs="+", default=["VDPWR", "VAPWR", "VGND"],
                    help="supply nets: a cell pin on one of them may be absent from "
                         "the layout view of the cell (e.g. VNW/VPW of an endcap)")
    ap.add_argument("--max-report", type=int, default=20)
    a = ap.parse_args()

    # the extracted file's own subcircuit views take precedence over the library
    lports, lay = read_spice(a.top, [a.spice] + a.cells)
    sports, sch, aliases = read_verilog(a.top, a.verilog)
    errors = []

    for inst in sorted(set(lay) - set(sch)):
        errors.append(f"instance {inst} ({lay[inst][0]}) only in layout")
    for inst in sorted(set(sch) - set(lay)):
        errors.append(f"instance {inst} ({sch[inst][0]}) only in netlist")
    dropped = 0
    for inst in sorted(set(lay) & set(sch)):
        if lay[inst][0] != sch[inst][0]:
            errors.append(f"instance {inst}: layout {lay[inst][0]}, netlist {sch[inst][0]}")
        lp, conn = set(lay[inst][1]), sch[inst][1]
        for p in sorted(set(conn) - lp):
            if conn[p] in a.power:
                del conn[p]
                dropped += 1
            else:
                errors.append(f"instance {inst}: pin {p} connected in netlist, missing in layout")
    if dropped:
        print(f"lvs_check: ignored {dropped} supply pins absent from layout cell views")

    common = set(lay) & set(sch)
    lterm, lgroups, _ = partition({i: lay[i] for i in common})
    sterm, sgroups, sfind = partition({i: sch[i] for i in common}, aliases)
    both = set(lterm) & set(sterm)
    seen = set()
    for t in sorted(both):
        if (lterm[t], sterm[t]) in seen:
            continue
        seen.add((lterm[t], sterm[t]))
        lset = lgroups[lterm[t]] & both
        sset = sgroups[sterm[t]] & both
        if lset != sset:
            extra = sorted(lset - sset)[:4]
            missing = sorted(sset - lset)[:4]
            errors.append(f"net of {t[0]}/{t[1]}: layout also has {extra}, "
                          f"netlist also has {missing}")

    lport_terms = defaultdict(set)
    for t, n in lterm.items():
        lport_terms[n].add(t)
    for p in sorted(set(lports) | set(sports)):
        if p not in lports or p not in sports:
            errors.append(f"port {p} only in {'layout' if p in lports else 'netlist'}")
            continue
        lt = lgroups.get(p, set())
        st = sgroups.get(sfind(p), set())
        if lt != st:
            errors.append(f"port {p}: layout {sorted(lt - st)[:4]} vs netlist {sorted(st - lt)[:4]}")

    nets = len([g for g in lgroups.values() if g])
    print(f"lvs_check: {len(common)} instances, {nets} connected nets, "
          f"{len(lports)} ports compared")
    if errors:
        for e in errors[: a.max_report]:
            print("  MISMATCH", e)
        if len(errors) > a.max_report:
            print(f"  ... {len(errors) - a.max_report} more")
        print(f"lvs_check: {len(errors)} mismatches")
        return 1
    print("lvs_check: layout and netlist match")
    return 0


if __name__ == "__main__":
    sys.exit(main())
