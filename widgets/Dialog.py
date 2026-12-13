from ui.designer import designer_form
from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QVBoxLayout, QLabel


@designer_form
class CustomDialog(QDialog):
    def __init__(self, text=""):
        super().__init__()

        self.setWindowTitle("Сообщение")

        QBtn = QDialogButtonBox.StandardButton.Ok

        self.buttonBox = QDialogButtonBox(QBtn)
        ok_btn = self.buttonBox.button(QDialogButtonBox.StandardButton.Ok)
        if ok_btn:
            ok_btn.setObjectName("primary")
            ok_btn.setText("ОК")
        self.buttonBox.accepted.connect(self.accept)

        self.layout = QVBoxLayout()
        self.layout.setContentsMargins(20, 16, 20, 16)
        self.layout.setSpacing(12)
        message = QLabel(text)
        message.setObjectName("dialogMessage")
        self.setMinimumWidth(340)
        message.setWordWrap(True)
        self.layout.addWidget(message)
        self.layout.addWidget(self.buttonBox)
        self.setLayout(self.layout)
