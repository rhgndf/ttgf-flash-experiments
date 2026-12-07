# Makefile
# See https://docs.cocotb.org/en/stable/quickstart.html for more info

# defaults
SIM ?= icarus
FST ?= -fst # Use more efficient FST format
TOPLEVEL_LANG ?= verilog
SRC_DIR = $(PWD)/../src
PROJECT_SOURCES = project.v fgflash_ctrl.v fgflash_i2c.v fgflash_regs.v fgflash_seq.v fgflash_drv.v fgflash_lreg.v fgflash_bank.v

ifneq ($(GATES),yes)

# RTL simulation:
SIM_BUILD				= sim_build/rtl
VERILOG_SOURCES += $(addprefix $(SRC_DIR)/,$(PROJECT_SOURCES))

else

# Gate level simulation:
SIM_BUILD				= sim_build/gl
COMPILE_ARGS    += -DGL_TEST
COMPILE_ARGS    += -DFUNCTIONAL
COMPILE_ARGS    += -DUSE_POWER_PINS
COMPILE_ARGS    += -DSIM
COMPILE_ARGS    += -DUNIT_DELAY=\#1
VERILOG_SOURCES += $(PDK_ROOT)/gf180mcuD/libs.ref/gf180mcu_fd_sc_mcu7t5v0/verilog/primitives.v
VERILOG_SOURCES += $(PDK_ROOT)/gf180mcuD/libs.ref/gf180mcu_fd_sc_mcu7t5v0/verilog/gf180mcu_fd_sc_mcu7t5v0.v

# this gets copied in by the GDS action workflow.  The hardened netlist ends
# with an empty fgflash_core blackbox; it is removed here so that the
# behavioural model below provides the macro.
GL_NETLIST = $(SIM_BUILD)/gate_level_netlist_nomacro.v
VERILOG_SOURCES += $(GL_NETLIST)

endif

# Behavioural model of the analog macro (RTL and gate level)
VERILOG_SOURCES += $(PWD)/fgflash_core_model.v

# Allow sharing configuration between design and testbench via `include`:
COMPILE_ARGS 		+= -I$(SRC_DIR)

# Include the testbench sources:
VERILOG_SOURCES += $(PWD)/tb.v
TOPLEVEL = tb

# List test modules to run, separated by commas and without the .py suffix:
COCOTB_TEST_MODULES = test

# include cocotb's make rules to take care of the simulator setup
include $(shell cocotb-config --makefiles)/Makefile.sim

ifeq ($(GATES),yes)
$(GL_NETLIST): $(PWD)/gate_level_netlist.v
	mkdir -p $(SIM_BUILD)
	awk '/^module fgflash_core[ (]/{skip=1} !skip{print} /^endmodule/{skip=0}' $< > $@
endif
