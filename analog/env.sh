# Source this to point the analog scripts at the tools/PDK.
# PDK_ROOT must contain gf180mcuD (ciel layout). The precheck uses gf180mcu
# revision e8daeda73ca8f5814dbc0b11d1d05802251a3750, so use that one for DRC.
export PDK=gf180mcuD
export PDK_ROOT=${PDK_ROOT:-/tmp/claude-0/s/283767356036/scratchpad/pdk2}
export GF_KLAYOUT=$PDK_ROOT/$PDK/libs.tech/klayout/tech
export GF_NGSPICE=$PDK_ROOT/$PDK/libs.tech/ngspice
