# Plan de Implementación: Plataforma Local de Detección de Exoplanetas (EXOTIC + AAVSO)

## 1. Resumen del Sistema

Aplicación Web Local (**FastAPI + Interfaz Web Interactiva**) en este espacio de trabajo que reemplaza y mejora la experiencia del cuaderno `EXOTIC_Standard (2).ipynb`, permitiendo:

1. **Modo Dual de Trabajo**:
   - **Procesamiento local completo**: Reducción fotométrica y ajuste de curvas de luz de archivos `.fits` / `.fits.gz` / `.fit` en local usando el motor oficial `EXOTIC`.
   - **Importación desde Google Colab**: Carga directa de cualquier carpeta `_output` ya procesada en Google Colab para revisarla, validarla y gestionarla hacia AAVSO sin repetir el cálculo.
2. **Adaptación a actualizaciones regulares del Google Colab**:
   - Aislamiento del motor `EXOTIC` en un entorno virtual dedicado compatible (Python 3.10 gestionado con `uv`, independiente del Python del sistema) y un **Sincronizador de Colab/GitHub** que lee nuevas versiones del `.ipynb` para actualizar ramas, parámetros y rutas de salida sin romper la aplicación.
3. **Valoración Humana Obligatoria (Human-in-the-Loop)**:
   - Ningún resultado puede enviarse a AAVSO sin que el usuario inspeccione la curva de luz, el campo estelar (FOV), el diagrama `Triangle` y las métricas extraídas del reporte, marcando explícitamente la sesión como **Aprobada**.
4. **Integración AAVSO Preparada**:
   - Configuración completa para **AAVSO REST API v2** (`Authorization: Token ...`) junto con un **Empaquetador Validado + Subida Asistida con Playwright** al portal oficial **AAVSO ExoSite** (`https://app.aavso.org/exosite/submit`).

---

## 2. Arquitectura y Flujo de Usuario

```mermaid
flowchart TD
    A["Inicio: Nueva Sesión"] --> B{"Origen de Datos"}
    B -->|"Imágenes FITS locales"| C["Paso 1: Carga y Limpieza Visual de FITS"]
    B -->|"Carpeta _output de Colab"| G["Importador de Resultados EXOTIC"]

    C --> D["Paso 2: Parámetros NASA Exoplanet Archive + Obscode AAVSO"]
    D --> E["Paso 3: Visor FITS + Cartas AAVSO VSP y NextFinder"]
    E -->|"Clic en estrella objetivo y comparaciones"| F["Generación de inits.json y Ejecución EXOTIC (Logs en vivo)"]

    F --> G
    G --> H["Paso 4: Panel de Valoración del Usuario (Human-in-the-Loop)"]

    H -->|"Usuario rechaza"| E
    H -->|"Usuario aprueba explícitamente"| I["Estado: APROBADO (Registro de Auditoría)"]

    I --> J{"Envío a AAVSO"}
    J -->|"Modo API REST v2"| K["Cliente REST Token (Validación / Endpoint Configurable)"]
    J -->|"Modo ExoSite Actual"| L["Paquete Validado (<2MB) + Subida Asistida Playwright"]
```

---

## 3. Estrategia de Doble Entorno Python

- **Entorno de la Aplicación (`.venv`, Python 3.12)**: Ejecuta FastAPI, servidor web, lectura FITS (`astropy`), `scipy`, plate-solving (`platesolve_service.py`), Playwright (+ Chromium) y el cliente AAVSO.
- **Entorno del Motor Científico (`.venv-exotic`, Python 3.12)**: Contiene exclusivamente `exotic` (`4.3.2.dev266+`, que requiere **Python >= 3.12**) y sus dependencias científicas (`numba`, `ultranest`, `barycorrpy`, `photutils`, `astroalign`).
- **Módulo `colab_sync.py`**:
  - Parsea el JSON de cualquier cuaderno `.ipynb`.
  - Detecta la URL y rama exacta de GitHub usada en `!pip install ... EXOTIC.git@...`.
  - Detecta cambios en comandos CLI y subdirectorios (`AAVSO_Files/`, `working_artifacts/`, `Diagnostics/`).
  - Ejecuta `uv pip install --python .venv-exotic --upgrade git+https://github.com/rzellem/EXOTIC.git@<rama>`.
- **Módulo `platesolve_service.py`**:
  - Prioriza **NextAstro (TAN-SIP oficial de EXOTIC)** ejecutado en `.venv-exotic` con caché local de `wcs.fits` en `data/cache/`.
  - Si NextAstro no está disponible o falla, usa **Gaia DR3 (ESA TAP)** como respaldo geométrico local con caché y reintentos automáticos.
  - Proyecta el objetivo (`RA/Dec` de NASA Exoplanet Archive) y hasta 5 estrellas de comparación oficiales de **AAVSO VSP** a coordenadas exactas de píxel `(x, y)`.
- **Módulo `exotic_runner.py` y Perfil de Observador**:
  - Salida sin buffer (`PYTHONUNBUFFERED=1`), persistida en `exotic_run.log`, con colapsado en una sola línea de `Thinking | / - \` (animada en frontend cada `120 ms`) y recuperación automática del estado `RUNNING`.
  - Perfil de observador persistente en `.env` (`AAVSO_OBSERVER_NAME` y `AAVSO_PRIMARY_OBSCODE`) que autorrellena **Pantalla 1** y **Pantalla 4** (revisor y certificado).
  - Comprobación automática de actualizaciones de EXOTIC en GitHub al arrancar (`GET /api/exotic/check-updates`) con aviso visual en rojo si `update_available === true`.
- **Localizador Resiliente de Salidas**: Busca los resultados en las rutas canónicas y aplica patrones `glob` de respaldo (`AAVSO_*.txt`, `*LightCurve*.png`, `*FOV*.png`, `*Triangle*.png`).

---

## 4. Endpoints Principales de la API Local

- **Sesiones, FITS y Utilidades**: `GET/POST /api/sessions`, `GET/DELETE /api/sessions/{id}`, `GET /api/sessions/{id}/fits`, `GET /api/sessions/{id}/fits/image`, `GET /api/sessions/{id}/fits/geometry`, `POST /api/sessions/{id}/fits/toggle`, `POST /api/sessions/{id}/fits/centroid`, `POST /api/sessions/{id}/fits/auto-detect`, `GET /api/nasa/planet`, `POST /api/utils/pick-folder`, `POST /api/utils/parse-readme-txt`.
- **Reducción EXOTIC**: `GET /api/sessions/{id}/charts` (auto-consulta NASA y normaliza estrella anfitriona si faltan `RA/Dec`), `POST /api/sessions/{id}/inits`, `POST /api/sessions/{id}/run` (bloquea si `< 5` FITS activos), `GET /api/sessions/{id}/run/status`, `POST /api/sessions/{id}/run/cancel`.
- **Valoración Humana, Ficha Científica y Certificado**: `GET /api/sessions/{id}/results`, `GET /api/sessions/{id}/results/asset`, `POST /api/sessions/{id}/review`, `GET /api/sessions/{id}/science-profile`, `POST /api/sessions/{id}/certificate`, `GET /api/sessions/{id}/certificate/download`.
- **AAVSO y Sincronización Colab**: `GET/PUT /api/aavso/config`, `POST /api/aavso/test-api`, `POST /api/sessions/{id}/aavso/package`, `GET /api/sessions/{id}/aavso/package/download`, `POST /api/sessions/{id}/aavso/submit`, `GET /api/exotic/status`, `POST /api/exotic/sync`, `POST /api/exotic/upload-notebook`.
