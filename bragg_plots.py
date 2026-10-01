from __future__ import annotations

import csv
import math
from dataclasses import dataclass
from pathlib import Path

import matplotlib.pyplot as plt


SCRIPT_DIR = Path(__file__).resolve().parent
CSV_PATH = SCRIPT_DIR / "Lab 1 - bragg diffraction - just data.csv"
REDUCED_G_OUTPUT_PATH = SCRIPT_DIR / "reduced_g_histogram.png"

# Analysis settings.
REDUCED_G_BIN_WIDTH_DEG = 5.0
REDUCED_G_BIN_CENTER_OFFSET_DEG = 2.5
REDUCED_G_INTERVALS_DEG = (
    (15.0, 25.0),
    (40.0, 50.0),
    (70.0, 80.0),
)

TWO_THETA_BIN_WIDTH_DEG = 4.0
TWO_THETA_BIN_EDGE_OFFSET_DEG = 3.0
TWO_THETA_PLOT_MIN_DEG = 0.0
TWO_THETA_PLOT_MAX_DEG = 160.0

MIN_THETA_DEG = 5.0
AMPLITUDE_UNCERTAINTY_MA = 0.02

PERIOD_DEG = 90.0


@dataclass(frozen=True)
class Measurement:
    two_theta_deg: float
    theta_deg: float
    reduced_g_deg: float
    amplitude_ma: float


def load_usable_measurements(csv_path: Path) -> list[Measurement]:
    """Read raw T, R, and amplitude values and apply the direct-beam cutoff."""
    measurements: list[Measurement] = []

    # utf-8-sig removes the byte-order mark currently present in the CSV header.
    with csv_path.open(newline="", encoding="utf-8-sig") as csv_file:
        reader = csv.DictReader(csv_file)
        required_columns = {
            "Transmitted Angle (deg)",
            "Received Angle (deg)",
            "Amplitude (mA)",
        }
        missing_columns = required_columns.difference(reader.fieldnames or [])
        if missing_columns:
            missing = ", ".join(sorted(missing_columns))
            raise ValueError(f"Missing required CSV column(s): {missing}")

        for row_number, row in enumerate(reader, start=2):
            try:
                transmitted = float(row["Transmitted Angle (deg)"])
                received = float(row["Received Angle (deg)"])
                amplitude = float(row["Amplitude (mA)"])
            except (TypeError, ValueError) as error:
                raise ValueError(f"Invalid numeric value in CSV row {row_number}") from error

            # Smallest angular difference between the receiver and direct beam.
            two_theta = abs(((received - (transmitted + 180.0) + 180.0) % 360.0) - 180.0)
            theta = two_theta / 2.0

            # Use the original amplitude column and apply the cutoff here.
            if theta < MIN_THETA_DEG:
                continue

            g_raw = ((transmitted + received) / 2.0) % 180.0
            reduced_g = g_raw % PERIOD_DEG

            measurements.append(
                Measurement(
                    two_theta_deg=two_theta,
                    theta_deg=theta,
                    reduced_g_deg=reduced_g,
                    amplitude_ma=amplitude,
                )
            )

    if not measurements:
        raise ValueError("No measurements remain after applying the theta cutoff")

    return measurements


def circular_weighted_histogram(
    angles_deg: list[float],
    amplitudes_ma: list[float],
    bin_width_deg: float,
    bin_center_offset_deg: float,
) -> tuple[list[float], list[float], list[float]]:
    """Bin periodic 0-90 degree data, combining values across the boundary."""
    if bin_width_deg <= 0.0:
        raise ValueError("Bin width must be positive")

    exact_bin_count = PERIOD_DEG / bin_width_deg
    bin_count = round(exact_bin_count)
    if not math.isclose(exact_bin_count, bin_count, rel_tol=0.0, abs_tol=1e-9):
        raise ValueError(
            "For equal-width periodic bins, the bin width must divide 90 degrees "
            "exactly (examples: 2.5, 3, 5, 6, 7.5, 9, or 10)."
        )

    # Only the offset within one bin width changes the bin boundaries.
    center_offset = bin_center_offset_deg % bin_width_deg
    centers = [center_offset + index * bin_width_deg for index in range(bin_count)]
    amplitude_sums = [0.0] * bin_count
    measurement_counts = [0] * bin_count

    first_lower_edge = center_offset - bin_width_deg / 2.0
    for angle, amplitude in zip(angles_deg, amplitudes_ma, strict=True):
        wrapped_position = (angle - first_lower_edge) % PERIOD_DEG
        bin_index = min(int(wrapped_position // bin_width_deg), bin_count - 1)
        amplitude_sums[bin_index] += amplitude
        measurement_counts[bin_index] += 1

    # Independent +/-0.02 mA measurement errors add in quadrature within a bin.
    uncertainties = [
        AMPLITUDE_UNCERTAINTY_MA * math.sqrt(count)
        for count in measurement_counts
    ]
    return centers, amplitude_sums, uncertainties


def plot_reduced_g_histogram(
    centers: list[float],
    amplitude_sums: list[float],
    uncertainties: list[float],
    bin_width_deg: float,
    output_path: Path,
) -> None:
    fig, ax = plt.subplots(figsize=(8, 4.5))
    bar_style = {
        "width": bin_width_deg,
        "align": "center",
        "color": "0.75",
        "edgecolor": "black",
        "linewidth": 0.8,
        "error_kw": {"elinewidth": 0.8, "capsize": 2},
    }
    ax.bar(centers, amplitude_sums, yerr=uncertainties, **bar_style)

    # Repeat only the wrapped bar at the opposite edge. The two clipped pieces
    # are one periodic bin, so values near 0 and 90 degrees are combined.
    half_width = bin_width_deg / 2.0
    if centers[0] - half_width < 0.0:
        ax.bar(
            [centers[0] + PERIOD_DEG],
            [amplitude_sums[0]],
            yerr=[uncertainties[0]],
            **bar_style,
        )
    if centers[-1] + half_width > PERIOD_DEG:
        ax.bar(
            [centers[-1] - PERIOD_DEG],
            [amplitude_sums[-1]],
            yerr=[uncertainties[-1]],
            **bar_style,
        )

    ax.set_xlim(0.0, PERIOD_DEG)
    ax.set_xticks(range(0, 91, 10))
    ax.set_xlabel(r"Reduced $\angle G$ (degrees)")
    ax.set_ylabel("Summed amplitude (mA)")
    ax.set_title(r"Amplitude-weighted reduced-$G$ histogram")
    ax.grid(axis="y", alpha=0.25)
    fig.tight_layout()

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=200)


def linear_weighted_histogram(
    angles_deg: list[float],
    amplitudes_ma: list[float],
    bin_width_deg: float,
    lower_edge_deg: float,
    upper_edge_deg: float,
) -> tuple[list[float], list[float], list[float]]:
    """Return amplitude sums and propagated amplitude errors in linear bins."""
    if bin_width_deg <= 0.0:
        raise ValueError("Bin width must be positive")

    span = upper_edge_deg - lower_edge_deg
    exact_bin_count = span / bin_width_deg
    bin_count = round(exact_bin_count)
    if not math.isclose(exact_bin_count, bin_count, rel_tol=0.0, abs_tol=1e-9):
        raise ValueError("The 2-theta plotting span must be divisible by the bin width")

    centers = [
        lower_edge_deg + (index + 0.5) * bin_width_deg
        for index in range(bin_count)
    ]
    amplitude_sums = [0.0] * bin_count
    measurement_counts = [0] * bin_count

    for angle, amplitude in zip(angles_deg, amplitudes_ma, strict=True):
        if not lower_edge_deg <= angle <= upper_edge_deg:
            continue
        bin_index = min(int((angle - lower_edge_deg) // bin_width_deg), bin_count - 1)
        amplitude_sums[bin_index] += amplitude
        measurement_counts[bin_index] += 1

    uncertainties = [
        AMPLITUDE_UNCERTAINTY_MA * math.sqrt(count)
        for count in measurement_counts
    ]
    return centers, amplitude_sums, uncertainties


def plot_two_theta_histogram(
    selected_measurements: list[Measurement],
    reduced_g_interval: tuple[float, float],
) -> Path:
    """Plot the amplitude-weighted 2-theta scan for one reduced-G interval."""
    lower_g, upper_g = reduced_g_interval
    lower_edge = TWO_THETA_PLOT_MIN_DEG + TWO_THETA_BIN_EDGE_OFFSET_DEG
    upper_edge = TWO_THETA_PLOT_MAX_DEG + TWO_THETA_BIN_EDGE_OFFSET_DEG

    centers, amplitude_sums, uncertainties = linear_weighted_histogram(
        [measurement.two_theta_deg for measurement in selected_measurements],
        [measurement.amplitude_ma for measurement in selected_measurements],
        TWO_THETA_BIN_WIDTH_DEG,
        lower_edge,
        upper_edge,
    )

    fig, ax = plt.subplots(figsize=(8, 4.5))
    ax.bar(
        centers,
        amplitude_sums,
        width=TWO_THETA_BIN_WIDTH_DEG,
        align="center",
        color="0.75",
        edgecolor="black",
        linewidth=0.8,
        yerr=uncertainties,
        error_kw={"elinewidth": 0.8, "capsize": 2},
    )
    ax.set_xlim(TWO_THETA_PLOT_MIN_DEG, TWO_THETA_PLOT_MAX_DEG)
    ax.set_xlabel(r"Scattering angle $2\theta$ (degrees)")
    ax.set_ylabel("Summed amplitude (mA)")
    ax.set_title(
        rf"$2\theta$ scan for {lower_g:g}$^\circ$ $\leq$ reduced $G$ $\leq$ {upper_g:g}$^\circ$"
    )
    ax.grid(axis="y", alpha=0.25)
    fig.tight_layout()

    output_path = SCRIPT_DIR / f"two_theta_reduced_g_{lower_g:g}_{upper_g:g}.png"
    fig.savefig(output_path, dpi=200)
    return output_path


def main() -> None:
    measurements = load_usable_measurements(CSV_PATH)
    angles = [measurement.reduced_g_deg for measurement in measurements]
    amplitudes = [measurement.amplitude_ma for measurement in measurements]

    centers, amplitude_sums, uncertainties = circular_weighted_histogram(
        angles,
        amplitudes,
        REDUCED_G_BIN_WIDTH_DEG,
        REDUCED_G_BIN_CENTER_OFFSET_DEG,
    )
    plot_reduced_g_histogram(
        centers,
        amplitude_sums,
        uncertainties,
        REDUCED_G_BIN_WIDTH_DEG,
        REDUCED_G_OUTPUT_PATH,
    )

    print(
        f"Used {len(measurements)} measurements with theta >= "
        f"{MIN_THETA_DEG:g} degrees"
    )
    print(f"Saved reduced-G histogram to {REDUCED_G_OUTPUT_PATH.resolve()}")

    for reduced_g_interval in REDUCED_G_INTERVALS_DEG:
        lower_g, upper_g = reduced_g_interval
        selected_measurements = [
            measurement
            for measurement in measurements
            if lower_g <= measurement.reduced_g_deg <= upper_g
        ]
        if not selected_measurements:
            raise ValueError(
                f"No measurements found in reduced-G interval {lower_g:g}-{upper_g:g} degrees"
            )

        output_path = plot_two_theta_histogram(
            selected_measurements,
            reduced_g_interval,
        )
        print(
            f"Reduced G {lower_g:g}-{upper_g:g} degrees: "
            f"{len(selected_measurements)} measurements; saved {output_path.resolve()}"
        )

    plt.show()


if __name__ == "__main__":
    main()
