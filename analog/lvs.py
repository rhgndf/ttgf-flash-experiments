#!/usr/bin/env python3
"""Run the GF180MCU KLayout LVS deck on a GDS against a SPICE netlist.

usage: lvs.py <file.gds> <netlist.spice> <topcell>
"""
import os
import subprocess
import sys


def run(gds, netlist, top, quiet=False):
    pdk = os.path.join(os.environ["PDK_ROOT"], os.environ.get("PDK", "gf180mcuD"))
    deck = os.path.join(pdk, "libs.tech/klayout/tech/lvs/gf180mcu.lvs")
    base = os.path.splitext(gds)[0] + f".{top}"
    cmd = [
        "klayout", "-b", "-r", deck,
        "-rd", f"input={gds}", "-rd", f"schematic={netlist}", "-rd", f"topcell={top}",
        "-rd", f"report={base}.lvsdb", "-rd", f"target_netlist={base}.extracted.cir",
        "-rd", "run_mode=deep", "-rd", "thr=4",
        "-rd", "metal_top=11K", "-rd", "mim_option=B", "-rd", "metal_level=5LM",
        "-rd", "poly_res=3k", "-rd", "mim_cap=2",
        "-rd", "spice_net_names=true", "-rd", "combine=false",
    ]
    p = subprocess.run(cmd, capture_output=True, text=True)
    out = p.stdout + p.stderr
    ok = "Congratulations! Netlists match" in out
    if not quiet or not ok:
        tail = [l for l in out.splitlines() if "ERROR" in l or "match" in l.lower() or "Error" in l]
        print("\n".join(tail[-20:]))
    print(f"LVS {top}: {'MATCH' if ok else 'MISMATCH'}  (extracted: {base}.extracted.cir)")
    return ok


if __name__ == "__main__":
    ok = run(os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3])
    sys.exit(0 if ok else 1)
