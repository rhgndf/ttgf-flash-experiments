/*
 * Copyright (c) 2026 rhgndf
 * SPDX-License-Identifier: Apache-2.0
 *
 * fgflash_drv -- drives the fgflash_core pins from the sequencer state (auto
 * mode) or the MAN_* registers (manual states).
 *   - WL / CS / CGS decode (one shared row decoder)
 *   - SSEL / USEL: registered one-hot with hardware break-before-make
 *     (>= 2 all-zero clocks between two different selections); non one-hot
 *     manual selections are replaced by "all off"
 *   - first-order sigma-delta DAC (DACD), VDAC = 5 V * code / 256
 *   - pump clock PCLK = clk / (2 * (PUMP[3:0] + 1)), gated low when the pump
 *     is off or, with PUMP[4] (regulate), while VCMP = 1
 *   - VCMP 2-FF synchronizer, ATEST decode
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
    input  wire        standby,
    input  wire        op_prog,
    input  wire        op_erase,
    input  wire        op_rdt,
    input  wire        e_sec,     // erase region = sector
    input  wire        e_chip,    // erase region = chip
    input  wire [7:0]  addr,
    input  wire [7:0]  scan,
    input  wire [7:0]  fail,
    input  wire        o_rden,
    input  wire        o_prg,
    input  wire        o_pen,
    output wire        bbm_idle,
    output reg         vcmp_q,
    output wire        wl_on,
    // configuration
    input  wire [7:0]  vread,
    input  wire [7:0]  vpv,
    input  wire [7:0]  vev,
    input  wire [7:0]  verase,
    input  wire [4:0]  pump,
    input  wire [4:0]  mode,
    input  wire [4:0]  atest_r,
    input  wire [4:0]  man_wl,
    input  wire [15:0] man_cgs,
    input  wire [4:0]  man_cs,
    input  wire [7:0]  man_prg,
    input  wire [7:0]  man_src,
    input  wire [4:0]  man_ctl,
    input  wire [7:0]  man_dac,
    // fgflash_core
    output wire [15:0] wl,
    output wire [15:0] cgs,
    output wire [15:0] cs,
    output wire [7:0]  prg,
    output wire        iognd,
    output wire        rden,
    output reg  [3:0]  ssel,
    output reg  [3:0]  usel,
    output reg         dacd,
    output wire        pen,
    output reg         pclk,
    output wire        pdis,
    output wire [8:0]  atest,
    input  wire        vcmp
);

  // ---------------------------------------------------------------- row / column / CG
  wire [7:0]  a_sel = (op_erase & g_r) ? scan : addr;   // erase verify scans the region
  wire        a_on  = g_r | g_p;
  wire [3:0]  row_f = g_m ? man_wl[3:0] : a_sel[7:4];
  wire [3:0]  col_f = g_m ? man_cs[3:0] : a_sel[3:0];
  assign      wl_on = g_m ? man_wl[4] : a_on;
  wire        cs_on = g_m ? man_cs[4] : a_on;
  wire [15:0] rdec  = 16'd1 << row_f;
  wire [15:0] cdec  = 16'd1 << col_f;
  wire [3:0]  sdec  = 4'd1 << a_sel[7:6];
  wire        cg_on = g_r | g_p | g_e | standby;
  wire        r_sec = g_e & e_sec;
  wire        r_all = g_e & e_chip;

  assign wl = {16{wl_on}} & rdec;
  assign cs = {16{cs_on}} & cdec;

  genvar gi;
  generate
    for (gi = 0; gi < 16; gi = gi + 1) begin : g_cg
      assign cgs[gi] = g_m ? man_cgs[gi] : (cg_on & (rdec[gi] | r_all | (r_sec & sdec[gi/4])));
    end
  endgenerate

  assign prg   = {8{o_prg}} & (g_m ? man_prg : fail);
  assign rden  = o_rden;
  assign iognd = g_m ? man_ctl[0] : ~a_on;
  assign pen   = o_pen;
  assign pdis  = ~o_pen | (g_m & man_ctl[3]);

  // ---------------------------------------------------------------- SSEL / USEL
  localparam [3:0] SRC_GND = 4'b0001, SRC_VAP = 4'b0010, SRC_VDAC = 4'b0100, SRC_UA0 = 4'b1000;
  wire [3:0] m_ssel = man_src[3:0];
  wire [3:0] m_usel = man_src[7:4];

  reg [3:0] ssel_req, usel_req;
  always @(*) begin
    if (g_m) begin
      ssel_req = ((m_ssel & (m_ssel - 4'd1)) == 4'd0) ? m_ssel : 4'd0;
      usel_req = ((m_usel & (m_usel - 4'd1)) == 4'd0) ? m_usel : 4'd0;
    end else begin
      usel_req = (g_e & mode[2]) ? SRC_VAP : SRC_GND;
      if (g_r | standby)
        ssel_req = (op_rdt & mode[3]) ? SRC_UA0 : SRC_VDAC;
      else if (g_p)
        ssel_req = mode[1] ? SRC_VDAC : SRC_VAP;
      else
        ssel_req = SRC_GND;
    end
  end

  wire s_chg = (ssel != ssel_req);
  wire u_chg = (usel != usel_req);
  reg  bz;    // one all-zero clock seen
  assign bbm_idle = ~s_chg & ~u_chg;

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      ssel <= 4'b0000;   // all off; idle (GND) follows after the break
      usel <= 4'b0000;
      bz   <= 1'b0;
    end else if (bbm_idle) begin
      bz <= 1'b0;
    end else if ((s_chg & (|ssel)) | (u_chg & (|usel))) begin
      if (s_chg) ssel <= 4'd0;
      if (u_chg) usel <= 4'd0;
      bz <= 1'b0;
    end else if (!bz) begin
      bz <= 1'b1;
    end else begin
      ssel <= ssel_req;
      usel <= usel_req;
      bz   <= 1'b0;
    end
  end

  // ---------------------------------------------------------------- sigma-delta DAC
  wire [7:0] dac_code = g_m              ? man_dac :
                        g_e              ? verase  :
                        g_p              ? scan    :
                        (g_r & op_prog)  ? vpv     :
                        (g_r & op_erase) ? vev     : vread;
  reg [7:0] acc;
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      acc  <= 8'd0;
      dacd <= 1'b0;
    end else begin
      {dacd, acc} <= {1'b0, acc} + {1'b0, dac_code};
    end
  end

  // ---------------------------------------------------------------- pump clock, VCMP
  reg [3:0] pdiv;
  reg       vcmp_m;
  wire pclk_en = o_pen & (~g_m | man_ctl[4]) & ~(pump[4] & vcmp_q);
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      pdiv   <= 4'd0;
      pclk   <= 1'b0;
      vcmp_m <= 1'b0;
      vcmp_q <= 1'b0;
    end else begin
      vcmp_m <= vcmp;
      vcmp_q <= vcmp_m;
      if (pdiv == 4'd0) begin
        pdiv <= pump[3:0];
        pclk <= pclk_en & ~pclk;
      end else begin
        pdiv <= pdiv - 4'd1;
      end
    end
  end

  // ---------------------------------------------------------------- analog test bus
  // [3:0] 0 off, 1..8 IO0..7, 9 VDAC; [4] keep connected during automatic ops
  wire at_en = atest_r[4] | idle | g_m;
  wire [15:0] adec = 16'd1 << atest_r[3:0];
  assign atest = {9{at_en}} & adec[9:1];

  wire _unused = &{mode[4], mode[0], man_ctl[2:1], adec[15:10], adec[0], 1'b0};

endmodule
