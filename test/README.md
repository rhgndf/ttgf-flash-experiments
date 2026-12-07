# Testbench for tt_um_rhgndf_fgflash

cocotb 2.x with Icarus Verilog.

* `tb.v`: instantiates `tt_um_rhgndf_fgflash` and models the I2C wires as
  wired-AND busses. The master drives `scl_m` / `sda_m`, the DUT drives
  through `uio_oe`.
* `fgflash_core_model.v`: behavioural model of the analog macro (both banks,
  `u_core0` and `u_core1`, are instances of it):
  * per-cell Vth, CHE program, FN erase, read;
  * RC-filtered pulse-density VDAC, charge pump and VCMP (VEE/4 > VDAC).

  It also checks the controller rules and counts each violation in
  `violations`: SSEL/USEL break-before-make, PRG vs. IOGND/RDEN, WL/CS
  one-hot, PEN/PCLK with WL=0, PDIS while PEN=0, and X on any input. Every
  test fails if the count of either bank is not 0.
* `i2c_master.py`: bit-banged open-drain I2C master that honours and counts
  clock stretching.
* `test.py`: the tests. They cover:
  * registers at 100 kHz, 400 kHz and 1 MHz (write-only configuration
    checked through the IREF/CLMP/ATEST pins);
  * READ, PROGRAM (verify failure, verify-only, unverified), MEM bursts,
    ERASE_ROW, ERASE_SECTOR and ERASE_CHIP;
  * pump clock divider, VEE regulation, pump timeout, busy/ABORT;
  * MANUAL and MANUAL_HOLD (all MAN_CTL / MAN_SRC fields), and the DAC;
  * BANK: data separation between the banks, the idle drive of the
    unselected bank on every clock, BANK writes ignored while busy;
  * a run at a 10 MHz clock.

The register and command reference is `../docs/registers.md`.

## How to run

```sh
make -B
python -m cocotb_tools.check_results results.xml
```

The full suite takes about 4 minutes.

Gate level: harden the project, copy the netlist to `gate_level_netlist.v`
and run `make -B GATES=yes`. The macro model is used in both cases.

Waveforms: `gtkwave tb.fst tb.gtkw` or `surfer tb.fst`.
