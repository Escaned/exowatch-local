"""Aplica de forma idempotente el parche de cabecera WCS (astropy 8.0.3) en EXOTIC."""

from __future__ import annotations

from pathlib import Path
import sys


def patch_plate_solution(venv_dir: Path | None = None) -> bool:
    root = Path(__file__).resolve().parent.parent
    base = venv_dir or (root / ".venv-exotic")
    candidates = [
        base / "Lib" / "site-packages" / "exotic" / "api" / "plate_solution.py",
    ]
    # Soporte Linux/macOS
    candidates.extend(base.glob("lib/python*/site-packages/exotic/api/plate_solution.py"))

    target = next((p for p in candidates if p.is_file()), None)
    if target is None:
        print("No se encontró exotic/api/plate_solution.py (se omite el parche).")
        return False

    text = target.read_text(encoding="utf-8")
    if 'for _k in ("SIMPLE", "BITPIX", "NAXIS", "NAXIS1", "NAXIS2", "EXTEND"):' in text:
        print(f"Parche WCS ya aplicado en: {target}")
        return True

    old = (
        '        hdu = PrimaryHDU(data=getdata(filename=self.file), header=wcs_header)\n'
        '        hdu.writeto(wcs_file, overwrite=True)'
    )
    new = (
        '        for _k in ("SIMPLE", "BITPIX", "NAXIS", "NAXIS1", "NAXIS2", "EXTEND"):\n'
        '            if _k in wcs_header:\n'
        '                del wcs_header[_k]\n'
        '        hdu = PrimaryHDU(data=getdata(filename=self.file), header=wcs_header)\n'
        '        hdu.writeto(wcs_file, overwrite=True, output_verify="fix+ignore")'
    )

    if old not in text:
        print(f"La versión instalada de plate_solution.py no requiere o no coincide con el parche: {target}")
        return False

    target.write_text(text.replace(old, new, 1), encoding="utf-8")
    print(f"Parche WCS aplicado correctamente en: {target}")
    return True


if __name__ == "__main__":
    arg_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    patch_plate_solution(arg_dir)
