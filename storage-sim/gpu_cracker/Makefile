# Trezor One GPU PIN cracker - build file.
#
# Targets:
#   make cpu        -> build CPU reference cracker + primitive KAT test (no CUDA)
#   make test       -> build+run CPU primitive KAT and end-to-end CPU test (no GPU)
#   make gpu        -> build the CUDA cracker (needs nvcc; arch sm_75 = RTX 2070)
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

cpu: cracker_cpu test_vectors

cracker_cpu: cracker_cpu.c crack_host.h crypto.h trezor_pin.h
	$(CC) $(CFLAGS) cracker_cpu.c -o cracker_cpu

test_vectors: test_vectors.c crypto.h
	$(CC) $(CFLAGS) test_vectors.c -o test_vectors

gpu: cracker

cracker: cracker.cu crack_host.h crypto.h trezor_pin.h
	$(NVCC) $(NVFLAGS) cracker.cu -o cracker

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
	rm -f cracker cracker_cpu test_vectors
	rm -f /tmp/gpu_cracker_vec_*.bin /tmp/gpu_cracker_vec_*.txt
