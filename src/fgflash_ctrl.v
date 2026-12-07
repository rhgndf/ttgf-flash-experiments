/*
 * Copyright (c) 2026 rhgndf
 * SPDX-License-Identifier: Apache-2.0
 *
 * fgflash_ctrl -- digital controller for the fgflash_core floating-gate flash
 * macro (16 rows x 128 columns = 256 bytes).  docs/registers.md is the
 * bit-exact register / command reference, docs/architecture.md describes the
 * macro and the bias table.
 *
 *   fgflash_i2c   I2C slave (0x20), register pointer, clock stretching
 *   fgflash_regs  configuration + manual registers (latches), read mux
 *   fgflash_seq   command FSM, timer, ADDR / DATA / FAILBITS / PULSES
 *   fgflash_drv   macro pin drive, break-before-make, sigma-delta DAC, pump
 */
`default_nettype none

module fgflash_ctrl (
    input  wire        clk,
    input  wire        rst_n,
    // I2C (open drain: *_oe = 1 pulls the line low)
    input  wire        scl_i,
    input  wire        sda_i,
    output wire        scl_oe,
    output wire        sda_oe,
    // misc pins
    input  wire        wp,       // 1 = block program / erase
    output wire        busy,     // INT / BUSY
    output reg  [7:0]  dbg,      // debug bus (DBG register)
    // fgflash_core
    output wire [15:0] wl,
    output wire [15:0] cgs,
    output wire [15:0] cs,
    output wire [7:0]  prg,
    output wire        iognd,
    output wire        rden,
    output wire [3:0]  iref,
    output wire [1:0]  clmp,
    output wire [3:0]  ssel,
    output wire [3:0]  usel,
    output wire        dacd,
    output wire        pen,
    output wire        pclk,
    output wire        pdis,
    output wire [8:0]  atest,
    input  wire [7:0]  dout,
    input  wire        vcmp
);

  // ---------------------------------------------------------------- I2C
  wire [5:0] ptr;
  wire [7:0] wdata, rdata;
  wire       wr_q, rd_ld, mem_rd_wait, mem_rd_rdy, mem_wr_rdy;

  fgflash_i2c #(
      .ADDR   (7'h20),
      .MEM_PTR(6'h05)
  ) i2c (
      .clk        (clk),
      .rst_n      (rst_n),
      .scl_i      (scl_i),
      .sda_i      (sda_i),
      .scl_oe     (scl_oe),
      .sda_oe     (sda_oe),
      .ptr        (ptr),
      .wdata      (wdata),
      .wr_q       (wr_q),
      .rdata      (rdata),
      .rd_ld      (rd_ld),
      .mem_rd_rdy (mem_rd_rdy),
      .mem_wr_rdy (mem_wr_rdy),
      .mem_rd_wait(mem_rd_wait)
  );

  // ---------------------------------------------------------------- registers
  wire        w_cmd, w_addr, w_data, w_mem, w_vread, w_mode;
  wire [7:0]  vread, vpv, vev, vprog, verase, ispp, tprog, terase, npulse;
  wire [7:0]  tsense, tcg, repeat_n;
  wire [5:0]  sense;
  wire [4:0]  pump, mode, atest_r;
  wire [1:0]  dbg_sel;
  wire [4:0]  man_wl, man_cs, man_ctl;
  wire [15:0] man_cgs;
  wire [7:0]  man_prg, man_src, man_dac;

  wire [3:0]  st;
  wire [4:0]  op, pulses;
  wire [7:0]  addr, data, fail, scan;
  wire        err, pf_valid, biased, idle;
  wire        vcmp_q, wl_on;
  wire [7:0]  status = {3'b000, pen, vcmp_q, wp, err, busy};

  fgflash_regs regs (
      .rst_n   (rst_n),
      .ptr     (ptr),
      .wdata   (wdata),
      .wr_q    (wr_q),
      .status  (status),
      .op      (op),
      .addr    (addr),
      .data    (data),
      .pulses  (pulses),
      .fail    (fail),
      .dout    (dout),
      .rdata   (rdata),
      .w_cmd   (w_cmd),
      .w_addr  (w_addr),
      .w_data  (w_data),
      .w_mem   (w_mem),
      .w_vread (w_vread),
      .w_mode  (w_mode),
      .vread   (vread),
      .vpv     (vpv),
      .vev     (vev),
      .vprog   (vprog),
      .verase  (verase),
      .ispp    (ispp),
      .tprog   (tprog),
      .terase  (terase),
      .npulse  (npulse),
      .sense   (sense),
      .tsense  (tsense),
      .tcg     (tcg),
      .pump    (pump),
      .mode    (mode),
      .atest   (atest_r),
      .dbg_sel (dbg_sel),
      .repeat_n(repeat_n),
      .man_wl  (man_wl),
      .man_cgs (man_cgs),
      .man_cs  (man_cs),
      .man_prg (man_prg),
      .man_src (man_src),
      .man_ctl (man_ctl),
      .man_dac (man_dac)
  );

  // ---------------------------------------------------------------- sequencer
  wire g_r, g_p, g_e, g_m, standby, op_prog, op_erase, op_rdt, e_sec, e_chip;
  wire o_rden, o_prg, o_pen, bbm_idle;

  fgflash_seq seq (
      .clk        (clk),
      .rst_n      (rst_n),
      .wdata      (wdata),
      .wr_q       (wr_q),
      .w_cmd      (w_cmd),
      .w_addr     (w_addr),
      .w_data     (w_data),
      .w_mem      (w_mem),
      .w_vread    (w_vread),
      .w_mode     (w_mode),
      .mem_ld     (rd_ld & (ptr == 6'h05)),
      .mem_rd_wait(mem_rd_wait),
      .mem_rd_rdy (mem_rd_rdy),
      .mem_wr_rdy (mem_wr_rdy),
      .wp         (wp),
      .vprog      (vprog),
      .ispp       (ispp),
      .tprog      (tprog),
      .terase     (terase),
      .npulse     (npulse),
      .tsense     (tsense),
      .tcg        (tcg),
      .repeat_n   (repeat_n),
      .mode       (mode),
      .man_wl     (man_wl),
      .man_prg    (man_prg),
      .man_ctl    (man_ctl),
      .dout       (dout),
      .vcmp_q     (vcmp_q),
      .bbm_idle   (bbm_idle),
      .st         (st),
      .op         (op),
      .addr       (addr),
      .data       (data),
      .fail       (fail),
      .scan       (scan),
      .pulses     (pulses),
      .err        (err),
      .busy       (busy),
      .pf_valid   (pf_valid),
      .biased     (biased),
      .g_r        (g_r),
      .g_p        (g_p),
      .g_e        (g_e),
      .g_m        (g_m),
      .idle       (idle),
      .standby    (standby),
      .e_sec      (e_sec),
      .e_chip     (e_chip),
      .op_prog    (op_prog),
      .op_erase   (op_erase),
      .op_rdt     (op_rdt),
      .o_rden     (o_rden),
      .o_prg      (o_prg),
      .o_pen      (o_pen)
  );

  // ---------------------------------------------------------------- macro driver
  fgflash_drv drv (
      .clk     (clk),
      .rst_n   (rst_n),
      .idle    (idle),
      .g_r     (g_r),
      .g_p     (g_p),
      .g_e     (g_e),
      .g_m     (g_m),
      .standby (standby),
      .op_prog (op_prog),
      .op_erase(op_erase),
      .op_rdt  (op_rdt),
      .e_sec   (e_sec),
      .e_chip  (e_chip),
      .addr    (addr),
      .scan    (scan),
      .fail    (fail),
      .o_rden  (o_rden),
      .o_prg   (o_prg),
      .o_pen   (o_pen),
      .bbm_idle(bbm_idle),
      .vcmp_q  (vcmp_q),
      .wl_on   (wl_on),
      .vread   (vread),
      .vpv     (vpv),
      .vev     (vev),
      .verase  (verase),
      .pump    (pump),
      .mode    (mode),
      .atest_r (atest_r),
      .man_wl  (man_wl),
      .man_cgs (man_cgs),
      .man_cs  (man_cs),
      .man_prg (man_prg),
      .man_src (man_src),
      .man_ctl (man_ctl),
      .man_dac (man_dac),
      .wl      (wl),
      .cgs     (cgs),
      .cs      (cs),
      .prg     (prg),
      .iognd   (iognd),
      .rden    (rden),
      .ssel    (ssel),
      .usel    (usel),
      .dacd    (dacd),
      .pen     (pen),
      .pclk    (pclk),
      .pdis    (pdis),
      .atest   (atest),
      .vcmp    (vcmp)
  );

  assign iref = sense[3:0];
  assign clmp = sense[5:4];

  // ---------------------------------------------------------------- debug bus
  always @(*) begin
    case (dbg_sel)
      2'd0: dbg = {busy, err, vcmp_q, pen, rden, |prg, wl_on, dacd};
      2'd1: dbg = dout;
      2'd2: dbg = {pf_valid, biased, op[1:0], st};
      default: dbg = addr;
    endcase
  end

endmodule
