"""Receiver: accepts recordings sent by the ESP32 over Wi-Fi and saves them in data/.

Run (in its own terminal, next to the website):
    python3 receiver.py

The ESP32 sends a recording in three kinds of requests:
    POST /start          -> the receiver makes a new file and answers with its name
    POST /chunk/<name>   -> the receiver appends the lines in the request body
    POST /finish/<name>  -> the receiver renames the file so the website can see it

While a recording is arriving it is called <name>.part, so the website never opens
a half-finished file.

Every request must carry the header  X-Token  with the same word as TOKEN below.
Keep this word private. It stops other devices on the network from writing files.
"""

import os
import re
import time
from pathlib import Path

from flask import Flask, abort, request

TOKEN = os.environ.get(
    "PULSE_TOKEN", "O3nuI1d"
)  # must match TOKEN in config.py on the ESP32
PORT = 8000
DATA_DIR = Path(__file__).parent / "data"
DATA_DIR.mkdir(exist_ok=True)

NAME_RE = re.compile(
    r"^pulse_\d{8}_\d{6}(_\d+)?\.csv$"
)  # the only file names we accept

app = Flask(__name__)


def check_token():
    if request.headers.get("X-Token") != TOKEN:
        abort(403)


def part_path(name):
    if not NAME_RE.match(name):
        abort(400)
    return DATA_DIR / (name + ".part")


@app.post("/start")
def start():
    check_token()
    base = time.strftime("pulse_%Y%m%d_%H%M%S")
    name, n = base + ".csv", 1
    while (DATA_DIR / name).exists() or (DATA_DIR / (name + ".part")).exists():
        name = "%s_%d.csv" % (base, n)  # two recordings in the same second
        n += 1
    (DATA_DIR / (name + ".part")).write_bytes(b"")
    print("Receiving", name)
    return name


@app.post("/chunk/<name>")
def chunk(name):
    check_token()
    path = part_path(name)
    if not path.exists():
        abort(404)
    with open(path, "ab") as f:
        f.write(request.get_data())
    return "ok"


@app.post("/finish/<name>")
def finish(name):
    check_token()
    path = part_path(name)
    if not path.exists():
        abort(404)
    path.rename(DATA_DIR / name)
    print("Saved", name)
    return "ok"


if __name__ == "__main__":
    if TOKEN == "change-me":
        print(
            "WARNING: TOKEN is still 'change-me'. Change it, here and in config.py on the ESP32."
        )
    print("Saving recordings in", DATA_DIR)
    app.run(host="0.0.0.0", port=PORT)
