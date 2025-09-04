#!/bin/bash

umount /sys/fs/bpf 2>/dev/null || true
mount -t bpf bpf /sys/fs/bpf/ 2>/dev/null || true

killall hostapd 2>/dev/null
killall python3 2>/dev/null
ip link set dev eth0 xdp off 2>/dev/null

make clean
make

mkdir -p /sys/fs/bpf/eth0

bpftool prog load xdp_prog_kern.o /sys/fs/bpf/eth0/xdp_prog
ip link set dev eth0 xdp pinned /sys/fs/bpf/eth0/xdp_prog

python3 ./8021x_handler.py