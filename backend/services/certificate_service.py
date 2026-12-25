"""Generador opcional de Certificado de Participación (equivalente al paso opcional de EXOTIC Standard)."""

from __future__ import annotations

import io
import re
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from PIL import Image, ImageDraw, ImageFont

from backend.config import DATA_DIR, ensure_runtime_dirs

OFFICIAL_FONT_URL = "https://drive.google.com/uc?export=download&id=1RBLawqZzdPYbGy5gj0Kr7o7miQW3dOjW"
OFFICIAL_TEMPLATE_URL = "https://drive.google.com/uc?export=download&id=1AA-53_0rkVNhAK8rTXEB_ip4kib2Bw6J"


def _safe_token(text: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "-", text.strip()).strip("-")
    return cleaned or "Observador"


def _templates_dir() -> Path:
    ensure_runtime_dirs()
    path = DATA_DIR / "templates"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _fetch_official_assets(allow_download: bool = True) -> tuple[Image.Image | None, Path | None]:
    """Intenta cargar (y cachear) la plantilla y fuente oficiales del Colab de Exoplanet Watch."""
    tdir = _templates_dir()
    img_path = tdir / "exotic_certificate_template.png"
    font_path = tdir / "Roboto-Bold.ttf"

    if allow_download:
        with httpx.Client(timeout=15.0, follow_redirects=True) as client:
            if not img_path.is_file():
                try:
                    r = client.get(OFFICIAL_TEMPLATE_URL)
                    if r.status_code == 200 and r.content[:4] in {b"\x89PNG", b"\xff\xd8\xff\xe0", b"\xff\xd8\xff\xe1"}:
                        img_path.write_bytes(r.content)
                except Exception:
                    pass
            if not font_path.is_file():
                try:
                    r = client.get(OFFICIAL_FONT_URL)
                    if r.status_code == 200 and len(r.content) > 10_000:
                        font_path.write_bytes(r.content)
                except Exception:
                    pass

    img = None
    if img_path.is_file():
        try:
            img = Image.open(img_path).convert("RGB")
        except Exception:
            img = None

    return img, (font_path if font_path.is_file() else None)


def _load_font(font_path: Path | None, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = [font_path] if font_path else []
    candidates.extend([
        Path(r"C:\Windows\Fonts\segoeuib.ttf"),
        Path(r"C:\Windows\Fonts\arialbd.ttf"),
        Path(r"C:\Windows\Fonts\arial.ttf"),
    ])
    for cand in candidates:
        if cand and cand.is_file():
            try:
                return ImageFont.truetype(str(cand), size)
            except OSError:
                continue
    return ImageFont.load_default()


def _create_fallback_certificate(
    observer_name: str,
    object_name: str,
    display_date: str,
    font_path: Path | None,
) -> Image.Image:
    """Genera un certificado estilizado local si no se pudo descargar la plantilla de Google Drive."""
    W, H = 1200, 760
    img = Image.new("RGB", (W, H), (11, 16, 32))
    draw = ImageDraw.Draw(img)

    # Marcos decorativos
    draw.rectangle([28, 28, W - 28, H - 28], outline=(79, 140, 255), width=4)
    draw.rectangle([42, 42, W - 42, H - 42], outline=(124, 58, 237), width=2)

    title_font = _load_font(font_path, 48)
    sub_font = _load_font(font_path, 24)
    name_font = _load_font(font_path, 52)
    body_font = _load_font(font_path, 28)
    small_font = _load_font(font_path, 20)

    def center_text(text: str, y: int, font: Any, color: tuple[int, int, int]) -> None:
        bbox = draw.textbbox((0, 0), text, font=font)
        tw = bbox[2] - bbox[0]
        draw.text(((W - tw) / 2, y), text, font=font, fill=color)

    center_text("CERTIFICADO DE PARTICIPACIÓN", 110, title_font, (230, 236, 255))
    center_text("DETECCIÓN DE EXOPLANETAS · EXOTIC / AAVSO", 178, sub_font, (148, 163, 200))
    draw.line([240, 230, W - 240, 230], fill=(79, 140, 255), width=2)

    center_text("Se certifica que", 285, sub_font, (148, 163, 200))
    center_text(observer_name, 335, name_font, (96, 165, 250))

    center_text("ha completado el análisis de la curva de luz de tránsito de", 435, sub_font, (148, 163, 200))
    center_text(object_name, 485, body_font, (251, 191, 36))

    draw.line([240, 565, W - 240, 565], fill=(42, 55, 95), width=2)
    center_text(f"Fecha: {display_date}", 605, small_font, (230, 236, 255))
    center_text("Generado localmente por ExoWatch Local", 650, small_font, (148, 163, 200))
    return img


def generate_participation_certificate(
    session: dict[str, Any],
    observer_name: str = "",
    allow_download: bool = True,
) -> dict[str, Any]:
    """Genera el certificado PNG de participación y lo guarda en la carpeta de salida de la sesión."""
    name = observer_name.strip()
    if not name:
        codes = [session.get("primary_obscode", "").strip()]
        sec = session.get("secondary_obscodes", "").strip()
        if sec:
            codes.append(sec)
        name = ", ".join(c for c in codes if c) or "Observador Local"

    object_name = (session.get("planet_name") or session.get("name") or "Exoplaneta").strip()
    numeric_date = datetime.today().strftime("%Y-%m-%d")
    display_date = datetime.today().strftime("%B %d, %Y")

    template_img, font_path = _fetch_official_assets(allow_download=allow_download)
    source = "official_template"

    if template_img is not None:
        img = template_img.copy()
        draw = ImageDraw.Draw(img)
        name_font = _load_font(font_path, 32)
        other_font = _load_font(font_path, 24)
        iw, _ = img.size

        def centered(text: str, font: Any, y: int, x_offset: int = 0) -> tuple[float, int]:
            bbox = draw.textbbox((0, 0), text, font=font)
            tw = bbox[2] - bbox[0]
            return ((iw - tw) / 2 + x_offset, y)

        draw.text(centered(name, name_font, 200), name, font=name_font, fill="black")
        draw.text(centered(object_name, other_font, 355, x_offset=175), object_name, font=other_font, fill="black")
        draw.text(centered(display_date, other_font, 329, x_offset=75), display_date, font=other_font, fill="black")
    else:
        source = "local_template"
        img = _create_fallback_certificate(name, object_name, display_date, font_path)

    out_dir = Path(session.get("output_dir") or (DATA_DIR / "exports"))
    out_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{_safe_token(name)}_{_safe_token(object_name)}_{numeric_date}_certificate.png"
    output_path = out_dir / filename
    img.save(output_path, format="PNG")

    return {
        "certificate_path": str(output_path),
        "certificate_name": filename,
        "observer_name": name,
        "object_name": object_name,
        "display_date": display_date,
        "source": source,
    }
