`default_nettype none
`timescale 1ns / 1ps

/* Testbench for tt_um_rhgndf_fgflash.
   - The I2C bus is modelled as open drain: the line is low when either the
     master (scl_m / sda_m = 0) or the DUT (uio_oe = 1 with uio_out = 0)
     pulls it, high otherwise (ideal pull-up).
   - RTL simulation uses the behavioural macro model test/fgflash_core_model.v.
*/
module tb ();

  // Dump the signals to a FST file. You can view it with gtkwave or surfer.
  initial begin
    $dumpfile("tb.fst");
    $dumpvars(0, tb);
    #1;
  end

  reg clk;
  reg rst_n;
  reg ena;
  reg [7:0] ui_in;
  reg [7:0] uio_ext;     // other uio inputs, driven by the test
  reg scl_m, sda_m;      // I2C master: 0 = pull low, 1 = release
  wire [7:0] uo_out;
  wire [7:0] uio_out;
  wire [7:0] uio_oe;
  wire [7:0] ua;

  wire scl_bus = scl_m & ~(uio_oe[2] & ~uio_out[2]);
  wire sda_bus = sda_m & ~(uio_oe[3] & ~uio_out[3]);
  wire [7:0] uio_in = {uio_ext[7:4], sda_bus, scl_bus, uio_ext[1:0]};
  wire int_pin = uio_out[0] & uio_oe[0];

`ifdef GL_TEST
  wire VGND = 1'b0;
  wire VDPWR = 1'b1;
  wire VAPWR = 1'b1;
`endif

  initial begin
    scl_m = 1'b1;
    sda_m = 1'b1;
    uio_ext = 8'h00;
  end

  tt_um_rhgndf_fgflash user_project (
      // Include power ports for the Gate Level test:
`ifdef GL_TEST
      .VGND   (VGND),
      .VDPWR  (VDPWR),
      .VAPWR  (VAPWR),
`endif
      .ui_in  (ui_in),
      .uo_out (uo_out),
      .uio_in (uio_in),
      .uio_out(uio_out),
      .uio_oe (uio_oe),
      .ua     (ua),
      .ena    (ena),
      .clk    (clk),
      .rst_n  (rst_n)
  );

endmodule
