/*
 * Copyright (c) 2026 rhgndf
 * SPDX-License-Identifier: Apache-2.0
 *
 * fgflash_seq -- command sequencer: FSM, timer and datapath (ADDR, DATA,
 * PULSES, BANK) of the flash controller.
 *
 * Timer: tl is a free-running 12-bit prescaler (also the DAC and pump clock
 * counter).  A tick of grid g is the clock where tl[4g-1:0] is all ones, i.e.
 * every 16^g clocks.  On entry to a timed state th is loaded with N; it counts
 * down on the ticks of the state's grid and the state ends on the tick where
 * th = 0.  Every state ends on a tick, so a state that follows another timed
 * state starts on its grid and lasts exactly (N+1) ticks:
 *   settle (grid 2, N = TREAD[7:4])         N*256+1 .. (N+1)*256 clocks
 *   sense  (grid 1, N = TREAD[3:0])         (N+1)*16 clocks, exact
 *   pulse  (grid TPULSE[7:6], N = [5:0])    (N+1) << 4*E clocks, exact
 * A settle that precedes a pulse also waits for a tick of the pulse grid.
 *
 * DATA is the program pattern and verify mask: a 0 bit is a bit to program
 * (PRG = ~DATA during a program pulse).  Every verify sets the bits that read
 * programmed (DATA |= ~DOUT); PROGRAM is done when DATA = 0xFF, so after a
 * failed PROGRAM the 0 bits of DATA are the bits that did not program.
 * In manual states PRG = ~DATA as well.
 */
`default_nettype none

module fgflash_seq (
    input  wire        clk,
    input  wire        rst_n,
    // register interface
    input  wire [7:0]  wdata,
    input  wire        wr_q,
    input  wire        w_cmd,
    input  wire        w_addr,
    input  wire        w_data,
    input  wire        w_mem,
    input  wire        w_bank,
    input  wire        mem_ld,       // MEM byte taken by the I2C slave
    input  wire        mem_rd_wait,  // I2C slave stretching for MEM data
    output wire        mem_rd_rdy,
    output wire        mem_wr_rdy,
    // configuration
    input  wire [7:0]  tpulse,       // program / erase / manual pulse
    input  wire [7:0]  tread,        // [7:4] settle, [3:0] sense
    input  wire        vfy,          // MODE[0]
    input  wire [3:0]  npulse,       // MODE[7:4]
    input  wire [3:0]  man_ctl,      // [0] IOGND [1] RDEN [2] PEN [3] WL on
    // macro feedback
    input  wire [7:0]  dout,
    input  wire        vcmp_q,
    input  wire        bbm_idle,
    // state
    output reg  [7:0]  addr,
    output reg         bank,         // selected IO groups (0: 0-7, 1: 8-15)
    output reg  [7:0]  data,
    output reg  [3:0]  pulses,
    output reg         err,
    output reg         busy,         // = (st != IDLE), from a flip-flop: INT pin
    // decoded controls for the macro driver
    output wire        g_r,          // read / verify states
    output wire        g_p,          // program states
    output wire        g_e,          // erase states
    output wire        g_m,          // manual states
    output wire        idle,
    output wire        e_sec,        // erase region: sector
    output wire        e_chip,       // erase region: chip
    output wire        op_read,
    output reg         o_rden,
    output reg         o_prg,
    output reg         o_pen,
    output reg  [11:0] tl            // free-running prescaler
);

  localparam [3:0] IDLE   = 4'd0,  DECIDE = 4'd1,  PSET   = 4'd2,  PPULSE = 4'd3,
                   RSET   = 4'd4,  RSENSE = 4'd5,  BEGIN  = 4'd6,
                   ESET   = 4'd8,  EPUMP  = 4'd9,  EPULSE = 4'd10, EDIS   = 4'd11,
                   MSET   = 4'd12, MPULSE = 4'd13, MHOLD  = 4'd14;

  reg  [3:0] st, st_nxt;
  reg  [2:0] op;       // command of the running operation (CMD[2:0])
  reg        memop;    // PROGRAM started by a MEM write: ADDR++ at the end
  reg        memv;     // DATA holds the sensed byte at ADDR (MEM read ready)
  reg  [5:0] th;

  wire s_idle   = (st == IDLE);
  wire s_decide = (st == DECIDE);
  wire s_pset   = (st == PSET);
  wire s_ppulse = (st == PPULSE);
  wire s_rset   = (st == RSET);
  wire s_rsense = (st == RSENSE);
  wire s_begin  = (st == BEGIN);
  wire s_eset   = (st == ESET);
  wire s_epump  = (st == EPUMP);
  wire s_epulse = (st == EPULSE);
  wire s_mset   = (st == MSET);
  wire s_mpulse = (st == MPULSE);
  wire s_mhold  = (st == MHOLD);

  // ---------------------------------------------------------------- decode
  assign op_read  = (op == 3'd1);
  wire   op_prog  = (op == 3'd2);
  assign e_sec    = (op == 3'd4);
  assign e_chip   = (op == 3'd5);

  assign idle = s_idle;
  assign g_r  = (st[3:1] == 3'b010);
  assign g_p  = (st[3:1] == 3'b001);
  assign g_e  = (st[3:2] == 2'b10);
  assign g_m  = (st[3:2] == 2'b11);

  // ---------------------------------------------------------------- commands
  wire c_op      = (wdata[7:3] == 5'd0) & (wdata[2:0] != 3'd0) & (wdata[2:1] != 2'b11);  // 0x01..0x05
  wire c_man     = (wdata[7:1] == 7'h08);                          // 0x10, 0x11
  wire abort     = w_cmd & (wdata == 8'h12);
  wire cmd_go    = w_cmd & (c_op | c_man) & s_idle;
  wire cmd_rej   = w_cmd & (c_op | c_man) & ~s_idle;
  wire memw_go   = w_mem & s_idle;
  wire memw_rej  = w_mem & ~s_idle;              // only possible in MANUAL_HOLD
  wire memr_go   = s_idle & mem_rd_wait & ~memv & ~wr_q;
  wire begin_go  = (cmd_go & ~c_man) | memw_go | memr_go;

  assign mem_rd_rdy = memv | s_mhold;
  assign mem_wr_rdy = s_idle | s_mhold;

  // ---------------------------------------------------------------- timer
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) tl <= 12'd0;
    else        tl <= tl + 12'd1;
  end

  wire tk1 = &tl[3:0];            // every 16 clocks
  wire tk2 = tk1 & (&tl[7:4]);    // every 256
  wire tk3 = tk2 & (&tl[11:8]);   // every 4096
  reg  tick_p;                    // tick of the pulse grid
  always @(*) begin
    case (tpulse[7:6])
      2'd0:    tick_p = 1'b1;
      2'd1:    tick_p = tk1;
      2'd2:    tick_p = tk2;
      default: tick_p = tk3;
    endcase
  end

  wire t_pulse = s_epump | s_epulse | s_ppulse | s_mpulse;
  wire t_pre   = s_pset | s_eset | s_mset;
  wire tick    = t_pulse ? tick_p : (s_rsense ? tk1 : tk2);
  wire t_zero  = (th == 6'd0);
  wire adv     = t_zero & tick & bbm_idle & (tick_p | ~t_pre);   // a timed state ends
  wire e_go    = s_epump & vcmp_q & tick_p & bbm_idle;           // pump at target
  wire untimed = s_idle | s_decide | s_begin;

  // time of the state that follows the current one
  wire [5:0] tval = s_rset                 ? {2'b00, tread[3:0]} :
                    (t_pre | s_epump)      ? tpulse[5:0] : {2'b00, tread[7:4]};

  always @(posedge clk) begin
    if (untimed | adv | e_go) th <= tval;
    else if (tick & ~t_zero)  th <= th - 6'd1;
  end

  // ---------------------------------------------------------------- next state
  wire chk = vfy & op_prog;                    // verified PROGRAM
  wire ok  = chk & (&data);
  wire lim = (pulses == npulse);
  wire fin = s_decide & (ok | lim);

  always @(*) begin
    st_nxt = st;
    case (st)
      BEGIN:  st_nxt = (op_read | chk) ? RSET : DECIDE;
      RSET:   if (adv) st_nxt = RSENSE;
      RSENSE: if (adv) st_nxt = op_read ? IDLE : DECIDE;
      DECIDE: st_nxt = (ok | lim) ? IDLE : (op_prog ? PSET : ESET);
      PSET:   if (adv) st_nxt = PPULSE;
      PPULSE: if (adv) st_nxt = vfy ? RSET : DECIDE;
      ESET:   if (adv) st_nxt = EPUMP;
      EPUMP:  if (e_go) st_nxt = EPULSE;
              else if (adv) st_nxt = IDLE;                     // pump timeout
      EPULSE: if (adv) st_nxt = EDIS;
      EDIS:   if (adv) st_nxt = DECIDE;
      MSET:   if (adv) st_nxt = MPULSE;
      MPULSE: if (adv) st_nxt = IDLE;
      default: ;  // IDLE, MHOLD
    endcase
    if (begin_go) st_nxt = BEGIN;
    if (cmd_go & c_man) st_nxt = wdata[0] ? MHOLD : MSET;
    if (abort) st_nxt = IDLE;
  end

  // ---------------------------------------------------------------- datapath
  wire addr_step = (mem_ld & s_idle) | (memop & fin);
  wire s_wr      = s_idle | s_mhold;      // ADDR / DATA writable

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      st     <= IDLE;
      busy   <= 1'b0;
      op     <= 3'd0;
      memop  <= 1'b0;
      memv   <= 1'b0;
      err    <= 1'b0;
      pulses <= 4'd0;
      addr   <= 8'd0;
      bank   <= 1'b0;
      data   <= 8'hFF;
    end else begin
      st <= st_nxt;
      busy <= (st_nxt != IDLE);   // no decode glitches on the INT pin

      if (cmd_go) begin
        op    <= wdata[2:0] & {3{~wdata[4]}};
        memop <= 1'b0;
      end
      if (memw_go | memr_go) begin
        op    <= memw_go ? 3'd2 : 3'd1;
        memop <= memw_go;
      end
      if (cmd_go | (w_addr & s_idle)) err <= 1'b0;
      if (cmd_rej | memw_rej | (fin & chk & ~ok) | (s_epump & adv & ~e_go)) err <= 1'b1;

      if ((w_data & s_wr) | memw_go) data <= wdata;
      if (s_rsense & adv) data <= op_read ? dout : (data | ~dout);

      if (s_begin) pulses <= 4'd0;
      if ((s_ppulse | s_epulse) & adv) pulses <= pulses + 4'd1;

      if (w_addr & s_wr) addr <= wdata;
      if (addr_step) addr <= addr + 8'd1;
      // BANK steers PRG / ATEST / DOUT only (the rows are shared); idle only
      if (w_bank & s_idle) bank <= wdata[0];

      if (s_rsense & adv & op_read) memv <= 1'b1;
      if (wr_q | mem_ld | begin_go | abort) memv <= 1'b0;
      if (abort) memop <= 1'b0;
    end
  end

  // ---------------------------------------------------------------- registered enables
  // computed from the next state, so RDEN / PRG / PEN are glitch free and
  // change exactly at state boundaries
  wire n_m  = (st_nxt == MSET) | (st_nxt == MPULSE) | (st_nxt == MHOLD);
  wire n_mf = (st_nxt == MPULSE) | (st_nxt == MHOLD);

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      o_rden <= 1'b0;
      o_prg  <= 1'b0;
      o_pen  <= 1'b0;
    end else begin
      o_rden <= (st_nxt == RSENSE) | (n_m & man_ctl[1]);
      o_prg  <= (st_nxt == PPULSE) | (n_mf & ~man_ctl[0] & ~man_ctl[1]);
      o_pen  <= (st_nxt == EPUMP) | (st_nxt == EPULSE) | (n_mf & man_ctl[2] & ~man_ctl[3]);
    end
  end

endmodule
