# Network test for the ESP32: finds out WHERE sending to the laptop fails.
#
# Run it from your laptop (nothing is saved on the board):
#     mpremote run esp32/net_test.py
#
# It checks three things in order and prints what it finds:
#   1. Does the board connect to Wi-Fi, and is it on the same network as the laptop?
#   2. Can the board open a connection to the laptop (the address in config.py)?
#   3. Does the receiver answer, and does it accept the token?
# Afterwards press the EN button (or run: mpremote reset) so main.py starts again.
import errno
import network
import socket
import time

import config

try:
    import requests as urequests  # newer MicroPython
except ImportError:
    import urequests  # older MicroPython


def ip_to_int(ip):
    a, b, c, d = [int(x) for x in ip.split(".")]
    return (a << 24) | (b << 16) | (c << 8) | d


def is_ip(text):
    parts = text.split(".")
    return len(parts) == 4 and all(p.isdigit() for p in parts)


print("SERVER in config.py:", config.SERVER)
if not config.SERVER.startswith("http://"):
    print("  PROBLEM: SERVER must start with http:// (not https://)")
rest = config.SERVER.split("://")[-1].split("/")[0]
host, _, port = rest.partition(":")
port = int(port) if port else 80
print("  -> laptop address:", host, " port:", port)

# ---------- 1. Wi-Fi ----------
print("\n[1] Wi-Fi")
wlan = network.WLAN(network.STA_IF)
wlan.active(False)
time.sleep(1)
wlan.active(True)
time.sleep(1)

print("  looking for the network:", config.WIFI_SSID)
found = False
for ap in wlan.scan():
    if ap[0].decode() == config.WIFI_SSID:
        found = True
        print("  found. channel %d, signal %d dBm" % (ap[2], ap[3]))
if not found:
    print("  NOT found: wrong name, too far away, or a 5 GHz-only network")

wlan.connect(config.WIFI_SSID, config.WIFI_PASS)
start = time.ticks_ms()
while not wlan.isconnected() and time.ticks_diff(time.ticks_ms(), start) < 20000:
    time.sleep_ms(200)
if not wlan.isconnected():
    raise SystemExit(
        "  FAILED to connect (status %s). Check name, password, 2.4 GHz."
        % wlan.status()
    )

ip, mask, gateway, _ = wlan.ifconfig()
print("  connected. board IP: %s  netmask: %s  gateway: %s" % (ip, mask, gateway))
if is_ip(host):
    same = (ip_to_int(ip) & ip_to_int(mask)) == (ip_to_int(host) & ip_to_int(mask))
    if same:
        print("  board and laptop address are in the same network: yes")
    else:
        print("  board and laptop address are in the same network: NO")
        print("  -> the board and the laptop are probably on different networks,")
        print("     or the address in SERVER is old or wrong")

# ---------- 2. Can the board reach the laptop? ----------
print("\n[2] Opening a connection to %s:%d" % (host, port))
s = socket.socket()
s.settimeout(5)
reached = False
try:
    s.connect(socket.getaddrinfo(host, port)[0][-1])
    reached = True
    print("  OK: the laptop accepted the connection")
except OSError as e:
    code = e.args[0] if e.args else None
    print("  FAILED:", e)
    if code == getattr(errno, "ETIMEDOUT", None):
        print("  -> timed out: the packets do not arrive (different network, wrong")
        print(
            "     address, a firewall, or a network that blocks device-to-device traffic)"
        )
    elif code == getattr(errno, "ECONNREFUSED", None):
        print("  -> the laptop is reachable but nothing listens on that port")
        print("     (receiver.py not running, or the wrong port)")
    elif code == getattr(errno, "EHOSTUNREACH", None):
        print("  -> no route to that address (different network or wrong address)")
finally:
    s.close()

# ---------- 3. Does the receiver answer, and is the token accepted? ----------
print("\n[3] Asking the receiver")
if not reached:
    print("  skipped: step 2 failed")
else:
    # This file name does not exist, so a correct token gives 404 and a wrong token
    # gives 403. Nothing is created on the laptop.
    url = config.SERVER + "/chunk/pulse_20000101_000000.csv"
    try:
        r = urequests.post(url, data=b"", headers={"X-Token": config.TOKEN})
        code = r.status_code
        r.close()
        print("  receiver answered with status", code)
        if code == 404:
            print(
                "  OK: 404 is the expected answer. The receiver is reachable and the token is accepted."
            )
        elif code == 403:
            print(
                "  -> the token in config.py is not the same as the one in receiver.py"
            )
        else:
            print("  -> unexpected answer")
    except Exception as e:
        print("  FAILED:", e)

print("\nDone. Press the EN button (or run: mpremote reset) so main.py starts again.")
