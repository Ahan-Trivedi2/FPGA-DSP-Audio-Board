from pathlib import Path
import sys
from cocotb_tools.runner import get_runner

# Project directories
PROJECT_ROOT = Path(__file__).resolve().parent.parent
RTL_DIR = PROJECT_ROOT / "rtl"
SIM_DIR = PROJECT_ROOT / "sim"

# Available test configurations
TESTS = {
    "clock_gen": {
        "sources": [RTL_DIR / "i2s_clock_gen.sv"],
        "hdl_toplevel": "i2s_clock_gen",
        "test_module": "test_i2s_clock_gen",
    },
    "receiver": {
        "sources": [RTL_DIR / "i2s_receiver.sv"],
        "hdl_toplevel": "i2s_receiver",
        "test_module": "test_i2s_receiver",
    },
}

# Select which module to test
if len(sys.argv) != 2 or sys.argv[1] not in TESTS:
    print("Usage: python sim/run_sim.py [clock_gen|receiver]")
    sys.exit(1)

test_name = sys.argv[1]
config = TESTS[test_name]

# Configure Icarus Verilog
runner = get_runner("icarus")

# Compile the selected SystemVerilog module
runner.build(
    sources=config["sources"],
    hdl_toplevel=config["hdl_toplevel"],
    build_dir=PROJECT_ROOT / "build" / f"sim_{test_name}",
    always=True,
)

# Run the selected cocotb testbench
runner.test(
    hdl_toplevel=config["hdl_toplevel"],
    test_module=config["test_module"],
    test_dir=SIM_DIR,
)
