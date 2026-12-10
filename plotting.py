import numpy as np
from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QKeySequence, QPainter, QPixmap
from matplotlib.figure import Figure
from matplotlib.widgets import SpanSelector
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.backends.backend_qtagg import NavigationToolbar2QT


class RawDataGraph(FigureCanvasQTAgg):
    def __init__(self, parent=None):
        self.figure = Figure(figsize=(10, 5), dpi=100, layout="tight")
        self.axes = self.figure.add_subplot(111)
        super().__init__(self.figure)
        self.setParent(parent)
        self.setMinimumHeight(200)

        # hover inspection and crop selection
        self.hover_enabled = True
        self.hover_artists = ()
        self.background = None
        self.span = None
        self.mpl_connect("draw_event", self._save_background)
        self.mpl_connect("resize_event", self._drop_background)
        self.mpl_connect("motion_notify_event", self.hover)
        self.mpl_connect("figure_leave_event", self.hide_hover)
        self.mpl_connect("button_press_event", self.hide_hover)

        self.show_message("Import CSV files to display data")

    def show_message(self, message):
        self.stop_crop()
        self.current_x = None 
        self.current_y = None 
        self.current_frames = None
        self.full_limits = None
        self.hover_artists = ()
        self.background = None
        self.axes.clear()
        self.axes.text(
            0.5, 0.5, message,
            ha="center", va="center",
            transform=self.axes.transAxes
        )
        self.axes.set_axis_off()
        self.draw_idle()


    def plot_data(
            self, 
            x_values,
            values, 
            variable, 
            dataset,
            x_label="Frame",
            keep_view =False,
            removed_x=None, 
            removed_y=None,
            title=None,
            subtitle=None,
            frames=None,
            units="pixels"
            ):
        x = np.asarray(x_values, dtype=float)
        y = np.asarray(values, dtype=float)
        if x.shape != y.shape:
            self.show_message("X and coordinate lengths differ")
            return 
        
        valid = np.isfinite(x) & np.isfinite(y)

        if not valid.any():
            self.show_message("No valid numeric data available")
            return 
        # remove zoom so when removing a point it doesn't reset the view 
        old_limits = None 
        if keep_view and self.axes.axison: 
            old_limits = (self.axes.get_xlim(),self.axes.get_ylim())
        self.stop_crop()
        #stored for click to remove
        self.current_x = x
        self.current_y = y
        self.current_frames = x if frames is None else np.asarray(frames)
        self.current_name = variable
        self.current_units = units  # Keep hover units aligned with the Y axis.
        self.background = None

        self.axes.clear()
        self.axes.set_axis_on()
        self.axes.plot(x,y,linewidth =1.2)

       #turning points removed red 
        if removed_x is not None and len (removed_x )>0:
            self.axes.plot(
                removed_x, removed_y,
                linestyle="none", marker= "x",
                color = "red" , markersize=6,
                label="Removed"
            )
            self.axes.legend(loc="upper left")
        self.axes.set_title(title or variable, fontsize=13, fontweight="bold", pad=20)
        if subtitle:
            self.axes.text(
                0.5, 1.02, subtitle,
                ha="center", va="bottom", fontsize=9, color="#555555",
                transform=self.axes.transAxes
            )
        self.axes.grid(True, color="#dddddd", linewidth=0.8)
        self.axes.set_xlabel(x_label)
        self.axes.set_ylabel(f"{variable} ({units})")
        # remembered for Fit Graph
        self.full_limits = (self.axes.get_xlim(), self.axes.get_ylim())
        self._create_hover_artists()
        self.set_limits(*(old_limits or self.full_limits))
        self.draw_idle()

    def set_limits(self, x_limits, y_limits):
        self.axes.set_xlim(x_limits)
        self.axes.set_ylim(y_limits)

    # ============================================
    # Hover inspection (blitted, no full redraws)
    # ============================================

    def _create_hover_artists(self):
        x, y = np.mean(self.full_limits[0]), np.mean(self.full_limits[1])
        line_style = dict(color="#888888", linewidth=0.6, linestyle="--")
        vertical = self.axes.axvline(x, **line_style)
        horizontal = self.axes.axhline(y, **line_style)
        marker, = self.axes.plot(
            [x], [y], linestyle="none", marker="o", markersize=7,
            markerfacecolor="white", markeredgecolor="#376A92",
            markeredgewidth=1.8
        )
        label = self.axes.annotate(
            "", (x, y), xytext=(10, 10), textcoords="offset points", fontsize=8.5,
            bbox=dict(boxstyle="round", fc="white", ec="#376A92"), zorder=10
        )
        label.set_in_layout(False)
        self.hover_artists = (vertical, horizontal, marker, label)
        # hidden except while being blitted, so they never end up in saved images
        for artist in self.hover_artists:
            artist.set_animated(True)
            artist.set_visible(False)

    def _save_background(self, event):
        if not self.is_saving():
            self.background = self.copy_from_bbox(self.figure.bbox)

    def _drop_background(self, event):
        self.background = None

    def hide_hover(self, event=None):
        if self.background is not None:
            self.restore_region(self.background)
            self.blit(self.figure.bbox)

    def hover(self, event):
        if not self.hover_enabled or self.background is None or not self.hover_artists:
            return

        index = None
        # a held button means the user is dragging
        if event.inaxes is self.axes and event.button is None:
            index = self.nearest_point(event, max_pixels=40)

        if index is None:
            self.hide_hover()
            return

        x, y = self.current_x[index], self.current_y[index]
        vertical, horizontal, marker, label = self.hover_artists
        vertical.set_xdata([x, x])
        horizontal.set_ydata([y, y])
        marker.set_data([x], [y])
        label.xy = (x, y)
        label.set_text(
            f"Time: {x:.3f} s\n"
            f"{self.current_name}: {y:.4g} {self.current_units}\n"
            f"Frame: {int(self.current_frames[index])}"
        )

        # keep the label inside the graph
        right = event.x > self.axes.bbox.x0 + self.axes.bbox.width / 2
        top = event.y > self.axes.bbox.y0 + self.axes.bbox.height / 2
        label.set_position((-10 if right else 10, -10 if top else 10))
        label.set_horizontalalignment("right" if right else "left")
        label.set_verticalalignment("top" if top else "bottom")

        self.restore_region(self.background)
        for artist in self.hover_artists:
            artist.set_visible(True)
            self.axes.draw_artist(artist)
            artist.set_visible(False)
        self.blit(self.figure.bbox)

    # ============================================
    # Crop selection
    # ============================================

    def start_crop(self, on_select):
        self.stop_crop()
        if not self.axes.axison:
            return
        limits = (self.axes.get_xlim(), self.axes.get_ylim())
        self.span = SpanSelector(
            self.axes, on_select, "horizontal", useblit=True,
            interactive=True, button=1,
            props=dict(facecolor="#376A92", alpha=0.2)
        )
        self.set_limits(*limits)
        self.draw_idle()

    def stop_crop(self):
        if self.span is None:
            return
        self.span.set_active(False)
        self.span.disconnect_events()
        for artist in self.span.artists:
            artist.remove()
        self.span = None
        self.draw_idle()

    def nearest_point(self, event, max_pixels=20 ):
        """ Index of the plotted point closest to a mouse event, or None """
        x = getattr(self, "current_x", None)
        y = getattr(self, "current_y", None)

        if x is None or y is None or event.x is None:
            return None
        
        # only points inside the current view can be picked
        x_low, x_high = sorted(self.axes.get_xlim())
        y_low, y_high = sorted(self.axes.get_ylim())
        valid = np.flatnonzero(
            (x >= x_low) & (x <= x_high) & (y >= y_low) & (y <= y_high)
        )
        if valid.size == 0:
            return None 
        screen = self.axes.transData.transform(
            np.column_stack((x[valid],y[valid]))
        )
        distances = np.hypot(
            screen[:,0]-event.x,
            screen[:,1] - event.y
        )
        closest =int (np.argmin (distances))
        if distances[closest] > max_pixels:
            return None 
        return int(valid [closest])

# draw a text symbol as a toolbar icon
def symbol_icon(symbol):
    pixmap = QPixmap(40, 40)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setPen(QColor("#222222"))
    font = QFont()
    font.setPixelSize(40)
    font.setBold(True)
    painter.setFont(font)
    painter.drawText(pixmap.rect(), Qt.AlignmentFlag.AlignCenter, symbol)
    painter.end()
    return QIcon(pixmap)


class GraphToolbar(NavigationToolbar2QT):
    """ Matplotlib toolbar with exclusive modes: inspect, pan, zoom, crop, remove """

    # don't create the default buttons
    toolitems = ()
    tool_changed = Signal(str)

    def __init__(self, canvas, parent=None):
        super().__init__(canvas, parent, coordinates=False)
        self.setObjectName("graph_toolbar")
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        self.setIconSize(QSize(18, 18))
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)
        self.tool = "inspect"

        # wheel steps are grouped into one entry in the view history
        self.wheel_timer = QTimer(self)
        self.wheel_timer.setSingleShot(True)
        self.wheel_timer.setInterval(300)
        self.wheel_timer.timeout.connect(self.push_current)
        canvas.mpl_connect("scroll_event", self.wheel_zoom)

        self.tool_actions = {}
        for tool, text, tooltip, icon in (
            ("inspect", "Inspect", "Inspect points (hover over the graph)", symbol_icon("\u2316")),
            ("pan", "Pan", "Pan: click and drag", self._icon("move.png")),
            ("zoom", "Zoom", "Zoom: drag a rectangle", self._icon("zoom_to_rect.png")),
            ("crop", "Crop", "Crop: drag across a time range", symbol_icon("\u2702")),
            ("remove", "Remove", "Remove Bad Points: click a point", symbol_icon("\u2715")),
        ):
            action = self._add(text, tooltip, icon)
            action.setCheckable(True)
            action.triggered.connect(
                lambda checked, name=tool: self.set_tool(name if checked else "inspect")
            )
            self.tool_actions[tool] = action
        self.tool_actions["inspect"].setChecked(True)

        self.addSeparator()
        self.undo_action = self._add("Undo", "Undo data change", symbol_icon("\u21b6"))
        self.undo_action.setShortcuts(QKeySequence.StandardKey.Undo)
        self.redo_action = self._add("Redo", "Redo data change", symbol_icon("\u21b7"))
        self.redo_action.setShortcuts(QKeySequence.StandardKey.Redo)
        for action in (self.undo_action, self.redo_action):
            shortcut = action.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
            action.setToolTip(f"{action.toolTip()} ({shortcut})")

        # view history is separate from the data history above
        self.addSeparator()
        for name, text, tooltip, icon, slot in (
            ("back", "Back", "Previous view", "back.png", self.back),
            ("forward", "Forward", "Next view", "forward.png", self.forward),
            ("fit", "Fit", "Fit Graph: show all data", "home.png", self.fit_graph),
            ("save", "Save", "Save Graph as an image", "filesave.png", self.save_figure),
        ):
            action = self._add(text, tooltip, self._icon(icon))
            action.triggered.connect(lambda checked, run=slot: run())
            self._actions[name] = action
        self.set_history_buttons()

    def _add(self, text, tooltip, icon):
        action = QAction(icon, text, self)
        action.setToolTip(tooltip)
        self.addAction(action)
        return action

    def set_tool(self, tool):
        self.cancel_drag()
        # switch off whichever matplotlib mode is on
        if self.mode.name == "PAN":
            super().pan()
        elif self.mode.name == "ZOOM":
            super().zoom()
        self.canvas.stop_crop()
        self.canvas.hide_hover()

        self.tool = tool
        if tool == "pan":
            super().pan()
        elif tool == "zoom":
            super().zoom()
        self.canvas.hover_enabled = tool in ("inspect", "remove")
        self._update_buttons_checked()
        self.tool_changed.emit(tool)

    def _update_buttons_checked(self):
        # matplotlib calls this after pan() and zoom()
        for name, action in getattr(self, "tool_actions", {}).items():
            action.setChecked(name == self.tool)

    def cancel_drag(self):
        """ Abort a pan or zoom drag in progress. True if there was one """
        if self._zoom_info is not None:
            self.canvas.mpl_disconnect(self._zoom_info.cid)
            self.remove_rubberband()
            self._zoom_info = None
            return True
        if self._pan_info is not None:
            self.canvas.mpl_disconnect(self._pan_info.cid)
            self._id_drag = self.canvas.mpl_connect("motion_notify_event", self.mouse_move)
            for axes in self._pan_info.axes:
                axes.end_pan()
            self._pan_info = None
            self._update_view()
            self.canvas.draw_idle()
            return True
        return False

    def wheel_zoom(self, event):
        axes = self.canvas.axes
        if event.inaxes is not axes or not axes.axison:
            return
        if self._pan_info is not None or self._zoom_info is not None:
            return
        if self._nav_stack() is None:
            self.push_current()

        # scroll up zooms in, keeping the point under the cursor fixed
        scale = 1.2 ** -max(-3, min(3, event.step))
        limits = []
        for (low, high), center in (
            (axes.get_xlim(), event.xdata),
            (axes.get_ylim(), event.ydata),
        ):
            new = (center + (low - center) * scale, center + (high - center) * scale)
            if abs(new[1] - new[0]) < 1e-6:
                return
            limits.append(new)

        self.canvas.hide_hover()
        self.canvas.background = None
        self.canvas.set_limits(*limits)
        self.canvas.draw_idle()
        self.wheel_timer.start()

    def _finish_wheel_zoom(self):
        if self.wheel_timer.isActive():
            self.wheel_timer.stop()
            self.push_current()

    def back(self, *args):
        self._finish_wheel_zoom()
        super().back()

    def forward(self, *args):
        self._finish_wheel_zoom()
        super().forward()

    def fit_graph(self):
        if self.canvas.full_limits is None:
            return
        self._finish_wheel_zoom()
        if self._nav_stack() is None:
            self.push_current()
        self.canvas.set_limits(*self.canvas.full_limits)
        self.push_current()
        self.canvas.draw_idle()

    def update(self):
        """ Forget the view history (a different graph is shown) """
        self.wheel_timer.stop()
        super().update()