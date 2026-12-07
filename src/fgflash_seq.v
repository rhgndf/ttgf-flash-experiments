/*
 * Copyright (c) 2026 rhgndf
 * SPDX-License-Identifier: Apache-2.0
 *
 * fgflash_seq -- command sequencer: FSM, timer and datapath (ADDR, DATA,
 * FAILBITS, PULSES, ISPP code / verify scan counter) of the flash controller.
 *
 * Timer: th counts ticks, tl is the prescaler (cleared on every state change).
 *   settle (TCG)   : 16 * TCG clocks         (tick = 16 clocks, done at th = 0)
 *   sense  (TSENSE): 4 * TSENSE clocks       (tick = 4 clocks,  done at th = 0)
 *   pulse  (TPROG/TERASE): (m+1) << (4e)     (done at the tick with th = 0)
 */
`default_nettype none

module fgflash_seq (
    input  wire       clk,
    input  wire       rst_n,
    // register interface
    input  wire [7:0] wdata,
    input  wire       wr_q,
    input  wire       w_cmd,
    input  wire       w_addr,
    input  wire       w_data,
    input  wire       w_mem,
    input  wire       w_vread,
    input  wire       w_mode,
    input  wire       mem_ld,       // MEM byte taken by the I2C slave
    input  wire       mem_rd_wait,  // I2C slave stretching for MEM data
    output wire       mem_rd_rdy,
    output wire       mem_wr_rdy,
    input  wire       wp,
    // configuration
    input  wire [7:0] vprog,
    input  wire [7:0] ispp,
    input  wire [7:0] tprog,
    input  wire [7:0] terase,
    input  wire [7:0] npulse,
    input  wire [7:0] tsense,
    input  wire [7:0] tcg,
    input  wire [7:0] repeat_n,
    input  wire [4:0] mode,
    input  wire [4:0] man_wl,
    input  wire [7:0] man_prg,
    input  wire [4:0] man_ctl,
    // macro feedback
    input  wire [7:0] dout,
    input  wire       vcmp_q,
    input  wire       bbm_idle,
    // state
    output reg  [3:0] st,
    output reg  [4:0] op,
    output reg  [7:0] addr,
    output reg  [7:0] data,
    output reg  [7:0] fail,
    output reg  [7:0] scan,
    output reg  [4:0] pulses,
    output reg        err,
    output wire       busy,
    output reg        pf_valid,
    output reg        biased,
    // decoded controls for the macro driver
    output wire       g_r,          // read / verify states
    output wire       g_p,          // program pulse states
    output wire       g_e,          // erase states
    output wire       g_m,          // manual states
    output wire       idle,
    output wire       standby,      // CG of ADDR's row held at the read level
    output wire       e_sec,        // erase region: sector
    output wire       e_chip,       // erase region: chip
    output wire       op_prog,
    output wire       op_erase,
    output wire       op_rdt,       // READ / READ_DISTURB
    output reg        o_rden,
    output reg        o_prg,
    output reg        o_pen
);

  localparam [3:0] IDLE   = 4'd0,  DECIDE = 4'd1,  PSET   = 4'd2,  PPULSE = 4'd3,
                   RSET   = 4'd4,  RSENSE = 4'd5,  RNEXT  = 4'd6,  BEGIN  = 4'd7,
                   EPSET  = 4'd8,  EPUMP  = 4'd9,  EPULSE = 4'd10, EDIS   = 4'd11,
                   MSET   = 4'd12, MPULSE = 4'd13, MHOLD  = 4'd14;

  reg  [3:0]  st_nxt;
  reg         memop;    // READ: prefetch for MEM ; PROGRAM: started by a MEM write
  reg  [7:0]  th;
  reg  [11:0] tl;

  // ---------------------------------------------------------------- decode
  wire op_read  = (op == 5'h01);
  assign op_prog  = (op == 5'h02) | (op == 5'h06);
  assign op_erase = (op == 5'h03) | (op == 5'h04) | (op == 5'h05) | (op == 5'h07);
  wire op_rdist = (op == 5'h08);
  assign op_rdt = op_read | op_rdist;
  wire single   = (op == 5'h06) | (op == 5'h07);
  wire vfy_en   = mode[0] & ~single;
  wire preread  = vfy_en & ~mode[4];
  wire [3:0] npf   = op_prog ? npulse[3:0] : npulse[7:4];
  wire [4:0] npmax = single ? 5'd1 : {(npf == 4'd0), npf};      // 0 means 16
  wire [7:0] rmask = {e_chip, e_chip, e_chip | e_sec, e_chip | e_sec, 4'hF};
  wire scan_last = &(scan | ~rmask);

  assign idle   = (st == IDLE);
  assign e_sec  = (op == 5'h04);
  assign e_chip = (op == 5'h05);
  assign g_r = (st == RSET) | (st == RSENSE) | (st == RNEXT);
  assign g_p = (st == PSET) | (st == PPULSE);
  assign g_e = (st[3:2] == 2'b10);
  assign g_m = (st[3:2] == 2'b11);
  assign standby = (idle | (st == BEGIN)) & op_rdt;

  wire pf_run = ~idle & memop & op_read;
  assign busy = ~idle & ~pf_run;

  // ---------------------------------------------------------------- commands
  wire c_pe    = (wdata[7:3] == 5'd0) & (wdata[2:0] >= 3'd2);            // 0x02..0x07
  wire c_valid = c_pe | (wdata == 8'h01) | (wdata == 8'h08) | (wdata == 8'h10) | (wdata == 8'h11);
  wire abort      = w_cmd & (wdata == 8'h12);
  wire cmd_start  = w_cmd & c_valid & ~busy & ~(wp & c_pe);
  wire cmd_rej    = w_cmd & c_valid & (busy | (wp & c_pe));
  wire mem_wr_ok  = idle | pf_run;
  wire memw_start = w_mem & mem_wr_ok & ~wp;
  wire memw_rej   = w_mem & ~(mem_wr_ok & ~wp);
  wire pf_start   = idle & ~wr_q & (mem_ld | (mem_rd_wait & ~pf_valid));
  wire cancel     = abort | (wr_q & pf_run);   // any register write cancels a prefetch

  assign mem_rd_rdy = pf_valid | (st == MHOLD);
  assign mem_wr_rdy = mem_wr_ok | (st == MHOLD);

  // ---------------------------------------------------------------- timer
  wire [1:0] t_e = (st == PPULSE) | (st == MPULSE) ? tprog[7:6] :
                   (st == EPUMP)  | (st == EPULSE) ? terase[7:6] : 2'd1;
  wire t_pmode = (st == PPULSE) | (st == MPULSE) | (st == EPUMP) | (st == EPULSE);
  wire tick = (st == RSENSE) ? (&tl[1:0]) :
              (t_e == 2'd0)  ? 1'b1 :
              (t_e == 2'd1)  ? (&tl[3:0]) :
              (t_e == 2'd2)  ? (&tl[7:0]) : (&tl[11:0]);
  wire t_zero = (th == 8'd0);
  wire t_done = t_zero & (tick | ~t_pmode);

  // ---------------------------------------------------------------- next state
  wire rdist_end = op_rdist & (&scan) & (fail == 8'd1);
  wire ok_vfy    = vfy_en & (fail == 8'd0);
  wire lim       = (pulses == npmax);

  always @(*) begin
    st_nxt = st;
    case (st)
      BEGIN: begin
        if (op_read) st_nxt = RSET;
        else if (op_rdist) st_nxt = (repeat_n == 8'd0) ? IDLE : RSET;
        else if (op_prog | op_erase) st_nxt = preread ? RSET : DECIDE;
        else if (op == 5'h10) st_nxt = MSET;
        else if (op == 5'h11) st_nxt = MHOLD;
        else st_nxt = IDLE;
      end
      RSET:   if (t_done & bbm_idle) st_nxt = RSENSE;
      RSENSE: if (t_done) begin
        if (op_read) st_nxt = IDLE;
        else if (op_rdist) st_nxt = rdist_end ? IDLE : RNEXT;
        else if (op_prog | scan_last) st_nxt = DECIDE;
        else st_nxt = (scan[3:0] == 4'hF) ? RSET : RNEXT;   // new row: settle CG
      end
      RNEXT:  st_nxt = RSENSE;
      DECIDE: st_nxt = (ok_vfy | lim) ? IDLE : (op_prog ? PSET : EPSET);
      PSET:   if (t_done & bbm_idle) st_nxt = PPULSE;
      PPULSE: if (t_done) st_nxt = vfy_en ? RSET : DECIDE;
      EPSET:  if (t_done & bbm_idle) st_nxt = EPUMP;
      EPUMP:  if (vcmp_q) st_nxt = EPULSE;
              else if (t_done) st_nxt = EDIS;                  // pump timeout
      EPULSE: if (t_done) st_nxt = EDIS;
      EDIS:   if (t_done) st_nxt = err ? IDLE : (vfy_en ? RSET : DECIDE);
      MSET:   if (t_done & bbm_idle) st_nxt = MPULSE;
      MPULSE: if (t_done) st_nxt = IDLE;
      default: ;  // IDLE, MHOLD
    endcase
    if (wr_q & pf_run) st_nxt = IDLE;
    if (cmd_start | memw_start | pf_start) st_nxt = BEGIN;
    if (abort) st_nxt = IDLE;
  end

  // timer value for the state being entered
  reg [7:0] tval;
  always @(*) begin
    case (st_nxt)
      RSET:           tval = (op_rdt & biased) ? 8'd0 : tcg;
      RSENSE:         tval = tsense;
      PPULSE, MPULSE: tval = {2'b00, tprog[5:0]};
      EPUMP, EPULSE:  tval = {2'b00, terase[5:0]};
      default:        tval = tcg;
    endcase
  end

  always @(posedge clk) begin
    if ((st_nxt != st) | idle) begin
      th <= tval;
      tl <= 12'd0;
    end else begin
      tl <= tl + 12'd1;
      if (tick & ~t_zero) th <= th - 8'd1;
    end
  end

  // ---------------------------------------------------------------- datapath
  wire [8:0] scan_sum = {1'b0, scan} + {1'b0, (op_prog ? ispp : 8'd1)};
  wire       fin_memw = (st_nxt == IDLE) & ~idle & op_prog & memop & ~abort;
  wire       addr_step = mem_ld | fin_memw;
  // an erase verify pass starts: scan <- region base, fail <- 0
  wire       vstart = op_erase & (((st == BEGIN) & preread) | ((st == EDIS) & t_done & ~err & vfy_en));

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      st       <= IDLE;
      op       <= 5'd0;
      memop    <= 1'b0;
      biased   <= 1'b0;
      pf_valid <= 1'b0;
      err      <= 1'b0;
      pulses   <= 5'd0;
      fail     <= 8'd0;
      scan     <= 8'd0;
      addr     <= 8'd0;
      data     <= 8'hFF;
    end else begin
      st <= st_nxt;

      if (cmd_start | memw_start | pf_start) begin
        op       <= cmd_start ? wdata[4:0] : memw_start ? 5'h02 : 5'h01;
        memop    <= ~cmd_start;
        pf_valid <= 1'b0;
      end
      if (cmd_start | (w_addr & ~busy)) err <= 1'b0;   // MEM-write bursts accumulate err
      if (cmd_rej | memw_rej) err <= 1'b1;

      if (w_addr & ~busy) addr <= wdata;
      if ((w_data & ~busy) | (w_mem & mem_wr_ok)) data <= wdata;

      if (!cancel) begin
        case (st)
          BEGIN: begin
            if (op_prog | op_erase) pulses <= 5'd0;
            if (op_prog) begin
              fail <= ~data;
              scan <= vprog;
            end
            if (op_erase) fail <= 8'hFF;
            if (op_rdist) begin
              fail <= repeat_n;
              scan <= 8'd0;
            end
          end
          RSET: if (t_done & bbm_idle & op_rdt) biased <= 1'b1;
          RSENSE: if (t_done) begin
            if (op_rdt) data <= dout;
            if (op_read) pf_valid <= 1'b1;
            if (op_prog) fail <= fail & dout;
            if (op_erase) fail <= fail | ~dout;
            if (op_rdist | (op_erase & ~scan_last)) scan <= scan_sum[7:0];
            if (op_rdist & (&scan)) fail <= fail - 8'd1;
          end
          DECIDE: if (~ok_vfy & lim & vfy_en) err <= 1'b1;
          PPULSE: if (t_done) begin
            pulses <= pulses + 5'd1;
            scan   <= scan_sum[8] ? 8'hFF : scan_sum[7:0];   // ISPP, saturating
          end
          EPUMP:  if (~vcmp_q & t_done) err <= 1'b1;         // pump timeout
          EPULSE: if (t_done) pulses <= pulses + 5'd1;
          default: ;
        endcase
        if (vstart) begin
          scan <= addr & ~rmask;
          fail <= 8'd0;
        end
      end

      if (addr_step) addr <= addr + 8'd1;

      // invalidation of read standby / prefetch (last: wins over the sets above)
      if ((st == BEGIN) & ~op_rdt) biased <= 1'b0;
      if (w_addr | w_vread | w_mode | abort | (addr_step & (addr[3:0] == 4'hF)))
        biased <= 1'b0;
      if (wr_q | addr_step | abort) pf_valid <= 1'b0;
      if (abort) begin
        op    <= 5'h12;
        memop <= 1'b0;
      end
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
      o_rden <= (st_nxt == RSENSE) | (n_m & man_ctl[1] & ~(|man_prg));
      o_prg  <= ((st_nxt == PPULSE) | (n_mf & ~man_ctl[0] & ~man_ctl[1])) & ~wp;
      o_pen  <= ((st_nxt == EPUMP) | (st_nxt == EPULSE) | (n_mf & man_ctl[2] & ~man_wl[4])) & ~wp;
    end
  end

  wire _unused = &{mode[3:1], man_wl[3:0], man_ctl[4:3], 1'b0};

endmodule
