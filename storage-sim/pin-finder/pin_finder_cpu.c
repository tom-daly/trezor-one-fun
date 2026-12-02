/*
 * pin_finder_cpu.c - CPU build of the pin-finder. Single-threaded reference that runs
 * the IDENTICAL device-function code (trezor_pvc_check / mask_expand from
 * trezor_pin.h) the GPU kernel runs, just in a host loop. Used:
 *   - as the end-to-end correctness oracle (finds a generated known PIN here,
 *     with no GPU), and
 *   - by `make selftest` on the user's machine as the cross-check reference.
 *
 * Build:  cc -O3 -I. pin_finder_cpu.c -o pin-finder-cpu
 * Run:    ./pin-finder-cpu --image storage.bin --uid <hex> [--otp3 <hex>] \
 *                       (--mask 1?3?5? | --len-min 4 --len-max 6) [--alphabet 123456789]
 */
#include <time.h>
#include "crack_host.h"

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

int main(int argc, char **argv) {
  crack_cfg_t cfg;
  if (crack_cfg_parse(argc, argv, &cfg) != 0) return 2;
  trezor_target_t target;
  if (crack_build_target(&cfg, &target) != 0) return 2;

  /* benchmark mode: time N PVC checks (worst case: wrong PINs run full KDF) */
  if (cfg.bench > 0) {
    uint8_t pin[TZ_MAX_PIN] = {'1', '2', '3', '4', '5', '6'};
    volatile int acc = 0;
    double t0 = now_s();
    for (int i = 0; i < cfg.bench; i++) {
      pin[0] = (uint8_t)('1' + (i % 9));
      acc ^= trezor_pvc_check(&target, pin, 6);
    }
    double dt = now_s() - t0;
    printf("CPU bench: %d candidates in %.3fs = %.1f cand/s (1 thread)\n",
           cfg.bench, dt, cfg.bench / dt);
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

  double t0 = now_s();
  uint64_t done = 0;
  for (int s = 0; s < nspecs; s++) {
    uint64_t total = mask_total(&specs[s]);
    for (uint64_t idx = 0; idx < total; idx++) {
      uint8_t pin[TZ_MAX_PIN];
      uint32_t plen;
      mask_expand(&specs[s], idx, pin, &plen);
      if (trezor_pvc_check(&target, pin, plen)) {
        double dt = now_s() - t0;
        char buf[TZ_MAX_PIN + 1];
        memcpy(buf, pin, plen);
        buf[plen] = 0;
        printf("*** PIN FOUND: %s  (KDF v%d, %llu candidates, %.1fs)\n", buf,
               target.version, (unsigned long long)(done + idx + 1), dt);
        return 0;
      }
    }
    done += total;
  }
  double dt = now_s() - t0;
  printf("PIN not found in %llu candidates (%.1fs)\n",
         (unsigned long long)grand, dt);
  return 1;
}
