#!/usr/bin/env python3
"""Run an ngspice deck with the GF180MCU-D models.

usage: run.py deck.sp [corner]   (corner: typical|ff|ss|fs|sf, default typical)
The deck must not include models itself; `.control` blocks are allowed.
Prints ngspice stdout; returns ngspice's exit code.
"""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))


def deck_with_models(text, corner="typical"):
    m = os.path.join(os.environ["PDK_ROOT"], os.environ.get("PDK", "gf180mcuD"),
                     "libs.tech/ngspice")
    sfx = {"typical": "typical", "ff": "ff", "ss": "ss"}.get(corner, "typical")
    head = "\n".join([
        f".include {m}/design.ngspice",
        f".lib {m}/sm141064.ngspice {corner}",
        f".lib {m}/sm141064.ngspice moscap_{sfx}",
        f".lib {m}/sm141064.ngspice res_{sfx}",
        f".lib {m}/sm141064.ngspice diode_{sfx}",
    ])
    lines = text.splitlines()
    return "\n".join([lines[0], head] + lines[1:]) + "\n"


def run(path, corner="typical", quiet=False):
    text = open(path).read()
    with tempfile.TemporaryDirectory() as d:
        with open(os.path.join(d, ".spiceinit"), "w") as f:
            f.write("set ngbehavior=hsa\nset ng_nomodcheck\noption noinit\n")
        deck = os.path.join(d, "deck.sp")
        open(deck, "w").write(deck_with_models(text, corner))
        p = subprocess.run(["ngspice", "-b", deck], cwd=os.path.dirname(os.path.abspath(path)),
                           capture_output=True, text=True,
                           env=dict(os.environ, HOME=d, SPICE_SCRIPTS=d))
    out = p.stdout + p.stderr
    if not quiet:
        print(out)
    return p.returncode, out


if __name__ == "__main__":
    rc, _ = run(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "typical")
    sys.exit(rc)
