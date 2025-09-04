#!/bin/bash

ip link add vpnA type vrf table 10
ip link set vpnA up
ip link set eth1 master vpnA

ip route add blackhole 0.0.0.0/0 vrf vpnA

vtysh << EOFVTYSH
configure terminal

hostname R102

interface lo
  ip address 10.102.102.102/32

interface eth0
  ip address 10.0.11.5/30

interface eth1
  ip address 192.168.102.1/30
exit

router ospf
  ospf router-id 10.102.102.102
  network 10.102.102.102/32 area 0
  network 10.0.11.4/30 area 0
exit

mpls ldp
  router-id 10.102.102.102
  ordered-control
  address-family ipv4
    discovery transport-address 10.102.102.102
    interface eth0
    interface lo
  exit-address-family
exit

router bgp 100
  bgp router-id 10.102.102.102
  neighbor 10.101.101.101 remote-as 100
  neighbor 10.101.101.101 update-source 10.102.102.102
  neighbor 10.103.103.103 remote-as 100
  neighbor 10.103.103.103 update-source 10.102.102.102
  address-family ipv4 unicast
    neighbor 10.101.101.101 next-hop-self
    neighbor 10.103.103.103 next-hop-self
  exit-address-family
  address-family ipv4 vpn
    neighbor 10.101.101.101 activate
    neighbor 10.101.101.101 next-hop-self
    neighbor 10.103.103.103 activate
    neighbor 10.103.103.103 next-hop-self
  exit-address-family
exit

router ospf vrf vpnA
  network 192.168.102.0/30 area 0
  default-information originate always
exit

router bgp 100 vrf vpnA
  address-family ipv4 unicast
    redistribute ospf
    redistribute kernel
    label vpn export auto
    rd vpn export 100:102
    rt vpn import 100:10
    rt vpn export 100:20
    export vpn
    import vpn
exit

end
write memory
EOFVTYSH

cat <<EOF_SYSCTL > /etc/sysctl.conf
net.mpls.conf.lo.input=1
net.mpls.conf.eth0.input=1
net.mpls.conf.vpnA.input=1
net.mpls.platform_labels=100000
EOF_SYSCTL

sysctl -p > /dev/null