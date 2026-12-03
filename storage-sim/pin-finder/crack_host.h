/*
 * crack_host.h - HOST-ONLY helpers shared by the CPU and GPU pin-finder front ends:
 * hex parsing, extracting the EDEK_PVC entry from a raw NORCOW storage image
 * (ported from bl_norcow_parse.py walk(): F2 build, 4-byte alignment, key
 * 0x0002, 60 bytes, copy-on-write last-write-wins), building the target
 * (hardware_salt = SHA256(UID||OTP3)), and turning a mask / length range into a
 * list of mask_spec_t templates. No CUDA here.
 */
#ifndef PIN_FINDER_CRACK_HOST_H
#define PIN_FINDER_CRACK_HOST_H

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include "crypto.h"
#include "trezor_pin.h"

/* ---- hex ---- */
static inline int hexval(int ch) {
  if (ch >= '0' && ch <= '9') return ch - '0';
  if (ch >= 'a' && ch <= 'f') return ch - 'a' + 10;
  if (ch >= 'A' && ch <= 'F') return ch - 'A' + 10;
  return -1;
}
/* Parse hex string into buf (max maxlen). Returns #bytes, or -1 on error. */
static inline int hex2bin(const char *s, uint8_t *buf, int maxlen) {
  int n = 0;
  while (s[0] && s[1]) {
    if (s[0] == ' ') { s++; continue; }
    int hi = hexval(s[0]), lo = hexval(s[1]);
    if (hi < 0 || lo < 0) return -1;
    if (n >= maxlen) return -1;
    buf[n++] = (uint8_t)((hi << 4) | lo);
    s += 2;
  }
  if (s[0] && s[0] != ' ') return -1; /* odd trailing nibble */
  return n;
}

/* Read a whole file into a malloc'd buffer. Caller frees. */
static inline uint8_t *read_file(const char *path, long *out_len) {
  FILE *f = fopen(path, "rb");
  if (!f) return NULL;
  fseek(f, 0, SEEK_END);
  long len = ftell(f);
  fseek(f, 0, SEEK_SET);
  if (len < 0) { fclose(f); return NULL; }
  uint8_t *buf = (uint8_t *)malloc((size_t)len + 1);
  if (!buf) { fclose(f); return NULL; }
  size_t got = fread(buf, 1, (size_t)len, f);
  fclose(f);
  *out_len = (long)got;
  return buf;
}

/* NORCOW walk (F2, ALIGN=4). Finds the ACTIVE (last-written, key!=0) EDEK_PVC
 * (key 0x0002, 60 bytes) and the unauth version (key 0x0008, 4 bytes LE).
 * Returns 1 if EDEK found. Mirrors bl_norcow_parse.py. */
#define NC_MAX_LEN 4096
#define NC_ALIGN 4
static inline int nc_prefix(const uint8_t *img, long n, long off, uint16_t *k,
                            uint16_t *l) {
  if (off + 4 > n) return 0;
  *k = (uint16_t)(img[off] | (img[off + 1] << 8));
  *l = (uint16_t)(img[off + 2] | (img[off + 3] << 8));
  return 1;
}
static inline int nc_plausible(const uint8_t *img, long n, long off) {
  uint16_t k, l;
  if (!nc_prefix(img, n, off, &k, &l)) return 0;
  return (k != 0xFFFF && l <= NC_MAX_LEN) ? 1 : 0;
}
static inline int nc_chain_ok(const uint8_t *img, long n, long off, int need) {
  int cnt = 0;
  long o = off;
  while (o + 4 <= n && cnt < need) {
    if (!nc_plausible(img, n, o)) return cnt;
    uint16_t k, l;
    nc_prefix(img, n, o, &k, &l);
    cnt++;
    o = (o + 4 + l + NC_ALIGN - 1) / NC_ALIGN * NC_ALIGN;
  }
  return cnt;
}
static inline int extract_edek(const uint8_t *img, long n, uint8_t edek[60],
                               int *version) {
  if (n < 8 || memcmp(img, "NRC2", 4) != 0) {
    fprintf(stderr, "bad norcow magic (expected NRC2) - wrong offset/dump?\n");
    return 0;
  }
  int found = 0;
  *version = 5; /* default: current storage version */
  long off = 8;
  while (off + 4 <= n) {
    uint16_t key, len;
    nc_prefix(img, n, off, &key, &len);
    if (key == 0xFFFF) break; /* free space */
    if (len > NC_MAX_LEN) {   /* resync past junk, like the python walk */
      int skipped = 0;
      for (int skip = 4; skip <= 1024; skip += 4) {
        if (nc_chain_ok(img, n, off + skip, 2) >= 2) {
          off += skip;
          skipped = 1;
          break;
        }
      }
      if (!skipped) break;
      continue;
    }
    long vstart = off + 4;
    long vend = vstart + len;
    if (vend > n) break; /* value runs past saved image */
    if (key == 0x0002 && len == 60) {
      memcpy(edek, img + vstart, 60);
      found = 1; /* COW: keep the last one */
    } else if (key == 0x0008 && len == 4) {
      *version = (int)(img[vstart] | (img[vstart + 1] << 8) |
                       (img[vstart + 2] << 16) | ((uint32_t)img[vstart + 3] << 24));
    }
    off = (vend + NC_ALIGN - 1) / NC_ALIGN * NC_ALIGN;
  }
  return found;
}

/* Build the target from the 60-byte EDEK entry + UID + OTP3. */
static inline void build_target(trezor_target_t *t, const uint8_t edek[60],
                                const uint8_t uid[12], const uint8_t otp3[32],
                                int version) {
  uint8_t hwin[44];
  memcpy(hwin, uid, 12);
  memcpy(hwin + 12, otp3, 32);
  sha256(hwin, 44, t->hw_salt);
  memcpy(t->salt4, edek, 4);
  memcpy(t->ekeys, edek + 4, 48);
  memcpy(t->pvc, edek + 52, 8);
  t->version = version;
}

/* Build mask_spec templates. If `mask` is non-NULL, one template. Otherwise a
 * template per length in [len_min, len_max], each all-'?'. Returns count
 * (writes into specs[], up to cap), or -1 on error. */
static inline int build_masks(const char *mask, int len_min, int len_max,
                              const char *alphabet, mask_spec_t *specs,
                              int cap) {
  size_t alen = strlen(alphabet);
  if (alen == 0 || alen > TZ_MAX_ALPHA) {
    fprintf(stderr, "alphabet must be 1..%d chars\n", TZ_MAX_ALPHA);
    return -1;
  }
  int count = 0;
  if (mask) {
    size_t ml = strlen(mask);
    if (ml == 0 || ml > TZ_MAX_MASK) {
      fprintf(stderr, "mask length must be 1..%d\n", TZ_MAX_MASK);
      return -1;
    }
    mask_spec_t s;
    memset(&s, 0, sizeof(s));
    s.tmpl_len = (uint32_t)ml;
    s.num_q = 0;
    for (size_t i = 0; i < ml; i++) {
      if (mask[i] == '?') {
        s.qpos[s.num_q++] = (uint8_t)i;
        s.tmpl[i] = alphabet[0]; /* placeholder */
      } else {
        s.tmpl[i] = (uint8_t)mask[i];
      }
    }
    for (size_t i = 0; i < alen; i++) s.alphabet[i] = (uint8_t)alphabet[i];
    s.alpha_len = (uint32_t)alen;
    specs[count++] = s;
    return count;
  }
  if (len_min < 1 || len_max < len_min || len_max > TZ_MAX_MASK) {
    fprintf(stderr, "bad length range (1..%d)\n", TZ_MAX_MASK);
    return -1;
  }
  for (int L = len_min; L <= len_max; L++) {
    if (count >= cap) return -1;
    mask_spec_t s;
    memset(&s, 0, sizeof(s));
    s.tmpl_len = (uint32_t)L;
    s.num_q = (uint32_t)L;
    for (int i = 0; i < L; i++) {
      s.qpos[i] = (uint8_t)i;
      s.tmpl[i] = alphabet[0];
    }
    for (size_t i = 0; i < alen; i++) s.alphabet[i] = (uint8_t)alphabet[i];
    s.alpha_len = (uint32_t)alen;
    specs[count++] = s;
  }
  return count;
}

static inline uint64_t mask_total(const mask_spec_t *m) {
  uint64_t total = 1;
  for (uint32_t j = 0; j < m->num_q; j++) total *= m->alpha_len;
  return total;
}

/* Shared CLI config parsed from argv. */
typedef struct {
  const char *image;
  const char *edek_hex;
  const char *uid_hex;
  const char *otp3_hex;
  const char *mask;
  int len_min, len_max;
  const char *alphabet;
  int kdf_override; /* 0=auto, 4, or 5 */
  int bench;        /* benchmark N candidates then exit (0 = off) */
  int uid_dump_order; /* 1 = --uid is a memory dump of 0x1FFF7A10: reverse its three words before
                         hashing (the firmware's desig_get_unique_id stores the 0x1FFF7A18 word first).
                         Without this flag the hex must already be in that firmware order. */
} crack_cfg_t;

static inline void crack_cfg_defaults(crack_cfg_t *c) {
  memset(c, 0, sizeof(*c));
  c->otp3_hex = "ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff";
  c->alphabet = "123456789"; /* Trezor keypad is 1-9 */
  c->len_min = 0;
  c->len_max = 0;
}

static inline int crack_cfg_parse(int argc, char **argv, crack_cfg_t *c) {
  crack_cfg_defaults(c);
  for (int i = 1; i < argc; i++) {
    const char *a = argv[i];
#define NEXT()                                                   \
  (++i < argc ? argv[i]                                          \
              : (fprintf(stderr, "missing value for %s\n", a), (char *)NULL))
    if (!strcmp(a, "--image")) c->image = NEXT();
    else if (!strcmp(a, "--edek")) c->edek_hex = NEXT();
    else if (!strcmp(a, "--uid")) c->uid_hex = NEXT();
    else if (!strcmp(a, "--otp3")) c->otp3_hex = NEXT();
    else if (!strcmp(a, "--mask")) c->mask = NEXT();
    else if (!strcmp(a, "--len-min")) c->len_min = atoi(NEXT());
    else if (!strcmp(a, "--len-max")) c->len_max = atoi(NEXT());
    else if (!strcmp(a, "--len")) { const char *v = NEXT(); c->len_min = c->len_max = atoi(v); }
    else if (!strcmp(a, "--alphabet")) c->alphabet = NEXT();
    else if (!strcmp(a, "--kdf")) { const char *v = NEXT(); c->kdf_override = atoi(v); }
    else if (!strcmp(a, "--bench")) c->bench = atoi(NEXT());
    else if (!strcmp(a, "--uid-dump-order")) c->uid_dump_order = 1;
    else { fprintf(stderr, "unknown arg: %s\n", a); return -1; }
#undef NEXT
  }
  return 0;
}

/* Resolve image/edek + uid into a trezor_target_t. Returns 0 on success. */
static inline int crack_build_target(const crack_cfg_t *c,
                                     trezor_target_t *target) {
  if (!c->uid_hex) { fprintf(stderr, "--uid is required\n"); return -1; }
  uint8_t uid[12], otp3[32];
  if (hex2bin(c->uid_hex, uid, 12) != 12) {
    fprintf(stderr, "--uid must be 12 bytes hex\n"); return -1; }
  if (hex2bin(c->otp3_hex, otp3, 32) != 32) {
    fprintf(stderr, "--otp3 must be 32 bytes hex\n"); return -1; }
  if (c->uid_dump_order) {
    /* The Trezor One firmware does NOT hash the UID in memory order: ST's desig_get_unique_id()
     * stores *(uint32_t *)0x1FFF7A18 first, then 0x1FFF7A14, then 0x1FFF7A10 (read out of the
     * 1.13.1 and 1.14.1 firmware images on 2026-12-02).  A dump of 0x1FFF7A10 starts with the
     * 0x1FFF7A10 word, so its three words are reversed here.  Hashing the dump order gives a
     * wrong hardware salt and a silent negative (FINDINGS 2026-12-02 21:06). */
    uint8_t r[12];
    memcpy(r, uid + 8, 4);
    memcpy(r + 4, uid + 4, 4);
    memcpy(r + 8, uid, 4);
    memcpy(uid, r, 12);
  }

  uint8_t edek[60];
  int version = 5;
  if (c->edek_hex) {
    if (hex2bin(c->edek_hex, edek, 60) != 60) {
      fprintf(stderr, "--edek must be 60 bytes hex\n"); return -1; }
  } else if (c->image) {
    long len = 0;
    uint8_t *img = read_file(c->image, &len);
    if (!img) { fprintf(stderr, "cannot read %s\n", c->image); return -1; }
    int ok = extract_edek(img, len, edek, &version);
    free(img);
    if (!ok) { fprintf(stderr, "EDEK_PVC (key 0x0002, 60B) not found in image\n"); return -1; }
  } else {
    fprintf(stderr, "need --image or --edek\n"); return -1;
  }
  if (c->kdf_override == 4 || c->kdf_override == 5) version = c->kdf_override;
  build_target(target, edek, uid, otp3, version);
  fprintf(stderr, "target: KDF v%d, pvc=%02x%02x%02x%02x%02x%02x%02x%02x\n",
          target->version, target->pvc[0], target->pvc[1], target->pvc[2],
          target->pvc[3], target->pvc[4], target->pvc[5], target->pvc[6],
          target->pvc[7]);
  return 0;
}

#endif /* PIN_FINDER_CRACK_HOST_H */
