/*
 * Copyright (c) 2026 rhgndf
 * SPDX-License-Identifier: Apache-2.0
 *
 * Black-box declaration of the fgflash_core analog hard macro (flash array,
 * level shifters, sense amps, sigma-delta DAC filter, erase charge pump and
 * comparator).  For synthesis only; simulation uses test/fgflash_core_model.v.
 * All digital pins are 3.3 V logic.
 *
 * Same pins as flow/stub/fgflash_core.v, which the hardening flow uses as the
 * macro view.  Do not list this file in info.yaml source_files.
 */
`default_nettype none
/* verilator lint_off DECLFILENAME */
/* verilator lint_off UNUSEDSIGNAL */
/* verilator lint_off UNDRIVEN */

(* blackbox *)
module fgflash_core (
`ifdef USE_POWER_PINS
    inout  wire        VDPWR,   // 3.3 V
    inout  wire        VAPWR,   // 5.0 V
    inout  wire        VGND,
`endif
    input  wire [15:0] WL,     // word line per row, at most one high in read/program
    input  wire [15:0] CGS,    // 1: row CG = VCG_SEL bus, 0: VCG_UNSEL bus
    input  wire [15:0] CS,     // column select in each IO group (one-hot)
    input  wire [7:0]  PRG,    // IO line i to VAPWR (program drain)
    input  wire        IOGND,  // pull all IO lines to GND
    input  wire        RDEN,   // sense amp enable
    input  wire [3:0]  IREF,   // sense reference current code
    input  wire [1:0]  CLMP,   // bit-line clamp level
    input  wire [3:0]  SSEL,   // VCG_SEL source (one-hot): GND, VAPWR, VDAC, ua[0]
    input  wire [3:0]  USEL,   // VCG_UNSEL source (one-hot), same encoding
    input  wire        DACD,   // sigma-delta bitstream (VDAC = 5 V x density)
    input  wire        PEN,    // pump enable
    input  wire        PCLK,   // pump clock
    input  wire        PDIS,   // discharge VEE
    input  wire [8:0]  ATEST,  // analog test bus: [7:0] IO line i, [8] VDAC
    output wire [7:0]  DOUT,   // sense amp outputs, 1 = erased (conducting)
    output wire        VCMP,   // continuous comparator: 1 = VEE/3 > VDAC
    inout  wire        UA0,    // external CG force
    inout  wire        UA1     // analog test bus
);
endmodule
