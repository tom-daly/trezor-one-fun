/*
 * trezor_pin.h - the Trezor One legacy-storage PIN verification (PVC check),
 * plus the mask candidate expansion. HD = host+device, so the CUDA kernel and
 * the CPU reference run byte-for-byte the same code.
 *
 * Mirrors decrypt_storage.py (_kek_keiv / try_pin) and the firmware
 * reference/storage_storage.c (set_pin, stretch_pin, derive_kek_v4,
 * decrypt_dek). The only difference from a full unlock is that we do not need
 * to decrypt ekeys: the PVC is the first 8 bytes of the RFC7539 Poly1305 tag
 * computed over the ciphertext ekeys with empty AAD, so we compute just that.
 */
#ifndef GPU_CRACKER_TREZOR_PIN_H
#define GPU_CRACKER_TREZOR_PIN_H

#include "crypto.h"

#define TZ_MAX_PIN 10
#define TZ_MAX_MASK 10
#define TZ_MAX_ALPHA 10

/* Everything the PVC check needs, packed small enough to pass a CUDA kernel
 * by value. hardware_salt = SHA256(UID || OTP3), computed once on the host. */
typedef struct {
  uint8_t hw_salt[32]; /* SHA256(UID[12] || OTP3[32]) */
  uint8_t salt4[4];    /* storage_salt from EDEK_PVC[0:4] */
  uint8_t ekeys[48];   /* ciphertext EDEK_PVC[4:52] */
  uint8_t pvc[8];      /* EDEK_PVC[52:60] */
  int version;         /* 5 => v5 KDF (20000, zero IV); <=4 => v4 KDF (10000 x2) */
} trezor_target_t;

/* Returns 1 if `pin` (ASCII digits, pin_len bytes) is the correct PIN. */
HD static inline int trezor_pvc_check(const trezor_target_t *t,
                                      const uint8_t *pin, uint32_t pin_len) {
  uint8_t salt[36];
  for (int i = 0; i < 32; i++) salt[i] = t->hw_salt[i];
  for (int i = 0; i < 4; i++) salt[32 + i] = t->salt4[i];

  uint8_t kek[32];
  uint8_t keiv[12];
  if (t->version >= 5) {
    pbkdf2_hmac_sha256_fast(pin, pin_len, salt, 36, 20000, kek, 32);
    for (int i = 0; i < 12; i++) keiv[i] = 0; /* v5: 12 zero IV */
  } else {
    uint8_t dk[44];
    pbkdf2_hmac_sha256_fast(pin, pin_len, salt, 36, 10000, dk, 44);
    for (int i = 0; i < 32; i++) kek[i] = dk[i];
    for (int i = 0; i < 12; i++) keiv[i] = dk[32 + i]; /* v4: block2[0:12] */
  }

  uint8_t tag[16];
  chacha20poly1305_tag(kek, keiv, (const uint8_t *)0, 0, t->ekeys, 48, tag);

  int diff = 0;
  for (int i = 0; i < 8; i++) diff |= (tag[i] ^ t->pvc[i]);
  return diff == 0 ? 1 : 0;
}

/* A mask template: fixed digits plus '?' positions filled from `alphabet`.
 * The search space size is alpha_len ^ num_q. */
typedef struct {
  uint8_t tmpl[TZ_MAX_MASK]; /* known digits; value at '?' positions ignored */
  uint32_t tmpl_len;
  uint8_t qpos[TZ_MAX_MASK]; /* indices of the '?' positions, low-order first */
  uint32_t num_q;
  uint8_t alphabet[TZ_MAX_ALPHA];
  uint32_t alpha_len;
} mask_spec_t;

/* Expand candidate index `idx` (0 .. alpha_len^num_q - 1) into a PIN string.
 * qpos[0] is the least-significant '?' (mixed-radix, base = alpha_len). */
HD static inline void mask_expand(const mask_spec_t *m, uint64_t idx,
                                  uint8_t *pin_out, uint32_t *pin_len_out) {
  for (uint32_t i = 0; i < m->tmpl_len; i++) pin_out[i] = m->tmpl[i];
  for (uint32_t j = 0; j < m->num_q; j++) {
    uint32_t d = (uint32_t)(idx % m->alpha_len);
    idx /= m->alpha_len;
    pin_out[m->qpos[j]] = m->alphabet[d];
  }
  *pin_len_out = m->tmpl_len;
}

#endif /* GPU_CRACKER_TREZOR_PIN_H */
