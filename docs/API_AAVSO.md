# Integración y Estado de la API de AAVSO

Este documento recoge los hallazgos sobre la accesibilidad real de los servicios de **AAVSO** (American Association of Variable Star Observers) y cómo están preparados en **ExoWatch Local**.

---

## 1. Estado Actual de los Servicios AAVSO

| Servicio | URL / Endpoint | Autenticación | Accesibilidad Real |
| :--- | :--- | :--- | :--- |
| **VSP Star Chart API** | `https://apps.aavso.org/vsp/api/chart/?format=json` | Pública (sin clave) | **100% accesible**. Devuelve cartas celestes JSON/PNG y estrellas de comparación. Usada en el Paso 2 de la app (junto a NextFinder). |
| **AAVSO REST API v2** | `https://api.aavso.org/v2/api/` | `Authorization: Token <API_KEY>` | **Accesible para consulta y validación de cuenta/datos** (ej. `GET /v2/api/observations/photometry/`, esquemas OpenAPI como `ExoplanetObservation`). **No expone actualmente un endpoint `POST` público abierto** para subir archivos de tránsitos de exoplanetas. |
| **Portal ExoSite (WebObs Exoplanet)** | `https://app.aavso.org/exosite/submit` | Sesión web de usuario AAVSO | **Canal oficial activo para envíos de EXOTIC**. Requiere cuenta AAVSO con *Observer Code*, perfil de equipo/sitio configurado, archivo `AAVSO_*.txt` inalterado y al menos 1 imagen del campo estelar (máx. 10 archivos y `< 2 MB` en total). |

---

## 2. Verificación Real Realizada con Token AAVSO v2

Pruebas ejecutadas directamente contra `https://api.aavso.org/v2/api` con un token válido:

| Endpoint | Parámetros / Método | Resultado Real | Conclusión |
| :--- | :--- | :--- | :--- |
| `/v2/api/observations/photometry/` | `GET ?limit=1` | **`HTTP 400`** (`"One of target, observer, or campaign must be filled."`) | Token **aceptado**, pero el endpoint exige filtro obligatorio. |
| `/v2/api/observations/photometry/` | `GET ?target=SS+Cyg&limit=1` (o `?observer=<OBSCODE>&limit=1`) | **`HTTP 200 OK`** | Conexión y autenticación `Authorization: Token` **100% operativas**. |
| `/v2/api/observations/exoplanets/` | `GET` / `POST` | **`HTTP 404 Not Found`** | Confirmado en vivo: AAVSO aún **no expone** un endpoint REST para subir tránsitos de exoplanetas. |

Por tanto, **para enviar tránsitos reales hoy** debe seleccionarse **`Portal AAVSO ExoSite (Paquete < 2 MB + Navegador Playwright)`**, manteniendo **REST API v2** en modo `dry_run=true` hasta que AAVSO habilite una ruta `POST` oficial.

---

## 3. Arquitectura de Adaptadores Implementada

El módulo `backend/services/aavso_client.py` implementa dos adaptadores configurables desde `.env`, `config/settings.json` o la pestaña **Ajustes y Colab**:

### A. `AAVSORestApiAdapter` (Preparado para REST API v2)

- **Cabecera de autenticación**: `Authorization: Token <AAVSO_API_TOKEN>`
- **Test de conexión real**: `POST /api/aavso/test-api` consulta `GET {AAVSO_API_BASE_URL}/observations/photometry/` enviando `observer=<OBSCODE>` (si está configurado) o `target=SS Cyg` con `limit=1`, devolviendo **`HTTP 200 OK`**.
- **Mapeo de datos**: convierte el archivo `AAVSO_*.txt` de EXOTIC + la decisión de valoración humana al esquema JSON preparado con `observer_code`, `target_name`, `telescope`, `filter_name`, `metadata`, `metrics`, `human_review` y `observations`.
- **Seguridad `dry_run`**: por defecto `AAVSO_API_DRY_RUN=true`. Simula el envío y muestra la vista previa del payload sin transmitir datos. Cuando AAVSO habilite un endpoint `POST` público (o si configuras un proxy propio), solo tendrás que actualizar:
  - `AAVSO_API_BASE_URL`
  - `AAVSO_API_SUBMIT_PATH`
  - `AAVSO_API_TOKEN`
  - `AAVSO_API_DRY_RUN=false`

### B. `AAVSOExoSiteAdapter` (Operativo hoy)

- **Requisito**: ejecutar el servidor desde **`.venv\Scripts\python.exe`** (donde están instalados `playwright` y Chromium).
- **Validación previa**:
  - Comprueba que el usuario haya **aprobado** explícitamente la sesión (`HTTP 403` en caso contrario).
  - Verifica presencia de `#OBSCODE` válido en `AAVSO_*.txt`.
  - Asegura que el reporte `AAVSO_*.txt` se adjunta sin alterar sus columnas.
- **Empaquetado ZIP (`< 2 MB`, máx. 10 archivos)**:
  - Incluye `AAVSO_*.txt` y las imágenes (`FOV`, `FinalLightCurve`, `Triangle`).
  - Comprime/redimensiona automáticamente las imágenes si superan el presupuesto de tamaño para respetar el límite de ExoSite.
- **Subida asistida con Playwright**:
  - Abre un navegador **Chromium visible** en `https://app.aavso.org/exosite/submit`.
  - Si ya hay sesión iniciada y existe un `input[type="file"]`, precarga el reporte `.txt`.
  - Deja el control final al usuario para iniciar sesión, verificar archivos y pulsar **Enviar**.

---

## 4. Variables de Configuración (`.env`)

```env
AAVSO_PRIMARY_OBSCODE=
AAVSO_SECONDARY_OBSCODES=

AAVSO_API_BASE_URL=https://api.aavso.org/v2/api
AAVSO_API_TOKEN=
AAVSO_API_DRY_RUN=true
AAVSO_API_SUBMIT_PATH=/observations/exoplanets/

AAVSO_EXOSITE_LOGIN_URL=https://app.aavso.org/accounts/login/
AAVSO_EXOSITE_SUBMIT_URL=https://app.aavso.org/exosite/submit
```
