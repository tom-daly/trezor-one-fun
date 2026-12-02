#!/usr/bin/env bash
# End-to-end CPU test (NO GPU required): generate known-answer Trezor vectors
# with gen_vector.py, then show the CPU build of the pin-finder recovers the PIN.
# Proves the full chain (norcow parse -> hardware_salt -> PBKDF2 -> PVC) is
# bit-correct on this machine. The GPU kernel runs the identical device code.
set -euo pipefail
cd "$(dirname "$0")"
PYTHON="${PYTHON:-python3}"
TMP="${TMPDIR:-/tmp}"

[ -x ./pin-finder-cpu ] || { echo "build first: make cpu"; exit 1; }

pass=0; fail=0
check_found() {  # $1=label $2=expected_pin $3=output
  if echo "$3" | grep -q "PIN FOUND: $2 "; then
    echo "  [PASS] $1 -> found $2"; pass=$((pass+1))
  else
    echo "  [FAIL] $1 -> expected $2"; echo "$3" | sed 's/^/        /'; fail=$((fail+1))
  fi
}

echo "=== end-to-end CPU test ==="

# --- v5 vector, 6-digit PIN, 2 unknown positions in the mask ---
V5IMG="$TMP/pin-finder_vec_v5.bin"
UID5="001122334455667788990011"
$PYTHON gen_vector.py --pin 492871 --version 5 --uid "$UID5" \
  --storage-salt 0a0b0c0d --out-image "$V5IMG" >/dev/null
OUT=$(./pin-finder-cpu --image "$V5IMG" --uid "$UID5" --mask '49?8?1' 2>/dev/null)
check_found "v5 image+mask" 492871 "$OUT"

# same vector via --edek hex (no image parse)
EDEK=$($PYTHON gen_vector.py --pin 492871 --version 5 --uid "$UID5" \
  --storage-salt 0a0b0c0d 2>/dev/null | awk '/^EDEK/{print $NF}')
OUT=$(./pin-finder-cpu --edek "$EDEK" --uid "$UID5" --kdf 5 --mask '49?8?1' 2>/dev/null)
check_found "v5 edek+mask" 492871 "$OUT"

# --- v4 vector, exercises the length-range path (small so CPU stays fast) ---
V4IMG="$TMP/pin-finder_vec_v4.bin"
UID4="aabbccddeeff001122334455"
$PYTHON gen_vector.py --pin 135 --version 4 --uid "$UID4" \
  --storage-salt 01020304 --out-image "$V4IMG" >/dev/null
OUT=$(./pin-finder-cpu --image "$V4IMG" --uid "$UID4" --len 3 2>/dev/null)
check_found "v4 image+len3" 135 "$OUT"

echo
echo "e2e: $pass passed, $fail failed"
[ "$fail" -eq 0 ]
