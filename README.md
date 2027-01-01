# ExoWatch Local — Plataforma de Detección de Exoplanetas (EXOTIC + AAVSO)

Aplicación web local construida con **FastAPI** y frontend interactivo en español que reemplaza y mejora el flujo de trabajo de `EXOTIC_Standard (2).ipynb`, permitiendo:

- **Procesamiento local de imágenes FITS** (`.fits`, `.fits.gz`, `.fit`) con el motor oficial **EXOTIC**.
- **Importación de resultados de Google Colab** (carpetas `_output`) para revisarlos y prepararlos para AAVSO sin repetir el cálculo.
- **Adaptación a actualizaciones periódicas del Colab** mediante aislamiento en un entorno Python 3.12 (`.venv-exotic`) y un analizador/sincronizador de archivos `.ipynb`.
- **Plate-solving real contra Gaia DR3** para localizar automáticamente la estrella objetivo y hasta 5 estrellas de comparación oficiales de AAVSO VSP cuando las imágenes FITS no incluyen cabecera WCS.
- **Visualización FITS de alto contraste** (estiramiento no lineal `asinh`, paleta `viridis` o gris y modal de zoom lightbox).
- **Valoración humana obligatoria**: el envío a AAVSO permanece bloqueado (`HTTP 403`) hasta que el observador revise y apruebe explícitamente los resultados.
- **Certificado de participación opcional (PNG)** con plantilla oficial de Exoplanet Watch (cacheada) o plantilla local de respaldo offline.
- **Integración dual preparada para AAVSO**: configuración para **AAVSO REST API v2** (`Authorization: Token ...`) y empaquetado validado (`< 2 MB`) + subida asistida en navegador visible (**Playwright**) al portal **ExoSite**.

---

## Requisitos Previos

- **Windows** (compatible también con Linux/macOS ajustando el script de arranque).
- **uv** instalado (`https://docs.astral.sh/uv/`).
- **Python 3.12+** para ambos entornos (`.venv` y `.venv-exotic`; `EXOTIC 4.3.2.dev266+` requiere **Python >= 3.12**).

---

## Instalación en otro PC (Windows)

1. Instala **Git** y clona el repositorio:
   ```powershell
   git clone https://github.com/Escaned/exowatch-local.git
   cd exowatch-local
   ```
2. Haz doble clic en **`scripts\install.bat`** (o ejecuta `scripts\setup_environments.ps1 -InstallPlaywrightBrowser`).
   - Usa `uv` (o lo instala automáticamente); si no está disponible, usa `python -m venv` + `pip`.
   - Comprueba e instala automáticamente **Microsoft C++ Build Tools** (vía `winget`) si falta, necesario en Windows para compilar `ultranest`.
   - Crea `.venv` (FastAPI, `scipy`, `astropy`, `playwright` + Chromium) y `.venv-exotic` (Python 3.12 + EXOTIC).
   - Aplica automáticamente el parche preventivo de `wcs.fits` para `astropy 8.x`.
   - Crea `.env` a partir de `.env.example`.
3. Introduce tu `AAVSO_PRIMARY_OBSCODE` y `AAVSO_API_TOKEN` en `.env` o desde la pestaña **Ajustes y Colab**.
4. Arranca la app con doble clic en **`scripts\start_app.bat`** y abre **http://127.0.0.1:8000**.

---

## Instalación (Referencia manual)

1. Abre PowerShell en la carpeta del proyecto y ejecuta el script de configuración de entornos:

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts/setup_environments.ps1 -InstallPlaywrightBrowser
   ```

   - Para instalar solo la app web (por ejemplo, si por ahora vas a importar resultados de Google Colab), añade `-SkipExotic`:
     ```powershell
     powershell -ExecutionPolicy Bypass -File scripts/setup_environments.ps1 -SkipExotic -InstallPlaywrightBrowser
     ```

2. Opcional: revisa o edita `.env` (creado automáticamente a partir de `.env.example`) para añadir tu `AAVSO_PRIMARY_OBSCODE` y, si dispones de él, tu `AAVSO_API_TOKEN`. También puedes hacerlo desde la pestaña **Ajustes y Colab** de la interfaz.

---

## Ejecución

Haz doble clic en `scripts\start_app.bat` o ejecuta desde terminal:

```powershell
scripts\start_app.bat
```

Después abre tu navegador en: **http://127.0.0.1:8000**

---

## Flujo de Trabajo en la Aplicación

1. **1. Sesiones y FITS**
   - Elige el modo de trabajo:
     - **Procesar FITS locales (EXOTIC):** flujo completo desde tus imágenes crudas.
     - **Importar carpeta `_output` de Google Colab:** salta el cálculo y va directo a valoración y envío a AAVSO.
   - Usa **📁 Examinar...** para elegir la carpeta local con el selector nativo de Windows (`tkinter` en subproceso independiente + respaldo PowerShell).
   - Opcionalmente selecciona el archivo **`readme.txt`** (o deja que la app lo lea sola de la carpeta) para autorrellenar **Nombre de sesión** (`<exoplaneta> (<fecha actual del sistema>)`), **Exoplaneta** (solo el nombre del planeta), **Fecha de observación (UT)** (campo editable `#sessObsDate` que vuelve a comprobar duplicados contra el Historial mostrando las fechas previas), **Telescopio** y **Observer Code**.
   - **Limpieza automática de sesiones ya analizadas:** si eliminaste la carpeta de FITS originales de una sesión (pero la carpeta padre sigue existiendo/montada), al listar sesiones se archivan automáticamente sus resultados `*_output` y parámetros en SQLite (`observations.db`) y la sesión se retira de Pantalla 1. Si una sesión abierta no tiene FITS, salta automáticamente a **4. Valoración y AAVSO**.
   - **Telemetría de observación FITS:** banner con **`📅 Captura: YYYY-MM-DD`**, hora inicio/fin en UT, duración, exposición, altura sobre el horizonte (°), *airmass* y `WEATHER`, gráfica interactiva `altitudeCanvas` (líneas guía en `30°` ideal y `20°` baja), *pills* de altura/*airmass* por miniatura y botón opcional **Descartar tomas < 20° (N)**.
   - El **Código AAVSO** guardado en **Ajustes y Colab** se rellena automáticamente en **AAVSO Observer Code**.
   - Revisa las miniaturas de alto contraste (`asinh`, `viridis` o gris) y haz clic para ampliarlas antes de descartar.
   - Las fotos desechadas se mueven a `Bad Images/` y se muestran oscurecidas con una **`✕ DESCARTADA`** roja.
   - **Descartar/restaurar en bloque:** desactivado (recomendado) actúa solo sobre 1 foto; activado, *Descartar* quita esa foto y todas las anteriores, y *Restaurar* recupera esa y todas las posteriores.
2. **2. Estrellas y Cartas**
   - Al pulsar **Ir a Estrellas →** desde Pantalla 1, la vista se **reconstruye limpia** (`rebuildStarsTab`) eliminando cualquier búsqueda, nota de autodetección o carta anterior y recargando la sesión activa.
   - En la pestaña **NextFinder**, incluye barra de control con **`🔒 Solo vista (menú bloqueado)` / `🔓 Controles activos`** (arranca bloqueado con `pointer-events: none` para que el menú externo no tape las estrellas al pasar el ratón) y **`⛶ Ampliar carta`** (modal casi pantalla completa).
   - El campo **Exoplaneta**, **Estrella anfitriona** (sin letra de planeta) y la **Fecha de observación (YYYY-MM-DD)** se rellenan automáticamente desde la sesión/`readme.txt` o de la cabecera UTC del primer FITS.
   - Al pulsar **Cargar Cartas AAVSO / NextFinder**, si aún no hay `RA/Dec` en la sesión, el backend consulta automáticamente el **NASA Exoplanet Archive** y normaliza el nombre de la estrella anfitriona (quitando la letra del planeta para AAVSO VSP).
   - Haz **clic directo** sobre la estrella objetivo y las estrellas de comparación (con **Auto-centroide por flujo** opcional), **o** activa el checkbox/botón **✨ Autodetectar estrellas ahora** (con animación spinner: usa **NextAstro TAN-SIP**, el solver oficial de EXOTIC, con respaldo **Gaia DR3** y caché local en `data/cache/`). Cada estrella de comparación tiene un botón **`↻ Cambiar`** para sustituirla individualmente sin tocar el resto.
   - Pulsa **Guardar Coordenadas y Generar `inits.json`**.
3. **3. Ejecutar EXOTIC**
   - Comprueba automáticamente que haya al menos `5` imágenes FITS activas (ideal >20).
   - Lanza `exotic -red inits.json -ov` dentro de `.venv-exotic` con salida sin buffer (`PYTHONUNBUFFERED=1`), guardada en `exotic_run.log`, con animación fluida continua de la línea `Thinking | / - \` en una sola línea (sin saltos) y recuperación automática del estado `RUNNING` si el servidor se reinicia.
   - Solo marca la ejecución como `COMPLETED` si realmente se generó `AAVSO_*.txt` o `FinalLightCurve_*.png`.
4. **4. Valoración y AAVSO**
   - Inspecciona la curva de luz interactiva (leída de `AAVSO_*.txt`), `FinalLightCurve`, `FOV` y `Triangle`.
   - Revisa el **semáforo orientativo de calidad** (`🟢 Alta / 🟡 Revisar / 🔴 Baja`) y los cuadros de métricas científicas (`Cobertura`, `Prof. robusta`, `Prof. NASA esperada`, `RMS`, `SNR`, `#OBSCODE`, etc.), cada uno con su botón de ayuda **`?`**.
   - **Nombre / Código del revisor** y **Tu nombre** (Certificado de Participación) se autorrellenan con tu **Nombre del observador** guardado en **Ajustes y Colab**.
   - Marca la lista de comprobación y pulsa **Aprobar para AAVSO** (o **Rechazar** para mantener el envío bloqueado).
   - Una vez aprobado, podrás:
     - Generar/descargar el **paquete ZIP validado (`< 2 MB`, máx. 10 archivos)**.
     - Abrir la **subida asistida con Playwright** en `https://app.aavso.org/exosite/submit`.
     - Probar o ejecutar el adaptador **AAVSO REST API v2** (en modo `dry_run` por defecto).
   - Opcionalmente genera y descarga el **Certificado de Participación (PNG)** o salta a **5. Ficha Científica** con el botón **`Ver Ficha Científica →`**.
5. **5. Ficha Científica**
   - **Comparativa "Tu Observación vs. NASA Exoplanet Archive":** profundidad medida vs. esperada `(Rp/R*)²`, `Rp/R*`, radio físico estimado del planeta ($R_J$ y $R_\oplus$), centro del tránsito ($T_0$) y desviación **`O-C` en minutos**, y cobertura temporal vs. duración esperada.
   - **Ficha del Exoplaneta:** clasificación divulgativa, descubrimiento (año, método, instalación), radio, masa, densidad, temperatura de equilibrio, periodo, semieje mayor, inclinación, excentricidad e insolación.
   - **Ficha de la Estrella Anfitriona:** **constelación** (calculada con `astropy`, español + latín), **tipo espectral** y descripción, **distancia en años luz y pársecs**, magnitudes V y Gaia G, $T_\text{eff}$, radio, masa, metalicidad, $\log g$, edad, nº de planetas del sistema y enlaces directos a **NASA Archive**, **SIMBAD** y **AAVSO VSX** (con caché local en `data/cache/`).
6. **6. Historial**
   - Base de datos **SQLite** (`observations.db`, compatible con carpetas sincronizadas Google Drive / Movistar Cloud gracias a `PRAGMA journal_mode = DELETE`).
   - En la **tabla completa** (*Ver detalle*), cada observación con resultados `*_output` dispone de los botones **`📊 Curvas`** (abre **4. Valoración y AAVSO** en **modo solo consulta**, con imágenes `FinalLightCurve`, `FOV`, `Triangle`, curva interactiva y métricas) y **`🔬 Ficha`** (abre **5. Ficha Científica** de esa observación concreta con comparativa NASA y datos estelares, sin necesitar ninguna sesión activa en Pantalla 1).
7. **Ajustes y Colab**
   - Guarda **Nombre del observador** (`AAVSO_OBSERVER_NAME`, botón **💾 Grabar**), **Código AAVSO**, `API Token`, URLs y modo por defecto en `.env`.
   - Prueba la conexión real contra AAVSO API v2.
   - Comprueba automáticamente al arrancar si hay nuevos commits de EXOTIC en GitHub y muestra un **aviso en rojo** en la barra superior y en esta pestaña cuando hay una actualización disponible.
   - Muestra la **versión exacta y el commit SHA** instalado en `.venv-exotic`, permite comprobar/actualizar desde GitHub y subir nuevas versiones de `EXOTIC_Standard.ipynb`.

---

## Estructura del Proyecto

```text
EXOPLANETAS/
├── EXOTIC_Standard (2).ipynb        # Cuaderno de referencia original
├── README.md                        # Esta guía principal
├── docs/
│   ├── API_AAVSO.md                 # Investigación y diseño de integración con AAVSO
│   ├── ARQUITECTURA_Y_PLAN.md       # Plan de implementación y arquitectura
│   └── BASE_DE_DATOS_OBSERVACIONES.md # Diseño de SQLite, anti-repetición y consulta histórica
├── .env.example                     # Plantilla de secretos locales (NO subir .env a Git)
├── config/
│   └── settings.json                # Configuración no sensible (telescopio, rama EXOTIC, rutas)
├── requirements.txt                 # Dependencias de la app web (.venv)
├── scripts/
│   ├── setup_environments.ps1       # Creación de .venv y .venv-exotic (Python 3.12)
│   └── start_app.bat                # Arranque rápido en Windows
├── backend/
│   ├── main.py                      # Servidor FastAPI y archivos estáticos
│   ├── config.py                    # Carga de .env + config/settings.json
│   ├── models/schemas.py            # Esquemas Pydantic
│   ├── routers/                     # Endpoints REST (sesiones, reducción, valoración, AAVSO/sync)
│   └── services/
│       ├── fits_service.py          # Lectura FITS, estiramiento asinh, limpieza y centroide
│       ├── platesolve_service.py    # Plate-solving geométrico local contra Gaia DR3 (ESA TAP)
│       ├── nasa_archive.py          # Consulta de parámetros planetarios (NASA TAP)
│       ├── charts_service.py        # Cartas de referencia AAVSO VSP y NextFinder
│       ├── exotic_runner.py         # Generación de inits.json, ejecución EXOTIC y verificación de salidas
│       ├── colab_sync.py            # Inspector/actualizador de notebooks .ipynb
│       ├── review_service.py        # Parser de AAVSO_*.txt y bloqueo de aprobación humana
│       ├── aavso_client.py          # Adaptador dual REST API v2 + ExoSite Playwright/ZIP
│       └── certificate_service.py   # Certificado opcional de participación en PNG
├── frontend/
│   ├── index.html                   # Interfaz SPA en español
│   ├── css/styles.css               # Tema astronómico oscuro responsive
│   └── js/                          # app.js, fits_viewer.js, review_panel.js y science_panel.js
└── tests/
    ├── test_colab_sync.py
    ├── test_aavso_validator.py
    └── test_fits_and_inits.py
```

---

## Notas Técnicas y Solución de Problemas

- **Requisito de Python para EXOTIC:** la rama actual (`michael_fitzgeralds_wonderful_branch_of_magic`, `exotic 4.3.2.dev266`) requiere **Python >= 3.12**.
- **Arrancar siempre desde `.venv`:** usa `scripts\start_app.bat` (o `.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000`). Si se arranca con el Python global, puede faltar `playwright` (subida asistida a ExoSite) o `astropy`/`scipy`.
- **AAVSO API v2 (`HTTP 404` al enviar):** el token funciona (`HTTP 200` en `/v2/api/observations/photometry/` con filtro `target`/`observer`/`campaign`), pero AAVSO aún no expone `POST /v2/api/observations/exoplanets/`. Para envíos reales usa **Portal AAVSO ExoSite (Playwright + ZIP `< 2 MB`)**.
- **Parche de `wcs.fits` en EXOTIC (`astropy 8.0.3`):** si tras actualizar `.venv-exotic` vuelve a aparecer `VerifyError: 'NAXIS1' card at the wrong place`, elimina las claves `SIMPLE`, `BITPIX`, `NAXIS`, `NAXIS1`, `NAXIS2`, `EXTEND` de `wcs_header` y usa `output_verify="fix+ignore"` en `.venv-exotic\Lib\site-packages\exotic\api\plate_solution.py` antes de `hdu.writeto(...)`.
- **Caché de Gaia DR3:** el plate-solver guarda los resultados en `data/cache/` para evitar errores `503` puntuales de ESA TAP.
- **Imágenes mínimas para tránsito:** desactiva *Descartar/restaurar en bloque* antes de descartar fotogramas individuales; con menos de 5 imágenes activas la app impide lanzar EXOTIC.

---

## Pruebas Automatizadas

Ejecuta la suite de pruebas con:

```powershell
python -m pytest -v
```

---

## Seguridad

- `AAVSO_API_TOKEN` y cualquier credencial se almacenan exclusivamente en `.env` (excluido en `.gitignore`).
- Los tokens nunca se incrustan en `inits.json`, paquetes ZIP exportados ni respuestas completas de la API.
- La subida asistida con Playwright abre un navegador visible para respetar el inicio de sesión y cualquier verificación humana del portal de AAVSO.

---

## Documentación Adicional

- [docs/API_AAVSO.md](docs/API_AAVSO.md) — Estado real de las APIs de AAVSO, autenticación y adaptadores.
- [docs/ARQUITECTURA_Y_PLAN.md](docs/ARQUITECTURA_Y_PLAN.md) — Arquitectura completa, diagramas y estrategia ante actualizaciones de Colab.
