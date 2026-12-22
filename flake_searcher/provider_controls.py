"""Account-scoped choices and session-only API credentials."""
from PyQt5.QtCore import Qt, QUrl, QSignalBlocker
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtWidgets import QDialog, QDialogButtonBox, QLabel, QLineEdit, QPushButton, QVBoxLayout


OFFLINE, CHATGPT, OLLAMA, OPENAI, CLAUDE, DEEPSEEK = range(6)
PROVIDERS = ("Offline guide", "ChatGPT", "Ollama", "OpenAI API", "Claude API", "DeepSeek API")
API = {OPENAI: "openai", CLAUDE: "claude", DEEPSEEK: "deepseek"}
PORTAL = {
    OPENAI: "https://platform.openai.com/api-keys",
    CLAUDE: "https://platform.claude.com/settings/keys",
    DEEPSEEK: "https://platform.deepseek.com/api_keys",
}


def ask_key(parent, provider):
    dialog = QDialog(parent)
    dialog.setWindowTitle(PROVIDERS[provider])
    dialog.setMinimumWidth(330)
    layout = QVBoxLayout(dialog)
    label = QLabel("API usage is billed separately by the provider. This key is held for this session "
                   "and cleared when you disconnect, switch providers or exit.")
    label.setWordWrap(True)
    layout.addWidget(label)
    portal = QPushButton("Open provider’s key page ↗")
    portal.setAutoDefault(False)
    portal.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(PORTAL[provider])))
    layout.addWidget(portal)
    field = QLineEdit()
    field.setEchoMode(QLineEdit.Password)
    field.setPlaceholderText("Paste your API key here")
    field.setAccessibleName("Session API key")
    layout.addWidget(field)
    buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    buttons.button(QDialogButtonBox.Ok).setText("Load models")
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    field.setFocus()
    key = ""
    if dialog.exec_():
        key = field.text().strip()
    field.clear()
    dialog.deleteLater()
    return key


class ProviderControls:
    """Behaviour shared by the chat panel and its provider-specific controls."""

    def switch(self):
        self.native_mode.setChecked(False)
        self.native.reset()
        self.interrupt_voice = False
        self.voice.use_realtime = True
        self.voice.route = None
        self.operator_mode.setChecked(False)
        self.investigate.setChecked(False)
        self.codex_lab.reset()
        self.other_lab.reset()
        self.transport.close()
        self.api_key = ""
        self.model.clear()
        self.model.hide()
        self.effort.hide()
        provider = self.provider.currentIndex()
        self.account.setVisible(provider != OFFLINE)
        self.offline_btn.setVisible(provider in (OFFLINE, OLLAMA))
        if provider == CHATGPT:
            self.account.setText("Sign in")
        elif provider == OLLAMA:
            self.account.setText("Reload")
        elif provider in API:
            self.account.setText("Connect")
        self.clear_chat()
        if provider == OLLAMA:
            self.account_action()

    def account_action(self):
        self.native_mode.setChecked(False)
        self.voice.route = None
        self.operator_mode.setChecked(False)
        self.investigate.setChecked(False)
        provider = self.provider.currentIndex()
        if provider in API:
            self.clear_chat()
            if self.api_key:
                self.api_key = ""
                self.model.clear()
                self.model.hide()
                self.effort.hide()
                self.account.setText("Connect")
                self.line("App", "Key removed from this session.")
                return
            self.api_key = ask_key(self, provider)
            if self.api_key:
                self.account.setText("Disconnect")
                self.busy(True)
                self.transport.cloud(API[provider], self.api_key)
        elif provider == OLLAMA:
            self.clear_chat()
            self.busy(True)
            self.transport.ollama()
        elif provider == CHATGPT and self.transport.login_url:
            self.open_login_browser(self.transport.login_url)
        elif provider == CHATGPT:
            self.clear_chat()
            self.busy(True)
            self.transport.codex("logout" if self.transport.signed_in else "login")

    def open_login_browser(self, url):
        self.account.setText("Open login")
        self.account.setEnabled(True)
        if QDesktopServices.openUrl(QUrl(url)):
            self.line("App", "Finish signing in with your ChatGPT account in the browser. "
                      "If the page is closed, click Open login.")
        else:
            self.line("App", "Could not open the default browser. Check your browser and click Open login.")

    def signed(self, value):
        self.busy(False)
        self.account.setText("Sign out" if value else "Sign in")
        self.model.clear()
        self.model.hide()
        self.effort.hide()
        if value:
            self.line("App", "Signed in for this session. Checking available models…")
            self.busy(True)
            self.transport.codex_models()
        else:
            self.line("App", "App session cleared. Sign out in the browser too.")

    def list_models(self, names):
        self.catalog_ready([dict(id=name, effort=[], vision=False) for name in names])

    def catalog_ready(self, entries):
        self.busy(False)
        provider = self.provider.currentIndex()
        if provider == OFFLINE:
            return
        if entries and not (self.operator_mode.isChecked() or self.investigate.isChecked()):
            self.native_mode.setChecked(True)
        with QSignalBlocker(self.model):
            self.model.clear()
            for item in entries:
                name = item["id"]
                self.model.addItem(name, item)
                note = " · Recommended" if item.get("default") else ""
                self.model.setItemData(self.model.count()-1, name + note, Qt.ToolTipRole)
        if not entries:
            if provider == CHATGPT:
                self.line("App", "Model list unavailable. Sign out and reconnect to select a model.")
            elif provider == OLLAMA:
                self.line("App", "Install a local Ollama chat model and click Reload.")
            else:
                self.line("App", "No compatible models returned. Check API access and reconnect.")
        self.model.setVisible(self.model.count() > 0)
        if entries:
            self.clear_chat()
            self.line("App", f"Selected {self.model.currentText()}.")
        self.select_efforts()

    def select_efforts(self):
        item = self.model.currentData() or {}
        self.model.setToolTip(item.get("id", "Recommended model"))
        self.effort.clear()
        self.effort.addItem("Auto", "auto")
        for level in item.get("effort", []):
            self.effort.addItem(level.capitalize(), level)
        if self.provider.currentIndex() == OLLAMA and item.get("can_disable_thinking") and "on" in item.get("effort", []):
            self.effort.addItem("Direct", "off")
            self.effort.setItemData(self.effort.count()-1, "Use the same model without its thinking pass", Qt.ToolTipRole)
        if not self.native_mode.isChecked():
            self.effort.addItem("Review", "review")
        self.effort.addItem("Default", "default")
        self.effort.setVisible(self.model.count() > 0 and (not self.native_mode.isChecked()
                               or self.provider.currentIndex() in (CHATGPT, OPENAI)))
        if self.provider.currentIndex() == OLLAMA and item and not item.get("checked"):
            name = item["id"]
            def ready(info):
                if self.provider.currentIndex() != OLLAMA or name != self.model.currentText():
                    return
                mode = self.effort.currentData()
                self.model.setItemData(self.model.currentIndex(), dict(item, checked=True, **info))
                self.select_efforts()
                self.effort.setCurrentIndex(max(0, self.effort.findData(mode)))
            self.transport.local_info(name, ready)
