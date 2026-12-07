* 3.3 V -> 5 V level shifter (pass-gate input) + output buffers
.param wn=1.5 wp=0.5 lp=0.5
Vdd dvdd 0 3.0
Vaa avdd 0 5.5
* input driven by a 3.3 V inverter (std-cell like)
Vin a 0 PULSE(0 3.0 5n 0.2n 0.2n 20n 40n)
Xi1p in a dvdd dvdd pfet_05v0 w=1.22u l=0.5u
Xi1n in a 0 0 nfet_05v0 w=0.82u l=0.6u
* level shifter core
Xn1 ob in 0 0 nfet_05v0 w={wn*1e-6} l=0.6u
Xn2 o dvdd in 0 nfet_05v0 w={wn*1e-6} l=0.6u
Xp1 ob o avdd avdd pfet_05v0 w={wp*1e-6} l={lp*1e-6}
Xp2 o ob avdd avdd pfet_05v0 w={wp*1e-6} l={lp*1e-6}
* buffers: y = in (5 V), yb = !in
Xb1p y ob avdd avdd pfet_05v0 w=1.5u l=0.5u
Xb1n y ob 0 0 nfet_05v0 w=0.8u l=0.6u
Xb2p yb o avdd avdd pfet_05v0 w=1.5u l=0.5u
Xb2n yb o 0 0 nfet_05v0 w=0.8u l=0.6u
Cy y 0 20f
Cyb yb 0 20f
.control
tran 0.05n 80n
meas tran tr_up trig v(in) val=1.65 rise=1 targ v(y) val=2.5 rise=1
meas tran tr_dn trig v(in) val=1.65 fall=1 targ v(y) val=2.5 fall=1
meas tran ymax max v(y) from=15n to=25n
meas tran ymin min v(y) from=35n to=45n
meas tran iavg avg i(Vaa) from=50n to=60n
op
print i(Vaa) i(Vdd)
.endc
.end
