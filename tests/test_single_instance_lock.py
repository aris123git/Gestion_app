"""Verrou mono-instance : évite que deux lancements de l'app écrivent en
même temps sur une base SQLite toute neuve (cause du bug « table X already
exists » pendant create_all())."""
import os
import shutil
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("NEXAPOS_SKIP_ACTIVATION", "1")


class SingleInstanceLockTest(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.mkdtemp(prefix="gestion_lock_")
        self._env_patch = mock.patch.dict(os.environ, {"GESTION_DATA_DIR": self._dir})
        self._env_patch.start()

    def tearDown(self):
        import app.ui.app as app_module

        if app_module._instance_lock_file is not None:
            try:
                app_module._instance_lock_file.close()
            except Exception:
                pass
            app_module._instance_lock_file = None
        self._env_patch.stop()
        shutil.rmtree(self._dir, ignore_errors=True)

    def test_second_lock_fails_while_first_is_held(self):
        import app.ui.app as app_module

        self.assertTrue(app_module._acquire_single_instance_lock())
        # Un deuxième « lancement » (même processus ici, mais une nouvelle
        # ouverture du fichier) ne doit pas pouvoir prendre le verrou.
        held_handle = app_module._instance_lock_file
        self.assertFalse(app_module._acquire_single_instance_lock())
        # Le verrou du premier lancement n'a pas été perdu/écrasé.
        self.assertIs(app_module._instance_lock_file, held_handle)

    def test_lock_is_available_again_after_release(self):
        import app.ui.app as app_module

        self.assertTrue(app_module._acquire_single_instance_lock())
        app_module._instance_lock_file.close()
        app_module._instance_lock_file = None
        self.assertTrue(app_module._acquire_single_instance_lock())


if __name__ == "__main__":
    unittest.main()
