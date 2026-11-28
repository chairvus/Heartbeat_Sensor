# Copy this file to config.py, fill in your own values, and keep config.py private
# (do not share it, and do not put it in a report or a repository).
# Both main.py and this file go onto the ESP32.

WIFI_SSID = "your-wifi-name"  # must be a 2.4 GHz network
WIFI_PASS = "your-wifi-password"

# Address of the laptop that runs receiver.py: http://<laptop IP>:8000
# On a Mac, find the IP with:  ipconfig getifaddr en0
SERVER = "http://192.168.1.50:8000"

# Same word as TOKEN in receiver.py
TOKEN = "change-me"
