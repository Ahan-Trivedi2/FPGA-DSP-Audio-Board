// Questions
// Your top module currently has no power-good or startup sequencing logic. That isn't necessarily a problem,

module top (
    input logic clk, // 12.288Mhz system clock from the oscilator package on board
    input logic adc_sd, // ADC serial data
    input logic rst, // System wide reset from the board user (active high)
    output logic i2s_bclk, // Bit clock the FPGA sends to the ADC and STM
    output logic stm_sd, // STM serial data
    output logic i2s_ws // Word select signal send to ADC and STM 
);

//=======================================================================================================
// 1. Internal Signal Declarations
//=======================================================================================================

logic i2s_bit_enable; // One-cycle pulse that triggers the transmitter to update serial data on each BCLK falling edge
logic i2s_sample_enable; // One-cycle pulse that triggers the receiver to sample ADC serial data at each BCLK rising edge
logic signed [31:0] sampled_data; // 32 data bits going from receiver to filter
logic sample_valid; // A one-cycle pulse indicating that a complete sample is available for the biquad
logic signed [31:0] filtered_sample; // Processed audio sample from the biquad to the transmitter
logic filtered_sample_valid;  // Pulses HIGH when the filtered sample is ready

//=======================================================================================================
// 2. Module Instantiations
//=======================================================================================================

i2s_clock_gen clock_generation_circuit (
    .clk(clk),
    .rst(rst),
    .i2s_bclk(i2s_bclk),
    .i2s_ws(i2s_ws),
    .i2s_sample_enable(i2s_sample_enable),
    .i2s_bit_enable(i2s_bit_enable)
);

i2s_receiver receiver_circuit (
    .clk(clk),
    .rst(rst),
    .fsync(i2s_ws),
    .i2s_sd(adc_sd),
    .i2s_sample_enable(i2s_sample_enable),
    .sample_out(sampled_data),
    .sample_valid(sample_valid)
);

biquad_filter biquad_filter (
    .clk(clk),
    .rst(rst),
    .sample_valid(sample_valid),
    .x_in(sampled_data),
    .y_out(filtered_sample),
    .output_valid(filtered_sample_valid)
);

i2s_transmitter transmitter_circuit (
    .clk(clk),
    .rst(rst),
    .i2s_ws(i2s_ws),
    .i2s_sd(stm_sd),
    .sample_in(filtered_sample),
    .sample_valid(filtered_sample_valid),
    .i2s_bit_enable(i2s_bit_enable)
);

endmodule