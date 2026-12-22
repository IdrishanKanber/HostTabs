from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFontComboBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QWidget,
)

from termdeck.domain.errors import TermDeckError, WrongMasterPassword
from termdeck.domain.models import Settings


def _spin(name: str, low: int, high: int, value: int) -> QSpinBox:
    box = QSpinBox()
    box.setObjectName(name)
    box.setRange(low, high)
    box.setValue(max(low, min(high, value)))
    return box


def _password(name: str) -> QLineEdit:
    field = QLineEdit()
    field.setObjectName(name)
    field.setEchoMode(QLineEdit.EchoMode.Password)
    return field


class SettingsDialog(QDialog):
    def __init__(
        self,
        settings: Settings,
        change_master: Callable[[str, str], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._settings = settings
        self._change_master = change_master
        self.setWindowTitle("Ayarlar")
        form = QFormLayout(self)
        self._default = QCheckBox("Sistem yazı tipini kullan")
        self._default.setObjectName("default_font")
        self._family = QFontComboBox()
        self._family.setObjectName("font_family")
        self._family.setFontFilters(QFontComboBox.FontFilter.MonospacedFonts)
        if settings.font_family:
            self._family.setCurrentFont(QFont(settings.font_family))
            # Qt silently picks another font if this one is not in the list.
            self._family.setEditText(settings.font_family)
        self._default.toggled.connect(self._family.setDisabled)
        self._default.setChecked(not settings.font_family)
        form.addRow(self._default)
        form.addRow("Yazı tipi", self._family)
        self._size = _spin("font_size", 6, 72, settings.font_size)
        self._lock = _spin("auto_lock", 0, 1440, settings.auto_lock_minutes)
        self._lock.setSpecialValueText("Kapalı")
        self._history = _spin("scrollback", 0, 20000, settings.scrollback_lines)
        form.addRow("Yazı boyutu (punto)", self._size)
        form.addRow("Otomatik kilitleme (dakika)", self._lock)
        form.addRow("Geçmiş satır sayısı", self._history)
        self._backspace = QCheckBox("Backspace tuşuyla Ctrl+H gönder")
        self._backspace.setObjectName("backspace_ctrl_h")
        self._backspace.setChecked(settings.backspace_sends_ctrl_h)
        form.addRow(self._backspace)

        group = QGroupBox("Ana parolayı değiştir")
        master = QFormLayout(group)
        self._old = _password("old_master")
        self._new = _password("new_master")
        self._repeat = _password("repeat_master")
        self._fields = (self._old, self._new, self._repeat)
        master.addRow("Mevcut ana parola", self._old)
        master.addRow("Yeni ana parola", self._new)
        master.addRow("Yeni ana parola tekrarı", self._repeat)
        change = QPushButton("Değiştir")
        change.setObjectName("change_master")
        change.setAutoDefault(False)
        change.clicked.connect(self._apply_master)
        master.addRow(change)
        self._status = QLabel()
        self._status.setObjectName("master_status")
        self._status.setTextFormat(Qt.TextFormat.PlainText)
        self._status.setWordWrap(True)
        master.addRow(self._status)
        form.addRow(group)

        buttons = QDialogButtonBox()
        role = QDialogButtonBox.ButtonRole
        ok = buttons.addButton("Kaydet", role.AcceptRole)
        ok.setObjectName("ok")
        buttons.addButton("Vazgeç", role.RejectRole).setObjectName("cancel")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        ok.setDefault(True)

    def result_settings(self) -> Settings:
        return replace(
            self._settings,
            font_family="" if self._default.isChecked() else self._family.currentFont().family(),
            font_size=self._size.value(),
            auto_lock_minutes=self._lock.value(),
            scrollback_lines=self._history.value(),
            backspace_sends_ctrl_h=self._backspace.isChecked(),
        )

    def _clear_fields(self) -> None:
        for field in self._fields:
            field.clear()

    def _apply_master(self) -> None:
        if self._new.text() != self._repeat.text():
            self._status.setText("Parolalar eşleşmiyor")
            return
        try:
            self._change_master(self._old.text(), self._new.text())
        except TermDeckError as error:
            self._status.setText(str(error))
            if isinstance(error, WrongMasterPassword):
                self._old.clear()
                self._old.setFocus()
            return
        self._clear_fields()
        self._status.setText("Ana parola değiştirildi")

    def accept(self) -> None:
        if any(field.text() for field in self._fields):
            self._status.setText(
                "Ana parola henüz değiştirilmedi. Değiştirin veya alanları boşaltın."
            )
            return
        super().accept()

    def done(self, result: int) -> None:
        self._clear_fields()
        super().done(result)
