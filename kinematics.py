# Imports

import numpy as np


# ================================================
# Time
# ================================================

def calculate_time(
    frame,
    fps
):

    return (
        frame
        /
        fps
    )


# ================================================
# Tail Tip Frequency
# ================================================

def calculate_tail_frequency(
    number_of_waves,
    start_time,
    end_time
):


    elapsed_time = (
        end_time
        -
        start_time
    )


    return (
        number_of_waves
        /
        elapsed_time
    )


# ================================================
# Tail Tip Wavelength
# ================================================

def calculate_tail_wavelength(
    peak_x_positions
):


    differences = np.diff(
        peak_x_positions
    )


    return np.mean(
        differences
    )


# ================================================
# Tail Wave Speed
# ================================================

def calculate_wave_speed(
    frequency,
    wavelength
):


    return (
        frequency
        *
        wavelength
    )


# ================================================
# Swimming Velocity
# ================================================

def calculate_swim_velocity(
    time,
    snout_x
):


    slope, intercept = np.polyfit(
        time,
        snout_x,
        1
    )


    return slope


# ================================================
# Tail Tip Amplitude
# ================================================

def calculate_tail_tip_amplitude(
    peaks,
    troughs
):


    return (
        np.mean(
            peaks - troughs
        )
        /
        2
    )


# ================================================
# Tail Base Amplitude
# ================================================

def calculate_tail_base_amplitude(
    peaks,
    troughs
):


    return (
        np.mean(
            peaks - troughs
        )
        /
        2
    )


# ================================================
# Tail Lateral Velocity
# ================================================

def calculate_tail_lateral_velocity(
    tail_tip_amplitude,
    mean_peak_to_peak_time
):


    return (
        4
        *
        tail_tip_amplitude
    ) / mean_peak_to_peak_time


# ================================================
# Relative Tail Velocity
# ================================================

def calculate_relative_velocity(
    lateral_velocity,
    wave_speed,
    swim_velocity
):


    return lateral_velocity * (

        (
            wave_speed
            -
            swim_velocity
        )

        /

        wave_speed
    )


# ================================================
# Virtual Mass
# ================================================

def calculate_virtual_mass(
    tail_diameter
):


    return (

        1000

        *

        (
            tail_diameter ** 2
            /
            4
        )
    )


# ================================================
# Tail Thrust Power
# ================================================

def calculate_tail_thrust_power(
    virtual_mass,
    relative_velocity,
    swim_velocity,
    lateral_velocity
):


    return (

        virtual_mass

        *

        relative_velocity

        *

        swim_velocity

        *

        lateral_velocity

    ) - (

        0.5

        *

        virtual_mass

        *

        relative_velocity ** 2

        *

        swim_velocity
    )


# ================================================
# MTP Frequency
# ================================================

def calculate_mtp_frequency(
    number_of_cycles,
    start_time,
    end_time
):


    elapsed_time = (
        end_time
        -
        start_time
    )


    return (
        number_of_cycles
        /
        elapsed_time
    )


# ================================================
# MTP Amplitude
# ================================================

def calculate_mtp_amplitude(
    peaks,
    troughs
):


    return (
        np.mean(
            peaks - troughs
        )
        /
        2
    )


# ================================================
# MTP Wavelength
# ================================================

def calculate_mtp_wavelength(
    valley_x_positions
):


    differences = np.diff(
        valley_x_positions
    )


    return np.mean(
        differences
    )


# ================================================
# Hindfoot Stroke Length
# ================================================

def calculate_stroke_length(
    swim_velocity,
    mtp_frequency
):


    return (
        swim_velocity
        /
        mtp_frequency
    )


# ================================================
# Power Phase Duration
# ================================================

def calculate_power_phase_duration(
    peak_times,
    valley_times
):


    return np.mean(
        valley_times
        -
        peak_times
    )


# ================================================
# Recovery Phase Duration
# ================================================

def calculate_recovery_phase_duration(
    next_peak_times,
    valley_times
):


    return np.mean(
        next_peak_times
        -
        valley_times
    )


# ================================================
# Phase Ratio
# ================================================

def calculate_phase_ratio(
    power_duration,
    recovery_duration
):


    return (
        power_duration
        /
        recovery_duration
    )


# ================================================
# Hindfoot Length
# ================================================

def calculate_hindfoot_length(
    mtp_x,
    mtp_y,
    ankle_x,
    ankle_y
):


    distances = np.sqrt(

        (
            mtp_x
            -
            ankle_x
        ) ** 2

        +

        (
            mtp_y
            -
            ankle_y
        ) ** 2
    )


    return np.mean(
        distances
    )


# ================================================
# Hindfoot Angle
# ================================================

def calculate_hindfoot_angle(
    mtp_x,
    mtp_y,
    ankle_x,
    ankle_y
):


    return np.arctan2(

        mtp_y
        -
        ankle_y,

        mtp_x
        -
        ankle_x
    )


# ================================================
# Hindfoot Angular Velocity
# ================================================

def calculate_hindfoot_angular_velocity(
    angle,
    time
):


    return (

        np.diff(
            angle
        )

        /

        np.diff(
            time
        )
    )

# ================================================
# Measurements from an imported tracking dataset
# ================================================

def analyze_tracking(variables, fps, calibration, view):
    """Return measurements from cleaned coordinates, not fixed test values.

    Positions are converted to meters. We deliberately avoid detrended X
    coordinates for forward swimming velocity: detrending removes that motion.
    """
    from scipy.signal import find_peaks
    import processing

    time = calculate_time(np.asarray(variables["frame"], dtype=float), fps)
    measurements = {}

    def coordinate(name):
        values = variables.get(name)
        if values is None:
            return None
        values = processing.fill_gaps(values, time)
        if np.isfinite(values).sum() < 3:
            return None
        values = values * calibration
        # Pixel Y points downward; report Cartesian Y pointing upward.
        return -values if name.endswith("_y") else values

    def save(label, value, unit):
        # Missing tracks do not produce misleading zero-valued measurements.
        if np.isscalar(value) and np.isfinite(value):
            measurements[label] = (float(value), unit)

    def cycles(signal):
        """Find repeated peaks/troughs in a detrended movement signal."""
        valid = np.isfinite(signal) & np.isfinite(time)
        if valid.sum() < 6:
            return None
        t, y = time[valid], signal[valid]
        y = processing.detrend_signal(t, y, 1)
        y = processing.smooth_signal(t, y)
        if np.std(y) <= 0:
            return None
        prominence = max(float(np.std(y)) * 0.3, 1e-12)
        # Avoid counting single-frame tracking noise as a separate stroke.
        spacing = max(2, int(fps / 20))
        peaks, _ = find_peaks(y, prominence=prominence, distance=spacing)
        troughs, _ = find_peaks(-y, prominence=prominence, distance=spacing)
        if len(peaks) < 2 or len(troughs) < 1:
            return None
        period = float(np.mean(np.diff(t[peaks])))
        if period <= 0:
            return None
        amplitude = (np.median(y[peaks]) - np.median(y[troughs])) / 2
        return 1 / period, max(0.0, float(amplitude)), t, peaks, troughs

    snout_x = coordinate("snout_x")
    swim_velocity = None
    if snout_x is not None:
        valid = np.isfinite(snout_x) & np.isfinite(time)
        if valid.sum() >= 2:
            swim_velocity = calculate_swim_velocity(time[valid], snout_x[valid])
            save("Swimming velocity", swim_velocity, "m/s")

    tip_y = coordinate("tail_tip_y")
    base_y = coordinate("tail_base_y")
    if tip_y is not None and base_y is not None:
        tail = cycles(tip_y - base_y)
        if tail is not None:
            freq, amp, _, _, _ = tail
            save("Tail tip frequency", freq, "Hz")
            save("Tail tip amplitude", amp, "m")
            save("Tail lateral velocity", calculate_tail_lateral_velocity(amp, 1/freq), "m/s")

    # MTP and ankle points exist in the lateral CSV, but not the dorsal CSV.
    if view == "lateral":
        mtp_x, mtp_y = coordinate("mtp_x"), coordinate("mtp_y")
        ankle_x, ankle_y = coordinate("ankle_x"), coordinate("ankle_y")
        if all(v is not None for v in (mtp_x, mtp_y, ankle_x, ankle_y)):
            valid = (np.isfinite(mtp_x) & np.isfinite(mtp_y)
                     & np.isfinite(ankle_x) & np.isfinite(ankle_y))
            if valid.any():
                save("Hindfoot length", calculate_hindfoot_length(
                    mtp_x[valid], mtp_y[valid], ankle_x[valid], ankle_y[valid]
                ), "m")
                angles = np.unwrap(calculate_hindfoot_angle(
                    mtp_x[valid], mtp_y[valid], ankle_x[valid], ankle_y[valid]
                ))
                # Circular mean keeps the reported direction in [-pi, pi].
                mean_angle = np.arctan2(np.mean(np.sin(angles)),
                                        np.mean(np.cos(angles)))
                save("Mean hindfoot angle", mean_angle, "rad")
                if valid.sum() >= 2:
                    rate = calculate_hindfoot_angular_velocity(angles, time[valid])
                    save("Mean absolute angular velocity", np.mean(np.abs(rate)), "rad/s")

            foot = cycles(mtp_y - ankle_y)
            if foot is not None:
                freq, amp, t, peaks, troughs = foot
                save("MTP frequency", freq, "Hz")
                save("MTP amplitude", amp, "m")
                if swim_velocity is not None:
                    save("Hindfoot stroke length", calculate_stroke_length(
                        swim_velocity, freq
                    ), "m")

                # A complete power/recovery cycle goes peak -> valley -> next peak.
                power, recovery = [], []
                for peak in peaks[:-1]:
                    valleys = troughs[(troughs > peak) & (troughs < peaks[peaks > peak][0])]
                    if len(valleys):
                        valley = valleys[0]
                        next_peak = peaks[peaks > peak][0]
                        power.append(t[valley] - t[peak])
                        recovery.append(t[next_peak] - t[valley])
                if power and recovery:
                    p, r = float(np.mean(power)), float(np.mean(recovery))
                    save("Power phase duration", p, "s")
                    save("Recovery phase duration", r, "s")
                    if r > 0:
                        save("Power/recovery phase ratio", p / r, "ratio")

    return measurements