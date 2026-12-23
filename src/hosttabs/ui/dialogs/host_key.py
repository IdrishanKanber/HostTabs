from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMessageBox, QWidget

from hosttabs.domain.errors import HostKeyChanged
from hosttabs.domain.models import HostKey


def _confirm(
    parent: QWidget | None,
    title: str,
    text: str,
    icon: QMessageBox.Icon,
    confirm: str,
    cancel: str,
) -> bool:
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setIcon(icon)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setText(text)
    yes = box.addButton(confirm, QMessageBox.ButtonRole.AcceptRole)
    no = box.addButton(cancel, QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(no)
    box.setEscapeButton(no)
    try:
        box.exec()
        return box.clickedButton() is yes
    finally:
        box.deleteLater()


def ask_unknown_host_key(parent: QWidget | None, host: str, port: int, key: HostKey) -> bool:
    return _confirm(
        parent,
        "Bilinmeyen sunucu anahtarı",
        f"Sunucu: {host}:{port}\nAnahtar türü: {key.key_type}\n"
        f"Parmak izi: {key.fingerprint}\n\nBu anahtara güveniyor musunuz?",
        QMessageBox.Icon.Question,
        "Evet",
        "Hayır",
    )


def show_host_key_changed(parent: QWidget | None, err: HostKeyChanged) -> bool:
    return _confirm(
        parent,
        "Sunucu anahtarı değişti",
        f"Sunucu: {err.host}:{err.port}\n"
        f"Eski parmak izi: {err.expected_fingerprint}\n"
        f"Yeni parmak izi: {err.actual_fingerprint}\n\n"
        "Cihaz değiştirilmiş veya sıfırlanmış olabilir. Birisi bağlantınıza "
        "müdahale ediyor da olabilir. Eski anahtarı yalnızca değişikliğin "
        "nedenini biliyorsanız silin.",
        QMessageBox.Icon.Warning,
        "Eski anahtarı sil",
        "Vazgeç",
    )
