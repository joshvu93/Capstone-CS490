# Browser controller for the web version of MiceLab.
#
# Mirrors the MainWindow logic in gui.py, but without Qt: the page
# (web/app.js) calls these functions through Pyodide and draws the
# results. All data handling still goes through data.py,
# processing.py and kinematics.py, unchanged.

import copy
import json
import os
from collections import deque

import numpy as np

import kinematics
import processing
from data import extract_variables, load_csv_files


HISTORY_LIMIT = 30
UPLOAD_DIR = "/uploads"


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


class App:

    def __init__(self):
        self.view_files = {}
        self.file_paths = []
        self.file_names = []
        self.data = []
        self.standardized_data = []
        self.original_data = []
        self.undo_history = deque(maxlen=HISTORY_LIMIT)
        self.redo_history = deque(maxlen=HISTORY_LIMIT)
        self.previous_settings = None

    # ============================================
    # Import CSV
    # ============================================

    def load(self, view, filename, text):
        folder = os.path.join(UPLOAD_DIR, view)
        os.makedirs(folder, exist_ok=True)
        for old in os.listdir(folder):
            os.remove(os.path.join(folder, old))
        path = os.path.join(folder, os.path.basename(filename) or f"{view}.csv")
        with open(path, "w") as file:
            file.write(text)

        previous = dict(self.view_files)
        self.view_files[view] = path
        paths = [self.view_files[k] for k in ("dorsal", "lateral") if k in self.view_files]

        try:
            data = load_csv_files(paths)
            standardized = [extract_variables(dataset) for dataset in data]
        except Exception as error:
            self.view_files = previous
            return {"error": f"Could not read {os.path.basename(path)}: "
                             f"{type(error).__name__}: {error}"}

        self.file_paths = paths
        self.file_names = [os.path.basename(p) for p in paths]
        self.data = data
        self.standardized_data = standardized
        self.original_data = copy.deepcopy(standardized)
        self.undo_history.clear()
        self.redo_history.clear()
        print(f"Loaded {len(self.data)} CSV file(s).")
        return {"datasets": self.file_names}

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

    def status(self):
        processed = any(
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
        values = variables.get(variable)
        if frames is None or values is None:
            return {"message": "This variable is unavailable"}

        time = np.asarray(frames, dtype=float) / fps
        y = np.asarray(values, dtype=float)
        if time.shape != y.shape:
            return {"message": "X and coordinate lengths differ"}
        if not (np.isfinite(time) & np.isfinite(y)).any():
            return {"message": "No valid numeric data available"}

        removed_x = removed_y = []
        if not show_raw:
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
        elif np.array_equal(self.original_data[index][variable], values, equal_nan=True):
            state = "Raw data, no changes yet"
        else:
            state = "Processed data"

        path = self.file_paths[index]
        view = "Dorsal" if path == self.view_files.get("dorsal") else "Lateral"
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
            "subtitle": f"{view} view  |  {state}",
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
            print(message)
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
        print(message)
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
        print(message)
        return {"status": message}

    def remove_point(self, index, variable, point):
        before = copy.deepcopy(self.standardized_data)
        variables = self.standardized_data[index]
        variables[variable] = processing.remove_bad_point(
            np.asarray(variables[variable], dtype=float), int(point))
        print(f"Removed {variable} point at index {point}.")
        self._record_edit(before, index, variable)
        return {}

    def reset(self, index, variable):
        if not self.original_data:
            return {}
        before = self.standardized_data
        self.standardized_data = copy.deepcopy(self.original_data)
        self._record_edit(before, index, variable)
        print("Data Reset to original import")
        return {"status": "Data reset to original import."}

    # ============================================
    # Undo / redo
    # ============================================

    def _record_edit(self, before, index, variable):
        if same_data(before, self.standardized_data):
            return
        self.undo_history.append((before, index, variable))
        self.redo_history.clear()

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
        return {
            "done": True,
            "index": index,
            "variable": variable,
            "same_graph": bool(same_graph),
            "keep_view": bool(keep_view),
            "status": f"{name} done.",
        }

    # ============================================
    # Kinematics test
    # ============================================

    def kinematics_test(self):
        print("\nKINEMATIC RESULTS")
        print("------------------")
        test_time = kinematics.calculate_time(250, 250)
        print(f"Time test: {test_time}")
        test_mass = kinematics.calculate_virtual_mass(0.00225)
        print(f"Virtual mass test: {test_mass}")
        return {"text": "Kinematic functions connected.\n"
                        f"Time test: {test_time:.2f} s\n"
                        f"Virtual mass test: {test_mass:.4g}"}


app = App()


def call(method, args_json):
    """Entry point for the page: JSON in, JSON out."""
    args = json.loads(args_json)
    return json.dumps(getattr(app, method)(*args))
