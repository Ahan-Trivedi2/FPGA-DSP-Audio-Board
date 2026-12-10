// Generates the I2S bit clock (BCLK) and word select (WS) from the system clock.
// Provides clock-enable pulses to synchronize serial data reception and transmission with BCLK edges.

module i2s_clock_gen (
    input logic clk, // System clock
  
    output logic i2s_bclk, // BCLK used for i2s communication with the stm32 and adc
    output logic i2s_ws = 1'b0, // Word select to denote left/right channel
    output logic i2s_sample_enable, // Pulses HIGH to trigger ADC data capture in the I2S receiver
    output logic i2s_bit_enable // One-cycle pulse that triggers the transmitter to update SD at each BCLK falling edge
);

//=======================================================================================================
// 1. Internal Signal Declarations
//=======================================================================================================

logic [1:0] clk_count = 2'd0; // 2-bit register that counts system-clock cycles to generate BCLK (BCLK is 1/4 of system-clock)
logic [5:0] frame_bit_count = 6'd0; // 6-bit register that counts the BCLK periods in order to generate the word select signal (64)

//=======================================================================================================
// 2. Combinational Logic
//=======================================================================================================

assign i2s_bclk = clk_count[1]; // This makes BCLK 1/4 of the frequency of our system clock

// Assert enable one system clock cycle before BCLK falls,
// so the transmitter updates SD on the edge that makes BCLK fall.
assign i2s_bit_enable = (clk_count == 2'd3);

// Assert enable one system clock cycle before BCLK rises,
// so the receiver samples ADC SDOUT on the edge that makes BCLK rise.
assign i2s_sample_enable = (clk_count == 2'd1);

//=======================================================================================================
// 3. Sequential Logic
//=======================================================================================================

always_ff @(posedge clk) begin
    // Increment the system-clock divider (this also helps generate BCLK)
    clk_count <= clk_count + 2'd1;
    // Increment the frame counter at each bclk rising edge
    if (clk_count == 2'd1) begin
        frame_bit_count <= frame_bit_count + 6'd1;
    end
    // Update WS at selected bclk falling edges
    if (clk_count == 2'd3) begin
        if (frame_bit_count == 6'd32) begin
            i2s_ws <= 1'b1; // LOW to HIGH transition: enter right-channel slot 
        end
        else if (frame_bit_count == 6'd0) begin
            i2s_ws <= 1'b0; // HIGH to LOW transition: enter left-channel slot
        end
    end  
end

endmodule

// Questions
// We cant clock the adc till the power rails have settled