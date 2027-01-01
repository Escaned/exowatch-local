/**
 * Panel de valoración humana de resultados y puerta de aprobación antes de AAVSO.
 */
window.ReviewPanel = (() => {
  function drawLightcurve(points) {
    const canvas = document.getElementById("lightcurveCanvas");
    const ctx = canvas.getContext("2d");
    const W = canvas.width;
    const H = canvas.height;
    ctx.clearRect(0, 0, W, H);
    ctx.fillStyle = "#050811";
    ctx.fillRect(0, 0, W, H);

    if (!points || points.length === 0) {
      ctx.fillStyle = "#94a3c8";
      ctx.font = "14px Segoe UI";
      ctx.textAlign = "center";
      ctx.fillText("Sin datos numéricos de curva de luz todavía", W / 2, H / 2);
      return;
    }

    const pad = 42;
    const xs = points.map((p) => p.time);
    const ys = points.map((p) => p.flux);
    const xMin = Math.min(...xs);
    const xMax = Math.max(...xs);
    const yMin = Math.min(...ys);
    const yMax = Math.max(...ys);
    const xSpan = xMax - xMin || 1;
    const ySpan = yMax - yMin || 0.01;

    // Ejes
    ctx.strokeStyle = "#2a375f";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(pad, 16);
    ctx.lineTo(pad, H - pad);
    ctx.lineTo(W - 18, H - pad);
    ctx.stroke();

    ctx.fillStyle = "#94a3c8";
    ctx.font = "11px Segoe UI";
    ctx.textAlign = "right";
    ctx.fillText(yMax.toFixed(4), pad - 6, 22);
    ctx.fillText(yMin.toFixed(4), pad - 6, H - pad);
    ctx.textAlign = "center";
    ctx.fillText(`BJD ${xMin.toFixed(3)} → ${xMax.toFixed(3)}`, W / 2, H - 14);

    // Puntos + barras de error
    points.forEach((p) => {
      const px = pad + ((p.time - xMin) / xSpan) * (W - pad - 22);
      const py = H - pad - ((p.flux - yMin) / ySpan) * (H - pad - 24);
      if (p.error) {
        const ey = (p.error / ySpan) * (H - pad - 24);
        ctx.strokeStyle = "rgba(79, 140, 255, 0.4)";
        ctx.beginPath();
        ctx.moveTo(px, Math.max(16, py - ey));
        ctx.lineTo(px, Math.min(H - pad, py + ey));
        ctx.stroke();
      }
      ctx.fillStyle = "#60a5fa";
      ctx.beginPath();
      ctx.arc(px, py, 3, 0, Math.PI * 2);
      ctx.fill();
    });
  }

  const METRIC_HELP = {
    "Archivo": {
      body: "Es el archivo de texto estandarizado que genera EXOTIC con todas las medidas de brillo de la estrella (fecha BJD, flujo relativo e incertidumbre). Este es el fichero principal que se sube a AAVSO sin modificar sus columnas.",
      tip: "Consejo: comprueba que el nombre del planeta y la fecha del archivo coinciden con tu observación.",
    },
    "Objeto": {
      body: "Indica el exoplaneta observado (por ejemplo, Qatar-1 b o WASP-36 b). Se lee de la cabecera del archivo AAVSO_*.txt y, si no viene allí, del nombre guardado en tu sesión.",
      tip: "Consejo: verifica que corresponde al planeta que analizaste antes de aprobar el envío.",
    },
    "#OBSCODE": {
      body: "Es tu código personal de observador de AAVSO. Permite que la base de datos te acredite la observación y te incluya en posibles artículos científicos.",
      tip: "Consejo: si sale FALTA o N/A, configúralo en Ajustes y Colab (Código AAVSO) antes de enviar.",
    },
    "Puntos": {
      body: "Número total de imágenes válidas (medidas de fotometría) que EXOTIC logró usar para construir la curva de luz tras descartar tomas defectuosas o mal alineadas.",
      tip: "Consejo: cuantos más puntos tengas (ideal 40–100+ repartidos antes, durante y después del tránsito), más fiable será el ajuste. Con pocos puntos (<25) la curva suele tener mucho ruido.",
    },
    "Profundidad aprox.": {
      body: "Estimación rápida de cuánto bajó el brillo de la estrella durante el tránsito (mediana del flujo menos el valor mínimo observado). En un tránsito típico de Júpiter caliente suele ser de 0.01 a 0.03 (1%–3%).",
      tip: "Consejo: compárala con la curva FinalLightCurve y el error medio; si un único punto cae demasiado por ruido, este valor puede parecer mayor de lo real.",
    },
    "Error medio": {
      body: "Incertidumbre fotométrica promedio de cada medida de la curva de luz. Cuanto más pequeño sea este número, más precisa es la observación.",
      tip: "Consejo: idealmente el Error medio debe ser claramente menor que la Profundidad aprox. Si el error es mayor o parecido a la profundidad, el tránsito puede quedar oculto por el ruido.",
    },
    "Filtro": {
      body: "Indica el filtro óptico utilizado en el telescopio durante la captura (según los códigos estándar de AAVSO). Por ejemplo, 'CV' significa Clear / sin filtro calibrado a banda V.",
      tip: "Consejo: MicroObservatory suele usar 'CV' (Clear) o 'Clear'. AAVSO exige que este campo esté informado correctamente.",
    },
    "Cobertura (h)": {
      body: "Duración total en horas desde la primera imagen válida hasta la última. Incluye el tiempo antes del tránsito, el tránsito en sí y el tiempo posterior (baseline).",
      tip: "Consejo: para que EXOTIC fije bien el nivel 1.0 de la estrella, conviene tener al menos 30–60 min antes y después del tránsito (normalmente > 2.5 h en total).",
    },
    "Prof. robusta (p90-p10)": {
      body: "Diferencia entre el percentil 90% y el percentil 10% del flujo. Es mucho más resistente a nubes o puntos extremos (outliers) que la fórmula simple 'mediana - mínimo'.",
      tip: "Consejo: compárala con 'Prof. NASA esperada'. Si es muchísimo mayor, suele haber ruido o deriva atmosférica.",
    },
    "Prof. NASA esperada": {
      body: "Profundidad teórica de tránsito calculada como (Rp/R*)² a partir de los parámetros oficiales del NASA Exoplanet Archive para este planeta.",
      tip: "Consejo: si tu profundidad medida está cerca (entre 0.6× y 1.5×), la señal es coherente con el planeta real.",
    },
    "SNR (Prof/Error)": {
      body: "Relación señal/ruido aproximada por punto (Profundidad ÷ Error medio). Mide si la caída del tránsito sobresale claramente sobre la incertidumbre de cada medida.",
      tip: "Consejo: SNR ≥ 2.0 es buena; entre 1.0 y 2.0 es moderada; por debajo de 1.0 el ruido por punto supera a la caída del tránsito.",
    },
    "RMS / Dispersión": {
      body: "Dispersión real estimada del flujo fuera de tránsito (mediante MAD sobre la mitad superior de los puntos) o RMS residual reportado por EXOTIC.",
      tip: "Consejo: idealmente debería ser parecido o menor que el Error medio. Si es mucho mayor, puede haber nubes, deriva o comparaciones inestables.",
    },
    "Rp/R* (EXOTIC)": {
      body: "Relación entre el radio del planeta y el radio de la estrella medida directamente por el ajuste de EXOTIC.",
      tip: "Consejo: compárala con el valor publicado en NASA Exoplanet Archive.",
    },
    "χ² reducido": {
      body: "Mide lo bien que encaja el modelo de tránsito con tus datos y barras de error.",
      tip: "Consejo: lo ideal es un valor cercano a 1.0 (entre 0.5 y 1.8). Muy alto (>>1.5) indica ruido sistemático o errores subestimados.",
    },
    "T₀ (EXOTIC)": {
      body: "Instante central del tránsito (en días julianos baricéntricos BJD_TDB) calculado por EXOTIC.",
      tip: "Consejo: es el dato principal que los astrónomos usan para detectar variaciones en el tiempo de tránsito (TTVs).",
    },
  };

  function openMetricHelp(label, val) {
    const modal = document.getElementById("metricHelpModal");
    if (!modal) return;
    const info = METRIC_HELP[label] || {
      body: "Información de la observación extraída del reporte AAVSO_*.txt.",
      tip: "",
    };
    document.getElementById("metricHelpTitle").textContent = label;
    document.getElementById("metricHelpValue").textContent = `Valor actual: ${val}`;
    document.getElementById("metricHelpBody").textContent = info.body;
    const tipEl = document.getElementById("metricHelpTip");
    tipEl.textContent = info.tip;
    tipEl.style.display = info.tip ? "block" : "none";
    modal.classList.remove("hidden");
  }

  function closeMetricHelp() {
    const modal = document.getElementById("metricHelpModal");
    if (modal) modal.classList.add("hidden");
  }

  const closeBtn = document.getElementById("closeMetricHelpBtn");
  const helpModal = document.getElementById("metricHelpModal");
  if (closeBtn) closeBtn.addEventListener("click", closeMetricHelp);
  if (helpModal) {
    helpModal.addEventListener("click", (e) => {
      if (e.target === helpModal) closeMetricHelp();
    });
  }
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeMetricHelp();
  });

  function renderMetrics(report, session) {
    const container = document.getElementById("reviewMetrics");
    const warningsEl = document.getElementById("reviewWarnings");
    const qualityEl = document.getElementById("reviewQualityBanner");
    container.innerHTML = "";
    warningsEl.classList.add("hidden");
    if (qualityEl) {
      qualityEl.className = "quality-banner hidden";
      qualityEl.innerHTML = "";
    }

    if (!report || report.error) {
      container.innerHTML = `<div class="metric-card"><div class="label">Reporte AAVSO</div><div class="val">No disponible</div></div>`;
      return;
    }

    const q = report.quality_summary;
    if (qualityEl && q) {
      const cls = q.level === "ALTA" ? "high" : (q.level === "BAJA" ? "low" : "medium");
      const icon = q.level === "ALTA" ? "🟢" : (q.level === "BAJA" ? "🔴" : "🟡");
      const bullets = [...(q.positives || []), ...(q.issues || [])]
        .map((t) => `<li>${t}</li>`)
        .join("");
      qualityEl.className = `quality-banner ${cls}`;
      qualityEl.innerHTML = `<strong>${icon} Valoración orientativa: ${q.label}</strong>${bullets ? `<ul>${bullets}</ul>` : ""}`;
    }

    const m = report.metrics || {};
    const fit = m.exotic_fit || {};
    const fallbackObject =
      (session && (session.planet_name || (session.planetary_params && session.planetary_params["Planet Name"]))) || "";
    const objectName = report.target_name || fallbackObject || "—";

    const items = [
      ["Archivo", report.file_name],
      ["Objeto", objectName],
      ["#OBSCODE", report.obscode || "FALTA"],
      ["Puntos", report.point_count],
      ["Cobertura (h)", m.duration_hours !== null && m.duration_hours !== undefined ? `${m.duration_hours} h` : "—"],
      ["Prof. robusta (p90-p10)", m.robust_depth ?? "—"],
      ["Profundidad aprox.", m.estimated_depth ?? "—"],
      ["Prof. NASA esperada", m.expected_depth !== null && m.expected_depth !== undefined ? `${m.expected_depth}${m.depth_ratio_vs_nasa ? ` (${m.depth_ratio_vs_nasa}×)` : ""}` : "—"],
      ["Error medio", m.mean_error ?? "—"],
      ["RMS / Dispersión", fit.rms ?? m.rms_approx ?? "—"],
      ["SNR (Prof/Error)", m.snr_vs_rms ?? m.snr_per_point ?? "—"],
      ["Filtro", report.filter_name || "—"],
    ];

    if (fit.rp_rs !== undefined) {
      items.push(["Rp/R* (EXOTIC)", `${fit.rp_rs}${fit.rp_rs_err ? ` ± ${fit.rp_rs_err}` : ""}`]);
    }
    if (fit.chi2_red !== undefined) {
      items.push(["χ² reducido", fit.chi2_red]);
    }
    if (fit.tmid !== undefined) {
      items.push(["T₀ (EXOTIC)", fit.tmid]);
    }

    items.forEach(([label, val]) => {
      const div = document.createElement("div");
      div.className = "metric-card";
      div.innerHTML = `
        <button type="button" class="metric-help-btn" aria-label="¿Qué es ${label}?" title="Ver explicación de ${label}">?</button>
        <div class="label">${label}</div>
        <div class="val">${val}</div>
      `;
      div.querySelector(".metric-help-btn").addEventListener("click", () => openMetricHelp(label, val));
      container.appendChild(div);
    });

    if (report.warnings && report.warnings.length) {
      warningsEl.classList.remove("hidden");
      warningsEl.innerHTML = report.warnings.map((w) => `<div>⚠ ${w}</div>`).join("");
    }
  }

  function updateGateUI(session) {
    const badge = document.getElementById("reviewGateBadge");
    const submitBtn = document.getElementById("submitAavsoBtn");
    const zipBtn = document.getElementById("downloadZipBtn");
    const review = session.review || {};
    const approved = ["APPROVED", "SUBMITTED"].includes(session.status) && review.decision === "APPROVED";

    badge.className = "badge large";
    if (approved) {
      badge.classList.add("approved");
      badge.textContent = session.status === "SUBMITTED" ? "APROBADO Y ENVIADO" : "APROBADO PARA AAVSO";
    } else if (session.status === "REJECTED" || review.decision === "REJECTED") {
      badge.classList.add("rejected");
      badge.textContent = "RECHAZADO (ENVÍO BLOQUEADO)";
    } else {
      badge.textContent = "PENDIENTE DE VALORACIÓN";
    }

    submitBtn.disabled = !approved;
    zipBtn.disabled = !approved;
    const extBtn = document.getElementById("openExternalBrowserBtn");
    if (extBtn) extBtn.disabled = !approved;

    const defaultName = (window.AppUserProfile && window.AppUserProfile.observer_name) || "";
    const reviewerInput = document.getElementById("reviewerNameInput");
    if (review.reviewer_name) {
      reviewerInput.value = review.reviewer_name;
    } else if (defaultName && !reviewerInput.value.trim()) {
      reviewerInput.value = defaultName;
    }
    const certInput = document.getElementById("certNameInput");
    if (certInput && defaultName && !certInput.value.trim()) {
      certInput.value = defaultName;
    }
    if (review.notes) document.getElementById("reviewNotesInput").value = review.notes;
    document.querySelectorAll(".rev-check").forEach((cb) => {
      cb.checked = Boolean((review.checklist || {})[cb.dataset.key]);
    });
  }

  function setReadOnlyMode(readOnly, obsMeta = null) {
    const approveBtn = document.getElementById("approveBtn");
    const rejectBtn = document.getElementById("rejectBtn");
    const submitBtn = document.getElementById("submitAavsoBtn");
    const zipBtn = document.getElementById("downloadZipBtn");
    const extBtn = document.getElementById("openExternalBrowserBtn");
    const generateCertBtn = document.getElementById("generateCertBtn");
    const reviewerInput = document.getElementById("reviewerNameInput");
    const notesInput = document.getElementById("reviewNotesInput");
    const submitOut = document.getElementById("submitOutput");
    const badge = document.getElementById("reviewGateBadge");

    if (readOnly) {
      if (approveBtn) approveBtn.disabled = true;
      if (rejectBtn) rejectBtn.disabled = true;
      if (submitBtn) submitBtn.disabled = true;
      if (zipBtn) zipBtn.disabled = true;
      if (extBtn) extBtn.disabled = true;
      if (generateCertBtn) generateCertBtn.disabled = true;
      if (reviewerInput) reviewerInput.readOnly = true;
      if (notesInput) notesInput.readOnly = true;
      document.querySelectorAll(".rev-check").forEach((cb) => (cb.disabled = true));
      if (submitOut) {
        submitOut.textContent = "Modo solo consulta desde el Historial (la sesión FITS ya fue archivada).";
      }
      if (badge && obsMeta) {
        badge.className = "badge large subtle";
        badge.textContent = `SOLO CONSULTA · ${obsMeta.status || "HISTORIAL"}`;
      }
    } else {
      if (approveBtn) approveBtn.disabled = false;
      if (rejectBtn) rejectBtn.disabled = false;
      if (generateCertBtn) generateCertBtn.disabled = false;
      if (reviewerInput) reviewerInput.readOnly = false;
      if (notesInput) notesInput.readOnly = false;
      document.querySelectorAll(".rev-check").forEach((cb) => (cb.disabled = false));
    }
  }

  function renderResultsPayload(data, assetUrlBuilder) {
    const { session, available_assets: assets, report, read_only: readOnly } = data;
    updateGateUI(session);
    setReadOnlyMode(Boolean(readOnly), session);
    renderMetrics(report, session);
    drawLightcurve(report ? report.lightcurve_points : []);

    const fillImg = (elId, key, alt) => {
      const box = document.getElementById(elId);
      if (assets[key]) {
        box.innerHTML = `<img src="${assetUrlBuilder(key)}" alt="${alt}" />`;
      } else {
        box.innerHTML = `<p class="muted">Sin imagen (${key}) disponible.</p>`;
      }
    };
    fillImg("assetLightcurve", "lightcurve_png", "Curva de luz final");
    fillImg("assetFov", "fov_png", "Campo estelar FOV");
    fillImg("assetTriangle", "triangle_png", "Diagrama Triangle");
  }

  async function load(sessionId) {
    const resp = await fetch(`/api/sessions/${sessionId}/results`);
    if (!resp.ok) return;
    const data = await resp.json();
    renderResultsPayload(
      { ...data, read_only: false },
      (key) => `/api/sessions/${sessionId}/results/asset?key=${key}&t=${Date.now()}`
    );
  }

  async function loadFromObservation(obsId) {
    const resp = await fetch(`/api/observations/${obsId}/results`);
    if (!resp.ok) {
      const err = await resp.json().catch(() => ({}));
      throw new Error(err.detail || `Error HTTP ${resp.status}`);
    }
    const data = await resp.json();
    renderResultsPayload(
      { ...data, read_only: true },
      (key) => `/api/observations/${obsId}/asset?key=${key}&t=${Date.now()}`
    );
    return data;
  }

  return { load, loadFromObservation, updateGateUI };
})();
