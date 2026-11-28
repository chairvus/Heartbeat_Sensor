# main.py for the ESP32: record the pulse sensor, then send the recording to the laptop.
#
# Press the BOOT button on the board to start a recording. The steps are:
#   1. countdown (get your finger on the sensor)
#   2. record to pulse_raw.csv on the flash, with Wi-Fi OFF (same conditions as your
#      earlier recordings, so the signal is not disturbed by Wi-Fi)
#   3. turn Wi-Fi on, send the file to the laptop (receiver.py), turn Wi-Fi off
#   4. wait for the next press of the BOOT button
#
# LED: on while recording. After sending: 3 short blinks = sent, many fast blinks =
# sending failed (the recording is still in pulse_raw.csv on the board).
#
# Needs config.py on the board (copy config_example.py and fill it in).
from machine import ADC, Pin
import network
import os
import time

try:
    import requests as urequests  # newer MicroPython
except ImportError:
    import urequests  # older MicroPython

import config

DURATION_S = 30  # how long to record, in seconds
SAMPLE_MS = 10  # one sample every 10 ms = 100 samples per second
FILE = "pulse_raw.csv"
COUNTDOWN_S = 3  # time to get ready before recording starts
CHUNK_LINES = 200  # lines per request when sending (about 2.5 KB)

sensor = ADC(Pin(34))
sensor.atten(ADC.ATTN_11DB)
led = Pin(2, Pin.OUT)
button = Pin(0, Pin.IN, Pin.PULL_UP)  # BOOT button: reads 0 while pressed
wlan = network.WLAN(network.STA_IF)


def blink(times, ms):
    for _ in range(times):
        led.value(1)
        time.sleep_ms(ms)
        led.value(0)
        time.sleep_ms(ms)


def wait_for_button():
    print("Press the BOOT button to record")
    while button.value() == 1:
        time.sleep_ms(50)
    time.sleep_ms(50)  # debounce
    while button.value() == 0:  # wait until it is released
        time.sleep_ms(50)


def record():
    # Check that the file will fit in the free flash space (about 13 bytes per sample)
    total_samples = DURATION_S * 1000 // SAMPLE_MS
    st = os.statvfs("/")
    free_bytes = st[0] * st[3]
    if total_samples * 13 > free_bytes - 100000:
        raise OSError(
            "Not enough free flash space. Lower DURATION_S or raise SAMPLE_MS."
        )

    for i in range(COUNTDOWN_S, 0, -1):
        print("Starting in", i)
        time.sleep(1)
    print("Recording for", DURATION_S, "s (LED on)...")

    led.value(1)
    buf = []
    count = 0
    start = time.ticks_ms()
    next_t = start

    with open(FILE, "w") as f:
        f.write("ms,value\n")
        while True:
            now = time.ticks_ms()
            elapsed = time.ticks_diff(now, start)
            if elapsed >= DURATION_S * 1000:
                break
            buf.append("%d,%d\n" % (elapsed, sensor.read()))
            count += 1
            if len(buf) >= 100:  # write to flash once per second, not per sample
                f.write("".join(buf))
                buf = []
            next_t = time.ticks_add(next_t, SAMPLE_MS)
            while time.ticks_diff(next_t, time.ticks_ms()) > 0:
                pass
        if buf:
            f.write("".join(buf))

    led.value(0)
    print("Done: %d samples saved to %s" % (count, FILE))


def wifi_on():
    wlan.active(False)
    time.sleep(1)
    wlan.active(True)
    time.sleep(1)
    wlan.scan()  # warm-up scan, the first one is often empty
    for attempt in range(3):
        wlan.connect(config.WIFI_SSID, config.WIFI_PASS)
        start = time.ticks_ms()
        while not wlan.isconnected():
            if time.ticks_diff(time.ticks_ms(), start) > 15000:
                break
            time.sleep_ms(200)
        if wlan.isconnected():
            print("Wi-Fi OK:", wlan.ifconfig()[0])
            return
        print("Wi-Fi attempt", attempt + 1, "failed")
        wlan.disconnect()
        time.sleep(1)
    raise OSError("Wi-Fi connection failed (check SSID, password, 2.4 GHz)")


def wifi_off():
    wlan.active(False)


def post(path, data=b""):
    """POST to the laptop and return the answer text.

    A connection problem is tried 3 times. If the laptop answers with an error
    (wrong token, unknown file), that is reported at once.
    """
    last = None
    for _ in range(3):
        try:
            r = urequests.post(
                config.SERVER + path, data=data, headers={"X-Token": config.TOKEN}
            )
        except OSError as e:
            last = e
            time.sleep(1)
            continue
        try:
            if r.status_code != 200:
                raise OSError("laptop answered %d" % r.status_code)
            return r.text
        finally:
            r.close()
    raise OSError("could not reach the laptop (%s)" % last)


def upload():
    wifi_on()
    name = post("/start").strip()
    print("Sending as", name)
    with open(FILE) as f:
        lines = []
        for line in f:
            lines.append(line)
            if len(lines) >= CHUNK_LINES:
                post("/chunk/" + name, "".join(lines).encode())
                lines = []
        if lines:
            post("/chunk/" + name, "".join(lines).encode())
    post("/finish/" + name)
    print("Sent:", name)


def main():
    while True:
        wait_for_button()
        try:
            record()
            upload()
            blink(3, 150)
        except Exception as e:
            print("Failed:", e)
            led.value(0)
            blink(10, 60)
        finally:
            wifi_off()


main()
