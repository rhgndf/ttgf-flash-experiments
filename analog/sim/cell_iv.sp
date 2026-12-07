* bitcell read path: read NMOS (gate = FG) in series with select NMOS
.param vfg=1.5 vbl=0.5
Vbl bl 0 {vbl}
Vfg fg 0 {vfg}
Vwl wl 0 3.3
Mrd bl fg x 0 nfet_03v3 w=0.5u l=0.3u
Msl x wl 0 0 nfet_03v3 w=0.5u l=0.28u
.control
set wr_singlescale
foreach vb 0.3 0.5 0.8
  alter vbl $vb
  dc Vfg 0 3.3 0.25
  print -i(Vbl)
end
* program condition: BL=5V, FG sweep
dc Vbl 0 5 0.5 Vfg 3 4.5 0.75
print -i(Vbl)
.endc
.end
