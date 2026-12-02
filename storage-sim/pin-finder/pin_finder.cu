/*
 * pin_finder.cu - CUDA PIN pin-finder for Trezor One legacy encrypted storage.
 *
 * Each GPU thread tests ONE candidate PIN: it runs PBKDF2-HMAC-SHA256 (20000
 * iters for v5, 10000x2 for v4) + the ChaCha20-Poly1305 PVC check, exactly the
 * device-function code in trezor_pin.h / crypto.h. The host enumerates the
 * search space (mask or length range), splits it into chunks, and launches the
 * kernel per chunk. The same trezor_pvc_check runs on the CPU reference
 * (pin_finder_cpu.c) and in the primitive tests, so passing those proves this
 * kernel's arithmetic.
 *
 * Build:  make            (nvcc, arch sm_75 for RTX 2070)
 * Run:    ./pin-finder --image storage.bin --uid <hex> [--otp3 <hex>] \
 *                   (--mask 1?3?5? | --len-min 4 --len-max 6) [--alphabet 123456789]
 */
#include <cuda_runtime.h>
#include <time.h>
#include "crack_host.h"   /* host-only parsing; includes crypto.h + trezor_pin.h */

#define CUDA_CHECK(call)                                                      \
  do {                                                                        \
    cudaError_t _e = (call);                                                  \
    if (_e != cudaSuccess) {                                                  \
      fprintf(stderr, "CUDA error %s at %s:%d\n", cudaGetErrorString(_e),     \
              __FILE__, __LINE__);                                            \
      exit(3);                                                                \
    }                                                                         \
  } while (0)

/* Result written by the winning thread. found: 0 = none, 1 = hit. */
typedef struct {
  int found;
  uint32_t pin_len;
  uint8_t pin[TZ_MAX_PIN];
} crack_result_t;

/* __launch_bounds__(256, TZ_LB_MIN): fit <=256 threads/block with >=TZ_LB_MIN
 * resident blocks/SM. Higher min => more occupancy but fewer registers (risks
 * spill); lower min => more registers per thread (less/no spill). Tunable at
 * build time with -DTZ_LB_MIN=N; 2 was the measured sweet spot (no spill). */
#ifndef TZ_LB_MIN
#define TZ_LB_MIN 2
#endif
__global__ void __launch_bounds__(256, TZ_LB_MIN)
    crack_kernel(trezor_target_t target, mask_spec_t spec,
                 uint64_t base, uint64_t count,
                 crack_result_t *res) {
  uint64_t tid = (uint64_t)blockIdx.x * blockDim.x + threadIdx.x;
  if (tid >= count) return;
  if (res->found) return; /* cheap early-out once someone wins */
  uint64_t idx = base + tid;

  uint8_t pin[TZ_MAX_PIN];
  uint32_t plen;
  mask_expand(&spec, idx, pin, &plen);

  if (trezor_pvc_check(&target, pin, plen)) {
    if (atomicCAS(&res->found, 0, 1) == 0) {
      res->pin_len = plen;
      for (uint32_t i = 0; i < plen; i++) res->pin[i] = pin[i];
    }
  }
}

#if defined(_WIN32)
#include <windows.h>
static double now_s(void) {
  LARGE_INTEGER freq, ctr;
  QueryPerformanceFrequency(&freq);
  QueryPerformanceCounter(&ctr);
  return (double)ctr.QuadPart / (double)freq.QuadPart;
}
#else
static double now_s(void) {
  struct timespec ts;
  clock_gettime(CLOCK_MONOTONIC, &ts);
  return ts.tv_sec + ts.tv_nsec * 1e-9;
}
#endif

/* Public entry used by both the real run and `selftest` (via gpu_crack_run). */
extern "C" int gpu_crack_run(const trezor_target_t *target,
                             const mask_spec_t *specs, int nspecs,
                             uint8_t out_pin[TZ_MAX_PIN], uint32_t *out_len,
                             int verbose) {
  const int THREADS = 256;
  const uint64_t CHUNK = 1ULL << 22; /* 4,194,304 candidates per launch */

  crack_result_t *d_res = NULL;
  CUDA_CHECK(cudaMalloc(&d_res, sizeof(crack_result_t)));
  crack_result_t h_res;
  memset(&h_res, 0, sizeof(h_res));
  CUDA_CHECK(cudaMemcpy(d_res, &h_res, sizeof(h_res), cudaMemcpyHostToDevice));

  double t0 = now_s();
  uint64_t searched = 0;
  int hit = 0;
  for (int s = 0; s < nspecs && !hit; s++) {
    uint64_t total = mask_total(&specs[s]);
    for (uint64_t base = 0; base < total && !hit; base += CHUNK) {
      uint64_t count = total - base;
      if (count > CHUNK) count = CHUNK;
      uint64_t blocks = (count + THREADS - 1) / THREADS;
      crack_kernel<<<(unsigned)blocks, THREADS>>>(*target, specs[s], base,
                                                  count, d_res);
      CUDA_CHECK(cudaGetLastError());
      CUDA_CHECK(cudaMemcpy(&h_res, d_res, sizeof(h_res),
                            cudaMemcpyDeviceToHost));
      searched += count;
      if (h_res.found) hit = 1;
      if (verbose) {
        double dt = now_s() - t0;
        fprintf(stderr, "\r  %llu candidates, %.0f cand/s   ",
                (unsigned long long)searched,
                dt > 0 ? searched / dt : 0.0);
        fflush(stderr);
      }
    }
  }
  if (verbose) fprintf(stderr, "\n");
  CUDA_CHECK(cudaFree(d_res));
  if (hit) {
    *out_len = h_res.pin_len;
    memcpy(out_pin, h_res.pin, h_res.pin_len);
    return 1;
  }
  return 0;
}

int main(int argc, char **argv) {
  crack_cfg_t cfg;
  if (crack_cfg_parse(argc, argv, &cfg) != 0) return 2;
  trezor_target_t target;
  if (crack_build_target(&cfg, &target) != 0) return 2;

  int dev = 0;
  cudaDeviceProp prop;
  if (cudaGetDeviceProperties(&prop, dev) == cudaSuccess)
    fprintf(stderr, "GPU: %s (sm_%d%d)\n", prop.name, prop.major, prop.minor);

  /* benchmark: run a block of candidates against a deliberately non-matching
   * target (so the early-out never fires and timing reflects a full sweep). */
  if (cfg.bench > 0) {
    uint32_t alen = (uint32_t)strlen(cfg.alphabet);
    /* choose num_q so alen^num_q >= bench count (capped at 10 digits) */
    uint32_t nq = 1;
    uint64_t space = alen;
    while (space < (uint64_t)cfg.bench && nq < TZ_MAX_MASK) { space *= alen; nq++; }
    mask_spec_t s;
    memset(&s, 0, sizeof(s));
    s.tmpl_len = nq; s.num_q = nq;
    for (uint32_t i = 0; i < nq; i++) { s.qpos[i] = (uint8_t)i; s.tmpl[i] = (uint8_t)cfg.alphabet[0]; }
    s.alpha_len = alen;
    for (uint32_t i = 0; i < alen; i++) s.alphabet[i] = (uint8_t)cfg.alphabet[i];
    uint64_t total = mask_total(&s);
    trezor_target_t bt = target;
    for (int i = 0; i < 8; i++) bt.pvc[i] = (uint8_t)(target.pvc[i] ^ 0xAA);
    uint8_t p[TZ_MAX_PIN]; uint32_t pl;
    double t0 = now_s();
    gpu_crack_run(&bt, &s, 1, p, &pl, 0);
    double dt = now_s() - t0;
    printf("GPU bench: %llu candidates in %.3fs = %.0f cand/s\n",
           (unsigned long long)total, dt, dt > 0 ? total / dt : 0.0);
    return 0;
  }

  mask_spec_t specs[TZ_MAX_MASK + 1];
  int nspecs = build_masks(cfg.mask, cfg.len_min, cfg.len_max, cfg.alphabet,
                           specs, TZ_MAX_MASK + 1);
  if (nspecs <= 0) { fprintf(stderr, "no search space (need --mask or --len*)\n"); return 2; }

  uint64_t grand = 0;
  for (int s = 0; s < nspecs; s++) grand += mask_total(&specs[s]);
  fprintf(stderr, "searching %llu candidates over %d template(s), alphabet '%s'\n",
          (unsigned long long)grand, nspecs, cfg.alphabet);

  uint8_t pin[TZ_MAX_PIN];
  uint32_t plen;
  double t0 = now_s();
  int hit = gpu_crack_run(&target, specs, nspecs, pin, &plen, 1);
  double dt = now_s() - t0;
  if (hit) {
    char buf[TZ_MAX_PIN + 1];
    memcpy(buf, pin, plen);
    buf[plen] = 0;
    printf("*** PIN FOUND: %s  (KDF v%d, %.1fs)\n", buf, target.version, dt);
    return 0;
  }
  printf("PIN not found in %llu candidates (%.1fs)\n",
         (unsigned long long)grand, dt);
  return 1;
}
