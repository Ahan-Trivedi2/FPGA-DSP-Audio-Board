# Builds the biquad filter audio system and copies the bitstream into bin_files/.
#
#   make                     build for the pluh-DSP board (default)
#   make BOARD=iceBlinkPico  build for the iceBlinkPico dev board
#   make clean               delete this design's build outputs (bin_files/ is left alone)
#
# Make only reruns a step when one of its inputs has changed, so editing an
# RTL file reruns everything, but running make twice in a row does nothing.

BOARD ?= pluh-DSP

# Board-specific settings: pinout file and oscillator frequency (MHz)
ifeq ($(BOARD),pluh-DSP)
    PCF  = constraints/pluh-DSP.pcf
    FREQ = 12.288
else ifeq ($(BOARD),iceBlinkPico)
    PCF  = constraints/iceBlinkPico.pcf
    FREQ = 12
else
    $(error Unknown BOARD '$(BOARD)'. Use pluh-DSP or iceBlinkPico)
endif

# Source files for the audio system (top.sv and everything it instantiates)
SRC = rtl/top.sv \
      rtl/i2s_clock_gen.sv \
      rtl/i2s_receiver.sv \
      rtl/i2s_transmitter.sv \
      rtl/biquad_filter.sv

BUILD = build
JSON  = $(BUILD)/top.json
ASC   = $(BUILD)/top_$(BOARD).asc
BIN   = $(BUILD)/top_$(BOARD).bin
OUT   = bin_files/biquad_filter_$(BOARD).bin

.PHONY: all clean

all: $(OUT)

# 1. Synthesize, mapping the multiplier onto the UP5K's DSP blocks.
#    This step doesn't depend on the board, so both boards share one top.json.
$(JSON): $(SRC)
	@mkdir -p $(BUILD)
	yosys -l $(BUILD)/top_synth.log -p "read_verilog -sv $(SRC); synth_ice40 -device u -dsp -top top -json $@; stat"

# 2. Place and route against the chosen board's pinout and clock
$(ASC): $(JSON) $(PCF)
	nextpnr-ice40 --up5k --package sg48 --pcf $(PCF) --json $(JSON) --asc $@ --freq $(FREQ) -l $(BUILD)/top_pnr_$(BOARD).log

# 3. Pack the bitstream
$(BIN): $(ASC)
	icepack $< $@

# 4. Copy it into bin_files/ under its board-specific name
$(OUT): $(BIN)
	@mkdir -p bin_files
	cp $< $@
	@echo "Updated $@"

clean:
	rm -f $(JSON) $(BUILD)/top_*.asc $(BUILD)/top_*.bin $(BUILD)/top_synth.log $(BUILD)/top_pnr_*.log
