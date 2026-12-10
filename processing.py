# Imports

import numpy as np
import pandas as pd
from scipy.interpolate import PchipInterpolator, UnivariateSpline

# ================================================
# Select good data region
# ================================================

def select_good_region(
    values,
    start_index,
    end_index
):


    return values[
        start_index:end_index
    ].copy()
#========================================
#Crop every variable to a time window
#=======================================
def crop_variables (
        variables, 
        fps,
        time_min=None,
        time_max=None
):
    #crops all arrays in dataset 
    #frame, x and y values always stay aligned. 
    #none means no limit 
    frame =np.asarray(
        variables["frame"],
        dtype =float
    )
    time =frame /fps 
    keep = np.ones(
        len(time), 
        dtype=bool 
    )

    if time_min is not None:
        keep &= time >= time_min 
    if time_max is not None: 
        keep &= time <= time_max
    cropped = {}
    for name, values in variables.items ():
        if values is None:
            cropped[name]=None 
        else: 
            cropped[name]= np.asarray(
                values
            )[keep].copy()
    return cropped 
#===================================================
#Replace out of range values with NaN 
#====================================================
def threshold_values (
        values, 
        value_min =None, 
        value_max =None 
):
    #Mirrors R: x[x<min| x >max] <-NA
    result =np.asarray(
        values, 
        dtype=float
    ).copy()
    if value_min is not None:
        result[result < value_min]=np.nan
    if value_max is not None:
        result[ result > value_max] = np.nan
    return result

#================================================
#automatic spike removal
#===============================================

def remove_spikes(
    values,
    window=31,
    threshold=6.0
):
    result = np.asarray(
        values,
        dtype=float
    ).copy()
    if np.isfinite(result).sum()<3:
        return result
    half = min(window // 2, len(result) - 1)

    padded = np.pad(
        result,
        half,
        mode="reflect",
        reflect_type="odd"
    )

    local_median = pd.Series(padded).rolling(
        2 * half + 1,
        center=True,
        min_periods=3
    ).median().to_numpy()[half:half + len(result)]

    residual = result - local_median

    if not np.isfinite(residual).any():
        return result

    spread = 1.4826 * np.nanmedian(
        np.abs(residual - np.nanmedian(residual))
    )

    # Floor so a very smooth signal doesn't flag everything
    floor = 0.01 * np.nanmax(np.abs(local_median))
    spread = max(spread, floor, 1e-12)

    with np.errstate(invalid="ignore"):
        bad = np.abs(residual) > threshold * spread

    result[bad] = np.nan

    return result

# ================================================
# Remove bad point
# ================================================
def remove_bad_point(
    values,
    index
):


    cleaned_values = (
        values.copy()
    )


    cleaned_values[
        index
    ] = np.nan


    return cleaned_values


# ================================================
# Fill gaps
# ================================================

def fill_gaps(values, time=None):
    """Fill only interior NaN gaps; do not extrapolate untracked endpoints."""
    values = np.asarray(values, dtype=float).copy()
    x = np.arange(len(values)) if time is None else np.asarray(time, dtype=float)
    valid = np.isfinite(values) & np.isfinite(x)
    missing = ~np.isfinite(values) & np.isfinite(x)
    if valid.sum() < 2 or not missing.any():
        return values

    # Cubic interpolation where possible; linear for just two known points.
    inside = missing & (x >= x[valid].min()) & (x <= x[valid].max())
    if valid.sum() == 2:
        values[inside] = np.interp(x[inside], x[valid], values[valid])
    else:
        values[inside] = PchipInterpolator(x[valid], values[valid])(x[inside])
    return values


# ================================================
# Convert units
# ================================================

def convert_units(
    values,
    calibration
):


    return (
        values
        *
        calibration
    )


# ================================================
# Convert units and invert axis
# ================================================

def convert_units_inverted(
    values,
    calibration
):


    return (
        -values
        *
        calibration
    )


# ================================================
# Detrend
# ================================================

def detrend_signal(time, values, polynomial_order):
    """Remove a polynomial trend, keeping missing points as NaN."""
    time = np.asarray(time, dtype=float)
    values = np.asarray(values, dtype=float)
    good = np.isfinite(time) & np.isfinite(values)
    if good.sum() < 2:
        return values.copy()

    # Center and scale time to make polynomial fitting numerically stable.
    x = time - time[good].mean()
    scale = np.max(np.abs(x[good]))
    if scale == 0:
        return values.copy()
    x /= scale
    degree = min(int(polynomial_order), int(good.sum()) - 1)
    trend = np.polynomial.polynomial.polyval(
        x, np.polynomial.polynomial.polyfit(x[good], values[good], degree)
    )
    result = values - trend
    result[~good] = np.nan
    return result


# ================================================
# Mean center
# ================================================

def mean_center(
    values
):


    return (
        values
        -
        np.nanmean(
            values
        )
    )


# ================================================
# Smooth
# ================================================

def smooth_signal(time, values):
    """Smooth with a cubic spline while leaving missing samples untouched."""
    time = np.asarray(time, dtype=float)
    values = np.asarray(values, dtype=float)
    valid = np.isfinite(time) & np.isfinite(values)
    if valid.sum() < 4:
        return values.copy()

    # Small smoothing penalty retains the underlying motion and its peaks.
    s = len(values[valid]) * float(np.var(values[valid])) * 0.01
    result = values.copy()
    result[valid] = UnivariateSpline(time[valid], values[valid], s=s)(time[valid])
    return result