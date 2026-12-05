# Monochromator control: Arduino + Python

**Purpose:** Control a 28BYJ-48 grating stepper and log an analog photodiode
reading on the user's Arduino. This is a **first-stage relative-position
prototype**, not a calibrated wavelength spectrometer yet.

## 1. Check the wiring before applying power

Previously tested ULN2003 wiring:

| Arduino | ULN2003 |
| --- | --- |
| D13 | IN1 |
| D12 | IN2 |
| D11 | IN3 |
| D10 | IN4 |

Photodiode signal is connected to `A0`. Keep the motor on the existing
separate, regulated 5 V supply and connect its ground to the Arduino ground.
**Do not feed the motor from an Arduino I/O pin.**

Check the photodiode's module power pins against the actual board markings.
If anything gets abnormally hot, disconnect power and recheck the wiring.
Fix the sensor's wire-movement sensitivity before interpreting a scan.

The 28BYJ-48 motor and mount have **no limit switches** or automatic home
sensor. Keep the grating clear of hard stops and its adapter while testing.
Every command uses *relative steps*, not calibrated degrees or wavelengths.
The motor position number resets to zero when the Arduino restarts, including
when opening a USB serial connection on some Arduino boards.

## 2. Upload the Arduino sketch

Open `arduino/MonochromatorController/MonochromatorController.ino` in the
Arduino IDE. Select your board and USB port, then click Upload.

It replaces the old photodiode-only sketch and listens at **115200 baud**.
After upload, close Arduino Serial Monitor / Serial Plotter before using Python.
Only one application can read a serial port at a time.

The `Stepper` constructor uses the same order as the motor test that worked:
`Stepper motor(2048, 13, 11, 12, 10);` with motor speed 8 RPM.

## 3. Install Python dependencies on the Mac

In Terminal, navigate to the extracted `monochromator_controller` folder and
run:

```bash
python3 -m pip install pyserial matplotlib
```

If your Python requires a virtual environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install pyserial matplotlib
```

Find the port if it has changed:

```bash
python3 -m serial.tools.list_ports
```

The most recently shown port was `/dev/cu.usbmodem101`. Replace it in the
commands below if the Arduino appears at a different port.

## 4. First test: no motor movement

```bash
python3 monochromator.py --port /dev/cu.usbmodem101 status
```

This prints the board's relative motor position and a 20-sample averaged
photodiode reading. The Arduino reports **ADC counts (0-1023)**. Those are
not calibrated volts; the polarity of the photodiode board may be inverted.

Record ten minutes of photodiode data with a scrolling **full-history** plot:

```bash
python3 monochromator.py --port /dev/cu.usbmodem101 monitor --duration 600
```

The default is one reading every 0.5 seconds, each averaged from 20 raw ADC
measurements. Use `--duration 0` to record until Ctrl+C or the plot is closed.
When recording finishes, the live graph stays open until you close it. A PNG
image of the graph is also saved automatically next to the CSV file.

## 5. Second test: very small grating movement

Start with the mechanical parts visible and the optics clear:

```bash
python3 monochromator.py --port /dev/cu.usbmodem101 jog --steps 4
```

Reverse by four steps:

```bash
python3 monochromator.py --port /dev/cu.usbmodem101 jog --steps -4
```

The 2048-step motor constant is an approximate gearbox output mapping, not a
precision angular calibration. The movement direction depends on motor
orientation. Do not drive into a stop.

## 6. First automated scan

```bash
python3 monochromator.py --port /dev/cu.usbmodem101 scan --points 9 --step-size 4
```

This takes a reading at the current position, moves four steps, waits 0.4 s,
averages 20 ADC readings, and repeats for nine points. It travels **32 steps**
from the starting position and **does not automatically return** at the end.
Use a negative step size to go the opposite direction.

The software limits each individual move to 128 steps and total automated
scan travel to **170** steps, the range you already checked (105–275).
This is a *software guardrail*, not a guarantee of mechanical safety.
Keep the grating clear of any hard stop.

## Raw ADC diagnostic (recommended next)

The normal monitor and scan graphs show **averages**, so they can conceal
fast fluctuations. The updated Arduino firmware adds a `RAW` command that
captures up to 200 samples precisely 2 milliseconds apart, **before**
sending the results over USB. A 200-point burst takes about 0.4 seconds.

**Upload the updated `.ino` sketch first.** Close the Arduino IDE's Serial
Monitor before launching Python. The Arduino may reset its relative position
count during uploading, but this does **not** physically rotate the grating.
Avoid jogging based on the old software position until you re-establish your
reference. The raw diagnostic will not move the motor.

For a first test with the warm mercury lamp shining on the detector at the
current optical alignment, with the grating stationary:

```bash
python3 monochromator.py --port /dev/cu.usbmodem101 raw --samples 200
```

Then block the light immediately before the photodiode with an **opaque**
card (without touching the photodiode, wiring, or hot/UV-emitting lamp), and
run exactly the same command again:

```bash
python3 monochromator.py --port /dev/cu.usbmodem101 raw --samples 200
```

Each test writes a `raw_adc_*.csv` and `raw_adc_*.png` to `data/`, and prints
mean, population standard deviation, minimum and maximum ADC readings.
The CSV columns are `motor_steps`, `sample_index`, `elapsed_ms`, `adc_raw`.
Compare the raw waveforms, NOT just the average. A repeating 120 Hz waveform
would suggest AC-linked flicker or interference, while jumps between a few
values may point to electrical/wiring problems. A raw waveform alone cannot
fully distinguish optical flicker from electrical coupling, but the blocked
versus unblocked comparison helps. Avoid interpreting ADC sign as definitely
inverted until this test explains the conflicting light-blocking results.

## Outputs

Each run creates a timestamped CSV under `data/`, containing:

- `timestamp_local`: computer's local timestamp
- `elapsed_s`: elapsed seconds since the run started
- `motor_steps`: relative motor position recorded by Arduino
- `adc_mean`: mean signal in raw ADC counts
- `adc_sd`: standard deviation of raw ADC samples during each reading

Completed monitor recordings and scans also save PNG plots next to their CSV
files when plotting is enabled (the `--no-plot` option disables graphing).
The monitor plot expands to include the whole recording rather than displaying
only a short rolling window. CSV rows are flushed as they are collected.

Later stages can add wavelength calibration, dark/baseline subtraction,
forward and reverse scans to characterize backlash, and an explicit homing
switch. Do not label the x-axis as wavelength until it is calibrated.

## Troubleshooting

- **No serial port:** Check the USB cable and run the list-ports command.
- **No response:** Upload this exact Arduino sketch and ensure serial is
  `115200` in both places, not the `1200` value shown in the earlier screenshot.
- **Port busy:** Close Arduino Serial Monitor/Plotter and Serial Studio.
- **Unexpected readings during stepping:** Secure power/signal/ground
  connections, separate motor wires from the analog sensor wiring, and try
  independent, stable motor power with common ground.
- **Motor heats up:** The ULN2003 may hold coils energized during scanning.
  Python sends `RELEASE` when a command finishes. Disconnect if temperature
  seems abnormal.
- **Motor moves wrong way:** Reverse the sign of `--steps` or `--step-size`.

## Safety and testing status

The Python code was syntax-checked and its raw serial parser tested with a
simulated Arduino. The updated firmware has **not been verified on your actual
Arduino or motor**. First verify the `status` command, then one
small jog, then a short scan. Keep your hand near the power connection until
the motion is understood.
