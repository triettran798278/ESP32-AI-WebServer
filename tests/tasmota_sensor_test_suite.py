#!/usr/bin/env python3
"""
Self-operating automated test suite for ONE ESP32-S3 Tasmota board
(tasmota32s3-gateway) with DHT20 (I2C, T01) and InnoLab BLE light sensor (T03).

Supports three transports:
  1. HTTP (Wi-Fi LAN):   python tasmota_sensor_test_suite.py --mode http --host 192.168.1.50
  2. USB Serial (auto):  python tasmota_sensor_test_suite.py --mode serial
     (or explicit port): python tasmota_sensor_test_suite.py --mode serial --port COM3
  3. Dry-run simulator:  python tasmota_sensor_test_suite.py --simulate

Outputs (saved inside --out-dir, default: ./test_results_<timestamp>):
  - raw_log.txt              Full timestamped command/response log
  - sensor_samples.csv       Per-sample DHT20 + InnoLux BLE telemetry
  - reconnect_trials.csv     Automated BLE disable/enable recovery timings
  - summary.json             Machine-readable stats
  - summary_table.md         Ready-to-paste Chapter 4 Table 4.1 (Markdown)
  - fig_ch4_sensors.png      4-panel graph (Temp/Hum, Lux & Age, Latency, Reconnect)
  - fig_ch4_ble_health.png   BLE frame integrity & cumulative counters
"""

import argparse
import csv
import json
import math
import random
import re
import sys
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, asdict
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

plt.rcParams["font.family"] = "sans-serif"
plt.rcParams["font.sans-serif"] = ["Noto Sans", "DejaVu Sans", "Arial"]
plt.rcParams["axes.unicode_minus"] = False

COLOR_TEAL = "#064E5B"
COLOR_MED_TEAL = "#038192"
COLOR_AMBER = "#B45309"
COLOR_RED = "#B91C1C"
COLOR_BLUE = "#0F4C81"
COLOR_GRAY = "#64748B"


# =============================================================================
# 1. TASMOTA TRANSPORT LAYER (HTTP / SERIAL / SIMULATE)
# =============================================================================
def extract_json_object(text: str) -> Optional[Dict[str, Any]]:
    """Extract the first valid JSON object from a Tasmota response string."""
    # Serial replies often look like: '15:35:01.234 RSL: STATUS8 = {"StatusSNS":{...}}'
    idx = text.find("{")
    while idx != -1:
        depth = 0
        in_str = False
        esc = False
        for i in range(idx, len(text)):
            ch = text[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
            else:
                if ch == '"':
                    in_str = True
                elif ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        candidate = text[idx : i + 1]
                        try:
                            return json.loads(candidate)
                        except json.JSONDecodeError:
                            break
        idx = text.find("{", idx + 1)
    return None


def parse_tasmota_ajax_m1(html: str) -> Dict[str, Any]:
    """Parse Tasmota main-page AJAX response (GET /?m=1) into StatusSNS + InnoLux dicts."""
    sns: Dict[str, Any] = {"Time": datetime.now().strftime("%Y-%m-%dT%H:%M:%S")}
    aht: Dict[str, float] = {}
    m_temp = re.search(r"AHT2X Temperature\{m\}([-+]?\d+(?:\.\d+)?)", html)
    m_hum = re.search(r"AHT2X Humidity\{m\}([-+]?\d+(?:\.\d+)?)", html)
    m_dew = re.search(r"AHT2X Dew point\{m\}([-+]?\d+(?:\.\d+)?)", html)
    if m_temp:
        aht["Temperature"] = float(m_temp.group(1))
    if m_hum:
        aht["Humidity"] = float(m_hum.group(1))
    if m_dew:
        aht["DewPoint"] = float(m_dew.group(1))
    if aht:
        sns["AHT2X"] = aht

    ilx: Dict[str, Any] = {"State": "Unknown", "Fresh": 0}
    m_lux = re.search(r"InnoLux Illuminance\{m\}([-+]?\d+(?:\.\d+)?)", html)
    m_state = re.search(r"\{s\}InnoLux\{m\}([^\{]+)\{e\}", html)
    if m_lux:
        lux_v = float(m_lux.group(1))
        sns["InnoLux"] = {"Illuminance": lux_v}
        ilx["State"] = "Connected"
        ilx["Illuminance"] = lux_v
        ilx["Fresh"] = 1
    elif m_state:
        ilx["State"] = m_state.group(1).strip()

    return {"StatusSNS": sns, "InnoLux": ilx}


def auto_detect_serial_port() -> str:
    """Automatically select the most likely ESP32-S3 / USB-UART serial port."""
    from serial.tools import list_ports

    ports = list(list_ports.comports())
    if not ports:
        raise RuntimeError("No serial ports detected. Check the USB cable and driver, or pass --port manually.")

    # Priority: Espressif native USB (303A), CH34x/CH9102 (1A86), CP210x (10C4), FTDI (0403)
    preferred_vids = {0x303A: 40, 0x1A86: 30, 0x10C4: 30, 0x0403: 20}
    keywords = ("esp32", "jtag/serial", "ch340", "ch341", "ch9102", "cp210", "usb serial", "uart", "ttyacm", "ttyusb")

    def score(info) -> int:
        s = preferred_vids.get(info.vid, 0)
        desc = f"{info.device} {info.description or ''} {info.manufacturer or ''} {info.hwid or ''}".lower()
        for kw in keywords:
            if kw in desc:
                s += 5
        return s

    ranked = sorted(ports, key=score, reverse=True)
    print("Detected serial ports:")
    for info in ranked:
        print(f"  - {info.device}: {info.description or 'Unknown'} (vid={hex(info.vid) if info.vid else 'None'}, score={score(info)})")
    chosen = ranked[0].device
    print(f"Auto-selected serial port: {chosen}")
    return chosen


class TasmotaClient:
    def __init__(self, mode: str, host: str = "", port: str = "", baud: int = 115200,
                 timeout: float = 3.0, user: str = "", password: str = ""):
        self.mode = mode
        self.host = host.strip().rstrip("/")
        self.port = port
        self.baud = baud
        self.timeout = timeout
        self.user = user
        self.password = password
        self.ser = None
        # Simulation state
        self._sim_start = time.time()
        self._sim_enabled = True
        self._sim_state = "Connected"
        self._sim_frames = 0
        self._sim_bad = 0
        self._sim_connects = 1
        self._sim_enable_ts = time.time()
        self._sim_last_lux_ts = time.time()
        self._sim_rng = random.Random(42)

        if self.mode == "serial":
            import serial  # pyserial required only for serial mode
            self.ser = serial.Serial()
            self.ser.port = self.port
            self.ser.baudrate = self.baud
            self.ser.timeout = 0.2
            # Keep DTR/RTS low so opening the port does not reset ESP32-S3
            self.ser.dtr = False
            self.ser.rts = False
            self.ser.open()
            time.sleep(0.3)
            self.ser.reset_input_buffer()

    def fetch_ajax_m1(self) -> Tuple[Optional[Dict[str, Any]], str, float]:
        """Fast fallback using Tasmota's main UI AJAX endpoint GET /?m=1."""
        t0 = time.perf_counter()
        base = self.host if self.host.startswith("http") else f"http://{self.host}"
        url = f"{base}/?m=1"
        headers = {"User-Agent": "curl/8.0.0", "Accept": "*/*", "Connection": "close"}
        last_exc = None
        for attempt in range(1, 4):
            try:
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    raw = resp.read().decode("utf-8", errors="replace").strip()
                ms = (time.perf_counter() - t0) * 1000.0
                return parse_tasmota_ajax_m1(raw), raw, ms
            except Exception as exc:
                last_exc = exc
                time.sleep(0.2 * attempt)
        ms = (time.perf_counter() - t0) * 1000.0
        return None, f"HTTP_ERROR: {last_exc}", ms

    def close(self):
        if self.ser is not None:
            self.ser.close()
            self.ser = None

    def send(self, command: str) -> Tuple[Optional[Dict[str, Any]], str, float]:
        """Return (parsed_json, raw_text, round_trip_ms)."""
        t0 = time.perf_counter()
        if self.mode == "http":
            base = self.host if self.host.startswith("http") else f"http://{self.host}"
            params = {"cmnd": command}
            # Only send auth query params when a password is actually configured
            if self.password:
                params["user"] = self.user or "admin"
                params["password"] = self.password
            url = f"{base}/cm?{urllib.parse.urlencode(params)}"
            headers = {
                "User-Agent": "curl/8.0.0",
                "Accept": "*/*",
                "Connection": "close",
            }
            last_exc = None
            raw = ""
            for attempt in range(1, 5):
                try:
                    req = urllib.request.Request(url, headers=headers)
                    with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                        raw = resp.read().decode("utf-8", errors="replace").strip()
                    ms = (time.perf_counter() - t0) * 1000.0
                    return extract_json_object(raw), raw, ms
                except Exception as exc:
                    last_exc = exc
                    time.sleep(0.25 * attempt)
            ms = (time.perf_counter() - t0) * 1000.0
            return None, f"HTTP_ERROR: {last_exc}", ms

        elif self.mode == "serial":
            assert self.ser is not None
            self.ser.reset_input_buffer()
            self.ser.write((command + "\n").encode("utf-8"))
            self.ser.flush()
            lines = []
            deadline = time.time() + self.timeout
            found_json = None
            while time.time() < deadline:
                b = self.ser.readline()
                if b:
                    s = b.decode("utf-8", errors="replace").rstrip()
                    lines.append(s)
                    parsed = extract_json_object(s)
                    if parsed is not None:
                        found_json = parsed
                        break
            ms = (time.perf_counter() - t0) * 1000.0
            raw = " | ".join(lines)
            return found_json, raw, ms

        else:  # simulate
            now = time.time()
            elapsed = now - self._sim_start
            time.sleep(self._sim_rng.uniform(0.025, 0.085))
            if command.strip().lower() == "status 8":
                temp = 28.1 + 0.35 * math.sin(elapsed / 18.0) + self._sim_rng.uniform(-0.08, 0.08)
                hum = 63.5 - 0.8 * math.sin(elapsed / 18.0) + self._sim_rng.uniform(-0.2, 0.2)
                dew = temp - ((100.0 - hum) / 5.0)
                lux = 315.0 + 45.0 * math.sin(elapsed / 12.0) + self._sim_rng.uniform(-5.0, 5.0)
                sns: Dict[str, Any] = {
                    "Time": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
                    "AHT2X": {"Temperature": round(temp, 1), "Humidity": round(hum, 1), "DewPoint": round(dew, 1)},
                    "TempUnit": "C",
                }
                if self._sim_state == "Connected" and (now - self._sim_last_lux_ts) < 120:
                    sns["InnoLux"] = {"Illuminance": round(max(0.0, lux), 1)}
                obj = {"StatusSNS": sns}
            elif command.strip().lower() == "innolux":
                if not self._sim_enabled:
                    self._sim_state = "Off"
                else:
                    dt_en = now - self._sim_enable_ts
                    if self._sim_state != "Connected":
                        if dt_en < 1.2:
                            self._sim_state = "Scanning"
                        elif dt_en < 2.6:
                            self._sim_state = "Connecting"
                        else:
                            self._sim_state = "Connected"
                            self._sim_connects += 1
                            self._sim_last_lux_ts = now
                    if self._sim_state == "Connected":
                        self._sim_frames += 1
                        if self._sim_rng.random() < 0.015:
                            self._sim_bad += 1
                        self._sim_last_lux_ts = now
                lux = 315.0 + 45.0 * math.sin(elapsed / 12.0) + self._sim_rng.uniform(-5.0, 5.0)
                age = int(max(0, now - self._sim_last_lux_ts))
                obj = {
                    "InnoLux": {
                        "State": self._sim_state,
                        "Name": "inno-013-7985",
                        "Mac": "AA:BB:CC:DD:EE:FF",
                        "Illuminance": round(max(0.0, lux), 1),
                        "Age": age,
                        "Fresh": 1 if (self._sim_state == "Connected" and age < 120) else 0,
                        "Frames": self._sim_frames,
                        "BadFrames": self._sim_bad,
                        "Connects": self._sim_connects,
                    }
                }
            elif command.strip().lower().startswith("innoluxenable 0"):
                self._sim_enabled = False
                self._sim_state = "Off"
                obj = {"InnoLuxEnable": "OFF"}
            elif command.strip().lower().startswith("innoluxenable 1"):
                self._sim_enabled = True
                self._sim_enable_ts = now
                self._sim_state = "Scanning"
                obj = {"InnoLuxEnable": "ON"}
            else:
                obj = {"Command": command, "Result": "OK"}
            ms = (time.perf_counter() - t0) * 1000.0
            return obj, json.dumps(obj), ms


# =============================================================================
# 2. DATA STRUCTURES & STATISTICS HELPERS
# =============================================================================
@dataclass
class SampleRow:
    timestamp: str
    elapsed_s: float
    dht_ok: int
    temp_c: Optional[float]
    humidity_pct: Optional[float]
    dew_point_c: Optional[float]
    sns_latency_ms: float
    ble_ok: int
    ble_state: str
    lux: Optional[float]
    ble_age_s: Optional[int]
    ble_fresh: int
    ble_frames: Optional[int]
    ble_bad_frames: Optional[int]
    ble_connects: Optional[int]
    ble_latency_ms: float


@dataclass
class ReconnectTrial:
    trial: int
    start_ts: str
    off_confirmed: int
    reconnected: int
    reconnect_s: Optional[float]
    fresh_lux_s: Optional[float]
    final_state: str
    final_lux: Optional[float]


def stats(values: List[float]) -> Dict[str, Optional[float]]:
    if not values:
        return {"n": 0, "avg": None, "min": None, "max": None}
    return {
        "n": len(values),
        "avg": sum(values) / len(values),
        "min": min(values),
        "max": max(values),
    }


def fmt(v: Optional[float], digits: int = 2, suffix: str = "") -> str:
    return "—" if v is None else f"{v:.{digits}f}{suffix}"


# =============================================================================
# 3. PLOTTING
# =============================================================================
def generate_plots(out_dir: Path, samples: List[SampleRow], trials: List[ReconnectTrial]):
    ts = [datetime.fromisoformat(s.timestamp) for s in samples]
    elapsed = [s.elapsed_s for s in samples]

    # --- Figure 1: 4-panel Chapter 4 summary ---
    fig, axes = plt.subplots(2, 2, figsize=(11.5, 7.2), dpi=220)
    fig.suptitle("Chapter 4 Automated Hardware Test Results — DHT20 (T01) & InnoLux BLE (T03)",
                 fontsize=12.5, fontweight="bold", color=COLOR_TEAL, y=0.98)

    # Panel A: DHT20 Temperature & Humidity
    ax = axes[0, 0]
    temps = [s.temp_c if s.temp_c is not None else float("nan") for s in samples]
    hums = [s.humidity_pct if s.humidity_pct is not None else float("nan") for s in samples]
    ax.plot(elapsed, temps, color=COLOR_RED, lw=1.8, marker="o", markersize=2.5, label="Temperature (°C)")
    ax.set_xlabel("Elapsed time (s)", fontsize=9)
    ax.set_ylabel("Temperature (°C)", color=COLOR_RED, fontsize=9)
    ax.tick_params(axis="y", labelcolor=COLOR_RED, labelsize=8.5)
    ax.tick_params(axis="x", labelsize=8.5)
    ax.grid(True, alpha=0.28, linestyle="--")
    ax.set_title("A. DHT20 Temperature & Humidity (T01)", fontsize=10, fontweight="bold", color=COLOR_TEAL)
    ax2 = ax.twinx()
    ax2.plot(elapsed, hums, color=COLOR_BLUE, lw=1.6, linestyle="--", marker="s", markersize=2.2, label="Humidity (%)")
    ax2.set_ylabel("Humidity (%)", color=COLOR_BLUE, fontsize=9)
    ax2.tick_params(axis="y", labelcolor=COLOR_BLUE, labelsize=8.5)

    # Panel B: BLE Illuminance & Data Age
    ax = axes[0, 1]
    lux_vals = [s.lux if s.lux is not None else float("nan") for s in samples]
    ages = [s.ble_age_s if s.ble_age_s is not None else float("nan") for s in samples]
    ax.plot(elapsed, lux_vals, color=COLOR_AMBER, lw=1.8, marker="o", markersize=2.5, label="Illuminance (lx)")
    ax.set_xlabel("Elapsed time (s)", fontsize=9)
    ax.set_ylabel("Illuminance (lux)", color=COLOR_AMBER, fontsize=9)
    ax.tick_params(axis="y", labelcolor=COLOR_AMBER, labelsize=8.5)
    ax.tick_params(axis="x", labelsize=8.5)
    ax.grid(True, alpha=0.28, linestyle="--")
    ax.set_title("B. InnoLab BLE Illuminance & Age (T03)", fontsize=10, fontweight="bold", color=COLOR_TEAL)
    ax2 = ax.twinx()
    ax2.plot(elapsed, ages, color=COLOR_GRAY, lw=1.2, linestyle=":", label="Age (s)")
    ax2.set_ylabel("Reading age (s)", color=COLOR_GRAY, fontsize=9)
    valid_ages = [a for a in ages if not math.isnan(a)]
    ax2.set_ylim(0, max(5.0, (max(valid_ages) * 1.3) if valid_ages else 5.0))
    ax2.tick_params(axis="y", labelcolor=COLOR_GRAY, labelsize=8.5)

    # Panel C: Command round-trip latency
    ax = axes[1, 0]
    sns_lat = [s.sns_latency_ms for s in samples]
    ble_lat = [s.ble_latency_ms for s in samples]
    ax.plot(elapsed, sns_lat, color=COLOR_MED_TEAL, lw=1.5, label="Status 8 (DHT20) RTT")
    ax.plot(elapsed, ble_lat, color=COLOR_TEAL, lw=1.3, linestyle="--", label="InnoLux status RTT")
    ax.set_xlabel("Elapsed time (s)", fontsize=9)
    ax.set_ylabel("Round-trip latency (ms)", fontsize=9)
    ax.tick_params(labelsize=8.5)
    ax.grid(True, alpha=0.28, linestyle="--")
    max_lat = max(sns_lat + ble_lat) if (sns_lat or ble_lat) else 100.0
    ax.set_ylim(0, max_lat * 1.28)
    ax.legend(fontsize=8, loc="upper right", ncol=2)
    ax.set_title("C. Board Query Round-Trip Latency", fontsize=10, fontweight="bold", color=COLOR_TEAL)

    # Panel D: Automated BLE Reconnect Recovery
    ax = axes[1, 1]
    if trials:
        x = [f"Trial {t.trial}" for t in trials]
        rec_vals = [t.reconnect_s if t.reconnect_s is not None else 0.0 for t in trials]
        fresh_vals = [t.fresh_lux_s if t.fresh_lux_s is not None else 0.0 for t in trials]
        w = 0.36
        xs = list(range(len(x)))
        b1 = ax.bar([i - w / 2 for i in xs], rec_vals, width=w, color=COLOR_TEAL, label="To Connected (s)")
        b2 = ax.bar([i + w / 2 for i in xs], fresh_vals, width=w, color=COLOR_MED_TEAL, label="To Fresh Lux (s)")
        ax.set_xticks(xs)
        ax.set_xticklabels(x, fontsize=8.5)
        for bars in (b1, b2):
            for bar in bars:
                h = bar.get_height()
                if h > 0:
                    ax.text(bar.get_x() + bar.get_width() / 2, h + 0.08, f"{h:.2f}s",
                            ha="center", va="bottom", fontsize=7.5, color="#1E293B")
        max_bar = max(rec_vals + fresh_vals) if (rec_vals or fresh_vals) else 1.0
        ax.set_ylim(0, max(1.0, max_bar * 1.32))
        ax.legend(fontsize=8, loc="upper right", ncol=2)
    else:
        ax.text(0.5, 0.5, "Reconnect test skipped", ha="center", va="center", color=COLOR_GRAY)
    ax.set_ylabel("Recovery time (s)", fontsize=9)
    ax.tick_params(axis="y", labelsize=8.5)
    ax.grid(True, axis="y", alpha=0.28, linestyle="--")
    ax.set_title("D. BLE Reconnect Recovery (InnoLuxEnable 0 -> 1)", fontsize=10, fontweight="bold", color=COLOR_TEAL)

    plt.tight_layout(rect=[0, 0, 1, 0.945])
    fig.savefig(out_dir / "fig_ch4_sensors.png", dpi=220, bbox_inches="tight", facecolor="white")
    plt.close(fig)

    # --- Figure 2: BLE frame integrity ---
    fig, ax = plt.subplots(figsize=(8.6, 3.8), dpi=220)
    frames = [s.ble_frames if s.ble_frames is not None else 0 for s in samples]
    bad = [s.ble_bad_frames if s.ble_bad_frames is not None else 0 for s in samples]
    connects = [s.ble_connects if s.ble_connects is not None else 0 for s in samples]
    ax.plot(elapsed, frames, color=COLOR_TEAL, lw=2.0, label="Valid BLE Frames (cumulative)")
    ax.plot(elapsed, bad, color=COLOR_RED, lw=1.8, linestyle="--", label="Bad BLE Frames (cumulative)")
    ax.set_xlabel("Elapsed time (s)", fontsize=9.5)
    ax.set_ylabel("Frame count", fontsize=9.5, color=COLOR_TEAL)
    ax.grid(True, alpha=0.28, linestyle="--")
    ax2 = ax.twinx()
    ax2.step(elapsed, connects, where="post", color=COLOR_AMBER, lw=1.5, label="BLE Connects count")
    ax2.set_ylabel("Connect count", fontsize=9.5, color=COLOR_AMBER)
    lines1, labels1 = ax.get_legend_handles_labels()
    lines2, labels2 = ax2.get_legend_handles_labels()
    ax.legend(lines1 + lines2, labels1 + labels2, loc="upper left", fontsize=8.5)
    ax.set_title("InnoLab BLE Frame Integrity & Connection Stability (T03)", fontsize=11, fontweight="bold", color=COLOR_TEAL)
    plt.tight_layout()
    fig.savefig(out_dir / "fig_ch4_ble_health.png", dpi=220, bbox_inches="tight", facecolor="white")
    plt.close(fig)


# =============================================================================
# 4. MAIN RUNNER
# =============================================================================
def run_suite(args: argparse.Namespace) -> int:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = Path(args.out_dir) if args.out_dir else Path(f"test_results_{stamp}")
    out_dir.mkdir(parents=True, exist_ok=True)
    raw_log_path = out_dir / "raw_log.txt"

    def log_line(msg: str):
        line = f"[{datetime.now().strftime('%H:%M:%S.%f')[:-3]}] {msg}"
        print(line)
        with raw_log_path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    mode = "simulate" if args.simulate else args.mode
    if mode == "http" and not args.host:
        print("Error: --host <ESP_IP> is required for --mode http", file=sys.stderr)
        return 2
    if mode == "serial" and (not args.port or args.port.lower() == "auto"):
        try:
            args.port = auto_detect_serial_port()
        except Exception as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 2

    log_line(f"Starting Tasmota Sensor Test Suite | mode={mode} | duration={args.duration}s | interval={args.interval}s | trials={args.reconnect_trials}")
    client = TasmotaClient(
        mode=mode, host=args.host or "", port=args.port or "",
        baud=args.baud, timeout=args.timeout, user=args.user, password=args.password
    )

    samples: List[SampleRow] = []
    trials: List[ReconnectTrial] = []

    try:
        # ------------------------------------------------------------------
        # PHASE 1 & 2: DHT20 (T01) + InnoLux BLE (T03) Stability Logging
        # ------------------------------------------------------------------
        log_line("=== TEST 1 & 2: DHT20 (I2C) + InnoLux BLE Stability Logging ===")
        t_start = time.time()
        next_tick = t_start
        use_ajax_fallback = False
        idx = 0
        while time.time() < t_start + args.duration:
            idx += 1
            now_dt = datetime.now()
            elapsed = time.time() - t_start

            if mode == "http" and use_ajax_fallback:
                parsed, raw_m1, m1_ms = client.fetch_ajax_m1()
                sns_json = parsed
                ble_json = parsed
                sns_raw = raw_m1
                ble_raw = raw_m1
                sns_ms = m1_ms
                ble_ms = m1_ms
                log_line(f"S{idx:03d} /?m=1 ({m1_ms:.1f}ms): {json.dumps(parsed, ensure_ascii=False) if parsed else raw_m1}")
            else:
                sns_json, sns_raw, sns_ms = client.send("Status 8")
                if mode == "http" and sns_json is None and sns_raw.startswith("HTTP_ERROR"):
                    # Auto-fallback to GET /?m=1 if /cm is unresponsive on this firmware
                    parsed, raw_m1, m1_ms = client.fetch_ajax_m1()
                    if parsed is not None:
                        use_ajax_fallback = True
                        log_line("INFO: /cm?cmnd=... closed without reply; switched automatically to Tasmota AJAX GET /?m=1 for Wi-Fi logging.")
                        sns_json = parsed
                        ble_json = parsed
                        sns_raw = raw_m1
                        ble_raw = raw_m1
                        sns_ms = m1_ms
                        ble_ms = m1_ms
                        log_line(f"S{idx:03d} /?m=1 ({m1_ms:.1f}ms): {json.dumps(parsed, ensure_ascii=False)}")
                    else:
                        ble_json, ble_raw, ble_ms = client.send("InnoLux")
                        log_line(f"S{idx:03d} Status 8 ({sns_ms:.1f}ms): {sns_raw}")
                        log_line(f"S{idx:03d} InnoLux  ({ble_ms:.1f}ms): {ble_raw}")
                else:
                    ble_json, ble_raw, ble_ms = client.send("InnoLux")
                    log_line(f"S{idx:03d} Status 8 ({sns_ms:.1f}ms): {sns_raw}")
                    log_line(f"S{idx:03d} InnoLux  ({ble_ms:.1f}ms): {ble_raw}")

            sns = (sns_json or {}).get("StatusSNS", {})
            aht = sns.get("AHT2X") or sns.get("DHT20") or {}
            temp_c = float(aht["Temperature"]) if "Temperature" in aht else None
            hum_pct = float(aht["Humidity"]) if "Humidity" in aht else None
            dew_c = float(aht["DewPoint"]) if "DewPoint" in aht else None
            dht_ok = 1 if (temp_c is not None and hum_pct is not None) else 0

            ilx = (ble_json or {}).get("InnoLux", {})
            ble_state = str(ilx.get("State", "Unknown"))
            lux = float(ilx["Illuminance"]) if "Illuminance" in ilx else None
            ble_age = int(ilx["Age"]) if "Age" in ilx else None
            ble_fresh = int(ilx.get("Fresh", 0)) if "Fresh" in ilx else 0
            ble_frames = int(ilx["Frames"]) if "Frames" in ilx else None
            ble_bad = int(ilx["BadFrames"]) if "BadFrames" in ilx else None
            ble_conn = int(ilx["Connects"]) if "Connects" in ilx else None
            ble_ok = 1 if (ble_state == "Connected" and lux is not None) else 0

            samples.append(SampleRow(
                timestamp=now_dt.isoformat(timespec="milliseconds"),
                elapsed_s=round(elapsed, 2),
                dht_ok=dht_ok, temp_c=temp_c, humidity_pct=hum_pct, dew_point_c=dew_c,
                sns_latency_ms=round(sns_ms, 2),
                ble_ok=ble_ok, ble_state=ble_state, lux=lux, ble_age_s=ble_age,
                ble_fresh=ble_fresh, ble_frames=ble_frames, ble_bad_frames=ble_bad,
                ble_connects=ble_conn, ble_latency_ms=round(ble_ms, 2),
            ))

            next_tick += args.interval
            sleep_s = next_tick - time.time()
            if sleep_s > 0:
                time.sleep(sleep_s)

        # ------------------------------------------------------------------
        # PHASE 3: Automated BLE Reconnect Recovery (InnoLuxEnable 0 -> 1)
        # ------------------------------------------------------------------
        if mode == "http" and use_ajax_fallback and args.reconnect_trials > 0:
            log_line("INFO: Skipping BLE reconnect trials over HTTP because /cm?cmnd=... is unresponsive on this build (use --mode serial for Test 3).")
        elif args.reconnect_trials > 0:
            log_line("=== TEST 3: Automated BLE Reconnect Recovery (InnoLuxEnable 0 -> 1) ===")
            for tnum in range(1, args.reconnect_trials + 1):
                start_ts = datetime.now().isoformat(timespec="milliseconds")
                _, raw_off, _ = client.send("InnoLuxEnable 0")
                log_line(f"Trial {tnum} OFF cmd: {raw_off}")
                off_ok = 0
                for _ in range(10):
                    time.sleep(0.5)
                    j, r, _ = client.send("InnoLux")
                    if str((j or {}).get("InnoLux", {}).get("State", "")) == "Off":
                        off_ok = 1
                        break
                time.sleep(args.off_wait)

                t0 = time.perf_counter()
                _, raw_on, _ = client.send("InnoLuxEnable 1")
                log_line(f"Trial {tnum} ON cmd: {raw_on}")
                rec_s: Optional[float] = None
                fresh_s: Optional[float] = None
                final_state = "Unknown"
                final_lux: Optional[float] = None
                deadline = t0 + args.reconnect_timeout
                while time.perf_counter() < deadline:
                    time.sleep(0.5)
                    j, r, _ = client.send("InnoLux")
                    ilx = (j or {}).get("InnoLux", {})
                    final_state = str(ilx.get("State", "Unknown"))
                    if "Illuminance" in ilx:
                        final_lux = float(ilx["Illuminance"])
                    dt = time.perf_counter() - t0
                    if rec_s is None and final_state == "Connected":
                        rec_s = round(dt, 2)
                        log_line(f"Trial {tnum} CONNECTED in {rec_s:.2f}s")
                    if fresh_s is None and final_state == "Connected" and int(ilx.get("Fresh", 0)) == 1 and int(ilx.get("Age", 999)) <= 5:
                        fresh_s = round(dt, 2)
                        log_line(f"Trial {tnum} FRESH LUX ({final_lux}) in {fresh_s:.2f}s")
                        break

                trials.append(ReconnectTrial(
                    trial=tnum, start_ts=start_ts, off_confirmed=off_ok,
                    reconnected=1 if rec_s is not None else 0,
                    reconnect_s=rec_s, fresh_lux_s=fresh_s,
                    final_state=final_state, final_lux=final_lux,
                ))
    finally:
        client.close()

    # ------------------------------------------------------------------
    # SAVE CSVs
    # ------------------------------------------------------------------
    if samples:
        with (out_dir / "sensor_samples.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(asdict(samples[0]).keys()))
            w.writeheader()
            for s in samples:
                w.writerow(asdict(s))

    with (out_dir / "reconnect_trials.csv").open("w", newline="", encoding="utf-8") as f:
        fields = ["trial", "start_ts", "off_confirmed", "reconnected", "reconnect_s", "fresh_lux_s", "final_state", "final_lux"]
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for t in trials:
            w.writerow(asdict(t))

    # ------------------------------------------------------------------
    # COMPUTE SUMMARY STATS & MARKDOWN TABLE (FOR CHAPTER 4 TABLE 4.1)
    # ------------------------------------------------------------------
    dht_ok_rate = (sum(s.dht_ok for s in samples) / len(samples) * 100.0) if samples else 0.0
    ble_ok_rate = (sum(s.ble_ok for s in samples) / len(samples) * 100.0) if samples else 0.0
    temp_st = stats([s.temp_c for s in samples if s.temp_c is not None])
    hum_st = stats([s.humidity_pct for s in samples if s.humidity_pct is not None])
    lux_st = stats([s.lux for s in samples if s.lux is not None])
    sns_lat_st = stats([s.sns_latency_ms for s in samples])
    ble_lat_st = stats([s.ble_latency_ms for s in samples])
    age_st = stats([float(s.ble_age_s) for s in samples if s.ble_age_s is not None])
    rec_st = stats([t.reconnect_s for t in trials if t.reconnect_s is not None])
    fresh_st = stats([t.fresh_lux_s for t in trials if t.fresh_lux_s is not None])

    frame_vals = [s.ble_frames for s in samples if s.ble_frames is not None]
    bad_vals = [s.ble_bad_frames for s in samples if s.ble_bad_frames is not None]
    conn_vals = [s.ble_connects for s in samples if s.ble_connects is not None]
    delta_frames = (frame_vals[-1] - frame_vals[0]) if len(frame_vals) >= 2 else (frame_vals[0] if frame_vals else 0)
    delta_bad = (bad_vals[-1] - bad_vals[0]) if len(bad_vals) >= 2 else (bad_vals[0] if bad_vals else 0)
    delta_conn = (conn_vals[-1] - conn_vals[0]) if len(conn_vals) >= 2 else 0
    bad_rate = (delta_bad / (delta_frames + delta_bad) * 100.0) if (delta_frames + delta_bad) > 0 else None

    summary = {
        "mode": mode,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "samples_count": len(samples),
        "dht20_success_rate_pct": round(dht_ok_rate, 2),
        "ble_connected_rate_pct": round(ble_ok_rate, 2),
        "temperature_c": temp_st,
        "humidity_pct": hum_st,
        "illuminance_lux": lux_st,
        "ble_delta_valid_frames": delta_frames,
        "ble_delta_bad_frames": delta_bad,
        "ble_bad_frame_rate_pct": round(bad_rate, 2) if bad_rate is not None else None,
        "ble_unexpected_reconnects": delta_conn,
        "ble_age_s": age_st,
        "status8_rtt_ms": sns_lat_st,
        "innolux_rtt_ms": ble_lat_st,
        "reconnect_to_connected_s": rec_st,
        "reconnect_to_fresh_lux_s": fresh_st,
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    md = "\n".join([
        "# Chapter 4 Measurement Summary (T01 DHT20 & T03 InnoLux BLE)",
        "",
        f"- **Mode:** `{mode}` | **Samples:** `{len(samples)}` | **Reconnect trials:** `{len(trials)}`",
        "",
        "| STT | Chỉ số đo | Số lần đo | Trung bình | Min / Max | Mục tiêu |",
        "|---:|---|---:|---:|---:|---:|",
        f"| 1 | Tỉ lệ đọc thành công DHT20 I2C (T01) | {len(samples)} | {dht_ok_rate:.1f}% | — | ≥ 99% |",
        f"| 2 | Nhiệt độ DHT20 (°C) | {temp_st['n']} | {fmt(temp_st['avg'], 2)} | {fmt(temp_st['min'], 1)} / {fmt(temp_st['max'], 1)} | Ổn định môi trường |",
        f"| 3 | Độ ẩm DHT20 (%) | {hum_st['n']} | {fmt(hum_st['avg'], 2)} | {fmt(hum_st['min'], 1)} / {fmt(hum_st['max'], 1)} | Ổn định môi trường |",
        f"| 4 | Tỉ lệ lỗi khung BLE InnoLab (T03) | {delta_frames + delta_bad} khung | {fmt(bad_rate, 2, '%')} | {delta_bad} lỗi / {delta_frames} hợp lệ | < 5% |",
        f"| 5 | Độ rọi BLE InnoLab (lux) | {lux_st['n']} | {fmt(lux_st['avg'], 1)} | {fmt(lux_st['min'], 1)} / {fmt(lux_st['max'], 1)} | Thay đổi theo sáng |",
        f"| 6 | Độ trễ truy vấn `Status 8` RTT (ms) | {sns_lat_st['n']} | {fmt(sns_lat_st['avg'], 1)} | {fmt(sns_lat_st['min'], 1)} / {fmt(sns_lat_st['max'], 1)} | < 1000 ms |",
        f"| 7 | Độ trễ truy vấn `InnoLux` RTT (ms) | {ble_lat_st['n']} | {fmt(ble_lat_st['avg'], 1)} | {fmt(ble_lat_st['min'], 1)} / {fmt(ble_lat_st['max'], 1)} | < 1000 ms |",
        f"| 8 | Thời gian kết nối lại BLE (`InnoLuxEnable 0→1`) (s) | {rec_st['n']} | {fmt(rec_st['avg'], 2)} | {fmt(rec_st['min'], 2)} / {fmt(rec_st['max'], 2)} | < 15 s |",
        f"| 9 | Thời gian có dữ liệu lux mới sau reconnect (s) | {fresh_st['n']} | {fmt(fresh_st['avg'], 2)} | {fmt(fresh_st['min'], 2)} / {fmt(fresh_st['max'], 2)} | < 20 s |",
        f"| 10 | Số lần tự ngắt/kết nối lại BLE ngoài ý muốn | {len(samples)} | {delta_conn} lần | — | 0 lần |",
        "",
    ])
    (out_dir / "summary_table.md").write_text(md, encoding="utf-8")

    # ------------------------------------------------------------------
    # GENERATE PLOTS
    # ------------------------------------------------------------------
    if samples:
        generate_plots(out_dir, samples, trials)

    log_line(f"Done! Results saved to: {out_dir.resolve()}")
    print("\n" + md)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Self-operating test suite for Tasmota DHT20 + InnoLux BLE.")
    ap.add_argument("--mode", choices=["http", "serial"], default="http", help="Transport mode (default: http)")
    ap.add_argument("--host", help="ESP32-S3 Tasmota IP or URL (for --mode http)")
    ap.add_argument("--user", default="admin", help="Tasmota Web UI username if auth is enabled")
    ap.add_argument("--password", default="", help="Tasmota Web UI password if auth is enabled")
    ap.add_argument("--port", help="Serial port, e.g. COM3 or /dev/ttyACM0 (omit or pass 'auto' to auto-detect)")
    ap.add_argument("--baud", type=int, default=115200, help="Serial baud rate (default: 115200)")
    ap.add_argument("--timeout", type=float, default=3.0, help="Per-command timeout in seconds (default: 3.0)")
    ap.add_argument("--duration", type=float, default=60.0, help="Stability test duration in seconds (default: 60)")
    ap.add_argument("--interval", type=float, default=5.0, help="Sampling interval in seconds (default: 5)")
    ap.add_argument("--reconnect-trials", type=int, default=3, help="Number of BLE reconnect trials (default: 3)")
    ap.add_argument("--off-wait", type=float, default=2.0, help="Seconds to wait while BLE is disabled (default: 2)")
    ap.add_argument("--reconnect-timeout", type=float, default=30.0, help="Max wait for BLE reconnect (default: 30)")
    ap.add_argument("--out-dir", help="Output directory (default: ./test_results_<timestamp>)")
    ap.add_argument("--simulate", action="store_true", help="Run dry-run simulation without hardware")
    return run_suite(ap.parse_args())


if __name__ == "__main__":
    sys.exit(main())