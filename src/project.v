/*
 * Copyright (c) 2026 rhgndf
 * SPDX-License-Identifier: Apache-2.0
 *
 * tt_um_rhgndf_fgflash -- GF180 floating-gate flash (two 256-byte banks)
 * with I2C controller.
 *
 * Pins:
 *   uo[7:0] status {busy, err, VCMP, PEN, RDEN, any PRG, WL on, DACD}
 *   uio[0]  INT    push-pull, high while busy
 *   uio[2]  SCL    I2C clock (open drain, stretched while MEM data not ready)
 *   uio[3]  SDA    I2C data (open drain)
 *   ua[0]   external control-gate voltage (SSEL/USEL source 3)
 *   ua[1]   analog test bus (ATEST)
 */
`default_nettype none
/* verilator lint_off DECLFILENAME */

module tt_um_rhgndf_fgflash (
`ifdef USE_POWER_PINS
    inout  wire       VGND,
    inout  wire       VDPWR,    // 3.3 V
    inout  wire       VAPWR,    // 5.0 V
`endif
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    inout  wire [7:0] ua,       // only ua[0], ua[1] used
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);

  wire        scl_oe, sda_oe, busy, bank;
  wire [7:0]  addr, prg, dout;
  wire        wl_on, cs_on, c_row, c_sec, c_all;
  wire        iognd, rden, dacd, pen, pclk, at_on, vcmp;
  wire [3:0]  iref, ssel, usel, at_sel;
  wire [1:0]  clmp;

  fgflash_ctrl ctrl (
      .clk   (clk),
      .rst_n (rst_n),
      .scl_i (uio_in[2]),
      .sda_i (uio_in[3]),
      .scl_oe(scl_oe),
      .sda_oe(sda_oe),
      .busy  (busy),
      .dbg   (uo_out),
      .bank  (bank),
      .addr  (addr),
      .wl_on (wl_on),
      .cs_on (cs_on),
      .c_row (c_row),
      .c_sec (c_sec),
      .c_all (c_all),
      .prg   (prg),
      .iognd (iognd),
      .rden  (rden),
      .iref  (iref),
      .clmp  (clmp),
      .ssel  (ssel),
      .usel  (usel),
      .dacd  (dacd),
      .pen   (pen),
      .pclk  (pclk),
      .at_on (at_on),
      .at_sel(at_sel),
      .dout  (dout),
      .vcmp  (vcmp)
  );

  // Two banks, each a macro plus its fgflash_bank decoder: the one selected
  // by BANK gets the controller's drive, the other one the idle drive. DACD,
  // IREF and CLMP go to both macros, so VDAC is settled in either. BANK
  // changes only while the controller is idle and drives these same idle
  // values (the test bus follows BANK). ua[0] and ua[1] are shared; their
  // switches are off in the idle bank.
  // Instance names u_core0 / u_core1 are fixed by the hardening flow.
  wire [15:0] wl0, cgs0, cs0;
  wire [7:0]  prg0, dout0;
  wire [3:0]  ssel0, usel0;
  wire [8:0]  atest0;
  wire        iognd0, rden0, pen0, pclk0, pdis0, vcmp0;

  fgflash_bank port0 (
      .sel   (~bank),
      .row   (addr[7:4]),
      .col   (addr[3:0]),
      .wl_on (wl_on),
      .cs_on (cs_on),
      .c_row (c_row),
      .c_sec (c_sec),
      .c_all (c_all),
      .prg   (prg),
      .iognd (iognd),
      .rden  (rden),
      .ssel  (ssel),
      .usel  (usel),
      .pen   (pen),
      .pclk  (pclk),
      .at_on (at_on),
      .at_sel(at_sel),
      .WL    (wl0),
      .CGS   (cgs0),
      .CS    (cs0),
      .PRG   (prg0),
      .IOGND (iognd0),
      .RDEN  (rden0),
      .SSEL  (ssel0),
      .USEL  (usel0),
      .PEN   (pen0),
      .PCLK  (pclk0),
      .PDIS  (pdis0),
      .ATEST (atest0)
  );

  fgflash_core u_core0 (
`ifdef USE_POWER_PINS
      .VDPWR(VDPWR),
      .VAPWR(VAPWR),
      .VGND (VGND),
`endif
      .WL   (wl0),
      .CGS  (cgs0),
      .CS   (cs0),
      .PRG  (prg0),
      .IOGND(iognd0),
      .RDEN (rden0),
      .IREF (iref),
      .CLMP (clmp),
      .SSEL (ssel0),
      .USEL (usel0),
      .DACD (dacd),
      .PEN  (pen0),
      .PCLK (pclk0),
      .PDIS (pdis0),
      .ATEST(atest0),
      .DOUT (dout0),
      .VCMP (vcmp0),
      .UA0  (ua[0]),
      .UA1  (ua[1])
  );

  wire [15:0] wl1, cgs1, cs1;
  wire [7:0]  prg1, dout1;
  wire [3:0]  ssel1, usel1;
  wire [8:0]  atest1;
  wire        iognd1, rden1, pen1, pclk1, pdis1, vcmp1;

  fgflash_bank port1 (
      .sel   (bank),
      .row   (addr[7:4]),
      .col   (addr[3:0]),
      .wl_on (wl_on),
      .cs_on (cs_on),
      .c_row (c_row),
      .c_sec (c_sec),
      .c_all (c_all),
      .prg   (prg),
      .iognd (iognd),
      .rden  (rden),
      .ssel  (ssel),
      .usel  (usel),
      .pen   (pen),
      .pclk  (pclk),
      .at_on (at_on),
      .at_sel(at_sel),
      .WL    (wl1),
      .CGS   (cgs1),
      .CS    (cs1),
      .PRG   (prg1),
      .IOGND (iognd1),
      .RDEN  (rden1),
      .SSEL  (ssel1),
      .USEL  (usel1),
      .PEN   (pen1),
      .PCLK  (pclk1),
      .PDIS  (pdis1),
      .ATEST (atest1)
  );

  fgflash_core u_core1 (
`ifdef USE_POWER_PINS
      .VDPWR(VDPWR),
      .VAPWR(VAPWR),
      .VGND (VGND),
`endif
      .WL   (wl1),
      .CGS  (cgs1),
      .CS   (cs1),
      .PRG  (prg1),
      .IOGND(iognd1),
      .RDEN (rden1),
      .IREF (iref),
      .CLMP (clmp),
      .SSEL (ssel1),
      .USEL (usel1),
      .DACD (dacd),
      .PEN  (pen1),
      .PCLK (pclk1),
      .PDIS (pdis1),
      .ATEST(atest1),
      .DOUT (dout1),
      .VCMP (vcmp1),
      .UA0  (ua[0]),
      .UA1  (ua[1])
  );

  assign dout = bank ? dout1 : dout0;
  assign vcmp = bank ? vcmp1 : vcmp0;

  // uio[0] = INT/BUSY (push-pull), uio[2] = SCL, uio[3] = SDA (open drain:
  // output value 0, driven only through the output enable)
  assign uio_out = {7'b0000000, busy};
  assign uio_oe  = {4'b0000, sda_oe, scl_oe, 2'b01};

  wire _unused = &{ena, ui_in, uio_in[7:4], uio_in[1:0], 1'b0};

endmodule
