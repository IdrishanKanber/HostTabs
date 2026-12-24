from __future__ import annotations

from dataclasses import replace

from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFontComboBox,
    QFormLayout,
    QSpinBox,
    QWidget,
)

from hosttabs.domain.models import Settings


def _spin(name: str, low: int, high: int, value: int) -> QSpinBox:
    box = QSpinBox()
    box.setObjectName(name)
    box.setRange(low, high)
    box.setValue(max(low, min(high, value)))
    return box


class SettingsDialog(QDialog):
    def __init__(
        self,
        settings: Settings,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setMinimumWidth(420)
        self._settings = settings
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
