// Questions
// What happens if the WS starts low, and we never get a high to low transition
// How does that affect our getting that first sample 

`timescale 1ns / 1ps // Needed for simulation 

module i2s_receiver (
    input logic clk, // System clock
    input logic fsync, // Word select to denote left/right channel
    input logic i2s_sd, // ADC serial data
    input logic i2s_sample_enable, // Enable signal the sequential logic checks in order to capture the data from the ADC 
    input logic rst,
    output logic signed [31:0] sample_out, // Data ready for the biquad filter
    output logic sample_valid // Data-valid signal that pulses high when a new audio sample is ready
);

//=======================================================================================================
// 1. Internal Signal Declarations
//=======================================================================================================

logic [31:0] shift_reg; // Shift register used to store serial data
logic [5:0] bit_count; // Register that stores how many of the ADC bits (of the 32) we've received
logic prev_fsync; // Register used to store the previous fsync value in order to be able to decipher the falling edge

//=======================================================================================================
// 2. Sequential Logic
//=======================================================================================================

always_ff @(posedge clk or posedge rst) begin 
    // CONDITION 1: RESET
    if (rst) begin
    shift_reg <= 32'd0;
    bit_count <= 6'd0;
    sample_out <= 32'd0;
    sample_valid <= 1'd0;
    prev_fsync <= 1'b0;
    end
    else begin
        sample_valid <= 1'b0;
        // CONDITION 2: Is it time to process another I2S bit?
        if (i2s_sample_enable) begin
            // Remember fsync for the next sampling event
            prev_fsync <= fsync;
            // CONDITION 3: Did WS transition HIGH to LOW?
            if (prev_fsync && !fsync) begin
                bit_count <= 6'b1;
            end
            // Otherwise, continue receiving bits into the shift register
            // and incrementing bit_count
            else begin
                bit_count <= bit_count + 6'd1;
                if (bit_count >= 6'd1 && bit_count <= 6'd31) begin
                    shift_reg <= {shift_reg[30:0], i2s_sd};
                end
                if (bit_count == 6'd32) begin
                    sample_out <= {shift_reg[30:0], i2s_sd};
                    sample_valid <= 1'b1;
                end
            end
        end
    end
end

endmodule