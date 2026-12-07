/*
 * Stub top level for exercising the hardening flow before the real
 * controller (src/project.v, src/fgflash_ctrl.v) exists. Same ports and the
 * same macro instances (banks u_core0, u_core1) as the real design.
 *
 * A 96-bit shift register (12 x 8 bit, loaded from ui_in on uio_in[0]) drives
 * the 85 inputs of both macros; a small counter makes PCLK/DACD. DOUT/VCMP of
 * the bank picked by sr[87] go out on uo_out/uio_out.
 *
 * SPDX-License-Identifier: Apache-2.0
 */

`default_nettype none

module tt_um_rhgndf_fgflash (
`ifdef USE_POWER_PINS
    inout  wire       VGND,
    inout  wire       VDPWR,    // 3.3 V
    inout  wire       VAPWR,    // 5.0 V
`endif
    input  wire [7:0] ui_in,
    output wire [7:0] uo_out,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    inout  wire [7:0] ua,       // ua[0] = UA0, ua[1] = UA1, ua[7:2] unused
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);

  reg [95:0] sr;
  reg [7:0]  cnt;
  reg [7:0]  dout_q;
  reg        vcmp_q;

  wire [7:0] dout;
  wire       vcmp;

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      sr     <= 96'd0;
      cnt    <= 8'd0;
      dout_q <= 8'd0;
      vcmp_q <= 1'b0;
    end else begin
      if (uio_in[0]) sr <= {sr[87:0], ui_in};
      cnt    <= cnt + {7'd0, uio_in[1]};
      dout_q <= dout;
      vcmp_q <= vcmp;
    end
  end

  wire [7:0] dout0, dout1;
  wire       vcmp0, vcmp1;
  assign dout = sr[87] ? dout1 : dout0;
  assign vcmp = sr[87] ? vcmp1 : vcmp0;

  fgflash_core u_core0 (
`ifdef USE_POWER_PINS
      .VDPWR(VDPWR),
      .VAPWR(VAPWR),
      .VGND (VGND),
`endif
      .WL   (sr[15:0]),
      .CGS  (sr[31:16]),
      .CS   (sr[47:32]),
      .PRG  (sr[55:48]),
      .IOGND(sr[56]),
      .RDEN (sr[57]),
      .IREF (sr[61:58]),
      .CLMP (sr[63:62]),
      .SSEL (sr[67:64]),
      .USEL (sr[71:68]),
      .DACD (cnt[0] ^ sr[72]),
      .PEN  (sr[73]),
      .PCLK (cnt[sr[76:74]]),
      .PDIS (sr[77]),
      .ATEST(sr[86:78]),
      .DOUT (dout0),
      .VCMP (vcmp0),
      .UA0  (ua[0]),
      .UA1  (ua[1])
  );

  fgflash_core u_core1 (
`ifdef USE_POWER_PINS
      .VDPWR(VDPWR),
      .VAPWR(VAPWR),
      .VGND (VGND),
`endif
      .WL   (sr[15:0]),
      .CGS  (sr[31:16]),
      .CS   (sr[47:32]),
      .PRG  (sr[55:48]),
      .IOGND(sr[56]),
      .RDEN (sr[57]),
      .IREF (sr[61:58]),
      .CLMP (sr[63:62]),
      .SSEL (sr[67:64]),
      .USEL (sr[71:68]),
      .DACD (cnt[0] ^ sr[72]),
      .PEN  (sr[73]),
      .PCLK (cnt[sr[76:74]]),
      .PDIS (sr[77]),
      .ATEST(sr[86:78]),
      .DOUT (dout1),
      .VCMP (vcmp1),
      .UA0  (ua[0]),
      .UA1  (ua[1])
  );

  assign uo_out  = dout_q;
  assign uio_out = {vcmp_q, sr[95:89]};
  assign uio_oe  = {1'b1, 7'b0};

  wire _unused = &{ena, uio_in[7:2], sr[88], 1'b0};

endmodule
