// Web version of the MiceLab GUI (gui.py / layout.py / plotting.py).
// The data handling runs in Python through Pyodide (web/app.py, which
// uses data.py, processing.py and kinematics.py from the repository).

"use strict";

const $ = (id) => document.getElementById(id);
const PY_FILES = ["data.py", "processing.py", "kinematics.py", "web/app.py"];
const PY_PACKAGES = ["numpy", "pandas", "scipy"];
const SAMPLE_FILES = {
  dorsal: "mumu7091/mumu7091_dorSwim1.1_2025Aug14.csv",
  lateral: "mumu7091/mumu7091_latSwim1.1_2025Aug14.csv",
};

let pyCall = null;
let tool = "inspect";
let graphData = null;      // what is plotted now
let fullRanges = null;     // ranges that show all data (Fit)
let viewStack = [];        // zoom / pan history
let viewPos = -1;
let viewTimer = null;      // groups wheel steps into one history entry
let cropDrag = null;
let programmatic = 0;      // ignore relayout events we caused
let pendingView = null;
let dialogResolve = null;
let statusTimer = null;

const gd = $("graph");
const limitInputs = ["t_min_input", "t_max_input", "v_min_input", "v_max_input"].map($);
const paramInputs = ["fps_input", "latcal_input", "dorscal_input", "poly1_input",
                     "poly2_input", "poly3_input", "td_input"].map($);

function py(method, ...args) {
  return JSON.parse(pyCall(method, JSON.stringify(args)));
}

// ============================================
// Start up: load Pyodide and the project's Python files
// ============================================

async function boot() {
  const setText = (text) => { $("loading-text").textContent = text; };
  try {
    if (typeof Plotly === "undefined" || typeof loadPyodide === "undefined") {
      throw new Error("A required library could not be downloaded.");
    }
    const pyodide = await loadPyodide();
    setText("Loading NumPy, pandas and SciPy…");
    const [sources] = await Promise.all([
      Promise.all(PY_FILES.map(fetchText)),
      pyodide.loadPackage(PY_PACKAGES),
    ]);
    setText("Starting MiceLab…");
    pyodide.FS.mkdirTree("/app");
    PY_FILES.forEach((file, i) => {
      pyodide.FS.writeFile("/app/" + file.split("/").pop(), sources[i]);
    });
    pyodide.runPython("import sys; sys.path.insert(0, '/app')");
    pyCall = pyodide.runPython("import app; app.call");
    refreshUI();
    $("loading").hidden = true;
  } catch (error) {
    // the full error is for developers, the page shows what to do
    console.error(error);
    $("loading").classList.add("failed");
    setText("MiceLab could not start. Check your internet connection and try again.");
  }
}

async function fetchText(path) {
  const response = await fetch(path, { cache: "no-cache" });
  if (!response.ok) throw new Error(`Could not load ${path} (${response.status})`);
  return response.text();
}

$("retry_button").onclick = () => location.reload();

// ============================================
// Helpers
// ============================================

// an invalid frame rate must not reach the time axis
let lastFps = 250;
const fps = () => {
  if (!parameterProblem($("fps_input"))) lastFps = Number($("fps_input").value);
  return lastFps;
};
const datasetIndex = () => $("dataset_selector").selectedIndex;
const currentVariable = () => $("variable_selector").value || null;
const isRegistered = () => $("parameter_status").classList.contains("success");
const showRaw = () => $("raw_view_button").classList.contains("checked");

function showMessage(text, ms = 8000) {
  $("status_message").textContent = text;
  clearTimeout(statusTimer);
  statusTimer = setTimeout(() => { $("status_message").textContent = ""; }, ms);
}

function dialog(kind, title, text, question = false) {
  $("dialog").className = kind;
  $("dialog_title").textContent = title;
  $("dialog_text").textContent = text;
  $("dialog_no").hidden = !question;
  $("dialog_ok").textContent = question ? "Yes" : "OK";
  $("dialog").hidden = false;
  $("dialog_ok").focus();
  return new Promise((resolve) => { dialogResolve = resolve; });
}

function closeDialog(answer) {
  $("dialog").hidden = true;
  const resolve = dialogResolve;
  dialogResolve = null;
  if (resolve) resolve(answer);
}

$("dialog_ok").onclick = () => closeDialog(true);
$("dialog_no").onclick = () => closeDialog(false);

// ============================================
// Status and enabled buttons
// ============================================

function refreshUI() {
  const status = py("status", datasetIndex(), currentVariable());
  const hasData = status.datasets > 0;
  const variable = currentVariable();
  const canEdit = hasData && variable && variable !== "frame" && !showRaw();

  $("dataset_selector").disabled = !hasData;
  $("variable_selector").disabled = !hasData;
  $("filter_button").disabled = !canEdit;
  document.querySelector('[data-tool="remove"]').disabled = !canEdit;
  document.querySelector('[data-tool="crop"]').disabled = !canEdit;
  $("reset_button").disabled = !hasData;
  $("raw_view_button").disabled = !hasData;
  $("processed_view_button").disabled = !hasData;
  $("undo_action").disabled = !status.undo;
  $("redo_action").disabled = !status.redo;
  $("preset_selector").disabled = !canEdit;
  limitInputs.forEach((field) => { field.disabled = !canEdit; });

  if (!canEdit && (tool === "crop" || tool === "remove")) setTool("inspect");

  const registered = isRegistered();
  $("fill_gap_button").disabled = !canEdit || status.step !== 0;
  $("convert_button").disabled = !canEdit || !registered || status.step !== 1;
  $("smooth_button").disabled = !canEdit || status.step !== 2;
  $("poly_selector").disabled = !canEdit;
  $("calculate_button").disabled = !hasData || !registered;
  $("export_graph_button").disabled = !hasData;
  $("export_data_button").disabled = !hasData;
  $("export_results_button").disabled = !status.results;
  if (!status.results) clearResults();

  $("status_summary").textContent =
    `Datasets: ${status.datasets}  |  ` +
    `Calibration: ${registered ? "registered" : "not registered"}  |  ` +
    `Data: ${status.state}`;
}

// ============================================
// Import CSV
// ============================================

function chooseFile(view) {
  pendingView = view;
  $("file_input").value = "";
  $("file_input").click();
}

$("dorsal_button").onclick = () => chooseFile("dorsal");
$("lateral_button").onclick = () => chooseFile("lateral");

$("file_input").onchange = async () => {
  const file = $("file_input").files[0];
  if (!file || !pendingView) return;
  loadView(pendingView, file.name, await file.text());
};

$("sample_button").onclick = async () => {
  try {
    for (const [view, path] of Object.entries(SAMPLE_FILES)) {
      loadView(view, path.split("/").pop(), await fetchText(path));
    }
  } catch (error) {
    dialog("warning", "Sample data", "Could not load sample data: " + error.message);
  }
};

function loadView(view, name, text) {
  const result = py("load", view, name, text);
  if (result.error) {
    dialog("warning", "Import Failed", result.error);
    return;
  }
  const status = $(view + "_status");
  status.textContent = "✓ " + name;
  status.title = name;
  status.classList.add("success");
  $(view + "_button").textContent = `Replace ${view[0].toUpperCase() + view.slice(1)} CSV`;

  setRawView(false);
  const selector = $("dataset_selector");
  selector.innerHTML = "";
  for (const dataset of result.datasets) selector.add(new Option(dataset));
  selector.selectedIndex = 0;
  datasetChanged();
}

// ============================================
// Dataset / variable selection
// ============================================

function fillVariables(index) {
  const selector = $("variable_selector");
  selector.innerHTML = "";
  for (const [label, name] of py("variables", index)) selector.add(new Option(label, name));
}

function datasetChanged() {
  fillVariables(datasetIndex());
  refreshPreset();
  updateGraph();
}

$("dataset_selector").onchange = datasetChanged;
$("variable_selector").onchange = () => { refreshPreset(); updateGraph(); };

function setRawView(raw) {
  $("raw_view_button").classList.toggle("checked", raw);
  $("processed_view_button").classList.toggle("checked", !raw);
}

$("raw_view_button").onclick = () => { if (!showRaw()) { setRawView(true); updateGraph(); } };
$("processed_view_button").onclick = () => { if (showRaw()) { setRawView(false); updateGraph(); } };

// ============================================
// Graph
// ============================================

function paddedRange(values) {
  const finite = values.filter((v) => v !== null && Number.isFinite(v));
  let low = Math.min(...finite);
  let high = Math.max(...finite);
  const pad = high > low ? (high - low) * 0.05 : Math.abs(low) * 0.05 || 0.5;
  return [low - pad, high + pad];
}

function showGraphMessage(text) {
  graphData = null;
  fullRanges = null;
  cancelCropDrag();
  $("graph_message").textContent = text;
  $("graph_message").hidden = false;
  updateViewButtons();
}

function currentRanges() {
  return [gd.layout.xaxis.range.slice(), gd.layout.yaxis.range.slice()];
}

function updateGraph(keepView = false) {
  refreshUI();
  const g = py("graph", datasetIndex(), currentVariable(), showRaw(), fps());
  if (g.message) {
    showGraphMessage(g.message);
    return;
  }
  const hadGraph = graphData !== null;
  graphData = g;
  $("graph_message").hidden = true;
  cancelCropDrag();

  fullRanges = [
    paddedRange(g.time.concat(g.removed_x)),
    paddedRange(g.values.concat(g.removed_y)),
  ];
  const ranges = keepView && hadGraph ? currentRanges() : fullRanges;
  if (!(keepView && hadGraph)) {
    viewStack = [fullRanges];
    viewPos = 0;
  }

  const traces = [{
    x: g.time,
    y: g.values,
    customdata: g.frames,
    type: "scatter",
    mode: "lines",
    line: { color: "#1f77b4", width: 1.5 },
    name: g.name,
    connectgaps: false,
    showlegend: false,
    hovertemplate:
      "Time: %{x:.3f} s<br>" + g.name + ": %{y:.4~g} " + g.units + "<br>Frame: %{customdata}<extra></extra>",
  }];
  if (g.removed_x.length) {
    traces.push({
      x: g.removed_x,
      y: g.removed_y,
      type: "scatter",
      mode: "markers",
      marker: { symbol: "x-thin", size: 9, line: { color: "red", width: 2 } },
      name: "Removed",
      hoverinfo: "skip",
    });
  }

  const axis = {
    showgrid: true, gridcolor: "#dddddd", zeroline: false,
    showline: true, linecolor: "#222222", mirror: true, ticks: "outside",
    showspikes: true, spikemode: "across", spikesnap: "data",
    spikedash: "dash", spikecolor: "#888888", spikethickness: 1,
    autorange: false,
  };
  const layout = {
    title: { text: `<b>${g.title}</b>`, font: { size: 16 }, y: 0.97 },
    annotations: [{
      text: g.subtitle, xref: "paper", yref: "paper", x: 0.5, y: 1.01,
      xanchor: "center", yanchor: "bottom", showarrow: false,
      font: { size: 12, color: "#555555" },
    }],
    xaxis: { ...axis, title: { text: "Time (s)" }, range: ranges[0] },
    yaxis: { ...axis, title: { text: `${g.name} (${g.units})` }, range: ranges[1] },
    showlegend: g.removed_x.length > 0,
    legend: { x: 0.01, y: 0.99, bgcolor: "rgba(255,255,255,0.8)", bordercolor: "#cccccc", borderwidth: 1 },
    margin: { l: 70, r: 20, t: 70, b: 55 },
    paper_bgcolor: "white",
    plot_bgcolor: "white",
    hoverlabel: { bgcolor: "white", bordercolor: "#376A92", font: { color: "#222222", size: 12 } },
    shapes: [],
    ...toolLayout(),
  };

  programmatic++;
  Plotly.react(gd, traces, layout, {
    scrollZoom: true, displayModeBar: false, doubleClick: false, responsive: true,
  }).then(attachPlotEvents).finally(() => { programmatic--; });
  updateViewButtons();
}

// ============================================
// Tools: inspect, pan, zoom, crop, remove
// ============================================

function toolLayout() {
  return {
    dragmode: tool === "pan" ? "pan" : tool === "zoom" ? "zoom" : false,
    hovermode: tool === "inspect" || tool === "remove" ? "closest" : false,
    hoverdistance: tool === "remove" ? 20 : 40,
  };
}

const HINTS = {
  crop: "Drag across the graph to choose a time range. Esc to cancel.",
  remove: "Click a point on the graph to remove it. Esc to stop.",
};

function setTool(name) {
  cancelCropDrag();
  tool = name;
  document.querySelectorAll("[data-tool]").forEach((button) => {
    button.classList.toggle("checked", button.dataset.tool === tool);
  });
  $("mode_hint").textContent = HINTS[tool] || "";
  $("mode_hint").hidden = !HINTS[tool];
  gd.classList.toggle("crop-mode", tool === "crop");
  gd.classList.toggle("remove-mode", tool === "remove");
  if (graphData) {
    programmatic++;
    Plotly.relayout(gd, toolLayout()).finally(() => { programmatic--; });
  }
}

document.querySelectorAll("[data-tool]").forEach((button) => {
  button.onclick = () => {
    const name = button.dataset.tool;
    setTool(tool === name ? "inspect" : name);
  };
});

// Remove bad points and view history (Plotly adds gd.on after the first plot)
let eventsAttached = false;
function attachPlotEvents() {
  if (eventsAttached) return;
  eventsAttached = true;
  // Plotly sends no clicks while dragging is off, so remember the
  // hovered point (within 20 px in Remove mode) and handle the click here
  gd.on("plotly_hover", (event) => {
    const point = event.points.find((p) => p.curveNumber === 0);
    hoverPoint = point ? point.pointIndex : null;
  });
  gd.on("plotly_unhover", () => { hoverPoint = null; });

  gd.on("plotly_relayout", (event) => {
    if (programmatic > 0 || !graphData) return;
    if (!Object.keys(event).some((key) => key.startsWith("xaxis.range") || key.startsWith("yaxis.range"))) return;
    // group quick changes (mouse wheel steps) into one history entry
    clearTimeout(viewTimer);
    viewTimer = setTimeout(pushView, 300);
  });
}

let hoverPoint = null;
let pressAt = null;

gd.addEventListener("mousedown", (event) => {
  // the point under the mouse when the button goes down
  pressAt = event.button === 0 && hoverPoint !== null && plotCoords(event).inside
    ? { x: event.clientX, y: event.clientY, point: hoverPoint } : null;
}, true);

// Plotly may cover the page while the button is down, so listen on window
window.addEventListener("mouseup", (event) => {
  const press = pressAt;
  pressAt = null;
  if (!press || tool !== "remove" || !graphData || showRaw()) return;
  // a click, not a drag
  if (Math.hypot(event.clientX - press.x, event.clientY - press.y) > 4) return;
  py("remove_point", datasetIndex(), currentVariable(), press.point);
  hoverPoint = null;
  updateGraph(true);
}, true);

// Crop: drag a time span on the graph
function plotCoords(event) {
  const layout = gd._fullLayout;
  const rect = gd.getBoundingClientRect();
  const xa = layout.xaxis;
  const ya = layout.yaxis;
  const px = event.clientX - rect.left - xa._offset;
  const pyPix = event.clientY - rect.top - ya._offset;
  return { inside: px >= 0 && px <= xa._length && pyPix >= 0 && pyPix <= ya._length, x: xa.p2l(px) };
}

function drawSpan(x0, x1) {
  programmatic++;
  Plotly.relayout(gd, {
    shapes: x0 === null ? [] : [{
      type: "rect", xref: "x", yref: "paper", x0, x1, y0: 0, y1: 1,
      fillcolor: "#376A92", opacity: 0.2, line: { width: 0 },
    }],
  }).finally(() => { programmatic--; });
}

gd.addEventListener("mousedown", (event) => {
  if (tool !== "crop" || !graphData || event.button !== 0) return;
  const start = plotCoords(event);
  if (!start.inside) return;
  event.stopPropagation();
  event.preventDefault();
  cropDrag = { x0: start.x, x1: start.x };
  drawSpan(start.x, start.x);

  const move = (e) => {
    if (!cropDrag) return;
    cropDrag.x1 = plotCoords(e).x;
    drawSpan(cropDrag.x0, cropDrag.x1);
  };
  const up = () => {
    window.removeEventListener("mousemove", move);
    window.removeEventListener("mouseup", up);
    if (!cropDrag) return;
    const tMin = Math.min(cropDrag.x0, cropDrag.x1);
    const tMax = Math.max(cropDrag.x0, cropDrag.x1);
    cropDrag = null;
    if (tMax <= tMin) { drawSpan(null); return; }
    confirmCrop(tMin, tMax);
  };
  window.addEventListener("mousemove", move);
  window.addEventListener("mouseup", up);
}, true);

function cancelCropDrag() {
  const hadSpan = cropDrag !== null || (graphData && gd.layout && (gd.layout.shapes || []).length);
  cropDrag = null;
  if (hadSpan && graphData) drawSpan(null);
  return hadSpan;
}

async function confirmCrop(tMin, tMax) {
  const index = datasetIndex();
  const variable = currentVariable();
  const check = py("crop_check", index, fps(), tMin, tMax);
  const oldText = [limitInputs[0].value, limitInputs[1].value];
  limitInputs[0].value = check.t_min;
  limitInputs[1].value = check.t_max;

  let confirmed = false;
  if (check.kept === 0) {
    await dialog("warning", "Nothing left", "No frames fall inside that time window.");
  } else if (check.kept === check.total) {
    showMessage("Selection covers all frames, nothing to crop.");
  } else {
    confirmed = await dialog(
      "question", "Crop data",
      `Crop all variables in this dataset to ${check.t_min} - ${check.t_max} s?\n` +
      `${check.kept} of ${check.total} frames will be kept.`, true);
  }

  if (!confirmed) {
    limitInputs[0].value = oldText[0];
    limitInputs[1].value = oldText[1];
    drawSpan(null);
    return;
  }

  $("preset_selector").value = "Custom";
  const result = py("crop_apply", index, variable, fps(), check.t_min, check.t_max);
  setTool("inspect");
  updateGraph();
  showMessage(result.status);
}

// ============================================
// View history (back / forward / fit / save)
// ============================================

function pushView() {
  clearTimeout(viewTimer);
  viewTimer = null;
  if (!graphData) return;
  viewStack = viewStack.slice(0, viewPos + 1);
  viewStack.push(currentRanges());
  viewPos = viewStack.length - 1;
  updateViewButtons();
}

function flushView() {
  if (viewTimer) pushView();
}

function setRanges(ranges) {
  programmatic++;
  Plotly.relayout(gd, {
    "xaxis.range": ranges[0].slice(), "yaxis.range": ranges[1].slice(),
  }).finally(() => { programmatic--; });
}

function updateViewButtons() {
  $("back_action").disabled = !graphData || viewPos <= 0;
  $("forward_action").disabled = !graphData || viewPos >= viewStack.length - 1;
}

$("back_action").onclick = () => {
  flushView();
  if (viewPos > 0) { viewPos--; setRanges(viewStack[viewPos]); }
  updateViewButtons();
};

$("forward_action").onclick = () => {
  flushView();
  if (viewPos < viewStack.length - 1) { viewPos++; setRanges(viewStack[viewPos]); }
  updateViewButtons();
};

$("fit_action").onclick = () => {
  if (!graphData) return;
  flushView();
  setRanges(fullRanges);
  viewStack = viewStack.slice(0, viewPos + 1);
  viewStack.push(fullRanges);
  viewPos = viewStack.length - 1;
  updateViewButtons();
};

async function exportGraph() {
  if (!graphData) {
    showMessage("Display a graph before exporting.");
    return;
  }

  const exportButton = $("export_graph_button");

  if (exportButton) {
    exportButton.disabled = true;
    exportButton.textContent = "Exporting...";
  }

  try {
    await Plotly.downloadImage(gd, {
      format: "png",
      width: gd.clientWidth,
      height: gd.clientHeight,
      filename: graphData.title.replace(/\s+/g, "_"),
    });

    showMessage("Graph exported successfully.", 4000);
  } catch (error) {
    console.error("Graph export failed:", error);
    showMessage("The graph could not be exported.", 8000);
  } finally {
    if (exportButton) {
      exportButton.disabled = false;
      exportButton.textContent = "Export Graph";
    }
  }
}

$("save_action").onclick = exportGraph;
$("export_graph_button").onclick = exportGraph;

// ============================================
// Undo / redo / reset
// ============================================

function restore(method) {
  const result = py(method, datasetIndex(), currentVariable(), showRaw());
  if (!result.done) return;
  if (!result.same_graph) {
    setRawView(false);
    $("dataset_selector").selectedIndex = result.index;
    fillVariables(result.index);
    $("variable_selector").value = result.variable;
  }
  updateGraph(result.keep_view);
  showMessage(result.status, 4000);
}

$("undo_action").onclick = () => restore("undo");
$("redo_action").onclick = () => restore("redo");

$("reset_button").onclick = () => {
  const result = py("reset", datasetIndex(), currentVariable());
  updateGraph();
  if (result.status) showMessage(result.status);
};

// ============================================
// Cleaning presets and filter
// ============================================

function applyPreset() {
  const preset = $("preset_selector").value;
  if (preset === "Custom") return;
  const result = py("preset", preset, datasetIndex(), currentVariable(), fps());
  if (result.status) showMessage(result.status);
  if (result.texts) limitInputs.forEach((field, i) => { field.value = result.texts[i]; });
}

function refreshPreset() {
  if (!["Custom", "No Filter", "Use Previous Settings"].includes($("preset_selector").value)) {
    applyPreset();
  }
}

$("preset_selector").onchange = applyPreset;
limitInputs.forEach((field) => {
  field.addEventListener("input", () => { $("preset_selector").value = "Custom"; });
});

$("filter_button").onclick = () => {
  const texts = limitInputs.map((field) => field.value);
  let result;
  try {
    result = py("filter", datasetIndex(), currentVariable(), fps(), texts);
  } catch (error) {
    console.error(error);
    dialog("warning", "Filter error", String(error.message || error));
    return;
  }
  if (result.dialog) {
    const [kind, title, text] = result.dialog;
    dialog(kind, title, text);
    refreshUI();
    return;
  }
  showMessage(result.status);
  updateGraph();
};

// ============================================
// Calibration parameters
// ============================================

function setParameterStatus(registered) {
  $("parameter_status").textContent = registered ? "✓ Parameters registered" : "Parameters not registered";
  $("parameter_status").classList.toggle("success", registered);
  refreshUI();
}

function parameterProblem(field) {
  const value = Number(field.value);
  const { min, max, step } = field;
  const aboveZero = step !== "1";      // calibrations and diameter
  if (field.value === "" || !Number.isFinite(value)) return "must be a number";
  if (value > Number(max) || value < Number(min) || (aboveZero && value === 0)) {
    return aboveZero ? `must be above ${min} and at most ${max}` : `must be between ${min} and ${max}`;
  }
  return aboveZero || Number.isInteger(value) ? null : "must be a whole number";
}

const parameterValues = () => Object.fromEntries(
  paramInputs.map((field) => [field.id.replace("_input", ""), Number(field.value)]));

$("parameter_button").onclick = () => {
  const problems = paramInputs
    .map((field) => [field.labels[0].textContent.replace(":", ""), parameterProblem(field)])
    .filter(([, problem]) => problem)
    .map(([label, problem]) => `${label} ${problem}.`);
  if (problems.length) {
    dialog("warning", "Invalid Parameters", problems.join("\n"));
    return;
  }
  setParameterStatus(true);
};

paramInputs.forEach((field) => field.addEventListener("input", () => {
  // frame rate and calibrations affect every prepared trace and result
  py("clear_analysis");
  setParameterStatus(false);
  refreshPreset();
  if (graphData) updateGraph();
}));

// ============================================
// Collapsible panels (one open at a time)
// ============================================

document.querySelectorAll(".panel-toggle").forEach((opened) => {
  opened.onclick = () => {
    const open = !opened.classList.contains("checked");
    document.querySelectorAll(".panel-toggle").forEach((button) => {
      const checked = button === opened && open;
      button.classList.toggle("checked", checked);
      $(button.dataset.panel).hidden = !checked;
      button.textContent = (checked ? "▾" : "▸") + button.textContent.slice(1);
    });
  };
});

// ============================================
// Preparation
// ============================================

function runPreparation(step) {
  const order = Number($($("poly_selector").value).value);
  const result = py("prepare", step, datasetIndex(), currentVariable(), parameterValues(), order);
  if (result.dialog) {
    dialog(...result.dialog);
    return;
  }
  updateGraph();
  showMessage(result.status);
}

$("fill_gap_button").onclick = () => runPreparation(1);
$("convert_button").onclick = () => runPreparation(2);
$("smooth_button").onclick = () => runPreparation(3);

// ============================================
// Kinematics and CSV export
// ============================================

function clearResults() {
  $("results_table").replaceChildren();
  $("results_label").hidden = false;
}

$("calculate_button").onclick = () => {
  const { results } = py("calculate", parameterValues());
  refreshUI();
  clearResults();
  if (!results.length) {
    dialog("warning", "No results", "There are not enough valid tracking points to calculate kinematics.");
    return;
  }
  let dataset = null;
  for (const row of results) {
    if (row.dataset !== dataset) {
      dataset = row.dataset;
      const header = document.createElement("th");
      header.colSpan = 2;
      header.textContent = dataset;
      $("results_table").insertRow().append(header);
    }
    const line = $("results_table").insertRow();
    line.insertCell().textContent = row.measurement;
    line.insertCell().textContent = `${Number(row.value.toPrecision(5))} ${row.unit}`;
  }
  $("results_label").hidden = true;
  showMessage("Kinematic results ready for export.");
};

function downloadCsv({ filename, csv }) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  showMessage(`Downloaded ${filename}.`);
}

$("export_data_button").onclick = () => downloadCsv(py("processed_csv", datasetIndex(), fps()));
$("export_results_button").onclick = () => downloadCsv(py("results_csv"));

// ============================================
// Keyboard shortcuts
// ============================================

document.addEventListener("keydown", (event) => {
  if (!$("dialog").hidden) {
    if (event.key === "Escape") closeDialog(false);
    if (event.key === "Enter") closeDialog(true);
    return;
  }
  const typing = ["INPUT", "SELECT", "TEXTAREA"].includes(document.activeElement.tagName);
  if (event.key === "Escape") {
    if (!cancelCropDrag() || tool !== "crop") setTool("inspect");
    return;
  }
  if (typing || !pyCall) return;
  const mod = event.metaKey || event.ctrlKey;
  const key = event.key.toLowerCase();
  if (mod && key === "z" && !event.shiftKey) {
    event.preventDefault();
    if (!$("undo_action").disabled) restore("undo");
  } else if (mod && ((key === "z" && event.shiftKey) || key === "y")) {
    event.preventDefault();
    if (!$("redo_action").disabled) restore("redo");
  }
});

// ============================================
// Resizable sidebar
// ============================================

$("splitter").addEventListener("mousedown", (event) => {
  event.preventDefault();
  const startX = event.clientX;
  const startWidth = $("sidebar").offsetWidth;
  const move = (e) => {
    const width = Math.max(290, Math.min(600, startWidth + e.clientX - startX));
    $("sidebar").style.width = width + "px";
  };
  const up = () => {
    window.removeEventListener("mousemove", move);
    window.removeEventListener("mouseup", up);
  };
  window.addEventListener("mousemove", move);
  window.addEventListener("mouseup", up);
});

new ResizeObserver(() => {
  if (graphData) Plotly.Plots.resize(gd);
}).observe($("graph_wrap"));

boot();
