"""Page Trésorerie : soldes caisse / banque(s) / mobile money, mouvements
entre comptes, réajustement de solde et journal d'audit.

Vitrine (sans jargon comptable) au-dessus du moteur de comptabilité en
partie double déjà en place (``app/services/accounting_service.py`` /
``treasury_service.py``). Les mêmes écritures alimentent la page
Comptabilité (onglet « Trésorerie », écritures manuelles) : les deux
écrans restent donc toujours cohérents entre eux.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QHeaderView, QLabel,
                                QLineEdit, QPushButton, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from app.i18n import t
from app.services import audit_service, settings_service, treasury_service
from app.services import permissions as perms
from app.ui.state import AppState
from app.ui.widgets.helpers import confirm, make_card, page_title, warn
from app.ui.widgets.money_spin import MoneySpinBox
from app.utils.helpers import format_money

_SCOPE_CASH = "cash"
_SCOPE_BANK = "bank"
_SCOPE_GLOBAL = "global"


def _bank_display(bank: dict) -> str:
    name = bank["name"] or t("Banque")
    extra = bank.get("bank_name") or ""
    if extra and extra not in name:
        return f"{name} ({extra})"
    return name


def _ledger_table() -> QTableWidget:
    table = QTableWidget(0, 4)
    table.setHorizontalHeaderLabels([t('Date'), t('Libellé'), t('Montant'), t('Solde')])
    table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    table.verticalHeader().setVisible(False)
    table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
    return table


def _fill_ledger(table: QTableWidget, rows: list[dict], currency: str) -> None:
    table.setRowCount(len(rows))
    for row, r in enumerate(rows):
        table.setItem(row, 0, QTableWidgetItem(r['date_str']))
        table.setItem(row, 1, QTableWidgetItem(r['label']))
        amount_item = QTableWidgetItem(('+' if r['amount'] >= 0 else '') + format_money(r['amount'], currency))
        amount_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        amount_item.setForeground(QColor('#15803d' if r['amount'] >= 0 else '#b91c1c'))
        table.setItem(row, 2, amount_item)
        balance_item = QTableWidgetItem(format_money(r['balance'], currency))
        balance_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        table.setItem(row, 3, balance_item)


class _MoveDialog(QDialog):
    """Déplacer de l'argent entre deux comptes de trésorerie quelconques."""

    def __init__(self, parent, title: str, accounts: list[tuple[str, str, float]],
                 default_from: str, default_to: str, currency: str) -> None:
        super().__init__(parent)
        self.setWindowTitle(t(title))
        self._accounts = accounts
        self._currency = currency
        form = QFormLayout(self)
        self.from_combo = QComboBox()
        self.to_combo = QComboBox()
        for code, label, _bal in accounts:
            self.from_combo.addItem(label, code)
            self.to_combo.addItem(label, code)
        self._select(self.from_combo, default_from)
        self._select(self.to_combo, default_to)
        self.available_label = QLabel()
        self.amount = MoneySpinBox()
        self.amount.setRange(0, 1_000_000_000_000)
        self.amount.setValue(0)
        self.note = QLineEdit()
        self.note.setPlaceholderText(t('Facultatif'))
        form.addRow(t('De'), self.from_combo)
        form.addRow(t('Vers'), self.to_combo)
        form.addRow(t('Disponible'), self.available_label)
        form.addRow(t('Montant'), self.amount)
        form.addRow(t('Note'), self.note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(t('Valider'))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(t('Annuler'))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.from_combo.currentIndexChanged.connect(self._update_available)
        self._update_available()
        self.amount.setFocus()

    def _select(self, combo: QComboBox, code: str) -> None:
        idx = combo.findData(code)
        if idx >= 0:
            combo.setCurrentIndex(idx)

    def _update_available(self) -> None:
        code = self.from_combo.currentData()
        balance = next((b for c, _l, b in self._accounts if c == code), 0.0)
        self.available_label.setText(format_money(balance, self._currency))

    def values(self) -> tuple[str, str, float, str]:
        return self.from_combo.currentData(), self.to_combo.currentData(), self.amount.value(), self.note.text().strip()


class _AdjustDialog(QDialog):
    """Réajuster le solde d'un compte au montant réellement compté."""

    def __init__(self, parent, accounts: list[tuple[str, str, float]], currency: str) -> None:
        super().__init__(parent)
        self.setWindowTitle(t('Réajuster un solde'))
        self._accounts = accounts
        self._currency = currency
        form = QFormLayout(self)
        self.account_combo = QComboBox()
        for code, label, _bal in accounts:
            self.account_combo.addItem(label, code)
        self.current_label = QLabel()
        self.new_balance = MoneySpinBox()
        self.new_balance.setRange(0, 1_000_000_000_000)
        self.note = QLineEdit()
        self.note.setPlaceholderText(t('Ex. : comptage physique du ') + '…')
        form.addRow(t('Compte'), self.account_combo)
        form.addRow(t('Solde actuel'), self.current_label)
        form.addRow(t('Nouveau solde (réel)'), self.new_balance)
        form.addRow(t('Note'), self.note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(t('Valider'))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(t('Annuler'))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.account_combo.currentIndexChanged.connect(self._update_current)
        self._update_current()

    def _update_current(self) -> None:
        code = self.account_combo.currentData()
        balance = next((b for c, _l, b in self._accounts if c == code), 0.0)
        self.current_label.setText(format_money(balance, self._currency))
        self.new_balance.setValue(max(0.0, balance))

    def values(self) -> tuple[str, float, str]:
        return self.account_combo.currentData(), self.new_balance.value(), self.note.text().strip()


class _BankAccountDialog(QDialog):
    """Créer un nouveau compte bancaire."""

    def __init__(self, parent) -> None:
        super().__init__(parent)
        self.setWindowTitle(t('Nouveau compte bancaire'))
        form = QFormLayout(self)
        self.name = QLineEdit()
        self.name.setPlaceholderText(t('Ex. : Compte courant'))
        self.bank_name = QLineEdit()
        self.bank_name.setPlaceholderText(t('Ex. : UBA, Ecobank…') + ' (' + t('facultatif') + ')')
        self.account_number = QLineEdit()
        self.account_number.setPlaceholderText(t('Facultatif'))
        self.opening_balance = MoneySpinBox()
        self.opening_balance.setRange(0, 1_000_000_000_000)
        form.addRow(t('Nom du compte'), self.name)
        form.addRow(t('Banque'), self.bank_name)
        form.addRow(t('Numéro de compte'), self.account_number)
        form.addRow(t('Solde actuel'), self.opening_balance)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(t('Créer'))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(t('Annuler'))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.name.setFocus()

    def values(self) -> tuple[str, str, str, float]:
        return self.name.text().strip(), self.bank_name.text().strip(), self.account_number.text().strip(), self.opening_balance.value()


def _stat_card(label: str) -> tuple[QWidget, QLabel, QLabel]:
    box = QWidget()
    lay = QVBoxLayout(box)
    lay.setContentsMargins(16, 14, 16, 14)
    lay.setSpacing(4)
    title = QLabel(t(label))
    title.setStyleSheet('color: #64748b; font-size: 13px;')
    value = QLabel('—')
    value.setStyleSheet('font-size: 24px; font-weight: 700;')
    sub = QLabel('')
    sub.setStyleSheet('color: #94a3b8; font-size: 12px;')
    lay.addWidget(title)
    lay.addWidget(value)
    lay.addWidget(sub)
    return make_card(box), value, sub


class TreasuryPage(QWidget):
    """Écran « Trésorerie » : combien j'ai en caisse, en banque(s) et en
    mobile money, les mouvements entre comptes, et un journal d'audit."""

    def __init__(self, state: AppState):
        super().__init__()
        self.state = state
        self._movements: list[tuple] = []
        self._bank_rows: list[dict] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(12)

        top = QVBoxLayout()
        top.setSpacing(0)
        top.addWidget(page_title(t('Trésorerie')))
        sub = QLabel(t("Combien vous avez en caisse, en banque et en mobile money, et tous les mouvements entre comptes."))
        sub.setStyleSheet('color: #64748b;')
        top.addWidget(sub)
        layout.addLayout(top)

        cards = QHBoxLayout()
        cards.setSpacing(12)
        self.cash_card, self.cash_value, _cash_sub = _stat_card('Caisse')
        self.mobile_card, self.mobile_value, _mobile_sub = _stat_card('Mobile money')
        self.bank_card, self.bank_value, self.bank_sub = _stat_card('Banque (total)')
        cards.addWidget(self.cash_card, 1)
        cards.addWidget(self.mobile_card, 1)
        cards.addWidget(self.bank_card, 1)
        layout.addLayout(cards)

        can_move = self.state.can(perms.VIEW_PROFITS)
        can_adjust = bool(getattr(self.state, 'is_admin', False))

        actions = QHBoxLayout()
        actions.setSpacing(12)
        self.deposit_btn = QPushButton(t('➕ Déposer en banque'))
        self.deposit_btn.setObjectName('Primary')
        self.deposit_btn.clicked.connect(self._deposit)
        self.withdraw_btn = QPushButton(t('➖ Retirer de la banque'))
        self.withdraw_btn.clicked.connect(self._withdraw)
        self.transfer_btn = QPushButton(t('🔁 Autre mouvement'))
        self.transfer_btn.clicked.connect(self._transfer)
        self.adjust_btn = QPushButton(t('⚖️ Réajuster un solde'))
        self.adjust_btn.clicked.connect(self._adjust)
        for btn in (self.deposit_btn, self.withdraw_btn, self.transfer_btn):
            btn.setEnabled(can_move)
        self.adjust_btn.setEnabled(can_adjust)
        actions.addWidget(self.deposit_btn)
        actions.addWidget(self.withdraw_btn)
        actions.addWidget(self.transfer_btn)
        actions.addWidget(self.adjust_btn)
        actions.addStretch(1)
        layout.addLayout(actions)

        self.tabs = QTabWidget()
        self.cash_ledger = _ledger_table()
        self.tabs.addTab(self.cash_ledger, t('Caisse'))

        bank_tab = QWidget()
        bank_layout = QVBoxLayout(bank_tab)
        bank_layout.setContentsMargins(0, 8, 0, 0)
        bank_row = QHBoxLayout()
        bank_row.addWidget(QLabel(t('Afficher')))
        self.bank_filter = QComboBox()
        self.bank_filter.currentIndexChanged.connect(self._refresh_bank_ledger)
        bank_row.addWidget(self.bank_filter, 1)
        self.new_account_btn = QPushButton(t('+ Nouveau compte bancaire'))
        self.new_account_btn.setEnabled(can_move)
        self.new_account_btn.clicked.connect(self._new_bank_account)
        bank_row.addWidget(self.new_account_btn)
        bank_layout.addLayout(bank_row)
        self.bank_accounts_table = QTableWidget(0, 3)
        self.bank_accounts_table.setHorizontalHeaderLabels([t('Compte'), t('Numéro'), t('Solde')])
        self.bank_accounts_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.bank_accounts_table.verticalHeader().setVisible(False)
        self.bank_accounts_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.bank_accounts_table.setMaximumHeight(140)
        bank_layout.addWidget(self.bank_accounts_table)
        self.bank_ledger = _ledger_table()
        bank_layout.addWidget(self.bank_ledger, 1)
        self.tabs.addTab(bank_tab, t('Banque'))

        self.global_ledger = _ledger_table()
        self.tabs.addTab(self.global_ledger, t('Tous les mouvements'))
        layout.addWidget(self.tabs, 2)

        history_title = QLabel('<b>' + t('Derniers mouvements manuels') + '</b>')
        history_title.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(history_title)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels([t('Date'), t('Type'), t('Libellé'), t('Montant')])
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.setMaximumHeight(160)
        layout.addWidget(self.table)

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

    # --- Données -------------------------------------------------------
    def _accounts_for_dialogs(self) -> list[tuple[str, str, float]]:
        s = treasury_service.summary()
        accounts = [
            (treasury_service.ACCOUNT_CASH, t('Caisse'), s['cash']),
            (treasury_service.ACCOUNT_MOBILE, t('Mobile money'), s['mobile']),
        ]
        for b in s['banks']:
            accounts.append((b['code'], _bank_display(b), b['balance']))
        return accounts

    def refresh(self) -> None:
        currency = settings_service.get_currency()
        s = treasury_service.summary()
        self.cash_value.setText(format_money(s['cash'], currency))
        self.mobile_value.setText(format_money(s['mobile'], currency))
        self.bank_value.setText(format_money(s['bank_total'], currency))
        n = len(s['banks'])
        self.bank_sub.setText(f"{n} " + (t('compte') if n <= 1 else t('comptes')))
        self._bank_rows = s['banks']

        self.bank_accounts_table.setRowCount(len(s['banks']))
        for row, b in enumerate(s['banks']):
            self.bank_accounts_table.setItem(row, 0, QTableWidgetItem(_bank_display(b)))
            self.bank_accounts_table.setItem(row, 1, QTableWidgetItem(b.get('account_number') or ''))
            amount_item = QTableWidgetItem(format_money(b['balance'], currency))
            amount_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.bank_accounts_table.setItem(row, 2, amount_item)

        current_filter = self.bank_filter.currentData()
        self.bank_filter.blockSignals(True)
        self.bank_filter.clear()
        self.bank_filter.addItem(t('Toutes les banques'), _SCOPE_BANK)
        for b in s['banks']:
            self.bank_filter.addItem(_bank_display(b), b['code'])
        idx = self.bank_filter.findData(current_filter)
        self.bank_filter.setCurrentIndex(idx if idx >= 0 else 0)
        self.bank_filter.blockSignals(False)

        _fill_ledger(self.cash_ledger, treasury_service.ledger(scope=_SCOPE_CASH), currency)
        _fill_ledger(self.global_ledger, treasury_service.ledger(scope=_SCOPE_GLOBAL), currency)
        self._refresh_bank_ledger()

        self._movements = treasury_service.recent_movements(50)
        self.table.setRowCount(len(self._movements))
        for row, (_entry_id, day, kind, label, amount) in enumerate(self._movements):
            self.table.setItem(row, 0, QTableWidgetItem(day))
            self.table.setItem(row, 1, QTableWidgetItem(t(kind)))
            self.table.setItem(row, 2, QTableWidgetItem(label))
            amount_item = QTableWidgetItem(format_money(amount, currency))
            amount_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(row, 3, amount_item)

    def _refresh_bank_ledger(self) -> None:
        currency = settings_service.get_currency()
        scope = self.bank_filter.currentData() or _SCOPE_BANK
        _fill_ledger(self.bank_ledger, treasury_service.ledger(scope=scope), currency)

    # --- Actions ---------------------------------------------------------
    def _deposit(self) -> None:
        if not self.state.can(perms.VIEW_PROFITS):
            warn(self, t("Vous n'avez pas l'autorisation d'effectuer cette opération."))
            return
        currency = settings_service.get_currency()
        accounts = self._accounts_for_dialogs()
        dialog = _MoveDialog(self, 'Déposer en banque', accounts, treasury_service.ACCOUNT_CASH,
                              treasury_service.default_bank_code(), currency)
        self._run_move(dialog, 'Dépôt en banque')

    def _withdraw(self) -> None:
        if not self.state.can(perms.VIEW_PROFITS):
            warn(self, t("Vous n'avez pas l'autorisation d'effectuer cette opération."))
            return
        currency = settings_service.get_currency()
        accounts = self._accounts_for_dialogs()
        dialog = _MoveDialog(self, 'Retirer de la banque', accounts, treasury_service.default_bank_code(),
                              treasury_service.ACCOUNT_CASH, currency)
        self._run_move(dialog, 'Retrait de la banque')

    def _transfer(self) -> None:
        if not self.state.can(perms.VIEW_PROFITS):
            warn(self, t("Vous n'avez pas l'autorisation d'effectuer cette opération."))
            return
        currency = settings_service.get_currency()
        accounts = self._accounts_for_dialogs()
        dialog = _MoveDialog(self, 'Mouvement de trésorerie', accounts, treasury_service.ACCOUNT_CASH,
                              treasury_service.default_bank_code(), currency)
        self._run_move(dialog, 'Mouvement de trésorerie')

    def _run_move(self, dialog: _MoveDialog, audit_action: str) -> None:
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        from_code, to_code, amount, note = dialog.values()
        try:
            treasury_service.move(from_code, to_code, amount, note=note, user_id=self.state.user_id)
        except ValueError as exc:
            warn(self, str(exc))
            return
        audit_service.log_action(
            audit_action, 'Treasury', f'{from_code} -> {to_code} montant={amount:g}' + (f' note={note}' if note else ''),
            self.state.user_id, getattr(self.state.current_user, 'username', ''),
        )
        self.refresh()

    def _adjust(self) -> None:
        if not getattr(self.state, 'is_admin', False):
            warn(self, t("Seul un administrateur peut réajuster un solde."))
            return
        currency = settings_service.get_currency()
        accounts = self._accounts_for_dialogs()
        dialog = _AdjustDialog(self, accounts, currency)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        code, new_balance, note = dialog.values()
        try:
            treasury_service.adjust_balance(code, new_balance, user_id=self.state.user_id, note=note)
        except ValueError as exc:
            warn(self, str(exc))
            return
        self.refresh()

    def _new_bank_account(self) -> None:
        if not self.state.can(perms.VIEW_PROFITS):
            warn(self, t("Vous n'avez pas l'autorisation d'effectuer cette opération."))
            return
        dialog = _BankAccountDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        name, bank_name, account_number, opening_balance = dialog.values()
        try:
            treasury_service.create_bank_account(
                name, bank_name=bank_name, account_number=account_number,
                opening_balance=opening_balance, user_id=self.state.user_id,
            )
        except ValueError as exc:
            warn(self, str(exc))
            return
        audit_service.log_action(
            'Nouveau compte bancaire', 'Treasury', name, self.state.user_id,
            getattr(self.state.current_user, 'username', ''),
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
