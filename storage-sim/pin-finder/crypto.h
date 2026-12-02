/*
 * crypto.h - self-contained crypto primitives for the Trezor One PIN pin-finder.
 *
 * Every function is marked HD (host+device). Under nvcc HD expands to
 * `__host__ __device__`, so the EXACT same source compiles into the CUDA
 * kernel and into the plain-C CPU reference / test binaries. Passing the
 * published-vector tests on the CPU build therefore proves the identical code
 * the GPU kernel runs.
 *
 * Primitives (all endian-safe via explicit byte loads/stores):
 *   - SHA-256               (FIPS 180-4)
 *   - HMAC-SHA-256          (RFC 2104)
 *   - PBKDF2-HMAC-SHA256    (RFC 8018) - a general version (any salt/dkLen) and
 *                           a fast version specialised for the pin-finder's shape
 *   - ChaCha20 block        (RFC 7539 / RFC 8439)
 *   - Poly1305              (RFC 7539, poly1305-donna-32, public domain)
 *   - ChaCha20-Poly1305 tag (RFC 7539 AEAD tag only)
 *
 * No dynamic allocation, no libc beyond memcpy/memset-equivalents (written
 * inline so device code has no host dependency).
 */
#ifndef PIN_FINDER_CRYPTO_H
#define PIN_FINDER_CRYPTO_H

#include <stdint.h>
#include <stddef.h>

#if defined(__CUDACC__)
#define HD __host__ __device__
#else
#define HD
#endif

/* ---- tiny inline mem helpers (so device code needs no <string.h>) ---- */
HD static inline void cr_memcpy(void *d, const void *s, size_t n) {
  uint8_t *dd = (uint8_t *)d;
  const uint8_t *ss = (const uint8_t *)s;
  for (size_t i = 0; i < n; i++) dd[i] = ss[i];
}
HD static inline void cr_memset(void *d, int v, size_t n) {
  uint8_t *dd = (uint8_t *)d;
  for (size_t i = 0; i < n; i++) dd[i] = (uint8_t)v;
}

/* =========================== SHA-256 =========================== */

HD static inline uint32_t sha_rotr(uint32_t x, uint32_t n) {
  return (x >> n) | (x << (32 - n));
}

typedef struct {
  uint32_t state[8];
  uint64_t bitlen;
  uint8_t buf[64];
  size_t buflen;
} sha256_ctx;

HD static inline void sha256_transform(uint32_t state[8],
                                       const uint8_t block[64]) {
  /* Round constants as a function-local const array: valid and identical in
   * host C, host C++ and CUDA device code (a file-scope static const table read
   * from a __device__ function is not portably accepted by nvcc). */
  const uint32_t SHA256_K[64] = {
      0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1,
      0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3,
      0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786,
      0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
      0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147,
      0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13,
      0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b,
      0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
      0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a,
      0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208,
      0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2};
  /* 16-word ROLLING message schedule (not w[64]): keeps per-thread register
   * pressure low so the kernel gets high GPU occupancy. w[i&15] holds w[i-16];
   * each round i>=16 overwrites it in place with the freshly derived word.
   * Mathematically identical to the full-schedule form (CPU KATs verify). */
  uint32_t w[16];
#pragma unroll
  for (int i = 0; i < 16; i++) {
    w[i] = ((uint32_t)block[i * 4] << 24) |
           ((uint32_t)block[i * 4 + 1] << 16) |
           ((uint32_t)block[i * 4 + 2] << 8) | ((uint32_t)block[i * 4 + 3]);
  }
  uint32_t a = state[0], b = state[1], c = state[2], d = state[3];
  uint32_t e = state[4], f = state[5], g = state[6], h = state[7];
#pragma unroll
  for (int i = 0; i < 64; i++) {
    uint32_t wi;
    if (i < 16) {
      wi = w[i & 15];
    } else {
      uint32_t w15 = w[(i + 1) & 15];  /* w[i-15] */
      uint32_t w2 = w[(i + 14) & 15];  /* w[i-2]  */
      uint32_t s0 = sha_rotr(w15, 7) ^ sha_rotr(w15, 18) ^ (w15 >> 3);
      uint32_t s1 = sha_rotr(w2, 17) ^ sha_rotr(w2, 19) ^ (w2 >> 10);
      wi = w[i & 15] + s0 + w[(i + 9) & 15] + s1; /* w[i-16]+s0+w[i-7]+s1 */
      w[i & 15] = wi;
    }
    uint32_t S1 = sha_rotr(e, 6) ^ sha_rotr(e, 11) ^ sha_rotr(e, 25);
    uint32_t ch = (e & f) ^ ((~e) & g);
    uint32_t t1 = h + S1 + ch + SHA256_K[i] + wi;
    uint32_t S0 = sha_rotr(a, 2) ^ sha_rotr(a, 13) ^ sha_rotr(a, 22);
    uint32_t maj = (a & b) ^ (a & c) ^ (b & c);
    uint32_t t2 = S0 + maj;
    h = g; g = f; f = e; e = d + t1; d = c; c = b; b = a; a = t1 + t2;
  }
  state[0] += a; state[1] += b; state[2] += c; state[3] += d;
  state[4] += e; state[5] += f; state[6] += g; state[7] += h;
}

HD static inline void sha256_init(sha256_ctx *c) {
  c->state[0] = 0x6a09e667; c->state[1] = 0xbb67ae85;
  c->state[2] = 0x3c6ef372; c->state[3] = 0xa54ff53a;
  c->state[4] = 0x510e527f; c->state[5] = 0x9b05688c;
  c->state[6] = 0x1f83d9ab; c->state[7] = 0x5be0cd19;
  c->bitlen = 0;
  c->buflen = 0;
}

HD static inline void sha256_update(sha256_ctx *c, const uint8_t *data,
                                    size_t len) {
  for (size_t i = 0; i < len; i++) {
    c->buf[c->buflen++] = data[i];
    if (c->buflen == 64) {
      sha256_transform(c->state, c->buf);
      c->bitlen += 512;
      c->buflen = 0;
    }
  }
}

HD static inline void sha256_final(sha256_ctx *c, uint8_t out[32]) {
  uint64_t total_bits = c->bitlen + (uint64_t)c->buflen * 8;
  c->buf[c->buflen++] = 0x80;
  if (c->buflen > 56) {
    while (c->buflen < 64) c->buf[c->buflen++] = 0;
    sha256_transform(c->state, c->buf);
    c->buflen = 0;
  }
  while (c->buflen < 56) c->buf[c->buflen++] = 0;
  for (int i = 7; i >= 0; i--)
    c->buf[c->buflen++] = (uint8_t)(total_bits >> (i * 8));
  sha256_transform(c->state, c->buf);
  for (int i = 0; i < 8; i++) {
    out[i * 4] = (uint8_t)(c->state[i] >> 24);
    out[i * 4 + 1] = (uint8_t)(c->state[i] >> 16);
    out[i * 4 + 2] = (uint8_t)(c->state[i] >> 8);
    out[i * 4 + 3] = (uint8_t)(c->state[i]);
  }
}

HD static inline void sha256(const uint8_t *data, size_t len, uint8_t out[32]) {
  sha256_ctx c;
  sha256_init(&c);
  sha256_update(&c, data, len);
  sha256_final(&c, out);
}

/* =========================== HMAC-SHA-256 (general) =========================== */

HD static inline void hmac_sha256(const uint8_t *key, size_t keylen,
                                  const uint8_t *msg, size_t msglen,
                                  uint8_t out[32]) {
  uint8_t k0[64];
  cr_memset(k0, 0, 64);
  if (keylen > 64) {
    sha256(key, keylen, k0);
  } else {
    cr_memcpy(k0, key, keylen);
  }
  uint8_t ipad[64], opad[64];
  for (int i = 0; i < 64; i++) {
    ipad[i] = k0[i] ^ 0x36;
    opad[i] = k0[i] ^ 0x5c;
  }
  uint8_t inner[32];
  sha256_ctx c;
  sha256_init(&c);
  sha256_update(&c, ipad, 64);
  sha256_update(&c, msg, msglen);
  sha256_final(&c, inner);
  sha256_init(&c);
  sha256_update(&c, opad, 64);
  sha256_update(&c, inner, 32);
  sha256_final(&c, out);
}

/* =================== PBKDF2-HMAC-SHA256 (general) ===================
 * Any salt length, any iteration count, any dkLen. Built on the general
 * HMAC above; used for the KAT tests. (The pin-finder uses the fast variant
 * below, which is tested against the SAME vectors.) */
HD static inline void pbkdf2_hmac_sha256_generic(const uint8_t *pw,
                                                 size_t pwlen,
                                                 const uint8_t *salt,
                                                 size_t saltlen, uint32_t iters,
                                                 uint8_t *out, size_t dklen) {
  uint32_t blocks = (uint32_t)((dklen + 31) / 32);
  for (uint32_t b = 1; b <= blocks; b++) {
    /* U1 = HMAC(pw, salt || INT_32_BE(b)) */
    uint8_t msg[128];
    size_t ml = 0;
    /* saltlen is small for our vectors (<= ~100); guarded by buffer size */
    for (size_t i = 0; i < saltlen && ml < 124; i++) msg[ml++] = salt[i];
    msg[ml++] = (uint8_t)(b >> 24);
    msg[ml++] = (uint8_t)(b >> 16);
    msg[ml++] = (uint8_t)(b >> 8);
    msg[ml++] = (uint8_t)(b);
    uint8_t u[32], t[32];
    hmac_sha256(pw, pwlen, msg, ml, u);
    cr_memcpy(t, u, 32);
    for (uint32_t it = 1; it < iters; it++) {
      hmac_sha256(pw, pwlen, u, 32, u);
      for (int i = 0; i < 32; i++) t[i] ^= u[i];
    }
    size_t off = (size_t)(b - 1) * 32;
    size_t n = dklen - off;
    if (n > 32) n = 32;
    for (size_t i = 0; i < n; i++) out[off + i] = t[i];
  }
}

/* =================== PBKDF2-HMAC-SHA256 (fast) ===================
 * Specialised for the pin-finder's hot loop:
 *   - password (PIN) is short (<= 64 bytes),
 *   - every HMAC message is a single SHA-256 block (msglen <= 55),
 *     true here because U1 message = salt(36)+4 = 40, and later Ui = 32.
 * Precomputes the HMAC ipad/opad midstates ONCE per candidate, then each of
 * the 2*iters inner/outer compressions is a single sha256_transform.
 * This is numerically identical to pbkdf2_hmac_sha256_generic for that shape
 * (verified against the same published vectors in the test suite). */
HD static inline void hmac_short_block(const uint32_t ipad_state[8],
                                       const uint32_t opad_state[8],
                                       const uint8_t *msg, size_t msglen,
                                       uint8_t out[32]) {
  /* inner: one more block after the (precomputed) ipad block.
   * total message bytes hashed = 64 + msglen; msglen <= 55 so it fits. */
  uint8_t block[64];
  cr_memset(block, 0, 64);
  for (size_t i = 0; i < msglen; i++) block[i] = msg[i];
  block[msglen] = 0x80;
  uint64_t bits = (uint64_t)(64 + msglen) * 8;
  for (int i = 0; i < 8; i++) block[56 + i] = (uint8_t)(bits >> ((7 - i) * 8));
  uint32_t st[8];
  for (int i = 0; i < 8; i++) st[i] = ipad_state[i];
  sha256_transform(st, block);
  uint8_t inner[32];
  for (int i = 0; i < 8; i++) {
    inner[i * 4] = (uint8_t)(st[i] >> 24);
    inner[i * 4 + 1] = (uint8_t)(st[i] >> 16);
    inner[i * 4 + 2] = (uint8_t)(st[i] >> 8);
    inner[i * 4 + 3] = (uint8_t)(st[i]);
  }
  /* outer: hash (opad block already consumed) + 32-byte inner digest. */
  cr_memset(block, 0, 64);
  for (int i = 0; i < 32; i++) block[i] = inner[i];
  block[32] = 0x80;
  bits = (uint64_t)(64 + 32) * 8;
  for (int i = 0; i < 8; i++) block[56 + i] = (uint8_t)(bits >> ((7 - i) * 8));
  for (int i = 0; i < 8; i++) st[i] = opad_state[i];
  sha256_transform(st, block);
  for (int i = 0; i < 8; i++) {
    out[i * 4] = (uint8_t)(st[i] >> 24);
    out[i * 4 + 1] = (uint8_t)(st[i] >> 16);
    out[i * 4 + 2] = (uint8_t)(st[i] >> 8);
    out[i * 4 + 3] = (uint8_t)(st[i]);
  }
}

HD static inline void pbkdf2_hmac_sha256_fast(const uint8_t *pw, size_t pwlen,
                                              const uint8_t *salt,
                                              size_t saltlen, uint32_t iters,
                                              uint8_t *out, size_t dklen) {
  /* Build HMAC key block K0 and the ipad/opad midstates. */
  uint8_t k0[64];
  cr_memset(k0, 0, 64);
  if (pwlen > 64) {
    sha256(pw, pwlen, k0);
  } else {
    for (size_t i = 0; i < pwlen; i++) k0[i] = pw[i];
  }
  uint8_t ipad[64], opad[64];
  for (int i = 0; i < 64; i++) {
    ipad[i] = k0[i] ^ 0x36;
    opad[i] = k0[i] ^ 0x5c;
  }
  uint32_t ipad_state[8], opad_state[8];
  ipad_state[0] = 0x6a09e667; ipad_state[1] = 0xbb67ae85;
  ipad_state[2] = 0x3c6ef372; ipad_state[3] = 0xa54ff53a;
  ipad_state[4] = 0x510e527f; ipad_state[5] = 0x9b05688c;
  ipad_state[6] = 0x1f83d9ab; ipad_state[7] = 0x5be0cd19;
  for (int i = 0; i < 8; i++) opad_state[i] = ipad_state[i];
  sha256_transform(ipad_state, ipad);
  sha256_transform(opad_state, opad);

  uint32_t blocks = (uint32_t)((dklen + 31) / 32);
  for (uint32_t b = 1; b <= blocks; b++) {
    uint8_t msg[64]; /* salt(<=55) || INT_32_BE(b) */
    size_t ml = 0;
    for (size_t i = 0; i < saltlen; i++) msg[ml++] = salt[i];
    msg[ml++] = (uint8_t)(b >> 24);
    msg[ml++] = (uint8_t)(b >> 16);
    msg[ml++] = (uint8_t)(b >> 8);
    msg[ml++] = (uint8_t)(b);
    uint8_t u[32], t[32];
    hmac_short_block(ipad_state, opad_state, msg, ml, u);
    for (int i = 0; i < 32; i++) t[i] = u[i];
    for (uint32_t it = 1; it < iters; it++) {
      hmac_short_block(ipad_state, opad_state, u, 32, u);
      for (int i = 0; i < 32; i++) t[i] ^= u[i];
    }
    size_t off = (size_t)(b - 1) * 32;
    size_t n = dklen - off;
    if (n > 32) n = 32;
    for (size_t i = 0; i < n; i++) out[off + i] = t[i];
  }
}

/* =========================== ChaCha20 block =========================== */

HD static inline uint32_t cc_rotl(uint32_t x, int n) {
  return (x << n) | (x >> (32 - n));
}

HD static inline uint32_t cc_u32le(const uint8_t *p) {
  return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) |
         ((uint32_t)p[3] << 24);
}

/* Produce one 64-byte ChaCha20 keystream block (RFC 7539 2.3).
 * key = 32 bytes, nonce = 12 bytes, counter = 32-bit block counter. */
HD static inline void chacha20_block(const uint8_t key[32], uint32_t counter,
                                     const uint8_t nonce[12],
                                     uint8_t out[64]) {
  uint32_t s[16];
  s[0] = 0x61707865; s[1] = 0x3320646e; s[2] = 0x79622d32; s[3] = 0x6b206574;
  for (int i = 0; i < 8; i++) s[4 + i] = cc_u32le(key + i * 4);
  s[12] = counter;
  s[13] = cc_u32le(nonce + 0);
  s[14] = cc_u32le(nonce + 4);
  s[15] = cc_u32le(nonce + 8);
  uint32_t x[16];
  for (int i = 0; i < 16; i++) x[i] = s[i];
#define CC_QR(a, b, c, d)                     \
  x[a] += x[b]; x[d] ^= x[a]; x[d] = cc_rotl(x[d], 16); \
  x[c] += x[d]; x[b] ^= x[c]; x[b] = cc_rotl(x[b], 12); \
  x[a] += x[b]; x[d] ^= x[a]; x[d] = cc_rotl(x[d], 8);  \
  x[c] += x[d]; x[b] ^= x[c]; x[b] = cc_rotl(x[b], 7);
  for (int i = 0; i < 10; i++) {
    CC_QR(0, 4, 8, 12) CC_QR(1, 5, 9, 13) CC_QR(2, 6, 10, 14)
        CC_QR(3, 7, 11, 15) CC_QR(0, 5, 10, 15) CC_QR(1, 6, 11, 12)
            CC_QR(2, 7, 8, 13) CC_QR(3, 4, 9, 14)
  }
#undef CC_QR
  for (int i = 0; i < 16; i++) {
    uint32_t v = x[i] + s[i];
    out[i * 4] = (uint8_t)(v);
    out[i * 4 + 1] = (uint8_t)(v >> 8);
    out[i * 4 + 2] = (uint8_t)(v >> 16);
    out[i * 4 + 3] = (uint8_t)(v >> 24);
  }
}

/* ChaCha20 stream encrypt/decrypt (RFC 7539 2.4), counter starts at
 * `initial_counter`. Only needed for a KAT; the pin-finder does not use it. */
HD static inline void chacha20_xor(const uint8_t key[32],
                                   uint32_t initial_counter,
                                   const uint8_t nonce[12], const uint8_t *in,
                                   uint8_t *out, size_t len) {
  uint8_t ks[64];
  size_t off = 0;
  uint32_t counter = initial_counter;
  while (off < len) {
    chacha20_block(key, counter, nonce, ks);
    size_t n = len - off;
    if (n > 64) n = 64;
    for (size_t i = 0; i < n; i++) out[off + i] = in[off + i] ^ ks[i];
    off += n;
    counter++;
  }
}

/* =========================== Poly1305 ===========================
 * poly1305-donna-32 (Andrew Moon, public domain), inlined. */
typedef struct {
  uint32_t r[5];
  uint32_t h[5];
  uint32_t pad[4];
  size_t leftover;
  uint8_t buffer[16];
  uint8_t final;
} poly1305_ctx;

HD static inline uint32_t pl_u32le(const uint8_t *p) {
  return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) |
         ((uint32_t)p[3] << 24);
}
HD static inline void pl_u32to8(uint8_t *p, uint32_t v) {
  p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8);
  p[2] = (uint8_t)(v >> 16); p[3] = (uint8_t)(v >> 24);
}

HD static inline void poly1305_init(poly1305_ctx *st, const uint8_t key[32]) {
  st->r[0] = (pl_u32le(&key[0])) & 0x3ffffff;
  st->r[1] = (pl_u32le(&key[3]) >> 2) & 0x3ffff03;
  st->r[2] = (pl_u32le(&key[6]) >> 4) & 0x3ffc0ff;
  st->r[3] = (pl_u32le(&key[9]) >> 6) & 0x3f03fff;
  st->r[4] = (pl_u32le(&key[12]) >> 8) & 0x00fffff;
  st->h[0] = st->h[1] = st->h[2] = st->h[3] = st->h[4] = 0;
  st->pad[0] = pl_u32le(&key[16]);
  st->pad[1] = pl_u32le(&key[20]);
  st->pad[2] = pl_u32le(&key[24]);
  st->pad[3] = pl_u32le(&key[28]);
  st->leftover = 0;
  st->final = 0;
}

HD static inline void poly1305_blocks(poly1305_ctx *st, const uint8_t *m,
                                      size_t bytes) {
  const uint32_t hibit = st->final ? 0 : (1U << 24);
  uint32_t r0 = st->r[0], r1 = st->r[1], r2 = st->r[2], r3 = st->r[3],
           r4 = st->r[4];
  uint32_t s1 = r1 * 5, s2 = r2 * 5, s3 = r3 * 5, s4 = r4 * 5;
  uint32_t h0 = st->h[0], h1 = st->h[1], h2 = st->h[2], h3 = st->h[3],
           h4 = st->h[4];
  while (bytes >= 16) {
    h0 += (pl_u32le(m + 0)) & 0x3ffffff;
    h1 += (pl_u32le(m + 3) >> 2) & 0x3ffffff;
    h2 += (pl_u32le(m + 6) >> 4) & 0x3ffffff;
    h3 += (pl_u32le(m + 9) >> 6) & 0x3ffffff;
    h4 += (pl_u32le(m + 12) >> 8) | hibit;
    uint64_t d0 = (uint64_t)h0 * r0 + (uint64_t)h1 * s4 + (uint64_t)h2 * s3 +
                  (uint64_t)h3 * s2 + (uint64_t)h4 * s1;
    uint64_t d1 = (uint64_t)h0 * r1 + (uint64_t)h1 * r0 + (uint64_t)h2 * s4 +
                  (uint64_t)h3 * s3 + (uint64_t)h4 * s2;
    uint64_t d2 = (uint64_t)h0 * r2 + (uint64_t)h1 * r1 + (uint64_t)h2 * r0 +
                  (uint64_t)h3 * s4 + (uint64_t)h4 * s3;
    uint64_t d3 = (uint64_t)h0 * r3 + (uint64_t)h1 * r2 + (uint64_t)h2 * r1 +
                  (uint64_t)h3 * r0 + (uint64_t)h4 * s4;
    uint64_t d4 = (uint64_t)h0 * r4 + (uint64_t)h1 * r3 + (uint64_t)h2 * r2 +
                  (uint64_t)h3 * r1 + (uint64_t)h4 * r0;
    uint32_t c;
    c = (uint32_t)(d0 >> 26); h0 = (uint32_t)d0 & 0x3ffffff;
    d1 += c; c = (uint32_t)(d1 >> 26); h1 = (uint32_t)d1 & 0x3ffffff;
    d2 += c; c = (uint32_t)(d2 >> 26); h2 = (uint32_t)d2 & 0x3ffffff;
    d3 += c; c = (uint32_t)(d3 >> 26); h3 = (uint32_t)d3 & 0x3ffffff;
    d4 += c; c = (uint32_t)(d4 >> 26); h4 = (uint32_t)d4 & 0x3ffffff;
    h0 += c * 5; c = (h0 >> 26); h0 = h0 & 0x3ffffff;
    h1 += c;
    m += 16; bytes -= 16;
  }
  st->h[0] = h0; st->h[1] = h1; st->h[2] = h2; st->h[3] = h3; st->h[4] = h4;
}

HD static inline void poly1305_update(poly1305_ctx *st, const uint8_t *m,
                                      size_t bytes) {
  if (st->leftover) {
    size_t want = 16 - st->leftover;
    if (want > bytes) want = bytes;
    for (size_t i = 0; i < want; i++) st->buffer[st->leftover + i] = m[i];
    bytes -= want;
    m += want;
    st->leftover += want;
    if (st->leftover < 16) return;
    poly1305_blocks(st, st->buffer, 16);
    st->leftover = 0;
  }
  if (bytes >= 16) {
    size_t want = bytes & ~((size_t)15);
    poly1305_blocks(st, m, want);
    m += want;
    bytes -= want;
  }
  for (size_t i = 0; i < bytes; i++) st->buffer[st->leftover + i] = m[i];
  st->leftover += bytes;
}

HD static inline void poly1305_finish(poly1305_ctx *st, uint8_t mac[16]) {
  if (st->leftover) {
    size_t i = st->leftover;
    st->buffer[i++] = 1;
    for (; i < 16; i++) st->buffer[i] = 0;
    st->final = 1;
    poly1305_blocks(st, st->buffer, 16);
  }
  uint32_t h0 = st->h[0], h1 = st->h[1], h2 = st->h[2], h3 = st->h[3],
           h4 = st->h[4];
  uint32_t c;
  c = h1 >> 26; h1 &= 0x3ffffff;
  h2 += c; c = h2 >> 26; h2 &= 0x3ffffff;
  h3 += c; c = h3 >> 26; h3 &= 0x3ffffff;
  h4 += c; c = h4 >> 26; h4 &= 0x3ffffff;
  h0 += c * 5; c = h0 >> 26; h0 &= 0x3ffffff;
  h1 += c;
  uint32_t g0, g1, g2, g3, g4;
  g0 = h0 + 5; c = g0 >> 26; g0 &= 0x3ffffff;
  g1 = h1 + c; c = g1 >> 26; g1 &= 0x3ffffff;
  g2 = h2 + c; c = g2 >> 26; g2 &= 0x3ffffff;
  g3 = h3 + c; c = g3 >> 26; g3 &= 0x3ffffff;
  g4 = h4 + c - (1U << 26);
  uint32_t mask = (g4 >> 31) - 1;
  g0 &= mask; g1 &= mask; g2 &= mask; g3 &= mask; g4 &= mask;
  mask = ~mask;
  h0 = (h0 & mask) | g0; h1 = (h1 & mask) | g1; h2 = (h2 & mask) | g2;
  h3 = (h3 & mask) | g3; h4 = (h4 & mask) | g4;
  h0 = (h0) | (h1 << 26);
  h1 = (h1 >> 6) | (h2 << 20);
  h2 = (h2 >> 12) | (h3 << 14);
  h3 = (h3 >> 18) | (h4 << 8);
  uint64_t f;
  f = (uint64_t)h0 + st->pad[0]; h0 = (uint32_t)f;
  f = (uint64_t)h1 + st->pad[1] + (f >> 32); h1 = (uint32_t)f;
  f = (uint64_t)h2 + st->pad[2] + (f >> 32); h2 = (uint32_t)f;
  f = (uint64_t)h3 + st->pad[3] + (f >> 32); h3 = (uint32_t)f;
  pl_u32to8(mac + 0, h0);
  pl_u32to8(mac + 4, h1);
  pl_u32to8(mac + 8, h2);
  pl_u32to8(mac + 12, h3);
}

/* =================== ChaCha20-Poly1305 AEAD tag (RFC 7539) ===================
 * Computes ONLY the 16-byte Poly1305 tag over (aad, ciphertext). The one-time
 * Poly1305 key is ChaCha20 block 0 (counter = 0) with (key, nonce). This is all
 * the PVC check needs: pvc == tag[0:8]. */
HD static inline void chacha20poly1305_tag(const uint8_t key[32],
                                           const uint8_t nonce[12],
                                           const uint8_t *aad, size_t aadlen,
                                           const uint8_t *ct, size_t ctlen,
                                           uint8_t tag[16]) {
  uint8_t block0[64];
  chacha20_block(key, 0, nonce, block0); /* poly key = block0[0:32] */
  poly1305_ctx pctx;
  poly1305_init(&pctx, block0);
  uint8_t zeros[16];
  cr_memset(zeros, 0, 16);
  poly1305_update(&pctx, aad, aadlen);
  if (aadlen % 16) poly1305_update(&pctx, zeros, 16 - (aadlen % 16));
  poly1305_update(&pctx, ct, ctlen);
  if (ctlen % 16) poly1305_update(&pctx, zeros, 16 - (ctlen % 16));
  uint8_t lenblock[16];
  uint64_t a = (uint64_t)aadlen, cl = (uint64_t)ctlen;
  for (int i = 0; i < 8; i++) lenblock[i] = (uint8_t)(a >> (i * 8));
  for (int i = 0; i < 8; i++) lenblock[8 + i] = (uint8_t)(cl >> (i * 8));
  poly1305_update(&pctx, lenblock, 16);
  poly1305_finish(&pctx, tag);
}

#endif /* PIN_FINDER_CRYPTO_H */
