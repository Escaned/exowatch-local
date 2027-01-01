(() => {
  const state = {
    activeSession: null,
    activeFitsList: [],
    planetaryParams: {},
    nasaCoords: { ra: null, dec: null },
    pendingObsDate: "",
    userProfile: { observer_name: "", primary_obscode: "" },
    runPollTimer: null,
    thinkingAnimTimer: null,
    thinkingFrameIdx: 0,
    lastRunLogs: [],
    lastRunStatus: "IDLE",
    lastAutoDetect: null,
    excludedComps: [],
    historyObsId: null,
  };
  window.AppUserProfile = state.userProfile;

  const $ = (id) => document.getElementById(id);

  function toast(msg, type = "info") {
    const el = $("toast");
    el.textContent = msg;
    el.className = `toast ${type}`;
    setTimeout(() => el.classList.add("hidden"), 4500);
  }

  function switchTab(tabName) {
    document.querySelectorAll(".tab-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === tabName));
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${tabName}`));
    if (tabName === "run" && state.activeSession) {
      pollRunStatus();
      if (!state.runPollTimer) {
        state.runPollTimer = setInterval(pollRunStatus, 2500);
      }
    }
    if (tabName === "review") {
      if (state.historyObsId) {
        window.ReviewPanel.loadFromObservation(state.historyObsId).catch((err) =>
          toast(err.message || "No se pudo cargar la observación del Historial.", "error")
        );
      } else if (state.activeSession) {
        window.ReviewPanel.load(state.activeSession.id);
      }
    }
    if (tabName === "science") {
      if (state.historyObsId) {
        window.SciencePanel.loadFromObservation(state.historyObsId, false);
      } else {
        window.SciencePanel.load(state.activeSession ? state.activeSession.id : null, false);
      }
    }
    if (tabName === "history" && window.HistoryPanel) {
      window.HistoryPanel.load();
    }
    if (tabName === "settings") {
      loadAavsoConfig();
      loadObsConfig();
      loadExoticStatus();
    }
  }

  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  $("sessMode").addEventListener("change", () => {
    const isColab = $("sessMode").value === "colab_import";
    $("fitsDirWrap").classList.toggle("hidden", isColab);
    $("colabDirWrap").classList.toggle("hidden", !isColab);
  });

  async function apiJson(url, options = {}) {
    const resp = await fetch(url, options);
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) throw new Error(data.detail || data.message || `Error HTTP ${resp.status}`);
    return data;
  }

  function updateActivePill() {
    if (!state.activeSession) {
      $("activeSessionPill").textContent = "Sin sesión activa";
      return;
    }
    const s = state.activeSession;
    $("activeSessionPill").textContent = `${s.name} · [${s.status}]`;
    const pName = (s.planet_name || "").trim();
    const hostFromParams = (s.planetary_params && s.planetary_params["Host Star Name"]) ? String(s.planetary_params["Host Star Name"]).trim() : "";
    const hostStar = hostFromParams || pName.replace(/\s+[b-z]$/i, "").trim();
    $("nasaPlanetInput").value = pName;
    $("hostStarInput").value = hostStar;
    if ($("obsDateInput")) $("obsDateInput").value = s.observation_date || "";
  }

  async function loadSessions() {
    const data = await apiJson("/api/sessions");
    if (data.cleaned_sessions && data.cleaned_sessions.length > 0) {
      toast(
        `${data.cleaned_sessions.length} sesión(es) sin carpeta FITS archivada(s) en el Historial y retirada(s) de Pantalla 1.`,
        "info"
      );
      if (
        state.activeSession &&
        data.cleaned_sessions.some((c) => c.id === state.activeSession.id)
      ) {
        state.activeSession = null;
        updateActivePill();
      }
    }
    const list = $("sessionsList");
    if (!data.sessions.length) {
      list.innerHTML = `<p class="muted">Todavía no hay sesiones. Crea una nueva a la izquierda.</p>`;
      return;
    }
    list.innerHTML = "";
    data.sessions.forEach((s) => {
      const div = document.createElement("div");
      div.className = `session-item ${state.activeSession && state.activeSession.id === s.id ? "active" : ""}`;
      const obsDateTag = s.observation_date ? ` · 📅 ${s.observation_date}` : "";
      div.innerHTML = `
        <div>
          <div class="session-title">${s.name}</div>
          <div class="session-meta">${s.mode === "colab_import" ? "Colab _output" : "FITS locales"} · ${s.planet_name || "Sin objetivo"}${obsDateTag} · <strong>${s.status}</strong></div>
        </div>
        <div class="actions">
          <button class="btn secondary small" data-open="${s.id}">Abrir</button>
          <button class="btn ghost small" data-del="${s.id}">🗑</button>
        </div>
      `;
      div.querySelector("[data-open]").addEventListener("click", () => activateSession(s.id));
      div.querySelector("[data-del]").addEventListener("click", async () => {
        if (!confirm(`¿Eliminar la sesión "${s.name}"?`)) return;
        await apiJson(`/api/sessions/${s.id}`, { method: "DELETE" });
        if (state.activeSession && state.activeSession.id === s.id) {
          state.activeSession = null;
          updateActivePill();
        }
        loadSessions();
      });
      list.appendChild(div);
    });
  }

  async function activateSession(sessionId) {
    state.historyObsId = null;
    const data = await apiJson(`/api/sessions/${sessionId}`);
    state.activeSession = data.session;
    state.planetaryParams = data.session.planetary_params || {};
    state.nasaCoords = { ra: null, dec: null };
    state.excludedComps = [];
    state.lastAutoDetect = null;
    if ($("autoDetectNotes")) $("autoDetectNotes").classList.add("hidden");
    if (state.planetaryParams["Planet Name"]) {
      const banner = $("nasaParamsSummary");
      banner.classList.remove("hidden");
      banner.innerHTML = `<strong>${state.planetaryParams["Planet Name"]}</strong> · Estrella: ${state.planetaryParams["Host Star Name"] || "—"} · RA: ${state.planetaryParams["Target Star RA"] || "—"} · Dec: ${state.planetaryParams["Target Star Dec"] || "—"} · Periodo: ${state.planetaryParams["Orbital Period (days)"] || "—"} d`;
    }
    updateActivePill();
    loadSessions();

    if (data.session.mode === "local_fits" && data.session.fits_dir) {
      try {
        await loadFitsGrid(sessionId);
        window.FitsViewer.setCoords(data.session.target_coords, data.session.comp_coords);
        if (state.activeFitsList.length) {
          await window.FitsViewer.loadImage(sessionId, state.activeFitsList[0], $("colormapSelect").value);
        }
        toast("Sesión FITS cargada. Puedes limpiar imágenes o ir al paso 2.", "success");
      } catch (err) {
        $("fitsCleanupCard").classList.add("hidden");
        if (data.session.output_dir) {
          switchTab("review");
          toast("Carpeta FITS original no encontrada; abriendo resultados _output.", "info");
        } else {
          toast(`No se pudo cargar la carpeta FITS: ${err.message}`, "error");
        }
      }
    } else {
      $("fitsCleanupCard").classList.add("hidden");
      switchTab("review");
      toast("Resultados de Colab cargados para tu valoración.", "success");
    }
  }

  function drawAltitudeChart(frames) {
    const wrap = $("altitudeChartWrap");
    const canvas = $("altitudeCanvas");
    if (!wrap || !canvas) return;
    const pts = (frames || []).filter((f) => f.alt_deg !== null && f.timestamp_epoch !== null);
    if (pts.length < 2) {
      wrap.classList.add("hidden");
      return;
    }
    wrap.classList.remove("hidden");
    const ctx = canvas.getContext("2d");
    const W = canvas.width;
    const H = canvas.height;
    ctx.clearRect(0, 0, W, H);
    ctx.fillStyle = "#060913";
    ctx.fillRect(0, 0, W, H);

    const padL = 44, padR = 16, padT = 16, padB = 26;
    const tMin = Math.min(...pts.map((p) => p.timestamp_epoch));
    const tMax = Math.max(...pts.map((p) => p.timestamp_epoch));
    const tSpan = tMax - tMin || 1;
    const maxAlt = Math.max(60, Math.ceil(Math.max(...pts.map((p) => p.alt_deg)) / 10) * 10);
    const minAlt = Math.max(0, Math.min(10, Math.floor(Math.min(...pts.map((p) => p.alt_deg)) / 10) * 10));
    const aSpan = maxAlt - minAlt || 1;

    const toX = (t) => padL + ((t - tMin) / tSpan) * (W - padL - padR);
    const toY = (a) => H - padB - ((a - minAlt) / aSpan) * (H - padT - padB);

    // Líneas guía en 30° (buena) y 20° (baja)
    [
      { deg: 30, color: "rgba(34, 197, 94, 0.5)", label: "30° ideal" },
      { deg: 20, color: "rgba(239, 68, 68, 0.65)", label: "20° baja" },
    ].forEach(({ deg, color, label }) => {
      if (deg >= minAlt && deg <= maxAlt) {
        const y = toY(deg);
        ctx.strokeStyle = color;
        ctx.setLineDash([5, 4]);
        ctx.beginPath();
        ctx.moveTo(padL, y);
        ctx.lineTo(W - padR, y);
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.fillStyle = color;
        ctx.font = "10px Segoe UI";
        ctx.textAlign = "right";
        ctx.fillText(label, W - padR - 4, y - 3);
      }
    });

    // Eje Y
    ctx.strokeStyle = "#2a375f";
    ctx.beginPath();
    ctx.moveTo(padL, padT);
    ctx.lineTo(padL, H - padB);
    ctx.lineTo(W - padR, H - padB);
    ctx.stroke();
    ctx.fillStyle = "#94a3c8";
    ctx.font = "10px Segoe UI";
    ctx.textAlign = "right";
    ctx.fillText(`${maxAlt}°`, padL - 6, padT + 4);
    ctx.fillText(`${minAlt}°`, padL - 6, H - padB + 3);
    ctx.textAlign = "left";
    ctx.fillText(pts[0].time_utc ? `${pts[0].time_utc.slice(0, 5)} UT` : "", padL, H - 8);
    ctx.textAlign = "right";
    ctx.fillText(pts[pts.length - 1].time_utc ? `${pts[pts.length - 1].time_utc.slice(0, 5)} UT` : "", W - padR, H - 8);
    ctx.textAlign = "center";
    ctx.fillText("Altura del objeto sobre el horizonte (°) vs. Hora UT", (padL + W - padR) / 2, H - 8);

    // Puntos de cada fotografía
    pts.forEach((p) => {
      const x = toX(p.timestamp_epoch);
      const y = toY(p.alt_deg);
      ctx.beginPath();
      if (p.bucket === "removed") {
        ctx.fillStyle = "rgba(148, 163, 200, 0.35)";
      } else if (p.quality_flag === "good") {
        ctx.fillStyle = "#22c55e";
      } else if (p.quality_flag === "warn") {
        ctx.fillStyle = "#f59e0b";
      } else {
        ctx.fillStyle = "#ef4444";
      }
      ctx.arc(x, y, p.bucket === "removed" ? 2.5 : 4, 0, Math.PI * 2);
      ctx.fill();
    });
  }

  async function loadFitsGrid(sessionId) {
    const [data, tel] = await Promise.all([
      apiJson(`/api/sessions/${sessionId}/fits`),
      apiJson(`/api/sessions/${sessionId}/fits/telemetry`).catch(() => null),
    ]);
    state.activeFitsList = data.active;
    $("fitsCleanupCard").classList.remove("hidden");
    $("fitsCountSummary").textContent = `${data.total_active} activas · ${data.total_removed} descartadas en Bad Images`;

    const frameMap = {};
    if (tel && tel.frames) {
      tel.frames.forEach((f) => (frameMap[f.filename] = f));
    }

    const banner = $("fitsTelemetryBanner");
    if (banner && tel && tel.summary) {
      const s = tel.summary;
      const parts = [];
      if (s.obs_date_utc) {
        parts.push(`<strong>📅 Captura: ${s.obs_date_utc}</strong>`);
      }
      if (s.start_utc && s.end_utc) {
        parts.push(`<strong>🕒 ${s.start_utc.slice(0, 5)} → ${s.end_utc.slice(0, 5)} UT</strong>${s.duration_hours != null ? ` (${s.duration_hours} h)` : ""}`);
      }
      if (s.exposure_sec != null) parts.push(`Exp: <strong>${s.exposure_sec} s</strong>`);
      if (s.start_alt_deg != null && s.end_alt_deg != null) {
        parts.push(`Altura: <strong>${s.start_alt_deg}° → ${s.end_alt_deg}°</strong> (mín ${s.min_alt_deg}°)`);
      }
      if (s.start_airmass != null && s.end_airmass != null) {
        parts.push(`Airmass: <strong>${s.start_airmass} → ${s.end_airmass}</strong>`);
      }
      if (s.weather_score != null) {
        parts.push(`Cielo (WEATHER): <strong>${s.weather_score}/100</strong>`);
      }
      const lowBtn = s.low_alt_count > 0
        ? `<button type="button" class="btn danger small" id="discardLowAltBtn">Descartar tomas &lt; 20° (${s.low_alt_count})</button>`
        : "";
      banner.classList.remove("hidden");
      banner.classList.toggle("has-low", s.low_alt_count > 0);
      banner.innerHTML = `<div>${parts.join(" · ") || "Sin metadatos horarios en las cabeceras FITS."}</div>${lowBtn}`;

      if (s.obs_date_utc) {
        if ($("obsDateInput") && !$("obsDateInput").value.trim()) {
          $("obsDateInput").value = s.obs_date_utc;
        }
        if (state.activeSession && state.activeSession.id === sessionId && !state.activeSession.observation_date) {
          state.activeSession.observation_date = s.obs_date_utc;
          loadSessions();
        }
      }

      const btnLow = $("discardLowAltBtn");
      if (btnLow) {
        btnLow.addEventListener("click", async () => {
          if (!confirm(`¿Mover ${s.low_alt_count} toma(s) con altura inferior a 20° a 'Bad Images'? (Podrás restaurarlas cuando quieras).`)) return;
          await apiJson(`/api/sessions/${sessionId}/fits/discard-batch`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ filenames: s.low_alt_files }),
          });
          toast(`${s.low_alt_count} toma(s) bajas movidas a 'Bad Images'.`, "success");
          await loadFitsGrid(sessionId);
        });
      }
      drawAltitudeChart(tel.frames);
    } else if (banner) {
      banner.classList.add("hidden");
      if ($("altitudeChartWrap")) $("altitudeChartWrap").classList.add("hidden");
    }

    const grid = $("fitsGrid");
    grid.innerHTML = "";
    const cmap = $("cleanupColormapSelect") ? $("cleanupColormapSelect").value : "viridis";

    const renderTile = (name, bucket) => {
      const tile = document.createElement("div");
      tile.className = `fits-tile ${bucket === "removed" ? "removed" : ""}`;
      const thumbUrl = `/api/sessions/${sessionId}/fits/image?filename=${encodeURIComponent(name)}&bucket=${bucket}&max_size=480&colormap=${cmap}`;
      const fullUrl = `/api/sessions/${sessionId}/fits/image?filename=${encodeURIComponent(name)}&bucket=${bucket}&colormap=${cmap}`;
      const overlay = bucket === "removed"
        ? `<div class="discard-overlay"><span class="x-mark">✕</span><span class="x-label">DESCARTADA</span></div>`
        : "";
      const fm = frameMap[name];
      const timeLabel = fm && fm.time_utc ? `${fm.time_utc.slice(0, 5)} UT` : "";
      const altIcon = fm ? (fm.quality_flag === "good" ? "🟢" : (fm.quality_flag === "warn" ? "🟡" : (fm.quality_flag === "low" ? "🔴" : ""))) : "";
      const altPill = fm && fm.alt_deg != null
        ? `<span class="alt-pill ${fm.quality_flag}" title="Altura sobre el horizonte y masa de aire (airmass)">${altIcon} ${fm.alt_deg}°${fm.airmass != null ? ` · ${fm.airmass}` : ""}</span>`
        : "";
      const metaRow = (timeLabel || altPill) ? `<div class="fits-meta"><span>${timeLabel}</span>${altPill}</div>` : "";
      tile.innerHTML = `
        <div class="fits-thumb-wrap">
          <img loading="lazy" src="${thumbUrl}" alt="${name}" title="Clic para ampliar" />
          ${overlay}
        </div>
        ${metaRow}
        <div class="fname" title="${name}">${name}</div>
        <button class="btn small ${bucket === "removed" ? "secondary" : "danger"}">${bucket === "removed" ? "Restaurar" : "Descartar"}</button>
      `;
      tile.querySelector("img").addEventListener("click", () => {
        $("lightboxTitle").textContent = name;
        $("lightboxImg").src = fullUrl;
        $("fitsLightbox").classList.remove("hidden");
      });
      tile.querySelector("button").addEventListener("click", async () => {
        const massMode = $("massRemovalToggle").checked;
        await apiJson(`/api/sessions/${sessionId}/fits/toggle`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            filename: name,
            action: bucket === "removed" ? "restore" : "remove",
            mass_mode: massMode,
          }),
        });
        await loadFitsGrid(sessionId);
      });
      grid.appendChild(tile);
    };

    data.active.forEach((f) => renderTile(f, "active"));
    data.removed.forEach((f) => renderTile(f, "removed"));
  }

  if ($("cleanupColormapSelect")) {
    $("cleanupColormapSelect").addEventListener("change", () => {
      if (state.activeSession && state.activeSession.mode === "local_fits") {
        loadFitsGrid(state.activeSession.id);
      }
    });
  }
  if ($("closeLightboxBtn")) {
    $("closeLightboxBtn").addEventListener("click", () => $("fitsLightbox").classList.add("hidden"));
    $("fitsLightbox").addEventListener("click", (e) => {
      if (e.target === $("fitsLightbox")) $("fitsLightbox").classList.add("hidden");
    });
  }

  $("createSessionForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const payload = {
        name: $("sessName").value,
        mode: $("sessMode").value,
        telescope: $("sessTelescope").value,
        fits_dir: $("sessFitsDir").value,
        colab_output_dir: $("sessColabDir").value,
        planet_name: $("sessPlanet").value,
        observation_date: ($("sessObsDate") ? $("sessObsDate").value.trim() : "") || state.pendingObsDate || "",
        primary_obscode: $("sessObscode").value,
      };
      const res = await apiJson("/api/sessions", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      state.pendingObsDate = "";
      $("createSessionForm").reset();
      if ($("duplicateCheckBanner")) $("duplicateCheckBanner").classList.add("hidden");
      applyDefaultUserProfileToForms(true);
      await activateSession(res.session.id);
    } catch (err) {
      toast(err.message, "error");
    }
  });

  async function rebuildStarsTab() {
    // Limpiar cualquier dato residual de una sesión/búsqueda anterior
    state.nasaCoords = { ra: null, dec: null };
    state.excludedComps = [];
    state.lastAutoDetect = null;
    state.planetaryParams = (state.activeSession && state.activeSession.planetary_params) || {};

    if ($("nasaParamsSummary")) {
      $("nasaParamsSummary").classList.add("hidden");
      $("nasaParamsSummary").innerHTML = "";
    }
    if ($("autoDetectNotes")) {
      $("autoDetectNotes").classList.add("hidden");
      $("autoDetectNotes").innerHTML = "";
    }
    if ($("cursorCoords")) $("cursorCoords").textContent = "Cursor: —";
    if ($("autoDetectToggle")) $("autoDetectToggle").checked = false;

    // Resetear cartas AAVSO / NextFinder y modal ampliado
    if ($("chartAavsoPanel")) {
      $("chartAavsoPanel").classList.remove("hidden");
      $("chartAavsoPanel").innerHTML = `<p class="muted">Pulsa "Cargar Cartas AAVSO / NextFinder" para mostrar el campo estelar de referencia.</p>`;
    }
    if ($("chartNextfinderPanel")) {
      $("chartNextfinderPanel").classList.add("hidden");
      $("chartNextfinderPanel").innerHTML = `<p class="muted">NextFinder aparecerá aquí cuando existan coordenadas RA/Dec del planeta.</p>`;
    }
    document.querySelectorAll(".chart-tab").forEach((b) => {
      b.classList.toggle("active", b.dataset.chart === "aavso");
    });
    const nfModalEl = $("nextfinderModal");
    if (nfModalEl) {
      nfModalEl.classList.add("hidden");
      const modalFrame = $("nextfinderModalFrame");
      if (modalFrame) modalFrame.src = "about:blank";
    }

    // Limpiar canvas y campos de coordenadas
    window.FitsViewer.clear();
    window.FitsViewer.setMode("target");

    if (!state.activeSession) {
      $("nasaPlanetInput").value = "";
      $("hostStarInput").value = "";
      if ($("obsDateInput")) $("obsDateInput").value = "";
      return;
    }

    // Reconstruir campos desde la sesión activa
    const s = state.activeSession;
    const pName = (s.planet_name || "").trim();
    const hostFromParams = (s.planetary_params && s.planetary_params["Host Star Name"])
      ? String(s.planetary_params["Host Star Name"]).trim()
      : "";
    const hostStar = hostFromParams || pName.replace(/\s+[b-z]$/i, "").trim();
    $("nasaPlanetInput").value = pName;
    $("hostStarInput").value = hostStar;
    if ($("obsDateInput")) $("obsDateInput").value = s.observation_date || "";

    if (state.planetaryParams["Planet Name"] && $("nasaParamsSummary")) {
      const banner = $("nasaParamsSummary");
      banner.classList.remove("hidden");
      banner.innerHTML = `<strong>${state.planetaryParams["Planet Name"]}</strong> · Estrella: ${state.planetaryParams["Host Star Name"] || "—"} · RA: ${state.planetaryParams["Target Star RA"] || "—"} · Dec: ${state.planetaryParams["Target Star Dec"] || "—"} · Periodo: ${state.planetaryParams["Orbital Period (days)"] || "—"} d`;
    }

    // Restaurar coordenadas guardadas de esta sesión y recargar la primera imagen FITS activa
    window.FitsViewer.setCoords(s.target_coords, s.comp_coords);
    if (s.mode === "local_fits" && s.fits_dir && state.activeFitsList.length) {
      try {
        await window.FitsViewer.loadImage(s.id, state.activeFitsList[0], $("colormapSelect").value);
      } catch (_) {}
    }
  }

  $("refreshSessionsBtn").addEventListener("click", loadSessions);
  $("goToStarsBtn").addEventListener("click", async () => {
    await rebuildStarsTab();
    switchTab("stars");
  });
  $("goToReviewBtn").addEventListener("click", () => switchTab("review"));
  if ($("goToScienceBtn")) {
    $("goToScienceBtn").addEventListener("click", () => switchTab("science"));
  }
  if ($("refreshScienceBtn")) {
    $("refreshScienceBtn").addEventListener("click", () => {
      if (state.historyObsId) {
        window.SciencePanel.loadFromObservation(state.historyObsId, true);
        return;
      }
      if (!state.activeSession) return toast("Activa primero una sesión.", "error");
      window.SciencePanel.load(state.activeSession.id, true);
    });
  }

  async function checkDuplicateObservation(planet, obsDate = "") {
    const banner = $("duplicateCheckBanner");
    if (!banner) return;
    const clean = (planet || "").trim();
    if (clean.length < 2) {
      banner.classList.add("hidden");
      return;
    }
    try {
      const params = new URLSearchParams({ planet: clean });
      if (obsDate) params.set("date", obsDate);
      const res = await apiJson(`/api/observations/check?${params}`);
      banner.classList.remove("hidden", "new", "warn", "exact");
      if (res.level === "exact_duplicate") {
        banner.classList.add("exact");
        const first = res.exact_matches[0] || {};
        banner.innerHTML = `🔴 <strong>Posible duplicado exacto:</strong> ya tienes <strong>${res.count}</strong> observación(es) de <code>${res.star_name}</code>, incluyendo la <strong>misma fecha ${res.observation_date}</strong> (estado: <code>${first.status || "?"}</code>).`;
      } else if (res.level === "already_observed") {
        banner.classList.add("warn");
        const prevDates = (res.matches || []).map((m) => m.observation_date).filter(Boolean).slice(0, 5);
        const datesText = prevDates.length ? prevDates.map((d) => `<code>${d}</code>`).join(", ") : "<code>—</code>";
        const currentDateNote = obsDate ? ` Fecha actual: <code>${obsDate}</code>.` : "";
        banner.innerHTML = `🟡 <strong>Ya observado anteriormente:</strong> tienes <strong>${res.count}</strong> observación(es) de <code>${res.star_name}</code> (fechas: ${datesText}; ${res.submitted_count} enviada(s) a AAVSO).${currentDateNote}`;
      } else {
        banner.classList.add("new");
        banner.innerHTML = `🟢 <strong>Nuevo objetivo:</strong> aún no tienes observaciones previas de <code>${clean}</code> en tu historial.`;
      }
    } catch (_) {
      banner.classList.add("hidden");
    }
  }

  if ($("sessPlanet")) {
    let dupTimer = null;
    $("sessPlanet").addEventListener("input", () => {
      clearTimeout(dupTimer);
      const d = ($("sessObsDate") ? $("sessObsDate").value.trim() : "") || state.pendingObsDate;
      dupTimer = setTimeout(() => checkDuplicateObservation($("sessPlanet").value, d), 300);
    });
  }
  if ($("sessObsDate")) {
    let dupDateTimer = null;
    $("sessObsDate").addEventListener("input", () => {
      state.pendingObsDate = $("sessObsDate").value.trim();
      clearTimeout(dupDateTimer);
      dupDateTimer = setTimeout(() => checkDuplicateObservation($("sessPlanet").value, state.pendingObsDate), 300);
    });
  }

  function applyReadmeFields(fields, sourceName = "README.txt") {
    if (!fields || !Object.keys(fields).length) return;
    if (fields.observation_date) {
      state.pendingObsDate = fields.observation_date;
      if ($("sessObsDate")) $("sessObsDate").value = fields.observation_date;
      if ($("obsDateInput")) $("obsDateInput").value = fields.observation_date;
    }
    const planetOnly = (fields.planet_name || "").trim();
    const hostOnly = (fields.host_star || planetOnly.replace(/\s+[b-z]$/i, "")).trim();
    if (planetOnly) {
      $("sessPlanet").value = planetOnly;
      $("nasaPlanetInput").value = planetOnly;
      const now = new Date();
      const yyyy = now.getFullYear();
      const mm = String(now.getMonth() + 1).padStart(2, "0");
      const dd = String(now.getDate()).padStart(2, "0");
      $("sessName").value = `${planetOnly} (${yyyy}-${mm}-${dd})`;
      checkDuplicateObservation(planetOnly, state.pendingObsDate);
    }
    if (hostOnly) {
      $("hostStarInput").value = hostOnly;
    }
    if (fields.primary_obscode && !$("sessObscode").value) $("sessObscode").value = fields.primary_obscode;
    if (fields.telescope) {
      const sel = $("sessTelescope");
      const hasOpt = Array.from(sel.options).some((o) => o.value === fields.telescope);
      if (hasOpt) sel.value = fields.telescope;
    }
    toast(`Campos autorrellenados desde ${sourceName}.`, "success");
  }

  async function pickFolderInto(inputId) {
    try {
      const res = await apiJson("/api/utils/pick-folder", { method: "POST" });
      if (res.cancelled) return;
      $(inputId).value = res.path;
      if (res.readme_fields && Object.keys(res.readme_fields).length) {
        applyReadmeFields(res.readme_fields, res.readme_name || "README.txt");
      } else {
        toast("Carpeta seleccionada.", "success");
      }
    } catch (err) {
      toast(err.message, "error");
    }
  }

  if ($("browseFitsDirBtn")) {
    $("browseFitsDirBtn").addEventListener("click", () => pickFolderInto("sessFitsDir"));
  }
  if ($("browseColabDirBtn")) {
    $("browseColabDirBtn").addEventListener("click", () => pickFolderInto("sessColabDir"));
  }
  if ($("readmeTxtInput")) {
    $("readmeTxtInput").addEventListener("change", async (e) => {
      const file = e.target.files[0];
      if (!file) return;
      const fd = new FormData();
      fd.append("file", file);
      try {
        const resp = await fetch("/api/utils/parse-readme-txt", { method: "POST", body: fd });
        const data = await resp.json();
        if (!resp.ok) throw new Error(data.detail || "No se pudo leer el archivo .txt.");
        if (Object.keys(data.fields || {}).length) {
          applyReadmeFields(data.fields, data.filename || file.name);
        } else {
          toast("Se leyó el .txt pero no se encontraron campos OBJECT/DATE/OBSCODE.", "info");
        }
      } catch (err) {
        toast(err.message, "error");
      }
    });
  }

  // Paso 2: Estrellas, NASA Archive y cartas AAVSO/NextFinder
  $("pickTargetBtn").addEventListener("click", () => window.FitsViewer.setMode("target"));
  $("pickCompBtn").addEventListener("click", () => window.FitsViewer.setMode("comp"));
  $("clearStarsBtn").addEventListener("click", () => window.FitsViewer.clear());
  $("colormapSelect").addEventListener("change", () => {
    if (state.activeSession && state.activeFitsList.length) {
      window.FitsViewer.loadImage(state.activeSession.id, state.activeFitsList[0], $("colormapSelect").value);
    }
  });

  document.querySelectorAll(".chart-tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".chart-tab").forEach((b) => b.classList.toggle("active", b === btn));
      const isAavso = btn.dataset.chart === "aavso";
      $("chartAavsoPanel").classList.toggle("hidden", !isAavso);
      $("chartNextfinderPanel").classList.toggle("hidden", isAavso);
    });
  });

  $("lookupNasaBtn").addEventListener("click", async () => {
    const name = $("nasaPlanetInput").value.trim();
    if (!name) return toast("Introduce el nombre del exoplaneta.", "error");
    try {
      const data = await apiJson(`/api/nasa/planet?name=${encodeURIComponent(name)}`);
      state.planetaryParams = data.planetary_parameters;
      state.nasaCoords = { ra: data.ra_deg, dec: data.dec_deg };
      $("hostStarInput").value = data.host_star;
      const banner = $("nasaParamsSummary");
      banner.classList.remove("hidden");
      banner.innerHTML = `<strong>${data.planet_name}</strong> · Estrella: ${data.host_star} · Periodo: ${data.planetary_parameters["Orbital Period (days)"]} d · Rp/Rs: ${data.planetary_parameters["Ratio of Planet to Stellar Radius (Rp/Rs)"]}`;
      toast(`Parámetros cargados para ${data.planet_name}.`, "success");
    } catch (err) {
      toast(err.message, "error");
    }
  });

  $("loadChartsBtn").addEventListener("click", async () => {
    if (!state.activeSession) return toast("Activa primero una sesión.", "error");
    const star = $("hostStarInput").value.trim();
    if (!star) return toast("Indica la estrella anfitriona (ej. HAT-P-32).", "error");
    try {
      const params = new URLSearchParams({
        star_name: star,
        planet_name: $("nasaPlanetInput").value.trim(),
      });
      if (state.nasaCoords.ra !== null) params.set("ra_deg", state.nasaCoords.ra);
      if (state.nasaCoords.dec !== null) params.set("dec_deg", state.nasaCoords.dec);
      const data = await apiJson(`/api/sessions/${state.activeSession.id}/charts?${params}`);
      if (data.planetary_parameters) {
        state.planetaryParams = data.planetary_parameters;
        state.activeSession.planetary_params = data.planetary_parameters;
        if (data.resolved_star) $("hostStarInput").value = data.resolved_star;
        if (data.resolved_planet) $("nasaPlanetInput").value = data.resolved_planet;
        if (data.ra_deg !== null && data.dec_deg !== null) {
          state.nasaCoords = { ra: data.ra_deg, dec: data.dec_deg };
        }
        const banner = $("nasaParamsSummary");
        banner.classList.remove("hidden");
        banner.innerHTML = `<strong>${data.resolved_planet || data.planetary_parameters["Planet Name"] || ""}</strong> · Estrella: ${data.resolved_star || "—"} · RA: ${data.planetary_parameters["Target Star RA"] || "—"} · Dec: ${data.planetary_parameters["Target Star Dec"] || "—"} · Periodo: ${data.planetary_parameters["Orbital Period (days)"] || "—"} d`;
      }
      $("chartAavsoPanel").innerHTML = data.aavso_image_url
        ? `<img src="${data.aavso_image_url}" alt="Carta AAVSO VSP" />`
        : `<p class="muted">AAVSO VSP no disponible: ${data.aavso_error || "sin imagen"}</p>`;
      if (data.nextfinder_url) {
        const nfUrl = data.nextfinder_url;
        $("chartNextfinderPanel").innerHTML = `
          <div style="width:100%">
            <div class="nextfinder-toolbar">
              <div class="actions">
                <button type="button" class="btn small secondary" id="toggleNextfinderInteractBtn" title="Bloquea o activa el ratón sobre NextFinder para evitar que salte su menú al pasar sobre las estrellas">🔒 Solo vista (menú bloqueado)</button>
                <button type="button" class="btn small ghost" id="expandNextfinderBtn" title="Abrir NextFinder en ventana ampliada">⛶ Ampliar carta</button>
              </div>
              <a href="${nfUrl}" target="_blank" rel="noopener" class="nextfinder-hint" style="color:#60a5fa;text-decoration:none">Abrir en pestaña nueva ↗</a>
            </div>
            <div id="nextfinderFrameWrap" class="nextfinder-frame-wrap locked">
              <iframe src="${nfUrl}" title="NextFinder"></iframe>
            </div>
          </div>
        `;
        const toggleBtn = $("toggleNextfinderInteractBtn");
        const frameWrap = $("nextfinderFrameWrap");
        if (toggleBtn && frameWrap) {
          toggleBtn.addEventListener("click", () => {
            const locked = frameWrap.classList.toggle("locked");
            toggleBtn.textContent = locked
              ? "🔒 Solo vista (menú bloqueado)"
              : "🔓 Controles activos";
            toggleBtn.classList.toggle("secondary", locked);
            toggleBtn.classList.toggle("primary", !locked);
          });
        }
        const expandBtn = $("expandNextfinderBtn");
        if (expandBtn) {
          expandBtn.addEventListener("click", () => {
            const modal = $("nextfinderModal");
            const modalFrame = $("nextfinderModalFrame");
            const extLink = $("nextfinderModalExternalLink");
            if (!modal || !modalFrame) return;
            modalFrame.src = nfUrl;
            if (extLink) extLink.href = nfUrl;
            modal.classList.remove("hidden");
          });
        }
      } else {
        $("chartNextfinderPanel").innerHTML = `<p class="muted">Busca primero el planeta en NASA Exoplanet Archive para obtener RA/Dec y cargar NextFinder.</p>`;
      }
      toast("Cartas de referencia actualizadas.", "success");
      if ($("autoDetectToggle") && $("autoDetectToggle").checked) {
        await runAutoDetectStars();
      }
    } catch (err) {
      toast(err.message, "error");
    }
  });

  function renderAutoDetectSummary() {
    const notesBox = $("autoDetectNotes");
    const res = state.lastAutoDetect;
    if (!notesBox || !res) return;
    notesBox.classList.remove("hidden");
    const titleLabel = res.target_source === "nextastro_platesolve"
      ? "✅ Plate-solving NextAstro (oficial EXOTIC)"
      : res.target_source === "gaia_dr3_platesolve"
        ? "✅ Plate-solving Gaia DR3"
        : "⚠ Respaldo sin WCS (verifica visualmente)";

    const details = res.comp_details || [];
    const chipsHtml = (res.comp_coords || [])
      .map((coords, idx) => {
        const meta = details[idx] || {};
        const labelText = meta.label ? ` (${meta.label})` : "";
        return `<span class="comp-chip"><strong>C${idx + 1}</strong> <code>${JSON.stringify(coords)}</code>${labelText} <button type="button" class="comp-replace-btn" data-replace-idx="${idx}" title="Descartar esta estrella y elegir otra en su lugar">↻ Cambiar</button></span>`;
      })
      .join("");

    const excludedNote = state.excludedComps.length
      ? `<span class="muted"> · ${state.excludedComps.length} descartada(s)</span> <button type="button" class="link-btn" id="resetExcludedCompsBtn">Resetear descartadas</button>`
      : "";

    notesBox.innerHTML = `
      <strong>${titleLabel}:</strong> Objetivo <code>${JSON.stringify(res.target_coords)}</code>${excludedNote}
      <div class="comp-chips">${chipsHtml || '<span class="muted">Sin comparaciones.</span>'}</div>
      ${(res.notes || []).join(" · ")}<br/>
      <span class="muted">Pulsa <strong>↻ Cambiar</strong> en cualquier comparación que no te guste para sustituirla por otra automáticamente.</span>
    `;

    notesBox.querySelectorAll("[data-replace-idx]").forEach((btn) => {
      btn.addEventListener("click", () => replaceCompStar(parseInt(btn.dataset.replaceIdx, 10), btn));
    });
    const resetBtn = $("resetExcludedCompsBtn");
    if (resetBtn) {
      resetBtn.addEventListener("click", () => {
        state.excludedComps = [];
        toast("Lista de estrellas descartadas limpiada.", "info");
        renderAutoDetectSummary();
      });
    }
  }

  async function replaceCompStar(idx, btnEl) {
    if (!state.activeSession || !state.lastAutoDetect) return;
    const oldCoords = state.lastAutoDetect.comp_coords[idx];
    if (!oldCoords) return;

    if (btnEl) {
      btnEl.disabled = true;
      btnEl.textContent = "…";
    }

    // Añadir la estrella rechazada a la lista de exclusiones
    state.excludedComps.push([oldCoords[0], oldCoords[1]]);
    const keptComps = state.lastAutoDetect.comp_coords.filter((_, i) => i !== idx);
    const excludeAll = [...keptComps, ...state.excludedComps];

    try {
      const payload = {
        num_comps: 1,
        use_aavso_vsp: true,
        exclude_coords: excludeAll,
      };
      if (state.nasaCoords.ra !== null) payload.ra_deg = state.nasaCoords.ra;
      if (state.nasaCoords.dec !== null) payload.dec_deg = state.nasaCoords.dec;

      const res = await apiJson(`/api/sessions/${state.activeSession.id}/fits/auto-detect`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });

      if (!res.comp_coords || !res.comp_coords.length) {
        toast("No se encontraron más estrellas de comparación disponibles en el campo.", "error");
        renderAutoDetectSummary();
        return;
      }

      const newCoords = res.comp_coords[0];
      const newDetail = (res.comp_details && res.comp_details[0]) || { coords: newCoords, source: "replacement" };

      state.lastAutoDetect.comp_coords[idx] = newCoords;
      state.lastAutoDetect.comp_details = state.lastAutoDetect.comp_details || [];
      state.lastAutoDetect.comp_details[idx] = newDetail;

      window.FitsViewer.setCoords(state.lastAutoDetect.target_coords, state.lastAutoDetect.comp_coords);
      renderAutoDetectSummary();
      toast(`C${idx + 1} reemplazada: ${JSON.stringify(oldCoords)} → ${JSON.stringify(newCoords)}.`, "success");
    } catch (err) {
      toast(err.message, "error");
      renderAutoDetectSummary();
    }
  }

  async function runAutoDetectStars() {
    if (!state.activeSession) return toast("Activa primero una sesión.", "error");
    const btn = $("autoDetectBtn");
    const notesBox = $("autoDetectNotes");
    const originalHtml = btn ? btn.innerHTML : "✨ Autodetectar estrellas ahora";
    if (btn) {
      btn.disabled = true;
      btn.classList.add("loading");
      btn.innerHTML = `<span class="btn-spinner" aria-hidden="true"></span>Autodetectando...`;
    }
    if (notesBox) {
      notesBox.classList.remove("hidden");
      notesBox.innerHTML = `<span class="btn-spinner" aria-hidden="true"></span>Buscando estrella objetivo y comparaciones (NextAstro / Gaia DR3)...`;
    }
    try {
      const payload = {
        num_comps: 5,
        use_aavso_vsp: true,
        exclude_coords: state.excludedComps,
      };
      if (state.nasaCoords.ra !== null) payload.ra_deg = state.nasaCoords.ra;
      if (state.nasaCoords.dec !== null) payload.dec_deg = state.nasaCoords.dec;
      const res = await apiJson(`/api/sessions/${state.activeSession.id}/fits/auto-detect`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      state.lastAutoDetect = res;
      window.FitsViewer.setCoords(res.target_coords, res.comp_coords);
      renderAutoDetectSummary();
      toast(`Detectados objetivo ${JSON.stringify(res.target_coords)} y ${res.comp_coords.length} estrellas de comparación.`, "success");
    } catch (err) {
      if (notesBox) {
        notesBox.classList.remove("hidden");
        notesBox.innerHTML = `<strong>Error en autodetección:</strong> ${err.message}`;
      }
      toast(err.message, "error");
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.classList.remove("loading");
        btn.innerHTML = originalHtml;
      }
    }
  }

  if ($("autoDetectBtn")) {
    $("autoDetectBtn").addEventListener("click", runAutoDetectStars);
  }
  if ($("autoDetectToggle")) {
    $("autoDetectToggle").addEventListener("change", () => {
      if ($("autoDetectToggle").checked && state.activeSession) {
        runAutoDetectStars();
      }
    });
  }

  $("saveInitsBtn").addEventListener("click", async () => {
    if (!state.activeSession) return toast("Activa primero una sesión.", "error");
    try {
      const targetCoords = JSON.parse($("targetCoordsInput").value);
      const compCoords = JSON.parse($("compCoordsInput").value);
      const res = await apiJson(`/api/sessions/${state.activeSession.id}/inits`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          target_coords: targetCoords,
          comp_coords: compCoords,
          planetary_params: state.planetaryParams,
          observation_date: $("obsDateInput").value.trim(),
          telescope: state.activeSession.telescope,
        }),
      });
      state.activeSession = res.session;
      $("runMetaText").textContent = `Archivo listo: ${res.inits_file_path}`;
      updateActivePill();
      toast("inits.json generado correctamente.", "success");
    } catch (err) {
      toast(`Verifica las coordenadas [x,y] y [[x1,y1],[x2,y2]]: ${err.message}`, "error");
    }
  });

  const THINKING_FRAMES = ["|", "/", "-", "\\"];
  const THINKING_LINE_RE = /^\s*Thinking\s+[-\\|/]/;

  function renderRunLogsWithSpinner() {
    const rawLogs = state.lastRunLogs || [];
    if (!rawLogs.length) {
      $("runLogs").textContent = "Sin salida aún.";
      return;
    }
    // Colapsar líneas Thinking consecutivas y animar la última si sigue en RUNNING
    const compact = [];
    for (const line of rawLogs) {
      if (THINKING_LINE_RE.test(line) && compact.length && THINKING_LINE_RE.test(compact[compact.length - 1])) {
        compact[compact.length - 1] = line;
      } else {
        compact.push(line);
      }
    }
    if (state.lastRunStatus === "RUNNING" && compact.length && THINKING_LINE_RE.test(compact[compact.length - 1])) {
      const frame = THINKING_FRAMES[state.thinkingFrameIdx % THINKING_FRAMES.length];
      compact[compact.length - 1] = `Thinking ${frame} ...`;
    }
    const el = $("runLogs");
    const nearBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 60;
    el.textContent = compact.join("\n");
    if (nearBottom) el.scrollTop = el.scrollHeight;
  }

  function syncThinkingAnimation(isRunning) {
    if (isRunning && !state.thinkingAnimTimer) {
      state.thinkingAnimTimer = setInterval(() => {
        state.thinkingFrameIdx = (state.thinkingFrameIdx + 1) % THINKING_FRAMES.length;
        if (state.lastRunLogs.length && THINKING_LINE_RE.test(state.lastRunLogs[state.lastRunLogs.length - 1])) {
          renderRunLogsWithSpinner();
        }
      }, 120);
    } else if (!isRunning && state.thinkingAnimTimer) {
      clearInterval(state.thinkingAnimTimer);
      state.thinkingAnimTimer = null;
    }
  }

  // Paso 3: Ejecución EXOTIC
  async function pollRunStatus() {
    if (!state.activeSession) return;
    try {
      const data = await apiJson(`/api/sessions/${state.activeSession.id}/run/status`);
      const { job, session_status } = data;
      $("runStatusBadge").textContent = `ESTADO: ${job.status} (sesión: ${session_status})`;
      state.lastRunLogs = job.logs || [];
      state.lastRunStatus = job.status;
      renderRunLogsWithSpinner();
      syncThinkingAnimation(job.status === "RUNNING");
      $("cancelRunBtn").disabled = job.status !== "RUNNING";
      if (job.status !== "RUNNING" && state.runPollTimer) {
        clearInterval(state.runPollTimer);
        state.runPollTimer = null;
        if (job.status === "COMPLETED") {
          toast("EXOTIC finalizó correctamente. Revisa los resultados en la pestaña 4.", "success");
        }
      }
    } catch (_) {}
  }

  $("startRunBtn").addEventListener("click", async () => {
    if (!state.activeSession) return toast("Activa primero una sesión.", "error");
    try {
      await apiJson(`/api/sessions/${state.activeSession.id}/run`, { method: "POST" });
      $("cancelRunBtn").disabled = false;
      pollRunStatus();
      state.runPollTimer = setInterval(pollRunStatus, 2500);
      toast("EXOTIC iniciado en segundo plano.", "success");
    } catch (err) {
      toast(err.message, "error");
    }
  });

  $("cancelRunBtn").addEventListener("click", async () => {
    if (!state.activeSession) return;
    await apiJson(`/api/sessions/${state.activeSession.id}/run/cancel`, { method: "POST" });
    pollRunStatus();
  });

  // Paso 4: Valoración humana y envío a AAVSO
  async function submitDecision(decision) {
    if (!state.activeSession) return toast("Activa primero una sesión.", "error");
    const checklist = {};
    document.querySelectorAll(".rev-check").forEach((cb) => (checklist[cb.dataset.key] = cb.checked));
    try {
      const res = await apiJson(`/api/sessions/${state.activeSession.id}/review`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          decision,
          reviewer_name: $("reviewerNameInput").value,
          notes: $("reviewNotesInput").value,
          checklist,
        }),
      });
      state.activeSession.status = res.status;
      state.activeSession.review = res.review;
      window.ReviewPanel.updateGateUI(state.activeSession);
      updateActivePill();
      toast(res.message, decision === "APPROVED" ? "success" : "error");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  $("approveBtn").addEventListener("click", () => submitDecision("APPROVED"));
  $("rejectBtn").addEventListener("click", () => submitDecision("REJECTED"));

  $("submitAavsoBtn").addEventListener("click", async () => {
    if (!state.activeSession) return;
    try {
      const res = await apiJson(`/api/sessions/${state.activeSession.id}/aavso/submit`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          mode: $("submitModeSelect").value,
          dry_run: $("submitDryRunToggle").checked,
          launch_browser: true,
        }),
      });
      $("submitOutput").textContent = JSON.stringify(res, null, 2);
      toast(res.message || "Operación AAVSO completada.", res.ok ? "success" : "error");
      window.ReviewPanel.load(state.activeSession.id);
    } catch (err) {
      $("submitOutput").textContent = `ERROR: ${err.message}`;
      toast(err.message, "error");
    }
  });

  $("downloadZipBtn").addEventListener("click", () => {
    if (!state.activeSession) return;
    window.location.href = `/api/sessions/${state.activeSession.id}/aavso/package/download`;
  });

  if ($("openExternalBrowserBtn")) {
    $("openExternalBrowserBtn").addEventListener("click", async () => {
      if (!state.activeSession) return;
      try {
        const res = await apiJson(`/api/sessions/${state.activeSession.id}/aavso/open-external`, {
          method: "POST",
        });
        $("submitOutput").textContent = JSON.stringify(res, null, 2);
        toast(res.message, "success");
      } catch (err) {
        $("submitOutput").textContent = `ERROR: ${err.message}`;
        toast(err.message, "error");
      }
    });
  }

  $("generateCertBtn").addEventListener("click", async () => {
    if (!state.activeSession) return toast("Activa primero una sesión.", "error");
    try {
      const res = await apiJson(`/api/sessions/${state.activeSession.id}/certificate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ observer_name: $("certNameInput").value.trim() }),
      });
      $("downloadCertBtn").classList.remove("hidden");
      const box = $("certPreviewBox");
      box.classList.remove("hidden");
      box.innerHTML = `<img src="/api/sessions/${state.activeSession.id}/certificate/download?t=${Date.now()}" alt="Certificado de participación" />`;
      toast(`Certificado generado (${res.certificate.source === "official_template" ? "plantilla oficial" : "plantilla local"}).`, "success");
    } catch (err) {
      toast(err.message, "error");
    }
  });

  $("downloadCertBtn").addEventListener("click", () => {
    if (!state.activeSession) return;
    window.location.href = `/api/sessions/${state.activeSession.id}/certificate/download`;
  });

  function applyDefaultUserProfileToForms(forceObscode = false) {
    const { observer_name, primary_obscode } = state.userProfile;
    const sessObs = $("sessObscode");
    if (sessObs && primary_obscode && (forceObscode || !sessObs.value.trim())) {
      sessObs.value = primary_obscode;
    }
    const revInput = $("reviewerNameInput");
    if (revInput && observer_name && !revInput.value.trim()) {
      revInput.value = observer_name;
    }
    const certInput = $("certNameInput");
    if (certInput && observer_name && !certInput.value.trim()) {
      certInput.value = observer_name;
    }
  }

  function renderUpdateAlert(res) {
    const pill = $("updateAlertPill");
    const banner = $("updateAlertBanner");
    if (!pill || !banner) return;
    if (res && res.ok && res.update_available) {
      const fromSha = (res.installed_commit || "?").slice(0, 8);
      const toSha = (res.latest_commit || "?").slice(0, 8);
      const dateStr = res.latest_commit_date ? ` (${res.latest_commit_date.slice(0, 10)})` : "";
      const msgStr = res.latest_commit_message ? ` — ${res.latest_commit_message}` : "";
      pill.classList.remove("hidden");
      banner.classList.remove("hidden");
      banner.innerHTML = `<strong>⚠ Actualización disponible de EXOTIC (Colab / GitHub):</strong> <code>${fromSha}</code> → <code>${toSha}</code>${dateStr}${msgStr}. Pulsa <strong>Actualizar EXOTIC en .venv-exotic</strong> para instalarla.`;
    } else {
      pill.classList.add("hidden");
      banner.classList.add("hidden");
      banner.innerHTML = "";
    }
  }

  async function checkUpdatesOnStartup() {
    try {
      const res = await apiJson("/api/exotic/check-updates");
      renderUpdateAlert(res);
    } catch (_) {
      // No bloquear ni molestar si no hay conexión al arrancar
    }
  }

  if ($("updateAlertPill")) {
    $("updateAlertPill").addEventListener("click", () => switchTab("settings"));
  }

  // Ajustes AAVSO & Sincronización Colab
  async function loadAavsoConfig() {
    try {
      const { config } = await apiJson("/api/aavso/config");
      state.userProfile.observer_name = config.observer_name || "";
      state.userProfile.primary_obscode = config.primary_obscode || "";
      window.AppUserProfile = state.userProfile;

      if ($("cfgObserverName")) $("cfgObserverName").value = config.observer_name || "";
      $("cfgObscode").value = config.primary_obscode || "";
      $("cfgSecObscodes").value = config.secondary_obscodes || "";
      $("cfgMode").value = config.mode || "exosite_assisted";
      $("cfgApiBaseUrl").value = config.api_base_url || "";
      $("cfgApiSubmitPath").value = config.api_submit_path || "";
      $("cfgDryRun").checked = Boolean(config.api_dry_run);
      $("tokenStatusLabel").textContent = config.api_token_configured
        ? `(Configurado: ${config.api_token_masked})`
        : "(Sin token configurado)";
      if ($("cfgAavsoUsername")) $("cfgAavsoUsername").value = config.aavso_username || "";
      if ($("aavsoPwStatusLabel")) {
        $("aavsoPwStatusLabel").textContent = config.aavso_password_configured
          ? "(Guardada)"
          : "(Sin guardar)";
      }
      $("submitModeSelect").value = config.mode || "exosite_assisted";
      $("submitDryRunToggle").checked = Boolean(config.api_dry_run);
      applyDefaultUserProfileToForms(false);
    } catch (err) {
      toast(err.message, "error");
    }
  }

  $("aavsoConfigForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      const payload = {
        observer_name: $("cfgObserverName") ? $("cfgObserverName").value.trim() : "",
        primary_obscode: $("cfgObscode").value.trim(),
        secondary_obscodes: $("cfgSecObscodes").value.trim(),
        mode: $("cfgMode").value,
        api_base_url: $("cfgApiBaseUrl").value.trim(),
        api_submit_path: $("cfgApiSubmitPath").value.trim(),
        api_dry_run: $("cfgDryRun").checked,
      };
      const newToken = $("cfgApiToken").value.trim();
      if (newToken) payload.api_token = newToken;
      if ($("cfgAavsoUsername")) payload.aavso_username = $("cfgAavsoUsername").value.trim();
      const newPw = $("cfgAavsoPassword") ? $("cfgAavsoPassword").value : "";
      if (newPw) payload.aavso_password = newPw;

      await apiJson("/api/aavso/config", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      $("cfgApiToken").value = "";
      if ($("cfgAavsoPassword")) $("cfgAavsoPassword").value = "";
      await loadAavsoConfig();
      applyDefaultUserProfileToForms(true);
      toast("Configuración de AAVSO guardada.", "success");
    } catch (err) {
      toast(err.message, "error");
    }
  });

  $("testAavsoApiBtn").addEventListener("click", async () => {
    try {
      const res = await apiJson("/api/aavso/test-api", { method: "POST" });
      $("aavsoTestResult").textContent = JSON.stringify(res, null, 2);
      toast(res.message, res.ok ? "success" : "error");
    } catch (err) {
      $("aavsoTestResult").textContent = err.message;
    }
  });

  async function loadExoticStatus() {
    try {
      const data = await apiJson("/api/exotic/status");
      const env = data.environment;
      const nb = data.notebook;
      const shortSha = env.commit_sha ? ` (${env.commit_sha.slice(0, 8)})` : "";
      $("exoticEnvBadge").textContent = env.ready
        ? `EXOTIC v${env.exotic_version || "?"}${shortSha}`
        : "EXOTIC .venv-exotic no instalado";
      $("exoticSyncStatus").innerHTML = nb
        ? `<strong>Versión instalada:</strong> ${env.ready ? `<code>EXOTIC ${env.exotic_version || "?"}</code>${env.commit_sha ? ` · commit <code>${env.commit_sha.slice(0, 8)}</code>` : ""}` : "No instalada"}<br/><strong>Notebook:</strong> ${nb.notebook_name} (${nb.last_updated_label || "sin fecha"})<br/><strong>Rama detectada:</strong> <code>${nb.detected_branch}</code><br/><strong>Entorno .venv-exotic:</strong> ${env.ready ? "Instalado" : "Pendiente (ejecuta scripts/setup_environments.ps1)"}`
        : `No se pudo leer el notebook: ${data.notebook_error}`;
    } catch (err) {
      $("exoticSyncStatus").textContent = err.message;
    }
  }

  if ($("checkGithubUpdatesBtn")) {
    $("checkGithubUpdatesBtn").addEventListener("click", async () => {
      $("syncOutput").textContent = "Consultando GitHub...";
      try {
        const res = await apiJson("/api/exotic/check-updates");
        renderUpdateAlert(res);
        $("syncOutput").textContent = JSON.stringify(res, null, 2);
        toast(res.message, res.update_available ? "info" : (res.ok ? "success" : "error"));
      } catch (err) {
        $("syncOutput").textContent = err.message;
        toast(err.message, "error");
      }
    });
  }

  async function loadObsConfig() {
    try {
      const cfg = await apiJson("/api/observations/config");
      if ($("cfgObsDbPath")) $("cfgObsDbPath").value = cfg.is_custom_path ? cfg.db_path : "";
      if ($("cfgObsWebhookUrl")) $("cfgObsWebhookUrl").value = cfg.webhook_url || "";
    } catch (_) {}
  }

  if ($("obsConfigForm")) {
    $("obsConfigForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const payload = {
          observations_db_path: $("cfgObsDbPath").value.trim(),
          observations_webhook_url: $("cfgObsWebhookUrl").value.trim(),
        };
        const secret = $("cfgObsWebhookSecret").value.trim();
        if (secret) payload.observations_webhook_secret = secret;
        await apiJson("/api/observations/config", {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        $("cfgObsWebhookSecret").value = "";
        toast("Configuración de BD / Webhook guardada.", "success");
        if (window.HistoryPanel) window.HistoryPanel.load();
      } catch (err) {
        toast(err.message, "error");
      }
    });
  }

  $("syncNotebookBtn").addEventListener("click", async () => {
    try {
      const res = await apiJson("/api/exotic/sync", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ apply_settings: true, install_update: false }),
      });
      $("syncOutput").textContent = JSON.stringify(res, null, 2);
      loadExoticStatus();
      toast("Notebook analizado y configuración sincronizada.", "success");
    } catch (err) {
      $("syncOutput").textContent = err.message;
    }
  });

  $("updateExoticPkgBtn").addEventListener("click", async () => {
    toast("Iniciando actualización de EXOTIC en .venv-exotic...", "info");
    try {
      const res = await apiJson("/api/exotic/sync", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ apply_settings: true, install_update: true }),
      });
      $("syncOutput").textContent = JSON.stringify(res, null, 2);
      loadExoticStatus();
      checkUpdatesOnStartup();
      toast(res.install_result?.message || "Proceso finalizado.", res.install_result?.ok ? "success" : "error");
    } catch (err) {
      $("syncOutput").textContent = err.message;
    }
  });

  $("uploadNotebookInput").addEventListener("change", async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    try {
      const resp = await fetch("/api/exotic/upload-notebook", { method: "POST", body: fd });
      const data = await resp.json();
      if (!resp.ok) throw new Error(data.detail || "Error al subir notebook.");
      $("syncOutput").textContent = JSON.stringify(data, null, 2);
      loadExoticStatus();
      toast("Nueva versión de Colab analizada y aplicada.", "success");
    } catch (err) {
      toast(err.message, "error");
    }
  });

  const nfModal = $("nextfinderModal");
  const closeNfModalBtn = $("closeNextfinderModalBtn");
  const closeNextfinderModal = () => {
    if (!nfModal) return;
    nfModal.classList.add("hidden");
    const modalFrame = $("nextfinderModalFrame");
    if (modalFrame) modalFrame.src = "about:blank";
  };
  if (closeNfModalBtn) closeNfModalBtn.addEventListener("click", closeNextfinderModal);
  if (nfModal) {
    nfModal.addEventListener("click", (e) => {
      if (e.target === nfModal) closeNextfinderModal();
    });
  }
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && nfModal && !nfModal.classList.contains("hidden")) {
      closeNextfinderModal();
    }
  });

  window.openHistoryObservation = async (obsId, tabName) => {
    state.historyObsId = obsId;
    try {
      document.querySelectorAll(".tab-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === tabName));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === `tab-${tabName}`));

      if (tabName === "review") {
        const data = await window.ReviewPanel.loadFromObservation(obsId);
        const pName = (data && data.observation && data.observation.planet_name) || "";
        const obsDate = (data && data.observation && data.observation.observation_date) || "";
        $("activeSessionPill").textContent = `Historial: ${pName} (${obsDate}) · [SOLO CONSULTA]`;
        toast(`Abierta curva de ${pName} desde el Historial (solo consulta).`, "info");
      } else if (tabName === "science") {
        const data = await window.SciencePanel.loadFromObservation(obsId, false);
        const pName = (data && data.planet_name) || "";
        $("activeSessionPill").textContent = `Historial: ${pName || `Obs #${obsId}`} · [SOLO CONSULTA]`;
        toast(`Ficha científica de ${pName || "la observación"} cargada desde el Historial.`, "info");
      }
    } catch (err) {
      toast(err.message || "No se pudo abrir la observación desde el Historial.", "error");
    }
  };

  // Arranque inicial
  loadAavsoConfig();
  loadSessions();
  loadExoticStatus();
  checkUpdatesOnStartup();
  window.FitsViewer.render();
})();
