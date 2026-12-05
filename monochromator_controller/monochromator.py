#!/usr/bin/env python3
"""Record photodiode data and control a 28BYJ-48 grating motor over USB.

Examples (after uploading MonochromatorController.ino):
  python3 monochromator.py --port /dev/cu.usbmodem101 status
  python3 monochromator.py --port /dev/cu.usbmodem101 monitor --duration 600
  python3 monochromator.py --port /dev/cu.usbmodem101 jog --steps 4
  python3 monochromator.py --port /dev/cu.usbmodem101 scan --points 9 --step-size 4
  python3 monochromator.py --port /dev/cu.usbmodem101 raw --samples 200
"""

import argparse
import csv
import statistics
from datetime import datetime
from pathlib import Path
import sys
import time

import serial


BAUD = 115200
MAX_SINGLE_MOVE = 128
MAX_TEST_SCAN_TRAVEL = 200  # Range physically verified: 105 through 275 steps
DATA_DIR = Path(__file__).resolve().parent / "data"


class Controller:
    def __init__(self, port):
        self.connection = serial.Serial(port, BAUD, timeout=0.25, write_timeout=2)
        # USB serial commonly resets Uno/Nano boards; let the sketch restart.
        time.sleep(2)
        self.connection.reset_input_buffer()
        if self.command("PING", "PONG") != "PONG":
            raise RuntimeError("Unexpected Arduino reply; check the sketch and baud rate")

    def command(self, message, expected_prefix, timeout=8):
        self.connection.write((message + "\n").encode("ascii"))
        self.connection.flush()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            line = self.connection.readline().decode("ascii", errors="replace").strip()
            if not line or line == "READY":
                continue
            if line.startswith("ERR,"):
                raise RuntimeError(f"Arduino rejected {message!r}: {line}")
            if line == expected_prefix or line.startswith(expected_prefix + ","):
                return line
        raise TimeoutError(f"No {expected_prefix} response to {message!r}. Check USB and power.")

    def position(self):
        return int(self.command("POS", "POS").split(",")[1])

    def move(self, steps):
        if abs(steps) > MAX_SINGLE_MOVE:
            raise ValueError(f"Move limited to +/-{MAX_SINGLE_MOVE} steps for initial testing")
        return int(self.command(f"MOVE {steps}", "POS").split(",")[1])

    def read(self, samples):
        if not 1 <= samples <= 100:
            raise ValueError("samples must be between 1 and 100")
        values = self.command(f"READ {samples}", "DATA").split(",")
        if len(values) != 4:
            raise RuntimeError(f"Unexpected data response: {values}")
        return int(values[1]), float(values[2]), float(values[3])

    def raw(self, samples=200):
        """Capture evenly spaced ADC readings; serializes only after acquisition."""
        if not 1 <= samples <= 200:
            raise ValueError("raw samples must be between 1 and 200")
        self.connection.write(f"RAW {samples}\n".encode("ascii"))
        self.connection.flush()
        deadline = time.monotonic() + 12.0

        def next_line():
            while time.monotonic() < deadline:
                message = self.connection.readline().decode("ascii", errors="replace").strip()
                if not message or message == "READY":
                    continue
                if message.startswith("ERR,"):
                    raise RuntimeError(message)
                return message
            raise TimeoutError("Timed out receiving the raw ADC capture")

        header = next_line().split(",")
        if len(header) != 3 or header[0] != "RAW_BEGIN":
            raise RuntimeError(f"Unexpected RAW header: {header}")
        received_count, interval_us = int(header[1]), int(header[2])
        if received_count != samples or interval_us <= 0:
            raise RuntimeError(f"Unexpected RAW count or period: {header}")
        adc_values = []
        for expected_index in range(received_count):
            line = next_line().split(",")
            if len(line) != 3 or line[0] != "RAW" or int(line[1]) != expected_index:
                raise RuntimeError(f"Unexpected RAW sample at index {expected_index}: {line}")
            adc = int(line[2])
            if not 0 <= adc <= 1023:
                raise RuntimeError(f"ADC value outside 0..1023: {adc}")
            adc_values.append(adc)
        trailer = next_line()
        if trailer != "RAW_END":
            raise RuntimeError(f"Missing RAW_END; received {trailer!r}")
        return interval_us, adc_values

    def release(self):
        return self.command("RELEASE", "RELEASED")

    def close(self):
        try:
            self.release()
        except (serial.SerialException, TimeoutError, OSError):
            pass
        self.connection.close()


def output_path(prefix, override):
    if override:
        path = Path(override).expanduser().resolve()
    else:
        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        path = DATA_DIR / f"{prefix}_{stamp}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        raise FileExistsError(f"Refusing to overwrite existing file: {path}")
    return path


def new_plot(xlabel):
    import matplotlib.pyplot as plt

    plt.ion()
    figure, axis = plt.subplots(figsize=(9, 5))
    (line,) = axis.plot([], [], color="tab:blue", marker=".", markersize=3)
    axis.set_xlabel(xlabel)
    axis.set_ylabel("Photodiode reading (ADC counts, 0 to 1023)")
    axis.set_title("Monochromator photodiode")
    axis.grid(True, alpha=0.3)
    plt.show(block=False)
    return plt, figure, axis, line


def refresh_plot(plt, axis, line, xvalues, yvalues):
    line.set_data(xvalues, yvalues)
    axis.relim()
    axis.autoscale_view()
    plt.pause(0.01)


def raw_capture(controller, args):
    """Save a burst of raw ADC samples and a time-series PNG for diagnostics."""
    position = controller.position()
    interval_us, adc_values = controller.raw(args.samples)
    path = output_path("raw_adc", args.output)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["motor_steps", "sample_index", "elapsed_ms", "adc_raw"])
        for index, adc in enumerate(adc_values):
            writer.writerow([position, index, f"{index * interval_us / 1000:.3f}", adc])
    mean = statistics.mean(adc_values)
    sd = statistics.pstdev(adc_values)
    print(f"RAW capture at motor step {position}: {len(adc_values)} ADC readings "
          f"every {interval_us / 1000:g} ms")
    print(f"Mean {mean:.2f} | SD {sd:.2f} | min {min(adc_values)} "
          f"| max {max(adc_values)} ADC counts")
    print(f"Saved raw samples to {path}")
    if not args.no_plot:
        import matplotlib.pyplot as plt
        elapsed_ms = [i * interval_us / 1000 for i in range(len(adc_values))]
        fig, ax = plt.subplots(figsize=(10, 5))
        ax.plot(elapsed_ms, adc_values, marker=".", markersize=3, linewidth=0.9)
        ax.set_title(f"Raw photodiode signal, motor step {position} (mean={mean:.1f}, SD={sd:.1f})")
        ax.set_xlabel("Elapsed time (milliseconds)")
        ax.set_ylabel("Raw Arduino A0 (ADC counts, 0–1023)")
        ax.grid(True, alpha=0.3)
        fig.tight_layout()
        img_path = path.with_suffix(".png")
        fig.savefig(img_path, dpi=180)
        print(f"Saved raw waveform plot to {img_path}")
        plt.show()


def monitor(controller, args):
    path = output_path("monitor", args.output)
    plot = None if args.no_plot else new_plot("Elapsed time (seconds)")
    xx, yy = [], []
    start = time.monotonic()
    next_time = start
    print(f"Recording to {path}. Press Ctrl+C to stop.")
    try:
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["timestamp_local", "elapsed_s", "motor_steps", "adc_mean", "adc_sd"])
            while args.duration == 0 or time.monotonic() - start < args.duration:
                position, mean, sd = controller.read(args.samples)
                elapsed = time.monotonic() - start
                writer.writerow([datetime.now().isoformat(timespec="milliseconds"),
                                 f"{elapsed:.3f}", position, f"{mean:.3f}", f"{sd:.3f}"])
                handle.flush()  # Keep data safe even if the process is interrupted.
                xx.append(elapsed)
                yy.append(mean)
                if plot:
                    plt, figure, axis, line = plot
                    refresh_plot(plt, axis, line, xx, yy)
                    if not plt.fignum_exists(figure.number):
                        print("Plot window closed; stopping acquisition.")
                        break
                if len(xx) % 20 == 1:
                    print(f"{elapsed:7.1f} s | ADC {mean:7.2f} +/- {sd:.2f} | step {position}")
                next_time += args.interval
                time.sleep(max(0.0, next_time - time.monotonic()))
    finally:
        print(f"Saved {len(xx)} measurements to {path}")
        if plot and xx:
            plt, figure, axis, line = plot
            image_path = path.with_suffix(".png")
            figure.savefig(image_path, dpi=180, bbox_inches="tight")
            print(f"Saved graph to {image_path}")
            if plt.fignum_exists(figure.number):
                print("The graph will remain open until you close its window.")
                plt.ioff()
                plt.show()


def scan(controller, args):
    total_travel = (args.points - 1) * abs(args.step_size)
    if total_travel > MAX_TEST_SCAN_TRAVEL:
        raise ValueError(f"Initial scans limited to {MAX_TEST_SCAN_TRAVEL} total steps. "
                         "Inspect the grating's clearance before extending this limit.")
    path = output_path("scan", args.output)
    plot = None if args.no_plot else new_plot("Motor position (relative steps)")
    xx, yy = [], []
    print(f"Starting scan from current position {controller.position()} steps.")
    print(f"{args.points} points, {args.step_size:+d} steps between points, "
          f"total travel {total_travel} steps. Press Ctrl+C to stop.")
    start = time.monotonic()
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["timestamp_local", "elapsed_s", "motor_steps", "adc_mean", "adc_sd"])
        for point in range(args.points):
            if point > 0:
                controller.move(args.step_size)
            time.sleep(args.settle)
            position, mean, sd = controller.read(args.samples)
            elapsed = time.monotonic() - start
            writer.writerow([datetime.now().isoformat(timespec="milliseconds"),
                             f"{elapsed:.3f}", position, f"{mean:.3f}", f"{sd:.3f}"])
            handle.flush()
            xx.append(position)
            yy.append(mean)
            print(f"Point {point + 1:2}/{args.points} | step {position:6} | "
                  f"ADC {mean:7.2f} +/- {sd:.2f}")
            if plot:
                plt, figure, axis, line = plot
                refresh_plot(plt, axis, line, xx, yy)
    print(f"Saved {len(xx)} scan measurements to {path}")
    print("Motor is at the final scan position; this software does not return it automatically.")
    if plot:
        plt, figure, axis, line = plot
        image_path = path.with_suffix(".png")
        figure.savefig(image_path, dpi=180, bbox_inches="tight")
        print(f"Saved scan graph to {image_path}")
        plt.ioff()
        plt.show()


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", required=True, help="Arduino port, e.g. /dev/cu.usbmodem101")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("status", help="Verify connection and show relative motor position")
    jog_parser = sub.add_parser("jog", help="Move a small, signed number of steps")
    jog_parser.add_argument("--steps", type=int, required=True)
    raw_parser = sub.add_parser("raw", help="Capture 1–200 individual ADC samples at 2-ms spacing")
    raw_parser.add_argument("--samples", type=int, default=200, help="Raw samples (default 200)")
    raw_parser.add_argument("--output", help="Output CSV path; default is data/timestamp.csv")
    raw_parser.add_argument("--no-plot", action="store_true", help="Save CSV without displaying a graph")
    monitor_parser = sub.add_parser("monitor", help="Record and graph readings versus time")
    monitor_parser.add_argument("--duration", type=float, default=600,
                                help="Recording seconds (default 600; use 0 until Ctrl+C)")
    monitor_parser.add_argument("--interval", type=float, default=0.5,
                                help="Seconds between readings (default 0.5)")
    scan_parser = sub.add_parser("scan", help="Step the grating and record a signal at each step")
    scan_parser.add_argument("--points", type=int, default=9)
    scan_parser.add_argument("--step-size", type=int, default=4,
                             help="Signed motor steps between points (default +4)")
    scan_parser.add_argument("--settle", type=float, default=0.4,
                             help="Seconds to wait after each move (default 0.4)")
    for parent in (monitor_parser, scan_parser):
        parent.add_argument("--samples", type=int, default=20,
                            help="ADC samples to average per reading (default 20)")
        parent.add_argument("--output", help="Output CSV path; default is data/timestamp.csv")
        parent.add_argument("--no-plot", action="store_true", help="Record without live Matplotlib")
    args = parser.parse_args()
    if args.action == "jog" and abs(args.steps) > MAX_SINGLE_MOVE:
        parser.error(f"--steps must be between -{MAX_SINGLE_MOVE} and {MAX_SINGLE_MOVE}")
    if args.action == "scan" and (args.points < 2 or args.step_size == 0 or
                                  abs(args.step_size) > MAX_SINGLE_MOVE or args.settle < 0):
        parser.error("scan requires points >= 2, nonzero step-size within +/-128, and settle >= 0")
    if args.action == "monitor" and (args.duration < 0 or args.interval <= 0):
        parser.error("monitor requires duration >= 0 and interval > 0")
    controller = None
    try:
        controller = Controller(args.port)
        if args.action == "status":
            print(f"Arduino responding at {BAUD} baud. Position: {controller.position()} steps")
            pos, mean, sd = controller.read(20)
            print(f"Photodiode: {mean:.2f} +/- {sd:.2f} ADC counts at position {pos}")
        elif args.action == "jog":
            print(f"Motor moved {args.steps:+} steps. New position: {controller.move(args.steps)}")
        elif args.action == "monitor":
            monitor(controller, args)
        elif args.action == "raw":
            raw_capture(controller, args)
        elif args.action == "scan":
            scan(controller, args)
    except KeyboardInterrupt:
        print("\nStopped. Any completed CSV rows are preserved.")
    except (serial.SerialException, TimeoutError, RuntimeError, ValueError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
    finally:
        if controller is not None:
            controller.close()


if __name__ == "__main__":
    main()
