import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, RisingEdge, FallingEdge, ReadOnly

@cocotb.test()
async def test_receiver_reset(dut):
    """Verify that the I2s receiver resets correctly"""
    clock = Clock(dut.clk, 81.38, units="ns")
    cocotb.start_soon(clock.start())
    dut.rst.value = 1
    await ClockCycles(dut.clk, 5)
    await FallingEdge(dut.clk)
    await ReadOnly()
    assert int(dut.sample_out.value) == 0
    assert int(dut.sample_valid.value) == 0

@cocotb.test()
async def test_receiever_single_sample(dut):
    """Verify that the receiver reconstructs one 32-bit I2S sample.

    Note: This test holds i2s_sample_enable HIGH continuously,
    so the receiver captures one bit per system-clock cycle
    rather than one bit per BCLK period.

    It verifies the receiver's basic functionality, but not
    realistic I2S timing.
    """
    clock = Clock(dut.clk, 81.38, units="ns")
    cocotb.start_soon(clock.start())
    dut.rst.value = 1
    dut.fsync.value = 0
    dut.i2s_sd.value = 0
    dut.i2s_sample_enable.value = 0
    await ClockCycles(dut.clk, 5)
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    # First establish a HIGH WS value so the receiver
    # can detect a subsequent HIGH-to-LOW transition.
    dut.fsync.value = 1
    dut.i2s_sample_enable.value = 1
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    # Transition WS low: beginning of the left-channel slot.
    # This event is the one-bit I2S delay, not the MSB.
    dut.fsync.value = 0
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)
    # Send a known 32-bit sample, MSB first.
    test_sample = 0xA5C31234
    for bit_index in range(31, -1, -1):
        dut.i2s_sd.value = (test_sample >> bit_index) & 1
        await RisingEdge(dut.clk)
        await FallingEdge(dut.clk)
        if bit_index == 0:
            # Last bit has been captured.
            assert int(dut.sample_valid.value) == 1
            assert int(dut.sample_out.value) == test_sample
    # Disable sampling and verify sample_valid returns low.
    dut.i2s_sample_enable.value = 0
    await RisingEdge(dut.clk)
    await ReadOnly()
    assert int(dut.sample_valid.value) == 0



