"""Page Trésorerie : solde caisse / banque, dépôt et retrait en un clic.

Vitrine simple (sans jargon comptable) au-dessus du moteur de comptabilité
en partie double déjà en place (``app/services/accounting_service.py`` /
``treasury_service.py``). Les mêmes écritures alimentent la page
Comptabilité (onglet « Trésorerie », écritures manuelles) : les deux
écrans restent donc toujours cohérents entre eux.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QHeaderView, QLabel,
                                QLineEdit, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from app.i18n import t
from app.services import audit_service, settings_service, treasury_service
from app.services import permissions as perms
from app.ui.state import AppState
from app.ui.widgets.helpers import confirm, make_card, page_title, warn
from app.ui.widgets.money_spin import MoneySpinBox
from app.utils.helpers import format_money


class _MoveDialog(QDialog):
    """Dialogue court : montant + note facultative."""

    def __init__(self, parent, title: str, available: float, currency: str) -> None:
        super().__init__(parent)
        self.setWindowTitle(t(title))
        form = QFormLayout(self)
        self.amount = MoneySpinBox()
        self.amount.setRange(0, 1_000_000_000_000)
        self.amount.setValue(0)
        self.note = QLineEdit()
        self.note.setPlaceholderText(t('Facultatif'))
        form.addRow(t('Disponible'), QLabel(format_money(available, currency)))
        form.addRow(t('Montant'), self.amount)
        form.addRow(t('Note'), self.note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(t('Valider'))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(t('Annuler'))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.amount.setFocus()

    def values(self) -> tuple[float, str]:
        return self.amount.value(), self.note.text().strip()


def _stat_card(label: str) -> tuple[QWidget, QLabel]:
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(16, 14, 16, 14)
    lay.setSpacing(4)
    title = QLabel(t(label))
    title.setStyleSheet('color: #64748b; font-size: 13px;')
    value = QLabel('—')
    value.setStyleSheet('font-size: 24px; font-weight: 700;')
    lay.addWidget(title)
    lay.addWidget(value)
    return make_card(box), value


class TreasuryPage(QWidget):
    """Écran « Trésorerie » : combien j'ai en caisse, combien j'ai en banque,
    et déplacer de l'argent entre les deux."""

    def __init__(self, state: AppState):
        super().__init__()
        self.state = state
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)

        top = QVBoxLayout()
        top.setSpacing(0)
        top.addWidget(page_title(t('Trésorerie')))
        sub = QLabel(t("Combien vous avez en caisse et en banque, et les mouvements entre les deux."))
        sub.setStyleSheet('color: #64748b;')
        top.addWidget(sub)
        layout.addLayout(top)

        cards = QHBoxLayout()
        cards.setSpacing(12)
        self.cash_card, self.cash_value = _stat_card('Caisse')
        self.bank_card, self.bank_value = _stat_card('Banque')
        self.mobile_card, self.mobile_value = _stat_card('Mobile money')
        cards.addWidget(self.cash_card, 1)
        cards.addWidget(self.bank_card, 1)
        cards.addWidget(self.mobile_card, 1)
        layout.addLayout(cards)

        actions = QHBoxLayout()
        actions.setSpacing(12)
        self.deposit_btn = QPushButton(t('➕ Déposer en banque'))
        self.deposit_btn.setObjectName('Primary')
        self.deposit_btn.clicked.connect(self._deposit)
        self.withdraw_btn = QPushButton(t('➖ Retirer de la banque'))
        self.withdraw_btn.clicked.connect(self._withdraw)
        actions.addWidget(self.deposit_btn)
        actions.addWidget(self.withdraw_btn)
        actions.addStretch(1)
        layout.addLayout(actions)

        can_move = self.state.can(perms.VIEW_PROFITS)
        self.deposit_btn.setEnabled(can_move)
        self.withdraw_btn.setEnabled(can_move)

        history_title = QLabel('<b>' + t('Derniers mouvements') + '</b>')
        history_title.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(history_title)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels([t('Date'), t('Type'), t('Note'), t('Montant')])
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table, 1)

        delete_row = QHBoxLayout()
        delete_row.addStretch(1)
        self.delete_btn = QPushButton(t('Supprimer la sélection'))
        self.delete_btn.setObjectName('DangerOutline')
        self.delete_btn.setEnabled(can_move)
        self.delete_btn.clicked.connect(self._delete_selected)
        delete_row.addWidget(self.delete_btn)
        layout.addLayout(delete_row)

        hint = QLabel(t("Le détail comptable complet (plan de comptes, journal, bilan…) reste disponible dans Comptabilité."))
        hint.setWordWrap(True)
        hint.setStyleSheet('color: #94a3b8; font-size: 12px;')
        layout.addWidget(hint)

        self.refresh()

    def refresh(self) -> None:
        currency = settings_service.get_currency()
        bal = treasury_service.balances()
        self.cash_value.setText(format_money(bal['cash'], currency))
        self.bank_value.setText(format_money(bal['bank'], currency))
        self.mobile_value.setText(format_money(bal['mobile'], currency))
        self._movements = treasury_service.recent_movements(50)
        self.table.setRowCount(len(self._movements))
        for row, (_entry_id, day, kind, note, amount) in enumerate(self._movements):
            self.table.setItem(row, 0, QTableWidgetItem(day))
            self.table.setItem(row, 1, QTableWidgetItem(t(kind)))
            self.table.setItem(row, 2, QTableWidgetItem(note))
            amount_item = QTableWidgetItem(format_money(amount, currency))
            amount_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(row, 3, amount_item)

    def _deposit(self) -> None:
        if not self.state.can(perms.VIEW_PROFITS):
            warn(self, t("Vous n'avez pas l'autorisation d'effectuer cette opération."))
            return
        currency = settings_service.get_currency()
        available = treasury_service.balances()['cash']
        dialog = _MoveDialog(self, 'Déposer en banque', available, currency)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        amount, note = dialog.values()
        try:
            treasury_service.deposit_to_bank(amount, note=note, user_id=self.state.user_id)
        except ValueError as exc:
            warn(self, str(exc))
            return
        audit_service.log_action(
            'Dépôt en banque', 'Treasury', f'montant={amount:g}' + (f' note={note}' if note else ''),
            self.state.user_id, getattr(self.state.current_user, 'username', ''),
        )
        self.refresh()

    def _withdraw(self) -> None:
        if not self.state.can(perms.VIEW_PROFITS):
            warn(self, t("Vous n'avez pas l'autorisation d'effectuer cette opération."))
            return
        currency = settings_service.get_currency()
        available = treasury_service.balances()['bank']
        dialog = _MoveDialog(self, 'Retirer de la banque', available, currency)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        amount, note = dialog.values()
        try:
            treasury_service.withdraw_from_bank(amount, note=note, user_id=self.state.user_id)
        except ValueError as exc:
            warn(self, str(exc))
            return
        audit_service.log_action(
            'Retrait de la banque', 'Treasury', f'montant={amount:g}' + (f' note={note}' if note else ''),
            self.state.user_id, getattr(self.state.current_user, 'username', ''),
        )
        self.refresh()

    def _delete_selected(self) -> None:
        rows = sorted({idx.row() for idx in self.table.selectedIndexes()})
        if not rows:
            return
        if not confirm(self, t('Supprimer ce(s) mouvement(s) ? Cette action est irréversible.')):
            return
        for row in rows:
            entry_id = self._movements[row][0]
            treasury_service.delete_movement(entry_id)
        audit_service.log_action(
            'Suppression mouvement trésorerie', 'Treasury', f'{len(rows)} ligne(s)',
            self.state.user_id, getattr(self.state.current_user, 'username', ''),
        )
        self.refresh()
