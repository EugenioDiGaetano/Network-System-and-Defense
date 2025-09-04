#!/bin/bash

vtysh << EOFVTYSH
configure terminal

hostname R104

interface lo
  ip address 10.104.104.104/32

interface eth0
  ip address 10.0.11.2/30

interface eth1
  ip address 10.0.11.6/30

interface eth2
  ip address 10.0.11.10/30

router ospf
  ospf router-id 10.104.104.104
  network 10.104.104.104/32 area 0
  network 10.0.11.0/30 area 0
  network 10.0.11.4/30 area 0
  network 10.0.11.8/30 area 0
exit

mpls ldp
  router-id 10.104.104.104
  ordered-control
  address-family ipv4
    discovery transport-address 10.104.104.104
    interface eth0
    interface eth1
    interface eth2
    interface lo
  exit-address-family
exit

end
write memory
EOFVTYSH

cat <<EOF_SYSCTL > /etc/sysctl.conf
net.mpls.conf.lo.input=1
net.mpls.conf.eth0.input=1
net.mpls.conf.eth1.input=1
net.mpls.conf.eth2.input=1
net.mpls.platform_labels=100000
EOF_SYSCTL

sysctl -p > /dev/null