// Blackbox of the fgflash_core analog hard macro (see docs/architecture.md).
//
// This file is the single source of truth for the macro's pin names and
// directions: the hardening flow passes it to Yosys as the macro's blackbox
// (MACROS.fgflash_core.vh) and analog/gen/lef_from_gds.py reads the pin
// directions from it when it writes the macro LEF.
//
// Do NOT add it to the RTL source list (it would be synthesized as an empty
// module). Behavioural models for simulation belong in test/.

`default_nettype none

(* blackbox *)
module fgflash_core (
`ifdef USE_POWER_PINS
    inout  wire        VDPWR,   // 3.3 V
    inout  wire        VAPWR,   // 5.0 V
    inout  wire        VGND,
`endif
    // 3.3 V logic inputs
    input  wire [15:0] WL,
    input  wire [15:0] CGS,
    input  wire [15:0] CS,
    input  wire [15:0] PRG,
    input  wire        IOGND,
    input  wire        RDEN,
    input  wire [3:0]  IREF,
    input  wire [1:0]  CLMP,
    input  wire [3:0]  SSEL,
    input  wire [3:0]  USEL,
    input  wire        DACD,
    input  wire        PEN,
    input  wire        PCLK,
    input  wire        PDIS,
    input  wire [16:0] ATEST,
    // 3.3 V logic outputs
    output wire [15:0] DOUT,
    output wire        VCMP,
    // analog, wired to ua[0] / ua[1]
    inout  wire        UA0,
    inout  wire        UA1
);
endmodule
