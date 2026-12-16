# Browser controller for the web version of MiceLab.
#
# Mirrors the MainWindow logic in gui.py, but without Qt: the page
# (web/app.js) calls these functions through Pyodide and draws the
# results. All data handling goes through data.py, processing.py
# and kinematics.py, which the desktop version also uses.

import copy
import json
import os
import shutil
from collections import deque

import numpy as np
import pandas as pd

import kinematics
import processing
from data import extract_variables, load_csv_files


HISTORY_LIMIT = 30
UPLOAD_DIR = "/uploads"

# column ending in the processed CSV, by preparation stage
STAGE_SUFFIXES = ("_px", "_px_gaps_filled", "_m_detrended", "_m_smoothed")


def readable_name(variable):
    return variable.replace("_", " ").title().replace("Mtp", "MTP")


def same_data(first, second):
    return len(first) == len(second) and all(
        a.keys() == b.keys()
        and all(np.array_equal(a[name], b[name], equal_nan=True) for name in a)
        for a, b in zip(first, second)
    )


def to_list(values):
    # NaN is not valid JSON, the page reads None as a gap
    array = np.asarray(values, dtype=float)
    return [None if not np.isfinite(v) else float(v) for v in array]


def range_text(values):
    values = np.asarray(values, dtype=float)
    values = values[np.isfinite(values)]
    if values.size == 0:
        return ["", ""]
    low = np.floor(values.min() * 10000) / 10000
    high = np.ceil(values.max() * 10000) / 10000
    return [f"{low:.4f}", f"{high:.4f}"]


def read_limit(text, label):
    text = (text or "").strip()
    if not text:
        return None, None
    try:
        return float(text), None
    except ValueError:
        return None, f"{label} must be a number"


def check_tracking(variables):
    """Raise ValueError if a file holds no usable tracking data."""
    if len(variables["frame"]) == 0:
        raise ValueError("The file has no frames.")
    if not np.isfinite(variables["frame"]).all():
        raise ValueError("The first column must hold a frame number in every row.")
    if not any(np.isfinite(values).any()
               for name, values in variables.items() if name != "frame"):
        raise ValueError(
            "No tracking coordinates were found. The file needs three header "
            "rows (scorer, bodyparts, coords) and at least one of: TailTip, "
            "TailBase, SnoutTip, MTP, Ankle.")


class App:

    def __init__(self):
        self.view_files = {}
        self.file_paths = []
        self.file_names = []
        self.standardized_data = []
        self.original_data = []

        # Preparation never changes the cleaned data, which stays in pixels.
        # Each coordinate moves through the three stages on its own.
        self.prepared_data = []
        self.preparation_steps = []
        self.kinematics_results = []

        self.undo_history = deque(maxlen=HISTORY_LIMIT)
        self.redo_history = deque(maxlen=HISTORY_LIMIT)
        self.previous_settings = None

    # ============================================
    # Import CSV
    # ============================================

    def load(self, view, filename, text):
        name = os.path.basename(filename) or f"{view}.csv"
        # read the new file from its own folder, so a bad one replaces nothing
        new_folder = os.path.join(UPLOAD_DIR, "new")
        os.makedirs(new_folder, exist_ok=True)
        new_path = os.path.join(new_folder, name)
        with open(new_path, "w", encoding="utf-8") as file:
            file.write(text)

        files = {**self.view_files, view: new_path}
        views = [key for key in ("dorsal", "lateral") if key in files]
        try:
            data = load_csv_files([files[key] for key in views])
            standardized = [extract_variables(dataset) for dataset in data]
            check_tracking(standardized[views.index(view)])
        except pd.errors.EmptyDataError:
            return self._load_error(new_path, "The file is empty.")
        except (pd.errors.ParserError, UnicodeError, IndexError):
            return self._load_error(new_path, "The file is not a readable tracking CSV.")
        except Exception as error:
            return self._load_error(new_path, str(error))

        folder = os.path.join(UPLOAD_DIR, view)
        shutil.rmtree(folder, ignore_errors=True)
        os.makedirs(folder)
        self.view_files[view] = shutil.move(new_path, os.path.join(folder, name))

        self.file_paths = [self.view_files[key] for key in views]
        self.file_names = [os.path.basename(path) for path in self.file_paths]
        self.standardized_data = standardized
        self.original_data = copy.deepcopy(standardized)
        self.undo_history.clear()
        self.redo_history.clear()
        self.clear_analysis()
        return {"datasets": self.file_names}

    def _load_error(self, path, reason):
        os.remove(path)
        return {"error": f"{os.path.basename(path)} was not loaded.\n\n{reason}"
                         "\n\nYour current data has not changed."}

    def variables(self, index):
        if not (0 <= index < len(self.standardized_data)):
            return []
        return [
            [readable_name(name), name]
            for name, values in self.standardized_data[index].items()
            if values is not None
        ]

    # ============================================
    # Status
    # ============================================

    def status(self, index, variable):
        processed = any(self.prepared_data) or any(
            not np.array_equal(original[name], values, equal_nan=True)
            for original, current in zip(self.original_data, self.standardized_data)
            for name, values in current.items()
        )
        if not self.standardized_data:
            state = "no data"
        elif processed:
            state = "processed"
        else:
            state = "raw"
        return {
            "datasets": len(self.standardized_data),
            "state": state,
            "undo": bool(self.undo_history),
            "redo": bool(self.redo_history),
            "step": (self.preparation_steps[index].get(variable, 0)
                     if 0 <= index < len(self.preparation_steps) else 0),
            "results": bool(self.kinematics_results),
        }

    # ============================================
    # Graph data
    # ============================================

    def graph(self, index, variable, show_raw, fps):
        if not (0 <= index < len(self.standardized_data)):
            return {"message": "Import CSV files to display data"}

        variables = self.standardized_data[index]
        if show_raw:
            variables = self.original_data[index]

        if not variable or variable == "frame":
            return {"message": "Select a tracking coordinate"}

        frames = variables.get("frame")
        step = 0 if show_raw else self.preparation_steps[index].get(variable, 0)
        values = self.prepared_data[index][variable] if step else variables.get(variable)
        if frames is None or values is None:
            return {"message": "This variable is unavailable"}

        time = np.asarray(frames, dtype=float) / fps
        y = np.asarray(values, dtype=float)
        if time.shape != y.shape:
            return {"message": "X and coordinate lengths differ"}
        if not (np.isfinite(time) & np.isfinite(y)).any():
            return {"message": "No valid numeric data available"}

        removed_x = removed_y = []
        if not show_raw and not step:
            original = self.original_data[index]
            if original.get(variable) is not None:
                keep = np.isin(np.asarray(original["frame"]), np.asarray(frames))
                orig_values = np.asarray(original[variable], dtype=float)[keep]
                if orig_values.shape == time.shape:
                    removed = np.isfinite(orig_values) & ~np.isfinite(y)
                    removed_x = time[removed]
                    removed_y = orig_values[removed]

        if show_raw:
            state = "Raw data, as imported"
        elif step:
            state = f"Prepared data (stage {step}/3)"
        elif np.array_equal(self.original_data[index][variable], values, equal_nan=True):
            state = "Raw data, no changes yet"
        else:
            state = "Processed data"

        name = readable_name(variable)

        return {
            "time": to_list(time),
            "values": to_list(y),
            "frames": [None if not np.isfinite(f) else int(f)
                       for f in np.asarray(frames, dtype=float)],
            "removed_x": to_list(removed_x),
            "removed_y": to_list(removed_y),
            "name": name,
            "title": name,
            "subtitle": f"{self.view_name(index).title()} view  |  {state}",
            "units": "meters" if step >= 2 else "pixels",
        }

    # ============================================
    # Cleaning presets
    # ============================================

    def preset(self, preset, index, variable, fps):
        texts = ["", "", "", ""]
        if preset == "Custom":
            return {"texts": None}
        if preset == "Use Previous Settings":
            if self.previous_settings is None:
                return {"texts": None, "status": "No previous filter settings yet."}
            return {"texts": list(self.previous_settings)}
        if preset != "No Filter" and 0 <= index < len(self.standardized_data):
            variables = self.standardized_data[index]
            if preset == "Observed Value Range":
                if variable not in (None, "", "frame"):
                    texts[2:] = range_text(variables[variable])
            else:
                time = np.asarray(variables["frame"], dtype=float) / fps
                trim = {"Full Recording": 0, "Middle 80%": 0.10, "Middle 50%": 0.25}[preset]
                start, end = np.nanmin(time), np.nanmax(time)
                margin = (end - start) * trim
                texts[:2] = range_text([start + margin, end - margin])
        return {"texts": texts}

    # ============================================
    # Filter
    # ============================================

    def filter(self, index, variable, fps, texts):
        before = copy.deepcopy(self.standardized_data)
        result = self._filter(index, variable, fps, texts)
        if not same_data(before, self.standardized_data):
            self.previous_settings = list(texts)
        self._record_edit(before, index, variable)
        return result

    def _filter(self, index, variable, fps, texts):
        limits = []
        for text, label in zip(texts, ("Time min", "Time max", "Value min", "Value max")):
            value, error = read_limit(text, label)
            if error:
                return {"dialog": ["warning", "Invalid value", error]}
            limits.append(value)
        t_min, t_max, v_min, v_max = limits

        if (t_min is not None and t_max is not None and t_min >= t_max) or (
            v_min is not None and v_max is not None and v_min >= v_max
        ):
            return {"dialog": ["warning", "Invalid range", "Min must be smaller than max."]}

        variables = self.standardized_data[index]

        # No limits entered -> automatic glitch removal
        if all(limit is None for limit in limits):
            values = np.asarray(variables[variable], dtype=float)
            before = int(np.isfinite(values).sum())
            variables[variable] = processing.remove_spikes(values)
            after = int(np.isfinite(variables[variable]).sum())
            message = (f"Filter applied to {readable_name(variable)}: "
                       f"{before - after} point(s) removed.")
            return {"status": message}

        before = int(np.isfinite(np.asarray(variables[variable], dtype=float)).sum())
        cropped = processing.crop_variables(variables, fps, t_min, t_max)
        if len(cropped["frame"]) == 0:
            return {"dialog": ["warning", "Nothing left",
                               "No frames fall inside that time window."]}

        in_window = int(np.isfinite(np.asarray(cropped[variable], dtype=float)).sum())
        cropped[variable] = processing.threshold_values(cropped[variable], v_min, v_max)
        self.standardized_data[index] = cropped
        kept = int(np.isfinite(cropped[variable]).sum())
        message = (f"Filter applied to {readable_name(variable)}: "
                   f"{before - kept} point(s) removed "
                   f"({before - in_window} by time, {in_window - kept} by value).")
        return {"status": message}

    # ============================================
    # Crop and remove points
    # ============================================

    def crop_check(self, index, fps, t_min, t_max):
        t_min_text, t_max_text = f"{t_min:.4f}", f"{t_max:.4f}"
        variables = self.standardized_data[index]
        cropped = processing.crop_variables(
            variables, fps, float(t_min_text), float(t_max_text))
        return {
            "kept": len(cropped["frame"]),
            "total": len(variables["frame"]),
            "t_min": t_min_text,
            "t_max": t_max_text,
        }

    def crop_apply(self, index, variable, fps, t_min_text, t_max_text):
        before = copy.deepcopy(self.standardized_data)
        variables = self.standardized_data[index]
        total = len(variables["frame"])
        cropped = processing.crop_variables(
            variables, fps, float(t_min_text), float(t_max_text))
        kept = len(cropped["frame"])
        self.standardized_data[index] = cropped
        self._record_edit(before, index, variable)
        message = f"Cropped: {total - kept} frame(s) removed."
        return {"status": message}

    def remove_point(self, index, variable, point):
        before = copy.deepcopy(self.standardized_data)
        variables = self.standardized_data[index]
        variables[variable] = processing.remove_bad_point(
            np.asarray(variables[variable], dtype=float), int(point))
        self._record_edit(before, index, variable)
        return {}

    def reset(self, index, variable):
        if not self.original_data:
            return {}
        before = self.standardized_data
        self.standardized_data = copy.deepcopy(self.original_data)
        self._record_edit(before, index, variable)
        return {"status": "Data reset to original import."}

    # ============================================
    # Undo / redo
    # ============================================

    def _record_edit(self, before, index, variable):
        if same_data(before, self.standardized_data):
            return
        self.undo_history.append((before, index, variable))
        self.redo_history.clear()
        self.clear_analysis()

    def undo(self, index, variable, show_raw):
        return self._restore(self.undo_history, self.redo_history, "Undo",
                             index, variable, show_raw)

    def redo(self, index, variable, show_raw):
        return self._restore(self.redo_history, self.undo_history, "Redo",
                             index, variable, show_raw)

    def _restore(self, source, target, name, current_index, current_variable, show_raw):
        if not source:
            return {"done": False}
        data, index, variable = source.pop()
        same_graph = (not show_raw and index == current_index
                      and variable == current_variable)
        target.append((self.standardized_data, index, variable))
        keep_view = same_graph and np.array_equal(
            data[index]["frame"], self.standardized_data[index]["frame"])
        self.standardized_data = data
        self.clear_analysis()
        return {
            "done": True,
            "index": index,
            "variable": variable,
            "same_graph": bool(same_graph),
            "keep_view": bool(keep_view),
            "status": f"{name} done.",
        }

    # ============================================
    # Preparation: fill gaps, convert and detrend, smooth
    # ============================================

    def clear_analysis(self):
        # any change to the data or the parameters makes derived values stale
        self.prepared_data = [{} for _ in self.standardized_data]
        self.preparation_steps = [{} for _ in self.standardized_data]
        self.kinematics_results = []

    def view_name(self, index):
        is_dorsal = self.file_paths[index] == self.view_files.get("dorsal")
        return "dorsal" if is_dorsal else "lateral"

    def calibration(self, index, parameters):
        key = "dorscal" if self.view_name(index) == "dorsal" else "latcal"
        return parameters[key]

    def prepare(self, step, index, variable, parameters, order):
        """Run one stage (1 to 3) on a coordinate; stages must run in order."""
        done = self.preparation_steps[index].get(variable, 0)
        if done != step - 1:
            return {"dialog": ["warning", "Preparation order",
                               "Run Fill Gaps, Convert and Detrend, then "
                               "Standardize and Smooth in order."]}

        dataset = self.standardized_data[index]
        time = np.asarray(dataset["frame"], dtype=float) / parameters["fps"]
        name = readable_name(variable)

        if step == 1:
            values = processing.fill_gaps(dataset[variable], time)
            if np.isfinite(values).sum() < 2:
                return {"dialog": ["warning", "Insufficient data",
                                   "Need at least two valid points to fill gaps."]}
            message = f"Filled interior gaps in {name}."
        elif step == 2:
            values = processing.convert_units(
                self.prepared_data[index][variable],
                self.calibration(index, parameters))
            if variable.endswith("_y"):
                # image y increases downward, physical y upward
                values = -values
            values = processing.detrend_signal(time, values, order)
            message = f"Converted to meters and detrended (order {order})."
        else:
            values = processing.smooth_signal(
                time, processing.mean_center(self.prepared_data[index][variable]))
            message = f"Mean-centered and smoothed {name}."

        self.prepared_data[index][variable] = values
        self.preparation_steps[index][variable] = step
        return {"status": message}

    # ============================================
    # Kinematics and CSV export
    # ============================================

    def calculate(self, parameters):
        results = []
        for index, dataset in enumerate(self.standardized_data):
            # uses the cleaned positions: detrending would erase forward motion
            measurements = kinematics.analyze_tracking(
                dataset, parameters["fps"],
                self.calibration(index, parameters), self.view_name(index))
            results += [
                {"dataset": self.file_names[index], "measurement": name,
                 "value": value, "unit": unit}
                for name, (value, unit) in measurements.items()
            ]
        self.kinematics_results = results
        return {"results": results}

    def results_csv(self):
        return {"filename": "micelab_kinematics.csv",
                "csv": pd.DataFrame(self.kinematics_results).to_csv(index=False)}

    def processed_csv(self, index, fps):
        dataset = self.standardized_data[index]
        output = {"frame": dataset["frame"],
                  "time_s": np.asarray(dataset["frame"], dtype=float) / fps}
        for name, values in dataset.items():
            if name == "frame" or values is None:
                continue
            stage = self.preparation_steps[index].get(name, 0)
            output[name + STAGE_SUFFIXES[stage]] = self.prepared_data[index].get(name, values)
        stem = os.path.splitext(self.file_names[index])[0]
        return {"filename": f"{stem}_processed.csv",
                "csv": pd.DataFrame(output).to_csv(index=False)}


app = App()


def call(method, args_json):
    """Entry point for the page: JSON in, JSON out."""
    args = json.loads(args_json)
    return json.dumps(getattr(app, method)(*args))
