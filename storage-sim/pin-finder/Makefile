# Trezor One GPU PIN pin-finder - build file.
#
# Targets:
#   make cpu        -> build CPU reference pin-finder + primitive KAT test (no CUDA)
#   make test       -> build+run CPU primitive KAT and end-to-end CPU test (no GPU)
#   make gpu        -> build the CUDA pin-finder (needs nvcc; arch sm_75 = RTX 2070)
#   make all        -> cpu + gpu
#   make selftest   -> build CPU + GPU, then cross-check the GPU kernel vs the
#                      CPU reference on generated known vectors (RUN ON THE 2070)
#   make clean
#
# CUDA arch: sm_75 is Turing (RTX 2070). Override with `make gpu SM=86` etc.

SM      ?= 75
NVCC    ?= nvcc
CC      ?= cc
PYTHON  ?= python3
CFLAGS  ?= -O3 -I. -std=c11 -D_POSIX_C_SOURCE=199309L -Wall -Wextra
NVFLAGS ?= -O3 -I. -arch=sm_$(SM)

.PHONY: all cpu gpu test selftest clean

all: cpu gpu

cpu: pin-finder-cpu test_vectors

pin-finder-cpu: pin_finder_cpu.c crack_host.h crypto.h trezor_pin.h
	$(CC) $(CFLAGS) pin_finder_cpu.c -o pin-finder-cpu

test_vectors: test_vectors.c crypto.h
	$(CC) $(CFLAGS) test_vectors.c -o test_vectors

gpu: pin-finder

pin-finder: pin_finder.cu crack_host.h crypto.h trezor_pin.h
	$(NVCC) $(NVFLAGS) pin_finder.cu -o pin-finder

# No-GPU test: primitive KAT + end-to-end CPU crack of a generated vector.
test: cpu
	@echo "=== primitive KAT ==="
	./test_vectors
	@echo
	@echo "=== end-to-end CPU test (./run_cpu_e2e.sh) ==="
	PYTHON=$(PYTHON) ./run_cpu_e2e.sh

# On-GPU acceptance test: build everything then cross-check GPU vs CPU.
selftest: all
	PYTHON=$(PYTHON) ./selftest.sh

clean:
	rm -f pin-finder pin-finder-cpu test_vectors
	rm -f /tmp/pin-finder_vec_*.bin /tmp/pin-finder_vec_*.txt
