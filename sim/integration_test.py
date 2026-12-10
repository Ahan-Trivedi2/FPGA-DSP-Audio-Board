"""Full-system integration test for top.sv

Signal chain under test:
    fake ADC (Python) -> i2s_receiver -> biquad_filter -> i2s_transmitter -> I2S monitor (Python)
    with i2s_clock_gen driving BCLK/WS for both I2S links.

What this test does
-------------------
* Fake ADC: watches the BCLK/WS that the FPGA drives to the ADC and shifts a
  32-bit two's-complement word out on adc_sd, Philips I2S format (MSB one BCLK
  after WS changes, data changes on BCLK falling edges). The left slot carries
  the test stimulus. The right slot carries random garbage, which the design
  must ignore (mono, left channel only).
* I2S monitor: independently decodes stm_sd on BCLK rising edges and rebuilds
  every left and right word.
* Golden model: a bit-exact Python copy of the biquad (Q12.20 coefficients,
  floor shift by 20, saturate to 32 bits). The coefficients are read straight
  from the RTL parameters, so retuning the filter does not break this test.
* Scoreboard: the left word transmitted in frame n+1 must equal model(x[n])
  bit for bit, which also proves the end-to-end latency is exactly one frame.
  The right word must always be zero.
* Timing checker, every system clock:
    - BCLK edges exactly 2 system clocks apart (BCLK = clk/4, 50% duty)
    - WS changes only on BCLK falling edges, every 32 BCLKs (64 BCLKs per frame)
    - stm_sd changes only on BCLK falling edges, so half a BCLK (162.76 ns) of setup and hold
    - ADC and STM BCLK/WS pins are identical
    - filtered_sample_valid pulses exactly once per frame and arrives before
      the next WS falling edge (when the transmitter loads it)
* Filter-spec check: measured sine gains must match the INTENDED filter in
  FILTER_SPEC (catches coefficient mistakes, such as a wrong a1 sign, that a
  bit-exact model alone cannot, because the model uses the same coefficients).

How to run (from the repository root)
-------------------------------------
    python sim/integration_test.py              # runs every test
    python sim/integration_test.py test_impulse # runs a single test

The build goes into build/sim_integration/, same convention as sim/run_sim.py.
Each test syncs to the first WS falling edge it sees and seeds the model from
the RTL's current filter state, so the tests can run back-to-back in one
simulation even though the design has no reset.
"""

import math
import os
import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge

# =======================================================================================================
# 1. Configuration
# =======================================================================================================

CLK_PERIOD_PS = 81380  # 12.288 MHz system clock (81.38 ns)
CLK_PERIOD_NS = CLK_PERIOD_PS / 1000.0
FS = 48000  # audio sample rate
SYS_CLKS_PER_FRAME = 256  # 64 BCLKs x 4 system clocks
BCLKS_PER_SLOT = 32
WORD_BITS = 32
COEFF_FRAC_BITS = 20

FULL_SCALE_POS = (1 << 31) - 1
FULL_SCALE_NEG = -(1 << 31)

# Intended filter. Measured gains are checked against this, NOT against the RTL
# coefficients. Update it if you redesign the filter, or set it to None to skip
# the spec check.
FILTER_SPEC = {"type": "butterworth_lowpass", "fc_hz": 2000.0}

# Fallback coefficients, used only if the RTL parameters cannot be read through VPI
DEFAULT_COEFFS = {"b0": 15101, "b1": 30202, "b2": 15101, "a1": -1712317, "a2": 724145}

RANDOM_SEED = int(os.environ.get("INTEGRATION_SEED", "12345"))
MAX_LOGGED_ERRORS = 20

# =======================================================================================================
# 2. Helpers
# =======================================================================================================


def to_signed(value, bits=32):
    """Convert a handle value or Python int into a signed integer of the given width."""
    n = int(value) & ((1 << bits) - 1)
    return n - (1 << bits) if n & (1 << (bits - 1)) else n


def to_unsigned(value, bits=32):
    return int(value) & ((1 << bits) - 1)


def word_to_bits(word):
    """32-bit word -> list of bits, MSB first."""
    w = to_unsigned(word)
    return [(w >> (WORD_BITS - 1 - i)) & 1 for i in range(WORD_BITS)]


def bits_to_word(bits):
    w = 0
    for b in bits:
        w = (w << 1) | b
    return w


def saturate32(v):
    return max(FULL_SCALE_NEG, min(FULL_SCALE_POS, v))


def start_clock(dut):
    dut.adc_sd.value = 0  # never leave the ADC data input floating
    cocotb.start_soon(Clock(dut.clk, CLK_PERIOD_PS, "ps").start())


def read_coefficients(dut):
    """Read b0..a2 from the biquad parameters. Fall back to DEFAULT_COEFFS if VPI can't see them."""
    coeffs = {}
    try:
        for name in ("b0", "b1", "b2", "a1", "a2"):
            coeffs[name] = to_signed(getattr(dut.biquad_filter, name).value)
    except Exception as exc:  # noqa: BLE001
        dut._log.warning(f"Could not read biquad parameters ({exc}); using DEFAULT_COEFFS")
        coeffs = dict(DEFAULT_COEFFS)
    return coeffs


def butterworth_lpf_coeffs(fc_hz):
    """Q12.20 coefficients of a 2nd-order Butterworth low-pass (bilinear transform)."""
    k = math.tan(math.pi * fc_hz / FS)
    norm = 1.0 / (1.0 + math.sqrt(2.0) * k + k * k)
    vals = {
        "b0": k * k * norm,
        "b1": 2.0 * k * k * norm,
        "b2": k * k * norm,
        "a1": 2.0 * (k * k - 1.0) * norm,
        "a2": (1.0 - math.sqrt(2.0) * k + k * k) * norm,
    }
    return {n: round(v * (1 << COEFF_FRAC_BITS)) for n, v in vals.items()}


def spec_gain_db(freq_hz):
    """Gain the INTENDED filter should have at freq_hz."""
    if FILTER_SPEC is None:
        return None
    if FILTER_SPEC["type"] == "butterworth_lowpass":
        ratio = math.tan(math.pi * freq_hz / FS) / math.tan(math.pi * FILTER_SPEC["fc_hz"] / FS)
        return -10.0 * math.log10(1.0 + ratio**4)
    raise ValueError(f"Unknown FILTER_SPEC type {FILTER_SPEC['type']}")


def measure_amplitude(samples, freq_hz):
    """Amplitude of the freq_hz component (samples must cover a whole number of cycles)."""
    n = len(samples)
    s = sum(v * math.sin(2 * math.pi * freq_hz * i / FS) for i, v in enumerate(samples))
    c = sum(v * math.cos(2 * math.pi * freq_hz * i / FS) for i, v in enumerate(samples))
    return 2.0 / n * math.hypot(s, c)


# =======================================================================================================
# 3. Golden model
# =======================================================================================================


class BiquadModel:
    """Bit-exact model of biquad_filter.sv (direct form I, Q12.20, floor shift, 32-bit saturation)."""

    def __init__(self, coeffs):
        self.c = coeffs
        self.x1 = self.x2 = self.y1 = self.y2 = 0
        self.clamp_count = 0

    def seed(self, x1, x2, y1, y2):
        self.x1, self.x2, self.y1, self.y2 = x1, x2, y1, y2

    def step(self, x):
        c = self.c
        acc = c["b0"] * x + c["b1"] * self.x1 + c["b2"] * self.x2 - c["a1"] * self.y1 - c["a2"] * self.y2
        scaled = acc >> COEFF_FRAC_BITS  # Python >> floors, same as SystemVerilog >>> on a signed value
        y = saturate32(scaled)
        if y != scaled:
            self.clamp_count += 1
        self.x2, self.x1 = self.x1, x
        self.y2, self.y1 = self.y1, y
        return y


# =======================================================================================================
# 4. Testbench: fake ADC + I2S monitor + timing checker + scoreboard
# =======================================================================================================


class SystemTB:
    def __init__(self, dut, stimulus, name):
        self.dut = dut
        self.name = name
        self.stimulus = [to_signed(s) for s in stimulus]
        self.coeffs = read_coefficients(dut)
        self.model = BiquadModel(self.coeffs)
        self.rng = random.Random(RANDOM_SEED)

        self.errors = []
        self.error_count = 0

        # Fake ADC state
        self.drv_prev_ws = None
        self.drv_bits = []
        self.frame = -1  # index of the current frame (0 = first WS falling edge seen)

        # Monitor state
        self.mon_prev_ws = None
        self.mon_bits = []
        self.mon_frame = -1
        self.tx_left = []  # tx_left[n] = left word sent in frame n (unsigned)
        self.tx_right_nonzero = 0

        # Timing checker state
        self.cycle = 0
        self.prev_bclk = None
        self.prev_ws = None
        self.prev_sd = None
        self.last_bclk_edge_cycle = None
        self.bclk_falls_since_ws_edge = None
        self.last_ws_fall_cycle = None
        self.valid_offsets = []  # filtered_sample_valid offset from WS fall, per frame
        self.valid_this_frame = 0
        self.sd_changes = 0

        self.expected_tx0 = None

    # ---------------------------------------------------------------------------------------------
    def error(self, msg):
        self.error_count += 1
        if len(self.errors) < MAX_LOGGED_ERRORS:
            self.errors.append(f"[cycle {self.cycle}] {msg}")

    def seed_from_rtl(self):
        """Called on the first WS falling edge: copy the RTL filter/transmitter state into the model."""
        bq = self.dut.biquad_filter
        try:
            # After processing a sample the RTL holds x0 = last input, x1 = the one before
            self.model.seed(
                x1=to_signed(bq.x0.value),
                x2=to_signed(bq.x1.value),
                y1=to_signed(bq.y1.value),
                y2=to_signed(bq.y2.value),
            )
            self.expected_tx0 = to_unsigned(self.dut.transmitter_circuit.sample_buffer.value)
        except Exception as exc:  # noqa: BLE001
            self.dut._log.warning(f"Could not read RTL state for seeding ({exc}); assuming power-up zeros")
            self.model.seed(0, 0, 0, 0)
            self.expected_tx0 = 0

    # ---------------------------------------------------------------------------------------------
    def adc_bit_on_bclk_fall(self, ws):
        """Fake ADC: decide the adc_sd bit for the BCLK period that starts at this falling edge."""
        if self.drv_prev_ws is not None and ws != self.drv_prev_ws:
            # Philips I2S: the bit after a WS change is still the LSB of the previous word
            bit = self.drv_bits.pop(0) if self.drv_bits else 0
            if ws == 0:  # left slot starts -> new frame
                self.frame += 1
                if self.frame == 0:
                    self.seed_from_rtl()
                word = self.stimulus[self.frame] if self.frame < len(self.stimulus) else 0
            else:  # right slot: random garbage the design must ignore
                word = self.rng.getrandbits(32)
            self.drv_bits = word_to_bits(word)
        else:
            bit = self.drv_bits.pop(0) if self.drv_bits else 0
        self.drv_prev_ws = ws
        return bit

    # ---------------------------------------------------------------------------------------------
    def monitor_on_bclk_rise(self, ws, sd):
        """I2S monitor: sample stm_sd on each BCLK rising edge and rebuild words."""
        if self.mon_prev_ws is not None and ws != self.mon_prev_ws:
            # First rising edge after a WS change carries the LSB of the previous slot's word
            self.mon_bits.append(sd)
            self.finish_word(channel=self.mon_prev_ws)
            self.mon_bits = []
            if ws == 0:
                self.mon_frame += 1
        else:
            self.mon_bits.append(sd)
        self.mon_prev_ws = ws

    def finish_word(self, channel):
        if self.mon_frame < 0 and channel == 0:
            return  # partial left slot before we synced
        if channel == 1 and self.mon_frame < 0:
            return  # right slot before the first left slot
        if len(self.mon_bits) != WORD_BITS:
            self.error(f"{'right' if channel else 'left'} slot had {len(self.mon_bits)} bits, expected {WORD_BITS}")
            return
        word = bits_to_word(self.mon_bits)
        if channel == 0:
            self.tx_left.append(word)
        elif word != 0:
            self.tx_right_nonzero += 1
            self.error(f"right channel word in frame {self.mon_frame} is 0x{word:08X}, expected 0")

    # ---------------------------------------------------------------------------------------------
    def check_timing(self, bclk, ws, sd, bclk_stm, ws_stm, fsv):
        if bclk != bclk_stm:
            self.error("i2s_bclk_adc and i2s_bclk_stm differ")
        if ws != ws_stm:
            self.error("i2s_ws_adc and i2s_ws_stm differ")

        if self.prev_bclk is None:
            return
        bclk_fell = self.prev_bclk == 1 and bclk == 0
        bclk_rose = self.prev_bclk == 0 and bclk == 1

        # BCLK = clk/4, 50% duty: every edge exactly 2 system clocks after the previous one
        if bclk_fell or bclk_rose:
            if self.last_bclk_edge_cycle is not None:
                gap = self.cycle - self.last_bclk_edge_cycle
                if gap != 2:
                    self.error(f"BCLK edge {gap} system clocks after the previous one, expected 2")
            self.last_bclk_edge_cycle = self.cycle

        if bclk_fell and self.bclk_falls_since_ws_edge is not None:
            self.bclk_falls_since_ws_edge += 1

        # WS: only changes on a BCLK falling edge, every 32 BCLKs
        if ws != self.prev_ws:
            if not bclk_fell:
                self.error("WS changed without a BCLK falling edge")
            if self.bclk_falls_since_ws_edge is not None and self.bclk_falls_since_ws_edge != BCLKS_PER_SLOT:
                self.error(f"WS slot lasted {self.bclk_falls_since_ws_edge} BCLKs, expected {BCLKS_PER_SLOT}")
            self.bclk_falls_since_ws_edge = 0
            if ws == 0:
                if self.last_ws_fall_cycle is not None:
                    period = self.cycle - self.last_ws_fall_cycle
                    if period != SYS_CLKS_PER_FRAME:
                        self.error(f"frame lasted {period} system clocks, expected {SYS_CLKS_PER_FRAME}")
                    if self.valid_this_frame != 1 and self.frame >= 1:
                        self.error(f"filtered_sample_valid pulsed {self.valid_this_frame} times in a frame, expected 1")
                self.last_ws_fall_cycle = self.cycle
                self.valid_this_frame = 0

        # Transmitter data: only changes on BCLK falling edges -> half a BCLK of setup and hold
        if sd != self.prev_sd:
            self.sd_changes += 1
            if not bclk_fell:
                self.error("stm_sd changed away from a BCLK falling edge")

        # Biquad -> transmitter handoff margin
        if fsv and self.last_ws_fall_cycle is not None:
            self.valid_this_frame += 1
            offset = self.cycle - self.last_ws_fall_cycle
            if self.frame >= 0:
                self.valid_offsets.append(offset)
            if offset >= SYS_CLKS_PER_FRAME:
                self.error(f"filtered_sample_valid arrived {offset} clocks after WS fell, too late for the next frame")

    # ---------------------------------------------------------------------------------------------
    async def run(self):
        """Run until every stimulus sample has come back out of the transmitter."""
        dut = self.dut
        frames_needed = len(self.stimulus) + 1  # tx_left[n+1] holds the output for stimulus[n]
        max_cycles = (frames_needed + 4) * SYS_CLKS_PER_FRAME
        while len(self.tx_left) < frames_needed:
            await RisingEdge(dut.clk)
            await ReadOnly()
            self.cycle += 1
            if self.cycle > max_cycles:
                self.error("timed out waiting for transmitter output")
                break

            bclk = int(dut.i2s_bclk_adc.value)
            ws = int(dut.i2s_ws_adc.value)
            sd = int(dut.stm_sd.value)
            if self.cycle == 1:
                # Fake ADC and monitor start from the same WS value, so they agree on which edge is frame 0
                self.drv_prev_ws = self.mon_prev_ws = ws
            self.check_timing(bclk, ws, sd, int(dut.i2s_bclk_stm.value), int(dut.i2s_ws_stm.value),
                              int(dut.filtered_sample_valid.value))

            next_adc_bit = None
            if self.prev_bclk == 0 and bclk == 1:
                self.monitor_on_bclk_rise(ws, sd)
            elif self.prev_bclk == 1 and bclk == 0:
                next_adc_bit = self.adc_bit_on_bclk_fall(ws)

            self.prev_bclk, self.prev_ws, self.prev_sd = bclk, ws, sd

            if next_adc_bit is not None:
                # Drive mid-cycle, well away from the edge where the receiver samples (BCLK rising)
                await FallingEdge(dut.clk)
                dut.adc_sd.value = next_adc_bit

    # ---------------------------------------------------------------------------------------------
    def score(self):
        """Compare transmitter output with the golden model. Returns signed outputs aligned to stimulus."""
        outputs = []
        mismatches = 0
        if self.tx_left and self.expected_tx0 is not None and self.tx_left[0] != self.expected_tx0:
            self.error(f"frame 0 sent 0x{self.tx_left[0]:08X}, expected buffered 0x{self.expected_tx0:08X}")
        for n, x in enumerate(self.stimulus):
            expected = to_unsigned(self.model.step(x))
            if n + 1 >= len(self.tx_left):
                self.error(f"no transmitter output for stimulus frame {n}")
                break
            got = self.tx_left[n + 1]
            outputs.append(to_signed(got))
            if got != expected:
                mismatches += 1
                self.error(
                    f"frame {n}: x=0x{to_unsigned(x):08X} expected y=0x{expected:08X} got 0x{got:08X}"
                )
        return outputs, mismatches

    def report_and_assert(self, extra_errors=()):
        for e in extra_errors:
            self.error(e)
        log = self.dut._log
        if self.valid_offsets:
            worst = max(self.valid_offsets)
            log.info(
                f"[{self.name}] biquad output arrives {min(self.valid_offsets)}..{worst} clocks after WS falls "
                f"({SYS_CLKS_PER_FRAME - worst} clocks of margin before the transmitter loads)"
            )
        log.info(
            f"[{self.name}] {len(self.stimulus)} frames checked, stm_sd toggled {self.sd_changes} times, "
            f"setup/hold = {2 * CLK_PERIOD_NS:.2f} ns, model clamped {self.model.clamp_count} samples"
        )
        if self.error_count:
            for e in self.errors:
                log.error(f"[{self.name}] {e}")
            if self.error_count > len(self.errors):
                log.error(f"[{self.name}] ... and {self.error_count - len(self.errors)} more errors")
        assert self.error_count == 0, f"{self.name}: {self.error_count} errors (see log)"


async def run_system(dut, stimulus, name):
    start_clock(dut)
    tb = SystemTB(dut, stimulus, name)
    dut._log.info(f"[{name}] coefficients from RTL: {tb.coeffs}")
    await tb.run()
    outputs, mismatches = tb.score()
    return tb, outputs, mismatches


# =======================================================================================================
# 5. Tests
# =======================================================================================================


@cocotb.test()
async def test_impulse(dut):
    """Half-scale impulse: output must be the filter's impulse response, bit for bit."""
    stim = [0] * 64
    stim[4] = 1 << 30
    tb, outputs, _ = await run_system(dut, stim, "impulse")
    dut._log.info(f"[impulse] first outputs after impulse: {outputs[4:12]}")
    tb.report_and_assert()


@cocotb.test()
async def test_step(dut):
    """Quarter-scale step up then down: checks DC gain and settling."""
    amp = 1 << 29
    stim = [0] * 8 + [amp] * 150 + [-amp] * 150
    tb, outputs, _ = await run_system(dut, stim, "step")
    extra = []
    if FILTER_SPEC is not None and FILTER_SPEC["type"] == "butterworth_lowpass":
        for idx, target in ((157, amp), (307, -amp)):
            err = abs(outputs[idx] - target)
            dut._log.info(f"[step] settled output {outputs[idx]} vs input {target} (error {err} LSB)")
            if err > amp * 1e-3:
                extra.append(f"step did not settle to the input: output {outputs[idx]}, input {target}")
    tb.report_and_assert(extra)


@cocotb.test()
async def test_sine_response(dut):
    """Sines at 200 Hz, the cutoff, and 10 kHz: measured gain must match FILTER_SPEC."""
    amp = 1 << 30  # half scale
    settle, window = 60, 240  # 240 samples = whole cycles of 200 Hz, 2 kHz and 10 kHz
    freqs = [200.0, FILTER_SPEC["fc_hz"] if FILTER_SPEC else 2000.0, 10000.0]
    stim = []
    segments = []
    for f in freqs:
        start = len(stim)
        stim += [round(amp * math.sin(2 * math.pi * f * i / FS)) for i in range(settle + window)]
        segments.append((f, start + settle))
    tb, outputs, _ = await run_system(dut, stim, "sine")

    extra = []
    for f, start in segments:
        gain_db = 20 * math.log10(max(measure_amplitude(outputs[start:start + window], f), 1e-9) / amp)
        target = spec_gain_db(f)
        if target is None:
            dut._log.info(f"[sine] {f:7.0f} Hz: measured {gain_db:7.2f} dB (no FILTER_SPEC)")
            continue
        tol = 0.25 if target > -10 else 1.0
        dut._log.info(f"[sine] {f:7.0f} Hz: measured {gain_db:7.2f} dB, spec {target:7.2f} dB (tol {tol} dB)")
        if abs(gain_db - target) > tol:
            extra.append(f"{f:.0f} Hz gain {gain_db:.2f} dB, spec says {target:.2f} dB")
    tb.report_and_assert(extra)


@cocotb.test()
async def test_full_scale_saturation(dut):
    """Full-scale square wave: filter overshoot must clamp, never wrap around."""
    stim = ([FULL_SCALE_POS] * 24 + [FULL_SCALE_NEG] * 24) * 4
    tb, outputs, _ = await run_system(dut, stim, "saturation")
    extra = []
    if FILTER_SPEC is not None and FILTER_SPEC["type"] == "butterworth_lowpass" and tb.model.clamp_count == 0:
        extra.append("expected the Butterworth overshoot to hit saturation, but nothing clamped")
    tb.report_and_assert(extra)


@cocotb.test()
async def test_patterns_and_random(dut):
    """Bit-order patterns (0x00000001, 0x80000000, ...) followed by random full-range words."""
    patterns = [
        0x00000001, 0x80000000, 0x7FFFFFFF, 0xFFFFFFFF, 0x00000000,
        0xA5C31234, 0x5A5A5A5A, 0xA5A5A5A5, 0xDEADBEEF, 0x00010000, 0x0000FFFF, 0xFFFF0000,
    ]
    rng = random.Random(RANDOM_SEED + 1)
    stim = []
    for p in patterns:
        stim += [p, 0, 0, 0]  # zeros between patterns so each one's response is easy to read in the log
    stim += [rng.getrandbits(32) for _ in range(256)]
    dut._log.info(f"[patterns] random seed {RANDOM_SEED} (set INTEGRATION_SEED to change)")
    tb, _, _ = await run_system(dut, stim, "patterns")
    tb.report_and_assert()


@cocotb.test()
async def test_coefficients_match_spec(dut):
    """Informational: compare the RTL coefficients with the ideal FILTER_SPEC design (no simulation needed)."""
    coeffs = read_coefficients(dut)
    if FILTER_SPEC is None or FILTER_SPEC["type"] != "butterworth_lowpass":
        dut._log.info(f"RTL coefficients: {coeffs} (no FILTER_SPEC to compare with)")
        return
    ideal = butterworth_lpf_coeffs(FILTER_SPEC["fc_hz"])
    for name in ("b0", "b1", "b2", "a1", "a2"):
        dut._log.info(f"{name}: RTL {coeffs[name]:>9d}   ideal {ideal[name]:>9d}")
    worst = max(abs(coeffs[n] - ideal[n]) for n in ideal)
    assert worst <= 2, f"RTL coefficients differ from a {FILTER_SPEC['fc_hz']:.0f} Hz Butterworth by up to {worst} LSB"


# =======================================================================================================
# 6. Standalone runner (does not touch sim/run_sim.py)
# =======================================================================================================

if __name__ == "__main__":
    import sys
    from pathlib import Path

    from cocotb_tools.runner import get_runner

    project_root = Path(__file__).resolve().parent.parent
    rtl_dir = project_root / "rtl"
    sim_dir = project_root / "sim"

    runner = get_runner("icarus")
    runner.build(
        sources=[
            rtl_dir / "i2s_clock_gen.sv",
            rtl_dir / "i2s_receiver.sv",
            rtl_dir / "biquad_filter.sv",
            rtl_dir / "i2s_transmitter.sv",
            rtl_dir / "top.sv",
        ],
        hdl_toplevel="top",
        build_dir=project_root / "build" / "sim_integration",
        timescale=("1ns", "1ps"),
        always=True,
    )
    runner.test(
        hdl_toplevel="top",
        test_module="integration_test",
        test_dir=sim_dir,
        testcase=sys.argv[1:] or None,
    )
