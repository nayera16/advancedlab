#Basic Bragg-law calculations for the selected 2-theta peaks.

import math


WAVELENGTH_CM = 2.62

PEAKS_BY_REDUCED_G_RANGE = {
    "15-25 deg": [43, 65, 95, 120],
    "40-50 deg": [45, 60, 95, 112, 137],
    "70-80 deg": [25, 43, 57, 77, 100],
}


def main() -> None:
    print(f"Microwave wavelength: {WAVELENGTH_CM:.2f} cm\n")

    for reduced_g_range, two_theta_peaks in PEAKS_BY_REDUCED_G_RANGE.items():
        sine_values = [
            math.sin(math.radians(two_theta / 2.0))
            for two_theta in two_theta_peaks
        ]
        reference_sine = sine_values[0]

        print(f"Reduced-G range: {reduced_g_range}")
        print(
            f"{'2theta':>8} {'theta':>8} {'sin(theta)':>12} "
            f"{'sin ratio':>11} {'d/n (cm)':>11} {'q (1/cm)':>11}"
        )

        for two_theta, sine_theta in zip(two_theta_peaks, sine_values):
            theta = two_theta / 2.0
            sine_ratio = sine_theta / reference_sine
            d_over_n = WAVELENGTH_CM / (2.0 * sine_theta)
            q = (4.0 * math.pi / WAVELENGTH_CM) * sine_theta

            print(
                f"{two_theta:8.1f} {theta:8.1f} {sine_theta:12.4f} "
                f"{sine_ratio:11.3f} {d_over_n:11.3f} {q:11.3f}"
            )

        print()

    print("sin ratio is relative to the lowest-angle peak in each range.")
    print("After assigning order n: d = n(d/n) and |G| = q/n.")


if __name__ == "__main__":
    main()
