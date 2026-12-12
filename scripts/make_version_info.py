"""Génère ``version_info.txt`` (métadonnées Windows) pour PyInstaller.

Un exécutable sans aucune métadonnée (éditeur, nom de produit, version…)
est plus facilement suspecté par les antivirus heuristiques. Ce script lit
la version déclarée dans ``app/__init__.py`` et produit un fichier au
format attendu par l'option ``version=`` de PyInstaller (syntaxe
``PyInstaller.utils.win32.versioninfo``).

Usage :
    python scripts/make_version_info.py [chemin_de_sortie]
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _read_metadata() -> tuple[str, str, str]:
    text = (ROOT / "app" / "__init__.py").read_text(encoding="utf-8")

    def _grab(pattern: str, default: str) -> str:
        m = re.search(pattern, text)
        return m.group(1) if m else default

    version = _grab(r'__version__\s*=\s*"([^"]+)"', "0.0.0")
    app_name = _grab(r'__app_name__\s*=\s*"([^"]+)"', "Gestion Commerciale")
    vendor = _grab(r'__vendor__\s*=\s*"([^"]+)"', "NexaDigit")
    return version, app_name, vendor


def _version_tuple(version: str) -> tuple[int, int, int, int]:
    parts = [p for p in re.split(r"[.\-+]", version) if p.isdigit()]
    nums = [int(p) for p in parts[:4]]
    while len(nums) < 4:
        nums.append(0)
    return tuple(nums)  # type: ignore[return-value]


def build(version: str, app_name: str, vendor: str) -> str:
    v = _version_tuple(version)
    v_str = ".".join(str(n) for n in v)
    return f"""# UTF-8
#
# Fichier généré automatiquement par scripts/make_version_info.py — ne pas
# éditer à la main, il est régénéré à chaque build.
VSVersionInfo(
  ffi=FixedFileInfo(
    filevers={v!r},
    prodvers={v!r},
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo(
      [
      StringTable(
        u'040c04b0',
        [StringStruct(u'CompanyName', u'{vendor}'),
        StringStruct(u'FileDescription', u'{app_name} — {vendor}'),
        StringStruct(u'FileVersion', u'{v_str}'),
        StringStruct(u'InternalName', u'GestionCommerciale'),
        StringStruct(u'LegalCopyright', u'\\u00a9 {vendor}'),
        StringStruct(u'OriginalFilename', u'GestionCommerciale.exe'),
        StringStruct(u'ProductName', u'{app_name}'),
        StringStruct(u'ProductVersion', u'{v_str}')])
      ]),
    VarFileInfo([VarStruct(u'Translation', [1036, 1200])])
  ]
)
"""


def main() -> int:
    out_path = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "version_info.txt"
    version, app_name, vendor = _read_metadata()
    out_path.write_text(build(version, app_name, vendor), encoding="utf-8")
    print(f"version_info.txt généré ({app_name} {version} — {vendor}) -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
