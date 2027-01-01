/**
 * Pestaña 6: Base de Datos de Observaciones (Historial, vista agrupada y CSV).
 */
window.HistoryPanel = (() => {
  const $ = (id) => document.getElementById(id);
  const state = {
    view: "grouped", // "grouped" | "all"
    lastSummary: null,
  };

  function statusBadge(status) {
    const map = {
      SUBMITTED: { cls: "approved", label: "ENVIADA AAVSO" },
      APPROVED: { cls: "approved", label: "APROBADA" },
      REJECTED: { cls: "rejected", label: "RECHAZADA" },
      PENDING_REVIEW: { cls: "subtle", label: "PENDIENTE" },
    };
    const info = map[status] || { cls: "subtle", label: status || "—" };
    return `<span class="badge ${info.cls}">${info.label}</span>`;
  }

  function renderKpis(kpis, dbPath) {
    const grid = $("historyKpis");
    if (!grid) return;
    const items = [
      ["Total observaciones", kpis.total ?? 0],
      ["Estrellas únicas", kpis.unique_stars ?? 0],
      ["Aprobadas", kpis.approved ?? 0],
      ["Enviadas a AAVSO", kpis.submitted ?? 0],
      ["Rechazadas", kpis.rejected ?? 0],
    ];
    grid.innerHTML = items
      .map(
        ([label, val]) =>
          `<div class="metric-card"><div class="label">${label}</div><div class="val">${val}</div></div>`
      )
      .join("");
    const pathEl = $("historyDbPath");
    if (pathEl && dbPath) {
      pathEl.textContent = dbPath;
    }
  }

  async function loadGrouped() {
    const resp = await fetch("/api/observations/summary");
    if (!resp.ok) return;
    const data = await resp.json();
    state.lastSummary = data;
    renderKpis(data.kpis || {}, data.db_path || "");

    const q = ($("historySearchInput") ? $("historySearchInput").value : "").trim().toLowerCase();
    let rows = data.by_star || [];
    if (q) {
      const qNorm = q.replace(/[^a-z0-9]+/g, "");
      rows = rows.filter(
        (r) =>
          (r.star_name || "").toLowerCase().includes(q) ||
          (r.planet_name || "").toLowerCase().includes(q) ||
          (r.constellation || "").toLowerCase().includes(q) ||
          (r.star_name_norm || "").includes(qNorm)
      );
    }

    const tbody = $("historyGroupedBody");
    if (!tbody) return;
    if (!rows.length) {
      tbody.innerHTML = `<tr><td colspan="7" class="muted" style="text-align:center;padding:16px">No hay observaciones registradas todavía. Pulsa <strong>Sincronizar sesiones actuales</strong> o añade una manualmente.</td></tr>`;
      return;
    }

    tbody.innerHTML = rows
      .map(
        (r) => `
        <tr>
          <td><strong>${r.planet_name || r.star_name}</strong><div class="muted" style="margin:2px 0 0">${r.star_name}</div></td>
          <td>${r.constellation || "—"}</td>
          <td><strong>${r.total_obs}</strong></td>
          <td>${r.submitted_obs || 0} / ${r.approved_obs || 0}</td>
          <td>${r.first_date || "—"} → ${r.last_date || "—"}</td>
          <td>${r.best_snr != null ? Number(r.best_snr).toFixed(2) : "—"}</td>
          <td><button type="button" class="btn ghost small" data-filter-star="${r.star_name}">Ver detalle</button></td>
        </tr>`
      )
      .join("");

    tbody.querySelectorAll("[data-filter-star]").forEach((btn) => {
      btn.addEventListener("click", () => {
        $("historySearchInput").value = btn.dataset.filterStar;
        setView("all");
      });
    });
  }

  async function loadAll() {
    const q = ($("historySearchInput") ? $("historySearchInput").value : "").trim();
    const status = ($("historyStatusFilter") ? $("historyStatusFilter").value : "").trim();
    const params = new URLSearchParams();
    if (q) params.set("q", q);
    if (status) params.set("status", status);

    const [sumResp, listResp] = await Promise.all([
      fetch("/api/observations/summary"),
      fetch(`/api/observations?${params}`),
    ]);
    if (sumResp.ok) {
      const sData = await sumResp.json();
      renderKpis(sData.kpis || {}, sData.db_path || "");
    }
    if (!listResp.ok) return;
    const data = await listResp.json();
    const tbody = $("historyAllBody");
    if (!tbody) return;

    const rows = data.observations || [];
    if (!rows.length) {
      tbody.innerHTML = `<tr><td colspan="8" class="muted" style="text-align:center;padding:16px">No hay observaciones que coincidan con el filtro.</td></tr>`;
      return;
    }

    tbody.innerHTML = rows
      .map(
        (r) => `
        <tr>
          <td>${r.observation_date || "—"}</td>
          <td><strong>${r.planet_name}</strong><div class="muted" style="margin:2px 0 0">${r.constellation || r.star_name}</div></td>
          <td>${r.telescope || "—"} ${r.filter_name ? `(${r.filter_name})` : ""}</td>
          <td>${statusBadge(r.status)}</td>
          <td>${r.snr != null ? Number(r.snr).toFixed(2) : "—"}</td>
          <td>${r.oc_minutes != null ? `${Number(r.oc_minutes) >= 0 ? "+" : ""}${Number(r.oc_minutes).toFixed(1)} min` : "—"}</td>
          <td style="max-width:200px">${r.review_notes || "—"}</td>
          <td>
            <div class="actions" style="gap:4px;flex-wrap:wrap">
              ${(r.output_dir || r.aavso_report_file || r.lightcurve_png) ? `<button type="button" class="btn secondary small" data-open-p4="${r.id}" title="Ver curvas y valoración (Parte 4, solo consulta)">📊 Curvas</button>` : ""}
              ${r.planet_name ? `<button type="button" class="btn secondary small" data-open-p5="${r.id}" title="Ver ficha técnica y comparativa NASA (Parte 5)">🔬 Ficha</button>` : ""}
              ${r.status !== "SUBMITTED" ? `<button type="button" class="btn secondary small" data-mark-sent="${r.id}" title="Marcar como enviada a AAVSO">AAVSO ✓</button>` : ""}
              <button type="button" class="btn ghost small" data-del-obs="${r.id}" title="Eliminar del historial">🗑</button>
            </div>
          </td>
        </tr>`
      )
      .join("");

    tbody.querySelectorAll("[data-open-p4]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (window.openHistoryObservation) {
          window.openHistoryObservation(Number(btn.dataset.openP4), "review");
        }
      });
    });

    tbody.querySelectorAll("[data-open-p5]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (window.openHistoryObservation) {
          window.openHistoryObservation(Number(btn.dataset.openP5), "science");
        }
      });
    });

    tbody.querySelectorAll("[data-mark-sent]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const resp = await fetch(`/api/observations/${btn.dataset.markSent}`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ status: "SUBMITTED", aavso_channel: "manual" }),
        });
        if (resp.ok) load();
      });
    });

    tbody.querySelectorAll("[data-del-obs]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (!confirm("¿Eliminar esta observación del historial?")) return;
        const resp = await fetch(`/api/observations/${btn.dataset.delObs}`, { method: "DELETE" });
        if (resp.ok) load();
      });
    });
  }

  function setView(mode) {
    state.view = mode;
    const isGrouped = mode === "grouped";
    $("historyGroupedWrap").classList.toggle("hidden", !isGrouped);
    $("historyAllWrap").classList.toggle("hidden", isGrouped);
    $("histViewGroupedBtn").classList.toggle("active", isGrouped);
    $("histViewAllBtn").classList.toggle("active", !isGrouped);
    load();
  }

  async function load() {
    if (state.view === "grouped") {
      await loadGrouped();
    } else {
      await loadAll();
    }
  }

  function initEvents() {
    const gBtn = $("histViewGroupedBtn");
    const aBtn = $("histViewAllBtn");
    if (gBtn) gBtn.addEventListener("click", () => setView("grouped"));
    if (aBtn) aBtn.addEventListener("click", () => setView("all"));

    const search = $("historySearchInput");
    if (search) {
      let timer = null;
      search.addEventListener("input", () => {
        clearTimeout(timer);
        timer = setTimeout(load, 200);
      });
    }
    const statusSel = $("historyStatusFilter");
    if (statusSel) statusSel.addEventListener("change", () => setView("all"));

    const syncBtn = $("historySyncSessionsBtn");
    if (syncBtn) {
      syncBtn.addEventListener("click", async () => {
        syncBtn.disabled = true;
        try {
          const resp = await fetch("/api/observations/sync-sessions", { method: "POST" });
          const data = await resp.json();
          if (resp.ok) {
            alert(`Sincronizadas ${data.synced} de ${data.total_sessions} sesiones en el historial.`);
            load();
          }
        } finally {
          syncBtn.disabled = false;
        }
      });
    }

    const exportBtn = $("historyExportCsvBtn");
    if (exportBtn) {
      exportBtn.addEventListener("click", () => {
        const q = encodeURIComponent(($("historySearchInput") ? $("historySearchInput").value : "").trim());
        const status = encodeURIComponent(($("historyStatusFilter") ? $("historyStatusFilter").value : "").trim());
        window.location.href = `/api/observations/export.csv?q=${q}&status=${status}`;
      });
    }

    const importInput = $("historyImportCsvInput");
    if (importInput) {
      importInput.addEventListener("change", async (e) => {
        const file = e.target.files[0];
        if (!file) return;
        const fd = new FormData();
        fd.append("file", file);
        const resp = await fetch("/api/observations/import-csv", { method: "POST", body: fd });
        const data = await resp.json();
        e.target.value = "";
        if (resp.ok) {
          alert(`CSV importado: ${data.imported} añadidas, ${data.skipped} omitidas.`);
          load();
        } else {
          alert(data.detail || "Error al importar CSV.");
        }
      });
    }

    // Modal de alta manual
    const openBtn = $("openManualObsBtn");
    const modal = $("manualObsModal");
    const closeBtn = $("closeManualObsBtn");
    const form = $("manualObsForm");
    if (openBtn && modal) {
      openBtn.addEventListener("click", () => modal.classList.remove("hidden"));
    }
    if (closeBtn && modal) {
      closeBtn.addEventListener("click", () => modal.classList.add("hidden"));
    }
    if (modal) {
      modal.addEventListener("click", (e) => {
        if (e.target === modal) modal.classList.add("hidden");
      });
    }
    if (form) {
      form.addEventListener("submit", async (e) => {
        e.preventDefault();
        const payload = {
          planet_name: $("mObsPlanet").value.trim(),
          observation_date: $("mObsDate").value.trim(),
          telescope: $("mObsTelescope").value.trim() || "MicroObservatory",
          filter_name: $("mObsFilter").value.trim() || "CV",
          status: $("mObsStatus").value,
          review_notes: $("mObsNotes").value.trim(),
          source: "manual",
        };
        const resp = await fetch("/api/observations", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        if (resp.ok) {
          form.reset();
          modal.classList.add("hidden");
          load();
        } else {
          const err = await resp.json().catch(() => ({}));
          alert(err.detail || "No se pudo guardar la observación.");
        }
      });
    }
  }

  initEvents();
  return { load, setView };
})();
