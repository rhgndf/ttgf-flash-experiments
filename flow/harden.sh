#!/usr/bin/env bash
# Harden tt_um_rhgndf_fgflash: analog macro fgflash_core (instance u_core) +
# synthesized logic, TT GF180 analog 2x2 tile with VAPWR. See flow/README.md.
#
# usage: flow/harden.sh [options]
#   --rtl stub|src     RTL to harden (default: stub, or $RTL)
#                        stub: flow/stub/tt_um_rhgndf_fgflash.v
#                        src : the source_files listed in info.yaml (src/...)
#   --macro stub|real  stub: (re)generate analog/build/fgflash_core.gds with
#                        analog/gen/macro_stub.py (default, or $MACRO)
#                      real: use $MACRO_GDS (default analog/build/fgflash_core.gds)
#                        as is; it is never overwritten
#   --tag NAME         run tag (default: $TAG or "latest"); run in flow/runs/NAME
#   --no-copy          do not copy the results to gds/ lef/ verilog/gl/
#   --precheck         run flow/precheck.sh after copying
#   --drc              run analog/drc.py on the final GDS
#   --lvs auto|netgen|fallback
#                      LVS engine (default auto: LibreLane's Netgen.LVS if `netgen`
#                        is Open Circuit Design's netgen, else flow/lvs_check.py)
#   --resume           keep an existing flow/runs/NAME (no --overwrite), e.g.
#                        flow/harden.sh --tag t1 --resume -- --from Checker.LVS
#   -- ARGS            extra arguments for librelane (e.g. -- --to OpenROAD.GeneratePDN)
#
# environment: PDK_ROOT (default from analog/env.sh), PYTHON (default python3,
# must have librelane 3.0.x + klayout), MACRO_X / MACRO_Y (macro origin, um).
set -euo pipefail

REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
FLOW=$REPO/flow
TOP=tt_um_rhgndf_fgflash
MACRO_NAME=fgflash_core
MACRO_INST=u_core

RTL=${RTL:-stub}
MACRO=${MACRO:-stub}
TAG=${TAG:-latest}
COPY=1
PRECHECK=0
DRC=0
LVS=${LVS:-auto}
OVERWRITE=(--overwrite)
EXTRA=()
while [ $# -gt 0 ]; do
  case $1 in
    --rtl) RTL=$2; shift 2 ;;
    --macro) MACRO=$2; shift 2 ;;
    --tag) TAG=$2; shift 2 ;;
    --no-copy) COPY=0; shift ;;
    --precheck) PRECHECK=1; shift ;;
    --drc) DRC=1; shift ;;
    --lvs) LVS=$2; shift 2 ;;
    --resume) OVERWRITE=(); shift ;;
    --) shift; EXTRA=("$@"); break ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac
done

# shellcheck source=/dev/null
source "$REPO/analog/env.sh"
PYTHON=${PYTHON:-python3}

# ---- tool-version workarounds: embedded Pythons --------------------------------
# LibreLane runs its pyosys/odbpy scripts inside `yosys -y` / `openroad -python`,
# i.e. in the tools' own embedded Python.
# 1. It must provide click, rich and yaml. Tool builds without them (e.g.
#    nixpkgs yosys/openroad) get the pure-Python copies from $PYTHON's
#    site-packages through PYTHONPATH.
# 2. Newer OpenROAD (seen with 26Q3) no longer writes the `-metrics` file in
#    -python mode, which LibreLane needs; flow/toolpy/sitecustomize.py flushes it.
mkdir -p "$FLOW/runs"
probe=$FLOW/runs/.toolpy_probe.py
printf 'import click, rich, yaml\n' > "$probe"
if ! yosys -q -y "$probe" >/dev/null 2>&1; then
  TOOLPY=$FLOW/runs/.toolpy
  rm -rf "$TOOLPY"; mkdir -p "$TOOLPY"
  SITE=$("$PYTHON" -c 'import click, os; print(os.path.dirname(os.path.dirname(click.__file__)))')
  for p in click rich markdown_it mdurl pygments yaml typing_extensions.py; do
    [ -e "$SITE/$p" ] && ln -s "$SITE/$p" "$TOOLPY/$p"
  done
  export PYTHONPATH=$TOOLPY${PYTHONPATH:+:$PYTHONPATH}
  yosys -q -y "$probe" >/dev/null 2>&1 || { echo "yosys' Python still lacks click/rich/yaml" >&2; exit 1; }
  echo "workaround: tool Pythons use click/rich/yaml from $SITE"
fi
printf 'import utl\nutl.metric_integer("probe", 1)\n' > "$probe"
rm -f "$probe.json"
openroad -exit -no_splash -metrics "$probe.json" -python "$probe" >/dev/null 2>&1 || true
if [ ! -f "$probe.json" ]; then
  export PYTHONPATH=$FLOW/toolpy${PYTHONPATH:+:$PYTHONPATH}
  echo "workaround: openroad -python does not write -metrics; using flow/toolpy/sitecustomize.py"
fi

# ---- tool-version workaround: netgen ----------------------------------------------
# LibreLane runs `netgen` for LVS. In nixpkgs that name is the NETGEN *mesh
# generator*; then skip Netgen.LVS and compare Magic's extraction with the PnR
# netlist with flow/lvs_check.py (cell-level, which is what netgen checks here).
SKIP=()
if [ "$LVS" = auto ]; then
  if echo quit | timeout 60 netgen -batch 2>&1 | grep -q '^Netgen 1\.'; then
    LVS=netgen
  else
    LVS=fallback
    echo "workaround: 'netgen' on PATH is not Open Circuit Design's netgen; LVS with flow/lvs_check.py"
  fi
fi
case $LVS in
  netgen) ;;
  fallback) SKIP=(--skip Netgen.LVS) ;;
  *) echo "--lvs must be auto, netgen or fallback" >&2; exit 2 ;;
esac

# ---- macro -------------------------------------------------------------------
MACRO_GDS=${MACRO_GDS:-$REPO/analog/build/$MACRO_NAME.gds}
MACRO_LEF=${MACRO_LEF:-${MACRO_GDS%.gds}.lef}
MACRO_BB=$FLOW/stub/$MACRO_NAME.v
case $MACRO in
  stub) "$PYTHON" "$REPO/analog/gen/macro_stub.py" --out "$(dirname "$MACRO_GDS")" ;;
  real) [ -f "$MACRO_GDS" ] || { echo "macro GDS $MACRO_GDS not found" >&2; exit 1; } ;;
  *) echo "--macro must be stub or real" >&2; exit 2 ;;
esac
# the LEF is always re-derived from the GDS, so the two can never disagree
"$PYTHON" "$REPO/analog/gen/lef_from_gds.py" "$MACRO_GDS" -c $MACRO_NAME -v "$MACRO_BB" -o "$MACRO_LEF"

# placement: bottom left of the tile, with the macro's UA0 pin right above
# ua[0] (x from the tile DEF; the macro draws UA0/UA1 for that, at x 4.48)
read -r MW MH UX < <("$PYTHON" - "$MACRO_LEF" "$FLOW/def/tt_analog_2x2_pgvaa.def" <<'EOF'
import re, sys
lef, tile = (open(p).read() for p in sys.argv[1:])
w, h = re.search(r"SIZE\s+(\S+)\s+BY\s+(\S+)", lef).groups()
a, b = re.search(r"PIN UA0\b.*?RECT\s+(\S+)\s+\S+\s+(\S+)", lef, re.S).groups()
dbu = float(re.search(r"UNITS DISTANCE MICRONS (\d+)", tile).group(1))
ua0 = float(re.search(r"- ua\[0\] .*?PLACED \( (\d+)", tile, re.S).group(1)) / dbu
x = round(ua0 - (float(a) + float(b)) / 2, 3)
assert abs(x / 0.56 - round(x / 0.56)) < 1e-6, f"macro x {x}: not on the 0.56 um grid"
print(w, h, x)
EOF
)
MACRO_X=${MACRO_X:-$UX}
MACRO_Y=${MACRO_Y:-5.04}
echo "macro $MACRO_NAME ${MW}x${MH} um: $MACRO_INST at ($MACRO_X, $MACRO_Y)"

# ---- RTL ----------------------------------------------------------------------
case $RTL in
  stub) SOURCES=("$FLOW/stub/$TOP.v") ;;
  src)
    mapfile -t SOURCES < <("$PYTHON" - "$REPO/info.yaml" <<'EOF'
import os, sys, yaml
info = yaml.safe_load(open(sys.argv[1]))
for f in info["project"]["source_files"]:
    print(os.path.join(os.path.dirname(os.path.abspath(sys.argv[1])), "src", f))
EOF
    ) ;;
  *) echo "--rtl must be stub or src" >&2; exit 2 ;;
esac
for f in "${SOURCES[@]}"; do
  [ -f "$f" ] || { echo "source $f not found" >&2; exit 1; }
  if grep -qE "^\s*module\s+$MACRO_NAME\b" "$f"; then
    echo "ERROR: $f defines module $MACRO_NAME; the macro must stay a blackbox" \
         "(move simulation models to test/)" >&2
    exit 1
  fi
done
echo "RTL ($RTL): ${SOURCES[*]}"

# config = flow/config.json + sources + macro (dir:: paths stay relative to flow/)
RUN_CONFIG=$FLOW/runs/$TAG.config.json
"$PYTHON" - "$FLOW/config.json" "$RUN_CONFIG" "$MACRO_NAME" "$MACRO_INST" "$MACRO_GDS" \
  "$MACRO_LEF" "$MACRO_BB" "$MACRO_X" "$MACRO_Y" "$MW" "$MH" "${SOURCES[@]}" <<'EOF'
import json, sys
src, dst, name, inst, gds, lef, vh, x, y, mw, mh, *sources = sys.argv[1:]
x, y, mw, mh = map(float, (x, y, mw, mh))
cfg = json.load(open(src))
cfg["VERILOG_FILES"] = sources
cfg["MACROS"] = {name: {"gds": [gds], "lef": [lef], "vh": [vh],
                        "instances": {inst: {"location": [x, y], "orientation": "N"}}}}
cfg["PDN_MACRO_CONNECTIONS"] = [f"{inst} {p} VGND {p} VGND" for p in ("VDPWR", "VAPWR")]
# no signal routing over the analog macro: Metal4 anywhere over it (the PDN
# stripes still cross it), Metal2/Metal3 except near its edge pins (UA0/UA1 at
# the bottom, the logic pins at the top). The macro LEF leaves Metal3 open
# around its power straps (for the PDN vias); without these obstructions a
# congested global route detours through those openings. They are added after
# the PDN and removed after detailed routing.
x1, y1 = round(x + mw, 3), round(y + mh, 3)
cfg["ROUTING_OBSTRUCTIONS"] = [["Metal4", x, y, x1, y1]] + [
    [m, x, round(y + 2.0, 3), x1, round(y1 - 1.5, 3)] for m in ("Metal2", "Metal3")]
# Rows left/right of the macro: a sliver narrower than 20 um holds no stripe
# pair, so pdngen would add short "channel repair" stripes there, which end up
# as power pins that do not span the tile height (precheck failure). Widen the
# macro halo so such slivers get no rows at all.
core_x0, core_x1 = 3.36, cfg["DIE_AREA"][2] - 3.36
hx = cfg.get("FP_MACRO_HORIZONTAL_HALO", 5)
for gap in (x - core_x0, core_x1 - (x + mw)):
    if 0 < gap < 20:
        hx = max(hx, round(gap + 0.6, 2))
cfg["FP_MACRO_HORIZONTAL_HALO"] = hx
json.dump(cfg, open(dst, "w"), indent=2)
EOF

# ---- LibreLane ----------------------------------------------------------------
cd "$FLOW"
"$PYTHON" "$FLOW/librelane_run.py" \
  --manual-pdk --pdk-root "$PDK_ROOT" --pdk "$PDK" \
  --design-dir "$FLOW" \
  --run-tag "$TAG" "${OVERWRITE[@]}" --hide-progress-bar \
  "${SKIP[@]}" "${EXTRA[@]}" \
  "$RUN_CONFIG"

FINAL=$FLOW/runs/$TAG/final
[ -f "$FINAL/gds/$TOP.gds" ] || { echo "no final GDS in $FINAL" >&2; exit 1; }

if [ "$LVS" = fallback ]; then
  "$PYTHON" "$FLOW/lvs_check.py" -t $TOP "$FINAL/spice/$TOP.spice" "$FINAL/pnl/$TOP.pnl.v" \
    "$PDK_ROOT/$PDK/libs.ref/gf180mcu_fd_sc_mcu7t5v0/spice/gf180mcu_fd_sc_mcu7t5v0.spice" \
    | tee "$FLOW/runs/$TAG/lvs_check.log"
  [ "${PIPESTATUS[0]}" = 0 ] || { echo "LVS (flow/lvs_check.py) failed" >&2; exit 1; }
fi

# ---- results --------------------------------------------------------------------
if [ $COPY = 1 ]; then
  mkdir -p "$REPO/gds" "$REPO/lef" "$REPO/verilog/gl"
  cp "$FINAL/gds/$TOP.gds" "$REPO/gds/$TOP.gds"
  cp "$FINAL/lef/$TOP.lef" "$REPO/lef/$TOP.lef"
  # powered gate-level netlist + the macro blackbox (with power pins), so the
  # file is self-contained for the TT shuttle GL simulation / precheck
  {
    cat "$FINAL/pnl/$TOP.pnl.v"
    echo
    echo "// ---- blackbox of the analog hard macro (from flow/stub/$MACRO_NAME.v)"
    grep -vE '^\s*`(ifdef|ifndef|endif|else)\b' "$MACRO_BB"
  } > "$REPO/verilog/gl/$TOP.v"
  echo "copied results to gds/ lef/ verilog/gl/"
fi

if [ $DRC = 1 ]; then
  "$PYTHON" "$REPO/analog/drc.py" "$FINAL/gds/$TOP.gds" "$TOP"
fi
if [ $PRECHECK = 1 ]; then
  "$FLOW/precheck.sh"
fi
