# Generates the five coefficients (b0, b1, b2, a1, a2) for the single biquad
# in biquad_filter.sv. You pick the filter type and response from a menu,
# type in the frequencies, and it prints parameter lines you can paste
# straight into the SystemVerilog. We used Claude Code to assist in generating 
# this script, as the primary focus of this project was designing 
# and implementing the biquad filter in hardware rather than developing 
# software for coefficient generation.

import numpy as np
from scipy import signal

# These have to match the hardware. The FPGA runs audio at 48 kHz and the
# coefficients are stored as signed 32-bit Q12.20 fixed point
# (12 integer bits including sign, 20 fractional bits).
FS = 48_000
FRAC_BITS = 20
SCALE = 2**FRAC_BITS # multiply a float by this to get its Q12.20 integer
MIN_INT = -(2**31) # smallest value a signed 32-bit register can hold
MAX_INT = 2**31 - 1 # largest value a signed 32-bit register can hold

# Menu options. The values are the strings scipy expects for btype.
FILTER_TYPES = {
    "1": "lowpass",
    "2": "highpass",
    "3": "bandpass",
    "4": "bandstop",
}
FILTER_FAMILIES = {
    "1": "Butterworth",
    "2": "Chebyshev I",
    "3": "Chebyshev II",
    "4": "Bessel",
}

def choose(prompt, options):
    # Print a numbered menu and keep asking until we get a valid choice
    print(f"\n{prompt}")
    for key, value in options.items():
        print(f"  {key}. {value}")
    while True:
        choice = input("Select a numeric option: ").strip()
        if choice in options:
            return options[choice]
        print("Invalid selection. Try again.")


def read_number(prompt, minimum=0, maximum=float("inf")):
    # Keep asking until the user types a real number in (minimum, maximum).
    # Bounds are exclusive, so e.g. 0 Hz and Nyquist are both rejected.
    while True:
        try:
            value = float(input(prompt))
            # float() happily accepts "inf" and "nan", so check for those too
            if np.isfinite(value) and minimum < value < maximum:
                return value
        except ValueError:
            pass  # not a number at all, fall through to the error message
        print(f"Enter a number greater than {minimum:g} and less than {maximum:g}.")


def design_biquad(filter_type, family, critical_freq, ripple=None, attenuation=None):
    # The hardware only has one biquad, so the whole filter has to be 2nd order.
    # For lowpass/highpass that means order 2. For bandpass/bandstop scipy
    # doubles the order when it transforms the prototype, so we ask for 1
    # and end up with a 2nd order section anyway.
    order = 1 if filter_type in ("bandpass", "bandstop") else 2

    # Same arguments for every family. output="sos" gives us second-order
    # sections in the form [b0, b1, b2, a0, a1, a2].
    kwargs = dict(btype=filter_type, fs=FS, output="sos")

    if family == "Butterworth":
        sos = signal.butter(order, critical_freq, **kwargs)
    elif family == "Chebyshev I":
        # ripple = how much passband ripple (dB) we allow
        sos = signal.cheby1(order, ripple, critical_freq, **kwargs)
    elif family == "Chebyshev II":
        # attenuation = how far down (dB) the stopband has to be
        sos = signal.cheby2(order, attenuation, critical_freq, **kwargs)
    elif family == "Bessel":
        # norm="mag" puts the -3 dB point at critical_freq, so it behaves
        # like the other families instead of using Bessel's phase normalization
        sos = signal.bessel(order, critical_freq, norm="mag", **kwargs)
    else:
        raise ValueError("Unsupported filter family.")

    # Should be exactly one row (one biquad)
    if sos.shape != (1, 6):
        raise ValueError("The design must fit in exactly one biquad.")

    # Divide everything by a0 so a0 = 1. The RTL assumes this and
    # doesn't store a0 at all.
    b = sos[0, :3] / sos[0, 3]
    a = sos[0, 3:] / sos[0, 3]
    return b, a


def quantize(coefficients):
    # Convert floats to Q12.20 integers by scaling by 2^20 and rounding
    # to the nearest whole number.
    fixed = np.rint(np.asarray(coefficients) * SCALE)

    # Anything outside the signed 32-bit range would wrap around in hardware
    # and give a garbage filter, so stop here instead.
    if not np.all(np.isfinite(fixed)) or np.any(fixed < MIN_INT) or np.any(fixed > MAX_INT):
        raise ValueError("A coefficient does not fit in signed Q12.20.")
    return fixed.astype(np.int64)


def sv_literal(value):
    # Turn an integer into a SystemVerilog literal, e.g. 32'sd1048576.
    # Negative numbers need the minus sign in front of the width
    # (-32'sd5, not 32'sd-5, which isn't valid).
    value = int(value)

    # Special case: -2^31 can't be written as -32'sd2147483648 because
    # 2147483648 doesn't fit in 32 signed bits. Use the hex bit pattern.
    if value == MIN_INT:
        return "32'sh80000000"
    return f"-32'sd{-value}" if value < 0 else f"32'sd{value}"


def main():
    print("FPGA DSP - Biquad Coefficient Generator")
    print(f"Sample rate: {FS} Hz | Coefficients: Q12.20 | One second-order section")

    # Step 1: pick what kind of filter we want
    filter_type = choose("Filter type:", FILTER_TYPES)
    family = choose("Filter response:", FILTER_FAMILIES)

    # "Critical frequency" means something slightly different depending on
    # the family, so tell the user what they're actually entering.
    if family == "Chebyshev I":
        print("The critical frequency is a passband edge, defined by the ripple.")
    elif family == "Chebyshev II":
        print("The critical frequency is a stopband edge, defined by the attenuation.")
    else:
        print("The critical frequency is the -3 dB corner (approximately).")

    # Step 2: get the frequencies. Everything has to be below Nyquist (FS/2).
    if filter_type in ("bandpass", "bandstop"):
        # Band filters need two edges, and upper has to be above lower
        lower = read_number("Lower critical frequency (Hz): ", 0, FS / 2)
        upper = read_number("Upper critical frequency (Hz): ", lower, FS / 2)
        critical_freq = [lower, upper]
    else:
        critical_freq = read_number("Critical frequency (Hz): ", 0, FS / 2)

    # Chebyshev filters need one extra spec each, the rest don't
    ripple = read_number("Passband ripple (dB): ") if family == "Chebyshev I" else None
    attenuation = read_number("Minimum stopband attenuation (dB): ") if family == "Chebyshev II" else None

    # Step 3: design the filter in floating point, then quantize it
    b, a = design_biquad(filter_type, family, critical_freq, ripple, attenuation)
    b_fixed = quantize(b)
    a_fixed = quantize(a[1:])  # skip a0, it's always 1 and isn't stored in the RTL

    # Convert the quantized a's back to floats so we can check what the
    # hardware will actually see, not the ideal design
    a_quant = np.r_[1.0, a_fixed / SCALE]

    # Step 4: stability check. An IIR filter is only stable if all its poles
    # are inside the unit circle (|pole| < 1). Rounding can push poles that
    # were close to 1 over the edge, especially at very low cutoffs, so we
    # check the quantized version.
    poles = np.roots(a_quant)
    max_radius = np.max(np.abs(poles))
    print(f"\nMaximum quantized pole magnitude: {max_radius:.9f}")
    if not np.isfinite(max_radius) or max_radius >= 1:
        raise ValueError("Quantized filter is unstable or marginally stable. Choose different specifications.")

    # If every b rounds to 0 the filter just outputs silence
    if not np.any(b_fixed):
        raise ValueError("All numerator coefficients rounded to zero. Choose different specifications.")
    print("Quantized coefficient stability: PASS")

    # Step 5: print a table comparing the float and fixed-point values
    names = ["b0", "b1", "b2", "a1", "a2"]
    values = np.r_[b, a[1:]]
    fixed = np.r_[b_fixed, a_fixed]
    print(f"\n{'Coefficient':<13}{'Floating-point':>18}{'Q12.20 integer':>18}")
    for name, value, integer in zip(names, values, fixed):
        print(f"{name:<13}{value:>18.10f}{int(integer):>18}")

    # Step 6: print the lines to paste into the RTL
    print("\nCopy these parameters into biquad_filter.sv:\n")
    for name, value in zip(names, fixed):
        print(f"parameter signed [31:0] {name} = {sv_literal(value)};")


if __name__ == "__main__":
    # Turn errors into a clean one-line message instead of a full traceback
    try:
        main()
    except (ValueError, OverflowError, FloatingPointError) as exc:
        raise SystemExit(f"Error: {exc}")
    except (KeyboardInterrupt, EOFError):
        # Ctrl+C or Ctrl+D
        raise SystemExit("\nCancelled.")
