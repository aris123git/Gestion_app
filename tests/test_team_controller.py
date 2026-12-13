"""TeamController : équipes créées une fois, choisies ensuite dans une liste
(utilisées pour associer un inventaire à l'équipe qui l'a réalisé).

La base de test est partagée par l'ensemble de la suite ``unittest discover``
au sein d'un même run : noms uniques par test, pas d'assertion sur un total
global.
"""

import os
import tempfile
import unittest
import uuid

os.environ["NEXAPOS_SKIP_ACTIVATION"] = "1"
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["GESTION_DATA_DIR"] = tempfile.mkdtemp()


class TeamControllerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from app.database.connection import init_database
        from app.database.seed import seed_all

        init_database()
        seed_all()

    def _unique(self, base: str) -> str:
        return f"{base} {uuid.uuid4().hex[:8]}"

    def test_create_list_and_rename(self):
        from app.controllers.team_controller import TeamController

        name = self._unique("Équipe matin")
        team = TeamController.create(name, "Awa, Issa")
        self.assertTrue(team.id)
        self.assertEqual(team.members, "Awa, Issa")

        teams = TeamController.list_teams()
        self.assertIn(name, [tm.name for tm in teams])

        new_name = self._unique("Équipe après-midi")
        TeamController.rename(team.id, new_name, "Rachel")
        teams = TeamController.list_teams()
        names = [tm.name for tm in teams]
        self.assertNotIn(name, names)
        self.assertIn(new_name, names)
        renamed = next(tm for tm in teams if tm.name == new_name)
        self.assertEqual(renamed.members, "Rachel")

    def test_duplicate_name_rejected(self):
        from app.controllers.team_controller import TeamController

        name = self._unique("Équipe unique")
        TeamController.create(name)
        with self.assertRaises(ValueError):
            TeamController.create(name)

    def test_empty_name_rejected(self):
        from app.controllers.team_controller import TeamController

        with self.assertRaises(ValueError):
            TeamController.create("   ")

    def test_set_active_hides_from_default_listing(self):
        from app.controllers.team_controller import TeamController

        name = self._unique("Équipe soir")
        team = TeamController.create(name)
        TeamController.set_active(team.id, False)
        self.assertNotIn(name, [tm.name for tm in TeamController.list_teams()])
        self.assertIn(name, [tm.name for tm in TeamController.list_teams(include_inactive=True)])
        TeamController.set_active(team.id, True)
        self.assertIn(name, [tm.name for tm in TeamController.list_teams()])


if __name__ == "__main__":
    unittest.main()
