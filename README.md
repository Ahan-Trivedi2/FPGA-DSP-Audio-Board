# FPGA-DSP-Audio-Board

![FPGA DSP Audio Board](board.jpg)

This project was developed by Ahan Trivedi and Daniel Theunissen for ENGR3430 (Eclectronics) at Olin College of Engineering in Fall 2026. We designed and built a custom FPGA-based audio processing board using a Lattice iCE40UP5K FPGA, an STM32 microcontroller, and a TI audio ADC. The board processes audio in real time at 48 kHz using a configurable biquad filter implemented in SystemVerilog. This repository contains the FPGA RTL, Cocotb testbenches, Python filter coefficient generation script, precompiled FPGA bitstreams, and a submodule containing the KiCad hardware design and microcontroller firmware.
