// Implements a second-order IIR biquad filter using signed fixed-point arithmetic.
// Uses an FSM and a shared multiplier to compute each output sample while minimizing FPGA resource usage.

module biquad_filter (
    input logic clk, // System clock

    input logic sample_valid, // High when new sample is ready
    input logic signed [31:0] x_in, // Input data to filter
    output logic signed [31:0] y_out = 32'd0, // Output data for transmitter
    output logic output_valid = 1'b0 // Pulses HIGH for one system-clock cycle when a processed sample is ready
); 

//=======================================================================================================
// 1. Parameters
//=======================================================================================================

localparam int COEFF_FRAC_BITS = 20; // number of fractional bits for the fixed point arithmetic

// Biquad filter coefficients (signed 32 bit Q12.20 fixed-point)
// Coefficients are fixed at synthesis time and scaled by 2^20
parameter signed [31:0] b0 = 32'sd195763; // Current input coefficient
parameter signed [31:0] b1 = -32'sd391526; // Previous input coefficient
parameter signed [31:0] b2 = 32'sd195763; // Input coefficient from two samples ago
parameter signed [31:0] a1 = 32'sd485426; // Previous output feedback coefficient
parameter signed [31:0] a2 = 32'sd219902; // Output feedback coefficient from two samples ago

//=======================================================================================================
// 2. State Machine Definitions
//=======================================================================================================

// State names describe what the multiplier computes in that state.
// The accumulator is one state behind: it adds/subtracts the product
// that was registered into product_reg at the end of the previous state.

// ACC_A2 is the extra cycle that accumulates the final a2*y2 term.

typedef enum logic [2:0] {
    IDLE,
    MULT_B0,
    MULT_B1,
    MULT_B2,
    MULT_A1,
    MULT_A2,
    ACC_A2, // Accumulate the last product (a2*y2) from product_reg
    DONE
} state_t;

state_t state = IDLE; 

//=======================================================================================================
// 3. Internal Signal Declarations
//=======================================================================================================

// Shared multiplier signals
logic signed [31:0] operand_a; // Coefficient going into multiplier
logic signed [31:0] operand_b; // Corresponding input sample/previous output
logic signed [63:0] product; // 64-bit result of multiplying the two signed 32-bit operands
logic signed [63:0] product_reg = 64'sd0; // Pipeline register: holds last cycle's product so the 
                                          // multiply and accumulate happen in separate cycles

// Filter history registers
logic signed [31:0] x0 = 32'sd0; // Reg to store current input sample captured for processing
logic signed [31:0] x1 = 32'sd0; // Reg to store previous audio sample the difference equation uses
logic signed [31:0] x2 = 32'sd0; // Reg to store audio sample from two samples ago for the difference equation
logic signed [31:0] y1 = 32'sd0; // Reg for previous filter output
logic signed [31:0] y2 = 32'sd0; // Reg for filter output from two output cycles ago 

// 67-bit accumulator provides sufficient width for summing five signed 64-bit products
logic signed [66:0] accumulator = 67'sd0; // Accumulator register

logic signed [66:0] scaled_result; // Comb signal for right shifted output of difference equation

logic signed [31:0] saturated_result; // Clamp the scaled result to the signed 32-bit output range

//=======================================================================================================
// 4. Combinational Logic
//=======================================================================================================

// Combinational state decoding and operand selection logic.
// Describes two multiplexers controlled by the current FSM state.
// MUX 1: Selects which coefficients go into operand_a
// MUX 2: Selects which samples or previous outputs go into operand_b
always_comb begin
    case(state)
        MULT_B0: begin
            operand_a = b0;
            operand_b = x0;
        end
        MULT_B1: begin
            operand_a = b1;
            operand_b = x1;
        end
        MULT_B2: begin
            operand_a = b2;
            operand_b = x2;
        end
        MULT_A1: begin
            operand_a = a1;
            operand_b = y1;
        end
        MULT_A2: begin
            operand_a = a2;
            operand_b = y2;
        end

        default: begin
            operand_a = 32'sd0;
            operand_b = 32'sd0;
        end
    endcase
end

assign product = operand_a * operand_b; // Shared multiplier

assign scaled_result = accumulator >>> COEFF_FRAC_BITS; // Fixed-right arithmetic shift by 20 bits

// Combinational logic to clamp the signal if its too big
always_comb begin 
    if (scaled_result > 67'sd2147483647) begin 
        saturated_result = 32'sd2147483647;
    end 
    else if (scaled_result < -67'sd2147483648) begin
        saturated_result = 32'sh80000000; // most negative 32 bit number
    end 
    else begin
        saturated_result = scaled_result[31:0];
    end
end

//=======================================================================================================
// 5. Sequential Logic
//=======================================================================================================

// FSM state transitions and sequential datapath updates
always_ff @(posedge clk) begin
    output_valid <= 1'b0;

    // Capture the multiplier output every cycle. Whatever the 
    // current state multiplies gets accumulated in the next state
    product_reg <= product;

    case(state)
            IDLE: begin
                if (sample_valid) begin
                    x0 <= x_in;
                    x1 <= x0;
                    x2 <= x1;

                    state <= MULT_B0;
                end
            end
            MULT_B0: begin
                // Multiplier is computing b0*x0 this cycle, nothing to accumulate
                state <= MULT_B1;
            end
            MULT_B1: begin
                accumulator <= {{3{product_reg[63]}}, product_reg}; // load b0*x0
                state <= MULT_B2;
            end
            MULT_B2: begin
                accumulator <= accumulator + {{3{product_reg[63]}}, product_reg}; // + b1*x1
                state <= MULT_A1;
            end
            MULT_A1: begin
                accumulator <= accumulator + {{3{product_reg[63]}}, product_reg}; // + b2*x2
                state <= MULT_A2;
            end
            MULT_A2: begin
                accumulator <= accumulator - {{3{product_reg[63]}}, product_reg}; // - a1*y1
                state <= ACC_A2;
            end
            ACC_A2: begin
                accumulator <= accumulator - {{3{product_reg[63]}}, product_reg}; // - a2*y2
                state <= DONE;
            end
            DONE: begin
                y_out <= saturated_result;
    
                y1 <= saturated_result;
                y2 <= y1;

                output_valid <= 1'b1;
                state <= IDLE;
            end

            default: begin
                state <= IDLE;
            end
    endcase
end

endmodule