from machine import ADC, Pin
from oled_ui import HeartOLED
import network
import os
import time

try:
    import requests as urequests  # newer MicroPython
except ImportError:
    import urequests  # older MicroPython

import config

DURATION_S = 10  # how long to record, in seconds
SAMPLE_MS = 10  # one sample every 10 ms = 100 samples per second
FILE = "pulse_raw.csv"
COUNTDOWN_S = 3  # time to get ready before recording starts
CHUNK_LINES = 1200  # send the ~1001-line recording in 1 chunk (~10 KB)

sensor = ADC(Pin(34))
sensor.atten(ADC.ATTN_11DB)
led = Pin(2, Pin.OUT)
button = Pin(0, Pin.IN, Pin.PULL_UP)  # BOOT button: reads 0 while pressed
wlan = network.WLAN(network.STA_IF)
oled = HeartOLED(scl_pin=22, sda_pin=21)


def blink(times, ms):
    for _ in range(times):
        led.value(1)
        time.sleep_ms(ms)
        led.value(0)
        time.sleep_ms(ms)


def wait_for_button():
    print("Press the BOOT button to record")
    oled.show_wait_boot()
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
        oled.show_countdown(i)
    print("Recording for", DURATION_S, "s (LED on)...")

    led.value(1)
    buf = []
    count = 0
    start = time.ticks_ms()
    next_t = start

    # variable deteksi untuk oled
    bpm_live = 0
    last_beat_ms = None
    above_peak = False
    beat_flag = False

    with open(FILE, "w") as f:
        f.write("ms,value\n")
        while True:
            now = time.ticks_ms()
            elapsed = time.ticks_diff(now, start)
            if elapsed >= DURATION_S * 1000:
                break
            val = sensor.read()
            buf.append("%d,%d\n" % (elapsed, val))
            count += 1
            if val > 2200 and not above_peak:
                above_peak = True
                beat_flag = True
                if last_beat_ms is not None:
                    interval_ms = time.ticks_diff(elapsed, last_beat_ms)
                    if 330 <= interval_ms <= 1500:
                        instant_bpm = int(60000 / interval_ms)
                        bpm_live = (
                            instant_bpm
                            if bpm_live == 0
                            else int(0.7 * bpm_live + 0.3 * instant_bpm)
                        )
                last_beat_ms = elapsed
            elif val < 1900:
                above_peak = False

            # Update tampilan OLED tiap 5 sampel (~50 ms) agar sampling 100 Hz tetap terjaga
            if count % 5 == 0:
                sisa = DURATION_S - (elapsed // 1000)
                oled.update_live(bpm=bpm_live, beat_detected=beat_flag, sisa_detik=sisa)
                beat_flag = False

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
    oled.show_status("Selesai rekam", "Mengirim data :)")


def wifi_on():
    if wlan.isconnected():
        return
    if not wlan.active():
        wlan.active(True)
        time.sleep_ms(200)
    try:
        if hasattr(wlan, "PM_NONE"):
            wlan.config(pm=wlan.PM_NONE)
    except Exception:
        pass
    for attempt in range(3):
        wlan.connect(config.WIFI_SSID, config.WIFI_PASS)
        start = time.ticks_ms()
        while not wlan.isconnected():
            if time.ticks_diff(time.ticks_ms(), start) > 15000:
                break
            time.sleep_ms(100)
        if wlan.isconnected():
            print("Wi-Fi OK:", wlan.ifconfig()[0])
            return
        print("Wi-Fi attempt", attempt + 1, "failed")
        wlan.disconnect()
        time.sleep_ms(500)
    raise OSError("Wi-Fi connection failed (check SSID, password, 2.4 GHz)")


def _post(path, data=b""):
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
            time.sleep_ms(300)
            continue
        try:
            if r.status_code != 200:
                raise OSError("laptop answered %d" % r.status_code)
            return r.text
        finally:
            r.close()
    raise OSError("could not reach the laptop (%s)" % last)


timings = []


def post(path, data=b""):
    # same as before, but remembers how long each request took (retries included)
    t = time.ticks_ms()
    try:
        return _post(path, data)
    finally:
        timings.append(
            (path.split("/")[1], time.ticks_diff(time.ticks_ms(), t), len(data))
        )


def upload():
    t0 = time.ticks_ms()
    while timings:
        timings.pop()
    was_connected = wlan.isconnected()
    wifi_on()
    wifi_ms = time.ticks_diff(time.ticks_ms(), t0)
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
    total = time.ticks_diff(time.ticks_ms(), t0)
    print("Sent:", name)
    print(
        "TIMING wifi "
        + str(wifi_ms)
        + " ms (was connected before: "
        + str(was_connected)
        + ")"
    )
    for label, ms, size in timings:
        print("TIMING " + label + " " + str(ms) + " ms, " + str(size) + " bytes")
    print("TIMING total " + str(total) + " ms")
    try:
        print("TIMING signal " + str(wlan.status("rssi")) + " dBm")
    except Exception:
        pass
    oled.show_status("Terkirim!", name[:16])


def main():
    try:
        oled.show_status("Menghubungkan", "Wi-Fi...")
        wifi_on()
    except Exception as e:
        print("Initial Wi-Fi failed:", e)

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


main()
