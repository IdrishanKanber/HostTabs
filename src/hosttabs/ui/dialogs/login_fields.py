from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QDoubleSpinBox,
    QFormLayout,
    QLineEdit,
    QPushButton,
    QWidget,
)

from hosttabs.domain.models import LoginProfile


class LoginFieldsWidget(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        form = QFormLayout(self)
        form.setContentsMargins(0, 0, 0, 0)
        self._auto = QCheckBox("Otomatik giriş")
        self._auto.setObjectName("auto_login")
        self.use_enable = QCheckBox("Enable moduna geç")
        self.use_enable.setObjectName("use_enable")
        self._auto.toggled.connect(self.use_enable.setEnabled)
        form.addRow(self._auto)
        form.addRow(self.use_enable)
        defaults = LoginProfile()
        self._edits: dict[str, QLineEdit] = {}
        for name, label in (
            ("username_prompt", "Kullanıcı adı istemi"),
            ("password_prompt", "Şifre istemi"),
            ("user_mode_prompt", "Kullanıcı modu istemi"),
            ("enable_command", "Enable komutu"),
        ):
            edit = QLineEdit()
            edit.setObjectName(name)
            edit.setPlaceholderText(getattr(defaults, name))
            form.addRow(label, edit)
            self._edits[name] = edit
        self._timeout = QDoubleSpinBox()
        self._timeout.setObjectName("timeout_seconds")
        self._timeout.setDecimals(1)
        self._timeout.setRange(0.1, 3600)
        self._timeout.setSingleStep(0.1)
        form.addRow("Zaman aşımı (saniye)", self._timeout)
        reset = QPushButton("Varsayılanlara dön")
        reset.setObjectName("reset")
        reset.clicked.connect(lambda: self.set_value(defaults))
        form.addRow(reset)
        self.set_value(defaults)

    def set_value(self, p: LoginProfile) -> None:
        self._auto.setChecked(p.auto_login)
        self.use_enable.setChecked(p.use_enable)
        for name, edit in self._edits.items():
            edit.setText(getattr(p, name))
        self._timeout.setValue(p.timeout_seconds)

    def _text(self, name: str) -> str:
        edit = self._edits[name]
        return edit.text() if edit.text().strip() else edit.placeholderText()

    def value(self) -> LoginProfile:
        return LoginProfile(
            auto_login=self._auto.isChecked(),
            use_enable=self.use_enable.isChecked(),
            username_prompt=self._text("username_prompt"),
            password_prompt=self._text("password_prompt"),
            user_mode_prompt=self._text("user_mode_prompt"),
            enable_command=self._text("enable_command"),
            timeout_seconds=self._timeout.value(),
        )
