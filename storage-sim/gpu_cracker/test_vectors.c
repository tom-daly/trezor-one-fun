/*
 * test_vectors.c - prove the crypto primitives in crypto.h against PUBLISHED
 * test vectors, on THIS machine with no GPU. Because crypto.h is the exact
 * device-function source the CUDA kernel compiles, passing here establishes the
 * kernel's primitive correctness. Returns non-zero if any vector fails.
 *
 * Vectors:
 *   SHA-256                 FIPS 180-4 examples
 *   HMAC-SHA-256            RFC 4231 test cases 1 & 2
 *   PBKDF2-HMAC-SHA256      widely-published vectors (both generic & fast impls)
 *   ChaCha20 block          RFC 7539 2.3.2
 *   Poly1305                RFC 7539 2.5.2
 *   ChaCha20-Poly1305 tag   RFC 7539 2.8.2
 */
#include <stdio.h>
#include <string.h>
#include "crypto.h"

static int g_fail = 0;

static int hx(int c) {
  if (c >= '0' && c <= '9') return c - '0';
  if (c >= 'a' && c <= 'f') return c - 'a' + 10;
  if (c >= 'A' && c <= 'F') return c - 'A' + 10;
  return -1;
}
static int unhex(const char *s, uint8_t *out, int cap) {
  int n = 0;
  for (; s[0] && s[1]; s += 2) {
    if (n >= cap) return -1;
    out[n++] = (uint8_t)((hx(s[0]) << 4) | hx(s[1]));
  }
  return n;
}
static void check(const char *name, const uint8_t *got, const char *want_hex,
                  int len) {
  uint8_t want[128];
  int wl = unhex(want_hex, want, sizeof(want));
  int ok = (wl == len) && (memcmp(got, want, len) == 0);
  printf("  [%s] %s\n", ok ? "PASS" : "FAIL", name);
  if (!ok) {
    g_fail++;
    printf("      got : ");
    for (int i = 0; i < len; i++) printf("%02x", got[i]);
    printf("\n      want: %s\n", want_hex);
  }
}

int main(void) {
  printf("== crypto primitive KAT (CPU, no GPU) ==\n");

  /* ---- SHA-256 (FIPS 180-4) ---- */
  {
    uint8_t d[32];
    sha256((const uint8_t *)"abc", 3, d);
    check("SHA256(\"abc\")", d,
          "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad", 32);
    sha256((const uint8_t *)"", 0, d);
    check("SHA256(\"\")", d,
          "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855", 32);
    sha256((const uint8_t *)
           "abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq", 56, d);
    check("SHA256(two-block)", d,
          "248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1", 32);
  }

  /* ---- HMAC-SHA-256 (RFC 4231) ---- */
  {
    uint8_t key[131], out[32];
    memset(key, 0x0b, 20);
    hmac_sha256(key, 20, (const uint8_t *)"Hi There", 8, out);
    check("HMAC-SHA256 RFC4231 #1", out,
          "b0344c61d8db38535ca8afceaf0bf12b881dc200c9833da726e9376c2e32cff7", 32);
    hmac_sha256((const uint8_t *)"Jefe", 4,
                (const uint8_t *)"what do ya want for nothing?", 28, out);
    check("HMAC-SHA256 RFC4231 #2", out,
          "5bdcc146bf60754e6a042426089575c75a003f089d2739839dec58b964ec3843", 32);
  }

  /* ---- PBKDF2-HMAC-SHA256 (published vectors), BOTH impls ---- */
  {
    struct {
      const char *p;
      int plen;
      const char *s;
      int slen;
      uint32_t c;
      int dk;
      const char *want;
    } V[] = {
        {"password", 8, "salt", 4, 1, 32,
         "120fb6cffcf8b32c43e7225256c4f837a86548c92ccc35480805987cb70be17b"},
        {"password", 8, "salt", 4, 2, 32,
         "ae4d0c95af6b46d32d0adff928f06dd02a303f8ef3c251dfd6e2d85a95474c43"},
        {"password", 8, "salt", 4, 4096, 32,
         "c5e478d59288c841aa530db6845c4c8d962893a001ce4e11a4963873aa98134a"},
        {"passwordPASSWORDpassword", 24,
         "saltSALTsaltSALTsaltSALTsaltSALTsalt", 36, 4096, 40,
         "348c89dbcbd32b2f32d814b8116e84cf2b17347ebc1800181c4e2a1fb8dd53e1"
         "c635518c7dac47e9"},
        {"pass\0word", 9, "sa\0lt", 5, 4096, 16,
         "89b69d0516f829893c696226650a8687"},
    };
    for (int i = 0; i < 5; i++) {
      uint8_t out[64];
      pbkdf2_hmac_sha256_generic((const uint8_t *)V[i].p, V[i].plen,
                                 (const uint8_t *)V[i].s, V[i].slen, V[i].c,
                                 out, V[i].dk);
      char nm[64];
      snprintf(nm, sizeof(nm), "PBKDF2 generic #%d (c=%u,dk=%d)", i + 1, V[i].c,
               V[i].dk);
      check(nm, out, V[i].want, V[i].dk);

      pbkdf2_hmac_sha256_fast((const uint8_t *)V[i].p, V[i].plen,
                              (const uint8_t *)V[i].s, V[i].slen, V[i].c, out,
                              V[i].dk);
      snprintf(nm, sizeof(nm), "PBKDF2 fast    #%d (c=%u,dk=%d)", i + 1, V[i].c,
               V[i].dk);
      check(nm, out, V[i].want, V[i].dk);
    }
  }

  /* ---- ChaCha20 block (RFC 7539 2.3.2) ---- */
  {
    uint8_t key[32], nonce[12], out[64];
    for (int i = 0; i < 32; i++) key[i] = (uint8_t)i;
    uint8_t n[12] = {0x00, 0x00, 0x00, 0x09, 0x00, 0x00,
                     0x00, 0x4a, 0x00, 0x00, 0x00, 0x00};
    memcpy(nonce, n, 12);
    chacha20_block(key, 1, nonce, out);
    check("ChaCha20 block RFC7539 2.3.2", out,
          "10f1e7e4d13b5915500fdd1fa32071c4c7d1f4c733c0680304"
          "22aa9ac3d46c4ed2826446079faa0914c2d705d98b02a2b512"
          "9cd1de164eb9cbd083e8a2503c4e", 64);
  }

  /* ---- Poly1305 (RFC 7539 2.5.2) ---- */
  {
    uint8_t key[32], mac[16];
    unhex("85d6be7857556d337f4452fe42d506a80103808afb0db2fd4abff6af4149f51b",
          key, 32);
    const char *msg = "Cryptographic Forum Research Group";
    poly1305_ctx c;
    poly1305_init(&c, key);
    poly1305_update(&c, (const uint8_t *)msg, strlen(msg));
    poly1305_finish(&c, mac);
    check("Poly1305 RFC7539 2.5.2", mac,
          "a8061dc1305136c6c22b8baf0c0127a9", 16);
  }

  /* ---- ChaCha20-Poly1305 AEAD tag (RFC 7539 2.8.2) ---- */
  {
    uint8_t key[32], nonce[12], aad[12], ct[200], tag[16];
    for (int i = 0; i < 32; i++) key[i] = (uint8_t)(0x80 + i);
    uint8_t n[12] = {0x07, 0x00, 0x00, 0x00, 0x40, 0x41,
                     0x42, 0x43, 0x44, 0x45, 0x46, 0x47};
    memcpy(nonce, n, 12);
    unhex("50515253c0c1c2c3c4c5c6c7", aad, 12);
    int ctlen = unhex(
        "d31a8d34648e60db7b86afbc53ef7ec2a4aded51296e08fea9e2b5a736ee62d6"
        "3dbea45e8ca9671282fafb69da92728b1a71de0a9e060b2905d6a5b67ecd3b36"
        "92ddbd7f2d778b8c9803aee328091b58fab324e4fad675945585808b4831d7bc"
        "3ff4def08e4b7a9de576d26586cec64b6116",
        ct, sizeof(ct));
    chacha20poly1305_tag(key, nonce, aad, 12, ct, ctlen, tag);
    check("ChaCha20-Poly1305 tag RFC7539 2.8.2", tag,
          "1ae10b594f09e26a7e902ecbd0600691", 16);
  }

  printf(g_fail ? "\n== %d FAILURE(S) ==\n" : "\n== ALL PRIMITIVE VECTORS PASS ==\n",
         g_fail);
  return g_fail ? 1 : 0;
}
