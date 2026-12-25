"""Verifica generación de inits.json, localización resiliente de salidas y centroide."""

import json
from pathlib import Path

from backend.services.exotic_runner import build_inits_payload, locate_exotic_outputs, write_inits_file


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
