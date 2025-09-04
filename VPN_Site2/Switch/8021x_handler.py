#!/usr/bin/python3
import subprocess
import os
import sys
import time
import re
import threading
import json

BPF_FS_PATH = "/sys/fs/bpf"
PENDING_REQS_MAP_PATH = f"{BPF_FS_PATH}/pending_reqs_map"
AUTH_MAP_PATH = f"{BPF_FS_PATH}/auth_map"
VLAN_OFFER_MAP_PATH = f"{BPF_FS_PATH}/vlan_offers_map"
BRIDGE_IFACE = "bridge"
HOSTAPD_CONF = "/etc/hostapd/hostapd.conf"
# Intervallo per la pulizia
CLEANUP_INTERVAL_S = 15
# Timeout per le richieste pendenti
REQUEST_TIMEOUT_S = 30
# Interfaccia fisica su cui creare le VLAN
PHY_IFACE_FOR_VLAN = "eth0"
# Dizionario per tenere traccia dei timestamp delle richieste {radius_id: timestamp}
request_timestamps = {}
# Lock per garantire l'accesso thread-safe al dizionario dei timestamp
timestamps_lock = threading.Lock()

def run_cmd(cmd):
    try:
        result = subprocess.run(cmd, shell=True, check=True, capture_output=True, text=True, timeout=5)
        return result.stdout.strip()
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return None

def get_port_for_mac(mac, bridge):

    print(f"[FDB] Inizio ricerca porta per MAC {mac}...")

    for attempt in range(3):
        cmd = f"bridge fdb show br {bridge} | grep -w '{mac.lower()}'"
        fdb_entry = run_cmd(cmd)

        if fdb_entry and 'self' not in fdb_entry:
            try:
                port = fdb_entry.split("dev ")[1].split(" ")[0]
                print(f"[FDB] SUCCESSO: MAC {mac} trovato su porta {port} (tentativo {attempt + 1}).")
                return port
            except IndexError:
                print(f"[ERROR] Impossibile parsare l'output FDB: {fdb_entry}")
                return None

        time.sleep(1)

    print(f"[FDB] FALLIMENTO: MAC {mac} non trovato in FDB anche dopo lo sblocco.")
    return None

def process_radius_request(radius_id, mac):
    # Scrive la richiesta (ID, MAC) sulla mappa BPF e ne registra il timestamp.
    print(f"--- [STATE] Scrittura su pending_reqs_map: ID {radius_id} <=> MAC {mac} ---")
    key_id_hex = f"{radius_id:02x}"
    val_mac_hex = ' '.join(mac.lower().replace(":", " ").split())
    run_cmd(f"bpftool map update pinned {PENDING_REQS_MAP_PATH} key hex {key_id_hex} value hex {val_mac_hex}")

    with timestamps_lock:
        request_timestamps[radius_id] = time.time()

def parse_map_dump(json_str, use_formatted_value=False):
    if not json_str:
        return {}

    parsed_dict = {}
    try:
        items = json.loads(json_str)
        if not isinstance(items, list):
            return {}

        for item in items:
            if not isinstance(item, dict):
                continue

            formatted_part = item.get('formatted', {})
            key = formatted_part.get('key')

            if use_formatted_value:
                value = item.get('formatted', {}).get('value')
            else:
                value = item.get('value')

            if isinstance(key, int) and value is not None:
                parsed_dict[key] = value

    except Exception as e:
        print(f"[ERROR] Errore critico nel parser JSON: {e}")
    return parsed_dict

def periodic_cleanup():
    # Esegue la pulizia periodica delle mappe per rimuovere voci obsolete o già gestite.
    print(f"[+] Avvio del pulitore periodico (ogni {CLEANUP_INTERVAL_S} secondi).")
    while True:
        time.sleep(CLEANUP_INTERVAL_S)

        stale_ids = set()
        now = time.time()

        with timestamps_lock:
            # Trova ID scaduti per timeout
            for rid, timestamp in request_timestamps.items():
                if now - timestamp > REQUEST_TIMEOUT_S:
                    stale_ids.add(rid)

        if stale_ids:
            print(f"[CLEANUP] Trovate {len(stale_ids)} richieste scadute: {stale_ids}")
            for rid in stale_ids:
                key_id_hex = f"{rid:02x}"
                # Rimuovi da entrambe le mappe
                run_cmd(f"bpftool map delete pinned {PENDING_REQS_MAP_PATH} key hex {key_id_hex}")
                run_cmd(f"bpftool map delete pinned {VLAN_OFFER_MAP_PATH} key hex {key_id_hex}")

                # Rimuovi dal dizionario dei timestamp
                with timestamps_lock:
                    if rid in request_timestamps:
                        del request_timestamps[rid]

def periodic_matcher():
    # Controlla periodicamente le mappe, trova le corrispondenze e popola auth_map.
    print("[+] Avvio del motore di abbinamento periodico (ogni 5 secondi).")
    while True:
        time.sleep(5)
        try:
            pending_json = run_cmd(f"bpftool map dump pinned {PENDING_REQS_MAP_PATH} -j")
            offers_json = run_cmd(f"bpftool map dump pinned {VLAN_OFFER_MAP_PATH} -j")

            pending_reqs = parse_map_dump(pending_json)
            vlan_offers = parse_map_dump(offers_json, use_formatted_value=True)

            if not pending_reqs or not vlan_offers:
                continue

            matched_ids = set(pending_reqs.keys()) & set(vlan_offers.keys())

            for mid in matched_ids:
                mac_value = pending_reqs.get(mid)
                vlan_info = vlan_offers.get(mid)

                if not isinstance(mac_value, list) or not isinstance(vlan_info, dict):
                    continue

                mac_hex_key = ' '.join([s.replace('0x', '') for s in mac_value])
                vlan_str_val = vlan_info.get('vlan_id_str')
                vlan_hex_value = None

                if vlan_str_val:
                    vlan_bytes = vlan_str_val.encode('ascii')
                    vlan_bytes_padded = vlan_bytes.ljust(8, b'\0')
                    vlan_hex_value = ' '.join(f'{b:02x}' for b in vlan_bytes_padded)

                if not mac_hex_key or not vlan_hex_value:
                    continue

                print(f"[MATCH] Trovata corrispondenza per ID {mid}! Scrivo su auth_map.")
                run_cmd(f"bpftool map update pinned {AUTH_MAP_PATH} key hex {mac_hex_key} value hex {vlan_hex_value}")

                key_id_hex = f"{mid:02x}"
                run_cmd(f"bpftool map delete pinned {PENDING_REQS_MAP_PATH} key hex {key_id_hex}")
                run_cmd(f"bpftool map delete pinned {VLAN_OFFER_MAP_PATH} key hex {key_id_hex}")

                # Rimuovi anche dal dizionario dei timestamp
                with timestamps_lock:
                    if mid in request_timestamps:
                        del request_timestamps[mid]

                print(f"[CLEANUP] Voce per ID {mid} rimossa dalle code.")

        except Exception as e:
            print(f"[ERROR] Errore nel motore di abbinamento: {e}")

def grant_access_controller():
    # Controlla auth_map e concede l'accesso
    print("[+] Avvio del controllore di accesso (ogni 2 secondi).")
    processed_macs = set() # Tiene traccia dei MAC in fase di elaborazione per evitare doppi comandi

    while True:
        time.sleep(2)
        try:
            auth_map_json = run_cmd(f"bpftool map dump pinned {AUTH_MAP_PATH} -j")
            if not auth_map_json:
                continue

            entries = json.loads(auth_map_json)
            for entry in entries:
                mac_hex_list = entry.get('key', [])
                vlan_hex_list = entry.get('value', [])

                if not mac_hex_list or not vlan_hex_list:
                    continue

                mac_str = ':'.join([s.replace('0x', '') for s in mac_hex_list])

                if mac_str in processed_macs:
                    continue

                print(f"Inizio autorizzazione per {mac_str} ---")
                processed_macs.add(mac_str)

                print(f"[AUTH] Inserimento regola temporanea per {mac_str}...")
                run_cmd(f"ebtables -I FORWARD 1 -s {mac_str} -j ACCEPT")

                client_port = get_port_for_mac(mac_str, BRIDGE_IFACE)

                print(f"[AUTH] Rimozione regola temporanea per {mac_str}...")
                run_cmd(f"ebtables -D FORWARD -s {mac_str} -j ACCEPT")

                if client_port:
                    print(f"Porta {client_port} trovata. Assegnazione VLAN per {mac_str}...")
                    vlan_str = "".join([chr(int(h, 16)) for h in vlan_hex_list if int(h, 16) != 0])

                    if vlan_str.isdigit():
                        vlan_id = int(vlan_str)
                        vlan_iface = f"{PHY_IFACE_FOR_VLAN}.{vlan_id}"

                        if 1 < vlan_id < 4095:
                            print(f"--- [SUCCESS] Accesso autorizzato per {mac_str} su porta {client_port} con VLAN {vlan_id}. ---")
                            # Creazione dell'interfaccia VLAN virtuale
                            run_cmd(f"ip link add link {PHY_IFACE_FOR_VLAN} name {vlan_iface} type vlan id {vlan_id}")
                            # Attivazione dell'interfaccia
                            run_cmd(f"ip link set {vlan_iface} up")
                            # Aggiunta dell'interfaccia al bridge
                            run_cmd(f"ip link set dev {vlan_iface} master {BRIDGE_IFACE}")
                            # Gestione traffico nuova VLAN
                            # VLAN ID accettatto da CE2 e l'untagged gestito
                            run_cmd(f"bridge vlan add dev {vlan_iface} vid {vlan_id} pvid untagged")
                            # VLAN ID accettatto da interfaccia fisica cliente e l'untagged gestito
                            run_cmd(f"bridge vlan add dev {client_port} vid {vlan_id} pvid untagged")
                            # Bridge consapevole della VLAN, OS host può comunicare su quella VLAN se necessario.
                            run_cmd(f"bridge vlan add dev {BRIDGE_IFACE} vid {vlan_id} self")

                            # Regola per il MAC sorgente, se non esiste già
                            if run_cmd(f"ebtables -L FORWARD | grep -q -i {mac_str}") is None:
                                print(f"\t>> Aggiunta regola FORWARD per MAC {mac_str}")
                                run_cmd(f"ebtables -A FORWARD -s {mac_str} -j ACCEPT")
                            else:
                                print(f"\t>> Regola FORWARD per MAC {mac_str} già esistente.")

                            # Regole per l'interfaccia VLAN, se non esistono già
                            if run_cmd(f"ebtables -L FORWARD | grep -q -i {vlan_iface}") is None:
                                print(f"\t>> Aggiunta regole per interfaccia {vlan_iface}")
                                run_cmd(f"ebtables -A FORWARD -i {vlan_iface} -j ACCEPT")
                            else:
                                print(f"\t>> Regole per interfaccia {vlan_iface} già esistenti.")

                            key_hex_for_delete = ' '.join([s.replace('0x', '') for s in mac_hex_list])
                            run_cmd(f"bpftool map delete pinned {AUTH_MAP_PATH} key hex {key_hex_for_delete}")
                            print(f"[AUTH] Configurazione per {mac_str} completata e voce rimossa da auth_map.")
                else:
                    print(f"[AUTH] FALLIMENTO: Impossibile trovare la porta per {mac_str}. La richiesta andrà in timeout.")

                processed_macs.discard(mac_str)

        except Exception as e:
            print(f"[ERROR] Errore critico nel controllore di accesso: {e}")
            processed_macs.clear()

def main():
    print("--- 802.1x Userspace Handler ---")

    for path in [PENDING_REQS_MAP_PATH, AUTH_MAP_PATH, VLAN_OFFER_MAP_PATH]:
        if not os.path.exists(path):
            print(f"[FATAL] Mappa {path} non trovata. Il programma eBPF non è caricato.")
            sys.exit(1)

    print("[+] Mappe BPF trovate. Avvio dei thread.")

    matcher = threading.Thread(target=periodic_matcher, daemon=True)
    matcher.start()

    grant_controller = threading.Thread(target=grant_access_controller, daemon=True)
    grant_controller.start()

    cleaner = threading.Thread(target=periodic_cleanup, daemon=True)
    cleaner.start()

    id_regex = re.compile(r"RADIUS message: .* identifier=(\d+)")
    mac_value_regex = re.compile(r"Value: '([0-9a-fA-F\-:]+)'")

    current_id = None
    expect_mac_on_next_line = False

    print(f"[HOSTAPD] Avvio e monitoraggio di hostapd...")
    try:
        cmd = ['hostapd', '-dd', '-K', HOSTAPD_CONF]
        process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, errors="ignore", bufsize=1)

        for line in iter(process.stdout.readline, ''):
            line = line.strip()

            if expect_mac_on_next_line and "Value: '" in line:
                mac_match = mac_value_regex.search(line)
                if mac_match and current_id is not None:
                    mac = mac_match.group(1).replace('-', ':').lower()
                    process_radius_request(current_id, mac)
                    current_id = None
                expect_mac_on_next_line = False
                continue

            if "RADIUS message: code=1 (Access-Request)" in line:
                id_match = id_regex.search(line)
                if id_match:
                    current_id = int(id_match.group(1))
                expect_mac_on_next_line = False

            if "Attribute 31 (Calling-Station-Id)" in line:
                expect_mac_on_next_line = True

    except Exception as e:
        print(f"[FATAL] Loop principale fallito: {e}", file=sys.stderr)
    finally:
        if 'process' in locals() and process.poll() is None: process.terminate()
        print("[+] Handler fermato.")

if __name__ == "__main__":
    main()