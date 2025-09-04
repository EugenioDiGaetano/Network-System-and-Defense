#!/bin/bash

ip link set eth0 up
ip addr add 192.168.2.2/24 dev eth0
ip route add default via 192.168.2.1

# Create the bridge
ip link add bridge type bridge
ip link set bridge up
ip link set dev eth1 master bridge
ip link set dev eth2 master bridge
ip link set dev eth1 up
ip link set dev eth2 up
ip link set dev bridge type bridge vlan_filtering 1

# Enable EAPoL fwd
echo 8 > /sys/class/net/bridge/bridge/group_fwd_mask

# Configure the default ACL policies
ebtables -F
ebtables -P FORWARD DROP
ebtables -P INPUT ACCEPT
ebtables -P OUTPUT ACCEPT

cat <<EOF_HOSTPAD > /etc/hostapd/hostapd.conf
# Control interface settings
ctrl_interface=/var/run/hostapd
ctrl_interface_group=0

# Enable logging for all modules
logger_syslog=-1
logger_stdout=-1

# Log level
logger_syslog_level=2
logger_stdout_level=2

# Driver interface type
driver=wired

# Enable IEEE 802.1X authorization
ieee8021x=1

# Use port access entry (PAE) group address
# (01:80:c2:00:00:03) when sending EAPOL frames
use_pae_group_addr=1

# Network interface for authentication requests
interface=bridge

# Local IP address used as NAS-IP-Address
own_ip_addr=192.168.2.2

# Unique NAS-Identifier within scope of RADIUS server
nas_identifier=hostapd.example.org

# RADIUS authentication server
auth_server_addr=192.168.1.2
auth_server_port=1812
auth_server_shared_secret=radiussecret

logger_stdout=-1
logger_stdout_level=0
EOF_HOSTPAD

dpkg -i /root/local_packages/*.deb > /dev/null 2>&1
./init.sh