/*
 * Copyright (c) 2026 rhgndf
 * SPDX-License-Identifier: Apache-2.0
 *
 * fgflash_drv -- macro drive from the sequencer state (automatic operations)
 * or the MAN_* registers (manual states).
 *   - WL / CS on and the CG mode (row / sector / all); fgflash_bank decodes
 *     them with ADDR next to each macro
 *   - SSEL / USEL: registered one-hot with hardware break-before-make
 *     (>= 2 all-zero clocks between two different selections)
 *   - pulse-density DAC (DACD), VDAC = 5 V * code / 256: binary rate
 *     multiplier on the free-running prescaler
 *   - pump clock PCLK = clk / 2^(div+1), gated low while PEN = 0 or VCMP = 1
 *   - VCMP 2-FF synchronizer, ATEST enable
 */
`default_nettype none

module fgflash_drv (
    input  wire        clk,
    input  wire        rst_n,
    // sequencer
    input  wire        idle,
    input  wire        g_r,
    input  wire        g_p,
    input  wire        g_e,
    input  wire        g_m,
    input  wire        op_read,
    input  wire        e_sec,     // erase region = sector
    input  wire        e_chip,    // erase region = chip
    input  wire [7:0]  data,
    input  wire        o_prg,
    input  wire        o_pen,
    input  wire [7:0]  tl,        // free-running prescaler
    output wire        bbm_idle,
    output reg         vcmp_q,
    output wire        wl_on,
    // configuration
    input  wire [7:0]  vread,
    input  wire [7:0]  vvfy,
    input  wire [7:0]  vprog,
    input  wire [7:0]  verase,
    input  wire [1:0]  pdiv,      // MISC[5:4]: PCLK = clk / 2^(pdiv+1)
    input  wire [6:0]  man_ctl,   // [0] IOGND [3] WL on [4] CS on [6:5] CGS mode
    input  wire [6:0]  man_src,   // [1:0] SSEL [2] SSEL on, [5:4] USEL [6] USEL on
    // macro drive (decoded with ADDR per bank by fgflash_bank)
    output wire        cs_on,
    output wire        c_row,     // CG select: the row of ADDR
    output wire        c_sec,     //            the sector of ADDR
    output wire        c_all,     //            all rows
    output wire [7:0]  prg,
    output wire        iognd,
    output reg  [3:0]  ssel,
    output reg  [3:0]  usel,
    output reg         dacd,
    output reg         pclk,
    output wire        at_on,     // ATEST switch (MISC[3:0]) may be on
    input  wire        vcmp
);

  // ---------------------------------------------------------------- row / column / CG
  wire a_on = g_r | g_p;
  assign wl_on = g_m ? man_ctl[3] : a_on;
  assign cs_on = g_m ? man_ctl[4] : a_on;
  assign c_row = g_m ? (man_ctl[6:5] == 2'd1) : (g_r | g_p | g_e);
  assign c_sec = g_m ? (man_ctl[6:5] == 2'd2) : (g_e & e_sec);
  assign c_all = g_m ? (man_ctl[6:5] == 2'd3) : (g_e & e_chip);

  assign prg   = {8{o_prg}} & ~data;  // 0 bits of DATA are programmed
  assign iognd = g_m ? man_ctl[0] : ~a_on;

  // ---------------------------------------------------------------- SSEL / USEL
  localparam [3:0] SRC_GND = 4'b0001, SRC_VAP = 4'b0010, SRC_VDAC = 4'b0100;

  reg [3:0] ssel_req, usel_req;
  always @(*) begin
    if (g_m) begin
      ssel_req = {4{man_src[2]}} & (4'd1 << man_src[1:0]);
      usel_req = {4{man_src[6]}} & (4'd1 << man_src[5:4]);
    end else begin
      // read / program: selected CG = VDAC; erase: unselected CG = VAPWR (inhibit)
      ssel_req = (g_r | g_p) ? SRC_VDAC : SRC_GND;
      usel_req = g_e ? SRC_VAP : SRC_GND;
    end
  end

  // break-before-make: on any change both busses go to 0000 for 2 clocks
  reg [1:0] bc;
  assign bbm_idle = ({ssel, usel} == {ssel_req, usel_req});

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      ssel <= 4'b0000;   // all off; idle (GND) follows after the break
      usel <= 4'b0000;
      bc   <= 2'd0;
    end else if (bbm_idle) begin
      bc <= 2'd0;
    end else if (bc[1]) begin
      ssel <= ssel_req;
      usel <= usel_req;
      bc   <= 2'd0;
    end else begin
      ssel <= 4'd0;
      usel <= 4'd0;
      bc   <= bc + 2'd1;
    end
  end

  // ---------------------------------------------------------------- pulse-density DAC
  // Binary rate multiplier: in the clock where the lowest set bit of the
  // counter is bit j, DACD = code[7-j].  Code bit k is therefore output
  // 2^k times per 256 clocks, evenly spaced: density = code / 256.
  wire [7:0] dac_code = g_e              ? verase :
                        g_p              ? vprog  :
                        (g_r & ~op_read) ? vvfy   : vread;
  wire [7:0] low;     // low[j] = tl[j-1:0] == 0
  assign low[0] = 1'b1;
  genvar gj;
  generate
    for (gj = 1; gj < 8; gj = gj + 1) begin : g_low
      assign low[gj] = ~|tl[gj-1:0];
    end
  endgenerate
  wire [7:0] code_r = {dac_code[0], dac_code[1], dac_code[2], dac_code[3],
                       dac_code[4], dac_code[5], dac_code[6], dac_code[7]};
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) dacd <= 1'b0;
    else        dacd <= |(tl & low & code_r);
  end

  // ---------------------------------------------------------------- pump clock, VCMP
  reg       vcmp_m;
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      pclk   <= 1'b0;
      vcmp_m <= 1'b0;
      vcmp_q <= 1'b0;
    end else begin
      vcmp_m <= vcmp;
      vcmp_q <= vcmp_m;
      pclk   <= o_pen & ~vcmp_q & tl[{1'b0, pdiv}];
    end
  end

  // ---------------------------------------------------------------- analog test bus
  // the MISC[3:0] switch (fgflash_bank) connects while idle or in manual mode
  assign at_on = idle | g_m;

  wire _unused = &{man_ctl[2:1], man_src[3], 1'b0};

endmodule
