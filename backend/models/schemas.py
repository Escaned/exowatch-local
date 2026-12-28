"""Esquemas Pydantic para la API de detección de exoplanetas y envío a AAVSO."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

SessionStatus = Literal[
    "CREATED",
    "READY",
    "RUNNING",
    "PENDING_REVIEW",
    "APPROVED",
    "REJECTED",
    "SUBMITTED",
    "ERROR",
]


class CreateSessionRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120, description="Nombre descriptivo de la sesión")
    mode: Literal["local_fits", "colab_import"] = "local_fits"
    fits_dir: str = Field("", description="Carpeta local con archivos .fits/.fits.gz/.fit")
    colab_output_dir: str = Field("", description="Carpeta _output exportada de Google Colab")
    planet_name: str = Field("", description="Nombre del exoplaneta (ej. HAT-P-32 b)")
    observation_date: str = Field("", description="Fecha de observación (YYYY-MM-DD)")
    telescope: str = Field("MicroObservatory", description="Telescopio utilizado")
    primary_obscode: str = Field("", description="Código de observador AAVSO primario")
    secondary_obscodes: str = Field("", description="Códigos secundarios separados por coma")


class ToggleFitsRequest(BaseModel):
    filename: str
    action: Literal["remove", "restore"]
    mass_mode: bool = False


class CentroidRequest(BaseModel):
    filename: str
    x: float
    y: float
    box_radius: int = Field(10, ge=3, le=40)


class SaveStarsRequest(BaseModel):
    target_coords: list[int] = Field(..., min_length=2, max_length=2)
    comp_coords: list[list[int]] = Field(..., min_length=1)
    planetary_params: dict[str, Any] = Field(default_factory=dict)
    observation_date: str = ""
    primary_obscode: str = ""
    secondary_obscodes: str = ""
    telescope: str = "MicroObservatory"
    pixel_scale_arcsec: float | None = None
    filter_name: str = "CV"


class ReviewDecisionRequest(BaseModel):
    decision: Literal["APPROVED", "REJECTED"]
    reviewer_name: str = Field("", max_length=120)
    notes: str = Field("", max_length=2000)
    checklist: dict[str, bool] = Field(default_factory=dict)


class AAVSOConfigUpdateRequest(BaseModel):
    mode: Literal["exosite_assisted", "rest_api_v2"] | None = None
    observer_name: str | None = None
    primary_obscode: str | None = None
    secondary_obscodes: str | None = None
    api_base_url: str | None = None
    api_submit_path: str | None = None
    api_token: str | None = None
    api_dry_run: bool | None = None
    exosite_submit_url: str | None = None
    exosite_login_url: str | None = None
    max_package_mb: float | None = Field(default=None, gt=0.1, le=20.0)


class AAVSOSubmitRequest(BaseModel):
    mode: Literal["exosite_assisted", "rest_api_v2", "package_only"] | None = None
    dry_run: bool | None = None
    launch_browser: bool = True


class ColabSyncRequest(BaseModel):
    notebook_path: str = ""
    apply_settings: bool = True
    install_update: bool = False
