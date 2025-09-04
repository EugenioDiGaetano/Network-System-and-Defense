/* SPDX-License-Identifier: GPL-2.0 */
#include <linux/bpf.h>
#include <linux/if_ether.h>
#include <linux/ip.h>
#include <linux/udp.h>
#include <linux/in.h>
#include <stdbool.h>

#include <bpf/bpf_helpers.h>
#include <bpf/bpf_endian.h>
#include <bpf/bpf_core_read.h>

/* Helper per stampare messaggi di debug dal kernel */
#ifndef bpf_printk
#define bpf_printk(fmt, ...) \
    ({ \
        char ____fmt[] = fmt; \
        bpf_trace_printk(____fmt, sizeof(____fmt), ##__VA_ARGS__); \
    })
#endif

struct auth_info { char vlan_id_str[8]; };

#define RADIUS_PORT 1812
#define RADIUS_CODE_ACCESS_ACCEPT 2
#define ATTR_TYPE_TUNNEL_PRIVATE_GROUP_ID 81

/* Mappe definite dall'utente */
struct {
    __uint(type, BPF_MAP_TYPE_HASH);
    __type(key, __u8);
    __type(value, unsigned char[ETH_ALEN]);
    __uint(max_entries, 256);
    __uint(pinning, LIBBPF_PIN_BY_NAME);
} pending_reqs_map SEC(".maps");

struct {
    __uint(type, BPF_MAP_TYPE_HASH);
    __type(key, unsigned char[ETH_ALEN]);
    __type(value, struct auth_info);
    __uint(max_entries, 256);
    __uint(pinning, LIBBPF_PIN_BY_NAME);
} auth_map SEC(".maps");

struct {
    __uint(type, BPF_MAP_TYPE_HASH);
    __type(key, __u8);
    __type(value, struct auth_info);
    __uint(max_entries, 256);
    __uint(pinning, LIBBPF_PIN_BY_NAME);
} vlan_offers_map SEC(".maps");


/*
 * Legge byte per byte per evitare accessi indiretti a memoria con dimensione variabile.
 */
static __always_inline void parse_attributes_safe(void *attr_start, void *data_end, struct auth_info *auth, bool *found)
{
    unsigned char *p = attr_start;

    // Srotoliamo il ciclo manualmente per un numero ragionevole di attributi
    for (int i = 0; i < 10; i++) {
        if ((void *)p + 2 > data_end) break;

        __u8 attr_type = p[0];
        __u8 attr_len  = p[1];

        if (attr_len < 2) break;
        if ((void *)p + attr_len > data_end) break;

        if (attr_type == ATTR_TYPE_TUNNEL_PRIVATE_GROUP_ID) {
            bpf_printk("[XDP] Trovato attributo VLAN (81)\n");
            __u8 vlan_len = attr_len - 2;

            // Legge la stringa VLAN un byte alla volta
            for (int j = 0; j < 7; j++) {
                if (j < vlan_len) {
                    if ((void*)p + 2 + j < data_end) {
                        auth->vlan_id_str[j] = p[2 + j];
                    }
                } else {
                    break;
                }
            }
            auth->vlan_id_str[7] = '\0'; // Assicura il terminatore
            *found = true;
            bpf_printk("[XDP] VLAN ID letto: %s\n", auth->vlan_id_str);
            return; // Trovato, usciamo
        }

        p += attr_len; // Passa al prossimo attributo
    }
}


SEC("xdp")
int xdp_prog_func(struct xdp_md *ctx) {
    void *data_end = (void *)(long)ctx->data_end;
    void *data     = (void *)(long)ctx->data;

    struct ethhdr *eth = data;
    if ((void*)eth + sizeof(*eth) > data_end) return XDP_PASS;
    if (eth->h_proto != __constant_htons(ETH_P_IP)) return XDP_PASS;

    struct iphdr *ip = (void*)eth + sizeof(*eth);
    if ((void*)ip + sizeof(*ip) > data_end) return XDP_PASS;
    if (ip->protocol != IPPROTO_UDP) return XDP_PASS;

    struct udphdr *udp = (void*)ip + sizeof(*ip);
    if ((void*)udp + sizeof(*udp) > data_end) return XDP_PASS;

    // I pacchetti di risposta arrivano DAL server RADIUS
    if (udp->source != __constant_htons(RADIUS_PORT)) return XDP_PASS;

    void *p = (void *)udp + sizeof(*udp);

    // Header RADIUS: 20 bytes
    if (p + 20 > data_end) return XDP_PASS;

    __u8 radius_code = ((__u8*)p)[0];
    if (radius_code != RADIUS_CODE_ACCESS_ACCEPT) return XDP_PASS;

    __u8 radius_id = ((__u8*)p)[1];
    bpf_printk("[XDP] Pacchetto Access-Accept per ID: %d\n", radius_id);

    struct auth_info auth = {0};
    bool vlan_found = false;

    // Il payload degli attributi inizia dopo l'header RADIUS (20 bytes)
    void *attr_start = p + 20;
    parse_attributes_safe(attr_start, data_end, &auth, &vlan_found);

    if (vlan_found) {
        unsigned char* client_mac = bpf_map_lookup_elem(&pending_reqs_map, &radius_id);
        if (client_mac) {
            bpf_printk("[XDP] MAC trovato per ID %d. Aggiorno auth_map.\n", radius_id);
            bpf_map_update_elem(&auth_map, client_mac, &auth, BPF_ANY);
            bpf_map_delete_elem(&pending_reqs_map, &radius_id);
        } else {
            bpf_printk("[XDP] MAC non trovato per ID %d. Parcheggio offerta in vlan_offers_map.\n", radius_id);
            bpf_map_update_elem(&vlan_offers_map, &radius_id, &auth, BPF_ANY);
        }
    } else {
        bpf_printk("[XDP] ERRORE: Pacchetto Access-Accept per ID %d senza attributo VLAN.\n", radius_id);
    }

    return XDP_PASS;
}

char _license[] SEC("license") = "GPL";