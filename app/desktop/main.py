"""Nova4 Windows desktop client — polished chat UI with persistent conversation history."""

import json, os, sys, uuid
from datetime import datetime
import requests
from PySide6.QtCore import Qt, QThread, Signal, QSettings
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
    QListWidget,
    QListWidgetItem,
    QSplitter,
    QMessageBox,
    QInputDialog,
    QFileDialog,
)

DEFAULT_API = os.getenv("NOVA_API_URL", "http://127.0.0.1:8000")
DATA_DIR = os.path.join(os.getenv("APPDATA", os.path.expanduser("~")), "Nova4")
HISTORY_FILE = os.path.join(DATA_DIR, "conversations.json")


class ChatWorker(QThread):
    completed = Signal(str)
    failed = Signal(str)

    def __init__(self, api, messages):
        super().__init__()
        self.api = api
        self.messages = messages

    def run(self):
        try:
            r = requests.post(
                self.api.rstrip("/") + "/api/chat",
                json={"messages": self.messages, "max_new_tokens": 384},
                timeout=300,
            )
            r.raise_for_status()
            self.completed.emit(r.json()["reply"])
        except Exception as exc:
            self.failed.emit(str(exc))


class NovaWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Nova4 | Imortal Corp")
        self.resize(1180, 780)
        self.setMinimumSize(780, 560)
        self.settings_store = QSettings("ImortalCorp", "Nova4")
        saved_api = self.settings_store.value("api_url", DEFAULT_API)
        self.chats = self.load_history()
        self.active_id = self.chats[0]["id"] if self.chats else None
        self.worker = None
        root = QWidget()
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.sidebar = QWidget()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setFixedWidth(285)
        side = QVBoxLayout(self.sidebar)
        side.setContentsMargins(18, 22, 18, 16)
        side.setSpacing(12)
        brand = QLabel("✦  Nova4")
        brand.setObjectName("brand")
        side.addWidget(brand)
        sub = QLabel("IMORTAL CORP  ·  ASSISTANT IA")
        sub.setObjectName("subbrand")
        side.addWidget(sub)
        self.new_btn = QPushButton("＋   Nouvelle discussion")
        self.new_btn.setObjectName("primary")
        self.new_btn.clicked.connect(self.new_chat)
        side.addWidget(self.new_btn)
        history_actions = QHBoxLayout()
        export_btn = QPushButton("↓  Exporter")
        export_btn.clicked.connect(self.export_chat)
        history_actions.addWidget(export_btn)
        import_btn = QPushButton("↑  Importer")
        import_btn.clicked.connect(self.import_chats)
        history_actions.addWidget(import_btn)
        delete_btn = QPushButton("Supprimer")
        delete_btn.clicked.connect(self.delete_chat)
        history_actions.addWidget(delete_btn)
        side.addLayout(history_actions)
        self.search = QLineEdit()
        self.search.setPlaceholderText("⌕  Rechercher dans l'historique…")
        self.search.textChanged.connect(self.refresh_history)
        side.addWidget(self.search)
        hlabel = QLabel("HISTORIQUE")
        hlabel.setObjectName("section")
        side.addWidget(hlabel)
        self.history = QListWidget()
        self.history.itemClicked.connect(self.open_chat)
        side.addWidget(self.history, 1)
        footer = QLabel("●  Nova4\n    Assistant francophone · v1.1")
        footer.setObjectName("footer")
        side.addWidget(footer)
        outer.addWidget(self.sidebar)
        main = QWidget()
        main.setObjectName("main")
        layout = QVBoxLayout(main)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        top = QWidget()
        top.setObjectName("topbar")
        top_layout = QHBoxLayout(top)
        top_layout.setContentsMargins(24, 12, 24, 12)
        self.chat_title = QLabel("Nouvelle discussion")
        self.chat_title.setObjectName("chatTitle")
        top_layout.addWidget(self.chat_title)
        top_layout.addStretch()
        self.api = QLineEdit(str(saved_api))
        self.api.setMaximumWidth(280)
        self.api.setPlaceholderText("Adresse du serveur API")
        self.api.setToolTip(
            "Modifie l’adresse puis appuie sur Entrée pour l’enregistrer."
        )
        self.api.editingFinished.connect(self.save_api_url)
        top_layout.addWidget(self.api)
        self.status = QLabel("●  API non vérifiée")
        self.status.setObjectName("status")
        top_layout.addWidget(self.status)
        layout.addWidget(top)
        self.chat = QPlainTextEdit()
        self.chat.setReadOnly(True)
        self.chat.setObjectName("chatView")
        self.chat.setPlaceholderText("Bonjour ! Je suis Nova. Pose-moi une question.")
        layout.addWidget(self.chat, 1)
        composer_wrap = QWidget()
        composer_wrap.setObjectName("composerWrap")
        composer = QHBoxLayout(composer_wrap)
        composer.setContentsMargins(22, 14, 22, 18)
        self.prompt = QLineEdit()
        self.prompt.setPlaceholderText("Écris ton message à Nova…")
        self.prompt.returnPressed.connect(self.send_message)
        composer.addWidget(self.prompt, 1)
        self.send = QPushButton("Envoyer  ➤")
        self.send.setObjectName("primary")
        self.send.clicked.connect(self.send_message)
        composer.addWidget(self.send)
        layout.addWidget(composer_wrap)
        outer.addWidget(main, 1)
        self.setCentralWidget(root)
        self.setStyleSheet(self.styles())
        self.refresh_history()
        if self.active_id:
            self.render_chat()
        self.check_api()

    def styles(self):
        return """
        QWidget{background:#10111a;color:#eeeafc;font-family:'Segoe UI';font-size:10pt}
        #sidebar{background:#0b0c13;border-right:1px solid #29283a}
        #brand{font-size:25pt;font-weight:800;color:#b3a5ff;padding:4px 2px}
        #subbrand{font-size:8pt;letter-spacing:2px;color:#77738f;padding:0 3px 18px}
        #section{font-size:8pt;letter-spacing:2px;color:#817d99;padding:14px 3px 0}
        #footer{color:#918ca8;border-top:1px solid #29283a;padding:15px 3px 3px;font-size:9pt}
        QPushButton{border:1px solid #39364e;border-radius:9px;padding:10px 13px;background:#201e31;color:#ddd8f5}
        QPushButton:hover{border-color:#8c7bfa;background:#292541}
        QPushButton#primary{background:#7160dc;border:1px solid #8e7df5;color:white;font-weight:700}
        QPushButton#primary:hover{background:#8372ed}
        QLineEdit{background:#191925;border:1px solid #353247;border-radius:9px;padding:11px;color:#f5f2ff;selection-background-color:#7160dc}
        QLineEdit:focus{border:1px solid #8d7af5}
        QListWidget{background:transparent;border:0;outline:0;padding:4px 0}
        QListWidget::item{padding:12px 9px;border-radius:8px;color:#bbb6d0}
        QListWidget::item:selected{background:#292541;color:white}
        QListWidget::item:hover{background:#1d1b2b}
        #topbar{background:#141420;border-bottom:1px solid #2b293c}
        #chatTitle{font-size:12pt;font-weight:700;color:#e8e4fa}
        #status{font-size:9pt;color:#e6ad76;padding-left:8px}
        #chatView{background:#11121b;border:0;padding:26px 30px;font-size:11pt;line-height:1.6}
        #composerWrap{background:#141420;border-top:1px solid #2b293c}
        """

    def load_history(self):
        try:
            os.makedirs(DATA_DIR, exist_ok=True)
            with open(HISTORY_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return []

    def save_history(self):
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(HISTORY_FILE, "w", encoding="utf-8") as f:
            json.dump(self.chats, f, ensure_ascii=False, indent=2)

    def current(self):
        return next((c for c in self.chats if c["id"] == self.active_id), None)

    def refresh_history(self):
        term = self.search.text().lower() if hasattr(self, "search") else ""
        self.history.clear()
        for c in sorted(self.chats, key=lambda x: x.get("updated_at", 0), reverse=True):
            if term and term not in c["title"].lower():
                continue
            item = QListWidgetItem("▣  " + c["title"])
            item.setData(Qt.UserRole, c["id"])
            self.history.addItem(item)
            if c["id"] == self.active_id:
                self.history.setCurrentItem(item)

    def new_chat(self):
        c = {
            "id": str(uuid.uuid4()),
            "title": "Nouvelle discussion",
            "messages": [],
            "updated_at": datetime.now().timestamp(),
        }
        self.chats.insert(0, c)
        self.active_id = c["id"]
        self.save_history()
        self.refresh_history()
        self.render_chat()

    def open_chat(self, item):
        self.active_id = item.data(Qt.UserRole)
        self.render_chat()

    def export_chat(self):
        c = self.current()
        if not c:
            return
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Exporter la conversation",
            "nova4-conversation.md",
            "Markdown (*.md);;JSON (*.json)",
        )
        if not path:
            return
        try:
            if path.lower().endswith(".json"):
                content = json.dumps(c, ensure_ascii=False, indent=2)
            else:
                content = (
                    "# "
                    + c["title"]
                    + "\n\n"
                    + "\n\n".join(
                        ("**Vous**" if m["role"] == "user" else "**Nova**")
                        + "\n\n"
                        + m["content"]
                        for m in c["messages"]
                    )
                )
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)
            self.status.setText("●  Conversation exportée")
        except OSError as exc:
            QMessageBox.critical(self, "Export impossible", str(exc))

    def import_chats(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Importer des conversations Nova4", "", "Sauvegarde JSON (*.json)"
        )
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            incoming = data if isinstance(data, list) else data.get("conversations", [])
            if not isinstance(incoming, list):
                raise ValueError("Format de sauvegarde invalide.")
            imported = []
            for item in incoming:
                if not isinstance(item, dict) or not isinstance(
                    item.get("messages"), list
                ):
                    continue
                messages = [
                    {"role": m["role"], "content": str(m["content"])[:12000]}
                    for m in item["messages"]
                    if isinstance(m, dict)
                    and m.get("role") in ("user", "assistant")
                    and isinstance(m.get("content"), str)
                ]
                if messages:
                    imported.append(
                        {
                            "id": str(uuid.uuid4()),
                            "title": str(item.get("title", "Conversation importée"))[
                                :100
                            ],
                            "messages": messages,
                            "updated_at": datetime.now().timestamp(),
                        }
                    )
            if not imported:
                raise ValueError("Aucune conversation valide dans ce fichier.")
            self.chats = imported + self.chats
            self.active_id = imported[0]["id"]
            self.save_history()
            self.refresh_history()
            self.render_chat()
            QMessageBox.information(
                self,
                "Import terminé",
                str(len(imported)) + " conversation(s) importée(s).",
            )
        except (OSError, ValueError, TypeError) as exc:
            QMessageBox.critical(self, "Import impossible", str(exc))

    def delete_chat(self):
        c = self.current()
        if not c:
            return
        answer = QMessageBox.question(
            self,
            "Supprimer la discussion",
            "Supprimer « " + c["title"] + " » ? Cette action est définitive.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        self.chats = [item for item in self.chats if item["id"] != self.active_id]
        self.active_id = self.chats[0]["id"] if self.chats else None
        self.save_history()
        self.refresh_history()
        self.render_chat()

    def render_chat(self):
        c = self.current()
        if not c:
            self.chat.clear()
            self.chat_title.setText("Nouvelle discussion")
            return
        self.chat_title.setText(c["title"])
        self.chat.clear()
        for m in c["messages"]:
            who = "Vous" if m["role"] == "user" else "Nova"
            self.chat.appendPlainText(f"{who}\n{m['content']}\n")

    def save_api_url(self):
        url = self.api.text().strip().rstrip("/")
        if not url:
            self.status.setText("●  Adresse API manquante")
            return
        self.api.setText(url)
        self.settings_store.setValue("api_url", url)
        self.check_api()

    def check_api(self):
        try:
            r = requests.get(self.api.text().rstrip("/") + "/health", timeout=4)
            r.raise_for_status()
            self.status.setText("●  API connectée")
            self.status.setStyleSheet("color:#75d6a2")
        except Exception:
            self.status.setText("●  API déconnectée")
            self.status.setStyleSheet("color:#e6ad76")

    def send_message(self):
        content = self.prompt.text().strip()
        c = self.current()
        if not content or self.worker and self.worker.isRunning():
            return
        if not c:
            self.new_chat()
            c = self.current()
        c["messages"].append({"role": "user", "content": content})
        if len(c["messages"]) == 1:
            c["title"] = content[:42] + ("…" if len(content) > 42 else "")
        c["updated_at"] = datetime.now().timestamp()
        self.prompt.clear()
        self.save_history()
        self.refresh_history()
        self.render_chat()
        self.send.setEnabled(False)
        self.status.setText("●  Nova réfléchit…")
        self.worker = ChatWorker(self.api.text().strip(), list(c["messages"]))
        self.worker.completed.connect(self.on_reply)
        self.worker.failed.connect(self.on_error)
        self.worker.start()

    def on_reply(self, answer):
        c = self.current()
        if c:
            c["messages"].append({"role": "assistant", "content": answer})
            c["updated_at"] = datetime.now().timestamp()
        self.save_history()
        self.refresh_history()
        self.render_chat()
        self.send.setEnabled(True)
        self.status.setText("●  Connecté")
        self.status.setStyleSheet("color:#75d6a2")

    def on_error(self, error):
        c = self.current()
        if c and c["messages"] and c["messages"][-1]["role"] == "user":
            c["messages"].pop()
        self.save_history()
        self.render_chat()
        self.chat.appendPlainText("Erreur API : " + error + "\n")
        self.send.setEnabled(True)
        self.status.setText("●  Erreur API")
        self.status.setStyleSheet("color:#ff8c96")

    def closeEvent(self, event):
        self.save_history()
        super().closeEvent(event)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("Nova4")
    app.setFont(QFont("Segoe UI", 10))
    window = NovaWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
