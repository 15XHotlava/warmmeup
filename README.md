# Warm you up-inator 3000

Warms your room a little by putting load on your CPU, GPU or both, while watching their temperatures.

![App while heating](screenshot.png)

## Disclaimer

This program deliberately puts heavy load on your computer to make heat. That can cause overheating, crashes, data loss, hardware damage, extra wear and higher electricity bills, and its safety cut-offs may fail.

**It is provided as is, with no warranty. By using it, you accept full responsibility and liability for any issues that result, including damage, loss, injury and costs.** The app asks you to press **I Understand** each time it starts.

## Read before using

- **Don't leave it running unattended** or while you sleep.
- **Keep the PC well ventilated.** Clear the vents, remove dust, and never run it on a bed, blanket or carpet.
- **Avoid using it on a laptop.** Long periods of heat wear out the battery. Never run it if the battery or case is swollen.
- **Stop if the PC crashes, restarts, smells hot or makes unusual noises.** This can point to a cooling or power supply problem.
- **Take extra care with old or overclocked PCs.** Sustained load can expose weak parts.
- **The safety cut-offs are software and can fail.** They depend on accurate sensor readings. Only the GPU's core temperature is watched, not its hot spot or memory, and the app does not control your fans.
- **It is not a substitute for home heating.** Don't rely on it to keep a room safely warm or to stop pipes freezing.
- **It costs electricity.** A PC gives off about as much heat as the power it draws, usually far less than a 1,500 W space heater. To estimate cost: watts ÷ 1000 × hours × your price per kWh.
- **Only run it on a PC you own or have permission to use.**

## Prerequisites

- **Windows 10 or 11.** Linux has limited support (see below). macOS is not supported.
- **Python 3.9 to 3.14** from [python.org](https://www.python.org/downloads/). Don't use 3.15 yet: a package needed for GPU heating has no ready-made Windows build for it.
- **Two Python packages:**

  ```
  python -m pip install psutil moderngl
  ```

- **[LibreHardwareMonitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor/releases)**, latest release, for CPU temperatures and AMD or Intel GPU temperatures. NVIDIA temperatures are also read directly from the graphics driver.
- **For GPU heating:** a GPU that supports OpenGL 4.3 or newer, up-to-date drivers and a readable temperature sensor.

## LibreHardwareMonitor (Windows)

You don't need to set it up by hand. After you accept the disclaimer, if the app can't reach it:

- **Installed:** the app asks to start it as administrator, with its web server on for this PC only (127.0.0.1, port 8085, no password).
- **Not installed:** the app offers to install it and its PawnIO driver with `winget`, or opens the download page.

Windows will ask for permission. It stays open after you close the heater, so exit it from the system tray when you're done. If it's already open without its web server, exit it and restart the app.

> **Security:** its web server can also change fan settings. Keep it on 127.0.0.1 and never forward port 8085 on your router.

## Run it

```
python warm_you_up_inator_3000.py
```

Choose a level, **CPU only**, **GPU only** or **Both**, and a timer, then press **Start heating**. Try **Low** first and watch the temperatures for a few minutes.

## Built-in cut-offs

| | CPU | GPU |
|---|---|---|
| Won't start heating it if already at | 75 °C | 70 °C |
| Load eases off at | 80 °C | 75 °C |
| All heating stops at | 88 °C | 85 °C |

Heating also stops when the timer ends, a laptop is on battery, the window is closed or stops responding, or a sensor in use is lost.

Without a CPU sensor, CPU heating is limited to Low for 30 minutes. Without a GPU sensor, the GPU is not used.

## Troubleshooting

| Problem | What to try |
|---|---|
| "can't reach LibreHardwareMonitor" | Check that it's open and its web server is running on port 8085. |
| "no CPU reading" | Run LibreHardwareMonitor as administrator and install PawnIO. |
| "GPU off" | Read the reason shown. Update your graphics driver, check for a GPU temperature, or let the card cool. |
| The wrong GPU is used | In Windows **Settings > System > Display > Graphics**, set `python.exe` to **High performance**. |
| `pip` or the app uses the wrong Python | Use `py -3.14` in place of `python` in both commands. |
| Heating stops after a while | Check the message shown, and whether the PC went to sleep. |

## Linux

LibreHardwareMonitor isn't needed. CPU temperatures come from the kernel, AMD GPU temperatures from the `amdgpu` driver and NVIDIA ones from `nvidia-smi`. Intel GPU temperatures aren't read. You may need your distribution's Tkinter package (often `python3-tk`) and a virtual environment for `pip`.
