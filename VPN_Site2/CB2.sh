#!/bin/bash

ip link set eth0 up
ip addr add 192.168.95.2/24 dev eth0
ip route add default via 192.168.95.1

cat <<EOF_SUPPLICANT > /etc/wpa_supplicant.conf
ap_scan=0
network={
    key_mgmt=IEEE8021X
    eap=MD5
    identity="CB2"
    password="pass_CB2"
    eapol_flags=0
}
EOF_SUPPLICANT

# start wpa_supplicant in background
# wpa_supplicant -B -c/etc/wpa_supplicant.conf -Dwired -ieth0