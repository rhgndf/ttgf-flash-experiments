# GF180 floating-gate flash — architecture

A real non-volatile memory for the Tiny Tapeout GF180MCU-D shuttle: single-poly
floating-gate (FG) cells drawn in thin (8 nm) 3.3 V gate oxide, programmed by
channel-hot-electron (CHE) injection and erased by Fowler–Nordheim (FN)
tunnelling. A digital controller exposes the array over I2C (7-bit address
**0x20**) and exposes every program/erase/read parameter as a register so the chip
doubles as a flash-physics experiment platform.

Tile: analog 1x2 (328.72 x 325.36 um), `uses_vapwr: true` (VAPWR = 5.0 V on GF),
2 analog pins.

## Supplies

| Net   | Voltage | Used for |
|-------|---------|----------|
| VDPWR | 3.3 V   | controller, sense amps, word lines, level-shifter inputs |
| VAPWR | 5.0 V   | CG/BL switching (5 V devices), level shifters, DAC, pump input |
| VGND  | 0 V     | |
| VEE   | 0–~14 V | internal: erase-gate charge pump output, regulated to 3 x VDAC |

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

Pitch 1.70 x 6.72 um (11.4 um^2/bit). Coupling ratio αCG ≈ 0.8, αEG ≈ 0.05.
DRC clean with the precheck deck, LVS matched.

**Two tunnel variants (built-in experiment).** Poly over P+ COMP receives the P+
implant, so in variant p electrons leave the FG from the valence band of P+ poly
(barrier ≈ 4.2 eV instead of 3.1 eV). Estimated FN erase time per volt of FG shift:
n: ~0.1-4 ms at 9 V, ~15-300 us at 10 V; p: ~1.5 s at 10 V, ~7 ms at 12 V. The n
variant is the PDK's n-well varactor structure (drawn without the MOS-cap marker,
whose 1 um minimum width would double the tunnel area); erase relies on holes from
band-to-band generation at the N+ edges to invert the surface, and on the N+
overlap regions. Rows 0-7 are variant n, rows 8-15 variant p.

Array: 16 rows x 128 columns = 2048 bits = 256 bytes. Byte address `A[7:0]`:
`row = A[7:4]`, `column-in-group = A[3:0]`; bit `i` of a byte lives in IO group `i`
(columns `16i .. 16i+15`, one tap-strap segment). One row = 16 bytes = one *page*.
Rows are grouped in 4 *sectors* of 4 rows (64 bytes); sectors 0-1 are variant n,
2-3 variant p.

## Operations (bias table)

| Signal | Read | Program (CHE) | Erase (FN) | Idle |
|--------|------|---------------|------------|------|
| CG selected row(s) | VCG_SEL = VDAC (VREAD) | VCG_SEL = VDAC (VPROG) or VAPWR | VCG_SEL = GND | GND |
| CG other rows | VCG_UNSEL = GND | GND | VCG_UNSEL = VAPWR (inhibit) | GND |
| WL selected row | 3.3 V | 3.3 V | 0 | 0 |
| BL selected column | clamp ≈ 0.5 V → sense amp | VAPWR via PMOS (bits to program) | GND | GND |
| EG (all rows) | 0 | 0 | VEE (pump, 8–14 V) | 0 |

## Analog macro `fgflash_core` interface (all digital pins are 3.3 V logic)

Inputs:

| Pin | Width | Function |
|-----|-------|----------|
| `WL` | 16 | word line (select gate) per row; at most one high in read/program |
| `CGS` | 16 | row `r` CG = VCG_SEL if `CGS[r]`, else VCG_UNSEL |
| `CS` | 16 | column select inside each IO group (one-hot); unselected bit lines are grounded |
| `PRG` | 8 | connect IO line `i` to VAPWR through a PMOS (program drain) |
| `IOGND` | 1 | pull all IO lines to GND |
| `RDEN` | 1 | enable sense amps (clamp bias + reference current) |
| `IREF` | 4 | sense reference current code (≈ 2.5 … 25 uA, monotonic) |
| `CLMP` | 2 | bit-line clamp level |
| `SSEL` | 4 | one-hot source of VCG_SEL: {0: GND, 1: VAPWR, 2: VDAC, 3: ua[0]} |
| `USEL` | 4 | one-hot source of VCG_UNSEL: same encoding |
| `DACD` | 1 | sigma-delta bitstream; VDAC = 5 V x density, RC-filtered (τ ≈ 3 us) |
| `PEN` | 1 | pump enable (connects pump input to VAPWR) |
| `PCLK` | 1 | pump clock (gated by the controller for regulation) |
| `PDIS` | 1 | discharge VEE to GND |
| `ATEST` | 9 | connect to the analog test bus (= ua[1]): `[7:0]` IO line i, `[8]` VDAC |

Outputs:

| Pin | Width | Function |
|-----|-------|----------|
| `DOUT` | 8 | sense amp outputs, 1 = cell current > IREF (erased) |
| `VCMP` | 1 | continuous comparator, asynchronous: 1 = VEE/3 > VDAC (VEE/3 from a 1:2 capacitive divider reset by PDIS) |

Analog: `UA0` (ua[0], external CG force), `UA1` (ua[1], analog test bus).
Power: `VDPWR`, `VAPWR`, `VGND`.

Rules the controller must follow:
* `SSEL`/`USEL` changes are break-before-make (all zero for ≥ 2 cycles).
* `PRG` only while `IOGND=0`, `RDEN=0`; `RDEN` only while `PRG=0`.
* `PEN`/`PCLK` only while all `WL=0`; `PDIS=1` whenever `PEN=0`.

## I2C interface

Address 0x20 (write byte 0x40, read byte 0x41). Standard register-pointer protocol:
`S 0x40 PTR [data…] P` writes registers starting at `PTR` with auto-increment;
`S 0x40 PTR Sr 0x41 [data…] P` reads. SCL supports clock stretching while a
memory read is in flight. Supports standard, fast and fast-plus mode (1 MHz).

Pins: `uio[2]` SCL (open drain), `uio[3]` SDA (open drain), `uio[0]` INT/BUSY
(push-pull, high while busy), `ui[0]` WP (1 = block program/erase),
`uo[7:0]` debug bus (selected by `DBG`).

## Register map

| Addr | Name | R/W | Reset | Description |
|------|------|-----|-------|-------------|
| 0x00 | ID | R | 0xF1 | device id |
| 0x01 | STATUS | R | | [0] busy, [1] err (last op failed verify), [2] wp, [3] vcmp, [4] pump on, [7:5] 0 |
| 0x02 | CMD | W | | writing starts an operation (see below) |
| 0x03 | ADDR | RW | 0 | byte address |
| 0x04 | DATA | RW | 0xFF | data for PROGRAM / result of READ |
| 0x05 | MEM | RW | | read: sense byte at ADDR, ADDR++ ; write: PROGRAM data at ADDR, ADDR++ |
| 0x06 | PULSES | R | | pulses used by last PROGRAM/ERASE |
| 0x07 | FAILBITS | R | | bits that failed verify in last op |
| 0x08 | VREAD | RW | 0x66 | DAC code for read CG (2.0 V) |
| 0x09 | VPV | RW | 0x80 | DAC code for program-verify read (2.5 V) |
| 0x0A | VEV | RW | 0x4D | DAC code for erase-verify read (1.5 V) |
| 0x0B | VPROG | RW | 0xFF | DAC code for CG during program (start of ISPP) |
| 0x0C | VERASE | RW | 0x9A | erase target: VEE = 3 x 5 V x code/256 (default 9.0 V) |
| 0x0D | ISPP | RW | 0x00 | DAC step added to VPROG after each program pulse |
| 0x0E | TPROG | RW | 0x31 | program pulse = (TPROG[5:0]+1) << TPROG[7:6]*4 ... see below |
| 0x0F | TERASE | RW | 0xC9 | erase pulse, same encoding |
| 0x10 | NPULSE | RW | 0x08 | [3:0] max program pulses, [7:4] max erase pulses |
| 0x11 | SENSE | RW | 0x37 | [3:0] IREF, [5:4] CLMP |
| 0x12 | TSENSE | RW | 0x20 | sense settle time in clocks x 4 |
| 0x13 | TCG | RW | 0x40 | CG/DAC settle time in clocks x 16 |
| 0x14 | PUMP | RW | 0x13 | [3:0] pump clock divider (f = clk / 2(div+1)), [4] regulate |
| 0x15 | MODE | RW | 0x07 | [0] verify, [1] program uses VDAC (else VAPWR), [2] erase inhibit, [3] ext CG (ua[0]) for read, [4] skip pre-read |
| 0x16 | ATEST | RW | 0x00 | [3:0] 0=off, 1..8=IO0..7, 9=VDAC ; [4] keep connected during ops |
| 0x17 | DBG | RW | 0x00 | uo_out mux select |
| 0x18 | REPEAT | RW | 0x00 | repeat count for stress commands |
| 0x20 | MAN_WL | RW | 0 | [3:0] row, [5] WL on |
| 0x21 | MAN_CGS0 | RW | 0 | CGS[7:0] |
| 0x22 | MAN_CGS1 | RW | 0 | CGS[15:8] |
| 0x23 | MAN_CS | RW | 0 | [3:0] column index, [7] CS on |
| 0x24 | MAN_PRG | RW | 0 | PRG[7:0] |
| 0x25 | MAN_SRC | RW | 0x11 | [3:0] SSEL (one-hot), [7:4] USEL (one-hot); hardware enforces break-before-make |
| 0x26 | MAN_CTL | RW | 0x09 | [0] IOGND, [1] RDEN, [2] PEN, [3] PDIS, [4] pump clock on (regulated if PUMP[4]) |
| 0x27 | MAN_DAC | RW | 0 | DAC code driven while in manual mode |
| 0x28 | RAW | R | | live DOUT[7:0] |

Pulse time encoding: `T = (m+1) << (4*e)` clocks with `m = T[5:0]`, `e = T[7:6]`
(1 clock … 64 x 4096 clocks ≈ 5 ms at 50 MHz).

### Commands (write to CMD)

| Code | Command | Action |
|------|---------|--------|
| 0x01 | READ | sense byte at ADDR with VREAD → DATA |
| 0x02 | PROGRAM | program 0-bits of DATA into ADDR (ISPP + verify at VPV) |
| 0x03 | ERASE_ROW | erase the page containing ADDR (verify at VEV) |
| 0x04 | ERASE_SECTOR | erase the 4-row sector containing ADDR |
| 0x05 | ERASE_CHIP | erase everything |
| 0x06 | PROG_PULSE | one raw program pulse on 0-bits of DATA, no verify |
| 0x07 | ERASE_PULSE | one raw erase pulse on the row of ADDR, no verify |
| 0x08 | READ_DISTURB | REPEAT x 256 reads of ADDR |
| 0x10 | MANUAL | apply MAN registers to the macro for one TPROG-timed pulse |
| 0x11 | MANUAL_HOLD | apply MAN registers until CMD=0x12 |
| 0x12 | ABORT | stop, everything to idle |

## Experiment notes (from the literature survey)

* FN: J = A E^2 exp(-B/E), A ≈ 1.2e-6 A/V^2, B ≈ 240 MV/cm for an N+ poly emitter
  (Lenzlinger & Snow 1969; Weinberg 1982). 1 A/cm^2 needs ~12.7 MV/cm.
* CHE injection efficiency Ig/Id ≈ 1e-6..1e-8 at Vd = 4-5 V; expected program time
  for ΔVt = 2 V is ~0.2-20 ms per bit at Id ≈ 150 uA, hence ISPP and long-pulse knobs.
  Gate current peaks near Vg ≈ Vd: raising VPROG (CG) speeds programming.
* Comparable single-poly cells: Song/Kim/Kim (IRPS 2013, TED 2014) found the
  PMOS-coupling / tunnel-cap / NMOS-read topology among the best; Impinj pFET EEPROM
  with 7 nm oxide reaches 10-year retention in logic CMOS.
* Alternative erase without the pump: band-to-band hot-hole injection at the read
  transistor drain (CG = GND, BL = VAPWR) can be tried with the MANUAL registers.
* Suggested sweeps: program pulses 1 us … 1 ms (log), VPROG steps 0.1-0.2 V; erase
  pulses 10 us … 100 ms with VEE 7-14 V in 0.25-0.5 V steps; compare row variants.
