# SPDX-FileCopyrightText: © 2026 rhgndf
# SPDX-License-Identifier: Apache-2.0
"""cocotb tests for tt_um_rhgndf_fgflash (fgflash controller + macro model)."""

import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, First, FallingEdge, RisingEdge, Timer
from cocotb.utils import get_sim_time

from i2c_master import I2CMaster

# register map
ID, STATUS, CMD, ADDR, DATA, MEM, PULSES, FAILBITS = range(8)
VREAD, VPV, VEV, VPROG, VERASE, ISPP, TPROG, TERASE, NPULSE = range(0x08, 0x11)
SENSE, TSENSE, TCG, PUMP, MODE, ATEST, DBG, REPEAT = range(0x11, 0x19)
MAN_WL, MAN_CGS0, MAN_CGS1, MAN_CS, MAN_PRG, MAN_SRC, MAN_CTL, MAN_DAC, RAW = range(0x20, 0x29)

# commands
C_READ, C_PROGRAM, C_ERASE_ROW, C_ERASE_SECTOR, C_ERASE_CHIP = 0x01, 0x02, 0x03, 0x04, 0x05
C_PROG_PULSE, C_ERASE_PULSE, C_READ_DISTURB = 0x06, 0x07, 0x08
C_MANUAL, C_MANUAL_HOLD, C_ABORT = 0x10, 0x11, 0x12

RESET_VALUES = {
    ID: 0xF1, STATUS: 0x00, CMD: 0x00, ADDR: 0x00, DATA: 0xFF, PULSES: 0x00, FAILBITS: 0x00,
    VREAD: 0x66, VPV: 0x80, VEV: 0x4D, VPROG: 0xFF, VERASE: 0x9A, ISPP: 0x00,
    TPROG: 0x31, TERASE: 0xC9, NPULSE: 0x08, SENSE: 0x37, TSENSE: 0x20, TCG: 0x40,
    PUMP: 0x13, MODE: 0x07, ATEST: 0x00, DBG: 0x00, REPEAT: 0x00,
    MAN_WL: 0x00, MAN_CGS0: 0x00, MAN_CGS1: 0x00, MAN_CS: 0x00, MAN_PRG: 0x00,
    MAN_SRC: 0x11, MAN_CTL: 0x09, MAN_DAC: 0x00,
}
# implemented bits of the read/write registers
RW_MASK = {
    ADDR: 0xFF, DATA: 0xFF,
    VREAD: 0xFF, VPV: 0xFF, VEV: 0xFF, VPROG: 0xFF, VERASE: 0xFF, ISPP: 0xFF,
    TPROG: 0xFF, TERASE: 0xFF, NPULSE: 0xFF, SENSE: 0x3F, TSENSE: 0xFF, TCG: 0xFF,
    PUMP: 0x1F, MODE: 0x1F, ATEST: 0x1F, DBG: 0x03, REPEAT: 0xFF,
    MAN_WL: 0x2F, MAN_CGS0: 0xFF, MAN_CGS1: 0xFF, MAN_CS: 0x8F, MAN_PRG: 0xFF,
    MAN_SRC: 0xFF, MAN_CTL: 0x1F, MAN_DAC: 0xFF,
}

FAST_TERASE = 0x93  # 20 x 256 clocks (~100 us at 50 MHz)


class Env:
    def __init__(self, dut, period_ns, i2c):
        self.dut = dut
        self.period_ns = period_ns
        self.i2c = i2c
        self.core = dut.user_project.u_core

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
        await self.wr(ADDR, addr, value)
        await self.cmd(C_PROGRAM)
        await self.wait_idle()
        st = await self.rd(STATUS)
        pulses = await self.rd(PULSES)
        fail = await self.rd(FAILBITS)
        if expect_ok:
            assert st & 0x02 == 0, f"PROGRAM {addr:#04x}={value:#04x} failed: status {st:#04x} failbits {fail:#04x}"
            assert fail == 0
        return pulses

    async def mem_read(self, addr, n):
        await self.wr(ADDR, addr)
        return await self.i2c.read_regs(MEM, n)

    def violations(self):
        return int(self.core.violations.value)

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
    core = dut.user_project.u_core
    core.check_en.value = 0
    core.reinit.value = 1          # fresh erased array for every test
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 10)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 5)
    env = Env(dut, period_ns, I2CMaster(dut, i2c_hz))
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
    assert await env.rd(ID) == 0xF1

    # reset values (MEM (0x05) is skipped: reading it senses memory)
    vals = await env.rd(0x00, 5)
    for i, v in enumerate(vals):
        assert v == RESET_VALUES[i], f"reg {i:#04x} = {v:#04x}"
    vals = await env.rd(0x06, 0x13)
    for i, v in enumerate(vals):
        a = 0x06 + i
        assert v == RESET_VALUES.get(a, 0), f"reg {a:#04x} = {v:#04x}"
    vals = await env.rd(0x20, 8)
    for i, v in enumerate(vals):
        a = 0x20 + i
        assert v == RESET_VALUES[a], f"reg {a:#04x} = {v:#04x}"

    # write / read back with auto-increment
    rnd = random.Random(1234)
    cfg = {a: rnd.randrange(256) for a in range(0x08, 0x19)}
    cfg[DBG] = 0  # keep uo_out quiet
    await env.wr(0x08, *[cfg[a] for a in range(0x08, 0x19)])
    man = {a: rnd.randrange(256) for a in range(0x20, 0x28)}
    await env.wr(0x20, *[man[a] for a in range(0x20, 0x28)])
    await env.wr(ADDR, 0x5A, 0xC3)
    exp = dict(cfg)
    exp.update(man)
    exp[ADDR], exp[DATA] = 0x5A, 0xC3
    got = await env.rd(0x08, 0x11)
    for i, v in enumerate(got):
        a = 0x08 + i
        assert v == exp[a] & RW_MASK[a], f"reg {a:#04x}: wrote {exp[a]:#04x} read {v:#04x}"
    got = await env.rd(0x20, 8)
    for i, v in enumerate(got):
        a = 0x20 + i
        assert v == exp[a] & RW_MASK[a], f"reg {a:#04x}: wrote {exp[a]:#04x} read {v:#04x}"
    assert await env.rd(ADDR, 2) == [0x5A, 0xC3]
    # unimplemented addresses read 0 and ignore writes
    await env.wr(0x19, 0xAA, 0x55)
    assert await env.rd(0x19, 2) == [0, 0]

    # wrong address is NACKed, bus still works afterwards
    assert not await i2c.probe(0x21)
    assert not await i2c.probe(0x10)
    assert await i2c.probe(0x20)
    assert await env.rd(ID) == 0xF1
    env.check_rules()


@cocotb.test()
async def test_registers_400k(dut):
    """Register reset values, write/read-back, NACK, at 400 kHz / 50 MHz."""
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
    await env.wr(VREAD, 0x12, 0x34)
    assert await env.rd(VREAD, 2) == [0x12, 0x34]


# =============================================================================
# Memory operations
# =============================================================================
@cocotb.test()
async def test_read_erased(dut):
    """READ and MEM reads of fresh (erased) memory return 0xFF."""
    env = await setup(dut)
    assert await env.read_byte(0x37) == 0xFF
    assert (await env.status()) & 0x03 == 0
    assert await env.rd(CMD) == C_READ
    assert await env.mem_read(0x40, 4) == [0xFF] * 4
    assert await env.rd(ADDR) == 0x44
    # the first MEM byte had to wait for the sense: SCL was stretched
    assert env.i2c.stretch_count >= 1
    env.check_rules()


@cocotb.test()
async def test_program_read(dut):
    """PROGRAM (ISPP + verify) then READ back; MEM write path."""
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
    assert (await env.status()) & 0x02 == 0
    assert await env.read_byte(0x30) == 0x3C
    env.check_rules()


@cocotb.test()
async def test_ispp(dut):
    """ISPP: CG code steps by ISPP per pulse; a hard-to-program setting fails with err."""
    env = await setup(dut)
    # weak programming (CG ~2.8 V) that can never reach VPV: must fail after NPULSE
    await env.wr(VPROG, 0x90)
    await env.wr(NPULSE, 0x83)
    await env.wr(ADDR, 0x51, 0x00)
    await env.cmd(C_PROGRAM)
    await env.wait_idle()
    st = await env.status()
    assert st & 0x02, "expected verify failure"
    assert await env.rd(PULSES) == 3
    assert await env.rd(FAILBITS) == 0xFF
    # now with a large ISPP step it reaches VPV
    await env.wr(ISPP, 0x20)
    await env.wr(NPULSE, 0x88)
    await env.cmd(C_PROGRAM)
    await env.wait_idle()
    st = await env.status()
    assert st & 0x02 == 0, f"status {st:#04x} fail {await env.rd(FAILBITS):#04x}"
    assert await env.read_byte(0x51) == 0x00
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
    assert (await env.status()) & 0x02 == 0
    env.i2c.stretch_count = 0
    got = await env.mem_read(0x0C, 8)
    assert got == [0xFF, 0xFF] + pattern + [0xFF, 0xFF], [hex(x) for x in got]
    assert await env.rd(ADDR) == 0x14
    dut._log.info(f"MEM burst of 8 bytes: {env.i2c.stretch_count} stretches")
    # first byte (no prefetch yet) and the row change 0x0F->0x10 (CG settle) may stretch
    assert env.i2c.stretch_count <= 2
    # a long same-row burst at 1 MHz does not stretch after the first byte
    env.i2c.stretch_count = 0
    got = await env.mem_read(0x80, 16)
    assert got == [0xFF] * 16
    assert env.i2c.stretch_count <= 1
    env.check_rules()


@cocotb.test()
async def test_erase_row(dut):
    """ERASE_ROW restores 0xFF in its row and does not disturb other rows."""
    env = await setup(dut)
    await env.wr(TERASE, FAST_TERASE)
    for a, v in [(0x1F, 0x00), (0x20, 0x11), (0x25, 0x00), (0x2F, 0x5A), (0x30, 0x0F)]:
        await env.program(a, v)
    await env.wr(ADDR, 0x27)
    await env.cmd(C_ERASE_ROW)
    assert env.busy()
    await env.wait_idle()
    st = await env.status()
    assert st & 0x02 == 0, f"erase failed {st:#04x}"
    pulses = await env.rd(PULSES)
    assert 1 <= pulses <= 8
    assert await env.rd(FAILBITS) == 0
    assert await env.mem_read(0x20, 16) == [0xFF] * 16
    assert await env.read_byte(0x1F) == 0x00
    assert await env.read_byte(0x30) == 0x0F
    # erase of an already-erased row: pre-read passes, no pulse
    await env.wr(ADDR, 0x20)
    await env.cmd(C_ERASE_ROW)
    await env.wait_idle()
    assert await env.rd(PULSES) == 0
    env.check_rules()


@cocotb.test()
async def test_erase_sector(dut):
    """ERASE_SECTOR erases rows 4s..4s+3 only."""
    env = await setup(dut)
    await env.wr(TERASE, FAST_TERASE)
    for a in [0x3F, 0x40, 0x7F, 0x80]:
        await env.program(a, 0x00)
    await env.wr(ADDR, 0x66)
    await env.cmd(C_ERASE_SECTOR)
    await env.wait_idle()
    assert (await env.status()) & 0x02 == 0
    assert await env.read_byte(0x40) == 0xFF
    assert await env.read_byte(0x7F) == 0xFF
    assert await env.read_byte(0x3F) == 0x00
    assert await env.read_byte(0x80) == 0x00
    env.check_rules()


@cocotb.test()
async def test_erase_chip(dut):
    """ERASE_CHIP erases everything (checked with a full MEM burst read)."""
    env = await setup(dut)
    await env.wr(TERASE, FAST_TERASE)
    for a in [0x05, 0x45, 0x85, 0xC5, 0xFF]:
        await env.program(a, 0x00)
    await env.wr(ADDR, 0x00)
    await env.cmd(C_ERASE_CHIP)
    await env.wait_idle()
    st = await env.status()
    assert st & 0x02 == 0, f"erase failed {st:#04x}"
    assert await env.rd(PULSES) >= 1
    got = await env.mem_read(0x00, 256)
    assert got == [0xFF] * 256
    env.check_rules()


@cocotb.test()
async def test_pump_regulation(dut):
    """ERASE_PULSE: pump regulated at VEE = 3 x VDAC(VERASE), PCLK gated by VCMP."""
    env = await setup(dut)
    core = env.core
    await env.program(0x95, 0x00)
    await env.wr(TERASE, 0xA7)                # 40 x 256 clocks ~ 205 us
    await env.wr(ADDR, 0x95)
    await env.cmd(C_ERASE_PULSE)
    # wait until the pump reached the target (VCMP seen), then observe
    while int(dut.user_project.u_core.VCMP.value) == 0:
        await ClockCycles(dut.clk, 50)
    target = 3 * 5000.0 * 0x9A / 256
    vmin, vmax, gated = 1e9, 0, 0
    for _ in range(200):
        await ClockCycles(dut.clk, 20)
        v = float(core.vee.value)
        vmin, vmax = min(vmin, v), max(vmax, v)
        assert int(dut.user_project.u_core.PEN.value) == 1
        assert int(dut.user_project.u_core.WL.value) == 0
    dut._log.info(f"VEE regulated {vmin:.0f}..{vmax:.0f} mV (target {target:.0f})")
    assert target * 0.95 < vmin and vmax < target * 1.05
    await env.wait_idle()
    assert int(dut.user_project.u_core.PEN.value) == 0
    assert int(dut.user_project.u_core.PDIS.value) == 1
    assert await env.rd(PULSES) == 1
    assert await env.read_byte(0x95) == 0xFF
    env.check_rules()


@cocotb.test()
async def test_write_protect(dut):
    """WP=1 blocks program/erase and sets err."""
    env = await setup(dut)
    dut.ui_in.value = 1
    await ClockCycles(dut.clk, 2)
    assert (await env.status()) & 0x04
    await env.wr(ADDR, 0x50, 0x00)
    await env.cmd(C_PROGRAM)
    assert not env.busy()
    st = await env.status()
    assert st & 0x02 and not st & 0x01
    assert await env.read_byte(0x50) == 0xFF
    await env.cmd(C_ERASE_CHIP)
    assert (await env.status()) & 0x02
    await env.wr(ADDR, 0x50)
    await env.wr(MEM, 0x00)
    assert (await env.status()) & 0x02
    await env.wr(ADDR, 0x50)                 # writing ADDR clears err
    assert (await env.status()) & 0x02 == 0
    assert await env.read_byte(0x50) == 0xFF
    # manual mode cannot drive PRG/PEN either
    await env.wr(MAN_WL, 0x20)
    await env.wr(MAN_CS, 0x80, 0xFF)
    await env.wr(MAN_CTL, 0x04)
    await env.cmd(C_MANUAL_HOLD)
    await ClockCycles(dut.clk, 10)
    assert int(dut.user_project.u_core.PRG.value) == 0
    assert int(dut.user_project.u_core.PEN.value) == 0
    await env.cmd(C_ABORT)
    dut.ui_in.value = 0
    await ClockCycles(dut.clk, 2)
    await env.program(0x50, 0x00)
    assert await env.read_byte(0x50) == 0x00
    env.check_rules()


@cocotb.test()
async def test_busy_and_abort(dut):
    """Commands are rejected while busy; ABORT stops an erase and returns to idle."""
    env = await setup(dut)
    await env.wr(TERASE, 0xFF)               # 64 x 4096 clocks: long
    await env.wr(ADDR, 0x00)
    await env.cmd(C_ERASE_PULSE)
    await ClockCycles(dut.clk, 3000)
    assert env.busy()
    assert int(dut.user_project.u_core.PEN.value) == 1
    await env.cmd(C_READ)
    st = await env.status()
    assert st & 0x03 == 0x03                  # busy + err (rejected)
    await env.cmd(C_ABORT)
    await ClockCycles(dut.clk, 2)
    assert not env.busy()
    assert int(dut.user_project.u_core.PEN.value) == 0
    assert int(dut.user_project.u_core.PDIS.value) == 1
    assert await env.rd(CMD) == C_ABORT
    await ClockCycles(dut.clk, 10)
    assert int(dut.user_project.u_core.SSEL.value) == 0b0001
    assert int(dut.user_project.u_core.USEL.value) == 0b0001
    env.check_rules()


@cocotb.test()
async def test_read_disturb(dut):
    """READ_DISTURB performs REPEAT x 256 sense cycles."""
    env = await setup(dut)
    count = {"n": 0}

    async def count_rden():
        while True:
            await RisingEdge(dut.user_project.u_core.RDEN)
            count["n"] += 1

    await env.wr(TSENSE, 0x03)
    await env.wr(REPEAT, 0x02)
    await env.wr(ADDR, 0x77)
    cocotb.start_soon(count_rden())
    await env.cmd(C_READ_DISTURB)
    await env.wait_idle()
    assert count["n"] == 512, count["n"]
    assert await env.rd(DATA) == 0xFF
    assert await env.rd(FAILBITS) == 0
    env.check_rules()


# =============================================================================
# Manual modes, DAC
# =============================================================================
@cocotb.test()
async def test_manual(dut):
    """MANUAL_HOLD drives the macro pins from the MAN registers; MANUAL is TPROG-timed."""
    env = await setup(dut)
    up = dut.user_project
    # row 5, CG of rows 5 and 9 selected, column 3, SSEL=VDAC USEL=GND, DAC 0x80
    await env.wr(MAN_WL, 0x25, 0x20, 0x02, 0x83, 0x00, 0x14, 0x09, 0x80)
    assert int(up.u_core.WL.value) == 0                 # not applied before the command
    await env.cmd(C_MANUAL_HOLD)
    await ClockCycles(dut.clk, 10)
    assert env.busy()
    assert int(up.u_core.WL.value) == onehot(5)
    assert int(up.u_core.CGS.value) == onehot(5) | onehot(9)
    assert int(up.u_core.CS.value) == onehot(3)
    assert int(up.u_core.SSEL.value) == 0b0100
    assert int(up.u_core.USEL.value) == 0b0001
    assert int(up.u_core.IOGND.value) == 1 and int(up.u_core.RDEN.value) == 0
    assert int(up.u_core.PEN.value) == 0 and int(up.u_core.PDIS.value) == 1
    assert int(up.u_core.PRG.value) == 0
    # sense: RDEN on (IOGND off), RAW shows DOUT
    await env.wr(MAN_CTL, 0x0A)
    await Timer(20, unit="us")                   # VDAC settles to 2.5 V
    assert int(up.u_core.RDEN.value) == 1 and int(up.u_core.IOGND.value) == 0
    assert await env.rd(RAW) == 0xFF
    # PRG is blocked while RDEN or IOGND are on
    await env.wr(MAN_PRG, 0x0F)
    await ClockCycles(dut.clk, 3)
    assert int(up.u_core.PRG.value) == 0 and int(up.u_core.RDEN.value) == 0
    await env.wr(MAN_CTL, 0x08)
    await ClockCycles(dut.clk, 3)
    assert int(up.u_core.PRG.value) == 0x0F
    await env.wr(MAN_PRG, 0x00)
    # illegal (not one-hot) source select turns the switches off
    await env.wr(MAN_SRC, 0x16)
    await ClockCycles(dut.clk, 5)
    assert int(up.u_core.SSEL.value) == 0
    # PEN is refused while a WL is on, allowed with WL off
    await env.wr(MAN_CTL, 0x14)
    await ClockCycles(dut.clk, 3)
    assert int(up.u_core.PEN.value) == 0
    await env.wr(MAN_WL, 0x05)
    await ClockCycles(dut.clk, 3)
    assert int(up.u_core.PEN.value) == 1 and int(up.u_core.PDIS.value) == 0
    await ClockCycles(dut.clk, 100)
    assert int(env.core.pclk_edges.value) > 0
    await env.cmd(C_ABORT)
    await ClockCycles(dut.clk, 10)
    assert not env.busy()
    assert int(up.u_core.WL.value) == 0 and int(up.u_core.PEN.value) == 0 and int(up.u_core.CGS.value) == 0
    assert int(up.u_core.SSEL.value) == 1 and int(up.u_core.USEL.value) == 1

    # MANUAL: one TPROG-timed pulse after a TCG settle
    await env.wr(MAN_WL, 0x2A, 0x00, 0x04, 0x81, 0x01, 0x14, 0x00, 0xFF)
    for tprog, clocks in [(0x09, 10), (0x41, 32), (0x80, 256)]:
        await env.wr(TPROG, tprog)
        await env.cmd(C_MANUAL)
        await RisingEdge(up.u_core.prg_any)
        t0 = get_sim_time("ns")
        await FallingEdge(up.u_core.prg_any)
        width = round((get_sim_time("ns") - t0) / env.period_ns)
        assert width == clocks, f"TPROG={tprog:#04x}: {width} clocks"
        await env.wait_idle()
    env.check_rules()


@cocotb.test()
async def test_dac(dut):
    """Sigma-delta DAC: density of DACD equals code/256; VDAC follows."""
    env = await setup(dut)
    up = dut.user_project
    await env.cmd(C_MANUAL_HOLD)
    for code in [0x00, 0x01, 0x40, 0x9A, 0xC3, 0xFF]:
        await env.wr(MAN_DAC, code)
        await Timer(20, unit="us")
        ones = 0
        for _ in range(1024):
            await RisingEdge(dut.clk)
            ones += int(up.u_core.DACD.value)
        assert ones == 4 * code, f"code {code:#04x}: {ones} ones in 1024 clocks"
        v = float(env.core.vdac.value)
        exp = 5000.0 * code / 256
        assert abs(v - exp) < 60, f"code {code:#04x}: VDAC {v:.0f} mV, expected {exp:.0f}"
    await env.cmd(C_ABORT)
    env.check_rules()


# =============================================================================
# 10 MHz clock
# =============================================================================
@cocotb.test()
async def test_10mhz(dut):
    """Everything at 10 MHz: registers at 400 kHz and 1 MHz, program/read, MEM burst."""
    env = await setup(dut, 100, 400_000)
    assert await env.rd(ID) == 0xF1
    await env.wr(VREAD, 0x55, 0x66, 0x77)
    assert await env.rd(VREAD, 3) == [0x55, 0x66, 0x77]
    await env.wr(VREAD, 0x66, 0x80, 0x4D)
    # TCG / TPROG are in clocks: keep the analog times similar to 50 MHz
    await env.wr(TCG, 0x10)
    await env.wr(TSENSE, 0x08)
    await env.wr(TPROG, 0x0A)
    await env.program(0x9E, 0x3C)
    await env.program(0xA1, 0xC3)
    assert await env.read_byte(0x9E) == 0x3C
    env.i2c.set_freq(1_000_000)
    assert await env.rd(ID) == 0xF1
    assert await env.mem_read(0x9D, 5) == [0xFF, 0x3C, 0xFF, 0xFF, 0xC3]
    assert await env.rd(ADDR) == 0xA2
    env.check_rules()
