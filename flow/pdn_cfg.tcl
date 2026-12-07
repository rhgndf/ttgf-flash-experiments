# PDN for tt_um_rhgndf_fgflash (TT GF180 analog 2x2 tile with VAPWR).
#
# Vertical Metal4 stripes plus one Metal3 VAPWR tie (Metal5 is reserved for
# the TT chip grid):
#   * VDPWR/VGND stripe pairs at PAIR_PITCH, tied to the Metal1 std cell rails
#   * VAPWR stripes at VAPWR_PITCH, only used by the analog macros, joined by
#     a horizontal Metal3 strap in the top row
#   * all stripes span the full core height (3.92 .. 321.44 um) and are
#     exported as the design's power pins (precheck: Metal4, >= 0.8 um wide,
#     within 10 um of the top and bottom edge)
#   * the macros' horizontal Metal3 power straps get Via3 arrays wherever a
#     stripe of the same net crosses them (macro grid, Metal3 -> Metal4)
#
# Stripe x positions are offsets from the core origin (x = 3.36 um). They are
# chosen so that no stripe comes near the ua[0] (x 307.90-310.90) and ua[1]
# (x 264.22-267.22) pins at the bottom edge, where the router runs the
# Metal4 drops from the pins up to u_core0's UA0/UA1 pins.

source $::env(SCRIPTS_DIR)/openroad/common/set_global_connections.tcl
set_global_connections

# ---- parameters (um) --------------------------------------------------------
set W            2.4    ;# stripe width (all nets)
set PAIR_SPACING 2.0    ;# VDPWR <-> VGND gap inside a pair
set PAIR_PITCH   40.0
set PAIR_OFFSET  10.0   ;# first VDPWR stripe, from core x origin
set VAPWR_PITCH  80.0
set VAPWR_OFFSET 30.0   ;# first VAPWR stripe, from core x origin
set VAPWR_TIE_Y  315.48 ;# VAPWR Metal3 tie, centre from core y origin (3.92)
set MACRO_INSTS  {u_core0 u_core1}   ;# the two fgflash_core banks

# ---- nets / domain ----------------------------------------------------------
set block [ord::get_db_block]
foreach {name type} {VAPWR POWER} {
    set net [$block findNet $name]
    if { $net == "NULL" } {
        set net [odb::dbNet_create $block $name]
    }
    $net setSpecial
    $net setSigType $type
}

set_voltage_domain -name CORE -power VDPWR -ground VGND -secondary_power {VAPWR}

# ---- core grid --------------------------------------------------------------
define_pdn_grid \
    -name stdcell_grid \
    -starts_with POWER \
    -voltage_domain CORE \
    -pins {Metal4}

add_pdn_stripe \
    -grid stdcell_grid \
    -layer Metal4 \
    -width $W \
    -spacing $PAIR_SPACING \
    -pitch $PAIR_PITCH \
    -offset $PAIR_OFFSET \
    -starts_with POWER \
    -nets {VDPWR VGND}

add_pdn_stripe \
    -grid stdcell_grid \
    -layer Metal4 \
    -width $W \
    -pitch $VAPWR_PITCH \
    -offset $VAPWR_OFFSET \
    -nets {VAPWR}

add_pdn_stripe \
    -grid stdcell_grid \
    -layer $::env(PDN_RAIL_LAYER) \
    -width $::env(PDN_RAIL_WIDTH) \
    -followpins \
    -nets {VDPWR VGND}

add_pdn_connect \
    -grid stdcell_grid \
    -layers "$::env(PDN_RAIL_LAYER) Metal4"

# VAPWR tie: the VAPWR stripes over each macro connect only through that
# macro's straps, i.e. form one island per macro (on the chip the TT grid
# joins them). One horizontal Metal3 strap through the middle of the top row
# (y 318.40 .. 320.40, >= 0.58 um clear of the rail via stacks) joins them in
# the tile.
add_pdn_stripe \
    -grid stdcell_grid \
    -layer Metal3 \
    -width 2.0 \
    -pitch 400.0 \
    -offset $VAPWR_TIE_Y \
    -number_of_straps 1 \
    -nets {VAPWR}

add_pdn_connect \
    -grid stdcell_grid \
    -layers {Metal3 Metal4}

# ---- analog macros: Metal3 straps -> Metal4 stripes --------------------------
define_pdn_grid \
    -macro \
    -instances $MACRO_INSTS \
    -name macro_grid \
    -starts_with POWER \
    -halo "$::env(PDN_HORIZONTAL_HALO) $::env(PDN_VERTICAL_HALO)"

add_pdn_connect \
    -grid macro_grid \
    -layers {Metal3 Metal4}
