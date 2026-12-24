/* Row-major reset-after GRU. Input 0 is a word break, 1..26 are a..z. */
#define V 27
#define H 64
#define G (3*H)
typedef struct {
    float embed[V][G], recurrent[H][G], out[H][V], bias[V];
} Model;
