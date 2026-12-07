#!/usr/bin/env bash
# Harden tt_um_rhgndf_fgflash: two instances of the analog macro fgflash_core
# (banks u_core0, u_core1) + synthesized logic,
# TT GF180 analog 2x2 tile with VAPWR. See flow/README.md.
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
# must have librelane 3.0.x + klayout), MACRO_X / MACRO1_X / MACRO_Y (origins
# of u_core0 / u_core1, um).
set -euo pipefail

REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
FLOW=$REPO/flow
TOP=tt_um_rhgndf_fgflash
MACRO_NAME=fgflash_core
MACRO_INSTS=(u_core0 u_core1)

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

# placement (0.56 um grid, both at the bottom of the tile):
#   u_core0: where it would be centred in a 1x2 tile; ua[0]/ua[1] (die x 309.40 /
#     265.72) are at the same place in the 1x2 and 2x2 templates, and the macro's
#     UA0/UA1 pins are drawn right above them for this offset (x 4.48 for the
#     320.32 um wide macro).
#   u_core1: mirrored (FN), flush with the right core edge, so its UA pins face
#     the ua pads and no row sliver is left on the right.
read -r MW MH < <("$PYTHON" - "$MACRO_LEF" <<'EOF'
import re, sys
m = re.search(r"SIZE\s+(\S+)\s+BY\s+(\S+)", open(sys.argv[1]).read())
print(m.group(1), m.group(2))
EOF
)
MACRO_X=${MACRO_X:-$("$PYTHON" -c "print(round(round((328.72-$MW)/2/0.56)*0.56, 2))")}
MACRO1_X=${MACRO1_X:-$("$PYTHON" -c "import math; print(round(math.floor((693.28-3.36-$MW)/0.56)*0.56, 2))")}
MACRO_Y=${MACRO_Y:-5.04}
echo "macro $MACRO_NAME ${MW}x${MH} um: ${MACRO_INSTS[0]} at ($MACRO_X, $MACRO_Y) N," \
     "${MACRO_INSTS[1]} at ($MACRO1_X, $MACRO_Y) FN"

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
mkdir -p "$FLOW/runs"
RUN_CONFIG=$FLOW/runs/$TAG.config.json
"$PYTHON" - "$FLOW/config.json" "$RUN_CONFIG" "$MACRO_NAME" "$MACRO_GDS" \
  "$MACRO_LEF" "$MACRO_BB" "$MACRO_X" "$MACRO1_X" "$MACRO_Y" "$MW" "$MH" \
  "${MACRO_INSTS[*]}" "${SOURCES[@]}" <<'EOF'
import json, sys
src, dst, name, gds, lef, vh, x0, x1, y, mw, mh, insts, *sources = sys.argv[1:]
x0, x1, y, mw, mh = map(float, (x0, x1, y, mw, mh))
places = list(zip(insts.split(), ((x0, "N"), (x1, "FN"))))
cfg = json.load(open(src))
cfg["VERILOG_FILES"] = sources
cfg["MACROS"] = {name: {"gds": [gds], "lef": [lef], "vh": [vh], "instances": {
    inst: {"location": [x, y], "orientation": o} for inst, (x, o) in places}}}
# no signal routing on Metal4 over the analog macros (the PDN stripes still cross them)
cfg["ROUTING_OBSTRUCTIONS"] = [["Metal4", x, y, round(x + mw, 3), round(y + mh, 3)]
                               for _, (x, _o) in places]
# Rows between the macros and the core edges: a sliver narrower than 20 um
# holds no stripe pair, so pdngen would add short "channel repair" stripes
# there, which end up as power pins that do not span the tile height
# (precheck failure). Widen the macro halo so such slivers get no rows at all.
core_x0, core_x1 = 3.36, cfg["DIE_AREA"][2] - 3.36
hx = cfg.get("FP_MACRO_HORIZONTAL_HALO", 5)
edges = sorted(x for _, (x, _o) in places)
for gap in [edges[0] - core_x0, core_x1 - (edges[-1] + mw)] + \
           [b - (a + mw) for a, b in zip(edges, edges[1:])]:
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
