"""Verifica generación de inits.json, localización resiliente de salidas, centroide y telemetría FITS."""

import json
from pathlib import Path

import numpy as np
from astropy.io import fits

from backend.services.exotic_runner import build_inits_payload, locate_exotic_outputs, write_inits_file
from backend.services.fits_service import (
    _parse_iso_to_utc,
    discard_fits_batch,
    get_observation_telemetry,
)


def test_build_and_write_inits_json(tmp_path: Path):
    payload = build_inits_payload(
        fits_dir=str(tmp_path / "fits"),
        output_dir=str(tmp_path / "out"),
        first_image=str(tmp_path / "fits" / "img01.fits"),
        target_coords=[424, 286],
        comp_coords=[[326, 365], [416, 343]],
        planetary_params={"Planet Name": "HAT-P-32 b"},
        observation_date="2026-12-24",
        primary_obscode="ZRE",
        telescope="MicroObservatory",
    )
    out_file = write_inits_file(payload, tmp_path / "out" / "inits.json")
    loaded = json.loads(out_file.read_text(encoding="utf-8"))
    assert loaded["user_info"]["Target Star X & Y Pixel"] == [424, 286]
    assert loaded["user_info"]["Comparison Star(s) X & Y Pixel"] == [[326, 365], [416, 343]]
    assert loaded["user_info"]["AAVSO Observer Code (N/A if none)"] == "ZRE"
    assert loaded["planetary_parameters"]["Planet Name"] == "HAT-P-32 b"


def test_locate_exotic_outputs_fallback(tmp_path: Path):
    # Estructura alternativa por si una futura versión del Colab cambia carpetas
    aavso_txt = tmp_path / "AAVSO_TestPlanet_2026.txt"
    lc_png = tmp_path / "FinalLightCurve_TestPlanet.png"
    aavso_txt.write_text("#OBSCODE=ZRE\n", encoding="utf-8")
    lc_png.write_bytes(b"png")

    found = locate_exotic_outputs(tmp_path)
    assert found["aavso_txt"] == str(aavso_txt)
    assert found["lightcurve_png"] == str(lc_png)
    assert found["fov_png"] is None


def test_parse_iso_to_utc_with_offset():
    dt = _parse_iso_to_utc("2026-12-05T20:39:54.744-0700")
    assert dt is not None
    assert dt.strftime("%Y-%m-%d %H:%M:%S") == "2026-12-06 03:39:54"

    dt_z = _parse_iso_to_utc("2026-12-06T03:39:54Z")
    assert dt_z is not None
    assert dt_z.strftime("%Y-%m-%d %H:%M:%S") == "2026-12-06 03:39:54"

    assert _parse_iso_to_utc("no-es-una-fecha") is None


def test_observation_telemetry_and_discard_batch(tmp_path: Path):
    fits_dir = tmp_path / "fits"
    fits_dir.mkdir()

    # Dos tomas sintéticas con coordenadas y sitio tipo Whipple Observatory
    # En 2026-12-06 03:39 UT WASP-52 está alto (~54°) y a las 06:45 UT está bajo (<20°)
    entries = [
        ("frame_01.fits", "2026-12-05T20:39:54-0700", "2026-12-05T20:40:54-0700"),
        ("frame_02.fits", "2026-12-05T23:45:16-0700", "2026-12-05T23:46:16-0700"),
    ]
    for name, date_obs, date_end in entries:
        hdu = fits.PrimaryHDU(np.zeros((16, 16), dtype=np.float32))
        hdu.header["DATE-OBS"] = date_obs
        hdu.header["DATE-END"] = date_end
        hdu.header["EXPTIME"] = 60.0
        hdu.header["LATITUDE"] = 31.68
        hdu.header["LONGITUD"] = -110.88
        hdu.header["HEIGHT"] = 1268.0
        hdu.header["OBSERVAT"] = "Whipple Observatory"
        hdu.header["WEATHER"] = 67
        hdu.header["RA"] = 348.823375
        hdu.header["DEC"] = 8.903003
        hdu.writeto(fits_dir / name, overwrite=True)

    telemetry = get_observation_telemetry(fits_dir)
    summary = telemetry["summary"]
    frames = telemetry["frames"]

    assert summary["obs_date_utc"] == "2026-12-06"
    assert summary["start_utc"] == "03:39:54"
    assert summary["end_utc"] == "06:46:16"
    assert 3.0 < summary["duration_hours"] < 3.2
    assert summary["weather_score"] == 67
    assert summary["observatory"] == "Whipple Observatory"
    assert len(frames) == 2

    assert frames[0]["quality_flag"] == "good"
    assert frames[0]["alt_deg"] > 45.0
    assert frames[0]["airmass"] < 1.5

    assert frames[1]["quality_flag"] == "low"
    assert frames[1]["alt_deg"] < 20.0
    assert frames[1]["airmass"] > 2.9
    assert summary["low_alt_count"] == 1
    assert summary["low_alt_files"] == ["frame_02.fits"]

    # Descartar lote de baja altura
    result = discard_fits_batch(fits_dir, summary["low_alt_files"])
    assert result["affected"] == ["frame_02.fits"]
    assert result["active"] == ["frame_01.fits"]
    assert result["removed"] == ["frame_02.fits"]
