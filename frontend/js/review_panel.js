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

  function renderMetrics(report) {
    const container = document.getElementById("reviewMetrics");
    const warningsEl = document.getElementById("reviewWarnings");
    container.innerHTML = "";
    warningsEl.classList.add("hidden");

    if (!report || report.error) {
      container.innerHTML = `<div class="metric-card"><div class="label">Reporte AAVSO</div><div class="val">No disponible</div></div>`;
      return;
    }

    const items = [
      ["Archivo", report.file_name],
      ["Objeto", report.target_name || "—"],
      ["#OBSCODE", report.obscode || "FALTA"],
      ["Puntos", report.point_count],
      ["Profundidad aprox.", report.metrics.estimated_depth ?? "—"],
      ["Error medio", report.metrics.mean_error ?? "—"],
      ["Filtro", report.filter_name || "—"],
    ];

    items.forEach(([label, val]) => {
      const div = document.createElement("div");
      div.className = "metric-card";
      div.innerHTML = `<div class="label">${label}</div><div class="val">${val}</div>`;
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

  async function load(sessionId) {
    const resp = await fetch(`/api/sessions/${sessionId}/results`);
    if (!resp.ok) return;
    const data = await resp.json();
    const { session, available_assets: assets, report } = data;

    updateGateUI(session);
    renderMetrics(report);
    drawLightcurve(report ? report.lightcurve_points : []);

    const fillImg = (elId, key, alt) => {
      const box = document.getElementById(elId);
      if (assets[key]) {
        box.innerHTML = `<img src="/api/sessions/${sessionId}/results/asset?key=${key}&t=${Date.now()}" alt="${alt}" />`;
      } else {
        box.innerHTML = `<p class="muted">Sin imagen (${key}) disponible.</p>`;
      }
    };
    fillImg("assetLightcurve", "lightcurve_png", "Curva de luz final");
    fillImg("assetFov", "fov_png", "Campo estelar FOV");
    fillImg("assetTriangle", "triangle_png", "Diagrama Triangle");
  }

  return { load, updateGateUI };
})();
