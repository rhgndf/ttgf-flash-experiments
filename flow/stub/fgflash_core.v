// Blackbox of the fgflash_core analog hard macro (see docs/architecture.md).
//
// This file is the single source of truth for the macro's pin names and
// directions: the hardening flow passes it to Yosys as the macro's blackbox
// (MACROS.fgflash_core.vh) and analog/gen/lef_from_gds.py reads the pin
// directions from it when it writes the macro LEF.
//
// The pins are listed in the order of the macro's top-edge logic pins
// (analog/gen/macro.py and macro_stub.py read them from here).
//
// Do NOT add it to the RTL source list (it would be synthesized as an empty
// module). The behavioural model for simulation is test/fgflash_core_model.v.

`default_nettype none

(* blackbox *)
module fgflash_core (
`ifdef USE_POWER_PINS
    inout  wire        VDPWR,   // 3.3 V
    inout  wire        VAPWR,   // 5.0 V
    inout  wire        VGND,
`endif
    // 3.3 V logic inputs
    input  wire [15:0] WL,     // word line per row, at most one high in read/program
    input  wire [15:0] CGS,    // 1: row CG = VCG_SEL bus, 0: VCG_UNSEL bus
    input  wire [15:0] CS,     // column select in each IO group (one-hot)
    input  wire [15:0] PRG,    // IO line i to VAPWR (program drain)
    input  wire        IOGND,  // pull all IO lines to GND
    input  wire        RDEN,   // sense amp enable
    input  wire [3:0]  IREF,   // sense reference current code
    input  wire [1:0]  CLMP,   // bit-line clamp level
    input  wire [3:0]  SSEL,   // VCG_SEL source (one-hot): GND, VAPWR, VDAC, ua[0]
    input  wire [3:0]  USEL,   // VCG_UNSEL source (one-hot), same encoding
    input  wire        DACD,   // DAC bitstream (VDAC = 5 V x density)
    input  wire        PEN,    // pump enable
    input  wire        PCLK,   // pump clock
    input  wire        PDIS,   // discharge VEE
    input  wire [16:0] ATEST,  // analog test bus: [15:0] IO line i, [16] VDAC
    // 3.3 V logic outputs
    output wire [15:0] DOUT,   // sense amp outputs, 1 = erased (conducting)
    output wire        VCMP,   // continuous comparator: 1 = VEE/4 > VDAC
    // analog, wired to ua[0] / ua[1]
    inout  wire        UA0,    // external CG force
    inout  wire        UA1     // analog test bus
);
endmodule
