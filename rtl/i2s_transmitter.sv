// Serializes 32-bit processed audio samples into an I2S data stream.
// Transmits audio on the left channel and zeros on the right channel.

module i2s_transmitter (
    input logic clk, // System clock
    input logic i2s_ws, // Word select to denote left/right channel
    output logic i2s_sd = 1'b0, // Serial audio data transmitted to the STM32

    input logic signed [31:0] sample_in, // Input data from the biquad
    input logic sample_valid, // One-cycle pulse indicating a new processed sample is available
    input logic i2s_bit_enable // One-cycle enable pulse indicating when to transmit the next I2S bit
);

//=======================================================================================================
// 1. Internal Signal Declarations
//=======================================================================================================

logic [31:0] shift_reg = 32'd0; // Register holding the sample being serialized
logic [31:0] sample_buffer = 32'd0; // Register holding the latest processed sample
logic [5:0] bit_count = 6'd0; // Counts transmitted left-channel audio bits (0–32)
logic prev_ws = 1'b0; // Previous WS value for detecting channel transitions
logic left_active = 1'b0; // Status flag indicating that left-channel transmission is active

//=======================================================================================================
// 2. Sequential Logic
//=======================================================================================================

always_ff @(posedge clk) begin
    // CONDITION 1: Is a new processed sample available?
    if (sample_valid) begin 
        sample_buffer <= sample_in; 
    end
    prev_ws <= i2s_ws; // Remember WS from the previous system-clock cycle

    // CONDITION 2: Did WS transition from HIGH to LOW (start of left channel)?
    if (prev_ws && !i2s_ws) begin
        // Beginning of the left-channel slot
        shift_reg <= sample_buffer;
        bit_count <= 6'd0; 
        left_active <= 1'b1;
    end

    // CONDITION 3: Did WS transition from LOW to HIGH (start of right channel)?
    if (!prev_ws && i2s_ws) begin
        // Beginning of the right-channel slot
        bit_count <= 6'd0;
        left_active <= 1'b0;
    end

    // CONDITION 4: Is it time to update serial data?
    if (i2s_bit_enable) begin
        // Left channel: transmit the processed sample
        if (left_active && bit_count < 6'd32) begin
            i2s_sd <= shift_reg[31]; // Output the current MSB
            shift_reg <= {shift_reg[30:0], 1'b0}; // Shift all bits over to the left and fill the LSB with a 0
            bit_count <= bit_count + 6'd1;
        end
        else begin
            // Transmit zeros during the right-channel slot or before
            // synchronization to the first left-channel boundary.
            i2s_sd <= 1'b0;
        end
    end
end

endmodule