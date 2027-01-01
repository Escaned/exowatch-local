# Diseño de Base de Datos de Observaciones (Historial y Control de Repeticiones)

Este documento define la arquitectura, el esquema de datos, el flujo anti-repetición y el contrato de integración para el **Catálogo / Base de Datos de Observaciones** de **ExoWatch Local**.

---

## 1. Decisión Arquitectónica: Integrada vs. Aplicación Externa

Tras evaluar ambas opciones para un uso en **2 o más ordenadores Windows**:

| Criterio | Integrada en ExoWatch Local (Elegida) | Aplicación externa independiente |
| :--- | :--- | :--- |
| **Aviso instantáneo en Pantalla 1** | Nativo (< 10 ms) al cargar `readme.txt` o elegir planeta | Depende de que la 2ª app esté arrancada |
| **Mantenimiento en 2 PCs** | Un solo `git pull` y un solo `start_app.bat` | Dos servidores, dos puertos y dos instalaciones |
| **Sincronización entre PCs** | Archivo único SQLite en Google Drive / Movistar Cloud | Requiere sincronizar BD o servidor remoto |
| **Extensibilidad futura** | API REST propia (`/api/observations/...`) + Webhook opcional | API propia |

**Arquitectura elegida:**
- **Base de datos SQLite integrada** dentro de **ExoWatch Local**, con ruta configurable en `.env` (`OBSERVATIONS_DB_PATH`) para poder colocar el archivo `observations.db` dentro de una carpeta sincronizada (**Google Drive** o **Movistar Cloud**) compartida entre tus ordenadores.
- **Nueva pestaña `Historial`** con buscador, vista agrupada por estrella/exoplaneta, alta manual de observaciones antiguas, importación CSV y exportación CSV.
- **API REST abierta (`/api/observations/...`) + Webhook opcional** (`OBSERVATIONS_WEBHOOK_URL`) para que cualquier futura aplicación externa pueda leer o recibir eventos automáticamente.

---

## 2. Arquitectura y Flujo de Datos

```mermaid
flowchart TD
    A["Pantalla 1: Elegir planeta o cargar readme.txt"] --> B["GET /api/observations/check"]
    B --> DB[("SQLite: observations.db\n(en Google Drive / Movistar Cloud)")]
    DB -->|"0 previas"| C1["🟢 Objetivo nuevo"]
    DB -->|"Misma estrella, otra fecha"| C2["🟡 Ya observado N veces (muestra fechas y estado)"]
    DB -->|"Mismo planeta y misma fecha"| C3["🔴 Alerta de duplicado exacto"]

    D["Pantalla 4: Aprobar / Rechazar / Enviar AAVSO"] --> E["Upsert automático en SQLite"]
    F["Sesiones existentes (data/sessions/*.json)"] --> E
    G["Alta manual / Importar CSV antiguo"] --> E
    E --> DB

    E -->|"Si OBSERVATIONS_WEBHOOK_URL activo"| WH["POST JSON (Webhook asíncrono\ncon firma HMAC opcional)"]
    EXT["Futura App Externa"] -->|"GET /api/observations/..."| DB
```

---

## 3. Seguridad de SQLite en Carpetas Sincronizadas (Google Drive / Movistar Cloud)

Guardar un archivo SQLite en una carpeta sincronizada en la nube requiere reglas concretas para evitar corrupción:

1. **Modo de diario en archivo único (`PRAGMA journal_mode = DELETE`)**:
   - Se evita `WAL` porque crea archivos auxiliares `-wal` y `-shm` que Google Drive / Movistar Cloud pueden sincronizar desfasados.
2. **Escritura segura (`PRAGMA synchronous = FULL; PRAGMA busy_timeout = 5000;`)**:
   - Garantiza que cada transacción quede cerrada en disco antes de que el cliente de sincronización suba el archivo.
3. **Copia de seguridad automática (`observations.db.bak`)**:
   - Antes de importaciones masivas (CSV o migración inicial) y en el primer arranque del día, se crea una copia `.bak` local.
4. **Ruta configurable en `.env`**:
   - Si `OBSERVATIONS_DB_PATH` está vacío, usa por defecto `data/observations.db`.
   - Para compartir entre tus 2 PCs, basta con apuntar en ambos `.env` a la misma carpeta sincronizada, p. ej.:
     ```env
     OBSERVATIONS_DB_PATH=C:\Users\escan\Google Drive\EXOTIC\observations.db
     ```
5. **Recomendación de uso:** no editar observaciones simultáneamente en los dos PCs en el mismo segundo; dejar terminar la sincronización de Drive/Cloud antes de abrir en el segundo equipo.

---

## 4. Esquema de Base de Datos (SQLite DDL)

```sql
CREATE TABLE IF NOT EXISTS observations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT UNIQUE,                  -- ID de sesión de ExoWatch Local (NULL si es alta manual/CSV)
    source TEXT NOT NULL DEFAULT 'exowatch', -- 'exowatch' | 'colab_import' | 'manual' | 'csv_import'

    -- Identificación normalizada para búsqueda y detección de repeticiones
    planet_name TEXT NOT NULL,               -- Ej. 'WASP-43 b'
    planet_name_norm TEXT NOT NULL,          -- Ej. 'wasp43b' (sin espacios/guiones, minúsculas)
    star_name TEXT NOT NULL,                 -- Ej. 'WASP-43'
    star_name_norm TEXT NOT NULL,            -- Ej. 'wasp43'
    constellation TEXT DEFAULT '',           -- Ej. 'Sextante (Sextans)'

    -- Datos de la observación
    observation_date TEXT NOT NULL,          -- YYYY-MM-DD (UT)
    telescope TEXT DEFAULT '',               -- Ej. 'MicroObservatory'
    filter_name TEXT DEFAULT '',             -- Ej. 'CV'
    observer_name TEXT DEFAULT '',
    primary_obscode TEXT DEFAULT '',

    -- Estado y valoración humana
    status TEXT NOT NULL DEFAULT 'PENDING_REVIEW', -- 'APPROVED' | 'REJECTED' | 'SUBMITTED' | 'PENDING_REVIEW'
    reviewer_name TEXT DEFAULT '',
    review_notes TEXT DEFAULT '',
    reviewed_at TEXT DEFAULT '',
    submitted_at TEXT DEFAULT '',
    aavso_channel TEXT DEFAULT '',           -- 'exosite_assisted' | 'rest_api_v2' | 'manual'

    -- Métricas científicas resumidas
    point_count INTEGER,
    duration_hours REAL,
    robust_depth REAL,
    expected_depth REAL,
    mean_error REAL,
    rms_approx REAL,
    snr REAL,
    oc_minutes REAL,
    quality_level TEXT DEFAULT '',           -- 'ALTA' | 'REVISAR' | 'BAJA'

    -- Telemetría horaria/atmosférica (migración suave ALTER TABLE)
    obs_start_utc TEXT DEFAULT '',
    obs_end_utc TEXT DEFAULT '',
    min_alt_deg REAL,
    max_airmass REAL,

    -- Rutas y parámetros autosuficientes de la carpeta *_output (migración suave ALTER TABLE)
    aavso_report_file TEXT DEFAULT '',
    output_dir TEXT DEFAULT '',
    lightcurve_png TEXT DEFAULT '',
    fov_png TEXT DEFAULT '',
    triangle_png TEXT DEFAULT '',
    inits_json_path TEXT DEFAULT '',
    planetary_params_json TEXT DEFAULT '',

    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_obs_star_norm ON observations(star_name_norm);
CREATE INDEX IF NOT EXISTS idx_obs_planet_norm ON observations(planet_name_norm);
CREATE INDEX IF NOT EXISTS idx_obs_date ON observations(observation_date DESC);
CREATE INDEX IF NOT EXISTS idx_obs_status ON observations(status);

-- Registro opcional de envíos a Webhooks externos
CREATE TABLE IF NOT EXISTS webhook_deliveries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    observation_id INTEGER NOT NULL,
    event_type TEXT NOT NULL,                -- 'observation.approved' | 'observation.rejected' | 'observation.submitted'
    target_url TEXT NOT NULL,
    http_status INTEGER,
    ok INTEGER NOT NULL DEFAULT 0,
    error_message TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (observation_id) REFERENCES observations(id) ON DELETE CASCADE
);
```

### Regla de normalización de nombres
Para que `WASP-43 b`, `wasp 43b` y `WASP-43` coincidan siempre al buscar duplicados:
- `normalize_key(text)` elimina espacios, guiones y guiones bajos en minúsculas (`re.sub(r"[^a-z0-9]+", "", text.lower())`).
- `star_name` se obtiene quitando la letra final del planeta (`\s+[b-z]$`).

---

## 5. Control Anti-Repetición en Pantalla 1 (`1. Sesiones y FITS`)

Cuando el usuario escribe un exoplaneta, selecciona una carpeta con `readme.txt` o sube un `readme.txt`:

1. El frontend llama a `GET /api/observations/check?planet=<planeta>&date=<YYYY-MM-DD>`.
2. El backend devuelve el conteo de observaciones previas de esa **estrella/exoplaneta**, sus fechas, estados y si coincide la misma fecha.
3. Se muestra un banner claro justo debajo del campo **Exoplaneta**:
   - **🟢 Nuevo objetivo:** *"Sin observaciones previas de `WASP-43 b` en tu historial."*
   - **🟡 Ya observado anteriormente:** *"Tienes **2 observaciones previas** de `WASP-43 b` (última: `2026-12-24`, 1 enviada a AAVSO). Puedes continuar si deseas otra noche para seguimiento TTV."*
   - **🔴 Posible duplicado exacto:** *"Ya existe una observación de `WASP-43 b` para la misma fecha `2026-12-24` (estado: `APPROVED`). Verifica que no estés repitiendo el mismo dataset."*

*(El aviso nunca bloquea a la fuerza: te informa con precisión para que tú decidas).*

---

## 6. Diseño de la Pestaña `Historial`

1. **Tarjetas de resumen global (KPIs):**
   - Total observaciones registradas · Estrellas/planetas únicos · Aprobadas · Enviadas a AAVSO.
2. **Barra de búsqueda y filtros:**
   - Búsqueda instantánea por estrella, exoplaneta, constelación o notas.
   - Filtros por **Estado** (`Todos`, `SUBMITTED`, `APPROVED`, `REJECTED`), **Telescopio** y conmutador de vista:
     - **Vista Agrupada por Estrella/Planeta:** 1 fila por objetivo mostrando nº total de observaciones, nº enviadas a AAVSO, primera/última fecha, mejor SNR y botón rápido *"Ver detalle"*.
     - **Vista Tabla Completa:** todas las observaciones individuales ordenadas por fecha con estado, calidad, SNR, `O-C`, notas y acciones (**`📊 Curvas`** para Parte 4 en modo solo consulta, **`🔬 Ficha`** para Parte 5 de esa observación concreta sin exigir sesión abierta, *Marcar enviada a AAVSO* y *Eliminar*).
   - **Limpieza automática de Pantalla 1:** al listar sesiones (`GET /api/sessions`), si la carpeta FITS original de una sesión `local_fits` ya fue borrada (con salvaguarda de que su carpeta padre sí exista), se archiva primero en SQLite guardando rutas de `*_output` y `planetary_params_json`, y después se retira de Pantalla 1.
3. **Acciones de datos:**
   - **+ Añadir observación antigua** (formulario modal para registrar noches pasadas hechas en Colab o enviadas antes a AAVSO).
   - **Importar CSV** (con plantilla y mapeo flexible de columnas: `planet_name`, `observation_date`, `status`, `telescope`, `filter_name`, `notes`).
   - **Sincronizar sesiones actuales** (importa automáticamente las sesiones de `data/sessions/*.json` sin duplicar por `session_id`).
   - **Exportar CSV** (descarga todo el historial filtrado para Excel/análisis).

---

## 7. API REST y Webhook Opcional para Futuras Apps Externas

### Endpoints REST locales (`/api/observations`)

| Método | Ruta | Descripción |
| :--- | :--- | :--- |
| `GET` | `/api/observations` | Lista observaciones con filtros (`q`, `star`, `planet`, `status`, `telescope`, `limit`, `offset`) |
| `GET` | `/api/observations/summary` | KPIs globales + lista agrupada por estrella/exoplaneta (conteo, última fecha, enviadas) |
| `GET` | `/api/observations/check` | Comprueba repeticiones para un `planet`/`star` y `date` opcional (usado por Pantalla 1) |
| `POST` | `/api/observations` | Alta manual de una observación (histórica o externa) |
| `PUT` | `/api/observations/{id}` | Actualiza estado, notas o metadatos de una observación |
| `DELETE` | `/api/observations/{id}` | Elimina un registro del historial |
| `POST` | `/api/observations/sync-sessions` | Importa/actualiza automáticamente las sesiones existentes en `data/sessions/` |
| `POST` | `/api/observations/import-csv` | Importación masiva desde archivo `.csv` |
| `GET` | `/api/observations/export.csv` | Descarga del catálogo completo (o filtrado) en formato CSV |
| `GET` | `/api/observations/{id}/results` | Devuelve curvas, métricas, imágenes disponibles y reporte `AAVSO_*.txt` desde `*_output` (modo solo consulta para Parte 4) |
| `GET` | `/api/observations/{id}/asset` | Sirve `lightcurve_png`, `fov_png`, `triangle_png` o `aavso_txt` directamente desde `*_output` sin depender de `data/sessions/` |
| `GET` | `/api/observations/{id}/science-profile` | Consulta la Ficha Científica y comparativa NASA de la observación (`use_cache=not refresh`) para Parte 5 |

### Webhook Opcional (desactivado por defecto)
Variables en `.env`:
```env
OBSERVATIONS_DB_PATH=
OBSERVATIONS_WEBHOOK_URL=
OBSERVATIONS_WEBHOOK_SECRET=
```

Cuando `OBSERVATIONS_WEBHOOK_URL` esté configurada, al aprobar, rechazar o enviar una observación a AAVSO se enviará de forma asíncrona (en hilo secundario, sin ralentizar la UI) un `POST` JSON:

```json
{
  "event": "observation.submitted",
  "sent_at": "2026-12-31T12:30:00Z",
  "observation": {
    "id": 14,
    "session_id": "566ee802c4d0",
    "planet_name": "WASP-36 b",
    "star_name": "WASP-36",
    "observation_date": "2026-12-28",
    "status": "SUBMITTED",
    "primary_obscode": "LAEE",
    "snr": 2.45,
    "oc_minutes": -3.2,
    "quality_level": "ALTA"
  }
}
```

- Si `OBSERVATIONS_WEBHOOK_SECRET` está informado, se adjunta la cabecera `X-ExoWatch-Signature: sha256=<hmac>` para verificación de autenticidad en la app receptora.
- Cada intento queda registrado en la tabla `webhook_deliveries`.
