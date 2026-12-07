"""Nova4 Windows desktop client."""
import os
import sys
import requests
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QLineEdit, QMainWindow,
    QPushButton, QPlainTextEdit, QVBoxLayout, QWidget
)

DEFAULT_API = os.getenv("NOVA_API_URL", "http://127.0.0.1:8000")

class NovaWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Nova4 — Imortal Corp")
        self.resize(900, 680)
        self.history = []
        root = QWidget()
        layout = QVBoxLayout(root)
        title = QLabel("Nova4")
        title.setStyleSheet("font-size:28px;font-weight:700;color:#8b7cff")
        layout.addWidget(title)
        layout.addWidget(QLabel("Assistant IA francophone · Imortal Corp"))
        row = QHBoxLayout()
        row.addWidget(QLabel("Adresse API :"))
        self.api = QLineEdit(DEFAULT_API)
        row.addWidget(self.api)
        self.status = QLabel("API non vérifiée")
        row.addWidget(self.status)
        layout.addLayout(row)
        self.chat = QPlainTextEdit()
        self.chat.setReadOnly(True)
        self.chat.setPlaceholderText("Bonjour ! Je suis Nova. Pose-moi une question.")
        layout.addWidget(self.chat, 1)
        sendrow = QHBoxLayout()
        self.prompt = QLineEdit()
        self.prompt.setPlaceholderText("Écris ton message…")
        self.prompt.returnPressed.connect(self.send_message)
        sendrow.addWidget(self.prompt, 1)
        self.send = QPushButton("Envoyer")
        self.send.clicked.connect(self.send_message)
        sendrow.addWidget(self.send)
        layout.addLayout(sendrow)
        self.setCentralWidget(root)
        self.check_api()

    def check_api(self):
        try:
            data = requests.get(self.api.text().rstrip("/") + "/health", timeout=5).json()
            self.status.setText("API en ligne" if data.get("status") == "ok" else "API indisponible")
        except requests.RequestException:
            self.status.setText("API hors ligne")

    def send_message(self):
        content = self.prompt.text().strip()
        if not content:
            return
        self.history.append({"role": "user", "content": content})
        self.chat.appendPlainText("Vous : " + content)
        self.prompt.clear()
        self.send.setEnabled(False)
        QApplication.processEvents()
        try:
            response = requests.post(
                self.api.text().strip().rstrip("/") + "/api/chat",
                json={"messages": self.history}, timeout=300
            )
            response.raise_for_status()
            answer = response.json()["reply"]
            self.history.append({"role": "assistant", "content": answer})
            self.chat.appendPlainText("Nova : " + answer + "\n")
            self.status.setText("Connecté")
        except requests.RequestException as exc:
            self.chat.appendPlainText("Erreur API : " + str(exc) + "\n")
            self.status.setText("Erreur")
            self.history.pop()
        finally:
            self.send.setEnabled(True)

def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Nova4")
    window = NovaWindow()
    window.show()
    sys.exit(app.exec())

if __name__ == "__main__":
    main()
