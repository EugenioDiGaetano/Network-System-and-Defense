#!/bin/bash

ip link set eth0 up
ip addr add 192.168.1.2/24 dev eth0
ip route add default via 192.168.1.1

cat <<EOF_CLIENTS > /etc/freeradius/3.0/clients.conf
client Switch_Site2 {
	ipaddr = 192.168.2.2
	secret = "radiussecret"
	shortname = lab
}
EOF_CLIENTS

cat <<EOF_USERS > /etc/freeradius/3.0/users
CB1         Cleartext-Password := "pass_CB1"
			Service-Type = Framed-User,
			Tunnel-Type = 13,
			Tunnel-Medium-Type = 6,
			Tunnel-Private-Group-ID = 32

CB2         Cleartext-Password := "pass_CB2"
			Service-Type = Framed-User,
			Tunnel-Type = 13,
			Tunnel-Medium-Type = 6,
			Tunnel-Private-Group-ID = 95
EOF_USERS

service freeradius start