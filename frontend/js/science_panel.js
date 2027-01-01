/**
 * Pestaña 5: Ficha Científica del Exoplaneta, Estrella Anfitriona y Comparativa.
 */
window.SciencePanel = (() => {
  const $ = (id) => document.getElementById(id);

  function fmt(val, suffix = "") {
    if (val === null || val === undefined || val === "") return "—";
    return suffix ? `${val} ${suffix}` : String(val);
  }

  function renderKvGrid(containerId, items) {
    const el = $(containerId);
    if (!el) return;
    el.innerHTML = "";
    items.forEach(([label, value]) => {
      const card = document.createElement("div");
      card.className = "metric-card";
      card.innerHTML = `<div class="label">${label}</div><div class="val">${value}</div>`;
      el.appendChild(card);
    });
  }

  function renderComparisonTable(rows, hasObservation) {
    const wrap = $("scienceComparisonBody");
    const emptyMsg = $("scienceNoObsBanner");
    if (!wrap) return;
    if (emptyMsg) {
      emptyMsg.classList.toggle("hidden", Boolean(hasObservation));
    }
    if (!rows || !rows.length) {
      wrap.innerHTML = `<tr><td colspan="4" class="muted" style="text-align:center;padding:16px">No hay parámetros comparables disponibles.</td></tr>`;
      return;
    }

    const statusIcon = { good: "🟢", warn: "🟡", bad: "🔴", neutral: "⚪" };
    wrap.innerHTML = rows
      .map(
        (r) => `
        <tr class="cmp-row cmp-${r.status || "neutral"}">
          <td><strong>${r.parameter}</strong></td>
          <td><code>${r.observed}</code></td>
          <td><code>${r.known}</code></td>
          <td>${statusIcon[r.status] || "⚪"} ${r.diagnosis}</td>
        </tr>`
      )
      .join("");
  }

  function renderProfileData(data) {
    const headerBox = $("scienceHeaderSummary");
    const { profile, comparison, has_observation } = data;
    const p = profile.planet || {};
    const s = profile.star || {};
    const links = profile.links || {};

    if (headerBox) {
      headerBox.classList.remove("hidden");
      headerBox.innerHTML = `
        <div>
          <strong style="font-size:1.1rem">${p.name || profile.planet_name}</strong>
          <span class="badge subtle" style="margin-left:8px">${p.classification || "Exoplaneta"}</span>
          ${data.read_only ? `<span class="badge subtle" style="margin-left:6px">SOLO CONSULTA · HISTORIAL</span>` : ""}
          <div class="muted" style="margin-top:4px">
            Estrella anfitriona: <strong>${s.name || profile.host_star}</strong>
            ${s.constellation ? ` · Constelación: <strong>${s.constellation}</strong>` : ""}
            ${s.distance_ly ? ` · Distancia: <strong>${s.distance_ly} años luz</strong>` : ""}
          </div>
        </div>
        <div class="actions">
          ${links.nasa_exoplanet_archive ? `<a class="btn ghost small" href="${links.nasa_exoplanet_archive}" target="_blank" rel="noopener">NASA Archive ↗</a>` : ""}
          ${links.simbad ? `<a class="btn ghost small" href="${links.simbad}" target="_blank" rel="noopener">SIMBAD ↗</a>` : ""}
          ${links.aavso_vsx ? `<a class="btn ghost small" href="${links.aavso_vsx}" target="_blank" rel="noopener">AAVSO VSX ↗</a>` : ""}
        </div>
      `;
    }

    renderComparisonTable(comparison, has_observation);

    renderKvGrid("sciencePlanetGrid", [
      ["Clasificación", fmt(p.classification)],
      ["Año descubrimiento", fmt(p.disc_year)],
      ["Método", fmt(p.discovery_method)],
      ["Instalación / Proyecto", fmt(p.discovery_facility)],
      ["Radio (Júpiter / Tierra)", p.radius_jupiter != null ? `${p.radius_jupiter} R_J (${fmt(p.radius_earth)} R⊕)` : fmt(p.radius_earth, "R⊕")],
      ["Masa (Júpiter / Tierra)", p.mass_jupiter != null ? `${p.mass_jupiter} M_J (${fmt(p.mass_earth)} M⊕)` : fmt(p.mass_earth, "M⊕")],
      ["Densidad", fmt(p.density_g_cm3, "g/cm³")],
      ["Temp. equilibrio", p.eq_temp_k != null ? `${p.eq_temp_k} K (${p.eq_temp_c} °C)` : "—"],
      ["Periodo orbital", fmt(p.orbital_period_days, "días")],
      ["Semieje mayor", fmt(p.semi_major_axis_au, "UA")],
      ["Duración tránsito", fmt(p.transit_duration_hours, "h")],
      ["Inclinación / Excentr.", `${fmt(p.inclination_deg, "°")} · e=${fmt(p.eccentricity)}`],
      ["Insolación", fmt(p.insolation_earth, "S⊕")],
      ["Rp/R* publicado", p.rp_rs != null ? `${p.rp_rs}${p.rp_rs_err ? ` ± ${p.rp_rs_err}` : ""}` : "—"],
    ]);

    renderKvGrid("scienceStarGrid", [
      ["Estrella anfitriona", fmt(s.name)],
      ["Constelación", fmt(s.constellation)],
      ["Tipo espectral", fmt(s.spectral_type)],
      ["Descripción estelar", fmt(s.spectral_description)],
      ["Distancia", s.distance_ly != null ? `${s.distance_ly} al (${fmt(s.distance_pc)} pc)` : fmt(s.distance_pc, "pc")],
      ["Magnitud visual (V)", fmt(s.vmag)],
      ["Magnitud Gaia (G)", fmt(s.gaiamag)],
      ["Temperatura (Teff)", fmt(s.teff_k, "K")],
      ["Radio estelar", fmt(s.radius_solar, "R☉")],
      ["Masa estelar", fmt(s.mass_solar, "M☉")],
      ["Metalicidad [Fe/H]", fmt(s.metallicity_feh, "dex")],
      ["Gravedad log(g)", fmt(s.logg)],
      ["Edad estimada", fmt(s.age_gyr, "Gyr")],
      ["Planetas en el sistema", fmt(s.num_planets)],
      ["Coordenadas (RA / Dec)", s.ra_str && s.dec_str ? `${s.ra_str} / ${s.dec_str}` : `${fmt(s.ra_deg)}° / ${fmt(s.dec_deg)}°`],
    ]);
  }

  async function load(sessionId, refresh = false) {
    const statusBox = $("scienceLoadingBanner");
    if (!sessionId) {
      if (statusBox) {
        statusBox.classList.remove("hidden");
        statusBox.textContent = "Activa una sesión en la pestaña 1 para ver la ficha científica del exoplaneta y su estrella.";
      }
      return;
    }

    if (statusBox) {
      statusBox.classList.remove("hidden");
      statusBox.textContent = "Consultando NASA Exoplanet Archive y comparando con tu observación...";
    }

    try {
      const url = `/api/sessions/${sessionId}/science-profile${refresh ? "?refresh=true" : ""}`;
      const resp = await fetch(url);
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        throw new Error(data.detail || `Error HTTP ${resp.status}`);
      }
      if (statusBox) statusBox.classList.add("hidden");
      renderProfileData(data);
    } catch (err) {
      if (statusBox) {
        statusBox.classList.remove("hidden");
        statusBox.textContent = `No se pudo cargar la ficha científica: ${err.message}`;
      }
    }
  }

  async function loadFromObservation(obsId, refresh = false) {
    const statusBox = $("scienceLoadingBanner");
    if (statusBox) {
      statusBox.classList.remove("hidden");
      statusBox.textContent = "Consultando ficha científica desde el Historial...";
    }
    try {
      const url = `/api/observations/${obsId}/science-profile${refresh ? "?refresh=true" : ""}`;
      const resp = await fetch(url);
      const data = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        throw new Error(data.detail || `Error HTTP ${resp.status}`);
      }
      if (statusBox) statusBox.classList.add("hidden");
      renderProfileData(data);
      return data;
    } catch (err) {
      if (statusBox) {
        statusBox.classList.remove("hidden");
        statusBox.textContent = `No se pudo cargar la ficha científica: ${err.message}`;
      }
      return null;
    }
  }

  return { load, loadFromObservation };
})();
