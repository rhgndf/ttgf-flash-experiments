# fgflash controller: register and command reference

This file describes what the RTL in `src/` actually does, bit by bit.
`docs/architecture.md` covers the macro, the bias table and the original
register list. Where the two disagree, this file describes the silicon. The
differences are listed at the end.

Conventions:
* `clk` is the TT clock, designed for 50 MHz and verified at 10 MHz.
* A "clock" means one `clk` period. Times in brackets assume 50 MHz.
* `T(x)` is the pulse-time encoding: `T(x) = (x[5:0] + 1) << (4 * x[7:6])` clocks.
* Byte address `A[7:0]`: row = `A[7:4]` (16 rows), column in group = `A[3:0]`.
  One row is one 16-byte page. A sector is 4 rows (`A[7:6]`).

## Pins

| Pin | Dir | Function |
|-----|-----|----------|
| `ui[0]` | in | WP: 1 blocks PRG and PEN completely (see [Write protect](#write-protect)) |
| `uo[7:0]` | out | debug bus, selected by `DBG` |
| `uio[0]` | out (push-pull) | INT/BUSY, equal to STATUS[0] |
| `uio[2]` | open drain | I2C SCL (the controller stretches the clock) |
| `uio[3]` | open drain | I2C SDA |
| `ua[0]` | analog | external CG voltage (SSEL/USEL source 3) |
| `ua[1]` | analog | analog test bus (ATEST) |
| `ui[7:1]`, `uio[7:4]`, `uio[1]` | | unused. Inputs are ignored; `uio[1]` and `uio[7:4]` are not driven |

## I2C slave

* 7-bit address **0x20**: write byte 0x40, read byte 0x41. Any other address
  is not acknowledged, and the slave ignores the bus until the next START.
  General call is not supported.
* Write: `S 0x40 PTR D0 D1 ... P` writes `D0` to register `PTR`, `D1` to
  `PTR+1`, and so on.
* Read: `S 0x40 PTR Sr 0x41 D0 D1 ... NACK P` reads `PTR`, `PTR+1`, and so on.
  A read without a pointer byte starts at the current pointer. The pointer
  persists between transfers.
* Pointer byte: only bits [5:0] are used, so 0x40..0xFF alias 0x00..0x3F. The
  pointer increments after every data byte and wraps from 0x3F to 0x00, with
  one exception: it does **not** increment while it points at `MEM` (0x05).
  This lets bursts stream through memory.
* Every data byte is acknowledged, including writes to read-only or
  unimplemented registers, which are ignored.
* Repeated START is accepted in any state. STOP ends the transfer.
* Input conditioning: a 2-FF synchronizer, plus a filter that changes the line
  value only after two consecutive equal samples, so spikes of 1 clock are
  rejected. START and STOP are detected on the filtered lines.
* SDA is driven 3 to 4 clocks after SCL falls (80 ns at 50 MHz, 400 ns at
  10 MHz). That stays inside the Fm+ data-valid limit of 450 ns down to
  `clk` = 10 MHz.
* The filter detects SCL high and SCL low phases of 2 clocks or more. Keep
  them at least 3 clocks for margin; that covers 100 kHz, 400 kHz and 1 MHz
  with 50 % duty at any `clk` from 10 to 50 MHz. The Fm+ minimum
  t_HIGH = 260 ns is 2.6 clocks at 10 MHz.
* Clock stretching (SCL held low) happens in two cases:
  * **MEM read**, when no prefetched byte is ready: SCL is held low after the
    ACK (address or master ACK), before the first data bit, until the byte
    has been sensed.
  * **MEM write**, while a previous PROGRAM is still running: SCL is held low
    after the 8th data bit, before the ACK bit, until the controller can
    accept the byte.

  SCL is released only once the SDA line reads back at the level the slave
  drives, so data setup time is met whatever the bus rise time.

## Register map

R = read, W = write, RW = both. Unimplemented bits read 0 and ignore writes.
Addresses 0x19..0x1F and 0x29..0x3F read 0x00 and ignore writes.
Configuration and MAN registers keep their value until the next write or a
reset. `rst_n` resets every register to the value in the Reset column.

| Addr | Name | R/W | Reset | Bits |
|------|------|-----|-------|------|
| 0x00 | ID | R | 0xF1 | device id |
| 0x01 | STATUS | R | 0x00 / 0x04 | [0] busy, [1] err, [2] WP pin, [3] VCMP (synchronized), [4] PEN, [7:5] 0 |
| 0x02 | CMD | RW | 0x00 | write: start a command. Read: [4:0] = the last command started, or 0x12 after ABORT; [7:5] 0 |
| 0x03 | ADDR | RW | 0x00 | byte address |
| 0x04 | DATA | RW | 0xFF | PROGRAM data / READ result |
| 0x05 | MEM | RW | | memory window, see [MEM](#mem-window) |
| 0x06 | PULSES | R | 0x00 | [4:0] pulses applied by the last PROGRAM / ERASE_* / *_PULSE (0..16) |
| 0x07 | FAILBITS | R | 0x00 | verify result, see each command. READ_DISTURB uses it as a progress counter |
| 0x08 | VREAD | RW | 0x66 | DAC code for READ (2.0 V) |
| 0x09 | VPV | RW | 0x80 | DAC code for program verify (2.5 V) |
| 0x0A | VEV | RW | 0x4D | DAC code for erase verify (1.5 V) |
| 0x0B | VPROG | RW | 0xFF | DAC code for the CG during the first program pulse |
| 0x0C | VERASE | RW | 0x9A | erase target: VEE = 3 x VDAC(VERASE), default 9.0 V |
| 0x0D | ISPP | RW | 0x00 | added to the program CG code after each program pulse, saturating at 0xFF |
| 0x0E | TPROG | RW | 0x31 | program / MANUAL pulse width `T(TPROG)` (default 50 clocks = 1 us) |
| 0x0F | TERASE | RW | 0xC9 | erase pulse width `T(TERASE)`, also the pump timeout (default 40960 clocks = 819 us) |
| 0x10 | NPULSE | RW | 0x08 | [3:0] max program pulses, [7:4] max erase pulses; **0 means 16** |
| 0x11 | SENSE | RW | 0x37 | [3:0] IREF, [5:4] CLMP (driven directly onto the macro pins) |
| 0x12 | TSENSE | RW | 0x20 | sense time = `4 * TSENSE + 1` clocks of RDEN (default 2.6 us) |
| 0x13 | TCG | RW | 0x40 | settle time = `16 * TCG + 1` clocks (default 20.5 us) |
| 0x14 | PUMP | RW | 0x13 | [3:0] divider: PCLK = clk / (2 * (div + 1)); [4] regulate (gate PCLK while VCMP = 1) |
| 0x15 | MODE | RW | 0x07 | [0] verify, [1] program CG from VDAC (else VAPWR), [2] erase inhibit (USEL = VAPWR), [3] READ CG from `ua[0]`, [4] skip pre-read |
| 0x16 | ATEST | RW | 0x00 | [3:0] 0 off, 1..8 IO0..IO7, 9 VDAC, 10..15 off; [4] keep connected during automatic operations |
| 0x17 | DBG | RW | 0x00 | [1:0] `uo_out` select, see [Debug bus](#debug-bus) |
| 0x18 | REPEAT | RW | 0x00 | READ_DISTURB repeat count (x 256 reads) |
| 0x20 | MAN_WL | RW | 0x00 | [3:0] row, [5] WL on |
| 0x21 | MAN_CGS0 | RW | 0x00 | CGS[7:0] |
| 0x22 | MAN_CGS1 | RW | 0x00 | CGS[15:8] |
| 0x23 | MAN_CS | RW | 0x00 | [3:0] column, [7] CS on |
| 0x24 | MAN_PRG | RW | 0x00 | PRG[7:0] |
| 0x25 | MAN_SRC | RW | 0x11 | [3:0] SSEL, [7:4] USEL (one-hot; any other value gives "all off") |
| 0x26 | MAN_CTL | RW | 0x09 | [0] IOGND, [1] RDEN, [2] PEN, [3] PDIS, [4] pump clock on |
| 0x27 | MAN_DAC | RW | 0x00 | DAC code while in MANUAL / MANUAL_HOLD |
| 0x28 | RAW | R | | live DOUT[7:0], not synchronized |

Notes:
* **STATUS.busy**, which is also the INT pin, is 1 from the clock after a
  command is accepted until the command ends. A MEM prefetch does not set
  busy.
* **STATUS.err** is set when:
  * a verify fails after the maximum number of pulses;
  * the pump times out;
  * a command or MEM write is rejected, either because the controller is busy
    or because WP is set.

  err is cleared when a command is accepted through CMD, or when ADDR is
  written while the controller is not busy. MEM writes do not clear it, so
  after a MEM-write burst err reports a failure in any byte of the burst.
* **ADDR** and **DATA** writes are ignored while busy.
* VDAC = 5 V x code / 256: 0x66 is 2.0 V, 0x80 is 2.5 V, 0x4D is 1.5 V,
  0x9A is 3.0 V. VEE regulates to 3 x VDAC.

## Commands (write to CMD)

A command other than ABORT that is written while busy sets err and is
ignored. With WP = 1, commands 0x02..0x07 set err and are ignored. Undefined
codes are ignored and do not change err.

| Code | Name | Summary |
|------|------|---------|
| 0x01 | READ | sense the byte at ADDR with CG = VREAD, result in DATA |
| 0x02 | PROGRAM | program the 0-bits of DATA into ADDR (ISPP, verify at VPV) |
| 0x03 | ERASE_ROW | erase the row of ADDR (16 bytes), verify every byte at VEV |
| 0x04 | ERASE_SECTOR | erase the 4-row sector of ADDR (64 bytes), with verify |
| 0x05 | ERASE_CHIP | erase all 16 rows, with verify |
| 0x06 | PROG_PULSE | one program pulse on the 0-bits of DATA at ADDR, CG code VPROG, no verify |
| 0x07 | ERASE_PULSE | one erase pulse on the row of ADDR, no verify |
| 0x08 | READ_DISTURB | read the byte at ADDR `256 * REPEAT` times |
| 0x10 | MANUAL | apply the MAN registers, then one `T(TPROG)` pulse |
| 0x11 | MANUAL_HOLD | apply the MAN registers until ABORT |
| 0x12 | ABORT | stop everything and return to idle (accepted at any time) |

### Timing elements

| Element | Duration | What is on |
|---------|----------|-----------|
| settle | `16 * TCG + 1` clocks, and at least until any SSEL/USEL break-before-make change is complete | biases for the next step, with RDEN, PRG and PEN off |
| sense | `4 * TSENSE + 1` clocks | RDEN = 1; DOUT is sampled on the last clock |
| next byte | 1 clock | RDEN = 0, column changes (erase verify and READ_DISTURB, same row) |
| program pulse | exactly `T(TPROG)` clocks | PRG = mask |
| pump up | until synchronized VCMP = 1, at most `T(TERASE)` clocks | PEN = 1, PCLK |
| erase pulse | exactly `T(TERASE)` clocks | PEN = 1, PCLK regulated |
| discharge | `16 * TCG + 1` clocks | PEN = 0, PDIS = 1 |

RDEN, PRG and PEN come straight from flip-flops, so they have no glitches.
They change on the clock edge where the state changes.

### READ (0x01)
1. **settle.** CG(row) = VREAD on SSEL, or `ua[0]` when MODE[3] = 1. WL(row)
   and CS(col) are on, IOGND = 0. The settle is skipped (0 clocks) when the
   controller is in *read standby* for this row (see below).
2. **sense.** DATA <- DOUT.

FAILBITS and PULSES are not changed. Duration: `16*TCG + 4*TSENSE + 3`
clocks (23 us), or `4*TSENSE + 3` clocks (2.6 us) from standby.

**Read standby.** After a READ or READ_DISTURB, CGS(row of ADDR) stays on
while the controller is idle, with SSEL as for READ and the DAC at VREAD. WL, CS and RDEN are off. The next READ
or MEM read in the same row then skips the CG settle. Standby is cancelled by:
* writing ADDR, VREAD or MODE;
* ABORT;
* ADDR moving to a different row through MEM;
* any command that is not a READ.

### PROGRAM (0x02)
* BEGIN: PULSES <- 0, mask <- ~DATA, CG code <- VPROG.
* **Pre-read**, if MODE[0] = 1 and MODE[4] = 0: settle and sense at VPV, then
  mask <- mask & DOUT. Bits that already read as programmed are dropped.
* Loop:
  1. If MODE[0] = 1 and mask = 0: done, with err = 0.
  2. If PULSES = NPULSE[3:0], where 0 means 16: done. err = 1 if MODE[0] = 1.
  3. **settle** with CG = VDAC(CG code) when MODE[1] = 1, else VAPWR. WL and
     CS are on and IOGND = 0.
  4. **program pulse**: PRG = mask for `T(TPROG)` clocks. Then PULSES += 1
     and CG code += ISPP, saturating at 0xFF.
  5. If MODE[0] = 1: verify by settling and sensing at VPV, then
     mask <- mask & DOUT. Bits that pass are never pulsed again.
* FAILBITS = mask, the bits that still fail verify. With verify off,
  FAILBITS = ~DATA and exactly NPULSE[3:0] pulses are applied.
* One pulse at the default settings takes about 2230 clocks (45 us): settle,
  then pulse, then settle, then sense.

### ERASE_ROW / ERASE_SECTOR / ERASE_CHIP (0x03 / 0x04 / 0x05)
The region is the row of ADDR, the sector `ADDR[7:6]`, or all 16 rows.
* BEGIN: PULSES <- 0, FAILBITS <- 0xFF.
* **Verify pass**, run first when MODE[0] = 1 and MODE[4] = 0. It starts with
  FAILBITS <- 0, then visits every byte of the region in address order. For
  each row: settle at VEV, then for each byte sense, with a 1-clock gap
  between bytes. Each byte does FAILBITS |= ~DOUT, so FAILBITS ends up as
  the OR of all programmed bits in the region.
* Loop:
  1. If MODE[0] = 1 and FAILBITS = 0: done.
  2. If PULSES = NPULSE[7:4], where 0 means 16: done. err = 1 if MODE[0] = 1.
  3. **settle** with SSEL = GND, CGS on for the rows of the region, WL and CS
     off, USEL = VAPWR if MODE[2] = 1 (inhibit), else GND. The DAC is set to
     VERASE.
  4. **pump up**: PEN = 1, PCLK runs, until the synchronized VCMP = 1. If
     that takes more than `T(TERASE)` clocks: err = 1, discharge, and stop.
  5. **erase pulse** for `T(TERASE)` clocks, with PCLK regulated when
     PUMP[4] = 1. Then PULSES += 1.
  6. **discharge**: PEN = 0, PDIS = 1.
  7. If MODE[0] = 1: run the verify pass again.
* With MODE[0] = 0, exactly NPULSE[7:4] pulses are applied, where 0 means 16,
  and FAILBITS stays 0xFF.
* Verify-pass time: rows x (`16*TCG + 1`) + bytes x (`4*TSENSE + 2`) clocks.
  For a row that is 1025 + 16 x 130 = 3105 clocks (62 us). For the whole chip
  it is 49,680 clocks (1 ms).

### PROG_PULSE (0x06) / ERASE_PULSE (0x07)
These are one pulse of the PROGRAM or ERASE_ROW loop with no pre-read and no
verify, whatever MODE[0] is. PROG_PULSE uses CG code VPROG and mask ~DATA.
ERASE_PULSE works on the row of ADDR. PULSES = 1 afterwards. err is set only
by a pump timeout.

### READ_DISTURB (0x08)
The byte at ADDR is read `256 * REPEAT` times, with CG = VREAD and SSEL
chosen as for READ. The row is settled once; each read is sense followed by
a 1-clock gap. FAILBITS counts down from REPEAT, once per 256 reads, so it
shows progress. DATA holds the last result. REPEAT = 0 does nothing.

### MANUAL (0x10) and MANUAL_HOLD (0x11)
In both modes the macro pins come from the MAN registers:

| Pin | Value |
|-----|-------|
| WL | `1 << MAN_WL[3:0]` if MAN_WL[5], else 0 |
| CS | `1 << MAN_CS[3:0]` if MAN_CS[7], else 0 |
| CGS | {MAN_CGS1, MAN_CGS0} |
| SSEL / USEL | MAN_SRC halves, if one-hot or zero; otherwise 0000. Break-before-make is applied |
| DACD | sigma-delta of MAN_DAC |
| IOGND | MAN_CTL[0] |
| RDEN | MAN_CTL[1] and MAN_PRG = 0 |
| PRG | MAN_PRG during the pulse / hold, only if MAN_CTL[0] = 0, MAN_CTL[1] = 0 and WP = 0 |
| PEN | MAN_CTL[2] during the pulse / hold, only if WL is off (MAN_WL[5] = 0) and WP = 0 |
| PDIS | MAN_CTL[3], forced to 1 whenever PEN = 0 |
| PCLK | runs while PEN = 1 and MAN_CTL[4] = 1, gated by VCMP if PUMP[4] = 1 |

* **MANUAL**: one settle, with PRG and PEN off, then one pulse of `T(TPROG)`
  clocks with PRG and PEN as in the table. Then the controller returns to
  idle.
* **MANUAL_HOLD**: the values apply at once, with no settle, until ABORT. MAN
  registers may be rewritten while holding and take effect immediately. MEM
  reads return DATA without sensing, and ADDR still increments. MEM writes
  and other commands are rejected, which sets err.

### ABORT (0x12)
ABORT is accepted in any state and returns to idle on the next clock:
* RDEN, PRG and PEN go off, and PDIS goes on;
* SSEL and USEL go to GND through break-before-make;
* any prefetch and read standby are cancelled;
* CMD reads back 0x12.

PULSES, FAILBITS and err keep their values.

## MEM window

* **Read**. The slave returns the byte at ADDR, then ADDR += 1, wrapping from
  0xFF to 0x00. If no sensed byte for ADDR is ready, SCL is stretched while a
  READ runs. After every MEM byte is loaded, the controller prefetches the
  next one in the background, so DATA ends up holding the byte at the new
  ADDR. Within a row, each prefetch takes `4*TSENSE + 3` clocks, which hides
  completely behind a byte at 1 MHz. A row change costs one CG settle.
* **Write**. The controller writes DATA and starts a PROGRAM at ADDR. When
  the program finishes, ADDR += 1. A further MEM byte is stretched until the
  previous program is done, so a burst programs consecutive bytes.
* Any register write cancels a running or finished prefetch. Reading MEM
  after that starts a new READ at ADDR, with stretching.
* MEM in MANUAL_HOLD: a read returns DATA without sensing.
* A MEM write while busy is not rejected. SCL is stretched until the
  controller is idle, except in MANUAL_HOLD, where the write is rejected
  (err = 1). A MEM write rejected because WP = 1 still updates DATA but
  programs nothing.

## Write protect

While `ui[0]` = 1:
* commands 0x02..0x07 and MEM writes are rejected and set err;
* PRG and PEN are forced to 0, also in MANUAL / MANUAL_HOLD. The PEN gate
  also makes PDIS = 1.

READ, READ_DISTURB and the manual bias pins still work.

## Analog drive details

* **SSEL / USEL** are one-hot registers. A change always passes through
  0000 for at least 2 clocks (break-before-make). After reset both are 0000;
  they move to GND (0001) after the break. Automatic selection:

  | State | SSEL | USEL |
  |-------|------|------|
  | READ / READ_DISTURB settle and sense, read standby | VDAC, or `ua[0]` if MODE[3] | GND |
  | verify (PROGRAM at VPV, ERASE at VEV) | VDAC | GND |
  | program settle and pulse | VDAC if MODE[1], else VAPWR | GND |
  | erase settle, pump, pulse and discharge | GND | VAPWR if MODE[2], else GND |
  | idle, other | GND | GND |

* **DAC** (DACD) is a first-order sigma-delta: an 8-bit accumulator with
  DACD = carry out. The density is exactly code/256 over every 256-clock
  window. The code comes from the first of these that applies:
  1. MAN_DAC in manual states;
  2. VERASE in erase states;
  3. the ISPP CG code in program states;
  4. VPV in PROGRAM verify;
  5. VEV in ERASE verify;
  6. VREAD otherwise, including idle.
* **CGS**: the selected row (reads, programs, read standby), the erase
  region (erase states), or MAN_CGS. Otherwise 0, so every CG is on
  VCG_UNSEL.
* **WL / CS** are on only in read, verify and program states (row and column
  of ADDR, or of the erase-verify scan address) and in manual mode. They are
  never on while PEN = 1.
* **IOGND** is 1 except in read, verify and program states, or as MAN_CTL[0]
  in manual mode.
* **PDIS** = NOT PEN in automatic mode.
* **PCLK** = clk / (2 * (PUMP[3:0] + 1)) while PEN = 1. It is held low while
  PEN = 0, and, with PUMP[4] = 1, while the 2-FF synchronized VCMP = 1. The
  default is 6.25 MHz.
* **ATEST**: code `n` in 1..9 drives ATEST[n-1]. Codes 1..8 select IO0..IO7,
  9 selects VDAC. It is connected while idle and in manual mode; during other
  operations it is connected only if ATEST[4] = 1.
* **IREF / CLMP** = SENSE[3:0] / SENSE[5:4], static.

## Debug bus (`uo_out`, DBG[1:0])

| DBG | uo[7] | uo[6] | uo[5] | uo[4] | uo[3] | uo[2] | uo[1] | uo[0] |
|-----|-------|-------|-------|-------|-------|-------|-------|-------|
| 0 | busy | err | VCMP (sync) | PEN | RDEN | any PRG | WL on | DACD |
| 1 | DOUT[7] | | | | | | | DOUT[0] |
| 2 | prefetch valid | read standby | op[1] | op[0] | state[3] | state[2] | state[1] | state[0] |
| 3 | ADDR[7] | | | | | | | ADDR[0] |

The state encoding is 0 idle, 1 decide, 2 program settle, 3 program pulse,
4 read settle, 5 sense, 6 next byte, 7 begin, 8 erase settle, 9 pump up,
10 erase pulse, 11 discharge, 12 manual settle, 13 manual pulse, 14 manual
hold.

## Differences from `docs/architecture.md`

* **NPULSE**: a field value of 0 means 16 pulses. With the reset value 0x08,
  ERASE_* allows 16 pulses rather than 0.
* **CMD reads back** the last command, not write-only.
* **DBG** has 2 bits, giving 4 debug views.
* **PULSES** is 5 bits wide (0..16).
* **TSENSE** = 4 clocks per LSB and **TCG** = 16 clocks per LSB. A
  quantization of +1 clock is added to each.
* **err** also flags rejected commands and pump timeouts. It is cleared by an
  accepted CMD or by an ADDR write.
* **Pump timeout**: if VCMP is not reached within `T(TERASE)`, the erase stops
  with err set.
* **MEM**: the pointer does not auto-increment on MEM, so bursts stream. The
  byte is prefetched, and DATA holds the prefetched byte.
* **Read standby** is new.
* **MODE[3]** (`ua[0]` as CG) applies to READ and READ_DISTURB only. Verify
  always uses VDAC.
* **MANUAL**: PRG, PEN and RDEN are gated in hardware to follow the macro
  rules. A MAN_SRC half that is not one-hot is replaced by 0000.
* **ATEST**: the macro's ATEST bus is also connected while idle and in manual
  mode.
* **Storage**: configuration and MAN registers are latches with asynchronous
  reset, written from a flip-flop strobe, to save area. The I2C pointer and
  write data are stable for several clocks around the strobe.
