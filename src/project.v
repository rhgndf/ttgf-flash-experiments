/*
 * Copyright (c) 2026 rhgndf
 * SPDX-License-Identifier: Apache-2.0
 *
 * tt_um_rhgndf_fgflash -- GF180 floating-gate flash with I2C controller.
 *
 * Pins:
 *   ui[0]   WP     1 = block program / erase
 *   uo[7:0] DBG    debug bus, selected by register DBG (0x17)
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

  wire        scl_oe, sda_oe, busy;
  wire [15:0] wl, cgs, cs;
  wire [7:0]  prg, dout;
  wire        iognd, rden, dacd, pen, pclk, pdis, vcmp;
  wire [3:0]  iref, ssel, usel;
  wire [1:0]  clmp;
  wire [8:0]  atest;

  fgflash_ctrl ctrl (
      .clk   (clk),
      .rst_n (rst_n),
      .scl_i (uio_in[2]),
      .sda_i (uio_in[3]),
      .scl_oe(scl_oe),
      .sda_oe(sda_oe),
      .wp    (ui_in[0]),
      .busy  (busy),
      .dbg   (uo_out),
      .wl    (wl),
      .cgs   (cgs),
      .cs    (cs),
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
      .pdis  (pdis),
      .atest (atest),
      .dout  (dout),
      .vcmp  (vcmp)
  );

  // instance name u_core is fixed by the hardening flow (flow/README.md)
  fgflash_core u_core (
`ifdef USE_POWER_PINS
      .VDPWR(VDPWR),
      .VAPWR(VAPWR),
      .VGND (VGND),
`endif
      .WL   (wl),
      .CGS  (cgs),
      .CS   (cs),
      .PRG  (prg),
      .IOGND(iognd),
      .RDEN (rden),
      .IREF (iref),
      .CLMP (clmp),
      .SSEL (ssel),
      .USEL (usel),
      .DACD (dacd),
      .PEN  (pen),
      .PCLK (pclk),
      .PDIS (pdis),
      .ATEST(atest),
      .DOUT (dout),
      .VCMP (vcmp),
      .UA0  (ua[0]),
      .UA1  (ua[1])
  );

  // uio[0] = INT/BUSY (push-pull), uio[2] = SCL, uio[3] = SDA (open drain:
  // output value 0, driven only through the output enable)
  assign uio_out = {7'b0000000, busy};
  assign uio_oe  = {4'b0000, sda_oe, scl_oe, 2'b01};

  wire _unused = &{ena, ui_in[7:1], uio_in[7:4], uio_in[1:0], 1'b0};

endmodule
