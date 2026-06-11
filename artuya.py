"""
artuya.py — ArtNet-to-Tuya bridge.

Receives DMX data via ArtNet and controls Tuya smart lamps over the local network.

Usage:
  python artuya.py                                Run the bridge
  python artuya.py --setup API_KEY API_SECRET REGION   Setup Tuya cloud connection
  python artuya.py --clean                        Remove Tuya-related files
"""

import os
import sys

# ── venv check ──────────────────────────────────────────────────────────────
VENV_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".venv")

if sys.prefix == sys.base_prefix:
    if not os.path.isdir(VENV_DIR):
        print("[ERROR] Virtual environment not found. Please run setup.bat first.")
        sys.exit(1)
    venv_python = os.path.join(VENV_DIR, "Scripts", "python.exe")
    os.execv(venv_python, [venv_python] + sys.argv)

# ─────────────────────────────────────────────────────────────────────────────

import argparse
import json
import time
import threading

# Add lib directories to path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "lib", "tinytuya"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "lib", "stupidArtnet"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "lib"))

import tinytuya
from stupidArtnet import StupidArtnetServer
from E27A60.E27A60 import E27A60

SETTINGS_FILE = "settings.json"
DEVICES_FILE = "devices.json"
TINYTUYA_FILE = "tinytuya.json"
SNAPSHOT_FILE = "snapshot.json"

CLEAN_FILES = [TINYTUYA_FILE, DEVICES_FILE, SNAPSHOT_FILE]

DEVICE_TYPES = {
    "E27A60": E27A60,
}

SETTINGS_TEMPLATE = {
    "tuya": {
        "interface_ip": "interface_ip_for_tuya_devices",
        "update_rate": 5
    },
    "artnet": {
        "interface_ip": "interface_ip_for_artnet_data",
        "universe_start": 1,
        "universe_end": 1
    },
    "devices": {}
}


# ── helpers ──────────────────────────────────────────────────────────────────

def load_json(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4, ensure_ascii=False)


def build_devices_index(devices_json):
    """Build a dict keyed by device id from the devices.json list."""
    index = {}
    for dev in devices_json:
        index[dev["id"]] = dev
    return index


# ── clean command ────────────────────────────────────────────────────────────

def run_clean():
    print("Cleaning Tuya-related files...")
    removed = 0
    for filepath in CLEAN_FILES:
        if os.path.exists(filepath):
            os.remove(filepath)
            print(f"  Removed {filepath}")
            removed += 1
        else:
            print(f"  {filepath} not found, skipping.")
    print(f"\nDone. Removed {removed} file(s).")


# ── setup command ────────────────────────────────────────────────────────────

def run_setup(api_key, api_secret, region):
    print("Connecting to Tuya Cloud...")
    cloud = tinytuya.Cloud(
        apiRegion=region,
        apiKey=api_key,
        apiSecret=api_secret,
    )

    print("Fetching device list...")
    devices = cloud.getdevices()

    if isinstance(devices, dict) and "Error" in devices:
        print(f"[ERROR] Cloud API error: {devices}")
        sys.exit(1)

    if not devices:
        print("[WARNING] No devices found on your Tuya account.")
        sys.exit(1)

    # Save tinytuya.json for future Cloud() calls
    save_json(TINYTUYA_FILE, {
        "apiKey": api_key,
        "apiSecret": api_secret,
        "apiRegion": region,
        "apiDeviceID": "",
    })
    print(f"  Saved cloud credentials to {TINYTUYA_FILE}")

    # Save devices.json
    save_json(DEVICES_FILE, devices)
    print(f"  Saved {len(devices)} device(s) to {DEVICES_FILE}")

    # Print discovered devices
    print("\nDiscovered devices:")
    for dev in devices:
        ip_str = dev.get("ip", "N/A") or "N/A"
        ver_str = dev.get("version", "N/A") or "N/A"
        print(f"  [{dev['id']}] {dev['name']}  (IP: {ip_str}, v{ver_str})")

    # Create settings.json if it doesn't exist
    if not os.path.exists(SETTINGS_FILE):
        settings = dict(SETTINGS_TEMPLATE)
        settings["devices"] = {}
        addr = 1
        for i, dev in enumerate(devices):
            dev_type = "E27A60"
            channels = DEVICE_TYPES.get(dev_type, E27A60).CHANNELS
            settings["devices"][str(i)] = {
                "name": dev.get("name", f"Device {i}"),
                "type": dev_type,
                "device_id": dev["id"],
                "artnet_universe": 1,
                "artnet_address": addr,
            }
            addr += channels
        save_json(SETTINGS_FILE, settings)
        print(f"\n  Created {SETTINGS_FILE} with {len(devices)} device(s).")
        print(f"  Please review {SETTINGS_FILE} and adjust ArtNet addresses/universes as needed.")
    else:
        print(f"\n  {SETTINGS_FILE} already exists — not overwritten.")
        print("  Check devices.json for newly discovered device IDs if you need to add them.")

    print("\nSetup complete. Run 'python artuya.py' to start the bridge.")


# ── bridge ───────────────────────────────────────────────────────────────────

def run_bridge():
    settings = load_json(SETTINGS_FILE)
    devices_json = load_json(DEVICES_FILE)
    devices_index = build_devices_index(devices_json)

    update_rate = settings.get("tuya", {}).get("update_rate", 5)
    update_interval = 1.0 / max(1, update_rate)

    universe_start = settings.get("artnet", {}).get("universe_start", 1)
    universe_end = settings.get("artnet", {}).get("universe_end", 1)

    # Build device instances
    device_entries = settings.get("devices", {})
    active_devices = []

    for key, dev_cfg in device_entries.items():
        dev_id = dev_cfg.get("device_id", "")
        dev_name = dev_cfg.get("name", f"Device {key}")
        dev_type_name = dev_cfg.get("type", "E27A60")
        artnet_universe = dev_cfg.get("artnet_universe", 1)
        artnet_address = dev_cfg.get("artnet_address", 1)

        if dev_id not in devices_index:
            print(f"  [WARNING] Device '{dev_name}' (id: {dev_id}) not found in {DEVICES_FILE}. Skipping.")
            continue

        dev_info = devices_index[dev_id]
        local_key = dev_info.get("key", "")
        ip = dev_info.get("ip", "")
        version = dev_info.get("version", "3.5")

        if not ip:
            print(f"  [WARNING] Device '{dev_name}' has no IP address in {DEVICES_FILE}. Skipping.")
            continue

        if not local_key:
            print(f"  [WARNING] Device '{dev_name}' has no local key in {DEVICES_FILE}. Skipping.")
            continue

        DeviceClass = DEVICE_TYPES.get(dev_type_name)
        if not DeviceClass:
            print(f"  [WARNING] Unknown device type '{dev_type_name}' for '{dev_name}'. Skipping.")
            continue

        try:
            ver = float(version) if version else 3.5
        except (ValueError, TypeError):
            ver = 3.5

        try:
            device = DeviceClass(dev_id, ip, local_key, version=ver)
            active_devices.append({
                "name": dev_name,
                "device": device,
                "universe": artnet_universe,
                "address": artnet_address,  # 1-based DMX address
                "channels": DeviceClass.CHANNELS,
                "last_sent": None,
            })
            print(f"  [{dev_name}] Connected (IP: {ip}, Universe: {artnet_universe}, Address: {artnet_address})")
        except Exception as e:
            print(f"  [ERROR] Failed to initialize '{dev_name}': {e}")
            continue

    if not active_devices:
        print("\n[ERROR] No active devices configured. Check your settings.json and devices.json.")
        sys.exit(1)

    # Turn ON all devices
    print("\nTurning on all devices...")
    for entry in active_devices:
        try:
            entry["device"].turn_on()
            print(f"  [{entry['name']}] ON")
        except Exception as e:
            print(f"  [{entry['name']}] Failed to turn on: {e}")

    # Start ArtNet server
    print("\nStarting ArtNet server (port 6454)...")
    artnet_server = StupidArtnetServer()

    # Shared buffers for each universe (updated by ArtNet callbacks)
    universe_buffers = {}
    buffer_lock = threading.Lock()

    def make_callback(universe):
        def callback(data):
            with buffer_lock:
                universe_buffers[universe] = list(data)
        return callback

    # Register listeners for each universe in range
    for uni in range(universe_start, universe_end + 1):
        listener_id = artnet_server.register_listener(
            universe=uni,
            callback_function=make_callback(uni),
        )
        print(f"  Listening on Universe {uni} (listener {listener_id})")

    print(f"\nBridge running at max {update_rate} Hz update rate. Press Ctrl+C to stop.\n")

    # Main update loop
    try:
        while True:
            with buffer_lock:
                buffers_snapshot = dict(universe_buffers)

            for entry in active_devices:
                uni = entry["universe"]
                if uni not in buffers_snapshot:
                    continue

                buffer = buffers_snapshot[uni]
                addr = entry["address"] - 1  # Convert 1-based to 0-based index
                ch_count = entry["channels"]

                if addr < 0 or addr + ch_count > len(buffer):
                    continue

                current = buffer[addr:addr + ch_count]

                if current == entry["last_sent"]:
                    continue

                try:
                    entry["device"].update_from_dmx(current)
                    entry["last_sent"] = current
                except Exception as e:
                    print(f"  [{entry['name']}] Update error: {e}")

            time.sleep(update_interval)

    except KeyboardInterrupt:
        print("\n\nShutting down...")
    finally:
        del artnet_server
        print("ArtNet server stopped. Goodbye.")


# ── main ─────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="ARTuya — ArtNet-to-Tuya bridge",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--setup",
        nargs=3,
        metavar=("API_KEY", "API_SECRET", "REGION"),
        help="Setup Tuya cloud connection. Regions: cn, us, us-e, eu, eu-w, in, sg",
    )
    parser.add_argument(
        "--clean",
        action="store_true",
        help="Remove Tuya-related files (tinytuya.json, devices.json, snapshot.json)",
    )
    args = parser.parse_args()

    # ── --clean mode ──
    if args.clean:
        run_clean()
        return

    # ── --setup mode ──
    if args.setup:
        api_key, api_secret, region = args.setup
        run_setup(api_key, api_secret, region)
        return

    # ── normal run ──
    has_settings = os.path.exists(SETTINGS_FILE)
    has_devices = os.path.exists(DEVICES_FILE)

    if not has_settings:
        # No settings.json — ask for network IP, scan, and create it
        print("============================================")
        print("  ARTuya — First-Time Setup")
        print("============================================\n")
        print("No settings.json found. Let's create one.\n")

        tuya_ip = input("Enter the network interface IP for Tuya devices: ").strip()
        if not tuya_ip:
            print("[ERROR] No IP provided. Exiting.")
            return

        print(f"\nScanning for Tuya devices on the network (this may take ~18 seconds)...")
        scanned = tinytuya.deviceScan(verbose=True, color=False)

        settings = {
            "tuya": {
                "interface_ip": tuya_ip,
                "update_rate": 5,
            },
            "artnet": {
                "interface_ip": tuya_ip,
                "universe_start": 1,
                "universe_end": 1,
            },
            "devices": {},
        }

        if scanned:
            addr = 1
            idx = 0
            for _, dev_info in scanned.items():
                dev_id = dev_info.get("gwId", "")
                dev_name = dev_info.get("name", f"Device {idx}")
                dev_type = "E27A60"
                channels = DEVICE_TYPES.get(dev_type, E27A60).CHANNELS
                settings["devices"][str(idx)] = {
                    "name": dev_name,
                    "type": dev_type,
                    "device_id": dev_id,
                    "artnet_universe": 1,
                    "artnet_address": addr,
                }
                addr += channels
                idx += 1
            print(f"\nFound {len(scanned)} device(s) on the network.")
        else:
            print("\nNo devices found via network scan.")

        save_json(SETTINGS_FILE, settings)
        print(f"Created {SETTINGS_FILE}.")

        if not has_devices:
            print(f"\nNext step — run setup to fetch local keys from Tuya Cloud:")
            print(f"  python artuya.py --setup YOUR_API_KEY YOUR_API_SECRET YOUR_REGION")
            print(f"\nRegions: cn, us, us-e, eu, eu-w, in, sg")
        return

    if has_settings and not has_devices:
        print(f"{DEVICES_FILE} not found. Run setup to discover devices and fetch local keys:")
        print(f"  python artuya.py --setup YOUR_API_KEY YOUR_API_SECRET YOUR_REGION")
        return

    # Both files exist — run bridge
    print("============================================")
    print("  ARTuya — ArtNet-to-Tuya Bridge")
    print("============================================\n")
    run_bridge()


if __name__ == "__main__":
    main()
