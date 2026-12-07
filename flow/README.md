# Top-level hardening flow (`tt_um_rhgndf_fgflash`)

Builds `gds/tt_um_rhgndf_fgflash.gds`, `lef/tt_um_rhgndf_fgflash.lef` and
`verilog/gl/tt_um_rhgndf_fgflash.v` for the Tiny Tapeout GF180 shuttle: the
analog hard macro `fgflash_core`, instantiated twice (banks `u_core0`,
`u_core1`), plus the synthesized controller, in the **analog 2x2 tile with
VAPWR** (`tt_analog_2x2_pgvaa.def`, 693.28 x 325.36 um, supplies VDPWR (std
cells), VAPWR (macros only), VGND; analog pins ua[0], ua[1]).
Note: `docs/architecture.md` assumes VAPWR = 5.0 V; TT's product facts
(tt-support-tools `docs/product/facts.yaml`) list VAPWR as "3.3 V, adjustable
up to VIO", so confirm the GF180 VAPWR level with TT.

Status of the committed result (`flow/harden.sh --rtl src --macro real`, run
`real2`, real `fgflash_core` macro): route DRC 0, Magic DRC 0 (DEF/LEF view),
antenna 0, LVS (`lvs_check.py`) match, hold met at all 9 corners. Setup at the
20 ns (50 MHz) clock: +8.2 ns at the typical corners (the PDK's signoff
corners, `TIMING_VIOLATION_CORNERS = *tt*`), +11.4 ns fast, -2.8 ns at
ss/125 C/3.0 V (there the limit is ~43 MHz). Std cells (incl. taps, fill
excluded) use 26% of the ~153k um^2 of rows; the macro is 65k um^2.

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
`ifdef USE_POWER_PINS`) and instantiate `fgflash_core u_core0` and `u_core1`, and every RTL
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
| floorplan | die area and all signal pins from `flow/def/tt_analog_2x2_pgvaa.def` (copy of tt-support-tools `tech/gf180mcuD/def/analog/`). Macros placed (`MACROS.instances`, 0.56 um grid): `u_core0` at the bottom left, where it would be centred in a 1x2 tile, **(4.48, 5.04)** for the 320.32 um wide macro, so its UA0/UA1 pins sit above ua[0]/ua[1] (same x in the 1x2 and 2x2 templates); `u_core1` mirrored (**FN**) and flush with the right core edge, **(369.04, 5.04)**, so its UA pins face the ua pads (`MACRO_X`, `MACRO1_X`, `MACRO_Y` override). Rows under the macros are cut with a 5 um halo; the 34 um of rows between the macros hold one VDPWR/VGND stripe pair; slivers < 20 um get no rows (halo widened automatically). |
| PDN | `flow/pdn_cfg.tcl`: vertical **Metal4** stripes, 2.4 um wide, core height: VDPWR/VGND pairs every 40 um (VDPWR centres x = 13.36 + 40k, VGND = 17.76 + 40k, k = 0..16) on the std-cell rails, and **VAPWR** every 80 um (x = 33.36 + 80k, k = 0..8). All stripes run over the macros; a macro grid drops Via3 arrays wherever a stripe crosses a macro's Metal3 power strap of the same net. The VAPWR stripes over each macro would only connect through that macro (one island per macro), so one horizontal **Metal3 VAPWR strap** (2 um, y 318.40 .. 320.40, middle of the top row) ties all VAPWR stripes together. All stripes are the design's power pins. No Metal5. |
| routing | max layer Metal4, no Metal4 signal routing over the macros (`ROUTING_OBSTRUCTIONS`, the PDN still crosses them). UA0/UA1 of both macros are on the ordinary nets `ua[0]`/`ua[1]`: the router drops a short Metal4/Via3 stub from each ua pin at the die edge to `u_core0`'s pin right above it and runs on to `u_core1`'s pin along the bottom edge. |
| signoff | LibreLane's checks (route DRC, Magic DRC on the DEF/LEF view with the macro as an abstract (`MAGIC_DRC_USE_GDS: false`; the macro GDS is signed off with the KLayout deck), antenna, STA corners, IR drop) plus LVS: Netgen.LVS when `netgen` is Open Circuit Design's netgen, else `flow/lvs_check.py` (see workarounds). KLayout DRC (`--drc`) and the TT precheck (`--precheck`) on the result. |
| outputs | `final/gds`, `final/lef` (Magic, pin-only), powered netlist + appended macro blackbox (with power pins) -> `gds/`, `lef/`, `verilog/gl/`. |

## Requirements for the real `fgflash_core` macro

The stub (`analog/gen/macro_stub.py`) is the reference; anything that satisfies
the following drops in with `flow/harden.sh --rtl src --macro real`.

1. **Cell / boundary**: top cell `fgflash_core`, `PR_bndry` (0/0) rectangle
   from (0, 0) to (W, H); no shape outside it. The real macro is **320.32 x
   203.84 um** (W <= 321 um keeps `u_core0`'s UA pins above ua[0]/ua[1] and
   lets both macros fit side by side; rows start at y = macro top + 5 um and
   between the macros). If W or H change,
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
   `flow/stub/fgflash_core.v` (`WL[0]` .. `WL[15]`, ... `ATEST[8]`, `DOUT[7]`,
   `VCMP`, `UA0`, `UA1`, `VDPWR`, `VAPWR`, `VGND`); `lef_from_gds.py` fails if
   one is missing.
   * **Logic pins** (94): Metal2, on the **top edge** (touching y = H),
     0.28 um wide (>= 1 um tall), centred on x = 0.28 + k*0.56 um (macro coords)
     and at least 1.12 um apart (stub: 2.24 um pitch). Inputs see 3.3 V logic
     from the std cells; outputs must drive a std-cell input (a few fF + wire).
   * **UA0 / UA1**: Metal3, on the **bottom edge** (touching y = 0), ~3 um
     wide, centred at macro x = (die x of the ua pin) - MACRO_X: for the real
     macro (MACRO_X = 4.48) **304.92** (UA0) and **261.24** (UA1), right above
     ua[0] (die x 309.40) and ua[1] (die x 265.72); for the 300 um stub
     (MACRO_X = 14.56) 294.84 and 251.16. Other x positions work but make the
     router jog.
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
