/*
 * Copyright (c) 2026 rhgndf
 * SPDX-License-Identifier: Apache-2.0
 *
 * fgflash_i2c -- small I2C slave with register-pointer protocol.
 *
 *   S <addr|W> PTR [data ...] P          write registers PTR, PTR+1, ...
 *   S <addr|W> PTR Sr <addr|R> [data...] P   read registers PTR, PTR+1, ...
 *
 * - SCL/SDA: 2-FF synchronizer + one extra stage; the filtered level only
 *   changes when two consecutive synchronized samples agree (rejects 1-clock
 *   spikes).  Latency pin -> action is 3..4 clocks.
 * - Open drain: scl_oe / sda_oe = 1 pulls the line low.
 * - The pointer auto-increments after every data byte, except when it points
 *   at MEM_PTR (memory window): then it stays so bursts stream memory.
 * - Clock stretching: a read of MEM_PTR while mem_rd_rdy=0, or a write of
 *   MEM_PTR while mem_wr_rdy=0, holds SCL low (after the ACK bit for reads,
 *   before the ACK bit for writes) until the controller is ready.  SCL is
 *   released only after the SDA line has been seen at the driven level, so
 *   the data setup time is guaranteed whatever the bus rise time.
 * - Writes: wr_q is a one-clock strobe, the data is `wdata`, the register is
 *   `ptr`.  `ptr` and `wdata` are stable for many clocks around wr_q, so wr_q
 *   can directly enable latches.
 */
`default_nettype none

module fgflash_i2c #(
    parameter [6:0] ADDR    = 7'h20,
    parameter [5:0] MEM_PTR = 6'h05
) (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       scl_i,
    input  wire       sda_i,
    output reg        scl_oe,
    output reg        sda_oe,
    output reg  [5:0] ptr,
    output wire [7:0] wdata,
    output reg        wr_q,
    input  wire [7:0] rdata,
    output wire       rd_ld,       // a byte was taken from rdata (ptr still old)
    input  wire       mem_rd_rdy,
    input  wire       mem_wr_rdy,
    output wire       mem_rd_wait, // stretching, waiting for MEM read data
    output wire [3:0] dbg
);

  // ---------------------------------------------------------------- input sync
  reg [2:0] scl_s, sda_s;
  reg       scl_f, sda_f;
  wire      scl_n = (scl_s[2] == scl_s[1]) ? scl_s[1] : scl_f;
  wire      sda_n = (sda_s[2] == sda_s[1]) ? sda_s[1] : sda_f;

  always @(posedge clk) begin
    scl_s <= {scl_s[1:0], scl_i};
    sda_s <= {sda_s[1:0], sda_i};
    scl_f <= scl_n;
    sda_f <= sda_n;
  end

  wire scl_rise = ~scl_f & scl_n;
  wire scl_fall = scl_f & ~scl_n;
  wire start    = scl_f & scl_n & sda_f & ~sda_n;
  wire stop     = scl_f & scl_n & ~sda_f & sda_n;

  // ---------------------------------------------------------------- byte engine
  localparam [2:0] S_IDLE = 3'd0, S_ADDR = 3'd1, S_PTR = 3'd2, S_WR = 3'd3, S_RD = 3'd4;

  reg [2:0] st;
  reg [3:0] bc;      // SCL rising edges seen in this byte (0..9)
  reg [7:0] sr;
  reg       pend;    // byte-boundary action waiting (SCL held low)

  assign wdata = sr;

  wire is_mem    = (ptr == MEM_PTR);
  wire fall8     = scl_fall & (bc == 4'd8);
  wire fall9     = scl_fall & (bc == 4'd9);
  // read byte boundary: after our address ACK (S_ADDR, R) or the master's ACK
  wire rd_bound  = fall9 & ((st == S_RD) | ((st == S_ADDR) & sr[0]));
  wire wr_bound  = fall8 & (st == S_WR);
  wire rd_go     = (rd_bound | (pend & (st == S_RD))) & (~is_mem | mem_rd_rdy);
  wire wr_go     = (wr_bound | (pend & (st == S_WR))) & (~is_mem | mem_wr_rdy);

  assign rd_ld       = rd_go & ~start & ~stop;
  assign mem_rd_wait = pend & (st == S_RD);
  assign dbg         = {scl_f, sda_f, pend, st == S_RD};

  always @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      st     <= S_IDLE;
      bc     <= 4'd0;
      ptr    <= 6'd0;
      pend   <= 1'b0;
      wr_q   <= 1'b0;
      sda_oe <= 1'b0;
      scl_oe <= 1'b0;
    end else begin
      wr_q <= 1'b0;
      if (start | stop) begin
        st     <= start ? S_ADDR : S_IDLE;
        bc     <= 4'd0;
        pend   <= 1'b0;
        sda_oe <= 1'b0;
        scl_oe <= 1'b0;
      end else if (st != S_IDLE) begin
        // release SCL once the line shows the level we drive on SDA
        if (scl_oe & ~pend & (sda_n == ~sda_oe)) scl_oe <= 1'b0;

        if (scl_rise) begin
          bc <= bc + 4'd1;
          if (~bc[3] & (st != S_RD)) sr <= {sr[6:0], sda_n};
          if ((st == S_RD) & (bc == 4'd8) & sda_n) st <= S_IDLE;  // master NACK
        end

        if (fall8) begin
          case (st)
            S_ADDR: if (sr[7:1] == ADDR) sda_oe <= 1'b1;
                    else st <= S_IDLE;
            S_PTR: begin
              ptr    <= sr[5:0];
              sda_oe <= 1'b1;
            end
            S_RD:   sda_oe <= 1'b0;
            default: ;
          endcase
        end

        if (fall9) begin
          bc <= 4'd0;
          case (st)
            S_ADDR: if (!sr[0]) begin st <= S_PTR; sda_oe <= 1'b0; end
                    else st <= S_RD;
            S_PTR: begin st <= S_WR; sda_oe <= 1'b0; end
            S_WR: begin
              sda_oe <= 1'b0;
              if (!is_mem) ptr <= ptr + 6'd1;
            end
            default: ;
          endcase
        end

        if (scl_fall & (st == S_RD) & (bc != 4'd8) & (bc != 4'd9)) begin
          sda_oe <= ~sr[6];
          sr     <= {sr[6:0], 1'b1};
        end

        // byte boundaries that may stretch
        if ((rd_bound | wr_bound) & ~(rd_go | wr_go)) begin
          pend   <= 1'b1;
          scl_oe <= 1'b1;
        end
        if (rd_go) begin
          pend   <= 1'b0;
          sr     <= rdata;
          sda_oe <= ~rdata[7];
          if (!is_mem) ptr <= ptr + 6'd1;
          if (st != S_RD) st <= S_RD;
        end
        if (wr_go) begin
          pend   <= 1'b0;
          wr_q   <= 1'b1;
          sda_oe <= 1'b1;
        end
      end
    end
  end

endmodule
