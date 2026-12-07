/*
 * Copyright (c) 2026 rhgndf
 * SPDX-License-Identifier: Apache-2.0
 *
 * Behavioural simulation model of the fgflash_core analog macro.
 * NOT synthesizable.  Units: time in ns, voltages in mV.
 *
 * - 16 rows x 256 columns = 4096 cells, each with a real threshold voltage.
 *   16 IO groups of 16 columns; IO g, column-in-group c -> column 16g+c.
 *   (The controller maps byte A of bank b to row A[7:4], c = A[3:0],
 *   bit i -> IO 8b+i.)
 * - VDAC: RC filter (tau 3 us) of DACD x 5 V.
 * - Read: DOUT[i] = 1 when VCG(row) > Vth (cell conducts = erased), valid
 *   200 ns after RDEN rises (X before), 0 while RDEN = 0.
 * - Program (CHE): PRG[i] & WL & CS & IOGND=0: Vth rises towards VCG - 1 V
 *   with a per-cell time constant (1.5..2.5 us).
 * - Pump: each PCLK rising edge with PEN=1 moves VEE 2 % towards 14 V; VEE
 *   leaks (tau 100 us), PDIS discharges it (tau 300 ns).
 *   VCMP = (VEE/4 > VDAC), continuous.
 * - Erase (FN): field E = VEE - 0.8 * VCG(row); for E > 6.5 V the row's cells
 *   relax towards their erased level (0.5..0.8 V) with
 *   tau = 100 us * 2^((8 V - E) / 0.4 V) (per-cell factor 0.7..1.3).
 * - Rule checks (counted in `violations`, reported with $error):
 *   SSEL/USEL one-hot-or-zero and break-before-make (zero for >= bbm_min_ns),
 *   PRG only with IOGND=0 & RDEN=0, at most one WL/CS while RDEN or PRG,
 *   PEN/PCLK only with all WL=0, PDIS=1 whenever PEN=0.
 */
`timescale 1ns / 1ps
`default_nettype none

module fgflash_core (
`ifdef USE_POWER_PINS
    inout  wire        VDPWR,
    inout  wire        VAPWR,
    inout  wire        VGND,
`endif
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
    output reg  [15:0] DOUT,
    output reg         VCMP,
    inout  wire        UA0,
    inout  wire        UA1
);

  localparam real DT = 5.0;   // integration step (ns)

  // ---------------------------------------------------------------- state
  real    vth [0:4095];
  real    xer [0:15];         // pending erase exposure per row
  real    vdac, vee, vsel, vunsel, ua0_mv, bbm_min_ns;
  real    rden_t, ssel_zero_t, usel_zero_t;
  integer violations, check_en;
  integer pclk_edges;         // PCLK rising edges with PEN=1
  integer prg_pulses;         // rising edges of |PRG
  reg [3:0] ssel_last_nz, usel_last_nz, ssel_p, usel_p;
  reg       prg_any_p;
  integer   i, r, ci;
  integer   n_wl, n_cs, row_wl, col_cs, k_sel;   // WL / CS decode
  real      vcg, vsat, xs, xu, x;
  reg       pending;

  function integer hash(input integer a, input integer salt);
    integer h;
    begin
      h = a * 1103515245 + salt * 12345 + 1013904223;
      h = h ^ (h >>> 13);
      h = h * 1664525 + 7;
      h = h ^ (h >>> 9);
      if (h < 0) h = -h;
      hash = h % 1000;
    end
  endfunction

  function real verased(input integer idx);
    verased = 500.0 + 0.3 * hash(idx, 2);            // 0.5 .. 0.8 V
  endfunction

  function real tau_prog(input integer idx);
    tau_prog = 1500.0 + 1.0 * hash(idx, 3);          // 1.5 .. 2.5 us
  endfunction

  function real kerase(input integer idx);
    kerase = 0.7 + 0.0006 * hash(idx, 4);            // 0.7 .. 1.3
  endfunction

  function real src_v(input [3:0] s, input real prev);
    case (s)
      4'b0001: src_v = 0.0;
      4'b0010: src_v = 5000.0;
      4'b0100: src_v = vdac;
      4'b1000: src_v = ua0_mv;
      default: src_v = prev;     // floating (or illegal): keep
    endcase
  endfunction

  // erase exposure per step of a row whose CG is at vcg (0 below 6.5 V field)
  function real exposure(input real vcg_mv);
    real ef;
    begin
      ef = vee - 0.8 * vcg_mv;
      exposure = (ef > 6500.0) ? DT / (100000.0 * $pow(2.0, (8000.0 - ef) / 400.0)) : 0.0;
    end
  endfunction

  function integer onehot0(input [15:0] v);
    onehot0 = ((v & (v - 16'd1)) == 16'd0);
  endfunction

  task violation(input [8*64-1:0] msg);
    begin
      violations = violations + 1;
      $error("fgflash_core model rule violation @%0t ns: %0s", $realtime, msg);
    end
  endtask

  // apply pending erase exposure of all rows to the cells
  task flush_erase;
    integer rr, ii;
    begin
      for (rr = 0; rr < 16; rr = rr + 1) begin
        if (xer[rr] > 0.0) begin
          for (ii = rr * 256; ii < rr * 256 + 256; ii = ii + 1)
            vth[ii] = verased(ii) + (vth[ii] - verased(ii)) * $exp(-xer[rr] / kerase(ii));
          xer[rr] = 0.0;
        end
      end
      pending = 1'b0;
    end
  endtask

  // fresh (erased) array; also triggered from the testbench via `reinit`
  reg reinit;
  task init_cells;
    integer k;
    begin
      for (k = 0; k < 4096; k = k + 1) vth[k] = 800.0 + 0.4 * hash(k, 1);  // 0.8 .. 1.2 V
      for (k = 0; k < 16; k = k + 1) xer[k] = 0.0;
      pending = 1'b0;
    end
  endtask
  always @(posedge reinit) init_cells;

  initial begin
    reinit = 1'b0;
    init_cells;
    vdac = 0.0; vee = 0.0; vsel = 0.0; vunsel = 0.0; ua0_mv = 0.0;
    bbm_min_ns = 30.0;
    rden_t = 0.0; ssel_zero_t = 0.0; usel_zero_t = 0.0;
    violations = 0; check_en = 0; pclk_edges = 0; prg_pulses = 0;
    ssel_last_nz = 4'b0001; usel_last_nz = 4'b0001; ssel_p = 4'b0001; usel_p = 4'b0001;
    prg_any_p = 1'b0;
    n_wl = 0; row_wl = 0; n_cs = 0; col_cs = 0;
    DOUT = 16'h0000; VCMP = 1'b0;
  end

  // ---------------------------------------------------------------- pump clock
  always @(posedge PCLK) begin
    if (PEN === 1'b1) begin
      pclk_edges = pclk_edges + 1;
      if (PDIS !== 1'b1) vee = vee + (14000.0 - vee) * 0.02;
    end
  end

  always @(posedge RDEN) rden_t = $realtime;

  // ---------------------------------------------------------------- selection
  always @(WL or CS) begin
    n_wl = 0; row_wl = 0; n_cs = 0; col_cs = 0;
    for (k_sel = 0; k_sel < 16; k_sel = k_sel + 1) begin
      if (WL[k_sel] === 1'b1) begin n_wl = n_wl + 1; row_wl = k_sel; end
      if (CS[k_sel] === 1'b1) begin n_cs = n_cs + 1; col_cs = k_sel; end
    end
  end

  // ---------------------------------------------------------------- main integration loop
  initial begin
    #2.5;
    forever begin
      #(DT);
      // ---- analog nodes
      vdac = vdac + (((DACD === 1'b1) ? 5000.0 : 0.0) - vdac) * DT / 3000.0;
      if (PDIS === 1'b1) vee = vee - vee * DT / 300.0;
      else vee = vee - vee * DT / 100000.0;
      VCMP = (vee / 4.0 > vdac);
      vsel   = src_v(SSEL, vsel);
      vunsel = src_v(USEL, vunsel);

      // ---- erase exposure
      if (vee > 6000.0) begin
        xs = exposure(vsel);
        xu = exposure(vunsel);
        for (r = 0; r < 16; r = r + 1) begin
          x = (CGS[r] === 1'b1) ? xs : xu;
          if (x > 0.0) begin
            xer[r] = xer[r] + x;
            pending = 1'b1;
          end
        end
      end else if (pending) begin
        flush_erase;
      end

      // ---- program
      if ((|PRG) === 1'b1 && n_wl == 1 && n_cs == 1 && IOGND === 1'b0) begin
        if (pending) flush_erase;
        vcg = (CGS[row_wl] === 1'b1) ? vsel : vunsel;
        vsat = vcg - 1000.0;
        for (i = 0; i < 16; i = i + 1) begin
          if (PRG[i] === 1'b1) begin
            ci = row_wl * 256 + i * 16 + col_cs;
            if (vsat > vth[ci]) vth[ci] = vth[ci] + (vsat - vth[ci]) * DT / tau_prog(ci);
          end
        end
      end
      if (((|PRG) === 1'b1) && !prg_any_p) prg_pulses = prg_pulses + 1;
      prg_any_p = ((|PRG) === 1'b1);

      // ---- read
      if (RDEN !== 1'b1) begin
        DOUT = 16'h0000;
      end else if ($realtime - rden_t < 200.0) begin
        DOUT = 16'hxxxx;
      end else if (n_wl != 1 || n_cs != 1) begin
        DOUT = 16'h0000;
      end else begin
        if (pending) flush_erase;
        vcg = (CGS[row_wl] === 1'b1) ? vsel : vunsel;
        for (i = 0; i < 16; i = i + 1) DOUT[i] = (vcg > vth[row_wl * 256 + i * 16 + col_cs]);
      end

      // ---- rule checks
      if (check_en != 0) begin
        if (!onehot0({12'd0, SSEL})) violation("SSEL not one-hot");
        if (!onehot0({12'd0, USEL})) violation("USEL not one-hot");
        if (SSEL != 4'd0 && ssel_p != 4'd0 && SSEL != ssel_p) violation("SSEL changed without break");
        if (USEL != 4'd0 && usel_p != 4'd0 && USEL != usel_p) violation("USEL changed without break");
        if (SSEL != 4'd0) begin
          if (ssel_p == 4'd0 && SSEL != ssel_last_nz && $realtime - ssel_zero_t < bbm_min_ns)
            violation("SSEL break-before-make");
          ssel_last_nz = SSEL;
        end else if (ssel_p != 4'd0) ssel_zero_t = $realtime;
        if (USEL != 4'd0) begin
          if (usel_p == 4'd0 && USEL != usel_last_nz && $realtime - usel_zero_t < bbm_min_ns)
            violation("USEL break-before-make");
          usel_last_nz = USEL;
        end else if (usel_p != 4'd0) usel_zero_t = $realtime;
        if ((|PRG) && (IOGND || RDEN)) violation("PRG while IOGND or RDEN");
        if ((RDEN || (|PRG)) && (n_wl > 1 || n_cs > 1)) violation("more than one WL/CS active");
        if ((PEN || PCLK) && n_wl != 0) violation("PEN/PCLK while a WL is on");
        if (!PEN && !PDIS) violation("PDIS=0 while PEN=0");
        if (^{WL, CGS, CS, PRG, IOGND, RDEN, SSEL, USEL, DACD, PEN, PCLK, PDIS, ATEST} === 1'bx)
          violation("X on a macro input");
      end
      ssel_p = SSEL;
      usel_p = USEL;
    end
  end

  wire prg_any = |PRG;        // for the testbench (edge triggers on a 1-bit net)
  wire _unused = &{IREF, CLMP, ATEST, UA0, UA1, 1'b0};

endmodule
