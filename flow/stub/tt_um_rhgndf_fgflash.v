/*
 * Stub top level for exercising the hardening flow before the real
 * controller (src/project.v, src/fgflash_ctrl.v) exists. Same ports and the
 * same macro instance (u_core) as the real design.
 *
 * A 112-bit shift register (14 x 8 bit, loaded from ui_in on uio_in[0]) drives
 * the 101 macro inputs; a small counter makes PCLK/DACD. One half of DOUT
 * (picked by sr[103]) and VCMP go out on uo_out/uio_out.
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

  reg [111:0] sr;
  reg [7:0]  cnt;
  reg [15:0] dout_q;
  reg        vcmp_q;

  wire [15:0] dout;
  wire       vcmp;

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      sr     <= 112'd0;
      cnt    <= 8'd0;
      dout_q <= 16'd0;
      vcmp_q <= 1'b0;
    end else begin
      if (uio_in[0]) sr <= {sr[103:0], ui_in};
      cnt    <= cnt + {7'd0, uio_in[1]};
      dout_q <= dout;
      vcmp_q <= vcmp;
    end
  end

  fgflash_core u_core (
`ifdef USE_POWER_PINS
      .VDPWR(VDPWR),
      .VAPWR(VAPWR),
      .VGND (VGND),
`endif
      .WL   (sr[15:0]),
      .CGS  (sr[31:16]),
      .CS   (sr[47:32]),
      .PRG  (sr[63:48]),
      .IOGND(sr[64]),
      .RDEN (sr[65]),
      .IREF (sr[69:66]),
      .CLMP (sr[71:70]),
      .SSEL (sr[75:72]),
      .USEL (sr[79:76]),
      .DACD (cnt[0] ^ sr[80]),
      .PEN  (sr[81]),
      .PCLK (cnt[sr[84:82]]),
      .PDIS (sr[85]),
      .ATEST(sr[102:86]),
      .DOUT (dout),
      .VCMP (vcmp),
      .UA0  (ua[0]),
      .UA1  (ua[1])
  );

  assign uo_out  = sr[103] ? dout_q[15:8] : dout_q[7:0];
  assign uio_out = {vcmp_q, sr[110:104]};
  assign uio_oe  = {1'b1, 7'b0};

  wire _unused = &{ena, uio_in[7:2], sr[111], 1'b0};

endmodule
