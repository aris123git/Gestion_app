"""Vérifie que le build PyInstaller **onedir** embarque les modules UI
critiques (et le plugin Qt Windows), sans tout lancer réellement.

En onedir, le PYZ (bytecode Python pur) reste embarqué dans le petit
``GestionCommerciale.exe`` (via ``EXE(..., exclude_binaries=True)``) ;
seuls les binaires/DLL/data (dont les plugins Qt) sont externalisés dans le
sous-dossier ``_internal`` à côté, par ``COLLECT(...)``.
"""

from __future__ import annotations

import sys
from pathlib import Path

REQUIRED = (
    "app.ui.app",
    "app.ui.main_window",
    "app.ui.login_dialog",
    "app.ui.pages.maquis_inventaire_page",
    "app.main",
)


def _find_bundle(path: Path) -> tuple[Path, Path]:
    """Retourne (exe, dossier_internal) pour un build onedir.

    Accepte soit le dossier ``dist/GestionCommerciale``, soit directement
    l'exe à l'intérieur.
    """
    if path.is_file() and path.suffix.lower() == ".exe":
        folder = path.parent
        exe = path
    elif path.is_dir():
        folder = path
        exe = folder / "GestionCommerciale.exe"
        if not exe.is_file():
            # On nous a peut-être passé le dossier parent (dist/).
            folder = folder / "GestionCommerciale"
            exe = folder / "GestionCommerciale.exe"
    else:
        raise FileNotFoundError(f"Introuvable : {path}")

    if not exe.is_file():
        raise FileNotFoundError(f"EXE introuvable sous {path}")

    internal = folder / "_internal"
    if not internal.is_dir():
        raise FileNotFoundError(f"Dossier _internal introuvable sous {folder}")
    return exe, internal


def _archive_names(exe: Path) -> set[str]:
    try:
        from PyInstaller.archive.readers import CArchiveReader
    except ImportError:
        return set()
    archive = CArchiveReader(str(exe))
    return {str(name) for name in archive.toc}


def _pyz_modules(exe: Path) -> set[str]:
    """Lit les noms de modules dans le PYZ embarqué dans l'exe (CArchive)."""
    try:
        from PyInstaller.archive.readers import CArchiveReader
        from PyInstaller.loader.pyimod01_archive import ZlibArchiveReader
    except ImportError:
        return set()

    archive = CArchiveReader(str(exe))
    pyz_name = next(
        (name for name in archive.toc if str(name).lower().endswith(".pyz")),
        None,
    )
    if not pyz_name:
        return set()
    pyz_path = exe.with_suffix(".pyz")
    pyz_path.write_bytes(archive.extract(pyz_name))
    try:
        zlib_archive = ZlibArchiveReader(str(pyz_path))
        return set(zlib_archive.toc.keys())
    finally:
        pyz_path.unlink(missing_ok=True)


def _qt_platform_present(internal: Path) -> bool:
    """En onedir, les DLL Qt (dont qwindows.dll) sont de vrais fichiers
    dans _internal — pas besoin de lire une archive pour ça."""
    return any(internal.rglob("qwindows.dll"))


def main() -> int:
    if len(sys.argv) > 1:
        target = Path(sys.argv[1])
    else:
        target = Path("dist") / "GestionCommerciale"

    try:
        exe, internal = _find_bundle(target)
    except FileNotFoundError as exc:
        print(exc, file=sys.stderr)
        return 1

    try:
        from PyInstaller.archive.readers import CArchiveReader  # noqa: F401
    except ImportError:
        print(f"OK — EXE présent ({exe}), vérif PYZ ignorée (PyInstaller absent)")
        return 0

    pyz_hits = _pyz_modules(exe)
    if not pyz_hits:
        print("Aucun PYZ dans l'EXE — bundle invalide ?", file=sys.stderr)
        return 1

    missing = [name for name in REQUIRED if name not in pyz_hits]
    if missing:
        print("Modules manquants dans le PYZ :", ", ".join(missing), file=sys.stderr)
        print(f"  trouvés: {[m for m in REQUIRED if m in pyz_hits]}", file=sys.stderr)
        return 1

    if not _qt_platform_present(internal):
        print("Plugin Qt qwindows.dll introuvable dans _internal.", file=sys.stderr)
        return 1

    print(f"OK — modules critiques présents dans {exe.name} (onedir)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
