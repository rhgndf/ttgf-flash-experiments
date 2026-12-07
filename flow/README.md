# Top-level hardening flow (`tt_um_rhgndf_fgflash`)

Builds `gds/tt_um_rhgndf_fgflash.gds`, `lef/tt_um_rhgndf_fgflash.lef` and
`verilog/gl/tt_um_rhgndf_fgflash.v` for the Tiny Tapeout GF180 shuttle: the
analog hard macro `fgflash_core` (instance `u_core`, 512 bytes in two banks)
plus the synthesized controller, in the **analog 2x2 tile with VAPWR**
(`tt_analog_2x2_pgvaa.def`, 693.28 x 325.36 um, supplies VDPWR (std cells),
VAPWR (macro only), VGND; analog pins ua[0], ua[1]).
Note: `docs/architecture.md` assumes VAPWR = 5.0 V; TT's product facts
(tt-support-tools `docs/product/facts.yaml`) list VAPWR as "3.3 V, adjustable
up to VIO", so confirm the GF180 VAPWR level with TT.

Status of the committed result (`flow/harden.sh --rtl src --macro real`, run
`simp3`, real `fgflash_core` macro as built by `analog/gen/macro.py`, which is
deterministic): route DRC 0, Magic DRC 0 (DEF/LEF view),
antenna 0, LVS (`lvs_check.py`) match, hold met at all 9 corners. Setup at the
20 ns (50 MHz) clock: +5.8 ns at the typical corners (the PDK's signoff
corners, `TIMING_VIOLATION_CORNERS = *tt*`), +9.9 ns fast, -5.8 ns at
ss/125 C/3.0 V (there the limit is ~38 MHz). STA reports 3 max-capacitance
violations (0.21-0.23 pF against 0.2 pF) on row-decode buffers whose nets run
to the row pins at the macro's left end, and max-slew violations only at the
ss corners. Std cells (incl. taps, fill excluded) use 44% of the ~105k um^2
of rows; the macro is 113k um^2.

```
flow/harden.sh                    # stub RTL + stub macro (default)
flow/harden.sh --rtl src          # RTL = info.yaml source_files (src/project.v, src/fgflash_ctrl.v)
flow/harden.sh --rtl src --macro real   # + the real analog/build/fgflash_core.gds
flow/harden.sh --precheck --drc   # + TT precheck and KLayout DRC on the result
flow/precheck.sh                  # TT precheck of the committed gds/ lef/ verilog/gl/
flow/harden.sh --tag t1 --resume -- --from Checker.LVS   # continue an existing run
```

For `--rtl src`, `src/project.v` must define `tt_um_rhgndf_fgflash` with the
ports of `flow/stub/tt_um_rhgndf_fgflash.v` (power ports under
`ifdef USE_POWER_PINS`) and instantiate `fgflash_core u_core`, and every RTL
file (e.g. `fgflash_ctrl.v`) must be listed under `source_files` in `info.yaml`.

Environment: `PYTHON` = a Python with librelane 3.0.14, klayout, gdstk,
pyyaml (and yowasp-yosys for the precheck); `PDK_ROOT` (default from
`analog/env.sh`) must hold gf180mcuD rev e8daeda (with `gf180mcu_fd_sc_mcu7t5v0`
and `gf180mcu_fd_io`); yosys, openroad, magic, netgen, klayout on `PATH`.
`TT_TOOLS` = a tt-support-tools checkout for the precheck (cloned into
`flow/tt-support-tools` if unset). Runs go to `flow/runs/<tag>/` (gitignored).

## What the flow does

| Step | How |
|------|-----|
| macro | `--macro stub`: `analog/gen/macro_stub.py` writes `analog/build/fgflash_core.gds`. `--macro real`: uses `$MACRO_GDS` (default `analog/build/fgflash_core.gds`) untouched. Either way `analog/gen/lef_from_gds.py` re-derives `fgflash_core.lef` from the GDS (pin directions from `flow/stub/fgflash_core.v`), so GDS and LEF cannot disagree. |
| RTL | `--rtl stub`: `flow/stub/tt_um_rhgndf_fgflash.v`; `--rtl src`: `source_files` of `info.yaml`. The macro blackbox `flow/stub/fgflash_core.v` is given to Yosys as the macro's `vh` view, never as RTL; the flow refuses a source that defines `module fgflash_core`. |
| floorplan | die area and all signal pins from `flow/def/tt_analog_2x2_pgvaa.def` (copy of tt-support-tools `tech/gf180mcuD/def/analog/`). Macro placed (`MACROS.instances`, 0.56 um grid, orientation N) at the bottom left, **(4.48, 5.04)**: `harden.sh` takes x from the macro LEF and the tile DEF so that UA0 sits right above ua[0] (`MACRO_X`, `MACRO_Y` override). Rows under the macro are cut with a 5 um halo; the logic gets the rows above the macro and the ~125 um right of it; a sliver < 20 um left or right of the macro gets no rows (halo widened automatically). |
| PDN | `flow/pdn_cfg.tcl`: vertical **Metal4** stripes, 2.4 um wide, core height: VDPWR/VGND pairs every 40 um (VDPWR centres x = 13.36 + 40k, VGND = 17.76 + 40k, k = 0..16) on the std-cell rails, and **VAPWR** every 80 um (x = 33.36 + 80k, k = 0..8). All stripes run over the macro; a macro grid drops Via3 arrays wherever a stripe crosses the macro's Metal3 power strap of the same net. VAPWR feeds no std cell, so the VAPWR stripes right of the macro would float; one horizontal **Metal3 VAPWR strap** (2 um, y 318.40 .. 320.40, middle of the top row) ties all VAPWR stripes together. All stripes are the design's power pins. No Metal5. |
| routing | max layer Metal4. No signal routing over the macro (`ROUTING_OBSTRUCTIONS`, added after the PDN, removed after detailed routing): Metal4 over all of it, Metal2/Metal3 except the 2 um above its bottom edge and the 1.5 um below its top edge (UA and logic pin access). The macro LEF leaves Metal3 open around its power straps for the PDN vias; without the Metal2/Metal3 obstructions a congested global route detours through those openings (seen once: 400+ shorts inside the macro). UA0/UA1 are on the ordinary nets `ua[0]`/`ua[1]`: the router drops a short Metal4/Via3 stub from each ua pin at the die edge to the macro pin right above it. |
| signoff | LibreLane's checks (route DRC, Magic DRC on the DEF/LEF view with the macro as an abstract (`MAGIC_DRC_USE_GDS: false`; the macro GDS is signed off with the KLayout deck), antenna, STA corners, IR drop) plus LVS: Netgen.LVS when `netgen` is Open Circuit Design's netgen, else `flow/lvs_check.py` (see workarounds). KLayout DRC (`--drc`) and the TT precheck (`--precheck`) on the result. |
| outputs | `final/gds`, `final/lef` (Magic, pin-only), powered netlist + appended macro blackbox (with power pins) -> `gds/`, `lef/`, `verilog/gl/`. |

## Requirements for the real `fgflash_core` macro

The stub (`analog/gen/macro_stub.py`) is the reference; anything that satisfies
the following drops in with `flow/harden.sh --rtl src --macro real`.

1. **Cell / boundary**: top cell `fgflash_core`, `PR_bndry` (0/0) rectangle
   from (0, 0) to (W, H); no shape outside it. The real macro is **554.40 x
   203.84 um** (rows start at y = macro top + 5 um and x = macro right +
   5 um; with 16 IO groups the array sets W). If W or H change,
   nothing else needs editing (the flow reads SIZE from the LEF and places the
   macro), but keep W a multiple of 1.12 um so the logic pins stay on the
   routing grid.
2. **Layers**: Metal1-Metal3 (and everything below) only. **No Metal4, no
   Metal5, no Via3** anywhere in the macro: Metal4 belongs to the top-level
   PDN stripes that cross the macro at the x positions above, and the
   precheck forbids Metal5.
3. **Pins** = a rectangle on the metal's *label* layer (Metal2_Label 36/10,
   Metal3_Label 42/10), drawn on top of the same rectangle of drawing metal,
   with a text label of the pin name on the label layer inside it, all in the
   **top cell** (labels in subcells are ignored). Names exactly as in
   `flow/stub/fgflash_core.v` (`WL[0]` .. `WL[15]`, ... `ATEST[16]`, `DOUT[15]`,
   `VCMP`, `UA0`, `UA1`, `VDPWR`, `VAPWR`, `VGND`); `lef_from_gds.py` fails if
   one is missing.
   * **Logic pins** (118): Metal2, on the **top edge** (touching y = H),
     0.28 um wide (>= 1 um tall), centred on x = 0.28 + k*0.56 um (macro coords)
     and at least 1.12 um apart (stub: 2.24 um pitch). Inputs see 3.3 V logic
     from the std cells; outputs must drive a std-cell input (a few fF + wire).
   * **UA0 / UA1**: Metal3, on the **bottom edge** (touching y = 0), ~3 um
     wide, centred at macro x **304.92** (UA0) and **261.24** (UA1): with the
     macro at x = 4.48 they sit right above ua[0] (die x 309.40) and ua[1]
     (die x 265.72). `harden.sh` places the macro from the UA0 position (the
     x must land on the 0.56 um grid); UA1 must keep the same 43.68 um offset.
   * **Power**: VDPWR, VAPWR, VGND as horizontal **Metal3 straps** that span
     the macro width (stub: x 1 .. W-1, 5 um tall, one set near the bottom and
     one near the top). Each strap must be >= 2.6 um tall (room for a Via3
     array) and must cover every stripe position listed above that falls inside
     the macro; a full-width strap does that by construction. Several straps
     per net are fine (all labelled with the same name).
4. **Keep-outs**: the LEF blocks Metal1-Metal3 over the whole macro except the
   pins (hide-style OBS); pins are reached from outside the boundary only, so
   keep other same-layer metal >= 0.28 um away from each pin inside the macro.
5. **Antenna**: `lef_from_gds.py` declares `ANTENNAGATEAREA 0.15` on every input
   pin, so the top level's antenna repair protects them (adjust with
   `--gate-area` if the real gates are larger). Outputs and UA pins carry no
   antenna info.
6. **DRC**: the macro GDS must be clean with
   `analog/drc.py <gds> fgflash_core` (same deck as the precheck).

## Tool-version workarounds (LibreLane 3.0.14 with nixpkgs tools)

* `flow/librelane_run.py`: the Python has no `tkinter`, which LibreLane uses
  to evaluate the PDK's Tcl config; the wrapper evaluates it with `tclsh`
  instead (same `set ::env`/`dict set ::env` capture).
* nixpkgs yosys/openroad embed a Python 3.14 without `click`/`rich`/`yaml`;
  `harden.sh` exposes the pure-Python copies from `$PYTHON` via `PYTHONPATH`.
* OpenROAD 26Q3 does not write the `-metrics` JSON in `-python` mode
  (LibreLane's Odb.* steps then fail, e.g. `KeyError: design__die__bbox`);
  `flow/toolpy/sitecustomize.py` flushes it with `utl.close_metrics` at exit.
* `netgen` in nixpkgs is the NETGEN *mesh generator*, not the LVS tool, and
  Debian's `netgen-lvs` 1.5.133 is too old (it misparses escaped names in bus
  concatenations, e.g. `{\sr[86] , ...}`, and reports false mismatches). With
  `--lvs auto` (default) `harden.sh` then skips `Netgen.LVS` and runs
  `flow/lvs_check.py`: it compares Magic's extracted SPICE (`final/spice`) with
  the PnR netlist (`final/pnl`) instance by instance and terminal by terminal,
  power pins and top-level ports included. With std cells and the macro as
  black boxes this is the same comparison netgen makes. `--lvs netgen` forces
  LibreLane's LVS once a current netgen is installed.
* The PDK needed `gf180mcu_fd_io` (LibreLane's gf180 config globs it) in
  addition to `gf180mcu_fd_sc_mcu7t5v0`; both from ciel-releases
  `gf180mcu-e8daeda73ca8f5814dbc0b11d1d05802251a3750`.

All workarounds switch themselves off when the tools do not need them.
