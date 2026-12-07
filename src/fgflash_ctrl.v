/*
 * Copyright (c) 2026 rhgndf
 * SPDX-License-Identifier: Apache-2.0
 *
 * fgflash_ctrl -- digital controller for the fgflash_core floating-gate
 * flash macro (16 rows x 256 columns = 512 bytes in two banks of 8 IO groups;
 * BANK picks the IO groups a byte uses, the rows are shared).  docs/registers.md is the bit-exact register /
 * command reference, docs/architecture.md describes the macro and the bias
 * table.
 *
 *   fgflash_i2c   I2C slave (0x20), register pointer, clock stretching
 *   fgflash_regs  configuration + manual registers (latches), read mux
 *   fgflash_seq   command FSM, timer, ADDR / BANK / DATA / PULSES
 *   fgflash_drv   macro pin drive, break-before-make, pulse-density DAC, pump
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
    output wire        busy,     // INT / BUSY
    output wire [7:0]  dbg,      // live status bus
    // fgflash_core
    output wire [15:0] wl,
    output wire [15:0] cgs,
    output wire [15:0] cs,
    output wire [15:0] prg,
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
    output wire [16:0] atest,
    input  wire [15:0] dout,
    input  wire        vcmp
);

  // ---------------------------------------------------------------- I2C
  wire [4:0] ptr;
  wire [7:0] wdata, rdata;
  wire       wr_q, rd_ld, mem_rd_wait, mem_rd_rdy, mem_wr_rdy;

  fgflash_i2c #(
      .ADDR   (7'h20),
      .MEM_PTR(5'h05)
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
  wire       w_cmd, w_addr, w_data, w_mem, w_bank;
  wire [7:0] vread, vvfy, vprog, verase, tpulse, tread;
  wire [4:0] mode;
  wire [5:0] misc;
  wire [5:0] sense;
  wire [6:0] man_ctl, man_src;

  wire [3:0] st;
  wire [2:0] op;
  wire [3:0] pulses;
  wire [7:0] addr, data;
  wire       bank, err, idle, vcmp_q, wl_on;
  wire [7:0] dout_b = bank ? dout[15:8] : dout[7:0];   // the selected bank's IO
  wire [7:0] status = {3'b000, pen, vcmp_q, 1'b0, err, busy};

  fgflash_regs regs (
      .rst_n  (rst_n),
      .ptr    (ptr),
      .wdata  (wdata),
      .wr_q   (wr_q),
      .status (status),
      .addr   (addr),
      .bank   (bank),
      .data   (data),
      .pulses (pulses),
      .dout   (dout_b),
      .rdata  (rdata),
      .w_cmd  (w_cmd),
      .w_addr (w_addr),
      .w_data (w_data),
      .w_mem  (w_mem),
      .w_bank (w_bank),
      .vread  (vread),
      .vvfy   (vvfy),
      .vprog  (vprog),
      .verase (verase),
      .tpulse (tpulse),
      .tread  (tread),
      .sense  (sense),
      .mode   (mode),
      .misc   (misc),
      .man_ctl(man_ctl),
      .man_src(man_src)
  );

  // ---------------------------------------------------------------- sequencer
  wire g_r, g_p, g_e, g_m, op_read, e_sec, e_chip;
  wire o_rden, o_prg, o_pen, bbm_idle;
  wire [11:0] tl;

  fgflash_seq seq (
      .clk        (clk),
      .rst_n      (rst_n),
      .wdata      (wdata),
      .wr_q       (wr_q),
      .w_cmd      (w_cmd),
      .w_addr     (w_addr),
      .w_data     (w_data),
      .w_mem      (w_mem),
      .w_bank     (w_bank),
      .mem_ld     (rd_ld & (ptr == 5'h05)),
      .mem_rd_wait(mem_rd_wait),
      .mem_rd_rdy (mem_rd_rdy),
      .mem_wr_rdy (mem_wr_rdy),
      .tpulse     (tpulse),
      .tread      (tread),
      .vfy        (mode[0]),
      .npulse     (mode[4:1]),
      .man_ctl    (man_ctl[3:0]),
      .dout       (dout_b),
      .vcmp_q     (vcmp_q),
      .bbm_idle   (bbm_idle),
      .st         (st),
      .op         (op),
      .addr       (addr),
      .bank       (bank),
      .data       (data),
      .pulses     (pulses),
      .err        (err),
      .busy       (busy),
      .g_r        (g_r),
      .g_p        (g_p),
      .g_e        (g_e),
      .g_m        (g_m),
      .idle       (idle),
      .e_sec      (e_sec),
      .e_chip     (e_chip),
      .op_read    (op_read),
      .o_rden     (o_rden),
      .o_prg      (o_prg),
      .o_pen      (o_pen),
      .tl         (tl)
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
      .op_read (op_read),
      .e_sec   (e_sec),
      .e_chip  (e_chip),
      .bank    (bank),
      .addr    (addr),
      .data    (data),
      .o_prg   (o_prg),
      .o_pen   (o_pen),
      .tl      (tl[7:0]),
      .bbm_idle(bbm_idle),
      .vcmp_q  (vcmp_q),
      .wl_on   (wl_on),
      .vread   (vread),
      .vvfy    (vvfy),
      .vprog   (vprog),
      .verase  (verase),
      .misc    (misc),
      .man_ctl (man_ctl),
      .man_src (man_src),
      .wl      (wl),
      .cgs     (cgs),
      .cs      (cs),
      .prg     (prg),
      .iognd   (iognd),
      .ssel    (ssel),
      .usel    (usel),
      .dacd    (dacd),
      .pclk    (pclk),
      .atest   (atest),
      .vcmp    (vcmp)
  );

  assign rden = o_rden;
  assign pen  = o_pen;
  assign pdis = ~o_pen;
  assign iref = sense[3:0];
  assign clmp = sense[5:4];

  // live status on uo_out
  assign dbg = {busy, err, vcmp_q, pen, rden, |prg, wl_on, dacd};

  wire _unused = &{st, op, tl[11:8], 1'b0};

endmodule
