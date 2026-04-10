// garmin-norway-map GUI — Leaflet map picker + SSE progress stream.

const map = L.map("map").setView([61.5, 9.0], 6);
L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
  maxZoom: 18,
  attribution: "© OpenStreetMap",
}).addTo(map);

const drawnItems = new L.FeatureGroup().addTo(map);
const drawControl = new L.Control.Draw({
  draw: {
    polygon: {},
    rectangle: {},
    polyline: false,
    circle: false,
    marker: false,
    circlemarker: false,
  },
  edit: { featureGroup: drawnItems },
});
map.addControl(drawControl);

map.on(L.Draw.Event.CREATED, (e) => {
  drawnItems.clearLayers();
  drawnItems.addLayer(e.layer);
});

function currentArea() {
  const layers = drawnItems.getLayers();
  if (!layers.length) return null;
  const layer = layers[0];
  if (layer instanceof L.Rectangle) {
    const b = layer.getBounds();
    return {
      kind: "bbox",
      value: [b.getWest(), b.getSouth(), b.getEast(), b.getNorth()].join(","),
    };
  }
  return { kind: "geojson", value: layer.toGeoJSON().geometry };
}

function collectOptions(fullBuild) {
  const form = document.getElementById("build-form");
  const trails = Array.from(
    form.querySelectorAll('input[name="trails"]:checked')
  ).map((el) => el.value);
  return {
    area: currentArea(),
    basemap: form.basemap.value,
    trails,
    contours: Number(form.contours.value),
    map_name: form.map_name.value,
    full_build: fullBuild,
  };
}

const logEl = document.getElementById("log");
function logLine(text, cls) {
  const li = document.createElement("li");
  li.textContent = text;
  if (cls) li.className = cls;
  logEl.appendChild(li);
  logEl.scrollTop = logEl.scrollHeight;
}

function startRun(fullBuild) {
  const body = collectOptions(fullBuild);
  if (!body.area) {
    logLine("Draw a rectangle or polygon first.", "err");
    return;
  }
  logEl.innerHTML = "";
  document.getElementById("artefacts").hidden = true;
  fetch("/api/runs", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  })
    .then((r) => r.json())
    .then((data) => {
      if (data.error) {
        logLine("ERROR: " + data.error, "err");
        return;
      }
      streamRun(data.run_id, fullBuild);
    });
}

function streamRun(runId, fullBuild) {
  const es = new EventSource(`/api/runs/${runId}/events`);
  es.addEventListener("progress", (ev) => {
    const payload = JSON.parse(ev.data);
    const pct = Math.round((payload.progress || 0) * 100);
    const line = `[${pct.toString().padStart(3, " ")}%] ${payload.stage}: ${payload.message}`;
    if (payload.stage === "error") {
      logLine(line, "err");
      es.close();
      return;
    }
    logLine(line, payload.stage === "done" ? "done" : "");
    if (payload.stage === "done") {
      es.close();
      const art = document.getElementById("artefacts");
      art.hidden = false;
      document.getElementById("preview-link").href =
        `/api/runs/${runId}/preview`;
      const dl = document.getElementById("download-link");
      if (fullBuild) {
        dl.href = `/api/runs/${runId}/download`;
        dl.style.display = "";
      } else {
        dl.style.display = "none";
      }
    }
  });
  es.onerror = () => {
    logLine("SSE connection lost", "err");
    es.close();
  };
}

document.getElementById("btn-preview").addEventListener("click", () =>
  startRun(false)
);
document.getElementById("btn-build").addEventListener("click", () =>
  startRun(true)
);
