import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, ReadOnly

@cocotb.test()
async def test_clock_gen(dut):
    """Verify bclk value over 4 system-clock cycles"""
    clock = Clock(dut.clk, 81.38, units="ns") # create the clock object
    cocotb.start_soon(clock.start()) # trigger the clock coroutine
    dut.rst.value = 1
    await ClockCycles(dut.clk, 5)
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    await RisingEdge(dut.clk)
    await ReadOnly()
    bclk_value = int(dut.i2s_bclk.value)
    assert bclk_value == 0
    expected_bclk = [1, 1, 0, 0]
    for i in range(4):
        await RisingEdge(dut.clk)
        await ReadOnly()
        bclk_value = int(dut.i2s_bclk.value)
        assert bclk_value == expected_bclk[i], f"Cycle {i}: Expected {expected_bclk[i]}, got {bclk_value}"

@cocotb.test()
async def test_bclk_multiple_frames(dut):
    """Verify bclk signal behavior over 3 i2s frames"""
    clock = Clock(dut.clk, 81.38, units="ns")
    cocotb.start_soon(clock.start())
    dut.rst.value = 1
    await ClockCycles(dut.clk, 5)
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    num_cycles = 3 * 64 * 4 # This is three i2s frames
    for i in range(num_cycles):
        await RisingEdge(dut.clk)
        await ReadOnly()
        bclk_value = int(dut.i2s_bclk.value)
        expected_bclk = ((i + 1) // 2) % 2
        assert bclk_value == expected_bclk

@cocotb.test()
async def test_i2s_ws_timing(dut):
    """Verify the word select signal transitions at the correct time for 6 i2s frames"""
    clock = Clock(dut.clk, 81.38, units="ns")
    cocotb.start_soon(clock.start())
    dut.rst.value = 1
    await ClockCycles(dut.clk, 5)
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    num_cycles = 6 * 64 * 4 # This is 6 I2s frames
    for i in range(num_cycles):
        await RisingEdge(dut.clk)
        await ReadOnly()
        ws_value = int(dut.i2s_ws.value)
        expected_ws = ((i + 1) // 128) % 2
        assert ws_value == expected_ws

@cocotb.test()
async def test_i2s_bit_enable(dut):
    """Verify bit-enable is asserted for one system-clock cycle before each BCLK falling edge."""
    clock = Clock(dut.clk, 81.38, units="ns")
    cocotb.start_soon(clock.start())
    dut.rst.value = 1
    await ClockCycles(dut.clk, 5)
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    num_cycles = 6 * 64 * 4 # Six i2s frames
    for i in range(num_cycles):
        await RisingEdge(dut.clk)
        await ReadOnly()
        bit_enable = int(dut.i2s_bit_enable.value)
        expected_bit_enable = 1 if ((i + 1) % 4 == 3) else 0
        assert bit_enable == expected_bit_enable

@cocotb.test()
async def test_i2s_sample_enable(dut):
    """Verify sample-enable is asserted for one system-clock cycle before each BCLK rising edge"""
    clock = Clock(dut.clk, 81.38, units="ns")
    cocotb.start_soon(clock.start())
    dut.rst.value = 1
    await ClockCycles(dut.clk, 5)
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    num_cycles = 6 * 64 * 4 # Six i2s frames
    for i in range(num_cycles):
        await RisingEdge(dut.clk)
        await ReadOnly()
        sample_enable = int(dut.i2s_sample_enable.value)
        expected_sample_enable = 1 if ((i + 1) % 4 == 1) else 0
        assert sample_enable == expected_sample_enable


@cocotb.test()
async def test_async_reset(dut):
    """Verify asynchronous reset during operation and recovery."""
    clock = Clock(dut.clk, 81.38, units="ns")
    cocotb.start_soon(clock.start())
    dut.rst.value = 1
    await ClockCycles(dut.clk, 5)
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    # Run partway into an I2S frame, beyond the WS transition
    await ClockCycles(dut.clk, 150)
    await ReadOnly()
    # Verify WS has transitioned to the right-channel slot before asserting reset
    assert int(dut.i2s_ws.value) == 1
    # Move to a later falling edge, then assert reset
    await FallingEdge(dut.clk)
    dut.rst.value = 1
    # Wait for reset-driven updates to settle
    await ReadOnly()
    # Verify all outputs reset without another rising edge
    assert int(dut.i2s_bclk.value) == 0
    assert int(dut.i2s_ws.value) == 0
    assert int(dut.i2s_bit_enable.value) == 0
    assert int(dut.i2s_sample_enable.value) == 0
    # Release reset on a later falling edge
    await FallingEdge(dut.clk)
    dut.rst.value = 0
    # Verify normal operation resumes
    for i in range(16):
        await RisingEdge(dut.clk)
        await ReadOnly()
        expected_bclk = ((i + 1) // 2) % 2
        expected_bit_enable = 1 if ((i + 1) % 4 == 3) else 0
        expected_sample_enable = 1 if ((i + 1) % 4 == 1) else 0
        assert int(dut.i2s_bclk.value) == expected_bclk
        assert int(dut.i2s_ws.value) == 0
        assert int(dut.i2s_bit_enable.value) == expected_bit_enable
        assert int(dut.i2s_sample_enable.value) == expected_sample_enable


# I want to understand how non-blocking assignment works in simulation...its more nuanced than it comes off as.
# What does the simulator do during each timestep...
