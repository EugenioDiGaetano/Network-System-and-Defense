#!/bin/bash

ip link add link eth1 name eth1.32 type vlan id 32
ip link set dev eth1.32 up
ip addr add 192.168.32.1/24 dev eth1.32

ip link add link eth1 name eth1.95 type vlan id 95
ip link set dev eth1.95 up
ip addr add 192.168.95.1/24 dev eth1.95

vtysh << EOFVTYSH
configure terminal

hostname CE2

ip forwarding

interface eth0
  ip address 192.168.103.2/30

interface eth1
  ip address 192.168.2.1/24

router ospf
  network 192.168.103.0/30 area 0
  network 192.168.2.0/24 area 0
  redistribute connected
exit

end
write memory
EOFVTYSH