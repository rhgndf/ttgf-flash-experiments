/*
 * Copyright (c) 2026 rhgndf
 * SPDX-License-Identifier: Apache-2.0
 *
 * fgflash_bank -- per-macro decode and idle gating, one instance next to each
 * fgflash_core.  The controller sends one encoded bus to both banks (row and
 * column index, CG mode, the 1-of-4 source selects, ...); this module expands
 * it into the macro's 94 one-hot pins, so only the encoded bus crosses the
 * tile.  A bank that is not selected (sel = 0) gets the idle drive: CG
 * sources at GND, IO lines grounded, WL, CS, CGS, PRG, RDEN, PEN, PCLK and
 * ATEST off, pump discharged.
 */
`default_nettype none

module fgflash_bank (
    input  wire        sel,
    // encoded drive from fgflash_ctrl
    input  wire [3:0]  row,      // ADDR[7:4]
    input  wire [3:0]  col,      // ADDR[3:0]
    input  wire        wl_on,
    input  wire        cs_on,
    input  wire        c_row,    // CG select: row of ROW
    input  wire        c_sec,    //            sector of ROW (rows 4s..4s+3)
    input  wire        c_all,    //            all rows
    input  wire [7:0]  prg,
    input  wire        iognd,
    input  wire        rden,
    input  wire [3:0]  ssel,
    input  wire [3:0]  usel,
    input  wire        pen,
    input  wire        pclk,
    input  wire        at_on,
    input  wire [3:0]  at_sel,   // 0 off, 1..8 IO0..7, 9 VDAC
    // fgflash_core pins
    output wire [15:0] WL,
    output wire [15:0] CGS,
    output wire [15:0] CS,
    output wire [7:0]  PRG,
    output wire        IOGND,
    output wire        RDEN,
    output wire [3:0]  SSEL,
    output wire [3:0]  USEL,
    output wire        PEN,
    output wire        PCLK,
    output wire        PDIS,
    output wire [8:0]  ATEST
);

  localparam [3:0] SRC_GND = 4'b0001;

  wire [15:0] rdec = 16'd1 << row;
  wire [3:0]  sdec = 4'd1 << row[3:2];

  assign WL = {16{sel & wl_on}} & rdec;
  assign CS = {16{sel & cs_on}} & (16'd1 << col);

  genvar gi;
  generate
    for (gi = 0; gi < 16; gi = gi + 1) begin : g_cg
      assign CGS[gi] = sel & ((c_row & rdec[gi]) | (c_sec & sdec[gi/4]) | c_all);
    end
  endgenerate

  assign PRG   = {8{sel}} & prg;
  assign IOGND = ~sel | iognd;
  assign RDEN  = sel & rden;
  assign SSEL  = sel ? ssel : SRC_GND;
  assign USEL  = sel ? usel : SRC_GND;
  assign PEN   = sel & pen;
  assign PCLK  = sel & pclk;
  assign PDIS  = ~(sel & pen);

  wire [15:0] adec = 16'd1 << at_sel;
  assign ATEST = {9{sel & at_on}} & adec[9:1];

  wire _unused = &{adec[15:10], adec[0], 1'b0};

endmodule
