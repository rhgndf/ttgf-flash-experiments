/*
 * Copyright (c) 2026 rhgndf
 * SPDX-License-Identifier: Apache-2.0
 *
 * fgflash_regs -- configuration and manual registers (write-only latches),
 * register write decode and the I2C read multiplexer.  Register map:
 * docs/registers.md.
 */
`default_nettype none

module fgflash_regs (
    input  wire       rst_n,
    input  wire [4:0] ptr,
    input  wire [7:0] wdata,
    input  wire       wr_q,
    // readable values (flip-flops / live signals)
    input  wire [7:0] status,
    input  wire [7:0] addr,
    input  wire       bank,
    input  wire [7:0] data,
    input  wire [3:0] pulses,
    input  wire [7:0] dout,
    output reg  [7:0] rdata,
    // write strobes for flip-flop registers / actions
    output wire       w_cmd,
    output wire       w_addr,
    output wire       w_data,
    output wire       w_mem,
    output wire       w_bank,
    // configuration
    output wire [7:0] vread,
    output wire [7:0] vvfy,
    output wire [7:0] vprog,
    output wire [7:0] verase,
    output wire [7:0] tpulse,
    output wire [7:0] tread,    // [3:0] sense, [7:4] settle
    output wire [5:0] sense,    // [3:0] IREF, [5:4] CLMP
    output wire [4:0] mode,     // MODE {[7:4] NPULSE, [0] verify}
    output wire [5:0] misc,     // [3:0] ATEST [5:4] PCLK divider
    output wire [6:0] man_ctl,  // [0] IOGND [1] RDEN [2] PEN [3] WL [4] CS [6:5] CGS mode
    output wire [6:0] man_src   // [1:0] SSEL [2] SSEL on, [5:4] USEL [6] USEL on
);

  // one-hot write enables (registers 0x02..0x13)
  wire [19:0] we = {20{wr_q}} & (20'd1 << ptr);
  wire _unused = &{we[1:0], we[7:6], 1'b0};

  assign w_cmd  = we[5'h02];
  assign w_addr = we[5'h03];
  assign w_data = we[5'h04];
  assign w_mem  = we[5'h05];
  assign w_bank = we[5'h13];

  fgflash_lreg #(8, 8'h66) r_vread  (rst_n, we[5'h08], wdata,      vread);
  fgflash_lreg #(8, 8'h80) r_vvfy   (rst_n, we[5'h09], wdata,      vvfy);
  fgflash_lreg #(8, 8'hFF) r_vprog  (rst_n, we[5'h0A], wdata,      vprog);
  fgflash_lreg #(8, 8'h73) r_verase (rst_n, we[5'h0B], wdata,      verase);
  fgflash_lreg #(8, 8'h31) r_tpulse (rst_n, we[5'h0C], wdata,      tpulse);
  fgflash_lreg #(8, 8'h48) r_tread  (rst_n, we[5'h0D], wdata,      tread);
  fgflash_lreg #(6, 6'h37) r_sense  (rst_n, we[5'h0E], wdata[5:0], sense);
  fgflash_lreg #(1, 1'b1)  r_mode0  (rst_n, we[5'h0F], wdata[0],   mode[0]);
  fgflash_lreg #(4, 4'h8)  r_mode1  (rst_n, we[5'h0F], wdata[7:4], mode[4:1]);
  fgflash_lreg #(6, 6'h00) r_misc   (rst_n, we[5'h10], wdata[5:0], misc);
  fgflash_lreg #(7, 7'h01) r_mctl   (rst_n, we[5'h11], wdata[6:0], man_ctl);
  fgflash_lreg #(3, 3'h4)  r_msrc0  (rst_n, we[5'h12], wdata[2:0], man_src[2:0]);
  fgflash_lreg #(3, 3'h4)  r_msrc1  (rst_n, we[5'h12], wdata[6:4], man_src[6:4]);
  assign man_src[3] = 1'b0;

  // configuration and manual registers are write-only (read as 0)
  always @(*) begin
    case (ptr)
      5'h00: rdata = 8'hF1;                   // ID
      5'h01: rdata = status;
      5'h03: rdata = addr;
      5'h04: rdata = data;
      5'h05: rdata = data;                     // MEM (I2C waits until valid)
      5'h06: rdata = {4'b0000, pulses};
      5'h07: rdata = dout;                     // RAW
      5'h13: rdata = {7'b0000000, bank};       // BANK
      default: rdata = 8'h00;
    endcase
  end

endmodule
