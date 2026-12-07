# fgflash controller: register and command reference

This file describes what the RTL in `src/` does, bit by bit.
`docs/architecture.md` covers the bitcell, the macro and the analog periphery.

The controller was first sized for a 1x2 tile: about 23.6k um^2 of GF180
standard cells (see [Area](#area)). Several features of the first version
were removed or simplified to get there; they are listed under
[Removed and simplified features](#removed-and-simplified-features). The 1x2
tile still proved too small to place and route it, so the design uses a 2x2
tile.

Conventions:
* `clk` is the TT clock, designed for 50 MHz and verified at 10 MHz. The
  hardened design meets 50 MHz at the typical corner (+8 ns slack); at the
  slow corner (ss, 125 C, 3.0 V) its limit is about 43 MHz.
* A "clock" means one `clk` period. Times in brackets assume 50 MHz.
* `T(x)` is the pulse-time encoding:
  `T(x) = (x[5:0] + 1) << (4 * x[7:6])` clocks, i.e. 1..64 ticks of 1, 16,
  256 or 4096 clocks.
* Two banks (two `fgflash_core` macros) of 256 bytes. BANK picks the macro
  that all commands, the MEM window and RAW act on; the other one sits in
  the idle drive and keeps its data.
* Byte address `A[7:0]` inside the bank: row = `A[7:4]` (16 rows), column in
  group = `A[3:0]`. One row is one 16-byte page. A sector is 4 rows (`A[7:6]`).

## Pins

| Pin | Dir | Function |
|-----|-----|----------|
| `uo[7:0]` | out | live status: {busy, err, VCMP (synchronized), PEN, RDEN, any PRG, WL on, DACD} |
| `uio[0]` | out (push-pull) | INT/BUSY, equal to STATUS[0] |
| `uio[2]` | open drain | I2C SCL (the controller stretches the clock) |
| `uio[3]` | open drain | I2C SDA |
| `ua[0]` | analog | external CG voltage (SSEL/USEL source 3, manual mode) |
| `ua[1]` | analog | analog test bus (ATEST) |
| `ui[7:0]`, `uio[7:4]`, `uio[1]` | | unused. Inputs are ignored; `uio[1]` and `uio[7:4]` are not driven |

## I2C slave

* 7-bit address **0x20**: write byte 0x40, read byte 0x41. Any other address
  is not acknowledged, and the slave ignores the bus until the next START.
  General call is not supported.
* Write: `S 0x40 PTR D0 D1 ... P` writes `D0` to register `PTR`, `D1` to
  `PTR+1`, and so on.
* Read: `S 0x40 PTR Sr 0x41 D0 D1 ... NACK P` reads `PTR`, `PTR+1`, and so on.
  A read without a pointer byte starts at the current pointer. The pointer
  persists between transfers.
* Pointer byte: only bits [4:0] are used, so 0x20..0xFF alias 0x00..0x1F. The
  pointer increments after every data byte and wraps from 0x1F to 0x00, with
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
  with 50 % duty at any `clk` from 10 to 50 MHz.
* Clock stretching (SCL held low) happens in two cases:
  * **MEM read**: SCL is held low after the ACK (address or master ACK),
    before the first data bit, until the byte has been sensed. There is no
    prefetch, so this happens for every MEM byte.
  * **MEM write**, while a previous PROGRAM is still running: SCL is held low
    after the 8th data bit, before the ACK bit, until the controller can
    accept the byte.

  SCL is released only once the SDA line reads back at the level the slave
  drives, so data setup time is met whatever the bus rise time.

## Register map

R = read, W = write, RW = both. The configuration registers 0x08..0x12 are
**write-only**: they read as 0x00. Unimplemented bits ignore writes.
Addresses 0x14..0x1F read 0x00 and ignore writes. Every register keeps its
value until the next write or `rst_n`, which resets it to the Reset column.

| Addr | Name | R/W | Reset | Bits |
|------|------|-----|-------|------|
| 0x00 | ID | R | 0xF1 | device id |
| 0x01 | STATUS | R | 0x00 | [0] busy, [1] err, [2] 0, [3] VCMP (synchronized), [4] PEN, [7:5] 0 |
| 0x02 | CMD | W | | start a command; reads 0 |
| 0x03 | ADDR | RW | 0x00 | byte address |
| 0x04 | DATA | RW | 0xFF | PROGRAM pattern and verify mask / READ result |
| 0x05 | MEM | RW | | memory window, see [MEM](#mem-window) |
| 0x06 | PULSES | R | 0x00 | [3:0] pulses applied by the last PROGRAM / ERASE_* |
| 0x07 | RAW | R | | live DOUT[7:0], not synchronized (0 while RDEN = 0) |
| 0x08 | VREAD | W | 0x66 | DAC code for READ, idle and manual mode (2.0 V) |
| 0x09 | VVFY | W | 0x80 | DAC code for program verify (2.5 V) |
| 0x0A | VPROG | W | 0xFF | DAC code for the CG during program pulses (5.0 V) |
| 0x0B | VERASE | W | 0x73 | erase target: VEE = 4 x VDAC(VERASE), default 9.0 V |
| 0x0C | TPULSE | W | 0x31 | program / erase / MANUAL pulse width `T(TPULSE)` (default 50 clocks = 1 us); also the pump timeout |
| 0x0D | TREAD | W | 0x48 | [7:4] settle `S`, [3:0] sense `N`, see [Timing](#timing-elements) |
| 0x0E | SENSE | W | 0x37 | [3:0] IREF, [5:4] CLMP (driven directly onto the macro pins) |
| 0x0F | MODE | W | 0x81 | [0] verify, [7:4] NPULSE: maximum pulses (0..15); [3:1] unused |
| 0x10 | MISC | W | 0x00 | [3:0] ATEST select, [5:4] pump clock divider |
| 0x11 | MAN_CTL | W | 0x01 | [0] IOGND, [1] RDEN, [2] PEN, [3] WL on, [4] CS on, [6:5] CG mode |
| 0x12 | MAN_SRC | W | 0x44 | [1:0] SSEL source, [2] SSEL on, [5:4] USEL source, [6] USEL on |
| 0x13 | BANK | RW | 0x00 | [0] selected bank (macro `u_core0` / `u_core1`); [7:1] read 0 |

Notes:
* **STATUS.busy**, which is also the INT pin, is 1 from the clock after a
  command is accepted until the command ends. The READ that serves a MEM
  read also sets busy.
* **STATUS.err** is set when:
  * a verified PROGRAM still fails after NPULSE pulses;
  * the pump does not reach VCMP within `T(TPULSE)` clocks;
  * a command or MEM write is rejected because the controller is busy.

  err is cleared when a command is accepted through CMD, or when ADDR is
  written while idle. MEM writes do not clear it, so after a MEM-write burst
  err reports a failure in any byte of the burst.
* **ADDR** and **DATA** writes are ignored while busy, except in MANUAL_HOLD,
  where they are accepted and take effect at once.
* **BANK** writes are ignored while busy (MANUAL_HOLD included) and within 3
  clocks of the end of a command, while SSEL/USEL return to GND. At the
  switch both macros see the idle drive, so it causes no glitch. The
  unselected macro gets WL, CGS, CS, PRG, RDEN, PEN, PCLK and ATEST = 0,
  IOGND = 1 and SSEL = USEL = GND; DACD, IREF and CLMP go to both (VDAC
  stays settled in either bank). ua[0]/ua[1] connect to both macros.
* VDAC = 5 V x code / 256: 0x66 is 2.0 V, 0x80 is 2.5 V, 0x73 is 2.25 V.
  The pump regulates VEE to 4 x VDAC (the macro compares VEE/4 with VDAC).
* **MISC[3:0] ATEST**: code `n` in 1..9 drives ATEST[n-1], i.e. IO0..IO7
  for 1..8 and VDAC for 9; 0 and 10..15 select nothing.
* **MISC[5:4]** divider `d`: PCLK = clk / 2^(d+1): 25 (default), 12.5, 6.25
  or 3.125 MHz at 50 MHz.

## Commands (write to CMD)

A command other than ABORT that is written while busy sets err and is
ignored. Undefined codes are ignored and do not change err.

| Code | Name | Summary |
|------|------|---------|
| 0x01 | READ | sense the byte at ADDR with CG = VREAD, result in DATA |
| 0x02 | PROGRAM | program the 0-bits of DATA into ADDR, verify at VVFY |
| 0x03 | ERASE_ROW | NPULSE erase pulses on the row of ADDR (16 bytes) |
| 0x04 | ERASE_SECTOR | NPULSE erase pulses on the 4-row sector of ADDR (64 bytes) |
| 0x05 | ERASE_CHIP | NPULSE erase pulses on all 16 rows of the selected bank |
| 0x10 | MANUAL | apply the manual pin values, then one `T(TPULSE)` pulse |
| 0x11 | MANUAL_HOLD | apply the manual pin values until ABORT |
| 0x12 | ABORT | stop everything and return to idle (accepted at any time) |

### Timing elements

The timer is a free-running 12-bit prescaler. A *tick* of grid `g` is every
16^g clocks (1, 16, 256, 4096). Every timed state ends on a tick of its own
grid, so a state that follows another timed state starts on its grid and its
length is exact.

| Element | Duration | What is on |
|---------|----------|-----------|
| settle | `S*256+1` .. `(S+1)*256` clocks (exactly `(S+1)*256` after a pulse of grid >= 2); ends on a 256-clock tick, and not before any SSEL/USEL break-before-make change is complete. A settle before a pulse also waits for a tick of the pulse grid | biases for the next step, RDEN, PRG and PEN off |
| sense | exactly `(N+1)*16` clocks | RDEN = 1; DOUT is sampled on the last clock |
| program pulse | exactly `T(TPULSE)` clocks | PRG = ~DATA |
| pump up | until synchronized VCMP = 1 on a tick of the TPULSE grid; at most `T(TPULSE)` clocks | PEN = 1, PCLK regulated |
| erase pulse | exactly `T(TPULSE)` clocks | PEN = 1, PCLK regulated |
| discharge | a settle | PEN = 0, PDIS = 1 |

Defaults (TREAD = 0x48): settle 1025..1280 clocks (20.5..25.6 us; the DAC
filter needs about 17 us for a full-scale step), sense 144 clocks (2.9 us).
At 10 MHz, TREAD = 0x14 gives similar times.

RDEN, PRG and PEN come straight from flip-flops, so they have no glitches.
They change on the clock edge where the state changes.

### READ (0x01)
1. **settle.** CG(row) = VREAD on SSEL. WL(row) and CS(col) are on,
   IOGND = 0.
2. **sense.** DATA <- DOUT.

PULSES is not changed. Duration about `256*(S+1) + 16*(N+1)` clocks
(23 us at the defaults).

### PROGRAM (0x02)
DATA is the pattern: its 0 bits are the bits to program. It is also the
verify mask: a bit that reads programmed becomes 1 and is never pulsed again.

* BEGIN: PULSES <- 0.
* If MODE[0] = 1 (verify): settle and sense at VVFY, DATA <- DATA | ~DOUT.
* Loop:
  1. If MODE[0] = 1 and DATA = 0xFF: done, err = 0.
  2. If PULSES = NPULSE: done. err = 1 if MODE[0] = 1.
  3. **settle** with CG = VDAC(VPROG), WL and CS on, IOGND = 0.
  4. **program pulse**: PRG = ~DATA for `T(TPULSE)` clocks. PULSES += 1.
  5. If MODE[0] = 1: verify (settle and sense at VVFY), DATA <- DATA | ~DOUT.
* Afterwards DATA = 0xFF on success; after a failure its 0 bits are the bits
  that did not verify. With verify off DATA is unchanged and exactly NPULSE
  pulses are applied. NPULSE = 0 with verify on is a verify-only check.
* One pulse at the default settings takes about 2600 clocks (52 us): settle,
  pulse, settle, sense.
* ISPP: write a higher VPROG and issue PROGRAM again; the verify at the start
  skips the bits that are already done.

### ERASE_ROW / ERASE_SECTOR / ERASE_CHIP (0x03 / 0x04 / 0x05)
The region is the row of ADDR, the sector `ADDR[7:6]` (rows 4s..4s+3), or all
16 rows. There is no erase verify: check the region with a MEM read burst.

* BEGIN: PULSES <- 0. Then NPULSE times:
  1. **settle** with SSEL = GND, CGS on for the rows of the region, WL and CS
     off, USEL = VAPWR (inhibits the other rows). The DAC is set to VERASE.
  2. **pump up**: PEN = 1, PCLK runs until the synchronized VCMP = 1. If that
     takes more than `T(TPULSE)` clocks: err = 1, PEN off, back to idle.
  3. **erase pulse** for `T(TPULSE)` clocks with PCLK regulated (bang-bang:
     PCLK stops while VCMP = 1). PULSES += 1.
  4. **discharge**: PEN = 0, PDIS = 1.

TPULSE is shared with PROGRAM: set it before each kind of operation (e.g.
0x31 = 1 us for programming, 0x93 = 20 x 256 clocks = 102 us for erasing).

### MANUAL (0x10) and MANUAL_HOLD (0x11)
In both modes the macro pins are set from MAN_CTL, MAN_SRC, ADDR and DATA:

| Pin | Value |
|-----|-------|
| WL | `1 << ADDR[7:4]` if MAN_CTL[3], else 0 |
| CS | `1 << ADDR[3:0]` if MAN_CTL[4], else 0 |
| CGS | MAN_CTL[6:5]: 0 none, 1 the row of ADDR, 2 the sector of ADDR (4 rows), 3 all rows |
| SSEL | `1 << MAN_SRC[1:0]` if MAN_SRC[2], else 0000 (sources: 0 GND, 1 VAPWR, 2 VDAC, 3 `ua[0]`). Break-before-make is applied |
| USEL | `1 << MAN_SRC[5:4]` if MAN_SRC[6], else 0000 |
| DACD | VREAD |
| IOGND | MAN_CTL[0] |
| RDEN | MAN_CTL[1] |
| PRG | ~DATA during the pulse / hold, only if MAN_CTL[0] = 0 and MAN_CTL[1] = 0 |
| PEN | MAN_CTL[2] during the pulse / hold, only if MAN_CTL[3] = 0 (WL off) |
| PDIS | NOT PEN |
| PCLK | runs while PEN = 1, divided by MISC[5:4], stopped while VCMP = 1 |

* **MANUAL**: one settle, with PRG and PEN off, then one pulse of
  `T(TPULSE)` clocks with PRG and PEN as in the table. Then the controller
  returns to idle.
* **MANUAL_HOLD**: the values apply at once, with no settle, until ABORT.
  MAN_CTL, MAN_SRC, ADDR, DATA, VREAD, SENSE and MISC may be rewritten while
  holding and take effect immediately (change ADDR with WL and CS off). RAW
  shows DOUT live, so this is also the way to sense with an external CG
  voltage (SSEL = `ua[0]`). MEM reads return DATA without sensing and leave
  ADDR unchanged. MEM writes and other commands are rejected, which sets err.

### ABORT (0x12)
ABORT is accepted in any state and returns to idle on the next clock:
* RDEN, PRG and PEN go off, and PDIS goes on;
* SSEL and USEL go to GND through break-before-make;
* a sensed MEM byte that was not yet sent is dropped.

PULSES, DATA and err keep their values.

## MEM window

* **Read**. For every byte the slave stretches SCL while a READ of ADDR runs
  (settle + sense), returns the byte, then ADDR += 1, wrapping from 0xFF to
  0x00 in the same bank. A burst therefore costs one settle and one sense per byte; set a
  short settle (TREAD[7:4] = 0) for long bursts.
* **Write**. The controller writes DATA and starts a PROGRAM at ADDR. When
  the program finishes, ADDR += 1. A further MEM byte is stretched until the
  previous program is done, so a burst programs consecutive bytes.
* Any register write drops a sensed byte that was not yet sent; the next MEM
  read senses ADDR again.

## Analog drive details

* **SSEL / USEL** are one-hot registers. A change always passes through
  0000 for 2 clocks (break-before-make, one shared counter). After reset both
  are 0000; they move to GND (0001) after the break. Automatic selection:

  | State | SSEL | USEL |
  |-------|------|------|
  | read / verify settle and sense | VDAC | GND |
  | program settle and pulse | VDAC | GND |
  | erase settle, pump, pulse and discharge | GND | VAPWR (inhibit) |
  | idle | GND | GND |

* **DAC** (DACD) is a pulse-density DAC: a binary rate multiplier on the
  free-running prescaler. In the clock where the lowest set bit of the
  counter is bit `j`, DACD = code[7-j], so code bit `k` is output 2^k times
  per 256 clocks, evenly spaced. The density is exactly code/256 over every
  256-clock period (the same mean as a first-order sigma-delta, without its
  accumulator). The code is VERASE in erase states, VPROG in program states,
  VVFY in the verify reads of PROGRAM, and VREAD otherwise (idle, READ,
  manual).
* **CGS**: the row of ADDR in read, verify and program states, the erase
  region in erase states, MAN_CTL[6:5] in manual mode, otherwise 0 (every CG
  on VCG_UNSEL).
* **WL / CS** are on only in read, verify and program states (row and column
  of ADDR) and in manual mode. They are never on while PEN = 1.
* **IOGND** is 1 except in read, verify and program states, or MAN_CTL[0] in
  manual mode.
* **PDIS** = NOT PEN.
* **PCLK** = clk / 2^(MISC[5:4]+1) while PEN = 1; held low while PEN = 0 and
  while the 2-FF synchronized VCMP = 1 (bang-bang regulation of VEE).
* **ATEST** is connected while idle and in manual mode, never during
  automatic operations.
* **IREF / CLMP** = SENSE[3:0] / SENSE[5:4], static.

## Removed and simplified features

Compared with the first version of the controller (44k um^2):

| Removed / changed | Replacement |
|-------------------|-------------|
| READ_DISTURB, REPEAT | repeated READ commands |
| PROG_PULSE, ERASE_PULSE | PROGRAM with MODE = 0x10 (one pulse, no verify); ERASE_* with NPULSE = 1 |
| write protect (WP on `ui[0]`) | none |
| MEM prefetch, read standby | every MEM read byte stretches for a settle + sense |
| erase verify (VEV) | MEM read of the region |
| ISPP register, MODE[4] skip pre-read | rewrite VPROG and re-issue PROGRAM; the first verify replaces the pre-read |
| FAILBITS | DATA after PROGRAM (0 bits = failed) |
| TPROG / TERASE, TSENSE / TCG | one TPULSE (`T(x)` encoding) and one TREAD (settle and sense nibbles), shared timer |
| NPULSE register (16 = max) | MODE[7:4], 0..15 (0 = verify only) |
| MODE[1] program CG from VAPWR | VPROG = 0xFF (5.0 V x 255/256), or manual mode |
| MODE[2] erase inhibit off | always on |
| MODE[3] READ CG from `ua[0]` | manual mode with SSEL = `ua[0]` and RAW |
| PUMP register (4-bit divider, regulation off) | MISC[5:4] power-of-two divider, always regulated |
| ATEST[4] connect during operations | none |
| DBG select | `uo_out` fixed to the status view |
| MAN_WL / MAN_CS / MAN_CGS0/1 / MAN_PRG / MAN_DAC | ADDR row/column, CG mode in MAN_CTL, PRG = ~DATA, DAC = VREAD |
| MAN_CTL PDIS and pump-clock bits | PDIS = NOT PEN, PCLK runs with PEN |
| readback of configuration registers and CMD | write-only |
| first-order sigma-delta DAC | binary rate multiplier (same density) |

## Area

GF180MCU 7-track typical library (`gf180mcu_fd_sc_mcu7t5v0__tt_025C_3v30`),
`yosys synth -flatten -top <block>; dfflibmap; abc; stat`:

| Block | Storage | Area (um^2) |
|-------|---------|-------------|
| `fgflash_i2c` | 32 FF | 4,768 |
| `fgflash_seq` | 52 FF | 9,512 |
| `fgflash_drv` | 14 FF | 3,591 |
| `fgflash_regs`: write decode, read mux, configuration registers (`fgflash_lreg`) | 78 latches | 4,882 |
| sum of the blocks | | 22,753 |
| **flattened `fgflash_ctrl`** | 98 FF + 78 latches | **22,237** |
| `fgflash_bank` (row / column / CG decode, idle gating), one per macro | | 2 x 2,276 |

The first version was 44.2k um^2.

The configuration registers are latches with asynchronous reset, written from
a flip-flop strobe, to save area; the I2C pointer and write data are stable
for several clocks around the strobe.
