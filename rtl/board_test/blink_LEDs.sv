// Board bring-up test: blinks all three RGB LEDs together, 1 second on and 1 second off.
// Confirms the 12.288 MHz oscillator, FPGA solder joints, flash configuration, and LED circuits all work.

module blink_LEDs (
    input logic clk, // 12.288 MHz system clock from the oscillator on the board

    output logic led_r, // Red LED
    output logic led_g, // Green LED
    output logic led_b  // Blue LED
);

//=======================================================================================================
// 1. Parameters
//=======================================================================================================

localparam int CLK_FREQ_HZ = 12_288_000; // System clock frequency 
localparam int TOGGLE_COUNT = CLK_FREQ_HZ - 1; // Counter runs 0..TOGGLE_COUNT, which is CLK_FREQ_HZ cycles = 1 second
localparam int COUNTER_BITS = $clog2(CLK_FREQ_HZ); // Smallest width that can hold TOGGLE_COUNT (24 bits for 12.288 MHz)

//=======================================================================================================
// 2. Internal Signal Declarations
//=======================================================================================================

logic [COUNTER_BITS-1:0] counter = '0; // Counts clock cycles up to one second
logic led_state = 1'b0; // Shared on/off state for all three LEDs

//=======================================================================================================
// 3. Sequential Logic
//=======================================================================================================

// Count up every clock cycle. When one second has passed, reset the counter and flip the LEDs.
always_ff @(posedge clk) begin
    if (counter == TOGGLE_COUNT) begin
        counter <= '0;
        led_state <= ~led_state;
    end
    else begin
        counter <= counter + 1'b1;
    end
end

//=======================================================================================================
// 4. Output Assignments
//=======================================================================================================

// All three LEDs follow the same state, so they blink together
assign led_r = led_state;
assign led_g = led_state;
assign led_b = led_state;

endmodule