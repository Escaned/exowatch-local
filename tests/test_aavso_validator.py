"""Verifica el parseo de AAVSO_*.txt, el bloqueo obligatorio sin aprobación y los adaptadores AAVSO."""

from pathlib import Path

import pytest
from PIL import Image

from backend.services.aavso_client import build_exosite_package, submit_via_rest_api_v2
from backend.services.review_service import (
    assert_session_approved,
    parse_aavso_report,
    record_review_decision,
)


def _create_sample_outputs(tmp_path: Path, obscode: str = "ZRE") -> dict[str, str]:
    aavso_dir = tmp_path / "AAVSO_Files"
    aavso_dir.mkdir(parents=True)
    txt = aavso_dir / "AAVSO_HAT-P-32b_2026-12-24.txt"
    txt.write_text(
        "\n".join(
            [
                "#TYPE=EXOPLANET",
                f"#OBSCODE={obscode}",
                "#NAME=HAT-P-32 b",
                "#FILTER=CV",
                "#BJD_TDB,Relative_Flux,Relative_Flux_Uncertainty",
                "2460000.100,1.0001,0.0020",
                "2460000.110,0.9998,0.0021",
                "2460000.120,0.9780,0.0022",
                "2460000.130,0.9765,0.0020",
                "2460000.140,0.9995,0.0019",
                "2460000.150,1.0004,0.0020",
            ]
        ),
        encoding="utf-8",
    )

    fov = tmp_path / "FOV_HAT-P-32b_LinearStretch.png"
    Image.new("RGB", (400, 300), color=(20, 30, 50)).save(fov)
    return {"aavso_txt": str(txt), "fov_png": str(fov)}


def test_parse_aavso_report_and_obscode(tmp_path: Path):
    outputs = _create_sample_outputs(tmp_path, obscode="ZRE")
    report = parse_aavso_report(
        outputs["aavso_txt"],
        planetary_params={"Ratio of Planet to Stellar Radius (Rp/Rs)": 0.15},
    )
    assert report["obscode"] == "ZRE"
    assert report["has_valid_obscode"] is True
    assert report["point_count"] == 6
    assert report["metrics"]["estimated_depth"] is not None
    assert report["metrics"]["estimated_depth"] > 0.02
    assert report["metrics"]["robust_depth"] is not None
    assert report["metrics"]["duration_hours"] is not None
    assert report["metrics"]["expected_depth"] == pytest.approx(0.0225, abs=1e-4)
    assert report["metrics"]["snr_per_point"] is not None
    assert report["quality_summary"]["level"] in {"ALTA", "REVISAR", "BAJA"}
    assert report["warnings"] == []


def test_aavso_blocked_without_human_approval(tmp_path: Path):
    outputs = _create_sample_outputs(tmp_path)
    session = {
        "id": "test_block",
        "name": "Test Bloqueo",
        "planet_name": "HAT-P-32 b",
        "status": "PENDING_REVIEW",
        "outputs": outputs,
        "review": None,
    }
    with pytest.raises(PermissionError):
        assert_session_approved(session)
    with pytest.raises(PermissionError):
        build_exosite_package(session)
    with pytest.raises(PermissionError):
        submit_via_rest_api_v2(session, dry_run=True)


def test_aavso_allowed_after_approval(tmp_path: Path):
    outputs = _create_sample_outputs(tmp_path)
    session = {
        "id": "test_ok",
        "name": "Test Aprobado",
        "planet_name": "HAT-P-32 b",
        "telescope": "MicroObservatory",
        "status": "PENDING_REVIEW",
        "outputs": outputs,
        "review": None,
    }
    record_review_decision(
        session,
        decision="APPROVED",
        reviewer_name="Observador",
        notes="Tránsito claro.",
        checklist={"transit_visible": True, "fov_correct": True},
    )
    assert session["status"] == "APPROVED"

    pkg = build_exosite_package(session)
    assert pkg["within_limits"] is True
    assert pkg["file_count"] == 2
    assert Path(pkg["zip_path"]).is_file()

    rest_res = submit_via_rest_api_v2(session, dry_run=True)
    assert rest_res["ok"] is True
    assert rest_res["dry_run"] is True
    assert rest_res["payload_preview"]["observation_count"] == 6


def test_generate_participation_certificate_offline(tmp_path: Path):
    from backend.services.certificate_service import generate_participation_certificate

    session = {
        "id": "test_cert",
        "name": "Test Certificado",
        "planet_name": "HAT-P-32 b",
        "primary_obscode": "ZRE",
        "secondary_obscodes": "",
        "output_dir": str(tmp_path),
    }
    res = generate_participation_certificate(session, observer_name="Ana Pérez", allow_download=False)
    cert_path = Path(res["certificate_path"])
    assert cert_path.is_file()
    assert cert_path.suffix == ".png"
    assert cert_path.stat().st_size > 1000
    assert res["observer_name"] == "Ana Pérez"


def test_observer_name_and_code_config_persistence(tmp_path: Path, monkeypatch):
    from fastapi.testclient import TestClient

    import backend.config as cfg
    from backend.main import app

    tmp_env = tmp_path / ".env"
    monkeypatch.setattr(cfg, "ENV_PATH", tmp_env)
    monkeypatch.delenv("AAVSO_OBSERVER_NAME", raising=False)
    monkeypatch.delenv("AAVSO_PRIMARY_OBSCODE", raising=False)

    client = TestClient(app)
    res_put = client.put(
        "/api/aavso/config",
        json={"observer_name": "Carlos Observador", "primary_obscode": "ZRE"},
    )
    assert res_put.status_code == 200
    body = res_put.json()["config"]
    assert body["observer_name"] == "Carlos Observador"
    assert body["primary_obscode"] == "ZRE"

    res_get = client.get("/api/aavso/config")
    assert res_get.status_code == 200
    assert res_get.json()["config"]["observer_name"] == "Carlos Observador"
    assert res_get.json()["config"]["primary_obscode"] == "ZRE"


def test_exosite_credentials_saved_and_password_never_exposed(tmp_path: Path, monkeypatch):
    from fastapi.testclient import TestClient

    import backend.config as cfg
    from backend.main import app

    tmp_env = tmp_path / ".env"
    monkeypatch.setattr(cfg, "ENV_PATH", tmp_env)
    monkeypatch.delenv("AAVSO_USERNAME", raising=False)
    monkeypatch.delenv("AAVSO_PASSWORD", raising=False)

    client = TestClient(app)
    res_put = client.put(
        "/api/aavso/config",
        json={"aavso_username": "mi_usuario", "aavso_password": "mi_password_secreto"},
    )
    assert res_put.status_code == 200
    put_cfg = res_put.json()["config"]
    assert put_cfg["aavso_username"] == "mi_usuario"
    assert put_cfg["aavso_password_configured"] is True
    assert "aavso_password" not in put_cfg

    res_get = client.get("/api/aavso/config")
    assert res_get.status_code == 200
    get_cfg = res_get.json()["config"]
    assert get_cfg["aavso_username"] == "mi_usuario"
    assert get_cfg["aavso_password_configured"] is True
    assert "aavso_password" not in get_cfg
    assert "mi_password_secreto" not in res_get.text


def test_science_profile_helpers_and_comparison(tmp_path: Path):
    from backend.services.nasa_archive import (
        classify_exoplanet,
        classify_spectral_type,
        get_constellation_from_coords,
    )
    from backend.services.review_service import build_science_comparison

    # WASP-43 coordenadas -> Sextans (Sextante)
    const = get_constellation_from_coords(154.9081869, -9.8064431)
    assert const["latin"] == "Sextans"
    assert const["spanish"] == "Sextante"

    spec = classify_spectral_type("K7V", 4520.0)
    assert spec["spectral_class"] == "K"
    assert "naranja" in spec["description"].lower()

    cls = classify_exoplanet(rad_earth=11.6, orb_period_days=0.813, eq_temp_k=1440.0)
    assert "Júpiter" in cls and "caliente" in cls

    outputs = _create_sample_outputs(tmp_path, obscode="ZRE")
    report = parse_aavso_report(
        outputs["aavso_txt"],
        planetary_params={"Ratio of Planet to Stellar Radius (Rp/Rs)": 0.15},
    )
    mock_profile = {
        "planet": {
            "expected_depth": 0.0225,
            "rp_rs": 0.15,
            "rp_rs_err": 0.005,
            "radius_jupiter": 1.03,
            "radius_earth": 11.6,
            "tranmid_bjd": 2460000.125,
            "orbital_period_days": 1.306185,
            "transit_duration_hours": 1.5,
        },
        "star": {"radius_solar": 0.67},
    }
    rows = build_science_comparison(report, mock_profile)
    params = [r["parameter"] for r in rows]
    assert "Profundidad del tránsito" in params
    assert "Relación de radios (Rp/R*)" in params
    assert "Radio del planeta (Rp)" in params
    assert "Centro del tránsito (T₀) y O-C" in params
    assert "Cobertura vs. Duración" in params

