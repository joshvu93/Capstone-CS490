# Imports

import os
import copy
from collections import deque
import numpy as np 
import processing 
from plotting import RawDataGraph, GraphToolbar
# Imports

import os
import copy
from collections import deque
import numpy as np
import pandas as pd
import processing 
from plotting import RawDataGraph, GraphToolbar
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QFileDialog,
    QPushButton,
    QLabel,
    QMainWindow,
    QMessageBox,
    QHBoxLayout,
    QScrollArea,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from data import (
    load_csv_files,
    extract_variables,
)
import kinematics

from layout import (
    create_import_section,
    create_parameter_section,
    create_selection_section,
    create_processing_section,
    create_kinematics_section,
    create_export_section,
)

# turns "tail_tip_y" into "Tail Tip Y" for display
def readable_name(variable):
    return variable.replace("_", " ").title().replace("Mtp", "MTP")


# number of data changes that can be undone
HISTORY_LIMIT = 30


def same_data(first, second):
    return len(first) == len(second) and all(
        a.keys() == b.keys()
        and all(np.array_equal(a[name], b[name], equal_nan=True) for name in a)
        for a, b in zip(first, second)
    )


# GUI

class MainWindow(QMainWindow):


    def __init__(self):

        super().__init__()


        # ============================================
        # Window settings
        # ============================================

        self.setWindowTitle(
            "MiceLab"
        )

        self.resize(
            1280,
            780
        )

        # smaller than this and the panels start to overlap the graph
        self.setMinimumSize(1080, 680)


        # styles.qss is a light theme, so don't follow macOS dark mode
        # (setColorScheme needs Qt 6.8 or newer)
        hints = QGuiApplication.styleHints()
        if hasattr(hints, "setColorScheme"):
            hints.setColorScheme(Qt.ColorScheme.Light)


        # ============================================
        # Data storage
        # ============================================

        self.file_paths = []

        self.data = []

        self.standardized_data = []

        self.original_data = []

        # Preparation is non-destructive: cleaning data stays in pixels.
        # Each coordinate can advance independently through the three stages.
        self.prepared_data = []
        self.preparation_steps = []
        self.kinematics_results = {}

        # data editing history: (data, dataset index, variable)
        self.undo_history = deque(maxlen=HISTORY_LIMIT)
        self.redo_history = deque(maxlen=HISTORY_LIMIT)

        # ============================================
        # Main container
        # ============================================

        main_container = QWidget()

        self.setCentralWidget(
            main_container
        )


        main_layout = QHBoxLayout(
            main_container
        )

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        main_layout.addWidget(splitter)


        # ============================================
        # Left sidebar
        # ============================================

        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll_area.setMinimumWidth(290)

        # Use smaller steps for mouse-wheel scrolling
        self.scroll_area.verticalScrollBar().setSingleStep(12)

        sidebar_container = QWidget()
        self.sidebar_layout = QVBoxLayout(sidebar_container)
        self.sidebar_layout.setContentsMargins(0, 0, 4, 0)
        self.scroll_area.setWidget(sidebar_container)


        # ============================================
        # Right workspace
        # ============================================

        workspace_container = QWidget()
        self.workflow_layout = QVBoxLayout(workspace_container)
        self.workflow_layout.setContentsMargins(4, 0, 0, 0)

        splitter.addWidget(self.scroll_area)
        splitter.addWidget(workspace_container)

        # extra width goes to the workspace
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([300, 980])


        # ============================================
        # Import Data
        # ============================================

        import_section = (
            create_import_section()
        )

        self.sidebar_layout.addWidget(
            import_section["section"]
        )

        self.dorsal_button = import_section["dorsal_button"]
        self.dorsal_status = import_section["dorsal_status"]

        self.lateral_button = import_section["lateral_button"]
        self.lateral_status = import_section["lateral_status"]
        

        # ============================================
        # Parameters
        # ============================================

        parameter_section = (
            create_parameter_section()
        )

        self.sidebar_layout.addWidget(
            parameter_section[
                "section"
            ]   
        )


        self.fps_input = (
            parameter_section[
                "fps_input"
            ]
        )

        self.latcal_input = (
            parameter_section[
                "latcal_input"
            ]
        )

        self.dorscal_input = (
            parameter_section[
                "dorscal_input"
            ]
        )

        self.poly1_input = (
            parameter_section[
                "poly1_input"
            ]
        )

        self.poly2_input = (
            parameter_section[
                "poly2_input"
            ]
        )

        self.poly3_input = (
            parameter_section[
                "poly3_input"
            ]
        )

        self.td_input = (
            parameter_section[
                "td_input"
            ]
        )

        self.parameter_button = (
            parameter_section[
                "parameter_button"
            ]
        )


        # keep sidebar sections at the top
        self.sidebar_layout.addStretch()


        self.parameter_status = parameter_section["parameter_status"]


        # ============================================
        # Dataset / Variable Selection
        # ============================================

        selection_section = (
            create_selection_section()
        )

        self.workflow_layout.addWidget(
            selection_section[
                "section"
            ]
        )


        self.dataset_selector = (
            selection_section[
                "dataset_selector"
            ]
        )

       
        self.variable_selector = (
            selection_section[
                "variable_selector"
            ]
        )

        self.raw_view_button = selection_section["raw_view_button"]
        self.processed_view_button = selection_section["processed_view_button"]

        # ============================================
        # Raw Data Graph
        # ============================================

        self.raw_graph = RawDataGraph(self)

        self.graph_toolbar = GraphToolbar(
            self.raw_graph,
            self
        )
        self.remove_points_button = self.graph_toolbar.tool_actions["remove"]
        self.crop_action = self.graph_toolbar.tool_actions["crop"]

        self.workflow_layout.addWidget(
            self.graph_toolbar
        )

        self.mode_hint = QLabel()
        self.mode_hint.hide()
        self.workflow_layout.addWidget(self.mode_hint)

        self.workflow_layout.addWidget(
            self.raw_graph,
            stretch=1
        )

        self.variable_selector.currentIndexChanged.connect(
            self.update_raw_graph
        )

        

        # ============================================
        # Processing
        # ============================================

        processing_section = (
            create_processing_section()
        )

        self.workflow_layout.addWidget(
            processing_section[
                "section"
            ]
        )

        self.t_min_input = processing_section["t_min_input"]
        self.t_max_input = processing_section["t_max_input"]
        self.v_min_input = processing_section["v_min_input"]
        self.v_max_input = processing_section["v_max_input"]

        self.reset_button = processing_section["reset_button"]

        self.filter_button = (
            processing_section[
                "filter_button"
            ]
        )

        self.fill_gap_button = (
            processing_section[
                "fill_gap_button"
            ]
        )

        self.convert_button = (
            processing_section[
                "convert_button"
            ]
        )

        self.smooth_button = (
            processing_section[
                "smooth_button"
            ]
        )


        self.preset_selector = processing_section["preset_selector"]
        self.poly_selector = processing_section["poly_selector"]
        self.previous_settings = None
        self.limit_inputs = (
            self.t_min_input, self.t_max_input,
            self.v_min_input, self.v_max_input,
        )

        # activated also fires when the same preset is picked again
        self.preset_selector.activated.connect(lambda: self.apply_preset())
        for field in self.limit_inputs:
            field.textEdited.connect(self.set_custom_preset)


        # ============================================
        # Kinematics
        # ============================================

        kinematics_section = (
            create_kinematics_section()
        )

        self.workflow_layout.addWidget(
            kinematics_section[
                "section"
            ]
        )


        self.calculate_button = (
            kinematics_section[
                "calculate_button"
            ]
        )

        self.results_label = (
            kinematics_section[
                "results_label"
            ]
        )


        # ============================================
        # Export
        # ============================================

        export_section = (
            create_export_section()
        )

        self.workflow_layout.addWidget(
            export_section[
                "section"
            ]
        )


        self.export_graph_button = (
            export_section[
                "export_graph_button"
            ]
        )


        self.export_data_button = (
            export_section[
                "export_data_button"
            ]
        )

        self.export_results_button = (
            export_section[
                "export_results_button"
            ]
        )


        # ============================================
        # Collapsible panels (one open at a time)
        # ============================================

        toggle_layout = QHBoxLayout()
        self.workflow_layout.insertLayout(
            self.workflow_layout.indexOf(processing_section["section"]) + 1,
            toggle_layout
        )
        self.workflow_layout.insertWidget(
            self.workflow_layout.indexOf(kinematics_section["section"]),
            processing_section["preparation_group"]
        )

        self.panels = []

        for title, panel in (
            ("4. Preparation", processing_section["preparation_group"]),
            ("5. Kinematics", kinematics_section["section"]),
            ("6. Export", export_section["section"]),
        ):
            button = QPushButton("\u25b8 " + title)
            button.setCheckable(True)
            toggle_layout.addWidget(button)
            panel.hide()
            self.panels.append((button, panel))
            button.clicked.connect(
                lambda checked, opened=button: self.toggle_panel(opened)
            )


        # ============================================
        # Status bar
        # ============================================

        self.status_summary = QLabel()
        self.statusBar().addPermanentWidget(self.status_summary)


        # ============================================
        # Connect buttons
        # ============================================

       
        self.dorsal_button.clicked.connect(
            lambda: self.import_view_csv("dorsal")
        )

        self.lateral_button.clicked.connect(
            lambda: self.import_view_csv("lateral")
        )

        self.parameter_button.clicked.connect(
            self.register_parameters
        )

        self.calculate_button.clicked.connect(
            self.calculate_kinematics
        )


        # Dataset selector

        self.dataset_selector.currentIndexChanged.connect(
            self.dataset_changed
        )


        # Processing buttons

        self.filter_button.clicked.connect(
            self.filter_data
        )

        self.reset_button.clicked.connect(
            self.reset_data
        )

        self.raw_graph.mpl_connect(
            "button_press_event",
            self.graph_clicked
        )

        self.fill_gap_button.clicked.connect(
            self.fill_gaps
        )

        self.convert_button.clicked.connect(
            self.convert_detrend
        )

        self.smooth_button.clicked.connect(
            self.standardize_smooth
        )


        self.raw_view_button.toggled.connect(
            lambda: self.update_raw_graph()
        )

        self.graph_toolbar.tool_changed.connect(self.tool_changed)
        self.graph_toolbar.undo_action.triggered.connect(lambda: self.undo())
        self.graph_toolbar.redo_action.triggered.connect(lambda: self.redo())

        escape = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        escape.activated.connect(self.cancel_selection)

        # any parameter edit means it has to be registered again
        for field in (
            self.fps_input, self.latcal_input, self.dorscal_input,
            self.poly1_input, self.poly2_input, self.poly3_input,
            self.td_input,
        ):
            field.valueChanged.connect(self.parameters_changed)


        # preset values depend on the dataset, variable and FPS
        for signal in (
            self.dataset_selector.currentIndexChanged,
            self.variable_selector.currentIndexChanged,
            self.fps_input.valueChanged,
        ):
            signal.connect(lambda: self.refresh_preset())


        # Export buttons

        self.export_graph_button.clicked.connect(
            self.export_graph
        )

        self.export_data_button.clicked.connect(
            self.export_processed_data
        )

        self.export_results_button.clicked.connect(
            self.export_results
        )

        self.update_buttons()
        self.update_status()


    # ============================================
    # Register parameters
    # ============================================

    def register_parameters(self):


        self.fps = (
            self.fps_input.value()
        )

        self.latcal = (
            self.latcal_input.value()
        )

        self.dorscal = (
            self.dorscal_input.value()
        )

        self.poly1 = (
            self.poly1_input.value()
        )

        self.poly2 = (
            self.poly2_input.value()
        )

        self.poly3 = (
            self.poly3_input.value()
        )

        self.td = (
            self.td_input.value()
        )


        # Console confirmation

        print(
            "Parameters registered:"
        )

        print(
            f"FPS: {self.fps}"
        )

        print(
            f"Latcal: {self.latcal}"
        )

        print(
            f"Dorscal: {self.dorscal}"
        )

        print(
            f"Poly 1: {self.poly1}"
        )

        print(
            f"Poly 2: {self.poly2}"
        )

        print(
            f"Poly 3: {self.poly3}"
        )

        print(
            f"Tail Diameter (m): {self.td}"
        )


        self.parameter_status.setText("\u2713 Parameters registered")
        self.set_success(self.parameter_status, True)
        self.update_buttons()
        self.update_status()


    def parameters_changed(self):
        self.parameter_status.setText("Parameters not registered")
        self.set_success(self.parameter_status, False)
        # Calibrations/FPS affect every prepared trace and kinematic result.
        self._clear_analysis()
        self.update_raw_graph()


    def set_success(self, label, success):
        label.setProperty("success", success)

        # re-apply styles.qss after changing the property
        label.style().unpolish(label)
        label.style().polish(label)


    def toggle_panel(self, opened):
        for button, panel in self.panels:
            if button is not opened:
                button.setChecked(False)
            panel.setVisible(button.isChecked())
            arrow = "\u25be" if button.isChecked() else "\u25b8"
            button.setText(arrow + button.text()[1:])


    def update_status(self):
        # A prepared coordinate also counts as processed data.
        processed = any(bool(v) for v in self.prepared_data) or any(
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

        registered = self.parameter_status.text().startswith("\u2713")

        self.status_summary.setText(
            f"Datasets: {len(self.standardized_data)}  |  "
            f"Calibration: {'registered' if registered else 'not registered'}  |  "
            f"Data: {state}"
        )


    # ============================================
    # Enable / disable actions
    # ============================================

    def update_buttons(self):
        has_data = bool(self.standardized_data)
        variable = self.variable_selector.currentData()
        # raw view is read only
        can_edit = (
            has_data
            and variable not in (None, "frame")
            and not self.raw_view_button.isChecked()
        )

        self.dataset_selector.setEnabled(has_data)
        self.variable_selector.setEnabled(has_data)
        self.filter_button.setEnabled(can_edit)
        self.remove_points_button.setEnabled(can_edit)
        self.crop_action.setEnabled(can_edit)
        self.reset_button.setEnabled(has_data)
        self.raw_view_button.setEnabled(has_data)
        self.processed_view_button.setEnabled(has_data)
        self.export_graph_button.setEnabled(
            has_data and variable not in (None, "frame")
        )
        self.graph_toolbar.undo_action.setEnabled(bool(self.undo_history))
        self.graph_toolbar.redo_action.setEnabled(bool(self.redo_history))

        index = self.dataset_selector.currentIndex()
        step = (self.preparation_steps[index].get(variable, 0)
                if 0 <= index < len(self.preparation_steps) else 0)
        registered = self.parameter_status.text().startswith("\u2713")
        self.fill_gap_button.setEnabled(can_edit and step == 0)
        self.convert_button.setEnabled(can_edit and registered and step == 1)
        self.smooth_button.setEnabled(can_edit and step == 2)
        self.calculate_button.setEnabled(has_data and registered)
        self.export_data_button.setEnabled(has_data)
        self.export_results_button.setEnabled(bool(self.kinematics_results))

        self.preset_selector.setEnabled(can_edit)
        for field in self.limit_inputs:
            field.setEnabled(can_edit)

        if not can_edit and self.graph_toolbar.tool in ("crop", "remove"):
            self.graph_toolbar.set_tool("inspect")


    # ============================================
    # Import CSV
    # ============================================

   
    def import_view_csv(self, view):

        # Open file picker for dorsal or lateral data
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            f"Select {view.capitalize()} CSV",
            "",
            "CSV Files (*.csv)"
        )

        # Stop if user cancels
        if not file_path:
            return

        # Remember each selected file
        if not hasattr(self, "view_files"):
            self.view_files = {}

        self.view_files[view] = file_path

        # Update the correct filename label and button
        if view == "dorsal":
            status, button = self.dorsal_status, self.dorsal_button
        else:
            status, button = self.lateral_status, self.lateral_button

        status.setText(
            "\u2713 " + status.fontMetrics().elidedText(
                os.path.basename(file_path),
                Qt.TextElideMode.ElideMiddle,
                210
            )
        )
        status.setToolTip(file_path)
        self.set_success(status, True)
        button.setText(f"Replace {view.capitalize()} CSV")

        # Load available datasets in a fixed order
        self.file_paths = [
            self.view_files[key]
            for key in ("dorsal", "lateral")
            if key in self.view_files
        ]

        # Read CSV files
        self.data = load_csv_files(self.file_paths)

        # Extract tracking variables
        self.standardized_data = [
            extract_variables(dataset)
            for dataset in self.data
        ]
        self.original_data = copy.deepcopy(self.standardized_data)
        self.prepared_data = [{} for _ in self.standardized_data]
        self.preparation_steps = [{} for _ in self.standardized_data]
        self.kinematics_results = {}
        self.results_label.setText("Import data, then calculate kinematics.")
        self.undo_history.clear()
        self.redo_history.clear()
        # Update dataset dropdown
        self.processed_view_button.setChecked(True)
        self.dataset_selector.blockSignals(True)
        self.dataset_selector.clear()

        for path in self.file_paths:
            self.dataset_selector.addItem(
                os.path.basename(path)
            )

        self.dataset_selector.blockSignals(False)

        # Refresh variable selector and graph
        if self.data:
            self.dataset_selector.setCurrentIndex(0)
            self.dataset_changed(0)

        print(
            f"Loaded {len(self.data)} CSV file(s)."
        )


    # ============================================
    # Dataset changed
    # ============================================

    def dataset_changed(
        self,
        index
    ):


        if (
            index < 0
            or
            index >= len(
                self.standardized_data
            )
        ):

            return


        variables = (
            self.standardized_data[
                index
            ]
        )


        # Clear variable selector

        self.variable_selector.clear()


        # Only display variables that exist

        for variable_name, values in variables.items():

            if values is not None:

                self.variable_selector.addItem(
                    readable_name(variable_name),
                    variable_name
                )
        self.update_raw_graph()
    # ============================================
    # Update Raw Data Graph
    # ============================================

    def update_raw_graph(self, index=None,keep_view=False):

        dataset_index = self.dataset_selector.currentIndex()
        variable = self.variable_selector.currentData()

        self.update_buttons()
        self.update_status()

        if not (0 <= dataset_index < len(self.standardized_data)):
            return

        # a new graph gets a new view history, point edits keep it
        if not keep_view:
            self.graph_toolbar.update()

        variables = self.standardized_data[dataset_index]

        show_raw = self.raw_view_button.isChecked()
        prepared = (not show_raw and dataset_index < len(self.prepared_data)
                    and variable in self.prepared_data[dataset_index])
        if show_raw:
            variables = self.original_data[dataset_index]

        if not variable or variable == "frame":
            self.raw_graph.show_message(
                "Select a tracking coordinate"
            )
            return

        frames = variables.get("frame")
        values = (self.prepared_data[dataset_index][variable]
                  if prepared else variables.get(variable))

        if frames is None or values is None:
            self.raw_graph.show_message(
                "This variable is unavailable"
            )
            return

        dataset_name = self.dataset_selector.currentText()

        #time axis so filter limits match R work flow 

        time = np.asarray(frames, dtype=float)/self.fps_input.value()

        #work out which points were removed compared with the import 

        removed_x = removed_y = None 

        if not show_raw and not prepared and dataset_index < len(self.original_data):
            original = self.original_data[dataset_index]
            if original.get(variable) is not None:
                keep = np.isin(
                    np.asarray(original["frame"]),
                    np.asarray(frames)
                )
                orig_values = np.asarray(
                    original[variable],
                    dtype=float
                )[keep]
                if orig_values.shape == time.shape:
                    removed = (
                        np.isfinite(orig_values)
                        & ~np.isfinite(np.asarray(values,dtype=float))
                    )
                    removed_x = time[removed]
                    removed_y = orig_values[removed]
        if show_raw:
            state = "Raw data, as imported"
        elif prepared:
            state = ("Prepared data (stage "
                     f"{self.preparation_steps[dataset_index][variable]}/3)")
        elif np.array_equal(
            self.original_data[dataset_index][variable], values, equal_nan=True
        ):
            state = "Raw data, no changes yet"
        else:
            state = "Processed data"

        path = self.file_paths[dataset_index]
        view = "Dorsal" if path == self.view_files.get("dorsal") else "Lateral"

        name = readable_name(variable)

        self.raw_graph.plot_data(
            time, values, name, dataset_name, x_label="Time (s)", keep_view=keep_view, removed_x =removed_x, removed_y =removed_y,
            title=name,
            subtitle=f"{view} view  |  {state}",
            frames=frames,
            units=("meters" if prepared and
                   self.preparation_steps[dataset_index][variable] >= 2 else "pixels")
        )

        # redrawing removes the crop selector, so put it back
        if self.graph_toolbar.tool == "crop":
            self.raw_graph.start_crop(self.crop_selected)


    # ============================================
    # Cleaning presets
    # ============================================

    def set_custom_preset(self):
        self.preset_selector.setCurrentText("Custom")

    def refresh_preset(self):
        # Custom, No Filter and Previous Settings don't depend on the data
        if self.preset_selector.currentText() not in (
            "Custom", "No Filter", "Use Previous Settings"
        ):
            self.apply_preset()

    def apply_preset(self):
        preset = self.preset_selector.currentText()

        if preset == "Custom":
            return

        texts = ["", "", "", ""]
        index = self.dataset_selector.currentIndex()
        variable = self.variable_selector.currentData()

        if preset == "Use Previous Settings":
            if self.previous_settings is None:
                self.statusBar().showMessage("No previous filter settings yet.", 8000)
                return
            texts = self.previous_settings

        elif preset != "No Filter" and 0 <= index < len(self.standardized_data):
            variables = self.standardized_data[index]

            if preset == "Observed Value Range":
                if variable not in (None, "frame"):
                    texts[2:] = self._range_text(variables[variable])
            else:
                time = np.asarray(variables["frame"], dtype=float) / self.fps_input.value()
                # share of the recording trimmed from each end
                trim = {"Full Recording": 0, "Middle 80%": 0.10, "Middle 50%": 0.25}[preset]
                start, end = np.nanmin(time), np.nanmax(time)
                margin = (end - start) * trim
                texts[:2] = self._range_text([start + margin, end - margin])

        for field, text in zip(self.limit_inputs, texts):
            field.setText(text)

    def _range_text(self, values):
        values = np.asarray(values, dtype=float)
        values = values[np.isfinite(values)]
        if values.size == 0:
            return ["", ""]
        # round outwards so the end points are not filtered out
        low = np.floor(values.min() * 10000) / 10000
        high = np.ceil(values.max() * 10000) / 10000
        return [f"{low:.4f}", f"{high:.4f}"]


    # ============================================
    # Processing placeholders
    # ============================================

    def filter_data(self):
        print ("Filter data clicked.")

        before = copy.deepcopy(self.standardized_data)

        try: 
            self._filter_data_impl()
            if not same_data(before, self.standardized_data):
                self.previous_settings = [field.text() for field in self.limit_inputs]
            self._record_edit(before)
        except Exception as error: 
            import traceback
            traceback.print_exc()
            QMessageBox.critical(
                self,
                "Filter error",
                f"{type(error).__name__}:{error}"
            )
    def _filter_data_impl(self):

        index, variable = self._current_selection()

        if index is None:
            return

        ok1, t_min = self._read_limit(self.t_min_input, "Time min")
        ok2, t_max = self._read_limit(self.t_max_input, "Time max")
        ok3, v_min = self._read_limit(self.v_min_input, "Value min")
        ok4, v_max = self._read_limit(self.v_max_input, "Value max")

        if not (ok1 and ok2 and ok3 and ok4):
            return

        if (
            t_min is not None and t_max is not None and t_min >= t_max
        ) or (
            v_min is not None and v_max is not None and v_min >= v_max
        ):
            QMessageBox.warning(
                self,
                "Invalid range",
                "Min must be smaller than max."
            )
            return

        variables = self.standardized_data[index]

        # No limits entered -> automatic glitch removal in one click
        if (
            t_min is None and t_max is None
            and v_min is None and v_max is None
        ):

            values = np.asarray(variables[variable], dtype=float)

            before = int(np.isfinite(values).sum())

            variables[variable] = processing.remove_spikes(values)

            after = int(np.isfinite(variables[variable]).sum())

            message = (
                f"Filter applied to {readable_name(variable)}: "
                f"{before - after} point(s) removed."
            )

            print(message)
            self.statusBar().showMessage(message, 8000)

            self.update_raw_graph()

            return

        fps = self.fps_input.value()

        before = int(np.isfinite(np.asarray(variables[variable], dtype=float)).sum())

        # 1. Crop every variable to the time window
        cropped = processing.crop_variables(
            variables,
            fps,
            t_min,
            t_max
        )

        if len(cropped["frame"]) == 0:

            QMessageBox.warning(
                self,
                "Nothing left",
                "No frames fall inside that time window."
            )

            return

        in_window = int(np.isfinite(np.asarray(cropped[variable], dtype=float)).sum())

        # 2. Out-of-range values in the selected variable -> NaN
        cropped[variable] = processing.threshold_values(
            cropped[variable],
            v_min,
            v_max
        )

        self.standardized_data[index] = cropped

        kept = int(np.isfinite(cropped[variable]).sum())

        message = (
            f"Filter applied to {readable_name(variable)}: "
            f"{before - kept} point(s) removed "
            f"({before - in_window} by time, {in_window - kept} by value)."
        )

        print(message)
        self.statusBar().showMessage(message, 8000)

        self.update_raw_graph()
          

    def _read_limit (self, line_edit, label):
        text =line_edit.text().strip()

        if not text:
            return True, None
        try: 
            return True, float(text)
        except ValueError:
            QMessageBox.warning(
                self,
                "Invalid value",
                f"{label} must be a number"
            )
            return False, None
    def _current_selection(self):

        #return data, index, variable or none
        index = self.dataset_selector.currentIndex()
        variable = self.variable_selector.currentData()

        if not (0 <= index <len(self.standardized_data)):
            QMessageBox.information(
                self,
                "No data",
                "Import a CSV file first."
            )

            return None, None
        if not variable or variable == "frame":

            QMessageBox.information(
                self,
                "Select a variable",
                "Select a tracking coordinate to filter."
            )

            return None, None

        return index, variable
    
    def graph_clicked(self, event):
        # only active when "Remove Bad Points" is toggled on
        if not self.remove_points_button.isChecked():
            return

        if event.inaxes is not self.raw_graph.axes or event.button != 1:
            return

        index, variable = self._current_selection()
        if index is None:
            return

        point = self.raw_graph.nearest_point(event)
        if point is None:
            return

        before = copy.deepcopy(self.standardized_data)
        variables = self.standardized_data[index]

        variables[variable] = processing.remove_bad_point(
            variables[variable],
            point
        )

        print(f"Removed {variable} point at index {point}.")
        self.update_raw_graph(keep_view=True)
        self._record_edit(before)

    # ============================================
    # Graph modes and cropping
    # ============================================

    def tool_changed(self, tool):
        hint = {
            "crop": "Drag across the graph to choose a time range. Esc to cancel.",
            "remove": "Click a point on the graph to remove it. Esc to stop.",
        }.get(tool)
        self.mode_hint.setText(hint or "")
        self.mode_hint.setVisible(hint is not None)
        if tool == "crop":
            self.raw_graph.start_crop(self.crop_selected)

    def cancel_selection(self):
        # first cancel a drag, otherwise leave the current mode
        if not self.graph_toolbar.cancel_drag():
            self.graph_toolbar.set_tool("inspect")

    def crop_selected(self, t_min, t_max):
        if t_max <= t_min:
            return
        # open the dialog after matplotlib has finished the mouse release
        span = self.raw_graph.span
        QTimer.singleShot(0, lambda: self.confirm_crop(span, t_min, t_max))

    def confirm_crop(self, span, t_min, t_max):
        # cancelled or redrawn in the meantime
        if span is None or span is not self.raw_graph.span:
            return

        index, variable = self._current_selection()
        if index is None:
            return

        old_text = (self.t_min_input.text(), self.t_max_input.text())
        self.t_min_input.setText(f"{t_min:.4f}")
        self.t_max_input.setText(f"{t_max:.4f}")

        variables = self.standardized_data[index]
        cropped = processing.crop_variables(
            variables,
            self.fps_input.value(),
            float(self.t_min_input.text()),
            float(self.t_max_input.text())
        )
        kept = len(cropped["frame"])
        total = len(variables["frame"])

        confirmed = False
        if kept == 0:
            QMessageBox.warning(
                self,
                "Nothing left",
                "No frames fall inside that time window."
            )
        elif kept == total:
            self.statusBar().showMessage("Selection covers all frames, nothing to crop.", 8000)
        else:
            confirmed = QMessageBox.question(
                self,
                "Crop data",
                f"Crop all variables in this dataset to "
                f"{self.t_min_input.text()} - {self.t_max_input.text()} s?\n"
                f"{kept} of {total} frames will be kept."
            ) == QMessageBox.StandardButton.Yes

        if not confirmed:
            self.t_min_input.setText(old_text[0])
            self.t_max_input.setText(old_text[1])
            if self.graph_toolbar.tool == "crop":
                self.raw_graph.start_crop(self.crop_selected)
            return

        self.set_custom_preset()
        before = copy.deepcopy(self.standardized_data)
        self.standardized_data[index] = cropped
        self.graph_toolbar.set_tool("inspect")
        self.update_raw_graph()
        self._record_edit(before)

        message = f"Cropped: {total - kept} frame(s) removed."
        print(message)
        self.statusBar().showMessage(message, 8000)

    # ============================================
    # Undo / redo
    # ============================================

    def _history_entry(self, data):
        return (
            data,
            self.dataset_selector.currentIndex(),
            self.variable_selector.currentData()
        )

    def _record_edit(self, before):
        # Skip actions that changed nothing. Any real edit invalidates prior
        # preparation/kinematics so exports cannot use outdated coordinates.
        if same_data(before, self.standardized_data):
            return
        self.undo_history.append(self._history_entry(before))
        self.redo_history.clear()
        self._clear_analysis()
        self.update_raw_graph(keep_view=True)

    def undo(self):
        self._restore(self.undo_history, self.redo_history, "Undo")

    def redo(self):
        self._restore(self.redo_history, self.undo_history, "Redo")

    def _restore(self, source, target, name):
        if not source:
            return
        data, index, variable = source.pop()

        # show the dataset and variable that the change was made on
        same_graph = (
            not self.raw_view_button.isChecked()
            and index == self.dataset_selector.currentIndex()
            and variable == self.variable_selector.currentData()
        )
        target.append((self.standardized_data, index, variable))

        # keep the zoom when only point values change
        keep_view = same_graph and np.array_equal(
            data[index]["frame"], self.standardized_data[index]["frame"]
        )
        self.standardized_data = data
        self._clear_analysis()

        if not same_graph:
            self.processed_view_button.setChecked(True)
            self.dataset_selector.blockSignals(True)
            self.variable_selector.blockSignals(True)
            self.dataset_selector.setCurrentIndex(index)
            self.variable_selector.setCurrentIndex(
                self.variable_selector.findData(variable)
            )
            self.dataset_selector.blockSignals(False)
            self.variable_selector.blockSignals(False)

        self.update_raw_graph(keep_view=keep_view)
        self.statusBar().showMessage(f"{name} done.", 4000)

    def reset_data (self):
        if not self.original_data:
            return
        before = self.standardized_data
        self.standardized_data = copy.deepcopy(
            self.original_data
        )
        self.update_raw_graph()
        self._record_edit(before)
        print(
            "Data Reset to original import"
        )
        self.statusBar().showMessage("Data reset to original import.", 8000)
    def _clear_analysis(self):
        # The cleaned data is the source of truth; derived traces can be rebuilt.
        self.prepared_data = [{} for _ in self.standardized_data]
        self.preparation_steps = [{} for _ in self.standardized_data]
        self.kinematics_results = {}
        self.results_label.setText("Calculate kinematics to see results.")

    def _preparation_selection(self, required_step):
        index, variable = self._current_selection()
        if index is None:
            return None, None
        if self.raw_view_button.isChecked():
            QMessageBox.information(self, "Raw view", "Switch to Processed view first.")
            return None, None
        if self.preparation_steps[index].get(variable, 0) != required_step:
            QMessageBox.information(self, "Preparation order",
                                    "Run Fill Gaps, Convert and Detrend, then Standardize and Smooth in order.")
            return None, None
        return index, variable

    def _save_preparation(self, index, variable, values, step, message):
        self.prepared_data[index][variable] = values
        self.preparation_steps[index][variable] = step
        self.update_raw_graph()
        self.statusBar().showMessage(message, 8000)

    def fill_gaps(self):
        index, variable = self._preparation_selection(0)
        if index is None:
            return
        dataset = self.standardized_data[index]
        time = np.asarray(dataset["frame"], dtype=float) / self.fps_input.value()
        values = processing.fill_gaps(dataset[variable], time)
        if np.isfinite(values).sum() < 2:
            QMessageBox.warning(self, "Insufficient data", "Need at least two valid points to fill gaps.")
            return
        self._save_preparation(index, variable, values, 1,
                               f"Filled interior gaps in {readable_name(variable)}.")

    def convert_detrend(self):
        index, variable = self._preparation_selection(1)
        if index is None:
            return
        if not self.parameter_status.text().startswith("\u2713"):
            QMessageBox.warning(self, "Calibration", "Register parameters first.")
            return

        # The camera determines the meter-per-pixel factor.
        is_dorsal = self.file_paths[index] == self.view_files.get("dorsal")
        calibration = self.dorscal if is_dorsal else self.latcal
        if calibration <= 0:
            QMessageBox.warning(self, "Calibration", "Calibration must be greater than zero.")
            return
        orders = (self.poly1, self.poly2, self.poly3)
        order = orders[self.poly_selector.currentIndex()]
        dataset = self.standardized_data[index]
        time = np.asarray(dataset["frame"], dtype=float) / self.fps
        values = processing.convert_units(self.prepared_data[index][variable], calibration)
        if variable.endswith("_y"):
            # Image Y increases downward; physical Y is positive upward.
            values = -values
        values = processing.detrend_signal(time, values, order)
        self._save_preparation(index, variable, values, 2,
                               f"Converted to meters and detrended (order {order}).")

    def standardize_smooth(self):
        index, variable = self._preparation_selection(2)
        if index is None:
            return
        dataset = self.standardized_data[index]
        time = np.asarray(dataset["frame"], dtype=float) / self.fps_input.value()
        values = self.prepared_data[index][variable]
        values = processing.smooth_signal(time, processing.mean_center(values))
        self._save_preparation(index, variable, values, 3,
                               f"Mean-centered and smoothed {readable_name(variable)}.")

    # ============================================
    # Calculate Kinematics
    # ============================================

    def calculate_kinematics(self):
        if not self.parameter_status.text().startswith("\u2713"):
            QMessageBox.warning(self, "Calibration", "Register parameters first.")
            return
        results = {}
        for index, dataset in enumerate(self.standardized_data):
            path = self.file_paths[index]
            view = "dorsal" if path == self.view_files.get("dorsal") else "lateral"
            calibration = self.dorscal if view == "dorsal" else self.latcal
            if calibration <= 0:
                QMessageBox.warning(self, "Calibration", "Calibration must be greater than zero.")
                return
            # Use cleaned absolute positions for velocity; detrending would
            # incorrectly erase forward motion. Missing gaps are filled in
            # the analysis function without altering the raw/cleaned data.
            measurements = kinematics.analyze_tracking(dataset, self.fps,
                                                       calibration, view)
            if measurements:
                results[os.path.basename(path)] = measurements

        self.kinematics_results = results
        if not results:
            QMessageBox.warning(self, "No results",
                                "Insufficient valid tracking points to calculate kinematics.")
            self.results_label.setText("No usable kinematic measurements.")
        else:
            count = sum(len(values) for values in results.values())
            self.results_label.setText(
                f"{count} measurements calculated from {len(results)} dataset(s)."
            )
            self.results_label.setToolTip("\n".join(
                f"{name} / {key}: {value:.5g} {unit}"
                for name, values in results.items()
                for key, (value, unit) in values.items()
            ))
            self.statusBar().showMessage("Kinematic results ready for export.", 8000)
        self.update_buttons()


    # ============================================
    # Export
    # ============================================

    def export_graph(self):

        file_path, selected_filter = QFileDialog.getSaveFileName(
            self,
            "Export Graph",
            "micelab_graph.png",
            "PNG Image (*.png);;PDF Document (*.pdf);;SVG Image (*.svg)"
        )

        if not file_path:
            return

        extensions = {
            "PNG Image (*.png)": ".png",
            "PDF Document (*.pdf)": ".pdf",
            "SVG Image (*.svg)": ".svg",
        }
        if not os.path.splitext(file_path)[1]:
            file_path += extensions.get(selected_filter, ".png")

        try:
            self.raw_graph.figure.savefig(
                file_path,
                dpi=300,
                bbox_inches="tight"
            )
        except (OSError, ValueError) as error:
            QMessageBox.critical(
                self,
                "Export Failed",
                f"The graph could not be exported:\n{error}"
            )
            return

        self.statusBar().showMessage(
            f"Graph exported to {file_path}",
            5000
        )

    def export_processed_data(self):
        index = self.dataset_selector.currentIndex()
        if not (0 <= index < len(self.standardized_data)):
            return
        suggested = os.path.splitext(os.path.basename(self.file_paths[index]))[0] + "_processed.csv"
        path, _ = QFileDialog.getSaveFileName(self, "Export Processed CSV",
                                              suggested, "CSV Files (*.csv)")
        if not path:
            return
        if not path.lower().endswith(".csv"):
            path += ".csv"

        dataset = self.standardized_data[index]
        output = {"frame": dataset["frame"],
                  "time_s": np.asarray(dataset["frame"], dtype=float) / self.fps_input.value()}
        for name, values in dataset.items():
            if name == "frame" or values is None:
                continue
            stage = self.preparation_steps[index].get(name, 0)
            if stage == 0:
                suffix = "_px"
            elif stage == 1:
                suffix = "_px_gaps_filled"
            elif stage == 2:
                suffix = "_m_detrended"
            else:
                suffix = "_m_smoothed"
            output[name + suffix] = self.prepared_data[index].get(name, values)
        try:
            pd.DataFrame(output).to_csv(path, index=False)
        except (OSError, ValueError) as error:
            QMessageBox.critical(self, "Export Failed", str(error))
            return
        self.statusBar().showMessage(f"Processed CSV exported: {path}", 8000)

    def export_results(self):
        if not self.kinematics_results:
            QMessageBox.information(self, "No results", "Calculate kinematics first.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export Kinematic Results",
                                              "micelab_kinematics.csv", "CSV Files (*.csv)")
        if not path:
            return
        if not path.lower().endswith(".csv"):
            path += ".csv"
        rows = [
            {"dataset": dataset, "measurement": metric, "value": value, "unit": unit}
            for dataset, metrics in self.kinematics_results.items()
            for metric, (value, unit) in metrics.items()
        ]
        try:
            pd.DataFrame(rows).to_csv(path, index=False)
        except (OSError, ValueError) as error:
            QMessageBox.critical(self, "Export Failed", str(error))
            return
        self.statusBar().showMessage(f"Kinematic results exported: {path}", 8000)