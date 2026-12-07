/*
 * Copyright (c) 2026 rhgndf
 * SPDX-License-Identifier: Apache-2.0
 *
 * fgflash_regs -- configuration / manual registers (latches), register write
 * decode and the I2C read multiplexer.  Register map: docs/registers.md.
 */
`default_nettype none

module fgflash_regs (
    input  wire        rst_n,
    input  wire [5:0]  ptr,
    input  wire [7:0]  wdata,
    input  wire        wr_q,
    // values held elsewhere (flip-flops / live signals)
    input  wire [7:0]  status,
    input  wire [4:0]  op,
    input  wire [7:0]  addr,
    input  wire [7:0]  data,
    input  wire [4:0]  pulses,
    input  wire [7:0]  fail,
    input  wire [7:0]  dout,
    output reg  [7:0]  rdata,
    // write strobes for flip-flop registers / actions
    output wire        w_cmd,
    output wire        w_addr,
    output wire        w_data,
    output wire        w_mem,
    output wire        w_vread,
    output wire        w_mode,
    // configuration
    output wire [7:0]  vread,
    output wire [7:0]  vpv,
    output wire [7:0]  vev,
    output wire [7:0]  vprog,
    output wire [7:0]  verase,
    output wire [7:0]  ispp,
    output wire [7:0]  tprog,
    output wire [7:0]  terase,
    output wire [7:0]  npulse,
    output wire [5:0]  sense,
    output wire [7:0]  tsense,
    output wire [7:0]  tcg,
    output wire [4:0]  pump,     // [3:0] divider, [4] regulate
    output wire [4:0]  mode,
    output wire [4:0]  atest,
    output wire [1:0]  dbg_sel,
    output wire [7:0]  repeat_n,
    // manual
    output wire [4:0]  man_wl,   // [3:0] row, [4] WL on (register bit 5)
    output wire [15:0] man_cgs,
    output wire [4:0]  man_cs,   // [3:0] column, [4] CS on (register bit 7)
    output wire [7:0]  man_prg,
    output wire [7:0]  man_src,
    output wire [4:0]  man_ctl,
    output wire [7:0]  man_dac
);

  // one-hot write enables (registers 0x00..0x27)
  wire [39:0] we = {40{wr_q}} & (40'd1 << ptr);
  wire _unused = &{we[1:0], we[7:6], we[31:25], 1'b0};

  assign w_cmd   = we[6'h02];
  assign w_addr  = we[6'h03];
  assign w_data  = we[6'h04];
  assign w_mem   = we[6'h05];
  assign w_vread = we[6'h08];
  assign w_mode  = we[6'h15];

  fgflash_lreg #(8, 8'h66) r_vread  (rst_n, we[6'h08], wdata,      vread);
  fgflash_lreg #(8, 8'h80) r_vpv    (rst_n, we[6'h09], wdata,      vpv);
  fgflash_lreg #(8, 8'h4D) r_vev    (rst_n, we[6'h0A], wdata,      vev);
  fgflash_lreg #(8, 8'hFF) r_vprog  (rst_n, we[6'h0B], wdata,      vprog);
  fgflash_lreg #(8, 8'h9A) r_verase (rst_n, we[6'h0C], wdata,      verase);
  fgflash_lreg #(8, 8'h00) r_ispp   (rst_n, we[6'h0D], wdata,      ispp);
  fgflash_lreg #(8, 8'h31) r_tprog  (rst_n, we[6'h0E], wdata,      tprog);
  fgflash_lreg #(8, 8'hC9) r_terase (rst_n, we[6'h0F], wdata,      terase);
  fgflash_lreg #(8, 8'h08) r_npulse (rst_n, we[6'h10], wdata,      npulse);
  fgflash_lreg #(6, 6'h37) r_sense  (rst_n, we[6'h11], wdata[5:0], sense);
  fgflash_lreg #(8, 8'h20) r_tsense (rst_n, we[6'h12], wdata,      tsense);
  fgflash_lreg #(8, 8'h40) r_tcg    (rst_n, we[6'h13], wdata,      tcg);
  fgflash_lreg #(5, 5'h13) r_pump   (rst_n, we[6'h14], wdata[4:0], pump);
  fgflash_lreg #(5, 5'h07) r_mode   (rst_n, we[6'h15], wdata[4:0], mode);
  fgflash_lreg #(5, 5'h00) r_atest  (rst_n, we[6'h16], wdata[4:0], atest);
  fgflash_lreg #(2, 2'h0)  r_dbg    (rst_n, we[6'h17], wdata[1:0], dbg_sel);
  fgflash_lreg #(8, 8'h00) r_repeat (rst_n, we[6'h18], wdata,      repeat_n);

  fgflash_lreg #(5, 5'h00) r_man_wl  (rst_n, we[6'h20], {wdata[5], wdata[3:0]}, man_wl);
  fgflash_lreg #(8, 8'h00) r_man_cg0 (rst_n, we[6'h21], wdata, man_cgs[7:0]);
  fgflash_lreg #(8, 8'h00) r_man_cg1 (rst_n, we[6'h22], wdata, man_cgs[15:8]);
  fgflash_lreg #(5, 5'h00) r_man_cs  (rst_n, we[6'h23], {wdata[7], wdata[3:0]}, man_cs);
  fgflash_lreg #(8, 8'h00) r_man_prg (rst_n, we[6'h24], wdata, man_prg);
  fgflash_lreg #(8, 8'h11) r_man_src (rst_n, we[6'h25], wdata, man_src);
  fgflash_lreg #(5, 5'h09) r_man_ctl (rst_n, we[6'h26], wdata[4:0], man_ctl);
  fgflash_lreg #(8, 8'h00) r_man_dac (rst_n, we[6'h27], wdata, man_dac);

  always @(*) begin
    case (ptr)
      6'h00: rdata = 8'hF1;                       // ID
      6'h01: rdata = status;
      6'h02: rdata = {3'b000, op};                 // last command
      6'h03: rdata = addr;
      6'h04: rdata = data;
      6'h05: rdata = data;                         // MEM (I2C waits until valid)
      6'h06: rdata = {3'b000, pulses};
      6'h07: rdata = fail;
      6'h08: rdata = vread;
      6'h09: rdata = vpv;
      6'h0A: rdata = vev;
      6'h0B: rdata = vprog;
      6'h0C: rdata = verase;
      6'h0D: rdata = ispp;
      6'h0E: rdata = tprog;
      6'h0F: rdata = terase;
      6'h10: rdata = npulse;
      6'h11: rdata = {2'b00, sense};
      6'h12: rdata = tsense;
      6'h13: rdata = tcg;
      6'h14: rdata = {3'b000, pump};
      6'h15: rdata = {3'b000, mode};
      6'h16: rdata = {3'b000, atest};
      6'h17: rdata = {6'b000000, dbg_sel};
      6'h18: rdata = repeat_n;
      6'h20: rdata = {2'b00, man_wl[4], 1'b0, man_wl[3:0]};
      6'h21: rdata = man_cgs[7:0];
      6'h22: rdata = man_cgs[15:8];
      6'h23: rdata = {man_cs[4], 3'b000, man_cs[3:0]};
      6'h24: rdata = man_prg;
      6'h25: rdata = man_src;
      6'h26: rdata = {3'b000, man_ctl};
      6'h27: rdata = man_dac;
      6'h28: rdata = dout;                         // RAW
      default: rdata = 8'h00;
    endcase
  end

endmodule
