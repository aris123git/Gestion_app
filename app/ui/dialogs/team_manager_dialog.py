"""Petite fenêtre pour créer/renommer/activer les équipes (utilisées pour
associer un inventaire à l'équipe qui l'a réalisé)."""

from __future__ import annotations

from typing import Optional

from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from app.controllers.team_controller import TeamController
from app.i18n import t
from app.services import permissions as perms
from app.ui.widgets.helpers import warn


class TeamManagerDialog(QDialog):
    def __init__(self, state, parent=None):
        super().__init__(parent)
        self.state = state
        self.setWindowTitle(t("Gérer les équipes"))
        self.resize(480, 360)
        self._team_ids: list[int] = []
        layout = QVBoxLayout(self)
        hint = QLabel(t("Créez les équipes une fois ; elles seront ensuite proposées dans une liste à chaque inventaire."))
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #64748b; font-size: 12px;")
        layout.addWidget(hint)
        add = QPushButton("+ " + t("common.add"))
        add.setObjectName("Primary")
        add.clicked.connect(self._add)
        layout.addWidget(add)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels([t("Équipe"), t("Membres"), t("Statut")])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        layout.addWidget(self.table)
        actions = QHBoxLayout()
        rename = QPushButton(t("Renommer / modifier les membres"))
        rename.clicked.connect(self._rename)
        self.toggle_btn = QPushButton(t("Activer / désactiver"))
        self.toggle_btn.clicked.connect(self._toggle_active)
        actions.addWidget(rename)
        actions.addWidget(self.toggle_btn)
        layout.addLayout(actions)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        buttons.button(QDialogButtonBox.StandardButton.Close).clicked.connect(self.accept)
        layout.addWidget(buttons)
        self.refresh()

    def _can_manage(self) -> bool:
        if self.state.can(perms.MANAGE_STOCK):
            return True
        warn(self, t("Vous n'avez pas l'autorisation de gérer les équipes."))
        return False

    def _selected_team_id(self) -> Optional[int]:
        row = self.table.currentRow()
        if row < 0 or row >= len(self._team_ids):
            return None
        return self._team_ids[row]

    def refresh(self) -> None:
        teams = TeamController.list_teams(include_inactive=True)
        self._team_ids = [tm.id for tm in teams]
        self.table.setRowCount(len(teams))
        for row, tm in enumerate(teams):
            self.table.setItem(row, 0, QTableWidgetItem(tm.name))
            self.table.setItem(row, 1, QTableWidgetItem(tm.members or "—"))
            status = QTableWidgetItem(t("Active") if tm.is_active else t("Inactive"))
            self.table.setItem(row, 2, status)

    def _add(self) -> None:
        if not self._can_manage():
            return
        name, ok = QInputDialog.getText(self, t("Nouvelle équipe"), t("Nom de l'équipe :"))
        name = (name or "").strip()
        if not ok or not name:
            return
        members, _ok2 = QInputDialog.getText(
            self, t("Membres (facultatif)"), t("Quelques noms, séparés par des virgules :")
        )
        try:
            TeamController.create(name, members or "")
        except ValueError as exc:
            warn(self, str(exc))
            return
        self.refresh()

    def _rename(self) -> None:
        team_id = self._selected_team_id()
        if not team_id:
            warn(self, t("Sélectionnez une équipe."))
            return
        if not self._can_manage():
            return
        row = self.table.currentRow()
        current_name = self.table.item(row, 0).text()
        current_members = self.table.item(row, 1).text()
        current_members = "" if current_members == "—" else current_members
        name, ok = QInputDialog.getText(self, t("Renommer l'équipe"), t("Nom :"), text=current_name)
        name = (name or "").strip()
        if not ok or not name:
            return
        members, _ok2 = QInputDialog.getText(
            self, t("Membres (facultatif)"), t("Quelques noms, séparés par des virgules :"), text=current_members
        )
        try:
            TeamController.rename(team_id, name, members)
        except ValueError as exc:
            warn(self, str(exc))
            return
        self.refresh()

    def _toggle_active(self) -> None:
        team_id = self._selected_team_id()
        if not team_id:
            warn(self, t("Sélectionnez une équipe."))
            return
        if not self._can_manage():
            return
        row = self.table.currentRow()
        is_active = self.table.item(row, 2).text() == t("Active")
        try:
            TeamController.set_active(team_id, not is_active)
        except ValueError as exc:
            warn(self, str(exc))
            return
        self.refresh()
