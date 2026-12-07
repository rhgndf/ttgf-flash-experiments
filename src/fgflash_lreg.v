/*
 * Copyright (c) 2026 rhgndf
 * SPDX-License-Identifier: Apache-2.0
 *
 * fgflash_lreg -- configuration register built from transparent latches.
 *
 * Used for the configuration/manual registers only (never written by the
 * controller itself) to save area: a GF180 latch (latrnq/latsnq ~46 um^2)
 * replaces a DFF + enable mux (~100 um^2).
 *
 * Timing contract (guaranteed by fgflash_i2c): `en` is the AND of a one-clock
 * strobe from a flip-flop and a decode of a pointer that is stable for many
 * clocks before and after the strobe; `d` is likewise stable.  The latch is
 * therefore transparent for exactly one clock cycle with a constant input.
 */
`default_nettype none

module fgflash_lreg #(
    parameter         W   = 8,
    parameter [W-1:0] RST = {W{1'b0}}
) (
    input  wire         rst_n,
    input  wire         en,
    input  wire [W-1:0] d,
    output reg  [W-1:0] q
);
  /* verilator lint_off LATCH */
  always @(*) begin
    if (!rst_n) q = RST;
    else if (en) q = d;
  end
  /* verilator lint_on LATCH */
endmodule
