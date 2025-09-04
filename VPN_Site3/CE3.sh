#!/bin/bash

vtysh << EOFVTYSH
configure terminal

hostname CE3

interface eth0
  ip address 192.168.102.2/30

interface eth1
  ip address 192.168.1.1/24
exit

router ospf
  network 192.168.102.0/30 area 0
  network 192.168.1.0/24 area 0
exit

end
write memory
EOFVTYSH