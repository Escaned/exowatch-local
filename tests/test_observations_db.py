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
