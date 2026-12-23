"""Warm you up-inator 3000: warms a room by loading the CPU and, optionally, the GPU.

Setup:  pip install psutil moderngl
Run:    python warm_you_up_inator_3000.py
Windows temperatures: run LibreHardwareMonitor as administrator, then turn on
Options > Remote Web Server > Run (port 8085).
"""
import ctypes
import hashlib
import http.client
import json
import multiprocessing as mp
import os
import queue
import shutil
import socket
import subprocess
import threading
import time
import tkinter as tk
import urllib.error
import urllib.request
import webbrowser
import xml.etree.ElementTree as ET
from collections import deque
from pathlib import Path
from tkinter import messagebox

import psutil

LEVELS = {"Low": 0.25, "Medium": 0.50, "High": 0.75, "Max": 1.00}
LIMITS = {"CPU": (75, 80, 88), "GPU": (70, 75, 85)}  # resume, ease off, stop (°C)
HEARTBEAT_TIMEOUT = 5  # seconds; load stops if the window stops responding
lhm_address = None  # last address that answered
NAME = "Warm you up-inator 3000"
PANEL, TEXT, EMBER = "#1c1b29", "#f8ecdc", "#c8461f"
COLORS = {"CPU": "#ffb454", "GPU": "#6fd0dc"}
SHADER = """
#version 430
layout(local_size_x = 64) in;
layout(std430, binding = 0) buffer Data { vec4 data[]; };
uniform int iterations;
void main() {
    uint i = gl_GlobalInvocationID.x;
    vec4 v = data[i] + vec4(0.5);
    for (int k = 0; k < iterations; k++)
        v = fma(v, vec4(0.999999), vec4(0.000001));
    data[i] = v * 0.5;
}
"""


def low_priority():
    try:
        psutil.Process().nice(getattr(psutil, "BELOW_NORMAL_PRIORITY_CLASS", 10))
    except psutil.Error:
        pass


def alive(heartbeat):
    return time.monotonic() - heartbeat.value < HEARTBEAT_TIMEOUT


def cpu_worker(duty, heartbeat):
    low_priority()
    data = bytes(65536)
    while alive(heartbeat):
        busy = 0.1 * duty.value
        end = time.monotonic() + busy
        while time.monotonic() < end:
            hashlib.sha256(data).digest()
        time.sleep(0.1 - busy)


def gpu_worker(duty, heartbeat, report):
    # Normal priority, so the CPU load can't starve the GPU of work.
    try:
        import moderngl
        context = moderngl.create_standalone_context(require=430)
        shader = context.compute_shader(SHADER)
        buffer = context.buffer(reserve=65536 * 16)
        buffer.bind_to_storage_buffer(0)
    except Exception as error:
        report.put((False, str(error)))
        return
    report.put((True, f"{context.info['GL_VENDOR']}|{context.info['GL_RENDERER']}"))
    iterations = 500
    while alive(heartbeat):
        share = duty.value
        if share < 0.02:
            time.sleep(0.1)
            continue
        shader["iterations"].value = iterations
        start = time.perf_counter()
        shader.run(group_x=1024)
        context.finish()
        spent = time.perf_counter() - start
        # Keep each burst short so the display driver never times out.
        if spent < 0.005:
            iterations = min(iterations * 2, 2_000_000)
        elif spent > 0.02:
            iterations = max(iterations // 2, 100)
        time.sleep(min(spent * (1 / share - 1), 0.5))


def vendor_of(text):
    text = text.lower()
    for vendor, marks in (("nvidia", ("nvidia",)), ("intel", ("intel",)),
                          ("amd", ("amd", "radeon", "ati tech", "atigpu"))):
        if any(mark in text for mark in marks):
            return vendor
    return None


def walk(node):
    yield node
    for child in node.get("Children", []):
        yield from walk(child)


def nvidia_temp():
    """Hottest NVIDIA GPU from the driver's own tool, or None."""
    try:
        output = subprocess.run(
            ["nvidia-smi", "--query-gpu=temperature.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=2, check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        return max(float(x) for x in output.split())
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def fetch_lhm():
    """Return (sensor tree or None, what went wrong)."""
    global lhm_address
    if lhm_address:
        addresses = [lhm_address]
    else:  # the server may be bound to the PC's network address only
        try:
            own = socket.gethostbyname_ex(socket.gethostname())[2]
        except OSError:
            own = []
        addresses = ["127.0.0.1", "localhost", *own]
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for address in addresses:
        try:
            with opener.open(f"http://{address}:8085/data.json", timeout=2 if lhm_address else 0.5) as reply:
                tree = json.load(reply)
            lhm_address = address
            return tree, ""
        except urllib.error.HTTPError as error:
            if error.code == 401:
                return None, "turn off the web server password in LibreHardwareMonitor."
        except (OSError, ValueError, http.client.HTTPException):
            pass
    lhm_address = None
    return None, ("can't reach LibreHardwareMonitor. Open it and tick "
                  "Options > Remote Web Server > Run (port 8085).")


def read_temps():
    """Return (CPU °C or None, {GPU vendor: °C}, problem description)."""
    cpu, gpus, problem = [], {}, ""
    if hasattr(psutil, "sensors_temperatures"):  # Linux
        found = psutil.sensors_temperatures()
        cpu = [s.current
               for name in ("coretemp", "k10temp", "zenpower", "cpu_thermal")
               for s in found.get(name, [])]
        for s in found.get("amdgpu", []):
            if s.label in ("edge", ""):
                gpus["amd"] = max(s.current, gpus.get("amd", 0))
    else:  # Windows, through LibreHardwareMonitor
        tree, problem = fetch_lhm()
        for node in walk(tree or {}):
            sensor, name = node.get("SensorId", ""), node.get("Text", "")
            if "/temperature/" not in sensor:
                continue
            try:
                number, unit = node["Value"].split()[:2]
                value = float(number.replace(",", "."))
            except (KeyError, ValueError):
                continue
            if "F" in unit:
                value = (value - 32) * 5 / 9
            if not 0 < value < 130:
                continue
            if "cpu" in sensor and "Distance" not in name:
                cpu.append(value)
            elif "gpu" in sensor and name == "GPU Core":
                vendor = vendor_of(sensor)
                gpus[vendor] = max(value, gpus.get(vendor, 0))
    nvidia = nvidia_temp()
    if nvidia is not None:
        gpus["nvidia"] = max(nvidia, gpus.get("nvidia", 0))
    cpu = [v for v in cpu if 0 < v < 130]
    if not cpu and not problem:
        problem = ("no CPU reading. Run LibreHardwareMonitor as administrator "
                   "and let it install the PawnIO driver.")
    return (max(cpu) if cpu else None), gpus, problem


def on_battery():
    battery = psutil.sensors_battery()
    return battery is not None and battery.power_plugged is False


def blend(a, b, t):
    pairs = zip(bytes.fromhex(a[1:]), bytes.fromhex(b[1:]))
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in pairs)


class CanvasText:
    """Text drawn straight on the gradient, updated like a Label."""

    def __init__(self, canvas, x, y, font, fill, text):
        self.canvas = canvas
        self.item = canvas.create_text(x, y, font=font, fill=fill, text=text,
                                       width=440, justify="center")

    def config(self, text):
        self.canvas.itemconfigure(self.item, text=text)


class Heater:
    def __init__(self, root):
        self.root = root
        self.beat = mp.Value("d", 0.0, lock=False)
        self.duty = {part: mp.Value("d", 0.0, lock=False) for part in LIMITS}
        self.workers, self.report, self.vendor = [], None, None
        self.history = {part: deque(maxlen=120) for part in LIMITS}
        self.reading = (0.0, None, {})
        self.problem = "waiting for the first reading..."
        self.seen = {}  # last good reading of each sensor
        threading.Thread(target=self.poll, daemon=True).start()
        self.build()
        self.tick()

    def build(self):
        root = self.root
        root.title(NAME)
        root.resizable(False, False)
        back = self.back = tk.Canvas(root, width=480, height=630, highlightthickness=0)
        back.pack()
        self.stripes = [back.create_line(0, y, 480, y, width=3)
                        for y in range(0, 633, 3)]
        self.heat = 0.0
        self.paint(None)

        def text(x, y, size, fill=TEXT, weight="normal", words=""):
            font = ("Segoe UI", size, weight)
            return CanvasText(back, x, y, font, fill, words)

        def choices(y, names, variable):
            frame = tk.Frame(back, bg=PANEL)
            buttons = []
            for name in names:
                button = tk.Radiobutton(
                    frame, text=name, value=name, variable=variable,
                    indicatoron=False, width=10, pady=6, bd=0, highlightthickness=0,
                    font=("Segoe UI", 10), bg=PANEL, fg=TEXT, selectcolor=EMBER,
                    activebackground=EMBER, activeforeground="white",
                    disabledforeground="#a9a2b4")
                button.pack(side="left", padx=1)
                buttons.append(button)
            back.create_window(240, y, window=frame)
            return buttons

        text(240, 28, 18, weight="bold", words=NAME)
        self.big, self.small = {}, {}
        for x, part in zip((135, 345), LIMITS):
            self.big[part] = text(x, 82, 34, COLORS[part], "bold")
            self.small[part] = text(x, 121, 10)
        self.canvas = tk.Canvas(back, width=420, height=160, bg=PANEL,
                                highlightthickness=0)
        back.create_window(240, 220, window=self.canvas)
        self.sensor_label = text(240, 325, 9)

        self.level = tk.StringVar(value="Low")
        self.mode = tk.StringVar(value="CPU only")
        choices(362, LEVELS, self.level)
        self.mode_buttons = choices(402, ("CPU only", "GPU only", "Both"), self.mode)
        self.heating = text(240, 445, 22, "#ffe08a", "bold")

        timer = tk.Frame(back, bg=PANEL, padx=10, pady=2)
        tk.Label(timer, text="Turn off after (minutes)", bg=PANEL,
                 fg=TEXT).pack(side="left")
        self.minutes = tk.IntVar(value=30)
        menu = tk.OptionMenu(timer, self.minutes, 30, 60, 120)
        menu.config(bg=PANEL, fg=TEXT, bd=0, highlightthickness=0,
                    activebackground=EMBER, activeforeground="white")
        menu.pack(side="left", padx=6)
        back.create_window(240, 485, window=timer)
        self.button = tk.Button(back, text="Start heating", command=self.toggle,
                                bg=TEXT, fg=PANEL, bd=0, width=28, pady=8,
                                font=("Segoe UI", 12, "bold"))
        back.create_window(240, 533, window=self.button)
        self.status = text(240, 592, 10, words="Ready")
        root.protocol("WM_DELETE_WINDOW", self.close)

    def paint(self, average):
        """Shade from blue (35 °C and below) to red-orange (75 °C and above)."""
        target = 0.0 if average is None else min(max((average - 35) / 40, 0.0), 1.0)
        self.heat += (target - self.heat) * 0.3  # fade rather than jump
        top = blend("#0a1a3f", "#3d0b08", self.heat)
        bottom = blend("#1d62b8", "#c4461a", self.heat)
        for i, line in enumerate(self.stripes):
            shade = blend(top, bottom, i / (len(self.stripes) - 1))
            self.back.itemconfigure(line, fill=shade)

    def poll(self):
        while True:
            try:
                cpu, gpus, self.problem = read_temps()
            except Exception as error:  # keep polling and show what failed
                cpu, gpus, self.problem = None, {}, f"error: {error!r}"
            now = time.monotonic()
            for key, value in {"CPU": cpu, **gpus}.items():
                if value is not None:
                    self.seen[key] = (now, value)
            recent = {k: v for k, (t, v) in self.seen.items() if now - t < 5}
            self.reading = (now, recent.pop("CPU", None), recent)
            time.sleep(1)

    def temps(self):
        stamp, cpu, gpus = self.reading
        return (cpu, gpus) if time.monotonic() - stamp < 5 else (None, {})

    def toggle(self):
        if self.workers:
            self.stop()
        else:
            self.start()

    def start(self):
        if on_battery():
            return self.stop("Plug in the charger first.")
        cpu, _ = self.temps()
        self.use_cpu = self.mode.get() != "GPU only"
        self.use_gpu = self.mode.get() != "CPU only"
        if self.use_cpu and cpu is not None and cpu >= LIMITS["CPU"][0]:
            return self.stop("The CPU is already warm. Try again when it cools.")
        self.has_cpu_sensor = cpu is not None
        limited = self.use_cpu and not self.has_cpu_sensor
        minutes = 30 if limited else self.minutes.get()
        self.ends = time.monotonic() + minutes * 60
        self.throttle = dict.fromkeys(LIMITS, 1.0)
        self.misses = dict.fromkeys(LIMITS, 0)
        self.vendor, self.report = None, None
        self.cpu_note = "No CPU sensor: CPU stays on Low. " if limited else ""
        self.gpu_note = ""
        for duty in self.duty.values():
            duty.value = 0.0
        self.beat.value = time.monotonic()
        self.workers = [mp.Process(target=cpu_worker, daemon=True,
                                   args=(self.duty["CPU"], self.beat))
                        for _ in range((psutil.cpu_count() or 1) if self.use_cpu else 0)]
        if self.use_gpu:
            self.report = mp.Queue()
            self.gpu_process = mp.Process(
                target=gpu_worker, daemon=True,
                args=(self.duty["GPU"], self.beat, self.report))
            self.workers.append(self.gpu_process)
            self.gpu_note = "Checking the GPU..."
        for process in self.workers:
            process.start()
        self.beat.value = time.monotonic()
        self.button.config(text="Stop heating")
        for choice in self.mode_buttons:
            choice.config(state="disabled")

    def check_gpu(self, gpus):
        try:
            ok, info = self.report.get_nowait()
        except queue.Empty:
            return
        self.report = None
        vendor = vendor_of(info) if ok else None
        name = info.split("|")[-1]
        if vendor and vendor in gpus and gpus[vendor] < LIMITS["GPU"][0]:
            self.vendor = vendor
            self.gpu_note = f"GPU in use: {name}"
            return
        self.gpu_process.terminate()
        self.gpu_process.join(timeout=1)
        self.workers.remove(self.gpu_process)
        if not ok:
            self.gpu_note = f"GPU off: {info[:100]}"
        elif vendor not in gpus:
            self.gpu_note = f"GPU off: no temperature reading for {name}"
        else:
            self.gpu_note = "GPU off: it is already warm."
        if not self.workers:  # GPU only, and the GPU can't be used
            self.stop(self.gpu_note)

    def stop(self, message="Stopped"):
        for duty in self.duty.values():
            duty.value = 0.0
        for process in self.workers:
            process.terminate()
        for process in self.workers:
            process.join(timeout=1)
        self.workers, self.report, self.vendor = [], None, None
        self.button.config(text="Start heating")
        for choice in self.mode_buttons:
            choice.config(state="normal")
        self.heating.config(text="")
        self.status.config(text=message)

    def tick(self):
        cpu, gpus = self.temps()
        gpu = gpus.get(self.vendor) if self.vendor else max(gpus.values(), default=None)
        for part, temp in (("CPU", cpu), ("GPU", gpu)):
            self.history[part].append(temp)
            self.big[part].config(text="--" if temp is None else f"{temp:.0f} °C")
            self.small[part].config(text=f"{part}, no sensor" if temp is None
                                    else f"{part}, {temp * 9 / 5 + 32:.0f} °F")
        found = [t for t in (cpu, gpu) if t is not None]
        self.paint(sum(found) / len(found) if found else None)
        self.draw()
        self.sensor_label.config(text=f"Sensors: {self.problem or 'connected'}")
        if self.workers:
            self.regulate(cpu, gpus)
        self.root.after(1000, self.tick)

    def draw(self):
        canvas = self.canvas
        canvas.delete("all")

        def y(temp):
            return 150 - (min(max(temp, 20), 100) - 20) * 140 / 80

        for mark in (40, 60, 80):
            canvas.create_line(32, y(mark), 420, y(mark), fill="#6a5870", dash=(2, 4))
            canvas.create_text(16, y(mark), text=f"{mark}°", fill=TEXT)
        for part, values in self.history.items():
            points = [(32 + i * 384 / 119, y(v))
                      for i, v in enumerate(values) if v is not None]
            if len(points) > 1:
                canvas.create_line(points, fill=COLORS[part], width=2)

    def regulate(self, cpu, gpus):
        now = time.monotonic()
        self.beat.value = now
        if self.report:
            self.check_gpu(gpus)
        if not self.workers:
            return
        if on_battery():
            return self.stop("Stopped: running on battery.")
        if now >= self.ends:
            return self.stop("Timer finished.")
        if not all(p.is_alive() for p in self.workers):
            return self.stop("Load was interrupted. Press Start heating again.")

        temps = {"CPU": cpu} if self.use_cpu else {}
        if self.vendor:
            temps["GPU"] = gpus.get(self.vendor)
        loads = []
        for part, temp in temps.items():
            _, ease, stop_at = LIMITS[part]
            required = part == "GPU" or self.has_cpu_sensor
            self.misses[part] = self.misses[part] + 1 if temp is None else 0
            if required and self.misses[part] >= 3:
                return self.stop(f"Safety stop: {part} temperature sensor lost.")
            if temp is not None:
                if temp >= stop_at:
                    return self.stop(f"Safety stop: {part} reached {temp:.0f} °C. "
                                     "Check fans and dust.")
                # Small steps, because temperature lags behind load.
                if temp >= ease:
                    self.throttle[part] = max(
                        0.1, self.throttle[part] - 0.01 * (1 + temp - ease))
                elif temp < ease - 2:
                    self.throttle[part] = min(1.0, self.throttle[part] + 0.02)
            level = self.level.get() if required else "Low"
            self.duty[part].value = LEVELS[level] * self.throttle[part]
            loads.append(f"{part} {self.duty[part].value:.0%}")
        hot = any(duty.value >= 0.02 for duty in self.duty.values())
        self.heating.config(text="Heating!" if hot else "")
        self.status.config(text=f"{', '.join(loads) or 'Waiting for the GPU'}. {(self.ends - now) / 60:.0f} min left."
                                f"\n{self.cpu_note}{self.gpu_note}")

    def close(self):
        self.stop()
        self.root.destroy()


WINGET_ID = "LibreHardwareMonitor.LibreHardwareMonitor"
RELEASES = "https://github.com/LibreHardwareMonitor/LibreHardwareMonitor/releases"


def find_lhm():
    name = "LibreHardwareMonitor.exe"
    if shutil.which(name):
        return Path(shutil.which(name))
    any_folder = "LibreHardwareMonitor*/"
    winget = "WinGet/Packages/" + any_folder
    program_files = Path(os.environ.get("ProgramFiles", ""))
    spots = [(Path(__file__).resolve().parent, ("", any_folder)),
             (Path.home() / "Downloads", (any_folder,)),
             (Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft", (winget, winget + "*/")),
             (program_files, (any_folder, winget, winget + "*/"))]
    for folder, patterns in spots:
        for pattern in patterns:
            for exe in folder.glob(pattern + name):
                return exe
    return None


def enable_web_server(exe):
    """Turn on LibreHardwareMonitor's web server, for this PC only."""
    path = exe.with_suffix(".config")
    tree = ET.parse(path) if path.exists() else ET.ElementTree(ET.Element("configuration"))
    settings = tree.getroot().find("appSettings")
    if settings is None:
        settings = ET.SubElement(tree.getroot(), "appSettings")
    for key, value in (("runWebServerMenuItem", "true"), ("listenerIp", "127.0.0.1"),
                       ("listenerPort", "8085"), ("authenticationEnabled", "false")):
        node = settings.find(f"add[@key='{key}']")
        if node is None:
            node = ET.SubElement(settings, "add", key=key)
        node.set("value", value)
    tree.write(path, encoding="utf-8", xml_declaration=True)


def setup_sensors(window):
    """If LibreHardwareMonitor isn't answering, offer to install or start it."""
    if os.name != "nt" or fetch_lhm()[0]:
        return
    if any((p.info["name"] or "").lower() == "librehardwaremonitor.exe"
           for p in psutil.process_iter(["name"])):
        messagebox.showinfo(NAME, "LibreHardwareMonitor is open, but its web server "
                            "isn't answering. Exit it from the system tray, then "
                            "restart this app.")
        return
    exe = find_lhm()
    if exe is None:
        if messagebox.askyesno(NAME, "CPU temperatures need LibreHardwareMonitor and "
                               "its PawnIO driver. Install them now with winget?"):
            install_lhm(window)
        return
    if not messagebox.askyesno(NAME, "Start LibreHardwareMonitor as administrator and "
                               f"turn on its web server for this PC only?\n\n{exe}"):
        return
    try:
        enable_web_server(exe)
    except (OSError, ET.ParseError):
        messagebox.showwarning(NAME, "Couldn't change its settings. Turn on Options > "
                               "Remote Web Server > Run yourself.")
    if ctypes.windll.shell32.ShellExecuteW(
            None, "runas", str(exe), None, str(exe.parent), 1) <= 32:
        messagebox.showwarning(NAME, "LibreHardwareMonitor wasn't started.")


def install_lhm(window):
    try:
        installer = subprocess.Popen(["winget", "install", "--id", WINGET_ID, "-e"],
                                     creationflags=subprocess.CREATE_NEW_CONSOLE)
    except OSError:  # no winget on this PC
        webbrowser.open(RELEASES)
        return

    def wait():
        if installer.poll() is None:
            window.after(1000, wait)
        elif find_lhm():
            setup_sensors(window)
        else:
            webbrowser.open(RELEASES)

    wait()


DISCLAIMER = (
    "This program deliberately puts heavy load on your computer to make heat. "
    "That can cause overheating, crashes, data loss, hardware damage, extra wear "
    "and higher electricity bills. Its safety cut-offs may fail.\n\n"
    "It is provided as is, with no warranty. By using it, you accept full "
    "responsibility and liability for any issues that result, including damage, "
    "loss, injury and costs.\n\n"
    "Never leave it running unattended.")


def show_disclaimer(window, accept):
    """Build the app only after the user presses I Understand."""
    window.title(NAME)
    window.resizable(False, False)
    box = tk.Frame(window, bg=PANEL, padx=28, pady=22)
    box.pack()
    tk.Label(box, text="Warning: read before using", bg=PANEL, fg="#ffb454",
             font=("Segoe UI", 16, "bold")).pack()
    tk.Label(box, text=DISCLAIMER, bg=PANEL, fg=TEXT, wraplength=420,
             justify="left", font=("Segoe UI", 11)).pack(pady=16)

    def agree():
        box.destroy()
        accept(window)
        window.after(500, setup_sensors, window)

    tk.Button(box, text="I Understand", command=agree, bg=EMBER, fg="white",
              bd=0, width=24, pady=8, font=("Segoe UI", 12, "bold")).pack()
    tk.Button(box, text="Quit", command=window.destroy, bg=PANEL, fg=TEXT,
              bd=0).pack(pady=(8, 0))


if __name__ == "__main__":
    mp.freeze_support()
    mp.set_start_method("spawn")
    window = tk.Tk()
    show_disclaimer(window, Heater)
    window.mainloop()
