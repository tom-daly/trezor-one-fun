#!/usr/bin/env bash
# GPU acceptance test - RUN THIS ON THE MACHINE WITH THE RTX 2070.
#
# Two parts:
#  (A) GPU-vs-CPU cross-check on SMALL spaces: both builds run the identical
#      candidates and must return the generator's known PIN (and agree). The CPU
#      reference is single-threaded, so these spaces are kept small/fast.
#  (B) GPU-only large-space runs (multiple kernel launches) confirm the kernel's
#      chunked enumeration finds the known PIN across >1 chunk. Equality with the
#      CPU math is already established in (A) and the primitives are shared, so no
#      slow full-space CPU brute is needed here.
#
# Run this BEFORE any real search so you can trust the GPU build.
set -euo pipefail
cd "$(dirname "$0")"
PYTHON="${PYTHON:-python3}"
TMP="${TMPDIR:-/tmp}"

[ -x ./pin-finder ]     || { echo "build the GPU pin-finder first: make gpu"; exit 1; }
[ -x ./pin-finder-cpu ] || { echo "build the CPU pin-finder first: make cpu"; exit 1; }

pass=0; fail=0
gen() { # pin version uid -> image path (echoed)
  local img="$TMP/pin-finder_self_$2_$1.bin"
  $PYTHON gen_vector.py --pin "$1" --version "$2" --uid "$3" --out-image "$img" >/dev/null
  echo "$img"
}
pin_of() { echo "$1" | sed -n 's/.*PIN FOUND: \([0-9]*\).*/\1/p'; }

xcheck() { # label pin version uid crack-args...
  local label="$1" pin="$2" ver="$3" uid="$4"; shift 4
  local img; img=$(gen "$pin" "$ver" "$uid")
  local gpu cpu gp cp
  gpu=$(./pin-finder     --image "$img" --uid "$uid" "$@" 2>/dev/null | grep 'PIN FOUND' || true)
  cpu=$(./pin-finder-cpu --image "$img" --uid "$uid" "$@" 2>/dev/null | grep 'PIN FOUND' || true)
  gp=$(pin_of "$gpu"); cp=$(pin_of "$cpu")
  if [ "$gp" = "$pin" ] && [ "$cp" = "$pin" ]; then
    echo "  [PASS] $label  GPU=$gp CPU=$cp (expected $pin)"; pass=$((pass+1))
  else
    echo "  [FAIL] $label  GPU='$gp' CPU='$cp' (expected $pin)"; fail=$((fail+1))
  fi
}

gpu_only() { # label pin version uid crack-args...
  local label="$1" pin="$2" ver="$3" uid="$4"; shift 4
  local img; img=$(gen "$pin" "$ver" "$uid")
  local gpu gp
  gpu=$(./pin-finder --image "$img" --uid "$uid" "$@" 2>/dev/null | grep 'PIN FOUND' || true)
  gp=$(pin_of "$gpu")
  if [ "$gp" = "$pin" ]; then
    echo "  [PASS] $label  GPU=$gp (expected $pin)"; pass=$((pass+1))
  else
    echo "  [FAIL] $label  GPU='$gp' (expected $pin)"; fail=$((fail+1))
  fi
}

echo "=== (A) GPU vs CPU cross-check on small spaces ==="
xcheck "v5 mask 3 unknown"    492871 5 001122334455667788990011 --mask '4?2?7?'
xcheck "v4 mask 3 unknown"    135724 4 aabbccddeeff001122334455 --mask '1?57?4'
xcheck "v5 len3"              481    5 00112233445566778899aabb --len 3
xcheck "v5 0-in-alphabet"     405060 5 0011223344556677889900ff --mask '4?50?0' --alphabet 0123456789

echo
echo "=== (B) GPU-only large-space runs (multi-chunk enumeration) ==="
# 9^7 = 4,782,969 candidates > one 2^22 chunk -> exercises the chunk loop
gpu_only "v5 len7 (9^7, multi-chunk)" 8172635 5 001122334455667788990011 --len 7

echo
echo "selftest: $pass passed, $fail failed"
if [ "$fail" -eq 0 ]; then
  echo "GPU kernel matches the CPU reference - safe to run a real search."
else
  echo "MISMATCH - do NOT trust the GPU build until this passes."
fi
[ "$fail" -eq 0 ]
