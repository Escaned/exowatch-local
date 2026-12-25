"""Verifica la detección automática de rama, CLI y rutas en EXOTIC_Standard (2).ipynb."""

from backend.services.colab_sync import inspect_colab_notebook


def test_inspect_real_colab_notebook():
    result = inspect_colab_notebook("EXOTIC_Standard (2).ipynb")
    assert result["detected_repo_url"] == "https://github.com/rzellem/EXOTIC.git"
    assert result["detected_branch"] == "michael_fitzgeralds_wonderful_branch_of_magic"
    assert result["uses_nextfinder"] is True
    assert result["output_subdirs"]["aavso"] == "AAVSO_Files"
    assert result["output_subdirs"]["working"] == "working_artifacts"
    assert result["output_subdirs"]["diagnostics"] == "Diagnostics"
    assert result["cell_count"] >= 6
