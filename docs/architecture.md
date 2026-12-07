# GF180 floating-gate flash — architecture

A real non-volatile memory for the Tiny Tapeout GF180MCU-D shuttle: single-poly
floating-gate (FG) cells drawn in thin (8 nm) 3.3 V gate oxide, programmed by
channel-hot-electron (CHE) injection and erased by Fowler–Nordheim (FN)
tunnelling. A digital controller exposes the array over I2C (7-bit address
**0x20**) and makes every program/erase/read parameter a register, so the chip
doubles as a flash-physics experiment platform.

Tile: analog 2x2 (693.28 x 325.36 um), `uses_vapwr: true`, 2 analog pins.
One analog hard macro `fgflash_core` (554.40 x 203.84 um, 512 bytes) sits
in the bottom-left corner as `u_core` at (4.48, 5.04), its UA0/UA1 pins right
above ua[0]/ua[1]. Its 16 IO groups form two banks of 8 (one byte each) that
share the 16 rows; the BANK register picks the IO groups that PRG, ATEST and
DOUT act on. The synthesized controller (about 24k um^2 after synthesis) uses
the rows above the macro and the ~130 um wide region to its right. The design
first targeted a 1x2 tile, but only ~37k um^2 of rows remain there above a
256-byte macro, too little to place and route the controller. Two separate
256-byte macros side by side in the 2x2 tile were tried next; with Metal2-4
only, the strip between and above them could not route the ~190 macro pins,
so the second bank became 8 more IO groups of the same macro.

The controller (registers, commands, timing) is specified in
[`registers.md`](registers.md); this file covers the cell, the macro and the
analog periphery.

## Supplies

| Net   | Voltage | Used for |
|-------|---------|----------|
| VDPWR | 3.3 V   | controller, sense amps, word lines, bias, pump clocks, level-shifter inputs |
| VAPWR | 5.0 V   | CG/BL switching (5 V devices), level shifters, DAC, comparator, pump input |
| VGND  | 0 V     | |
| VEE   | 0–~14 V | internal: erase-gate charge pump output, regulated to 4 x VDAC |

VAPWR = 5.0 V is assumed. TT documents VAPWR as "3.3 V, adjustable up to VIO";
with a lower VAPWR the DAC range, program drain voltage and pump output scale
down with it.

## Bitcell (`analog/gen/bitcell.py`)

```
           CG (row n-well) ──||── FG ──||── EG (shared n-well, = VEE)
                                   │
  BL ────[ read NMOS, gate = FG ]──┴──[ select NMOS, gate = WL ]──── SL (=GND)
```

| Element | Device | Size |
|---------|--------|------|
| CG coupling cap | FG plate over P+ COMP in n-well (pfet_03v3, S=D=B=CG) | 2.40 x 1.18 um |
| Tunnel cap, variant **n** | FG stem (N+ poly) over N+ COMP in EG n-well (n-well varactor) | 0.45 x 0.30 um |
| Tunnel cap, variant **p** | FG stem (P+ poly) over P+ COMP in EG n-well (pfet_03v3, S=D=B=EG) | 0.45 x 0.30 um |
| Read transistor | nfet_03v3, gate = FG | W/L 0.50/0.30 |
| Select transistor | nfet_03v3, gate = WL | W/L 0.50/0.28 |

Pitch 1.70 x 7.49 um (12.7 um^2/bit). Coupling ratio αCG ≈ 0.8, αEG ≈ 0.05.

**Two tunnel variants (built-in experiment).** Poly over P+ COMP receives the P+
implant, so in variant p electrons leave the FG from the valence band of P+ poly
(barrier ≈ 4.2 eV instead of 3.1 eV). Estimated FN erase time per volt of FG shift:
n: ~0.1-4 ms at 9 V, ~15-300 us at 10 V; p: ~1.5 s at 10 V, ~7 ms at 12 V. The n
variant is the PDK's n-well varactor structure (drawn without the MOS-cap marker,
whose 1 um minimum width would double the tunnel area); erase relies on holes from
band-to-band generation at the N+ edges to invert the surface, and on the N+
overlap regions. Rows 0-7 are variant n, rows 8-15 variant p.

Array: 16 rows x 256 columns = 4096 bits = 512 bytes, with a VSS strap every
16 columns. Byte address `A[7:0]` in bank `b`: `row = A[7:4]`,
`column-in-group = A[3:0]`; bit `i` of the byte lives in IO group `8b + i`
(columns `16(8b+i) .. 16(8b+i)+15`). One row = 16 bytes per bank = one
*page*; a *sector* is 4 rows (sectors 0-1 variant n, 2-3 variant p). Rows are
shared by the banks, so an erase clears the row(s) in both.

## Operations (bias table)

| Signal | Read | Program (CHE) | Erase (FN) | Idle |
|--------|------|---------------|------------|------|
| CG selected row(s) | VCG_SEL = VDAC (VREAD / VVFY) | VCG_SEL = VDAC (VPROG) | VCG_SEL = GND | GND |
| CG other rows | VCG_UNSEL = GND | GND | VCG_UNSEL = VAPWR (inhibit) | GND |
| WL selected row | 3.3 V | 3.3 V | 0 | 0 |
| BL selected column | clamp → sense amp | VAPWR via PMOS (bits to program) | floating (CS off) | floating |
| BL other columns | floating | floating (no drain current) | floating | floating |
| EG (all rows) | 0 | 0 | VEE (pump, 8–14 V) | 0 |

## Macro `fgflash_core` interface (all digital pins are 3.3 V logic)

Inputs:

| Pin | Width | Function |
|-----|-------|----------|
| `WL` | 16 | word line (select gate) per row |
| `CGS` | 16 | row `r` CG = VCG_SEL if `CGS[r]`, else VCG_UNSEL |
| `CS` | 16 | column select inside each IO group (one-hot, the same in all groups); unselected bit lines float |
| `PRG` | 16 | connect IO line `i` to VAPWR through a PMOS (program drain) |
| `IOGND` | 1 | pull all IO lines to GND |
| `RDEN` | 1 | enable the sense amps (bias, clamp and load) |
| `IREF` | 4 | sense reference current: (1 + IREF) x ~1.4 uA |
| `CLMP` | 2 | bit-line clamp gate level (tap of the clamp divider) |
| `SSEL` | 4 | one-hot source of VCG_SEL: {0: GND, 1: VAPWR, 2: VDAC, 3: ua[0]} |
| `USEL` | 4 | one-hot source of VCG_UNSEL: same encoding |
| `DACD` | 1 | pulse-density bitstream; VDAC = VAPWR x density |
| `PEN` | 1 | pump enable: pump input switch on, comparator on |
| `PCLK` | 1 | pump clock (gated by the controller for regulation) |
| `PDIS` | 1 | reserved, not connected inside the macro (VEE discharges through the divider) |
| `ATEST` | 17 | connect to the analog test bus (= ua[1]): `[15:0]` IO line i, `[16]` VDAC |

Outputs:

| Pin | Width | Function |
|-----|-------|----------|
| `DOUT` | 16 | sense amp outputs, 1 = cell current > IREF (erased) |
| `VCMP` | 1 | comparator, asynchronous: 1 = VEE/4 > VDAC (only while PEN = 1) |

Analog: `UA0` (ua[0], external CG force), `UA1` (ua[1], analog test bus).
Power: `VDPWR`, `VAPWR`, `VGND`.

Rules the controller follows (see `registers.md`, *Analog drive details*):
* `SSEL`/`USEL` changes are break-before-make (all zero for 2 clocks).
* `PRG` only while `IOGND=0`, `RDEN=0`; `RDEN` only while `PRG=0`.
* `PEN`/`PCLK` only while all `WL=0`.

## Analog periphery (`analog/gen/blocks.py`, `cells5v.py`, `passives.py`)

All high-voltage devices are 5 V (`nfet_05v0` / `pfet_05v0`, L = 0.6 um or
longer). Level shifters take 3.3 V logic to 0/VAPWR.

* **Row driver** (one per row, left of the array): level shifter from
  `CGS[r]` and a 5 V transmission-gate pair that connects CG to VCG_SEL or
  VCG_UNSEL. The 16 drivers form a column that also carries the CGS, VS, VU
  and supply tracks on Metal3.
* **VCG source select**: nine level-shifted transmission gates: VCG_SEL and
  VCG_UNSEL each from GND / VAPWR / VDAC / ua[0], and VDAC to the test bus.
* **Column group** (one per IO, above the array): 16:1 transmission-gate column
  mux (unselected bit lines float), program PMOS to
  VAPWR, IO-ground NMOS, test-bus switch, and the sense amp: clamp NMOS
  (gate VCLAMP) from the IO line to the sense node, PMOS load mirrored from
  VBP, RDEN pull-up, inverter to `DOUT`. Groups 0-7 also level-shift two
  `CS` bits each onto the 5 V CS/CSB lines that run across all 16 groups;
  groups 8-15 only tap them.
* **Sense bias**: unit current from VDPWR through Rb = 400 kOhm into an NMOS
  diode, mirrored into legs x1 (RDEN) and x1/x2/x4/x8 (IREF) that sum into the
  PMOS diode VBP (the load gate). Clamp divider VDPWR–VCLAMP–VA–VB–VC (18 x
  ~30 kOhm), CLMP selects how far VCLAMP is pulled down. RDEN = 0 turns the
  loads off and grounds VCLAMP (no static current).
* **DAC**: `DACD` level-shifted to 0/VAPWR, then two RC poles (1 MOhm high-res
  poly + 1 pF 5 V MOS capacitor each, τ ≈ 1 us). The controller's binary rate
  multiplier has its lowest frequency at clk/256, so the ripple at VDAC stays
  in the mV range.
* **Erase pump**: 6-stage Dickson with PMOS diodes in individual n-wells (bulk
  switched to the higher terminal), 6 x 0.3 pF Metal1-3 MOM capacitors, clocks
  CK/CKB driven from VDPWR, input from VAPWR through a PMOS switch (PEN).
  Simulated no-load VEE: 14.2 V (typical) / 13.2 V (slow) at 25 MHz pump
  clock, 13.7 / 12.8 V at 12.5 MHz.
* **Regulation**: VEE → 10 MOhm high-res poly divider (VEE/4, also the
  discharge path), compared with VDAC by a 5 V two-stage comparator (long-L
  tail current sources, off while PEN = 0); the controller stops PCLK while
  VCMP = 1.

## Floorplan (macro coordinates, um)

```
 y 203.8 ┌───────────────────────────────────────────────────────────────┐
         │ top edge: 118 logic pins (Metal2)                             │
         │R ┌──────────── 16 column groups ──────────────┐ VEE  │ bias  │
 y 153.9 │o │                                            │ bus  │ cmp   │
         │w ├────────────────────────────────────────────┤ WL   │ pump  │
         │  │   flash array 16 x 256 (fg_array)          │ feed │ drv   │
         │d │                                            │ trks │ 6 MOM │
         │r │                                            │      │ caps +│
  y 33.0 │v └────────────────────────────────────────────┘      │ diodes│
         │ VCG sel │ VEE/4 divider (Metal3 power straps)  │ DAC (LS, 2 x RC) │
  y 0    └───────────────────────────────────────────────────────────────┘
                     UA1 (x 261)   UA0 (x 305)         x 491 / 500     x 554.4
```

Power: horizontal Metal3 straps for VGND, VDPWR and VAPWR over the top rows of
the array and over the divider; the top level's Metal4 stripes drop Via3 onto
them. Everything that is not wired by construction is connected by the grid
router in `analog/gen/router.py`. `analog/gen/macro.py OUTDIR` regenerates the
GDS and the reference netlist and runs DRC and LVS.

Tile floorplan (die coordinates, um):

```
 y 325.4 ┌──────────────────────────── digital pins (top edge) ───────────────────────┐
         │ std-cell rows: controller (I2C, registers, sequencer, macro drive)          │
 y 213.9 │  ┌───────────────────────────────────────────────────────┐                  │
         │  │ u_core: fgflash_core, N                               │  std-cell rows   │
         │  │ 16 IO groups (bank 0: IO 0-7, bank 1: IO 8-15)        │                  │
   y 5.0 │  └───────────────────────────────────────────────────────┘                  │
   y 0   └──────────────── ua[1] (x 266) ─ ua[0] (x 309) ─────────────────────────────┘
            x 4.5                                                  x 558.9          x 689.4
```

The tile's PDN is vertical Metal4: VDPWR/VGND pairs every 40 um and VAPWR
every 80 um across the whole core, crossing the macro. A horizontal Metal3
VAPWR strap in the top row ties the VAPWR stripes right of the macro to the
ones that land on it.

## Experiment notes (from the literature survey)

* FN: J = A E^2 exp(-B/E), A ≈ 1.2e-6 A/V^2, B ≈ 240 MV/cm for an N+ poly emitter
  (Lenzlinger & Snow 1969; Weinberg 1982). 1 A/cm^2 needs ~12.7 MV/cm.
* CHE injection efficiency Ig/Id ≈ 1e-6..1e-8 at Vd = 4-5 V; expected program time
  for ΔVt = 2 V is ~0.2-20 ms per bit at Id ≈ 150 uA, hence many pulses and long
  pulse settings. Gate current peaks near Vg ≈ Vd: raising VPROG (CG) speeds
  programming.
* Comparable single-poly cells: Song/Kim/Kim (IRPS 2013, TED 2014) found the
  PMOS-coupling / tunnel-cap / NMOS-read topology among the best; Impinj pFET EEPROM
  with 7 nm oxide reaches 10-year retention in logic CMOS.
* Alternative erase without the pump: band-to-band hot-hole injection at the read
  transistor drain (CG = GND, BL = VAPWR) can be tried in manual mode.
* Suggested sweeps: program pulses 1 us … 1 ms (log), VPROG steps of one or two
  DAC codes (20-40 mV); erase pulses 10 us … 100 ms with VEE 8-14 V in 0.25-0.5 V
  steps; compare the two row variants; threshold distributions by reading at
  several VREAD values.
