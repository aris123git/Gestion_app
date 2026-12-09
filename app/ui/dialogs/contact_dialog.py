"""Dialogue générique pour un contact (client ou fournisseur)."""
from __future__ import annotations
from app.i18n import t
from typing import Optional
from PySide6.QtCore import QDate
from PySide6.QtWidgets import QCheckBox, QDateEdit, QDialog, QDoubleSpinBox, QFormLayout, QFrame, QHBoxLayout, QLineEdit, QPlainTextEdit, QPushButton, QVBoxLayout
from app.ui.widgets.helpers import dialog_header_banner, warn
from app.ui.widgets.money_spin import MoneySpinBox

class ContactDialog(QDialog):
    """Formulaire nom/téléphone/adresse/email (+ dette pour les clients)."""

    def __init__(self, title: str, contact=None, with_debt: bool=False, parent=None, with_marketing: bool=False, with_fiscal: bool=False):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(440)
        self.with_debt = with_debt
        self.with_fiscal = with_fiscal
        self.fiscal = {}
        self.data: Optional[dict] = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(dialog_header_banner(title))
        layout = QVBoxLayout()
        layout.setContentsMargins(20, 16, 20, 20)
        outer.addLayout(layout, 1)
        card = QFrame()
        card.setObjectName('Card')
        form = QFormLayout(card)
        form.setContentsMargins(14, 14, 14, 14)
        form.setSpacing(10)
        self.name = QLineEdit()
        self.phone = QLineEdit()
        self.phone2 = QLineEdit()
        self.address = QLineEdit()
        self.email = QLineEdit()
        self.notes = QPlainTextEdit()
        self.notes.setFixedHeight(70)
        form.addRow(t('Nom'), self.name)
        form.addRow(t('Téléphone'), self.phone)
        form.addRow(t('Téléphone 2'), self.phone2)
        form.addRow(t('Adresse'), self.address)
        form.addRow(t('Email'), self.email)
        if with_fiscal:
            for key, label in (('ifu', 'IFU'), ('rccm', 'RCCM'), ('regime', 'Régime fiscal'), ('division', 'Division fiscale')):
                self.fiscal[key] = QLineEdit()
                form.addRow(t(label), self.fiscal[key])
        if with_debt:
            self.debt = MoneySpinBox()
            self.debt.setRange(0, 1000000000)
            self.debt.setDecimals(3)
            label = "Solde d'ouverture" if contact is None else 'Solde dû (lecture seule)'
            form.addRow(label, self.debt)
            if contact is not None:
                self.debt.setReadOnly(True)
                self.debt.setEnabled(False)
            else:
                self.debt_due_enabled = QCheckBox('Définir une échéance')
                self.debt_due_date = QDateEdit(QDate.currentDate())
                self.debt_due_date.setCalendarPopup(True)
                self.debt_due_date.setEnabled(False)
                self.debt_due_enabled.toggled.connect(self.debt_due_date.setEnabled)
                due_row = QHBoxLayout()
                due_row.addWidget(self.debt_due_enabled)
                due_row.addWidget(self.debt_due_date)
                form.addRow(t('Échéance'), due_row)
        form.addRow(t('Notes'), self.notes)
        self.no_marketing = None
        if with_marketing:
            self.no_marketing = QCheckBox(t('Ne souhaite plus recevoir de messages (WhatsApp / e-mail)'))
            self.no_marketing.setChecked(bool(getattr(contact, 'no_marketing', False)))
            form.addRow('', self.no_marketing)
        layout.addWidget(card)
        buttons = QHBoxLayout()
        cancel = QPushButton(t('Annuler'))
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        save = QPushButton(t('Enregistrer'))
        save.setObjectName('Primary')
        save.setAutoDefault(True)
        save.setDefault(True)
        save.clicked.connect(self._save)
        buttons.addWidget(cancel)
        buttons.addStretch()
        # Entrée valide directement le formulaire (ex. juste après avoir tapé
        # le nom, pendant « Mettre tout en dette »), sans avoir à cliquer sur
        # « Enregistrer ». Les champs multi-lignes (notes) et le montant
        # (debt) ne sont pas concernés : Entrée y garde son rôle habituel.
        for field in (self.name, self.phone, self.phone2, self.address, self.email):
            field.returnPressed.connect(save.click)
        for field in self.fiscal.values():
            field.returnPressed.connect(save.click)
        buttons.addWidget(save)
        layout.addLayout(buttons)
        if contact:
            self._fill(contact)

    def _fill(self, contact) -> None:
        self.name.setText(contact.name)
        self.phone.setText(contact.phone)
        self.phone2.setText(getattr(contact, 'phone2', '') or '')
        self.address.setText(contact.address)
        self.email.setText(contact.email)
        self.notes.setPlainText(contact.notes)
        for key, w in self.fiscal.items():
            w.setText(getattr(contact, key, '') or '')
        if self.with_debt:
            self.debt.setValue(float(contact.debt))

    def _save(self) -> None:
        name = self.name.text().strip()
        phone = self.phone.text().strip()
        if not name and (not phone):
            warn(self, t('Le nom ou le téléphone est obligatoire.'))
            return
        if not name:
            name = f'Client {phone}'
        self.data = {'name': name, 'phone': phone, 'phone2': self.phone2.text().strip(), 'address': self.address.text().strip(), 'email': self.email.text().strip(), 'notes': self.notes.toPlainText().strip()}
        for key, w in self.fiscal.items():
            self.data[key] = w.text().strip()
        if self.no_marketing is not None:
            self.data['no_marketing'] = self.no_marketing.isChecked()
        if self.with_debt and self.debt.isEnabled():
            self.data['debt'] = self.debt.value()
            if self.debt.value() > 0 and hasattr(self, 'debt_due_enabled') and self.debt_due_enabled.isChecked():
                qdate = self.debt_due_date.date()
                self.data['debt_due_date'] = qdate.toPython()
        self.accept()
