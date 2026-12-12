"""Vérifie que le build PyInstaller **onedir** embarque les modules UI
critiques (et le plugin Qt Windows), sans tout lancer réellement."""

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
    elif path.is_dir():
        folder = path
    else:
        raise FileNotFoundError(f"Introuvable : {path}")

    exe = folder / "GestionCommerciale.exe"
    if not exe.is_file():
        # Peut-être qu'on nous a passé le dossier parent (dist/) : cherche
        # le sous-dossier du build onedir.
        candidate_dir = folder / "GestionCommerciale"
        exe = candidate_dir / "GestionCommerciale.exe"
        folder = candidate_dir
        if not exe.is_file():
            raise FileNotFoundError(f"EXE introuvable sous {path}")

    internal = folder / "_internal"
    if not internal.is_dir():
        raise FileNotFoundError(f"Dossier _internal introuvable sous {folder}")
    return exe, internal


def _pyz_modules(internal: Path) -> set[str]:
    try:
        from PyInstaller.loader.pyimod01_archive import ZlibArchiveReader
    except ImportError:
        return set()

    pyz_candidates = list(internal.glob("*.pyz")) + list(internal.glob("PYZ-*.pyz"))
    if not pyz_candidates:
        # Certaines versions de PyInstaller nomment l'archive d'après le
        # nom du build ; recherche large en dernier recours.
        pyz_candidates = list(internal.rglob("*.pyz"))
    if not pyz_candidates:
        return set()
    zlib_archive = ZlibArchiveReader(str(pyz_candidates[0]))
    return set(zlib_archive.toc.keys())


def _qt_platform_present(internal: Path) -> bool:
    hits = list(internal.rglob("qwindows.dll"))
    return bool(hits)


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
        import PyInstaller  # noqa: F401
    except ImportError:
        print(f"OK — EXE présent ({exe}), vérif PYZ ignorée (PyInstaller absent)")
        return 0

    pyz_hits = _pyz_modules(internal)
    if not pyz_hits:
        print("Aucun PYZ trouvé dans _internal — bundle invalide ?", file=sys.stderr)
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
