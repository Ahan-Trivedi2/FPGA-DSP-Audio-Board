module i2s_transmitter (
    input logic clk, // System clock
    input logic i2s_ws, // Word select to denote left/right channel
    output logic i2s_sd, // STM serial data
    input logic signed [31:0] sample_in, // Input data from the biquad
    input logic sample_valid,  // New processed sample is ready from the biquard
    input logic rst, 
    input logic i2s_bit_enable // Pulse to advance to the next audio bit
);

//=======================================================================================================
// 1. Internal Signal Declarations
//=======================================================================================================

logic [31:0] shift_reg; // Register holding the sample being serialized
logic [31:0] sample_buffer; // Register holding the latest process sample
logic [5:0] bit_count; // 6-bit register that counts the number of bits tranmitted in the i2s frame
logic prev_ws; // Previous WS value for detecting channel transitions
logic left_active; // HIGH after synchronization to a left channel boundary

//=======================================================================================================
// 2. Sequential Logic
//=======================================================================================================

always_ff @(posedge clk or posedge rst) begin
    // CONDITION 1: RESET
    if (rst) begin
        shift_reg <= 32'd0;
        sample_buffer <= 32'd0;
        bit_count <= 6'd0;
        prev_ws <= 1'b0;
        left_active <= 1'b0;
        i2s_sd <= 1'b0; 
    end
    else begin

        // CONDITION 2: Is a new processed sample available?
        if (sample_valid) begin // Capture the new processed audio sample from the biquad
            sample_buffer <= sample_in; // Store the new processed audio sample
        end
        prev_ws <= i2s_ws; // Remember WS from the previous system-clock cycle

        // CONDITION 3: Did WS transition from high to low?
        if (prev_ws && !i2s_ws) begin
            // Begining of the left-channel slot
            shift_reg <= sample_buffer;
            bit_count <= 6'd0; // Why is this a 6-bit signal
            left_active <= 1'b1;
        end

        // CONDITION 4: Did WS transition from low to high?
        if (!prev_ws && i2s_ws) begin
            // Begining of the right-channel slot
            bit_count <= 6'd0;
            left_active <= 1'b0; // Why is this a 6-bit signal
        end

        // CONDITION 5: Is it time to update serial data?
        if (i2s_bit_enable) begin
            // Left channel: transmit the processed sample
            if (left_active && bit_count < 6'd32) begin
                i2s_sd <= shift_reg[31]; // Make the MSB of the shift register ready to transmit
                shift_reg <= {shift_reg[30:0], 1'b0}; // Shift all bits over to the left and fill the LSB with a 0
                bit_count <= bit_count + 1;
            end
            else begin
                // Right channel or startup: transmit zeros (what does this mean)
                i2s_sd <= 1'b0;
            end
        end
    end
end

endmodule


//         if (i2s_bit_enable) begin 
//             // Update i2s_sd on the system-clock edge that causes BCLK to fall,
//             // allowing data to settle before the next BCLK rising edge.

            
//             if (bit_count == 6'd0) begin 
//                 shift_reg <= sample_buffer; 
//             end

//             // Put the MSB of our shift register on the trasnmitter output
//             else if (bit_count >= 6'd1 && bit_count <= 6'd32) begin
//                 i2s_sd <= shift_reg[31];
//                 shift_reg <= {shift_reg[30:0], 1'b0};
//             end
//             // Transmit zeros for the right channel
//             else if (bit_count >= 6'd33) begin
//                 i2s_sd <= 1'b0; 
//             end
//             bit_count <= bit_count + 6'd1; // Increment bit count
//         end
//     end
// end

// endmodule