## How it works

A 4096-bit (512-byte) **floating-gate flash memory** built from ordinary
GF180MCU devices, with an I2C controller that exposes every program, erase and
read parameter, so the chip is also a test bench for flash physics.

**Bitcell.** Single-poly floating gate (FG) in 3.3 V gate oxide. The FG is
coupled to a control gate (CG, a PMOS-capacitor in the row's n-well), to an
erase gate (EG, a small tunnel capacitor in an n-well shared by all rows) and
is the gate of an NMOS read transistor in series with an NMOS select
transistor (gate = word line WL). Pitch 1.70 x 7.49 um.

* **Program**: channel hot electron injection. WL on, CG raised to VPROG
  (up to 5 V, from the on-chip DAC), bit line pulled to 5 V through a PMOS.
* **Erase**: Fowler-Nordheim tunnelling from the FG to the EG well, driven to
  8..14 V by an on-chip charge pump (6-stage Dickson, regulated by a
  comparator to 4 x VDAC). Unselected rows are inhibited by holding their CG
  at 5 V.
* **Read**: CG at VREAD, WL on; a clamped current sense amp per IO compares
  the cell current with a programmable reference (IREF, 16 steps).

Rows 0-7 use an N+ tunnel capacitor, rows 8-15 a P+ one (different barrier
height and erase speed): a built-in experiment.

**Array.** 16 rows x 256 columns in one analog macro, split into two banks
of 256 bytes: bank 0 is IO groups 0-7, bank 1 is IO groups 8-15, and the
banks share the rows. The `BANK` register (0x13) selects the bank that
program, read and the test bus act on; erase works on whole rows, so it
clears both banks. Byte address `A[7:0]` inside the bank: row `A[7:4]`,
column `A[3:0]`; bit `i` of each byte lives in IO group `8 x BANK + i`. A
row is a 16-byte page per bank, 4 rows are a sector.

**Analog macro** `fgflash_core` (554 x 204 um, Metal1-3): the
array, 16 row drivers (CG switch between two selectable sources), 16 column
groups (column mux, sense amp, program switch, test-bus switch), the VCG
source selector,
a pulse-density DAC with a two-pole RC filter (0..5 V), the erase pump with
its 10 Mohm VEE/4 divider and comparator, and the sense bias. VAPWR (5 V)
supplies the high-voltage switches, the DAC and the pump input.

**Controller** (standard cells, about 24k um^2): I2C slave at 7-bit address
**0x20**, register file, and a sequencer for READ, PROGRAM (with verify and
retries), ERASE_ROW / ERASE_SECTOR / ERASE_CHIP and two manual modes that
apply any combination of the macro's controls. Full reference:
`docs/registers.md`. Design notes: `docs/architecture.md`.

## How to test

Connect an I2C master to `uio[2]` (SCL) and `uio[3]` (SDA) with pull-ups to
3.3 V. Clock the design at 10..50 MHz (timings below assume 50 MHz). The
device acknowledges address 0x20.

Register pointer protocol: `S 0x40 PTR D0 D1 .. P` writes, `S 0x40 PTR Sr 0x41
D0 D1 .. P` reads (auto-increment, except on MEM at 0x05).

1. Read `ID` (0x00): 0xF1.
2. Erase sector 0: write `ADDR` (0x03) = 0x00, then `CMD` (0x02) = 0x04.
   Poll `STATUS` (0x01) until bit 0 (busy) is 0, or watch `uio[0]`.
3. Program: `ADDR` = 0x00, `DATA` (0x04) = 0x5A, `CMD` = 0x02. Afterwards
   `DATA` holds the verify result (0 bits = failed), `PULSES` (0x06) the
   number of pulses used, and `STATUS` bit 1 flags a failure.
4. Read back: `ADDR` = 0x00, then read `MEM` (0x05) repeatedly; each read
   senses the next byte (the controller stretches SCL while it senses).
   Or write `CMD` = 0x01 and read `DATA`.
5. Bank 1: write `BANK` (0x13) = 0x01 while idle; READ, PROGRAM and `MEM`
   then act on IO groups 8-15. Write 0x00 to return to bank 0. Erasing a
   row erases it in both banks.
6. Experiments: sweep `VPROG` (0x0A), `VERASE` (0x0B), `TPULSE` (0x0C),
   `SENSE` (0x0E: reference current and bit-line clamp) and `VREAD` (0x08).
   Reading a byte at several `VREAD` values gives the threshold distribution
   of its cells.

Analog pins:
`ua[0]` can be selected (`MAN_SRC`) as an external CG voltage in manual mode;
`ua[1]` is an analog test bus (`MISC[3:0]`) that shows one IO line of the
selected bank or the DAC output (VDAC). Leave them open if unused.

`uo[7:0]` shows live status: busy, err, VCMP, pump on, read enable, program,
WL on and the DAC bitstream.

## External hardware

An I2C master (for example the RP2040 on the Tiny Tapeout demo board).
Optional: a voltage source (0..5 V) on `ua[0]` and a high-impedance
voltmeter or scope on `ua[1]`.
