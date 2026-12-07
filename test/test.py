# SPDX-FileCopyrightText: © 2026 rhgndf
# SPDX-License-Identifier: Apache-2.0
"""cocotb tests for tt_um_rhgndf_fgflash (fgflash controller + macro model)."""

import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, First, FallingEdge, RisingEdge, Timer
from cocotb.utils import get_sim_time

from i2c_master import I2CMaster

# register map (docs/registers.md)
ID, STATUS, CMD, ADDR, DATA, MEM, PULSES, RAW = range(8)
VREAD, VVFY, VPROG, VERASE, TPULSE, TREAD, SENSE, MODE, MISC, MAN_CTL, MAN_SRC, BANK = range(0x08, 0x14)

# STATUS bits
ST_BUSY, ST_ERR, ST_VCMP, ST_PEN = 0x01, 0x02, 0x08, 0x10

# commands
C_READ, C_PROGRAM, C_ERASE_ROW, C_ERASE_SECTOR, C_ERASE_CHIP = 0x01, 0x02, 0x03, 0x04, 0x05
C_MANUAL, C_MANUAL_HOLD, C_ABORT = 0x10, 0x11, 0x12

# reset values of the write-only configuration registers 0x08..0x12
CFG_RESET = [0x66, 0x80, 0xFF, 0x73, 0x31, 0x48, 0x37, 0x81, 0x20, 0x01, 0x44]

FAST_TPULSE = 0x93   # 20 x 256 clocks (~100 us at 50 MHz)
ERASE_MODE = 0x11    # one erase pulse


class Env:
    def __init__(self, dut, period_ns, i2c):
        self.dut = dut
        self.period_ns = period_ns
        self.i2c = i2c
        self.cores = [dut.user_project.u_core0, dut.user_project.u_core1]
        self.core = self.cores[0]          # BANK = 0 after reset

    async def wr(self, ptr, *data):
        await self.i2c.write_regs(ptr, list(data))

    async def rd(self, ptr, n=1):
        v = await self.i2c.read_regs(ptr, n)
        return v if n > 1 else v[0]

    async def cmd(self, code):
        await self.wr(CMD, code)

    def busy(self):
        return int(self.dut.int_pin.value) == 1

    async def wait_idle(self, timeout_us=20000):
        t_end = get_sim_time("ns") + timeout_us * 1000
        while self.busy():
            await First(FallingEdge(self.dut.int_pin), Timer(10, unit="us"))
            assert get_sim_time("ns") < t_end, "timeout waiting for idle"
        await ClockCycles(self.dut.clk, 2)

    async def status(self):
        return await self.rd(STATUS)

    async def read_byte(self, addr):
        await self.wr(ADDR, addr)
        await self.cmd(C_READ)
        await self.wait_idle()
        return await self.rd(DATA)

    async def program(self, addr, value, expect_ok=True):
        """PROGRAM DATA=value at addr; returns the number of pulses."""
        await self.wr(ADDR, addr, value)
        await self.cmd(C_PROGRAM)
        await self.wait_idle()
        st = await self.rd(STATUS)
        pulses = await self.rd(PULSES)
        data = await self.rd(DATA)
        if expect_ok:
            assert st & ST_ERR == 0, f"PROGRAM {addr:#04x}={value:#04x} failed: status {st:#04x} DATA {data:#04x}"
            assert data == 0xFF, f"PROGRAM {addr:#04x}: DATA {data:#04x}"
        return pulses

    async def erase(self, code, addr, tpulse=FAST_TPULSE, mode=ERASE_MODE):
        await self.wr(TPULSE, tpulse)
        await self.wr(MODE, mode)
        await self.wr(ADDR, addr)
        await self.cmd(code)
        assert self.busy()
        await self.wait_idle()
        st = await self.status()
        assert st & ST_ERR == 0, f"erase failed {st:#04x}"
        assert await self.rd(PULSES) == mode >> 4

    async def mem_read(self, addr, n):
        await self.wr(ADDR, addr)
        return await self.i2c.read_regs(MEM, n)

    def violations(self):
        return sum(int(c.violations.value) for c in self.cores)

    def check_rules(self):
        assert self.violations() == 0, f"{self.violations()} macro rule violations"


async def setup(dut, period_ns=20, i2c_hz=1_000_000):
    clock = Clock(dut.clk, period_ns, unit="ns")
    cocotb.start_soon(clock.start())
    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_ext.value = 0
    dut.scl_m.value = 1
    dut.sda_m.value = 1
    cores = [dut.user_project.u_core0, dut.user_project.u_core1]
    for core in cores:
        core.check_en.value = 0
        core.reinit.value = 1      # fresh erased arrays for every test
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 10)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 5)
    env = Env(dut, period_ns, I2CMaster(dut, i2c_hz))
    for core in cores:
        core.bbm_min_ns.value = 1.5 * period_ns
        core.violations.value = 0
        core.reinit.value = 0
        core.check_en.value = 1
    return env


def onehot(n, width=16):
    return (1 << n) & ((1 << width) - 1)


# =============================================================================
# Register access
# =============================================================================
async def register_checks(env):
    i2c = env.i2c
    core = env.core
    assert await env.rd(ID) == 0xF1

    # readable registers after reset (MEM (0x05) is skipped: reading it senses memory)
    assert await env.rd(0x00, 5) == [0xF1, 0x00, 0x00, 0x00, 0xFF]
    assert await env.rd(PULSES, 2) == [0x00, 0x00]
    # configuration registers are write-only (read 0), BANK is 0, 0x14..0x1F read 0
    assert await env.rd(0x08, 24) == [0] * 24
    # reset values that are visible on the macro pins
    assert int(core.IREF.value) == 0x7 and int(core.CLMP.value) == 0x3
    assert int(core.ATEST.value) == 0

    # write / read back with auto-increment
    rnd = random.Random(1234)
    a, d = rnd.randrange(256), rnd.randrange(256)
    await env.wr(ADDR, a, d)
    assert await env.rd(ADDR, 2) == [a, d]

    # one burst over all configuration registers; SENSE and MISC show on pins
    sense = rnd.randrange(64)
    cfg = list(CFG_RESET)
    cfg[SENSE - VREAD] = sense
    cfg[MISC - VREAD] = 0x25                  # ATEST = IO4
    await env.wr(VREAD, *cfg)
    assert int(core.IREF.value) == sense & 0xF and int(core.CLMP.value) == sense >> 4
    assert int(core.ATEST.value) == onehot(4, 9)
    assert await env.rd(0x08, 11) == [0] * 11
    await env.wr(MISC, 0x29)                  # ATEST = VDAC
    assert int(core.ATEST.value) == onehot(8, 9)
    await env.wr(MISC, 0x00)
    assert int(core.ATEST.value) == 0
    # BANK keeps bit 0 only; unimplemented addresses read 0 and ignore writes
    await env.wr(BANK, 0xAA, 0x55)
    assert await env.rd(BANK, 2) == [0, 0]
    assert await env.rd(ADDR, 2) == [a, d]

    # wrong address is NACKed, bus still works afterwards
    assert not await i2c.probe(0x21)
    assert not await i2c.probe(0x10)
    assert await i2c.probe(0x20)
    assert await env.rd(ID) == 0xF1
    env.check_rules()


@cocotb.test()
async def test_registers_400k(dut):
    """Readable registers, write-only configuration, NACK, at 400 kHz / 50 MHz."""
    env = await setup(dut, 20, 400_000)
    await register_checks(env)


@cocotb.test()
async def test_registers_1m(dut):
    """Register access at 1 MHz (Fm+) / 50 MHz."""
    env = await setup(dut, 20, 1_000_000)
    await register_checks(env)


@cocotb.test()
async def test_registers_100k(dut):
    """Register access at 100 kHz, short."""
    env = await setup(dut, 20, 100_000)
    assert await env.rd(ID) == 0xF1
    await env.wr(ADDR, 0x12, 0x34)
    assert await env.rd(ADDR, 2) == [0x12, 0x34]
    await env.wr(SENSE, 0x2C)
    assert int(env.core.IREF.value) == 0xC and int(env.core.CLMP.value) == 0x2


# =============================================================================
# Memory operations
# =============================================================================
@cocotb.test()
async def test_read_erased(dut):
    """READ and MEM reads of fresh (erased) memory return 0xFF."""
    env = await setup(dut)
    assert await env.read_byte(0x37) == 0xFF
    assert (await env.status()) & (ST_BUSY | ST_ERR) == 0
    env.i2c.stretch_count = 0
    assert await env.mem_read(0x40, 4) == [0xFF] * 4
    assert await env.rd(ADDR) == 0x44
    # every MEM byte waits for its sense: SCL was stretched
    assert env.i2c.stretch_count >= 4, env.i2c.stretch_count
    env.check_rules()


@cocotb.test()
async def test_program_read(dut):
    """PROGRAM (pulse + verify) then READ back; MEM write path."""
    env = await setup(dut)
    core = env.core
    p0 = int(core.prg_pulses.value)
    pulses = await env.program(0x23, 0xA5)
    assert 1 <= pulses <= 8, pulses
    assert int(core.prg_pulses.value) - p0 == pulses
    dut._log.info(f"PROGRAM used {pulses} pulses")
    assert await env.read_byte(0x23) == 0xA5
    # neighbours untouched
    assert await env.read_byte(0x22) == 0xFF
    assert await env.read_byte(0x24) == 0xFF
    # programming 1-bits never changes anything; already-0 bits are fine
    pulses = await env.program(0x23, 0xFF)
    assert pulses == 0
    pulses = await env.program(0x23, 0xA4)   # only bit 0 still to program
    assert pulses >= 1
    assert await env.read_byte(0x23) == 0xA4
    # MEM write: program at ADDR, ADDR++
    await env.wr(ADDR, 0x30)
    await env.wr(MEM, 0x3C)
    await env.wait_idle()
    assert await env.rd(ADDR) == 0x31
    assert (await env.status()) & ST_ERR == 0
    assert await env.read_byte(0x30) == 0x3C
    env.check_rules()


@cocotb.test()
async def test_program_verify(dut):
    """Verify failure (err, failed bits in DATA), verify-only, unverified PROGRAM."""
    env = await setup(dut)
    core = env.core
    # weak programming (CG ~2.8 V: Vth saturates below VVFY): fails after NPULSE
    await env.wr(VPROG, 0x90)
    await env.wr(MODE, 0x31)                  # verify, 3 pulses
    await env.wr(ADDR, 0x51, 0x5A)
    await env.cmd(C_PROGRAM)
    await env.wait_idle()
    assert (await env.status()) & ST_ERR, "expected verify failure"
    assert await env.rd(PULSES) == 3
    assert await env.rd(DATA) == 0x5A         # 0 bits = bits that did not verify
    # verify only (NPULSE = 0)
    await env.wr(MODE, 0x01)
    await env.wr(DATA, 0x5A)
    await env.cmd(C_PROGRAM)
    await env.wait_idle()
    assert (await env.status()) & ST_ERR
    assert await env.rd(PULSES) == 0
    # full CG: programs and verifies
    await env.wr(VPROG, 0xFF)
    await env.wr(MODE, 0x81)
    pulses = await env.program(0x51, 0x5A)
    assert 1 <= pulses <= 8
    assert await env.read_byte(0x51) == 0x5A
    await env.wr(MODE, 0x01)
    assert await env.program(0x51, 0x5A) == 0
    # without verify: exactly NPULSE pulses, never an error
    await env.wr(MODE, 0x30)
    p0 = int(core.prg_pulses.value)
    assert await env.program(0x52, 0x0F, expect_ok=False) == 3
    assert (await env.status()) & ST_ERR == 0
    assert int(core.prg_pulses.value) - p0 == 3
    assert await env.read_byte(0x52) == 0x0F
    env.check_rules()


@cocotb.test()
async def test_mem_burst(dut):
    """MEM write burst (stretched while programming) and MEM read burst across a row boundary."""
    env = await setup(dut)
    pattern = [0x12, 0x34, 0x56, 0x78]
    await env.wr(ADDR, 0x0E)
    env.i2c.stretch_count = 0
    await env.wr(MEM, *pattern)          # each byte is programmed in turn
    await env.wait_idle()
    assert env.i2c.stretch_count >= 3, env.i2c.stretch_count
    assert await env.rd(ADDR) == 0x12
    assert (await env.status()) & ST_ERR == 0
    env.i2c.stretch_count = 0
    got = await env.mem_read(0x0C, 8)
    assert got == [0xFF, 0xFF] + pattern + [0xFF, 0xFF], [hex(x) for x in got]
    assert await env.rd(ADDR) == 0x14
    dut._log.info(f"MEM burst of 8 bytes: {env.i2c.stretch_count} stretches")
    assert env.i2c.stretch_count >= 8
    env.check_rules()


@cocotb.test()
async def test_erase_row(dut):
    """ERASE_ROW restores 0xFF in its row and does not disturb other rows."""
    env = await setup(dut)
    for a, v in [(0x1F, 0x00), (0x20, 0x11), (0x25, 0x00), (0x2F, 0x5A), (0x30, 0x0F)]:
        await env.program(a, v)
    await env.erase(C_ERASE_ROW, 0x27)
    assert await env.mem_read(0x20, 16) == [0xFF] * 16
    assert await env.read_byte(0x1F) == 0x00
    assert await env.read_byte(0x30) == 0x0F
    # NPULSE erase pulses
    await env.erase(C_ERASE_ROW, 0x20, mode=0x21)
    env.check_rules()


@cocotb.test()
async def test_erase_sector(dut):
    """ERASE_SECTOR erases rows 4s..4s+3 only."""
    env = await setup(dut)
    for a in [0x3F, 0x40, 0x7F, 0x80]:
        await env.program(a, 0x00)
    await env.erase(C_ERASE_SECTOR, 0x66)
    assert await env.read_byte(0x40) == 0xFF
    assert await env.read_byte(0x7F) == 0xFF
    assert await env.read_byte(0x3F) == 0x00
    assert await env.read_byte(0x80) == 0x00
    env.check_rules()


@cocotb.test()
async def test_erase_chip(dut):
    """ERASE_CHIP erases everything (checked with a full MEM burst read)."""
    env = await setup(dut)
    for a in [0x05, 0x45, 0x85, 0xC5, 0xFF]:
        await env.program(a, 0x00)
    await env.erase(C_ERASE_CHIP, 0x00)
    await env.wr(TREAD, 0x08)                 # shortest settle for the burst
    got = await env.mem_read(0x00, 256)
    assert got == [0xFF] * 256
    env.check_rules()


def idle_drive_errors(core):
    """Inputs of a macro that differ from the idle drive of an unselected bank."""
    exp = dict(WL=0, CGS=0, CS=0, PRG=0, IOGND=1, RDEN=0, SSEL=1, USEL=1,
               PEN=0, PCLK=0, PDIS=1, ATEST=0)
    return {k: int(getattr(core, k).value) for k in exp if int(getattr(core, k).value) != exp[k]}


@cocotb.test()
async def test_banks(dut):
    """BANK selects the macro; the other bank sees the idle drive and keeps its data."""
    env = await setup(dut)
    c0, c1 = env.cores
    bad = []

    async def watch(core):
        while True:
            await RisingEdge(dut.clk)
            if errs := idle_drive_errors(core):
                bad.append((get_sim_time("ns"), errs))

    assert await env.rd(BANK) == 0
    await env.program(0x42, 0xA5)
    await env.wr(MISC, 0x25)                  # ATEST = IO4, follows the bank
    assert int(c0.ATEST.value) == onehot(4, 9) and int(c1.ATEST.value) == 0
    await env.wr(MISC, 0x00)

    await env.wr(BANK, 0xFF)
    assert await env.rd(BANK) == 0x01
    w = cocotb.start_soon(watch(c0))
    assert await env.read_byte(0x42) == 0xFF  # bank 1 is still erased
    await env.program(0x42, 0x3C)
    await env.program(0x43, 0x00)
    assert await env.mem_read(0x41, 4) == [0xFF, 0x3C, 0x00, 0xFF]

    # BANK is ignored while busy (erase of row 4 in bank 1)
    await env.wr(TPULSE, FAST_TPULSE)
    await env.wr(MODE, ERASE_MODE)
    await env.wr(ADDR, 0x40)
    await env.cmd(C_ERASE_ROW)
    assert env.busy()
    await env.wr(BANK, 0x00)
    assert await env.rd(BANK) == 0x01
    await env.wait_idle()
    assert (await env.status()) & ST_ERR == 0
    assert await env.mem_read(0x40, 4) == [0xFF] * 4
    w.kill()
    assert not bad, f"bank 0 inputs left the idle drive: {bad[:3]}"

    await env.wr(BANK, 0x00)
    assert await env.read_byte(0x42) == 0xA5  # bank 0 kept its data
    assert idle_drive_errors(c1) == {}
    env.check_rules()


@cocotb.test()
async def test_pump_regulation(dut):
    """Erase pump: PCLK = clk / 2^(div+1), VEE regulated at 4 x VDAC(VERASE)."""
    env = await setup(dut)
    core = env.core
    await env.program(0x95, 0x00)
    await env.wr(TPULSE, 0xA7)                # 40 x 256 clocks ~ 205 us
    await env.wr(MODE, ERASE_MODE)
    await env.wr(ADDR, 0x95)
    await env.cmd(C_ERASE_ROW)
    await RisingEdge(core.PEN)
    await RisingEdge(core.PCLK)
    t0 = get_sim_time("ns")
    await RisingEdge(core.PCLK)
    period = round((get_sim_time("ns") - t0) / env.period_ns)
    assert period == 2, f"PCLK period {period} clocks"   # MISC[5:4] = 0
    # wait until the pump reached the target (VCMP seen), then observe
    while int(core.VCMP.value) == 0:
        await ClockCycles(dut.clk, 50)
    assert (await env.status()) & (ST_PEN | ST_BUSY) == ST_PEN | ST_BUSY
    target = 4 * 5000.0 * 0x73 / 256
    vmin, vmax = 1e9, 0
    for _ in range(200):
        await ClockCycles(dut.clk, 20)
        v = float(core.vee.value)
        vmin, vmax = min(vmin, v), max(vmax, v)
        assert int(core.PEN.value) == 1
        assert int(core.WL.value) == 0
    dut._log.info(f"VEE regulated {vmin:.0f}..{vmax:.0f} mV (target {target:.0f})")
    assert target * 0.95 < vmin and vmax < target * 1.05
    await env.wait_idle()
    assert int(core.PEN.value) == 0
    assert int(core.PDIS.value) == 1
    assert await env.rd(PULSES) == 1
    assert (await env.status()) & ST_ERR == 0
    assert await env.read_byte(0x95) == 0xFF
    # fastest pump clock: clk / 2
    await env.wr(MISC, 0x00)
    await env.cmd(C_ERASE_ROW)
    await RisingEdge(core.PEN)
    await RisingEdge(core.PCLK)
    t0 = get_sim_time("ns")
    await RisingEdge(core.PCLK)
    assert round((get_sim_time("ns") - t0) / env.period_ns) == 2
    await env.cmd(C_ABORT)
    env.check_rules()


@cocotb.test()
async def test_pump_timeout(dut):
    """The pump must reach VCMP within one TPULSE: else the erase stops with err."""
    env = await setup(dut)
    await env.wr(VERASE, 0xF0)                # 4 x 4.7 V: above the pump's reach
    await env.wr(TPULSE, 0x81)                # 2 x 256 clocks
    await env.wr(MODE, ERASE_MODE)
    await env.wr(ADDR, 0x40)
    await env.cmd(C_ERASE_ROW)
    await env.wait_idle()
    assert (await env.status()) & ST_ERR
    assert await env.rd(PULSES) == 0
    assert int(env.core.PDIS.value) == 1
    env.check_rules()


@cocotb.test()
async def test_busy_and_abort(dut):
    """Commands are rejected while busy; ABORT stops an erase and returns to idle."""
    env = await setup(dut)
    core = env.core
    await env.wr(TPULSE, 0xFF)               # 64 x 4096 clocks: long
    await env.wr(ADDR, 0x00)
    await env.cmd(C_ERASE_ROW)
    await First(RisingEdge(core.PEN), Timer(200, unit="us"))
    assert env.busy()
    assert int(core.PEN.value) == 1
    await env.cmd(C_READ)
    st = await env.status()
    assert st & (ST_BUSY | ST_ERR) == ST_BUSY | ST_ERR   # rejected
    await env.wr(ADDR, 0x55)                 # ignored while busy
    await env.cmd(C_ABORT)
    await ClockCycles(dut.clk, 2)
    assert not env.busy()
    assert int(core.PEN.value) == 0
    assert int(core.PDIS.value) == 1
    assert await env.rd(ADDR) == 0x00
    await ClockCycles(dut.clk, 10)
    assert int(core.SSEL.value) == 0b0001
    assert int(core.USEL.value) == 0b0001
    env.check_rules()


# =============================================================================
# Manual modes, DAC
# =============================================================================
@cocotb.test()
async def test_manual(dut):
    """MANUAL_HOLD drives the macro pins from MAN_CTL / MAN_SRC / ADDR / DATA; MANUAL is TPULSE-timed."""
    env = await setup(dut)
    c = env.core
    # row 5 / column 3 from ADDR, CG of row 5, SSEL = VDAC, USEL = GND, VREAD 2.5 V
    await env.wr(ADDR, 0x53)
    await env.wr(VREAD, 0x80)
    await env.wr(MAN_CTL, 0x39, 0x46)        # IOGND WL CS CG=row; SSEL=VDAC USEL=GND
    assert int(c.WL.value) == 0              # not applied before the command
    await env.cmd(C_MANUAL_HOLD)
    await ClockCycles(dut.clk, 10)
    assert env.busy()
    assert int(c.WL.value) == onehot(5)
    assert int(c.CGS.value) == onehot(5)
    assert int(c.CS.value) == onehot(3)
    assert int(c.SSEL.value) == 0b0100
    assert int(c.USEL.value) == 0b0001
    assert int(c.IOGND.value) == 1 and int(c.RDEN.value) == 0
    assert int(c.PEN.value) == 0 and int(c.PDIS.value) == 1
    assert int(c.PRG.value) == 0
    # CG modes: sector of ADDR, all rows, none
    for mode, exp in [(2, 0x00F0), (3, 0xFFFF), (0, 0x0000), (1, onehot(5))]:
        await env.wr(MAN_CTL, 0x19 | mode << 5)
        assert int(c.CGS.value) == exp, f"CG mode {mode}: {int(c.CGS.value):#06x}"
    # sense: RDEN on (IOGND off), RAW shows DOUT
    await env.wr(MAN_CTL, 0x3A)
    await Timer(20, unit="us")               # VDAC settles to 2.5 V
    assert int(c.RDEN.value) == 1 and int(c.IOGND.value) == 0
    assert await env.rd(RAW) == 0xFF
    # PRG = ~DATA, blocked while RDEN or IOGND are on
    await env.wr(DATA, 0xF0)
    await ClockCycles(dut.clk, 3)
    assert int(c.PRG.value) == 0 and int(c.RDEN.value) == 1
    await env.wr(MAN_CTL, 0x38)
    await ClockCycles(dut.clk, 3)
    assert int(c.PRG.value) == 0x0F and int(c.RDEN.value) == 0
    await env.wr(DATA, 0xFF)
    await ClockCycles(dut.clk, 3)
    assert int(c.PRG.value) == 0
    # another cell: WL / CS follow ADDR
    await env.wr(ADDR, 0xAC)
    assert int(c.WL.value) == onehot(10) and int(c.CS.value) == onehot(12)
    # source selects: off, and USEL = VAPWR (with break-before-make)
    await env.wr(MAN_SRC, 0x42)
    await ClockCycles(dut.clk, 5)
    assert int(c.SSEL.value) == 0 and int(c.USEL.value) == 0b0001
    await env.wr(MAN_SRC, 0x54)
    await ClockCycles(dut.clk, 5)
    assert int(c.SSEL.value) == 0b0001 and int(c.USEL.value) == 0b0010
    # PEN is refused while WL is on, allowed with WL off
    await env.wr(MAN_CTL, 0x0D)
    await ClockCycles(dut.clk, 3)
    assert int(c.PEN.value) == 0 and int(c.PDIS.value) == 1
    await env.wr(MAN_CTL, 0x05)
    await ClockCycles(dut.clk, 3)
    assert int(c.PEN.value) == 1 and int(c.PDIS.value) == 0
    assert (await env.status()) & ST_PEN
    await ClockCycles(dut.clk, 100)
    assert int(c.pclk_edges.value) > 0
    await env.cmd(C_ABORT)
    await ClockCycles(dut.clk, 10)
    assert not env.busy()
    assert int(c.WL.value) == 0 and int(c.PEN.value) == 0 and int(c.CGS.value) == 0
    assert int(c.SSEL.value) == 1 and int(c.USEL.value) == 1

    # MANUAL: one TPULSE-timed pulse after a settle
    await env.wr(ADDR, 0xA4, 0xFE)
    await env.wr(MAN_CTL, 0x38, 0x44)
    for tp, clocks in [(0x09, 10), (0x41, 32), (0x80, 256)]:
        await env.wr(TPULSE, tp)
        await env.cmd(C_MANUAL)
        await RisingEdge(c.prg_any)
        t0 = get_sim_time("ns")
        assert int(c.PRG.value) == 0x01
        await FallingEdge(c.prg_any)
        width = round((get_sim_time("ns") - t0) / env.period_ns)
        assert width == clocks, f"TPULSE={tp:#04x}: {width} clocks"
        await env.wait_idle()
    env.check_rules()


@cocotb.test()
async def test_dac(dut):
    """Pulse-density DAC: density of DACD equals code/256; VDAC follows in both banks."""
    env = await setup(dut)
    for code in [0x00, 0x01, 0x40, 0x9A, 0xC3, 0xFF]:
        await env.wr(VREAD, code)
        await Timer(20, unit="us")
        ones = 0
        for _ in range(1024):
            await RisingEdge(dut.clk)
            ones += int(env.core.DACD.value)
        assert ones == 4 * code, f"code {code:#04x}: {ones} ones in 1024 clocks"
        exp = 5000.0 * code / 256
        for core in env.cores:
            v = float(core.vdac.value)
            assert abs(v - exp) < 60, f"code {code:#04x}: VDAC {v:.0f} mV, expected {exp:.0f}"
    env.check_rules()


# =============================================================================
# 10 MHz clock
# =============================================================================
@cocotb.test()
async def test_10mhz(dut):
    """Everything at 10 MHz: registers at 400 kHz and 1 MHz, program/read, MEM burst."""
    env = await setup(dut, 100, 400_000)
    assert await env.rd(ID) == 0xF1
    await env.wr(ADDR, 0x55, 0x66)
    assert await env.rd(ADDR, 2) == [0x55, 0x66]
    # times are in clocks: keep the analog times similar to 50 MHz
    # (pulse 10 clocks = 1 us, settle 1..2 x 256 clocks, sense 5 x 16 clocks)
    await env.wr(TPULSE, 0x09, 0x14)
    await env.program(0x9E, 0x3C)
    await env.program(0xA1, 0xC3)
    assert await env.read_byte(0x9E) == 0x3C
    env.i2c.set_freq(1_000_000)
    assert await env.rd(ID) == 0xF1
    assert await env.mem_read(0x9D, 5) == [0xFF, 0x3C, 0xFF, 0xFF, 0xC3]
    assert await env.rd(ADDR) == 0xA2
    env.check_rules()
