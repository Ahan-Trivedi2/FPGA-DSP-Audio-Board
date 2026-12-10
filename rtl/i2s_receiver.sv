// Deserializes left-channel I2S data from the ADC into 32-bit signed samples.
// Pulses sample_valid for one system-clock cycle when a sample is ready.

module i2s_receiver (
    input logic clk, // System clock
    input logic fsync, // Word select to denote left/right channel
    input logic i2s_sd, // ADC serial data
    input logic i2s_sample_enable, // Enable signal the sequential logic checks in order to capture the data from the ADC 

    output logic signed [31:0] sample_out = 32'd0, // Data ready for the biquad filter
    output logic sample_valid = 1'b0 // Data-valid signal that pulses high when a new audio sample is ready
);

//=======================================================================================================
// 1. Internal Signal Declarations
//=======================================================================================================

logic [31:0] shift_reg = 32'd0; // Shift register used to store serial data
logic [5:0] bit_count = 6'd0; // Register that stores how many of the ADC bits (of the 32) we've received
logic prev_fsync = 1'b0; // Register used to store the previous fsync value in order to be able to decipher the falling edge
logic frame_synced = 1'b0; // Register that stores whether we have observed a HIGH to LOW transition since the FPGA started.

//=======================================================================================================
// 2. Sequential Logic
//=======================================================================================================

always_ff @(posedge clk) begin 
    sample_valid <= 1'b0;
    // CONDITION 1: Is it time to sample another I2S bit?
    if (i2s_sample_enable) begin
        // Remember fsync for the next sampling event
        prev_fsync <= fsync;
        // CONDITION 2: Did WS transition from HIGH to LOW
        // since the previous sampling event?
        if (prev_fsync && !fsync) begin
            frame_synced <= 1'b1; // Established that we've had our first frame alignment
            bit_count <= 6'b1;
        end
        // Otherwise, continue receiving bits into the 
        // shift register and incrementing bit_count
        else if (frame_synced) begin
            if (bit_count >= 6'd1 && bit_count <= 6'd31) begin
                shift_reg <= {shift_reg[30:0], i2s_sd};
                bit_count <= bit_count + 1;
            end
            else if (bit_count == 6'd32) begin
                sample_out <= {shift_reg[30:0], i2s_sd};
                sample_valid <= 1'b1;
                bit_count <= 6'd33;
            end
        end
    end
end

endmodule