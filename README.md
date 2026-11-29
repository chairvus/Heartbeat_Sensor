# ESP32 Pulse Monitor

Record a pulse sensor with an ESP32, send the recording over Wi-Fi to your laptop, and look at the filtered signal, the estimated heart rate (BPM), and a quality label in a web page.

> **This is a prototype built for a programming course. It is not a medical device.** A low-cost analog pulse sensor can show a trend, but it cannot diagnose anything. Do not use it to make health decisions.

## How it works

```
ESP32 + pulse sensor  --Wi-Fi-->  receiver.py (Flask, on your laptop)  --saves-->  data/ folder
                                                                                        ^
                                      Streamlit web page (app.py)  --reads--------------+
                                                ^
                                      Android phone or any browser on the same network
```

1. You press the **BOOT** button on the ESP32. After a 3 second countdown it records 30 seconds of the sensor at 100 samples per second (Wi-Fi is off while recording, so it does not disturb the signal).
2. The ESP32 turns Wi-Fi on and sends the recording to `receiver.py` on your laptop.
3. `receiver.py` saves it as `data/pulse_<date>_<time>.csv`.
4. The web page (`app.py`) lists the recordings, filters the signal, detects the beats, estimates the BPM, and tells you how trustworthy the reading is.

## What you need

**Hardware**
- An ESP32 development board with a BOOT button and an on-board LED (LED on GPIO 2, button on GPIO 0)
- An analog pulse sensor module

| Sensor pin | ESP32 pin |
|---|---|
| Signal (S) | GPIO 34 |
| VCC (+) | 3V3 (not 5V) |
| GND (-) | GND |

Use an ADC1 pin (GPIO 32 to 39) for the signal. ADC2 pins do not work reliably when Wi-Fi is on. If your board uses different pins, change them at the top of `esp32/main.py`.

**Software**
- Python 3.9 or newer on your computer
- [MicroPython firmware](https://micropython.org/download/ESP32_GENERIC/) on the ESP32
- `mpremote` to copy files to the board: `pip install mpremote`
- A 2.4 GHz Wi-Fi network (the ESP32 does not support 5 GHz). A phone hotspot works well.

## Setup

**1. Get the project and install the packages**

```bash
git clone https://github.com/<your-username>/esp32-pulse-monitor.git
cd esp32-pulse-monitor
python3 -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

**2. Choose a secret word (token)**

The token makes sure only your ESP32 can write files to your laptop. Pick any long random word and use the same word in two places:
- `TOKEN` in `receiver.py` (or set the environment variable `PULSE_TOKEN`)
- `TOKEN` in `config.py` (next step)

**3. Find your laptop's IP address**

Connect the laptop to the same Wi-Fi as the ESP32, then:

```bash
ipconfig getifaddr en0            # macOS. On Windows use ipconfig, on Linux hostname -I
```

**4. Create `config.py` for the ESP32**

```bash
cp esp32/config_example.py config.py
```

Edit `config.py`: your Wi-Fi name and password, `SERVER = "http://<laptop-ip>:8000"`, and the token. **Never commit or share this file.** It is already listed in `.gitignore`.

**5. Put the program on the ESP32 (USB cable, once)**

```bash
mpremote cp esp32/main.py :main.py
mpremote cp config.py :config.py
mpremote reset
```

After this the board runs the program every time it is powered. The USB cable is only needed for power from then on.

## Record and view

1. In terminal 1 (receiver): `python3 receiver.py`
2. In terminal 2 (website): `streamlit run app.py`
3. Power the ESP32. Press **BOOT** once, put your finger on the sensor during the countdown, and keep still.
4. The LED is on while recording. About 10 seconds after it goes off, **3 short blinks** mean the file was sent. Many fast blinks mean sending failed (see Troubleshooting).
5. In the web page, click **Refresh list**. The newest recording is on top.
6. To open the page on a phone, use the **Network URL** that Streamlit prints. The phone must be on the same network. Allow incoming connections if your firewall asks.

### Tips for a good recording
- Put the sensor on the **fingertip pad**, held with light, constant pressure (tape or a rubber band, not by hand).
- Cover the sensor with a layer of clear tape to protect it from sweat.
- Rest the hand on a table and stay still. Shield the sensor from bright light.
- Ignore the first seconds after placing the finger. Use the time range slider in the web page to skip them.

## The web page

- Choose a recording from the `data` folder (newest first) or upload a CSV
- Select a time range and change the band-pass filter limits and clipping limits
- See the raw signal, the filtered signal with detected beats, and the BPM estimate over time
- See the quality label and the numbers behind it
- Download the processed data as CSV
- Delete recordings (permanent, with a safety checkbox)

### How the BPM is estimated

1. Resample the recording to an even 100 Hz grid
2. Mark clipped samples (stuck at the bottom or top of the ADC range)
3. Limit movement spikes (values beyond the 2nd and 98th percentile)
4. Band-pass filter, 0.7 to 3.0 Hz (42 to 180 BPM), zero-phase
5. Detect beats and drop intervals that do not fit their neighbours
6. BPM from the median beat interval, cross-checked by autocorrelation

### Quality label

| Label | Meaning |
|---|---|
| Good | Few clipped samples and the two BPM estimates agree |
| Uncertain | The two BPM estimates differ by more than 15 % |
| Bad | More than 10 % of the samples are clipped, or no reliable beats were found |

These are adjustable defaults at the top of `pulse_core.py`. They are not medical criteria.

## Command line

The same processing works without the web page:

```bash
python process_pulse.py data/pulse_20261128_203352.csv
python process_pulse.py data/pulse_20261128_203352.csv --start 10 --end 40
```

It prints the results and saves `pulse_processed.csv` and `pulse_processed.png`.

The CSV format is two columns, `ms,value` (milliseconds since the start, and the raw ADC value from 0 to 4095).

## Clearing data

- **On the ESP32:** `mpremote fs ls` lists the files. Delete the recording with `mpremote fs rm :pulse_raw.csv`. Do not delete `main.py` or `config.py`. After using `mpremote`, press the **EN** button or run `mpremote reset`, so the program starts again.
- **On the laptop:** use **Delete recordings** in the web page, or delete the files in the `data` folder.

## Troubleshooting

| Problem | What to check |
|---|---|
| Pressing BOOT does nothing | `mpremote` interrupts the running program. Press **EN** or run `mpremote reset`. Do not hold BOOT while resetting. The LED only comes on after the 3 second countdown. |
| Many fast blinks, "could not reach the laptop" | Laptop and ESP32 on the same network? Correct IP in `SERVER`? `receiver.py` running? Firewall allowing it? Some networks (for example campus Wi-Fi) block devices from reaching each other, so try a phone hotspot. The laptop IP can change between sessions. |
| "laptop answered 403" | The token in `config.py` and in `receiver.py` is not the same. |
| "Wi-Fi connection failed" | Check the name and password. The network must be 2.4 GHz. |
| `ImportError` for `requests` or `urequests` on the board | Install it with `mpremote mip install requests`. |
| Signal flat at 0 or 4095, or "Bad reading" | The signal is clipping. See the tips for a good recording. Check that the sensor is on 3V3 and on an ADC1 pin. |
| The two BPM estimates disagree | Often one method counts a second bump of each pulse as an extra beat. Compare with your real pulse (count it for 30 seconds) before trusting either number. |

## Privacy

Recordings are health-related data. Keep the receiver on your local network only, keep the token private, and delete recordings you no longer need.

## Project structure

```
.
├── app.py               Streamlit web page
├── pulse_core.py        Signal processing (used by the web page and the command line)
├── process_pulse.py     Command-line version of the processing
├── receiver.py          Flask receiver that saves recordings from the ESP32
├── requirements.txt     Python packages for the laptop
├── esp32/
│   ├── main.py          Program for the ESP32 (record, then send over Wi-Fi)
│   └── config_example.py   Template for config.py (Wi-Fi, laptop address, token)
└── data/                Received recordings (created automatically, not committed)
```

## Limitations

- A cheap analog sensor clips easily when the finger moves or presses too hard, and software cannot recover clipped samples.
- The BPM estimates have not been validated against a medical device.
- There is no user login on the web page. Anyone on the same network who knows the address can open it.
