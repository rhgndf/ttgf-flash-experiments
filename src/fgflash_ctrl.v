/*
 * Copyright (c) 2026 rhgndf
 * SPDX-License-Identifier: Apache-2.0
 *
 * fgflash_ctrl -- digital controller for the fgflash_core floating-gate flash
 * macro (16 rows x 128 columns, 256 bytes).  See docs/registers.md for the
 * bit-exact register / command reference and docs/architecture.md for the
 * macro interface and bias table.
 *
 * Blocks:
 *   - fgflash_i2c   I2C slave (address 0x20), register pointer protocol
 *   - register file: ADDR/DATA/status in flip-flops, configuration and manual
 *                    registers in latches (fgflash_lreg)
 *   - command FSM   READ / PROGRAM (ISPP + verify) / ERASE_* (pump, pulse,
 *                    discharge, verify) / raw pulses / READ_DISTURB / MANUAL
 *   - timer         T = (H [+1]) ticks, tick = 1/4/16/256/4096 clocks
 *   - output stage  SSEL/USEL break-before-make, registered RDEN/PRG/PEN,
 *                    first-order sigma-delta DAC, pump clock with regulation
 */
`default_nettype none

module fgflash_ctrl (
    input  wire        clk,
    input  wire        rst_n,
    // I2C (open drain: *_oe = 1 pulls low)
    input  wire        scl_i,
    input  wire        sda_i,
    output wire        scl_oe,
    output wire        sda_oe,
    // misc pins
    input  wire        wp,       // 1 = block program/erase
    output wire        busy,     // INT/BUSY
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
    output reg  [3:0]  ssel,
    output reg  [3:0]  usel,
    output reg         dacd,
    output wire        pen,
    output reg         pclk,
    output wire        pdis,
    output wire [8:0]  atest,
    input  wire [7:0]  dout,
    input  wire        vcmp
);

  // ======================================================================
  // I2C slave
  // ======================================================================
  wire [5:0] ptr;
  wire [7:0] wdata;
  wire       wr_q;
  wire       rd_ld;
  wire       mem_rd_wait;
  wire [7:0] rdata;
  wire       mem_rd_rdy, mem_wr_rdy;
  wire [3:0] i2c_dbg;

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
      .mem_rd_wait(mem_rd_wait),
      .dbg        (i2c_dbg)
  );

  // ======================================================================
  // Configuration registers (latches)
  // ======================================================================
  wire [7:0] vread, vpv, vev, vprog, verase, ispp, tprog, terase, npulse;
  wire [7:0] tsense, tcg, repeat_n;
  wire [5:0] sense;
  wire [4:0] pump;   // [3:0] divider, [4] regulate
  wire [4:0] mode;
  wire [4:0] atest_r;
  wire [2:0] dbg_sel;
  wire [4:0] man_wl;  // [3:0] row, [4] = WL on (register bit 5)
  wire [7:0] man_cgs0, man_cgs1;
  wire [4:0] man_cs;  // [3:0] column, [4] = CS on (register bit 7)
  wire [7:0] man_prg, man_src, man_dac;
  wire [4:0] man_ctl;

  `define FGF_WE(a) (wr_q & (ptr == (a)))

  fgflash_lreg #(8, 8'h66) r_vread  (rst_n, `FGF_WE(6'h08), wdata,      vread);
  fgflash_lreg #(8, 8'h80) r_vpv    (rst_n, `FGF_WE(6'h09), wdata,      vpv);
  fgflash_lreg #(8, 8'h4D) r_vev    (rst_n, `FGF_WE(6'h0A), wdata,      vev);
  fgflash_lreg #(8, 8'hFF) r_vprog  (rst_n, `FGF_WE(6'h0B), wdata,      vprog);
  fgflash_lreg #(8, 8'h9A) r_verase (rst_n, `FGF_WE(6'h0C), wdata,      verase);
  fgflash_lreg #(8, 8'h00) r_ispp   (rst_n, `FGF_WE(6'h0D), wdata,      ispp);
  fgflash_lreg #(8, 8'h31) r_tprog  (rst_n, `FGF_WE(6'h0E), wdata,      tprog);
  fgflash_lreg #(8, 8'hC9) r_terase (rst_n, `FGF_WE(6'h0F), wdata,      terase);
  fgflash_lreg #(8, 8'h08) r_npulse (rst_n, `FGF_WE(6'h10), wdata,      npulse);
  fgflash_lreg #(6, 6'h37) r_sense  (rst_n, `FGF_WE(6'h11), wdata[5:0], sense);
  fgflash_lreg #(8, 8'h20) r_tsense (rst_n, `FGF_WE(6'h12), wdata,      tsense);
  fgflash_lreg #(8, 8'h40) r_tcg    (rst_n, `FGF_WE(6'h13), wdata,      tcg);
  fgflash_lreg #(5, 5'h13) r_pump   (rst_n, `FGF_WE(6'h14), wdata[4:0], pump);
  fgflash_lreg #(5, 5'h07) r_mode   (rst_n, `FGF_WE(6'h15), wdata[4:0], mode);
  fgflash_lreg #(5, 5'h00) r_atest  (rst_n, `FGF_WE(6'h16), wdata[4:0], atest_r);
  fgflash_lreg #(3, 3'h0)  r_dbg    (rst_n, `FGF_WE(6'h17), wdata[2:0], dbg_sel);
  fgflash_lreg #(8, 8'h00) r_repeat (rst_n, `FGF_WE(6'h18), wdata,      repeat_n);

  fgflash_lreg #(5, 5'h00) r_man_wl  (rst_n, `FGF_WE(6'h20), {wdata[5], wdata[3:0]}, man_wl);
  fgflash_lreg #(8, 8'h00) r_man_cg0 (rst_n, `FGF_WE(6'h21), wdata, man_cgs0);
  fgflash_lreg #(8, 8'h00) r_man_cg1 (rst_n, `FGF_WE(6'h22), wdata, man_cgs1);
  fgflash_lreg #(5, 5'h00) r_man_cs  (rst_n, `FGF_WE(6'h23), {wdata[7], wdata[3:0]}, man_cs);
  fgflash_lreg #(8, 8'h00) r_man_prg (rst_n, `FGF_WE(6'h24), wdata, man_prg);
  fgflash_lreg #(8, 8'h11) r_man_src (rst_n, `FGF_WE(6'h25), wdata, man_src);
  fgflash_lreg #(5, 5'h09) r_man_ctl (rst_n, `FGF_WE(6'h26), wdata[4:0], man_ctl);
  fgflash_lreg #(8, 8'h00) r_man_dac (rst_n, `FGF_WE(6'h27), wdata, man_dac);

  wire w_cmd   = `FGF_WE(6'h02);
  wire w_addr  = `FGF_WE(6'h03);
  wire w_data  = `FGF_WE(6'h04);
  wire w_mem   = `FGF_WE(6'h05);
  wire w_vread = `FGF_WE(6'h08);
  wire w_mode  = `FGF_WE(6'h15);

  `undef FGF_WE

  // ======================================================================
  // Controller state
  // ======================================================================
  localparam [3:0] IDLE   = 4'd0,  DECIDE = 4'd1,  PSET   = 4'd2,  PPULSE = 4'd3,
                   RSET   = 4'd4,  RSENSE = 4'd5,  RNEXT  = 4'd6,  BEGIN  = 4'd7,
                   EPSET  = 4'd8,  EPUMP  = 4'd9,  EPULSE = 4'd10, EDIS   = 4'd11,
                   MSET   = 4'd12, MPULSE = 4'd13, MHOLD  = 4'd14;

  (* fsm_encoding = "none" *) reg [3:0] st;
  reg [3:0] st_nxt;
  reg [4:0] op;        // last accepted command code (CMD register readback)
  reg       memop;     // READ: prefetch for MEM ; PROGRAM: started by a MEM write
  reg       biased;    // CG of ADDR's row settled at VREAD (read standby)
  reg       pf_valid;  // DATA holds byte[ADDR] read with VREAD
  reg       err;
  reg [4:0] pulses;    // 0..16
  reg [7:0] fail;      // FAILBITS ; PRG mask during PROGRAM ; RDIST outer count
  reg [7:0] scan;      // erase-verify address ; ISPP code ; RDIST inner count
  reg [7:0] addr, data;
  reg [7:0] th;        // timer: tick count
  reg [11:0] tl;       // timer: prescaler
  reg       o_rden, o_prg, o_pen;
  reg [1:0] vcmp_s;
  reg       bz;        // break-before-make: one zero cycle seen
  reg [7:0] acc;       // sigma-delta accumulator
  reg [3:0] pdiv;

  wire vcmp_q = vcmp_s[1];

  // ---------------------------------------------------------------- op decode
  wire op_read  = (op == 5'h01);
  wire op_prog  = (op == 5'h02) | (op == 5'h06);
  wire op_erase = (op == 5'h03) | (op == 5'h04) | (op == 5'h05) | (op == 5'h07);
  wire op_rdist = (op == 5'h08);
  wire op_rdt   = op_read | op_rdist;
  wire single   = (op == 5'h06) | (op == 5'h07);
  wire vfy_en   = mode[0] & ~single;
  wire preread  = vfy_en & ~mode[4];
  wire [3:0] npf   = op_prog ? npulse[3:0] : npulse[7:4];
  wire [4:0] npmax = single ? 5'd1 : {(npf == 4'd0), npf};   // 0 means 16
  wire [7:0] rmask = (op == 5'h05) ? 8'hFF : (op == 5'h04) ? 8'h3F : 8'h0F;
  wire scan_last = &(scan | ~rmask);

  // ---------------------------------------------------------------- groups
  wire g_r = (st == RSET) | (st == RSENSE) | (st == RNEXT);
  wire g_p = (st == PSET) | (st == PPULSE);
  wire g_e = (st == EPSET) | (st == EPUMP) | (st == EPULSE) | (st == EDIS);
  wire g_m = (st == MSET) | (st == MPULSE) | (st == MHOLD);
  wire idle = (st == IDLE);
  wire standby = (idle | (st == BEGIN)) & op_rdt;   // read standby: CG kept at VREAD

  wire pf_run = ~idle & memop & op_read;
  assign busy = ~idle & ~pf_run;

  // ---------------------------------------------------------------- command decode
  wire c_pe    = (wdata == 8'h02) | (wdata == 8'h03) | (wdata == 8'h04) | (wdata == 8'h05) |
                 (wdata == 8'h06) | (wdata == 8'h07);
  wire c_valid = c_pe | (wdata == 8'h01) | (wdata == 8'h08) | (wdata == 8'h10) | (wdata == 8'h11);
  wire abort      = w_cmd & (wdata == 8'h12);
  wire cmd_start  = w_cmd & c_valid & ~busy & ~(wp & c_pe);
  wire cmd_rej    = w_cmd & c_valid & (busy | (wp & c_pe));
  wire mem_wr_ok  = idle | pf_run;
  wire memw_start = w_mem & mem_wr_ok & ~wp;
  wire memw_rej   = w_mem & ~(mem_wr_ok & ~wp);
  wire mem_ld     = rd_ld & (ptr == 6'h05);
  wire pf_start   = idle & ~wr_q & (mem_ld | (mem_rd_wait & ~pf_valid));

  assign mem_rd_rdy = pf_valid | (st == MHOLD);
  assign mem_wr_rdy = mem_wr_ok | (st == MHOLD);

  // ---------------------------------------------------------------- timer
  reg  [1:0] t_e;
  always @(*) begin
    case (st)
      PPULSE, MPULSE: t_e = tprog[7:6];
      EPUMP, EPULSE:  t_e = terase[7:6];
      default:        t_e = 2'd1;              // x16
    endcase
  end
  wire t_pmode = (st == PPULSE) | (st == MPULSE) | (st == EPUMP) | (st == EPULSE);
  wire tick = (st == RSENSE) ? (&tl[1:0]) :
              (t_e == 2'd0)  ? 1'b1 :
              (t_e == 2'd1)  ? (&tl[3:0]) :
              (t_e == 2'd2)  ? (&tl[7:0]) : (&tl[11:0]);
  wire t_zero = (th == 8'd0);
  wire t_done = t_zero & (tick | ~t_pmode);

  // ---------------------------------------------------------------- output stage helpers
  wire [3:0] src_gnd  = 4'b0001;
  wire [3:0] src_vap  = 4'b0010;
  wire [3:0] src_vdac = 4'b0100;
  wire [3:0] src_ua0  = 4'b1000;
  wire [3:0] m_ssel = man_src[3:0];
  wire [3:0] m_usel = man_src[7:4];
  wire       m_ssel_ok = ((m_ssel & (m_ssel - 4'd1)) == 4'd0);
  wire       m_usel_ok = ((m_usel & (m_usel - 4'd1)) == 4'd0);

  reg [3:0] ssel_req, usel_req;
  always @(*) begin
    if (g_m) begin
      ssel_req = m_ssel_ok ? m_ssel : 4'd0;
      usel_req = m_usel_ok ? m_usel : 4'd0;
    end else begin
      usel_req = (g_e & mode[2]) ? src_vap : src_gnd;
      if (g_r | standby)
        ssel_req = (op_rdt & mode[3]) ? src_ua0 : src_vdac;
      else if (g_p)
        ssel_req = mode[1] ? src_vdac : src_vap;
      else
        ssel_req = src_gnd;
    end
  end
  wire s_chg = (ssel != ssel_req);
  wire u_chg = (usel != usel_req);
  wire bbm_idle = ~s_chg & ~u_chg;

  // ======================================================================
  // Next state
  // ======================================================================
  wire rdist_end  = op_rdist & (&scan) & (fail == 8'd1);
  wire ok_vfy     = vfy_en & (fail == 8'd0);
  wire lim        = (pulses == npmax);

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
        else if (op_prog) st_nxt = DECIDE;
        else if (scan_last) st_nxt = DECIDE;
        else st_nxt = (scan[3:0] == 4'hF) ? RSET : RNEXT;
      end
      RNEXT:  st_nxt = RSENSE;
      DECIDE: begin
        if (ok_vfy | lim) st_nxt = IDLE;
        else st_nxt = op_prog ? PSET : EPSET;
      end
      PSET:   if (t_done & bbm_idle) st_nxt = PPULSE;
      PPULSE: if (t_done) st_nxt = vfy_en ? RSET : DECIDE;
      EPSET:  if (t_done & bbm_idle) st_nxt = EPUMP;
      EPUMP:  if (vcmp_q) st_nxt = EPULSE;
              else if (t_done) st_nxt = EDIS;
      EPULSE: if (t_done) st_nxt = EDIS;
      EDIS:   if (t_done) st_nxt = err ? IDLE : (vfy_en ? RSET : DECIDE);
      MSET:   if (t_done & bbm_idle) st_nxt = MPULSE;
      MPULSE: if (t_done) st_nxt = IDLE;
      default: ;  // IDLE, MHOLD
    endcase
    if (wr_q & pf_run) st_nxt = IDLE;           // any register write cancels a prefetch
    if (cmd_start | memw_start | pf_start) st_nxt = BEGIN;
    if (abort) st_nxt = IDLE;
  end

  // timer load value for the state being entered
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

  // ======================================================================
  // Sequential: FSM + datapath
  // ======================================================================
  wire [8:0] scan_sum = {1'b0, scan} + {1'b0, (op_prog ? ispp : 8'd1)};
  wire [7:0] addr_inc = addr + 8'd1;
  wire       fin_memw = (st_nxt == IDLE) & ~idle & op_prog & memop & ~abort;
  wire       addr_step = mem_ld | fin_memw;
  wire       cancel    = abort | (wr_q & pf_run);
  // verify pass (erase) starts here: scan <- region base, fail <- 0
  wire       vstart = op_erase & (((st == BEGIN) & preread) | ((st == EDIS) & t_done & ~err & vfy_en));

  always @(posedge clk) begin
    if ((st_nxt != st) | idle) begin
      th <= tval;
      tl <= 12'd0;
    end else begin
      tl <= tl + 12'd1;
      if (tick & ~t_zero) th <= th - 8'd1;
    end
  end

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

      // ---- command starts
      if (cmd_start | memw_start | pf_start) begin
        op       <= cmd_start ? wdata[4:0] : memw_start ? 5'h02 : 5'h01;
        memop    <= ~cmd_start;
        pf_valid <= 1'b0;
      end
      if (cmd_start | memw_start) err <= 1'b0;
      if (cmd_rej | memw_rej) err <= 1'b1;

      // ---- register writes
      if (w_addr & ~busy) addr <= wdata;
      if ((w_data & ~busy) | (w_mem & mem_wr_ok)) data <= wdata;

      // ---- FSM datapath (suppressed when the operation is cancelled)
      if (!cancel) case (st)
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
          scan   <= scan_sum[8] ? 8'hFF : scan_sum[7:0];
        end
        EPUMP: if (~vcmp_q & t_done) err <= 1'b1;   // pump timeout
        EPULSE: if (t_done) pulses <= pulses + 5'd1;
        default: ;
      endcase
      if (vstart & ~cancel) begin
        scan <= addr & ~rmask;
        fail <= 8'd0;
      end

      // ---- ADDR stepping (MEM window)
      if (addr_step) addr <= addr_inc;

      // ---- invalidation of read standby / prefetch (last: wins over sets)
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

  // ======================================================================
  // Output stage
  // ======================================================================
  // registered enables (computed from the next state: glitch free)
  wire n_m  = (st_nxt == MSET) | (st_nxt == MPULSE) | (st_nxt == MHOLD);
  wire n_mf = (st_nxt == MPULSE) | (st_nxt == MHOLD);
  wire m_rden_ok = man_ctl[1] & ~(|man_prg);
  wire m_prg_ok  = ~man_ctl[0] & ~man_ctl[1];
  wire m_pen_ok  = man_ctl[2] & ~man_wl[4];

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      o_rden <= 1'b0;
      o_prg  <= 1'b0;
      o_pen  <= 1'b0;
      vcmp_s <= 2'b00;
    end else begin
      o_rden <= (st_nxt == RSENSE) | (n_m & m_rden_ok);
      o_prg  <= ((st_nxt == PPULSE) | (n_mf & m_prg_ok)) & ~wp;
      o_pen  <= ((st_nxt == EPUMP) | (st_nxt == EPULSE) | (n_mf & m_pen_ok)) & ~wp;
      vcmp_s <= {vcmp_s[0], vcmp};
    end
  end

  // SSEL / USEL with break-before-make (>= 2 all-zero clocks between selections)
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      ssel <= 4'b0000;   // all switches open; idle (GND) follows after the break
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

  // row / column / CG selection
  wire       sel_scan = op_erase & g_r;
  wire [7:0] a_sel    = sel_scan ? scan : addr;
  wire       a_on     = g_r | g_p;
  wire       cg_on    = g_r | g_p | g_e | standby;
  wire       r_sec    = g_e & (op == 5'h04);
  wire       r_chip   = g_e & (op == 5'h05);

  wire [3:0] row_f = g_m ? man_wl[3:0] : a_sel[7:4];
  wire       wl_on = g_m ? man_wl[4]   : a_on;
  wire [3:0] col_f = g_m ? man_cs[3:0] : a_sel[3:0];
  wire       cs_on = g_m ? man_cs[4]   : a_on;

  genvar gi;
  generate
    for (gi = 0; gi < 16; gi = gi + 1) begin : g_dec
      localparam [3:0] IDX = gi;
      wire man_cg = (gi < 8) ? man_cgs0[gi%8] : man_cgs1[gi%8];
      assign wl[gi]  = wl_on & (row_f == IDX);
      assign cs[gi]  = cs_on & (col_f == IDX);
      assign cgs[gi] = g_m ? man_cg :
                       (cg_on & ((a_sel[7:4] == IDX) | r_chip |
                                 (r_sec & (a_sel[7:6] == IDX[3:2]))));
    end
  endgenerate

  assign prg   = {8{o_prg}} & (g_m ? man_prg : fail);
  assign rden  = o_rden;
  assign iognd = g_m ? man_ctl[0] : ~a_on;
  assign pen   = o_pen;
  assign pdis  = ~o_pen | (g_m & man_ctl[3]);
  assign iref  = sense[3:0];
  assign clmp  = sense[5:4];

  // analog test bus: [3:0] 0 off, 1..8 IO0..7, 9 VDAC; [4] keep during auto ops
  wire at_en = atest_r[4] | idle | g_m;
  generate
    for (gi = 0; gi < 9; gi = gi + 1) begin : g_at
      localparam [3:0] CODE = gi + 1;
      assign atest[gi] = at_en & (atest_r[3:0] == CODE);
    end
  endgenerate

  // sigma-delta DAC
  reg [7:0] dac_code;
  always @(*) begin
    if (g_m) dac_code = man_dac;
    else if (g_e) dac_code = verase;
    else if (g_p) dac_code = scan;
    else if (g_r & op_prog) dac_code = vpv;
    else if (g_r & op_erase) dac_code = vev;
    else dac_code = vread;
  end

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      acc  <= 8'd0;
      dacd <= 1'b0;
    end else begin
      {dacd, acc} <= {1'b0, acc} + {1'b0, dac_code};
    end
  end

  // pump clock: f = clk / (2*(PUMP[3:0]+1)), gated (low) when off / regulated
  wire pclk_en = o_pen & (~g_m | man_ctl[4]) & ~(pump[4] & vcmp_q);
  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      pdiv <= 4'd0;
      pclk <= 1'b0;
    end else if (pdiv == 4'd0) begin
      pdiv <= pump[3:0];
      pclk <= pclk_en & ~pclk;
    end else begin
      pdiv <= pdiv - 4'd1;
    end
  end

  // ======================================================================
  // Register read mux / debug mux
  // ======================================================================
  wire [7:0] status = {3'b000, o_pen, vcmp_q, wp, err, busy};
  reg  [7:0] rd;
  always @(*) begin
    case (ptr)
      6'h00: rd = 8'hF1;
      6'h01: rd = status;
      6'h02: rd = {3'b000, op};
      6'h03: rd = addr;
      6'h04: rd = data;
      6'h05: rd = data;
      6'h06: rd = {3'b000, pulses};
      6'h07: rd = fail;
      6'h08: rd = vread;
      6'h09: rd = vpv;
      6'h0A: rd = vev;
      6'h0B: rd = vprog;
      6'h0C: rd = verase;
      6'h0D: rd = ispp;
      6'h0E: rd = tprog;
      6'h0F: rd = terase;
      6'h10: rd = npulse;
      6'h11: rd = {2'b00, sense};
      6'h12: rd = tsense;
      6'h13: rd = tcg;
      6'h14: rd = {3'b000, pump};
      6'h15: rd = {3'b000, mode};
      6'h16: rd = {3'b000, atest_r};
      6'h17: rd = {5'b00000, dbg_sel};
      6'h18: rd = repeat_n;
      6'h20: rd = {2'b00, man_wl[4], 1'b0, man_wl[3:0]};
      6'h21: rd = man_cgs0;
      6'h22: rd = man_cgs1;
      6'h23: rd = {man_cs[4], 3'b000, man_cs[3:0]};
      6'h24: rd = man_prg;
      6'h25: rd = man_src;
      6'h26: rd = {3'b000, man_ctl};
      6'h27: rd = man_dac;
      6'h28: rd = dout;
      default: rd = 8'h00;
    endcase
  end
  assign rdata = rd;

  always @(*) begin
    case (dbg_sel)
      3'd0: dbg = {busy, err, vcmp_q, o_pen, o_rden, |prg, wl_on, dacd};
      3'd1: dbg = dout;
      3'd2: dbg = {op[3:0], st};
      3'd3: dbg = addr;
      3'd4: dbg = {usel, ssel};
      3'd5: dbg = dac_code;
      3'd6: dbg = {i2c_dbg, pclk, pdis, pf_valid, biased};
      default: dbg = prg;
    endcase
  end

endmodule
