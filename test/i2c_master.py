# SPDX-FileCopyrightText: © 2026 rhgndf
# SPDX-License-Identifier: Apache-2.0
"""Bit-banged open-drain I2C master for the cocotb testbench.

The testbench (tb.v) wires SCL/SDA as wired-AND busses: the master drives
`scl_m` / `sda_m` (1 = release, 0 = pull low) and reads back `scl_bus` /
`sda_bus`.  SCL clock stretching by the slave is honoured and counted.
"""

from cocotb.triggers import RisingEdge, Timer
from cocotb.utils import get_sim_time


class I2CError(Exception):
    pass


class I2CMaster:
    def __init__(self, dut, freq_hz=400_000, addr=0x20):
        self.dut = dut
        self.addr = addr
        self.stretch_count = 0
        self.stretch_ns = 0.0
        self.set_freq(freq_hz)

    def set_freq(self, freq_hz):
        self.freq = freq_hz
        self.t = 1e9 / freq_hz / 2.0  # half period in ns

    async def _wait(self, ns):
        await Timer(int(round(ns * 1000)), unit="ps")

    async def _release_scl(self):
        self.dut.scl_m.value = 1
        await Timer(1, unit="ns")
        if int(self.dut.scl_bus.value) == 0:
            t0 = get_sim_time("ns")
            await RisingEdge(self.dut.scl_bus)
            self.stretch_count += 1
            self.stretch_ns += get_sim_time("ns") - t0

    async def _clock(self, sda_out):
        """One SCL period starting with SCL low.  Returns SDA sampled mid-high."""
        await self._wait(self.t / 4)
        self.dut.sda_m.value = sda_out
        await self._wait(self.t * 3 / 4)
        await self._release_scl()
        await self._wait(self.t / 2)
        b = int(self.dut.sda_bus.value)
        await self._wait(self.t / 2)
        self.dut.scl_m.value = 0
        return b

    async def start(self):
        """START from an idle bus."""
        if int(self.dut.scl_bus.value) == 0 or int(self.dut.sda_bus.value) == 0:
            raise I2CError("bus not idle at START")
        self.dut.sda_m.value = 0
        await self._wait(self.t)
        self.dut.scl_m.value = 0

    async def restart(self):
        """Repeated START (SCL low at entry)."""
        await self._wait(self.t / 4)
        self.dut.sda_m.value = 1
        await self._wait(self.t * 3 / 4)
        await self._release_scl()
        await self._wait(self.t / 2)
        self.dut.sda_m.value = 0
        await self._wait(self.t / 2)
        self.dut.scl_m.value = 0

    async def stop(self):
        await self._wait(self.t / 4)
        self.dut.sda_m.value = 0
        await self._wait(self.t * 3 / 4)
        await self._release_scl()
        await self._wait(self.t / 2)
        self.dut.sda_m.value = 1
        await self._wait(self.t)

    async def write_byte(self, b):
        for i in range(7, -1, -1):
            await self._clock((b >> i) & 1)
        return (await self._clock(1)) == 0  # True = ACK

    async def read_byte(self, ack):
        v = 0
        for _ in range(8):
            v = (v << 1) | (await self._clock(1))
        await self._clock(0 if ack else 1)
        return v

    # ------------------------------------------------------------ register access
    async def write_regs(self, ptr, data):
        await self.start()
        if not await self.write_byte(self.addr << 1):
            await self.stop()
            raise I2CError("address NACK")
        if not await self.write_byte(ptr):
            await self.stop()
            raise I2CError("pointer NACK")
        for d in data:
            if not await self.write_byte(d):
                await self.stop()
                raise I2CError("data NACK")
        await self.stop()

    async def read_regs(self, ptr, n):
        await self.start()
        if not await self.write_byte(self.addr << 1):
            await self.stop()
            raise I2CError("address NACK")
        if not await self.write_byte(ptr):
            await self.stop()
            raise I2CError("pointer NACK")
        await self.restart()
        if not await self.write_byte((self.addr << 1) | 1):
            await self.stop()
            raise I2CError("read address NACK")
        out = []
        for i in range(n):
            out.append(await self.read_byte(ack=(i != n - 1)))
        await self.stop()
        return out

    async def probe(self, addr7):
        """Address-only transaction; returns True if ACKed."""
        await self.start()
        ack = await self.write_byte(addr7 << 1)
        await self.stop()
        return ack
