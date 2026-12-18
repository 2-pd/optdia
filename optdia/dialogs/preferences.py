from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QCheckBox, QSpinBox,
    QPushButton, QWidget, QGroupBox, QComboBox
)
from core.settings import AppSettings


class PreferencesDialog(QDialog):
    """
    環境設定ダイアログ
    """
    def __init__(self, parent=None, app_settings: AppSettings = None):
        super().__init__(parent)
        self.app_settings = app_settings if app_settings is not None else AppSettings()
        self.setWindowTitle("環境設定")
        self.setFixedSize(640, 480)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(10)

        # 「編集中のファイルを自動でバックアップする」チェックボックス
        self.backup_checkbox = QCheckBox("編集中のファイルを自動でバックアップする")
        layout.addWidget(self.backup_checkbox)

        # 「自動バックアップの間隔」ラベルとスピンボックス
        interval_layout = QHBoxLayout()
        interval_layout.setContentsMargins(20, 0, 0, 0)
        interval_layout.setSpacing(8)

        lbl_interval = QLabel("自動バックアップの間隔:")
        interval_layout.addWidget(lbl_interval)

        self.interval_spinbox = QSpinBox()
        self.interval_spinbox.setRange(1, 60)
        self.interval_spinbox.setSuffix(" 分")
        self.interval_spinbox.setFixedWidth(80)
        interval_layout.addWidget(self.interval_spinbox)
        interval_layout.addStretch()

        layout.addLayout(interval_layout)

        # チェック状態に応じてスピンボックスを有効化/無効化
        self.backup_checkbox.toggled.connect(self.interval_spinbox.setEnabled)

        layout.addSpacing(10)

        # 「運行ダイヤグラムの設定」グループボックス
        diagram_group = QGroupBox("運行ダイヤグラムの設定")
        diagram_layout = QVBoxLayout(diagram_group)
        diagram_layout.setSpacing(10)

        color_layout = QHBoxLayout()
        color_layout.setSpacing(8)
        lbl_grid_color = QLabel("罫線と駅名の色:")
        color_layout.addWidget(lbl_grid_color)

        self.grid_color_combo = QComboBox()
        self.grid_color_combo.addItem("灰色系", "gray")
        self.grid_color_combo.addItem("青系", "blue")
        self.grid_color_combo.addItem("緑系", "green")
        self.grid_color_combo.addItem("黄色系", "yellow")
        self.grid_color_combo.setFixedWidth(120)
        color_layout.addWidget(self.grid_color_combo)
        color_layout.addStretch()
        diagram_layout.addLayout(color_layout)

        self.show_1min_grid_checkbox = QCheckBox("罫線を1分間隔で描画")
        diagram_layout.addWidget(self.show_1min_grid_checkbox)

        layout.addWidget(diagram_group)

        layout.addStretch()

        # 「OK」「キャンセル」ボタン
        button_layout = QHBoxLayout()
        button_layout.addStretch()

        self.ok_button = QPushButton("OK")
        self.ok_button.setProperty("class", "ok_button")
        self.cancel_button = QPushButton("キャンセル")

        button_layout.addWidget(self.ok_button)
        button_layout.addWidget(self.cancel_button)
        layout.addLayout(button_layout)

        self.ok_button.clicked.connect(self._on_ok_clicked)
        self.cancel_button.clicked.connect(self.reject)

        # 初期値の読み込み
        self._load_preferences()

    def _load_preferences(self):
        """設定値を読み込んでUIに反映する"""
        interval = self.app_settings.load_autobackup_interval()
        if interval is not None:
            self.backup_checkbox.setChecked(True)
            self.interval_spinbox.setValue(interval)
            self.interval_spinbox.setEnabled(True)
        else:
            self.backup_checkbox.setChecked(False)
            self.interval_spinbox.setValue(5)
            self.interval_spinbox.setEnabled(False)

        grid_color = self.app_settings.load_diagram_grid_color()
        idx = self.grid_color_combo.findData(grid_color)
        self.grid_color_combo.setCurrentIndex(idx if idx >= 0 else 0)

        self.show_1min_grid_checkbox.setChecked(self.app_settings.load_diagram_show_1min_grid())

    def _on_ok_clicked(self):
        """OKボタン押下時に設定をAppSettings経由でQSettingsに保存して閉じる"""
        if self.backup_checkbox.isChecked():
            interval = self.interval_spinbox.value()
            self.app_settings.save_autobackup_interval(interval)
        else:
            self.app_settings.save_autobackup_interval(None)
        self.app_settings.save_diagram_grid_color(self.grid_color_combo.currentData())
        self.app_settings.save_diagram_show_1min_grid(self.show_1min_grid_checkbox.isChecked())
        self.accept()
