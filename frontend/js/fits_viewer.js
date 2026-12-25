/**
 * Visor FITS interactivo con clic directo para objetivo y estrellas de comparación.
 * Soporta auto-centroide ponderado por flujo vía backend.
 */
window.FitsViewer = (() => {
  const canvas = document.getElementById("fitsCanvas");
  const ctx = canvas.getContext("2d");
  const state = {
    sessionId: null,
    filename: null,
    img: null,
    imgWidth: 650,
    imgHeight: 500,
    mode: "target", // "target" | "comp"
    target: null,   // [x, y]
    comps: [],      // [[x, y], ...]
  };

  function toFitsCoords(evt) {
    const rect = canvas.getBoundingClientRect();
    const scaleX = state.imgWidth / rect.width;
    const scaleY = state.imgHeight / rect.height;
    const x = (evt.clientX - rect.left) * scaleX;
    // La imagen fue volteada verticalmente para origen inferior-izquierda (convención FITS/EXOTIC)
    const yCanvas = (evt.clientY - rect.top) * scaleY;
    const y = state.imgHeight - 1 - yCanvas;
    return { x: Math.max(0, Math.min(state.imgWidth - 1, x)), y: Math.max(0, Math.min(state.imgHeight - 1, y)) };
  }

  function toCanvasCoords(x, y) {
    const cx = (x / state.imgWidth) * canvas.width;
    const cy = ((state.imgHeight - 1 - y) / state.imgHeight) * canvas.height;
    return { cx, cy };
  }

  function render() {
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    if (state.img) {
      ctx.drawImage(state.img, 0, 0, canvas.width, canvas.height);
    } else {
      ctx.fillStyle = "#080c17";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.fillStyle = "#94a3c8";
      ctx.font = "16px Segoe UI, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText("Carga una sesión con imágenes FITS para identificar estrellas", canvas.width / 2, canvas.height / 2);
      return;
    }

    // Dibujar estrellas de comparación
    state.comps.forEach(([x, y], idx) => {
      const { cx, cy } = toCanvasCoords(x, y);
      ctx.strokeStyle = "#f59e0b";
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(cx, cy, 12, 0, Math.PI * 2);
      ctx.stroke();
      ctx.fillStyle = "#fbbf24";
      ctx.font = "bold 12px Segoe UI";
      ctx.fillText(`C${idx + 1}`, cx + 14, cy - 10);
    });

    // Dibujar estrella objetivo
    if (state.target) {
      const [x, y] = state.target;
      const { cx, cy } = toCanvasCoords(x, y);
      ctx.strokeStyle = "#22c55e";
      ctx.lineWidth = 2.5;
      ctx.beginPath();
      ctx.arc(cx, cy, 14, 0, Math.PI * 2);
      ctx.stroke();
      ctx.fillStyle = "#4ade80";
      ctx.font = "bold 13px Segoe UI";
      ctx.fillText("OBJ", cx + 16, cy - 12);
    }
  }

  function syncInputs() {
    const tInput = document.getElementById("targetCoordsInput");
    const cInput = document.getElementById("compCoordsInput");
    if (state.target) tInput.value = JSON.stringify(state.target);
    if (state.comps.length) cInput.value = JSON.stringify(state.comps);
  }

  async function loadImage(sessionId, filename, colormap = "gray") {
    state.sessionId = sessionId;
    state.filename = filename;
    const url = `/api/sessions/${sessionId}/fits/image?filename=${encodeURIComponent(filename)}&colormap=${colormap}&t=${Date.now()}`;
    const resp = await fetch(url);
    if (!resp.ok) throw new Error("No se pudo cargar la imagen FITS.");
    const w = parseInt(resp.headers.get("X-Image-Width") || "650", 10);
    const h = parseInt(resp.headers.get("X-Image-Height") || "500", 10);
    const blob = await resp.blob();
    const imgUrl = URL.createObjectURL(blob);
    const img = new Image();
    img.onload = () => {
      state.img = img;
      state.imgWidth = w;
      state.imgHeight = h;
      canvas.width = w;
      canvas.height = h;
      render();
      URL.revokeObjectURL(imgUrl);
    };
    img.src = imgUrl;
  }

  function setMode(mode) {
    state.mode = mode;
    document.getElementById("pickTargetBtn").classList.toggle("active", mode === "target");
    document.getElementById("pickCompBtn").classList.toggle("active", mode === "comp");
  }

  function setCoords(target, comps) {
    state.target = Array.isArray(target) && target.length === 2 ? target : null;
    state.comps = Array.isArray(comps) ? comps : [];
    render();
    syncInputs();
  }

  function clear() {
    state.target = null;
    state.comps = [];
    document.getElementById("targetCoordsInput").value = "";
    document.getElementById("compCoordsInput").value = "";
    render();
  }

  canvas.addEventListener("mousemove", (evt) => {
    if (!state.img) return;
    const { x, y } = toFitsCoords(evt);
    document.getElementById("cursorCoords").textContent = `Cursor: [${Math.round(x)}, ${Math.round(y)}]`;
  });

  canvas.addEventListener("click", async (evt) => {
    if (!state.img || !state.sessionId || !state.filename) return;
    let { x, y } = toFitsCoords(evt);
    let finalCoords = [Math.round(x), Math.round(y)];

    if (document.getElementById("autoCentroidToggle").checked) {
      try {
        const res = await fetch(`/api/sessions/${state.sessionId}/fits/centroid`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ filename: state.filename, x, y, box_radius: 10 }),
        });
        if (res.ok) {
          const data = await res.json();
          finalCoords = [data.x, data.y];
        }
      } catch (_) {}
    }

    if (state.mode === "target") {
      state.target = finalCoords;
      setMode("comp"); // pasar automáticamente a marcar estrellas de comparación
    } else {
      state.comps.push(finalCoords);
    }
    syncInputs();
    render();
  });

  return { loadImage, setMode, setCoords, clear, render };
})();
