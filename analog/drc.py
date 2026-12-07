#!/usr/bin/env python3
"""Run the GF180MCU-D KLayout DRC deck exactly like the Tiny Tapeout precheck.

usage: drc.py <file.gds> <topcell> [--decks all,-density,-antenna] [--quiet]
Prints a per-rule violation summary; exit code 1 if any violation.
"""
import argparse
import collections
import os
import subprocess
import sys
import xml.etree.ElementTree as ET


def run(gds, top, decks="all,-density,-antenna", threads=4, quiet=False):
    pdk = os.path.join(os.environ["PDK_ROOT"], os.environ.get("PDK", "gf180mcuD"))
    deck = os.path.join(pdk, "libs.tech/klayout/tech/drc/gf180mcu.drc")
    report = os.path.splitext(gds)[0] + f".{top}.drc.lyrdb"
    cmd = [
        "klayout", "-b", "-r", deck,
        "-rd", f"input={gds}", "-rd", f"topcell={top}", "-rd", "variant=gf180mcuD",
        "-rd", "run_mode=deep", "-rd", f"threads={threads}", "-rd", f"decks={decks}",
        "-rd", f"report={report}",
    ]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0 and not os.path.exists(report):
        print(p.stdout[-3000:], p.stderr[-3000:])
        raise SystemExit("DRC run failed")
    counts = collections.Counter()
    where = collections.defaultdict(list)
    root = ET.parse(report).getroot()
    for item in root.iter("item"):
        cat = item.findtext("category").strip("'")
        counts[cat] += 1
        vals = item.find("values")
        if vals is not None and len(where[cat]) < 3:
            v = vals.findtext("value") or ""
            where[cat].append(v[:120])
    if not quiet:
        for cat, n in sorted(counts.items()):
            print(f"  {cat:24s} {n:6d}   {' | '.join(where[cat])}")
        print(f"DRC {gds}:{top}: {sum(counts.values())} violations")
    return counts


def check(gds, netlist, top):
    """DRC and LVS of one cell, run concurrently. True if both are clean."""
    from concurrent.futures import ThreadPoolExecutor
    import lvs
    with ThreadPoolExecutor(2) as ex:
        d = ex.submit(run, gds, top)
        lv = ex.submit(lvs.run, gds, netlist, top)
        return not sum(d.result().values()) and lv.result()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("gds")
    ap.add_argument("top")
    ap.add_argument("--decks", default="all,-density,-antenna")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()
    c = run(os.path.abspath(a.gds), a.top, a.decks, quiet=a.quiet)
    sys.exit(1 if sum(c.values()) else 0)
