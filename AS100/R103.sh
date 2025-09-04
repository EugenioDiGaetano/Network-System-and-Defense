#!/bin/bash

ip link add vpnA type vrf table 10
ip link set vpnA up
ip link set eth1 master vpnA

vtysh << EOFVTYSH
configure terminal

hostname R103

interface lo
  ip address 10.103.103.103/32

interface eth0
  ip address 10.0.11.9/30

interface eth1
  ip address 192.168.103.1/30
exit

router ospf
  ospf router-id 10.103.103.103
  network 10.103.103.103/32 area 0
  network 10.0.11.8/30 area 0
exit

mpls ldp
  router-id 10.103.103.103
  ordered-control
  address-family ipv4
    discovery transport-address 10.103.103.103
    interface eth0
    interface lo
  exit-address-family
exit

router bgp 100
  bgp router-id 10.103.103.103
  neighbor 10.101.101.101 remote-as 100
  neighbor 10.101.101.101 update-source 10.103.103.103
  neighbor 10.102.102.102 remote-as 100
  neighbor 10.102.102.102 update-source 10.103.103.103
  address-family ipv4 unicast
    neighbor 10.101.101.101 next-hop-self
    neighbor 10.102.102.102 next-hop-self
  exit-address-family
  address-family ipv4 vpn
    neighbor 10.101.101.101 activate
    neighbor 10.101.101.101 next-hop-self
    neighbor 10.102.102.102 activate
    neighbor 10.102.102.102 next-hop-self
  exit-address-family
exit

router ospf vrf vpnA
  network 192.168.103.0/30 area 0
  redistribute bgp
  default-information originate always
exit

router bgp 100 vrf vpnA
  address-family ipv4 unicast
    redistribute ospf
    label vpn export auto
    rd vpn export 100:103
    rt vpn import 100:20
    rt vpn export 100:10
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