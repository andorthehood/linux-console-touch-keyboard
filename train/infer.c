/* Stateless CPU inference. Only libc and libm are needed at runtime.
   cc -O3 -fPIC -shared train/infer.c -o nextchar.so -lm */
#include <math.h>
#include <stddef.h>
#include <string.h>
#include "model.h"

int nextchar(const Model *p, size_t bytes, const unsigned char *text, size_t n,
             float scores[V-1]) {
    if (!p || bytes != sizeof(*p) || !text || n == 0 || n > 32 || !scores) return 0;
    float h[H] = {0}, u[G];
    for (size_t t = 0; t < n; ++t) {
        if (text[t] >= V) return 0;
        const float *e = p->embed[text[t]];
        memset(u, 0, sizeof u);
        for (int i = 0; i < H; ++i)
            for (int j = 0; j < G; ++j)
                u[j] += h[i] * p->recurrent[i][j];
        for (int i = 0; i < H; ++i) {
            float reset = 1.f/(1.f + expf(-u[i] - e[i]));
            float keep = 1.f/(1.f + expf(-u[i+H] - e[i+H]));
            float value = tanhf(e[i+2*H] + reset * u[i+2*H]);
            h[i] = value + keep * (h[i] - value);
        }
    }
    /* The keyboard only expands letters. Normalize conditional on a..z. */
    float maximum = -INFINITY, sum = 0;
    for (int j = 1; j < V; ++j) {
        float s = p->bias[j];
        for (int i = 0; i < H; ++i) s += h[i] * p->out[i][j];
        scores[j-1] = s;
        if (s > maximum) maximum = s;
    }
    for (int j = 0; j < V-1; ++j) {
        scores[j] = expf(scores[j] - maximum);
        sum += scores[j];
    }
    if (!isfinite(sum) || sum <= 0) return 0;
    for (int j = 0; j < V-1; ++j) scores[j] /= sum;
    return 1;
}
