"""Pruebas de la Base de Datos de Observaciones (SQLite, anti-repetición, CSV y API REST)."""

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

import backend.config as cfg
from backend.main import app
from backend.services.observations_db import (
    check_duplicates,
    create_observation,
    export_observations_csv,
    get_observations_summary,
    import_observations_csv,
    init_db,
    normalize_key,
)


def _use_tmp_db(tmp_path: Path, monkeypatch) -> Path:
    db_path = tmp_path / "observations_test.db"
    monkeypatch.setenv("OBSERVATIONS_DB_PATH", str(db_path))
    monkeypatch.setattr(cfg, "ENV_PATH", tmp_path / ".env")
    return db_path


def test_sqlite_journal_mode_and_normalization(tmp_path: Path, monkeypatch):
    db_path = _use_tmp_db(tmp_path, monkeypatch)
    init_db()
    assert db_path.is_file()

    conn = sqlite3.connect(str(db_path))
    mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
    conn.close()
    assert mode.lower() == "delete"
    assert normalize_key("WASP-43 b") == "wasp43b"
    assert normalize_key("wasp 43-b") == "wasp43b"


def test_duplicate_detection_and_summary(tmp_path: Path, monkeypatch):
    _use_tmp_db(tmp_path, monkeypatch)
    create_observation({
        "planet_name": "WASP-43 b",
        "observation_date": "2026-12-24",
        "status": "SUBMITTED",
        "telescope": "MicroObservatory",
        "snr": 2.4,
    })

    # Objetivo nuevo
    new_chk = check_duplicates("HAT-P-32 b", "2026-12-30")
    assert new_chk["level"] == "new_target"
    assert new_chk["count"] == 0

    # Misma estrella, otra fecha
    prev_chk = check_duplicates("wasp 43", "2026-12-30")
    assert prev_chk["level"] == "already_observed"
    assert prev_chk["count"] == 1
    assert prev_chk["submitted_count"] == 1

    # Duplicado exacto (mismo planeta + misma fecha)
    dup_chk = check_duplicates("WASP-43b", "2026-12-24")
    assert dup_chk["level"] == "exact_duplicate"
    assert dup_chk["exact_date_match"] is True

    summary = get_observations_summary()
    assert summary["kpis"]["total"] == 1
    assert summary["kpis"]["submitted"] == 1
    assert summary["by_star"][0]["star_name"] == "WASP-43"


def test_csv_import_export_and_rest_api(tmp_path: Path, monkeypatch):
    _use_tmp_db(tmp_path, monkeypatch)
    csv_in = (
        "planet_name,observation_date,status,telescope,notes\n"
        "TrES-3 b,2026-12-10,SUBMITTED,MicroObservatory,Noche despejada\n"
        "WASP-12 b,2026-12-21,APPROVED,MicroObservatory,Buena curva\n"
    )
    imp = import_observations_csv(csv_in)
    assert imp["imported"] == 2
    assert imp["skipped"] == 0

    exported = export_observations_csv()
    assert "TrES-3 b" in exported
    assert "WASP-12 b" in exported

    client = TestClient(app)
    r_list = client.get("/api/observations")
    assert r_list.status_code == 200
    assert r_list.json()["total"] == 2

    r_chk = client.get("/api/observations/check", params={"planet": "TrES-3 b", "date": "2026-12-10"})
    assert r_chk.status_code == 200
    assert r_chk.json()["level"] == "exact_duplicate"

    obs_id = r_list.json()["observations"][0]["id"]
    r_upd = client.put(f"/api/observations/{obs_id}", json={"status": "SUBMITTED"})
    assert r_upd.status_code == 200
    assert r_upd.json()["observation"]["status"] == "SUBMITTED"

    r_del = client.delete(f"/api/observations/{obs_id}")
    assert r_del.status_code == 200


def test_auto_cleanup_archives_output_and_serves_history_results(tmp_path: Path, monkeypatch):
    _use_tmp_db(tmp_path, monkeypatch)

    # Aislar el almacén de sesiones en tmp_path
    import backend.services.session_store as ss

    sessions_dir = tmp_path / "sessions"
    sessions_dir.mkdir()
    monkeypatch.setattr(ss, "SESSIONS_DIR", sessions_dir)

    # Carpeta padre existente, pero fits_dir ya borrada; output_dir SÍ existe
    drive_dir = tmp_path / "drive"
    drive_dir.mkdir()
    missing_fits = drive_dir / "WASP-99_01012027"
    output_dir = drive_dir / "WASP-99_01012027_output"
    output_dir.mkdir()

    lc_png = output_dir / "FinalLightCurve_WASP-99 b.png"
    lc_png.write_bytes(b"\x89PNG\r\n\x1a\n")
    aavso_txt = output_dir / "AAVSO_WASP-99 b_2027-01-01.txt"
    aavso_txt.write_text(
        "#OBSCODE=LEAA\n#FILTER=CV\n#DATE,DIFF,ERR\n2461406.5,1.0,0.003\n2461406.52,0.985,0.003\n",
        encoding="utf-8",
    )

    rec = ss.create_session(
        {
            "name": "WASP-99 b (2027-01-01)",
            "mode": "local_fits",
            "fits_dir": str(missing_fits),
            "output_dir": str(output_dir),
            "planet_name": "WASP-99 b",
            "observation_date": "2027-01-01",
            "telescope": "MicroObservatory",
            "primary_obscode": "LEAA",
            "status": "APPROVED",
            "planetary_params": {"Planet Name": "WASP-99 b", "Ratio of Planet to Stellar Radius (Rp/Rs)": 0.12},
            "outputs": {},
        }
    )
    sid = rec["id"]

    # Al listar sesiones, archiva en SQLite y elimina el JSON de Pantalla 1
    from backend.services.observations_db import cleanup_sessions_without_fits, list_observations

    cleaned = cleanup_sessions_without_fits()
    assert len(cleaned) == 1
    assert cleaned[0]["id"] == sid
    assert ss.list_sessions() == []

    obs_list = list_observations()["observations"]
    assert len(obs_list) == 1
    obs = obs_list[0]
    assert obs["lightcurve_png"] == str(lc_png)
    assert obs["aavso_report_file"] == str(aavso_txt)
    assert "WASP-99 b" in obs["planetary_params_json"]

    # Endpoints del Historial siguen sirviendo resultados y PNG sin la sesión
    client = TestClient(app)
    r_res = client.get(f"/api/observations/{obs['id']}/results")
    assert r_res.status_code == 200
    body = r_res.json()
    assert body["read_only"] is True
    assert body["available_assets"]["lightcurve_png"] is True
    assert body["available_assets"]["aavso_txt"] is True

    r_img = client.get(f"/api/observations/{obs['id']}/asset", params={"key": "lightcurve_png"})
    assert r_img.status_code == 200
    assert r_img.content.startswith(b"\x89PNG")
