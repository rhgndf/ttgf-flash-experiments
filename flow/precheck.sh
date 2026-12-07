#!/usr/bin/env bash
# Run the Tiny Tapeout precheck locally, the way CI does it (custom_gds +
# precheck actions): gds/, lef/ and verilog/gl/ are copied to tt_submission/
# and checked with tt-support-tools/precheck/precheck.py.
#
# environment: TT_TOOLS (tt-support-tools checkout; cloned into
# flow/tt-support-tools if unset), PYTHON (needs klayout, gdstk, pyyaml and
# yowasp-yosys), PDK_ROOT (from analog/env.sh). Needs klayout and magic on PATH.
set -euo pipefail

REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
TOP=tt_um_rhgndf_fgflash

# shellcheck source=/dev/null
source "$REPO/analog/env.sh"
PYTHON=${PYTHON:-python3}
PATH=$(dirname "$PYTHON"):$PATH   # yowasp-yosys from the same environment

TT_TOOLS=${TT_TOOLS:-$REPO/flow/tt-support-tools}
if [ ! -f "$TT_TOOLS/precheck/precheck.py" ]; then
  git clone --depth 1 https://github.com/TinyTapeout/tt-support-tools "$TT_TOOLS"
fi

SUB=$REPO/tt_submission
rm -rf "$SUB"
mkdir -p "$SUB"
cp "$REPO/gds/$TOP.gds" "$REPO/lef/$TOP.lef" "$SUB/"
cp "$REPO/verilog/gl/$TOP.v" "$SUB/$TOP.v"

cd "$TT_TOOLS/precheck"
mkdir -p reports
set +e
"$PYTHON" precheck.py --gds "$SUB/$TOP.gds" --tech "$PDK"
rc=$?
set -e
echo
cat reports/results.md
echo
exit $rc
