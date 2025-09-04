#!/bin/bash

ip link set enp0s3 up
ip addr add 192.168.0.2/24 dev enp0s3
ip route add default via 192.168.0.1