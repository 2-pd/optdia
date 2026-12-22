import re
import copy
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QDialog, QColorDialog, QVBoxLayout, QHBoxLayout, QGridLayout, QPushButton, QMessageBox, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QCheckBox, QStackedWidget,
    QRadioButton, QComboBox, QGroupBox, QFormLayout, QSpinBox, QDoubleSpinBox, QWidget, QTabWidget,
    QFileDialog, QScrollArea, QMenu
)
from core.project import OptDiaProject, SchemaVersionError, generate_random_id, load_project, id_to_en_name
from common.gui_utils import HtmlDelegate, create_color_square_pixmap
from common.widgets import ColorPickerWidget, HelpLabel
from dialogs.agency import AgencyEditorDialog


LINE_TYPES = [
    ("rail", "普通鉄道"),
    ("metro", "地下鉄"),
    ("high_speed_rail", "高速鉄道"),
    ("tram", "路面電車・ライトレール"),
    ("agt", "新交通システム"),
    ("monorail", "モノレール"),
    ("funicular", "ケーブルカー"),
    ("bus", "バス・DMV"),
]


# 路線の追加ダイアログ
class AddLineDialog(QDialog):
    def __init__(self, parent, project: OptDiaProject):
        super().__init__(parent)
        self.project = project
        # インポートモード用の状態変数
        self._imported_project: OptDiaProject | None = None
        self._import_checkboxes: list[tuple[str, QCheckBox]] = []  # [(line_id, checkbox), ...]

        self.setWindowTitle("路線の追加")
        self.setFixedSize(480, 480)

        layout = QVBoxLayout(self)

        # ラジオボタン
        self.new_line_radio = QRadioButton("路線を新規作成")
        self.import_radio = QRadioButton("他のプロジェクトファイルから路線をインポート")
        self.new_line_radio.setChecked(True)
        layout.addWidget(self.new_line_radio)
        layout.addWidget(self.import_radio)

        # スタックドウィジェット
        self.stack = QStackedWidget()
        layout.addWidget(self.stack)

        # --- ページ0: 新規作成 ---
        new_page = QWidget()
        new_layout = QVBoxLayout(new_page)
        new_layout.setContentsMargins(0, 8, 0, 0)

        # 路線ID
        new_layout.addWidget(QLabel("路線ID:"))
        self.id_edit = QLineEdit()
        self.id_edit.setPlaceholderText("例) osaka_loop_line")
        self.id_edit.textChanged.connect(self._clear_id_error)
        new_layout.addWidget(self.id_edit)

        # 警告表示スペース
        self.warning_label = QLabel("")
        self.warning_label.setStyleSheet("color: #cc3333; padding-left: 5px;")
        new_layout.addWidget(self.warning_label)

        # 路線名
        new_layout.addWidget(QLabel("路線名:"))
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("例) 大阪環状線")
        new_layout.addWidget(self.name_edit)

        new_layout.addStretch()
        self.stack.addWidget(new_page)

        # --- ページ1: インポート ---
        import_page = QWidget()
        import_layout = QVBoxLayout(import_page)
        import_layout.setContentsMargins(0, 8, 0, 0)

        self.select_file_button = QPushButton("プロジェクトファイルを選択")
        self.select_file_button.clicked.connect(self._on_select_file)
        import_layout.addWidget(self.select_file_button)

        # スクロール可能領域
        self.import_scroll = QScrollArea()
        self.import_scroll.setWidgetResizable(True)
        self.import_scroll.setFrameShape(QScrollArea.NoFrame)
        self.import_scroll_content = QWidget()
        self.import_scroll_content.setProperty("class", "scroll_content")
        self.import_scroll_layout = QVBoxLayout(self.import_scroll_content)
        self.import_scroll_layout.setAlignment(Qt.AlignTop)
        self.import_scroll.setWidget(self.import_scroll_content)
        import_layout.addWidget(self.import_scroll)

        self.stack.addWidget(import_page)

        # ラジオボタンの切り替え
        self.new_line_radio.toggled.connect(self._on_radio_toggled)

        # ボタンエリア (OK / キャンセル)
        button_layout = QHBoxLayout()
        self.ok_button = QPushButton("OK")
        self.ok_button.setProperty("class", "ok_button")
        self.cancel_button = QPushButton("キャンセル")

        button_layout.addStretch()
        button_layout.addWidget(self.ok_button)
        button_layout.addWidget(self.cancel_button)
        layout.addLayout(button_layout)

        self.ok_button.clicked.connect(self._on_ok_clicked)
        self.cancel_button.clicked.connect(self.reject)

    def _on_radio_toggled(self, checked: bool):
        """ラジオボタンの選択に合わせてスタックを切り替える"""
        if self.new_line_radio.isChecked():
            self.stack.setCurrentIndex(0)
        else:
            self.stack.setCurrentIndex(1)

    def _clear_id_error(self):
        """ID入力欄のエラー表示状態をクリアする"""
        self.id_edit.setStyleSheet("")
        self.warning_label.setText("")

    def _on_select_file(self):
        """ファイル選択ダイアログを表示し、選択されたプロジェクトファイルから路線一覧を読み込む"""
        filepath, _ = QFileDialog.getOpenFileName(
            self,
            "プロジェクトファイルを選択",
            "",
            "OptDiaプロジェクトファイル (*.optd *.optdia)"
        )
        if not filepath:
            return

        try:
            imported = load_project(filepath)
        except SchemaVersionError:
            # load_project 内で既にエラーダイアログを表示しているので何もしない
            return
        except Exception as e:
            QMessageBox.critical(self, "エラー", f"ファイルの読み込みに失敗しました。\n{e}")
            return

        self._imported_project = imported
        self._rebuild_import_checkboxes()

    def _rebuild_import_checkboxes(self):
        """インポート候補の路線をチェックボックスとしてスクロール領域に再構築する"""
        # 既存チェックボックスをクリア
        for i in reversed(range(self.import_scroll_layout.count())):
            widget = self.import_scroll_layout.itemAt(i).widget()
            if widget:
                widget.deleteLater()
        self._import_checkboxes.clear()

        if not self._imported_project:
            return

        existing_line_ids = set(self.project.lines.keys())

        for line_id in self._imported_project.lines_order:
            line_data = self._imported_project.lines[line_id]
            line_name = self.project.get_localized_text(line_data.get("line_name"), default=line_id)

            cb = QCheckBox()
            if line_id in existing_line_ids:
                cb.setText(f"{line_name}(登録済み)")
                cb.setEnabled(False)
            else:
                cb.setText(line_name)

            self.import_scroll_layout.addWidget(cb)
            self._import_checkboxes.append((line_id, cb))

    def _on_ok_clicked(self):
        """OKボタン押下時の処理"""
        if self.new_line_radio.isChecked():
            # 新規作成モードの検証
            line_id = self.id_edit.text().strip()
            self.id_edit.setStyleSheet("")

            if not line_id:
                self.warning_label.setText("IDを指定してください")
                self.id_edit.setStyleSheet("background-color: #ffeeee;")
                return

            if not re.match(r"^[a-zA-Z0-9_]+$", line_id):
                self.warning_label.setText("IDには半角英数字とアンダーバーのみが使用可能です")
                self.id_edit.setStyleSheet("background-color: #ffeeee;")
                return

            if line_id in self.project.lines:
                self.warning_label.setText("既に使用されているIDです")
                self.id_edit.setStyleSheet("background-color: #ffeeee;")
                return

            self.accept()
        else:
            # インポートモードの検証
            if self._imported_project is None:
                QMessageBox.warning(self, "エラー", "プロジェクトファイルを選択してください。")
                return

            checked_ids = [lid for lid, cb in self._import_checkboxes if cb.isChecked() and cb.isEnabled()]
            if not checked_ids:
                QMessageBox.warning(self, "エラー", "インポートする路線を1つ以上選択してください。")
                return

            self.accept()

    def get_checked_import_line_ids(self) -> list[str]:
        """インポートモードでチェックされた路線IDのリストを返す"""
        return [lid for lid, cb in self._import_checkboxes if cb.isChecked() and cb.isEnabled()]



# 駅の追加ダイアログ
class AddStationDialog(QDialog):
    def __init__(self, parent, project: OptDiaProject):
        super().__init__(parent)
        self.project = project
        self.setWindowTitle("駅の追加")
        self.setFixedSize(480, 480)

        layout = QVBoxLayout(self)

        # 選択肢
        self.new_station_radio = QRadioButton("このプロジェクトでは未登録の駅を追加する")
        self.existing_station_radio = QRadioButton("既に別路線等に登録済みの駅を追加する")
        self.new_station_radio.setChecked(True)
        layout.addWidget(self.new_station_radio)
        layout.addWidget(self.existing_station_radio)

        layout.addSpacing(10)

        # 入力エリアのスタックウィジェット
        self.input_stack = QStackedWidget()
        layout.addWidget(self.input_stack)

        # --- 選択肢1: 新規駅 ---
        new_station_page = QWidget()
        new_layout = QVBoxLayout(new_station_page)

        # 駅IDの自動生成チェックボックス
        self.auto_id_checkbox = QCheckBox("駅名のひらがな表記から駅IDを自動生成")
        self.auto_id_checkbox.setChecked(True)
        self.auto_id_checkbox.toggled.connect(self._on_auto_id_toggled)
        new_layout.addWidget(self.auto_id_checkbox)

        new_layout.addWidget(QLabel("駅ID:"))
        self.station_id_edit = QLineEdit()
        self.station_id_edit.setPlaceholderText("例) osaka")
        self.station_id_edit.setEnabled(False)
        self.station_id_edit.textChanged.connect(self._clear_id_error)
        new_layout.addWidget(self.station_id_edit)

        # 警告表示スペース
        self.warning_label = QLabel("")
        self.warning_label.setStyleSheet("color: #cc3333; padding-left: 5px;")
        new_layout.addWidget(self.warning_label)

        new_layout.addWidget(QLabel("駅名:"))
        self.station_name_edit = QLineEdit()
        self.station_name_edit.setPlaceholderText("例) 大阪")
        new_layout.addWidget(self.station_name_edit)

        # 駅名(ひらがな)
        new_layout.addWidget(QLabel("駅名(ひらがな):"))
        self.station_name_kana_edit = QLineEdit()
        self.station_name_kana_edit.setPlaceholderText("例) おおさか")
        self.station_name_kana_edit.textChanged.connect(self._on_kana_changed)
        new_layout.addWidget(self.station_name_kana_edit)

        new_layout.addSpacing(20)

        # 発着番線の自動設定
        self.auto_track_checkbox = QCheckBox("発着番線の自動設定")
        self.auto_track_checkbox.setChecked(True)
        new_layout.addWidget(self.auto_track_checkbox)

        new_layout.addSpacing(10)

        self.track_range_widget = QWidget()
        self.track_range_layout = QHBoxLayout(self.track_range_widget)
        self.track_range_layout.setContentsMargins(0, 0, 0, 0)
        self.track_range_layout.setSpacing(5)

        self.track_start_spin = QSpinBox()
        self.track_start_spin.setRange(0, 99)
        self.track_start_spin.setValue(1)
        self.track_end_spin = QSpinBox()
        self.track_end_spin.setRange(0, 99)
        self.track_end_spin.setValue(2)
        self.track_suffix_edit = QLineEdit("番")
        self.track_suffix_edit.setFixedWidth(60)

        self.track_range_layout.addWidget(self.track_start_spin)
        self.track_range_layout.addWidget(QLabel("〜"))
        self.track_range_layout.addWidget(self.track_end_spin)
        self.track_range_layout.addWidget(self.track_suffix_edit)
        self.track_range_layout.addWidget(QLabel("線"))
        self.track_range_layout.addStretch()
        new_layout.addWidget(self.track_range_widget)

        self.track_range_widget.setEnabled(True)
        self.auto_track_checkbox.toggled.connect(self.track_range_widget.setEnabled)

        new_layout.addStretch()
        self.input_stack.addWidget(new_station_page)

        # --- 選択肢2: 既存駅 ---
        existing_station_page = QWidget()
        existing_layout = QVBoxLayout(existing_station_page)
        existing_layout.addWidget(QLabel("路線の選択:"))
        self.line_combo = QComboBox()
        existing_layout.addWidget(self.line_combo)

        existing_layout.addWidget(QLabel("駅の選択:"))
        self.station_combo = QComboBox()
        existing_layout.addWidget(self.station_combo)
        existing_layout.addStretch()
        self.input_stack.addWidget(existing_station_page)

        # ラジオボタンの切り替えイベント
        self.new_station_radio.toggled.connect(self._on_radio_toggled)
        self.existing_station_radio.toggled.connect(self._on_radio_toggled)

        # 既存駅ページ用のデータ投入
        for line_id in self.project.lines_order:
            line_name = self.project.get_localized_text(self.project.lines[line_id].get("line_name"), default=line_id)
            self.line_combo.addItem(line_name, line_id)

        self.line_combo.currentIndexChanged.connect(self._on_line_combo_changed)
        self._on_line_combo_changed() # 初期化

        layout.addStretch()

        # ボタンエリア
        button_layout = QHBoxLayout()
        self.add_button = QPushButton("追加")
        self.add_button.setProperty("class", "ok_button")
        self.cancel_button = QPushButton("キャンセル")
        button_layout.addStretch()
        button_layout.addWidget(self.add_button)
        button_layout.addWidget(self.cancel_button)
        layout.addLayout(button_layout)

        self.add_button.clicked.connect(self._on_add_clicked)
        self.cancel_button.clicked.connect(self.reject)

        # 駅名入力欄に自動フォーカス
        self.station_name_edit.setFocus()

    def _clear_id_error(self):
        """ID入力欄のエラー表示状態をクリアする"""
        self.station_id_edit.setStyleSheet("")
        self.warning_label.setText("")

    def _on_auto_id_toggled(self, checked: bool):
        """「駅IDを自動生成」チェックボックスの切り替え処理"""
        self.station_id_edit.setEnabled(not checked)
        if checked:
            # チェックを入れ直したときは現在のひらがなから即時生成
            self._on_kana_changed(self.station_name_kana_edit.text())

    def _on_kana_changed(self, text: str):
        """ひらがな入力欄の変更に合わせて駅IDを自動生成する"""
        if not self.auto_id_checkbox.isChecked():
            return
        roman = self._hiragana_to_hepburn(text)
        self.station_id_edit.setText(roman)

    @staticmethod
    def _hiragana_to_hepburn(text: str) -> str:
        """ひらがな文字列をヘボン式ローマ字（小文字）に変換する。
        ひらがな以外の文字と長音符(ー)は除外する。"""
        # ヘボン式変換テーブル（長い文字列から先にマッチさせるため、2文字組から順に定義）
        TABLE = [
            # 拗音（2文字）
            ("きゃ", "kya"), ("きゅ", "kyu"), ("きょ", "kyo"),
            ("しゃ", "sha"), ("しゅ", "shu"), ("しょ", "sho"),
            ("ちゃ", "cha"), ("ちゅ", "chu"), ("ちょ", "cho"),
            ("にゃ", "nya"), ("にゅ", "nyu"), ("にょ", "nyo"),
            ("ひゃ", "hya"), ("ひゅ", "hyu"), ("ひょ", "hyo"),
            ("みゃ", "mya"), ("みゅ", "myu"), ("みょ", "myo"),
            ("りゃ", "rya"), ("りゅ", "ryu"), ("りょ", "ryo"),
            ("ぎゃ", "gya"), ("ぎゅ", "gyu"), ("ぎょ", "gyo"),
            ("じゃ", "ja"),  ("じゅ", "ju"),  ("じょ", "jo"),
            ("びゃ", "bya"), ("びゅ", "byu"), ("びょ", "byo"),
            ("ぴゃ", "pya"), ("ぴゅ", "pyu"), ("ぴょ", "pyo"),
            ("うぃ", "wi"),  ("うぇ", "we"),  ("うぉ", "wo"),
            ("ふぁ", "fa"),  ("ふぃ", "fi"),  ("ふぇ", "fe"),  ("ふぉ", "fo"),
            # 促音（っ）は次の子音を重ねる（後処理で対応）
            # 1文字
            ("あ", "a"),  ("い", "i"),  ("う", "u"),  ("え", "e"),  ("お", "o"),
            ("か", "ka"), ("き", "ki"), ("く", "ku"), ("け", "ke"), ("こ", "ko"),
            ("さ", "sa"), ("し", "shi"),("す", "su"), ("せ", "se"), ("そ", "so"),
            ("た", "ta"), ("ち", "chi"),("つ", "tsu"),("て", "te"), ("と", "to"),
            ("な", "na"), ("に", "ni"), ("ぬ", "nu"), ("ね", "ne"), ("の", "no"),
            ("は", "ha"), ("ひ", "hi"), ("ふ", "fu"), ("へ", "he"), ("ほ", "ho"),
            ("ま", "ma"), ("み", "mi"), ("む", "mu"), ("め", "me"), ("も", "mo"),
            ("や", "ya"), ("ゆ", "yu"), ("よ", "yo"),
            ("ら", "ra"), ("り", "ri"), ("る", "ru"), ("れ", "re"), ("ろ", "ro"),
            ("わ", "wa"), ("ゐ", "i"),  ("ゑ", "e"),  ("を", "o"),
            ("ん", "n"),
            ("が", "ga"), ("ぎ", "gi"), ("ぐ", "gu"), ("げ", "ge"), ("ご", "go"),
            ("ざ", "za"), ("じ", "ji"), ("ず", "zu"), ("ぜ", "ze"), ("ぞ", "zo"),
            ("だ", "da"), ("ぢ", "ji"), ("づ", "zu"), ("で", "de"), ("ど", "do"),
            ("ば", "ba"), ("び", "bi"), ("ぶ", "bu"), ("べ", "be"), ("ぼ", "bo"),
            ("ぱ", "pa"), ("ぴ", "pi"), ("ぷ", "pu"), ("ぺ", "pe"), ("ぽ", "po"),
            ("ゔ", "vu"),
        ]

        result_parts = []
        i = 0
        while i < len(text):
            ch = text[i]
            # 促音（っ）: 次の文字の子音を重ねる
            if ch == "っ":
                # 次の文字を先読みして変換し、最初の文字を重ねる
                if i + 1 < len(text):
                    next_roman = None
                    # 2文字組を先に試みる
                    if i + 2 < len(text):
                        two = text[i + 1: i + 3]
                        for kana, roman in TABLE:
                            if kana == two:
                                next_roman = roman
                                break
                    if next_roman is None:
                        one = text[i + 1]
                        for kana, roman in TABLE:
                            if kana == one:
                                next_roman = roman
                                break
                    if next_roman:
                        result_parts.append(next_roman[0])  # 子音を重ねる
                i += 1
                continue
            # 2文字組を優先してマッチ
            matched = False
            if i + 1 < len(text):
                two = text[i: i + 2]
                for kana, roman in TABLE:
                    if kana == two:
                        result_parts.append(roman)
                        i += 2
                        matched = True
                        break
            if not matched:
                # 1文字マッチ
                for kana, roman in TABLE:
                    if kana == ch:
                        result_parts.append(roman)
                        matched = True
                        break
                if not matched:
                    # 変換テーブルにない文字は除外
                    pass
                i += 1
        text = "".join(result_parts)

        # 同じ半角小文字の母音が2つ以上連続している部分を1つに縮める
        text = re.sub(r"([aeiou])\1+", r"\1", text)
        # 「ou」の組み合わせを「o」に置換する
        text = re.sub(r"ou", "o", text)
        # nの後に b, m, p のいずれかが続く場合、そのnをmに置き換え
        text = re.sub(r"n(?=[bmp])", "m", text)

        return text

    def _on_radio_toggled(self):
        """ラジオボタンの選択に合わせて表示を切り替える"""
        if self.new_station_radio.isChecked():
            self.input_stack.setCurrentIndex(0)
        else:
            self.input_stack.setCurrentIndex(1)

    def _on_line_combo_changed(self):
        """選択された路線の駅リストをコンボボックスに反映する"""
        self.station_combo.clear()
        line_id = self.line_combo.currentData()
        if not line_id:
            return
        line_data = self.project.lines.get(line_id)
        for station_item in line_data.get("station_entries", []):
            sid = station_item.get("station_id")
            s_data = self.project.stations.get(sid)
            name = self.project.get_localized_text(s_data.get("station_name"), default=sid) if s_data else sid
            self.station_combo.addItem(name, sid)

    def _on_add_clicked(self):
        """入力内容の検証"""
        if self.new_station_radio.isChecked():
            station_id = self.station_id_edit.text().strip()
            station_name = self.station_name_edit.text().strip()

            self._clear_id_error()

            if not station_id:
                self.warning_label.setText("駅IDを入力してください。")
                self.station_id_edit.setStyleSheet("background-color: #ffeeee;")
                return
            if not re.match(r"^[a-zA-Z0-9_]+$", station_id):
                self.warning_label.setText("IDには半角英数字とアンダーバーのみ使用可能です。")
                self.station_id_edit.setStyleSheet("background-color: #ffeeee;")
                return
            if station_id in self.project.stations:
                self.warning_label.setText("この駅IDは既に使用されています。")
                self.station_id_edit.setStyleSheet("background-color: #ffeeee;")
                return
        else:
            if self.station_combo.currentIndex() < 0:
                QMessageBox.warning(self, "エラー", "追加する駅を選択してください。")
                return
            # 既にリストに存在するかのチェックなどは呼び出し側で行う

        self.accept()


# 発着番線の追加ダイアログ
class AddTrackDialog(QDialog):
    def __init__(self, parent, station_data: dict):
        super().__init__(parent)
        self.station_data = station_data
        self.setWindowTitle("発着番線の追加")
        self.setFixedSize(400, 300)
        self._is_track_name_manually_edited = False
        self._is_track_short_name_manually_edited = False

        layout = QVBoxLayout(self)

        # 発着番線ID
        layout.addWidget(QLabel("発着番線ID:"))
        self.id_edit = QLineEdit()
        self.id_edit.setPlaceholderText("例) 1")
        self.id_edit.textChanged.connect(self._on_id_changed)
        layout.addWidget(self.id_edit)

        # 警告表示
        self.warning_label = QLabel("")
        self.warning_label.setStyleSheet("color: #cc3333; padding-left: 5px;")
        layout.addWidget(self.warning_label)

        # 発着番線名
        layout.addWidget(QLabel("発着番線名:"))
        self.number_edit = QLineEdit()
        self.number_edit.setPlaceholderText("例) 1番")
        self.number_edit.textEdited.connect(self._on_number_edited)
        layout.addWidget(self.number_edit)

        # 発着番線名の省略表記
        layout.addWidget(QLabel("発着番線名の省略表記(2文字以内):"))
        self.short_number_edit = QLineEdit()
        self.short_number_edit.setPlaceholderText("例) 1")
        self.short_number_edit.textEdited.connect(self._on_short_number_edited)
        self.short_number_edit.editingFinished.connect(self._on_short_number_editing_finished)
        layout.addWidget(self.short_number_edit)

        layout.addSpacing(10)

        # 旅客の乗降が可能チェックボックス
        self.available_for_passengers_checkbox = QCheckBox("旅客の乗降が可能")
        is_signal = station_data.get("is_signal_station", False)
        self.available_for_passengers_checkbox.setChecked(not is_signal)
        layout.addWidget(self.available_for_passengers_checkbox)

        layout.addStretch()

        # ボタンエリア
        button_layout = QHBoxLayout()
        self.add_button = QPushButton("追加")
        self.add_button.setProperty("class", "ok_button")
        self.cancel_button = QPushButton("キャンセル")
        button_layout.addStretch()
        button_layout.addWidget(self.add_button)
        button_layout.addWidget(self.cancel_button)
        layout.addLayout(button_layout)

        self.add_button.clicked.connect(self._on_add_clicked)
        self.cancel_button.clicked.connect(self.reject)

    def _on_id_changed(self, text: str):
        """IDが変更されたとき、番号が未編集なら同期させる"""
        self.id_edit.setStyleSheet("")
        self.warning_label.setText("")
        if not self._is_track_name_manually_edited:
            self.number_edit.setText(text)
        if not self._is_track_short_name_manually_edited:
            truncated_text = text[:2] if len(text) > 2 else text
            self.short_number_edit.setText(truncated_text)

    def _on_number_edited(self):
        """ユーザーが手動で番号を編集したことを記録する"""
        self._is_track_name_manually_edited = True

    def _on_short_number_edited(self):
        """ユーザーが手動で省略表記を編集したことを記録する"""
        self._is_track_short_name_manually_edited = True

    def _on_short_number_editing_finished(self):
        """省略表記の入力欄のフォーカスが外れたときに、3文字目以降を削除する"""
        text = self.short_number_edit.text()
        if len(text) > 2:
            self.short_number_edit.setText(text[:2])

    def _on_add_clicked(self):
        """入力内容の検証"""
        # 念のための切り詰め処理
        if len(self.short_number_edit.text()) > 2:
            self.short_number_edit.setText(self.short_number_edit.text()[:2])

        track_id = self.id_edit.text().strip()
        track_name = self.number_edit.text().strip()
        track_short_name = self.short_number_edit.text().strip()

        if not track_id:
            self.warning_label.setText("発着番線IDを入力してください")
            self.id_edit.setStyleSheet("background-color: #ffeeee;")
            return

        if not re.match(r"^[a-zA-Z0-9_]+$", track_id):
            self.warning_label.setText("IDには半角英数字とアンダーバーのみが使用可能です")
            self.id_edit.setStyleSheet("background-color: #ffeeee;")
            return

        # 重複チェック (stations[station_id]["tracks"] 内でチェック)
        existing_tracks = self.station_data.get("tracks", {})
        if track_id in existing_tracks:
            self.warning_label.setText("発着番線IDが既に現在の駅で使用されています")
            self.id_edit.setStyleSheet("background-color: #ffeeee;")
            return

        if not track_name:
            self.warning_label.setText("発着番線名を入力してください")
            self.number_edit.setStyleSheet("background-color: #ffeeee;")
            return

        if not track_short_name:
            self.warning_label.setText("発着番線名の省略表記を入力してください")
            self.short_number_edit.setStyleSheet("background-color: #ffeeee;")
            return

        self.accept()


# 発着番線の編集ダイアログ
class EditTrackDialog(QDialog):
    def __init__(self, parent, track_id: str, track_name: str, track_short_name: str, available_for_passengers: bool = True):
        super().__init__(parent)
        self.setWindowTitle("発着番線の編集")
        self.setFixedSize(400, 280)

        layout = QVBoxLayout(self)

        # 発着番線ID (編集不可)
        layout.addWidget(QLabel("発着番線ID(変更不可):"))
        self.id_edit = QLineEdit(track_id)
        self.id_edit.setReadOnly(True)
        layout.addWidget(self.id_edit)

        # 発着番線名
        layout.addWidget(QLabel("発着番線名:"))
        self.number_edit = QLineEdit(track_name)
        layout.addWidget(self.number_edit)

        # 発着番線名の省略表記
        layout.addWidget(QLabel("発着番線名の省略表記(2文字以内):"))
        self.short_number_edit = QLineEdit(track_short_name)
        self.short_number_edit.editingFinished.connect(self._on_short_number_editing_finished)
        layout.addWidget(self.short_number_edit)

        layout.addSpacing(10)

        # 旅客の乗降が可能チェックボックス
        self.available_for_passengers_checkbox = QCheckBox("旅客の乗降が可能")
        self.available_for_passengers_checkbox.setChecked(available_for_passengers)
        layout.addWidget(self.available_for_passengers_checkbox)

        layout.addStretch()

        # ボタンエリア
        button_layout = QHBoxLayout()
        self.ok_button = QPushButton("OK")
        self.ok_button.setProperty("class", "ok_button")
        self.cancel_button = QPushButton("キャンセル")
        button_layout.addStretch()
        button_layout.addWidget(self.ok_button)
        button_layout.addWidget(self.cancel_button)
        layout.addLayout(button_layout)

        self.ok_button.clicked.connect(self.accept)
        self.cancel_button.clicked.connect(self.reject)

    def _on_short_number_editing_finished(self):
        """省略表記の入力欄のフォーカスが外れたときに、3文字目以降を削除する"""
        text = self.short_number_edit.text()
        if len(text) > 2:
            self.short_number_edit.setText(text[:2])

    def accept(self):
        """入力内容の検証と受け入れ"""
        # 念のための切り詰め処理
        if len(self.short_number_edit.text()) > 2:
            self.short_number_edit.setText(self.short_number_edit.text()[:2])

        track_name = self.number_edit.text().strip()
        track_short_name = self.short_number_edit.text().strip()

        if not track_name:
            QMessageBox.warning(self, "エラー", "発着番線名を入力してください。")
            return
        if not track_short_name:
            QMessageBox.warning(self, "エラー", "発着番線名の省略表記を入力してください。")
            return

        super().accept()


# 路線に鉄道事業者を追加するダイアログ
class AddLineAgencyDialog(QDialog):
    def __init__(self, parent, available_agencies: list[tuple[str, str]]):
        super().__init__(parent)
        self.setWindowTitle("路線に鉄道事業者を追加")
        self.setFixedSize(360, 160)

        layout = QVBoxLayout(self)

        layout.addWidget(QLabel("追加する事業者:"))
        self.agency_combo = QComboBox()
        for agency_id, short_name in available_agencies:
            self.agency_combo.addItem(short_name, agency_id)
        layout.addWidget(self.agency_combo)

        layout.addStretch()

        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        self.add_button = QPushButton("追加")
        self.add_button.setProperty("class", "ok_button")
        self.cancel_button = QPushButton("キャンセル")
        btn_layout.addWidget(self.add_button)
        btn_layout.addWidget(self.cancel_button)
        layout.addLayout(btn_layout)

        self.add_button.clicked.connect(self.accept)
        self.cancel_button.clicked.connect(self.reject)

    def get_selected_agency_id(self) -> str | None:
        return self.agency_combo.currentData()


# 路線・駅情報編集ダイアログ
class LineStationEditorDialog(QDialog):
    def __init__(self, parent, project: OptDiaProject):
        super().__init__(parent)
        self.project = project
        # 現在選択されている路線のIDとデータ
        self.current_selected_line_id = None
        self.current_selected_line_data = None
        self.setWindowTitle("路線・駅情報")
        self.setFixedSize(960, 640)

        main_layout = QHBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # 左側の垂直レイアウト (幅200px固定)
        left_panel = QWidget()
        left_panel.setFixedWidth(200)
        left_panel.setProperty("class", "dialog_sidebar")
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(10, 10, 10, 10)
        left_layout.setSpacing(5)

        left_layout.addWidget(QLabel("<b>路線の一覧</b>"))

        # 路線リスト
        self.line_list_widget = QListWidget()
        self.line_list_widget.setStyleSheet("font-size: 14px;")
        self.line_list_widget.setItemDelegate(HtmlDelegate(self, force_selected_color=False))
        self.line_list_widget.setDragDropMode(QListWidget.InternalMove)
        self.line_list_widget.itemSelectionChanged.connect(self._on_line_selected)
        self.line_list_widget.model().rowsMoved.connect(self._on_lines_reordered)
        self.line_list_widget.setContextMenuPolicy(Qt.CustomContextMenu)
        self.line_list_widget.customContextMenuRequested.connect(self._on_line_list_context_menu)
        left_layout.addWidget(self.line_list_widget)

        # 路線追加ボタン
        self.add_line_button = QPushButton("路線の追加")
        self.add_line_button.clicked.connect(self._on_add_line)
        left_layout.addWidget(self.add_line_button)

        # 並び替えに関する説明文を追加
        left_layout.addSpacing(10)
        drag_info_label = QLabel("路線や駅はドラッグ操作で並び替え可能です")
        drag_info_label.setWordWrap(True)
        drag_info_label.setProperty("class", "informational_text")
        left_layout.addWidget(drag_info_label)

        main_layout.addWidget(left_panel)

        # 右側のコンテンツエリア (スタックウィジェットで表示を切り替え)
        self.right_stack = QStackedWidget()
        main_layout.addWidget(self.right_stack)

        # プレースホルダー (路線がない場合)
        self.placeholder_widget = QWidget()
        placeholder_layout = QVBoxLayout(self.placeholder_widget)
        placeholder_label = QLabel("まずは路線を追加してください")
        placeholder_label.setAlignment(Qt.AlignCenter)
        placeholder_label.setProperty("class", "placeholder_label")
        placeholder_layout.addWidget(placeholder_label)
        self.right_stack.addWidget(self.placeholder_widget)

        # タブウィジェット (路線がある場合)
        self.right_panel_tabs = QTabWidget()
        self.right_stack.addWidget(self.right_panel_tabs)

        # --- 「駅情報」タブの内容 ---
        self.station_info_tab = QWidget()
        station_tab_main_layout = QHBoxLayout(self.station_info_tab)
        station_tab_main_layout.setContentsMargins(0, 0, 0, 0)
        station_tab_main_layout.setSpacing(0)

        # 左側の垂直レイアウト (幅180px固定)
        station_left_panel = QWidget()
        station_left_panel.setObjectName("station_left_panel")
        station_left_panel.setFixedWidth(180)
        station_left_panel.setProperty("class", "dialog_sidebar")
        station_left_layout = QVBoxLayout(station_left_panel)
        station_left_layout.setContentsMargins(10, 10, 10, 10)
        station_left_layout.setSpacing(5)

        self.station_list_label = QLabel("<b>駅</b>")
        station_left_layout.addWidget(self.station_list_label)

        # 駅リスト
        self.station_list_widget = QListWidget()
        self.station_list_widget.setDragDropMode(QListWidget.InternalMove)
        self.station_list_widget.itemSelectionChanged.connect(self._on_station_selected)
        self.station_list_widget.model().rowsMoved.connect(self._on_stations_reordered)
        self.station_list_widget.setContextMenuPolicy(Qt.CustomContextMenu)
        self.station_list_widget.customContextMenuRequested.connect(self._on_station_list_context_menu)
        station_left_layout.addWidget(self.station_list_widget)

        # 駅追加ボタン
        self.add_station_button = QPushButton("駅の追加 (Ctrl+I)")
        self.add_station_button.clicked.connect(self._on_add_station)
        station_left_layout.addWidget(self.add_station_button)

        station_tab_main_layout.addWidget(station_left_panel)

        # 右側の駅情報入力フォーム
        self.station_editor_form_widget = QWidget()
        station_form_layout = QVBoxLayout(self.station_editor_form_widget)
        station_form_layout.setContentsMargins(20, 20, 20, 20)
        station_form_layout.setSpacing(15)

        # 1つ目のQGroupBox: 駅基本情報
        self.base_info_group = QGroupBox("駅基本情報")
        base_info_layout = QFormLayout(self.base_info_group)
        self.station_id_edit = QLineEdit()
        self.station_id_edit.setReadOnly(True)
        base_info_layout.addRow("駅ID(変更不可):", self.station_id_edit)

        self.station_name_edit = QLineEdit()
        self.station_name_edit.textChanged.connect(self._on_station_base_info_changed)
        base_info_layout.addRow("駅名:", self.station_name_edit)

        self.station_kana_edit = QLineEdit()
        self.station_kana_edit.textChanged.connect(self._on_station_base_info_changed)
        base_info_layout.addRow("駅名(ひらがな):", self.station_kana_edit)

        # 垂直配置レイアウト2つを含む水平レイアウト
        bottom_base_info_layout = QHBoxLayout()
        bottom_base_info_layout.setContentsMargins(0, 10, 0, 0)

        # 1つ目の垂直配置レイアウト
        left_vertical_layout = QVBoxLayout()

        # 駅の1文字表記入力欄
        station_initial_layout = QHBoxLayout()
        station_initial_layout.addWidget(HelpLabel("駅の1文字表記:", "1文字表記はその駅を始発・終着とする列車が設定されている駅と路線の分岐駅で必須です"))
        self.station_initial_edit = QLineEdit()
        self.station_initial_edit.setFixedWidth(80)
        self.station_initial_edit.textChanged.connect(self._on_station_base_info_changed)
        self.station_initial_edit.editingFinished.connect(self._on_station_initial_editing_finished)
        station_initial_layout.addWidget(self.station_initial_edit)
        station_initial_layout.addStretch()
        left_vertical_layout.addLayout(station_initial_layout)

        # 駅コード入力欄
        station_code_layout = QHBoxLayout()
        station_code_layout.addWidget(HelpLabel("駅コード:", "駅コードは列車番号の自動生成のみに使用されます"))
        self.station_code_edit = QLineEdit()
        self.station_code_edit.setFixedWidth(80)
        self.station_code_edit.textChanged.connect(self._on_station_base_info_changed)
        station_code_layout.addWidget(self.station_code_edit)
        station_code_layout.addStretch()
        left_vertical_layout.addLayout(station_code_layout)

        # 各種チェックボックス
        left_vertical_layout.addSpacing(15)
        checkbox_layout = QGridLayout()
        self.is_major_station_checkbox = QCheckBox("主要駅")
        self.is_major_station_checkbox.stateChanged.connect(self._on_station_base_info_changed)
        checkbox_layout.addWidget(self.is_major_station_checkbox, 0, 0)
        self.is_signal_station_checkbox = QCheckBox("信号場")
        self.is_signal_station_checkbox.stateChanged.connect(self._on_is_signal_station_changed)
        checkbox_layout.addWidget(self.is_signal_station_checkbox, 1, 0)
        self.show_track_allocation_chart_checkbox = QCheckBox("ダイヤグラムで発着番線占有状況を表示")
        self.show_track_allocation_chart_checkbox.stateChanged.connect(self._on_station_base_info_changed)
        checkbox_layout.addWidget(self.show_track_allocation_chart_checkbox, 2, 0, 1, 2)
        self.show_arrival_time_checkbox = QCheckBox("着時刻を表示")
        self.show_arrival_time_checkbox.stateChanged.connect(self._on_station_base_info_changed)
        checkbox_layout.addWidget(self.show_arrival_time_checkbox, 0, 1)
        self.show_track_name_checkbox = QCheckBox("発着番線を表示")
        self.show_track_name_checkbox.stateChanged.connect(self._on_station_base_info_changed)
        checkbox_layout.addWidget(self.show_track_name_checkbox, 1, 1)
        left_vertical_layout.addLayout(checkbox_layout)
        left_vertical_layout.addStretch()

        # 緯度
        lat_layout = QHBoxLayout()
        lat_label = QLabel("緯度:")
        lat_label.setFixedWidth(40)
        lat_layout.addWidget(lat_label)
        self.latitude_spin = QDoubleSpinBox()
        self.latitude_spin.setRange(-90.000001, 90.000000)
        self.latitude_spin.setDecimals(6)
        self.latitude_spin.setSingleStep(0.000001)
        self.latitude_spin.setSpecialValueText("未設定")
        self.latitude_spin.valueChanged.connect(self._on_station_base_info_changed)
        lat_layout.addWidget(self.latitude_spin)
        left_vertical_layout.addLayout(lat_layout)

        # 経度
        lon_layout = QHBoxLayout()
        lon_label = QLabel("経度:")
        lon_label.setFixedWidth(40)
        lon_layout.addWidget(lon_label)
        self.longitude_spin = QDoubleSpinBox()
        self.longitude_spin.setRange(-180.000000, 180.000000)
        self.longitude_spin.setDecimals(6)
        self.longitude_spin.setSingleStep(0.000001)
        self.longitude_spin.setSpecialValueText("未設定")
        self.longitude_spin.valueChanged.connect(self._on_station_base_info_changed)
        lon_layout.addWidget(self.longitude_spin)
        left_vertical_layout.addLayout(lon_layout)

        bottom_base_info_layout.addLayout(left_vertical_layout)
        bottom_base_info_layout.addSpacing(20)

        # 2つ目の垂直配置レイアウト
        right_vertical_layout = QVBoxLayout()

        right_vertical_layout.addWidget(QLabel("発着番線:"))

        # 発着番線リスト
        self.track_list_widget = QListWidget()
        self.track_list_widget.setDragDropMode(QListWidget.InternalMove)
        self.track_list_widget.itemDoubleClicked.connect(self._on_edit_track)
        self.track_list_widget.model().rowsMoved.connect(self._on_tracks_reordered)
        self.track_list_widget.setContextMenuPolicy(Qt.CustomContextMenu)
        self.track_list_widget.customContextMenuRequested.connect(self._on_track_list_context_menu)
        right_vertical_layout.addWidget(self.track_list_widget)

        track_btn_layout = QHBoxLayout()
        self.edit_track_button = QPushButton("編集")
        self.edit_track_button.clicked.connect(self._on_edit_track)
        track_btn_layout.addWidget(self.edit_track_button)
        self.add_track_button = QPushButton("追加")
        self.add_track_button.clicked.connect(self._on_add_track)
        track_btn_layout.addWidget(self.add_track_button)
        self.delete_track_button = QPushButton("削除")
        self.delete_track_button.clicked.connect(self._on_delete_track)
        track_btn_layout.addWidget(self.delete_track_button)
        right_vertical_layout.addLayout(track_btn_layout)
        bottom_base_info_layout.addLayout(right_vertical_layout)

        base_info_layout.addRow(bottom_base_info_layout)
        station_form_layout.addWidget(self.base_info_group)

        # 2つ目のQGroupBox: <路線名>に関連する駅情報
        self.line_station_group = QGroupBox("路線に関連する駅情報")
        line_station_main_layout = QVBoxLayout(self.line_station_group)

        # フォーム要素を横に並べるためのサブレイアウト
        line_station_forms_layout = QHBoxLayout()

        # 1つ目の垂直レイアウト (駅番号、キロ程、基準運転時分)
        ls_left_form = QFormLayout()
        self.station_number_edit = QLineEdit()
        self.station_number_edit.setFixedWidth(80)
        self.station_number_edit.textChanged.connect(self._on_line_station_info_changed)
        ls_left_form.addRow("駅番号:", self.station_number_edit)
        self.operating_kilometers_spin = QDoubleSpinBox()
        self.operating_kilometers_spin.setRange(-0.1, 999.9)
        self.operating_kilometers_spin.setDecimals(1)
        self.operating_kilometers_spin.setSingleStep(0.1)
        self.operating_kilometers_spin.setSpecialValueText("未設定")
        self.operating_kilometers_spin.setSuffix(" km")
        self.operating_kilometers_spin.valueChanged.connect(self._on_line_station_info_changed)
        ls_left_form.addRow("起点駅からのキロ程:", self.operating_kilometers_spin)
        self.running_time_spin = QSpinBox()
        self.running_time_spin.setRange(-1, 86400)
        self.running_time_spin.setSpecialValueText("未設定")
        self.running_time_spin.setSuffix(" 秒")
        self.running_time_spin.valueChanged.connect(self._on_line_station_info_changed)
        ls_left_form.addRow(HelpLabel("起点駅からの基準運転時分:", "基準運転時分は入力済みの時刻表から自動算出することもできます"), self.running_time_spin)
        line_station_forms_layout.addLayout(ls_left_form)
        line_station_forms_layout.addSpacing(20)

        # 2つ目の垂直レイアウト (上下本線)
        ls_right_form = QFormLayout()
        self.inbound_track_combo = QComboBox()
        self.inbound_track_combo.currentIndexChanged.connect(self._on_line_station_info_changed)
        ls_right_form.addRow("上り本線:", self.inbound_track_combo)
        self.outbound_track_combo = QComboBox()
        self.outbound_track_combo.currentIndexChanged.connect(self._on_line_station_info_changed)
        ls_right_form.addRow("下り本線:", self.outbound_track_combo)
        line_station_forms_layout.addLayout(ls_right_form)

        line_station_main_layout.addLayout(line_station_forms_layout)

        station_form_layout.addWidget(self.line_station_group)

        station_form_layout.addStretch()

        # 駅削除ボタン
        self.delete_station_button = QPushButton("この駅を削除")
        self.delete_station_button.setFixedSize(120, 30)
        self.delete_station_button.clicked.connect(self._on_delete_station)
        self.delete_station_button.setProperty("class", "delete_button")
        station_form_layout.addWidget(self.delete_station_button, alignment=Qt.AlignRight)

        # 駅情報タブの右側をスタックウィジェット化（フォームとプレースホルダーの切り替え）
        self.station_right_stack = QStackedWidget()
        self.station_right_stack.addWidget(self.station_editor_form_widget)

        # 駅未登録時のプレースホルダー
        self.station_empty_placeholder = QWidget()
        empty_layout = QVBoxLayout(self.station_empty_placeholder)
        empty_layout.setAlignment(Qt.AlignCenter)

        label_main = QLabel("駅を追加してください")
        label_main.setProperty("class", "placeholder_label")
        label_main.setAlignment(Qt.AlignCenter)

        label_sub = QLabel("路線情報は路線情報タブで編集できます")
        label_sub.setStyleSheet("font-size: 14px; color: #aaaaaa;")
        label_sub.setAlignment(Qt.AlignCenter)

        empty_layout.addStretch()
        empty_layout.addWidget(label_main)
        empty_layout.addWidget(label_sub)
        empty_layout.addStretch()

        self.station_right_stack.addWidget(self.station_empty_placeholder)
        station_tab_main_layout.addWidget(self.station_right_stack, stretch=1)

        self.right_panel_tabs.addTab(self.station_info_tab, "駅情報")

        # --- 「路線情報」タブの内容 ---
        self.line_info_tab = QWidget()
        self.line_info_layout = QVBoxLayout(self.line_info_tab)
        self.line_info_layout.setContentsMargins(20, 20, 20, 20)
        self.line_info_layout.setSpacing(10)

        # 上部水平レイアウト (1つ目の垂直レイアウト: 路線基本情報, 2つ目の垂直レイアウト: 管轄事業者)
        line_top_hlayout = QHBoxLayout()
        line_top_hlayout.setContentsMargins(0, 0, 0, 0)
        line_top_hlayout.setSpacing(30)

        # 1つ目の垂直レイアウト
        line_left_vlayout = QVBoxLayout()
        line_left_vlayout.setContentsMargins(0, 0, 0, 0)
        line_left_vlayout.setSpacing(10)

        # 路線ID (表示のみ、編集不可)
        line_left_vlayout.addWidget(QLabel("路線ID(変更不可):"))
        self.line_id_display = QLineEdit()
        self.line_id_display.setReadOnly(True)
        line_left_vlayout.addWidget(self.line_id_display)

        # 路線名
        line_left_vlayout.addWidget(QLabel("路線名:"))
        self.line_name_edit = QLineEdit()
        self.line_name_edit.textChanged.connect(self._on_line_name_changed)
        line_left_vlayout.addWidget(self.line_name_edit)

        # 路線の分類
        line_left_vlayout.addWidget(QLabel("路線の分類:"))
        self.line_type_combo = QComboBox()
        for lt_code, lt_name in LINE_TYPES:
            self.line_type_combo.addItem(lt_name, lt_code)
        self.line_type_combo.currentIndexChanged.connect(self._on_line_type_changed)
        line_left_vlayout.addWidget(self.line_type_combo)

        # 路線の色
        line_left_vlayout.addWidget(QLabel("路線の色:"))
        self.color_picker = ColorPickerWidget("#333333")
        self.color_picker.colorChanged.connect(self._on_line_color_changed)
        line_left_vlayout.addWidget(self.color_picker)

        # 路線記号
        line_left_vlayout.addWidget(QLabel("路線記号等:"))
        self.line_symbol_edit = QLineEdit()
        self.line_symbol_edit.setFixedWidth(80)
        self.line_symbol_edit.textChanged.connect(self._on_line_symbol_changed)
        line_left_vlayout.addWidget(self.line_symbol_edit)

        line_left_vlayout.addSpacing(15)

        # 編成の前位向きと列車の上り向きが一致するチェックボックス
        self.inbound_direction_checkbox = QCheckBox("編成の前位向きと列車の上り向きが一致する")
        self.inbound_direction_checkbox.stateChanged.connect(self._on_inbound_direction_changed)
        line_left_vlayout.addWidget(self.inbound_direction_checkbox)

        line_left_vlayout.addSpacing(15)

        # 環状路線の設定
        line_left_vlayout.addWidget(QLabel("環状路線の設定:"))
        self.loop_line_combo = QComboBox()
        self.loop_line_combo.addItem("環状路線でない", None)
        self.loop_line_combo.addItem("上り列車が右回り(外回り)で運転", True)
        self.loop_line_combo.addItem("上り列車が左回り(内回り)で運転", False)
        self.loop_line_combo.currentIndexChanged.connect(self._on_loop_line_changed)
        line_left_vlayout.addWidget(self.loop_line_combo)

        line_left_vlayout.addSpacing(10)

        # 基準運転時分の自動算出ボタン
        self.calc_running_time_button = QPushButton("この路線の基準運転時分を自動算出")
        self.calc_running_time_button.clicked.connect(self._on_calc_running_time)
        self.calc_running_time_button.setProperty("class", "text_button")
        line_left_vlayout.addWidget(self.calc_running_time_button, alignment=Qt.AlignLeft)

        line_top_hlayout.addLayout(line_left_vlayout, stretch=1)

        # 2つ目の垂直レイアウト (幅240px固定)
        line_agency_widget = QWidget()
        line_agency_widget.setFixedWidth(240)
        line_right_vlayout = QVBoxLayout(line_agency_widget)
        line_right_vlayout.setContentsMargins(0, 0, 0, 0)
        line_right_vlayout.setSpacing(6)

        # 「この路線を管轄する事業者」ラベル
        line_right_vlayout.addWidget(QLabel("この路線を管轄する事業者:"))

        # 路線を管轄する鉄道事業者のリスト
        self.line_agency_list_widget = QListWidget()
        self.line_agency_list_widget.setContextMenuPolicy(Qt.CustomContextMenu)
        self.line_agency_list_widget.customContextMenuRequested.connect(self._on_line_agency_list_context_menu)
        line_right_vlayout.addWidget(self.line_agency_list_widget)

        # 横に並んだ2つのボタン「追加」と「削除」
        agency_btn_layout = QHBoxLayout()
        agency_btn_layout.setContentsMargins(0, 0, 0, 0)
        agency_btn_layout.setSpacing(5)
        self.add_line_agency_button = QPushButton("追加")
        self.add_line_agency_button.clicked.connect(self._on_add_line_agency)
        self.delete_line_agency_button = QPushButton("削除")
        self.delete_line_agency_button.clicked.connect(self._on_delete_line_agency)
        agency_btn_layout.addWidget(self.add_line_agency_button)
        agency_btn_layout.addWidget(self.delete_line_agency_button)
        line_right_vlayout.addLayout(agency_btn_layout)

        line_right_vlayout.addSpacing(10)

        # 「鉄道事業者情報の編集」ボタン
        self.edit_agencies_button = QPushButton("鉄道事業者情報の編集")
        self.edit_agencies_button.setProperty("class", "text_button")
        self.edit_agencies_button.clicked.connect(lambda: self._open_agency_editor())
        line_right_vlayout.addWidget(self.edit_agencies_button)

        line_top_hlayout.addWidget(line_agency_widget)

        self.line_info_layout.addLayout(line_top_hlayout)

        self.line_info_layout.addStretch() # 内容を上部に寄せる

        # 路線削除ボタン
        self.delete_line_button = QPushButton("この路線を削除")
        self.delete_line_button.setFixedSize(120, 30)
        self.delete_line_button.clicked.connect(self._on_delete_line)
        self.delete_line_button.setProperty("class", "delete_button")
        self.line_info_layout.addWidget(self.delete_line_button, alignment=Qt.AlignRight)

        self.right_panel_tabs.addTab(self.line_info_tab, "路線情報")

        # 初期リストの構築
        self._populate_line_list()

        # 初期状態では路線情報編集フォームを無効化
        self._set_line_editing_enabled(False)
        # 初期状態では駅情報編集フォームを無効化
        self._set_station_editing_enabled(False)

        # 路線が登録されていれば最初の項目を選択状態にする
        if self.line_list_widget.count() > 0:
            self.line_list_widget.setCurrentRow(0)

        # ショートカットキーの設定
        self.shortcut = QShortcut(QKeySequence("Ctrl+I"), self)
        self.shortcut.activated.connect(self._on_add_station)

    def _set_line_editing_enabled(self, enabled: bool):
        """路線情報編集フォームのウィジェットの有効/無効を切り替える"""
        self.line_name_edit.setEnabled(enabled)
        self.line_type_combo.setEnabled(enabled)
        self.color_picker.setEnabled(enabled)
        self.line_symbol_edit.setEnabled(enabled)
        self.inbound_direction_checkbox.setEnabled(enabled)
        self.loop_line_combo.setEnabled(enabled)
        self.calc_running_time_button.setEnabled(enabled)
        self.station_list_widget.setEnabled(enabled)
        self.add_station_button.setEnabled(enabled)
        self.delete_line_button.setEnabled(enabled)
        self.line_agency_list_widget.setEnabled(enabled)
        self.add_line_agency_button.setEnabled(enabled)
        self.delete_line_agency_button.setEnabled(enabled)
        self.edit_agencies_button.setEnabled(enabled)

        if not enabled:
            self.line_name_edit.blockSignals(True)
            self.line_type_combo.blockSignals(True)
            self.line_symbol_edit.blockSignals(True)
            self.inbound_direction_checkbox.blockSignals(True)
            self.loop_line_combo.blockSignals(True)
            self.line_id_display.clear()
            self.line_name_edit.clear()
            self.line_type_combo.setCurrentIndex(0)
            self.color_picker.set_color("#000000")
            self.line_symbol_edit.clear()
            self.station_list_widget.clear()
            self.line_agency_list_widget.clear()
            self.station_list_label.setText("<b>駅</b>")
            self.inbound_direction_checkbox.setChecked(False)
            self.loop_line_combo.setCurrentIndex(0)
            self.line_name_edit.blockSignals(False)
            self.line_type_combo.blockSignals(False)
            self.line_symbol_edit.blockSignals(False)
            self.inbound_direction_checkbox.blockSignals(False)
            self.loop_line_combo.blockSignals(False)

    def _set_station_editing_enabled(self, enabled: bool):
        """駅情報編集フォームの有効/無効を切り替える"""
        self.station_editor_form_widget.setEnabled(enabled)
        # 信号を一時的にブロックし、クリア操作がデータ更新ハンドラを呼び出さないようにする
        self.station_name_edit.blockSignals(True)
        self.station_kana_edit.blockSignals(True)
        self.station_number_edit.blockSignals(True)
        self.operating_kilometers_spin.blockSignals(True)
        self.running_time_spin.blockSignals(True)
        self.station_initial_edit.blockSignals(True)
        self.station_code_edit.blockSignals(True)
        self.is_major_station_checkbox.blockSignals(True)
        self.is_signal_station_checkbox.blockSignals(True)
        self.show_arrival_time_checkbox.blockSignals(True)
        self.show_track_name_checkbox.blockSignals(True)
        self.show_track_allocation_chart_checkbox.blockSignals(True)
        self.latitude_spin.blockSignals(True)
        self.longitude_spin.blockSignals(True)
        self.inbound_track_combo.blockSignals(True)
        self.outbound_track_combo.blockSignals(True)

        if not enabled:
            self.station_id_edit.clear()
            self.station_name_edit.clear()
            self.station_kana_edit.clear()
            self.station_initial_edit.clear()
            self.station_code_edit.clear()
            self.is_major_station_checkbox.setChecked(False)
            self.is_signal_station_checkbox.setChecked(False)
            self.show_arrival_time_checkbox.setChecked(False)
            self.show_track_name_checkbox.setChecked(False)
            self.show_track_allocation_chart_checkbox.setChecked(False)
            self.latitude_spin.setValue(-90.000001)
            self.longitude_spin.setValue(-180.000000)
            self.station_number_edit.clear()
            self.operating_kilometers_spin.setValue(-0.1)
            self.running_time_spin.setValue(-1)
            self.inbound_track_combo.clear()
            self.outbound_track_combo.clear()

        self.station_name_edit.blockSignals(False)
        self.station_kana_edit.blockSignals(False)
        self.station_number_edit.blockSignals(False)
        self.operating_kilometers_spin.blockSignals(False)
        self.running_time_spin.blockSignals(False)
        self.station_initial_edit.blockSignals(False)
        self.station_code_edit.blockSignals(False)
        self.is_major_station_checkbox.blockSignals(False)
        self.is_signal_station_checkbox.blockSignals(False)
        self.show_arrival_time_checkbox.blockSignals(False)
        self.show_track_name_checkbox.blockSignals(False)
        self.show_track_allocation_chart_checkbox.blockSignals(False)
        self.latitude_spin.blockSignals(False)
        self.longitude_spin.blockSignals(False)
        self.inbound_track_combo.blockSignals(False)
        self.outbound_track_combo.blockSignals(False)

    def _populate_line_list(self):
        """プロジェクトに登録されている路線をリストに表示する"""
        self.line_list_widget.clear()
        for line_id in self.project.lines_order:
            line = self.project.lines[line_id]
            symbol = line.get("line_symbol") or ""
            name = self.project.get_localized_text(line.get("line_name"))
            color = line.get("line_color", "#333333")
            # 記号部分を路線の色で着色するHTML
            display_text = f"<b style='color: {color};'>[{symbol}]</b> {name}" if symbol else name

            item = QListWidgetItem(display_text)
            item.setData(Qt.UserRole, line_id)
            self.line_list_widget.addItem(item)

        # 路線が一つもない場合はプレースホルダーを表示
        if self.line_list_widget.count() > 0:
            self.right_stack.setCurrentWidget(self.right_panel_tabs)
        else:
            self.right_stack.setCurrentWidget(self.placeholder_widget)

    def _on_lines_reordered(self, parent, start, end, destination, row):
        """並び替えられたリストの状態をプロジェクトデータに反映する"""
        new_order = []
        for i in range(self.line_list_widget.count()):
            item = self.line_list_widget.item(i)
            new_order.append(item.data(Qt.UserRole))

        self.project.lines_order = new_order
        if hasattr(self.parent(), "set_modified"):
            self.parent().set_modified(True)

    def _on_stations_reordered(self, parent, start, end, destination, row):
        """並び替えられた駅リストの状態をプロジェクトデータに反映する"""
        if not self.current_selected_line_data:
            return

        # 現在の駅データ（辞書のリスト）を取得
        old_station_entries = self.current_selected_line_data.get("station_entries", [])
        # IDをキーにした辞書に変換して、既存の属性（駅ナンバリング等）を保持できるようにする
        station_map = {s["station_entry_id"]: s for s in old_station_entries if "station_entry_id" in s}

        new_station_entries = []
        for i in range(self.station_list_widget.count()):
            item = self.station_list_widget.item(i)
            eid = item.data(Qt.UserRole)
            if eid in station_map:
                new_station_entries.append(station_map[eid])

        self.current_selected_line_data["station_entries"] = new_station_entries
        if hasattr(self.parent(), "set_modified"):
            self.parent().set_modified(True)

    def _on_line_selected(self):
        """路線リストの選択が変更されたときに呼び出される"""
        selected_items = self.line_list_widget.selectedItems()
        if not selected_items:
            self.current_selected_line_id = None
            self.current_selected_line_data = None
            self._set_line_editing_enabled(False)
            return

        self.current_selected_line_id = selected_items[0].data(Qt.UserRole)
        if self.current_selected_line_id not in self.project.lines:
            self.current_selected_line_id = None
            self.current_selected_line_data = None
            self._set_line_editing_enabled(False)
            return

        self.current_selected_line_data = self.project.lines[self.current_selected_line_id]

        # UI更新中のシグナルをブロックして不要なデータ更新を防ぐ
        self.line_name_edit.blockSignals(True)
        self.line_type_combo.blockSignals(True)
        self.line_symbol_edit.blockSignals(True)
        self.inbound_direction_checkbox.blockSignals(True)
        self.loop_line_combo.blockSignals(True)

        self._set_line_editing_enabled(True)
        self.line_id_display.setText(self.current_selected_line_id)
        line_name = self.project.get_localized_text(self.current_selected_line_data.get("line_name"))
        self.line_name_edit.setText(line_name)
        self.line_station_group.setTitle(f"{line_name}に関連する駅情報")
        self._update_station_list_label(line_name)

        line_type = self.current_selected_line_data.get("line_type", "rail")
        idx_type = self.line_type_combo.findData(line_type)
        self.line_type_combo.setCurrentIndex(idx_type if idx_type >= 0 else 0)

        current_color = self.current_selected_line_data.get("line_color", "#333333")
        self.color_picker.set_color(current_color)

        self.line_symbol_edit.setText(self.current_selected_line_data.get("line_symbol") or "")
        self.inbound_direction_checkbox.setChecked(self.current_selected_line_data.get("inbound_direction_is_forward_direction", True))

        clockwise_val = self.current_selected_line_data.get("clockwise_is_inbound", None)
        idx_loop = self.loop_line_combo.findData(clockwise_val)
        self.loop_line_combo.setCurrentIndex(idx_loop if idx_loop >= 0 else 0)

        # 選択された路線に紐づく駅をリストに表示
        self._populate_station_list(self.current_selected_line_data)

        # 選択された路線の管轄事業者をリストに表示
        self._populate_line_agency_list(self.current_selected_line_data)

        # シグナルブロックを解除
        self.line_name_edit.blockSignals(False)
        self.line_type_combo.blockSignals(False)
        self.line_symbol_edit.blockSignals(False)
        self.inbound_direction_checkbox.blockSignals(False)
        self.loop_line_combo.blockSignals(False)

    def _on_line_name_changed(self, text: str):
        """路線名が変更されたときにプロジェクトデータを更新する"""
        line_id = self.line_id_display.text()
        line_data = self.project.lines.get(line_id)
        if line_data:
            self.project.set_localized_text(line_data, "line_name", text, lang=self.project.metadata.get("language", "ja"))
            self.line_station_group.setTitle(f"{text}に関連する駅情報")
            self._update_station_list_label(text)
            if hasattr(self.parent(), "set_modified"):
                self.parent().set_modified(True)
            # リストウィジェットの表示も更新
            selected_items = self.line_list_widget.selectedItems()
            if selected_items and selected_items[0].data(Qt.UserRole) == line_id:
                symbol = line_data.get("line_symbol") or ""
                name = self.project.get_localized_text(line_data.get("line_name"))
                color = line_data.get("line_color", "#333333")
                display_text = f"<b style='color: {color};'>[{symbol}]</b> {name}" if symbol else name
                selected_items[0].setText(display_text)

    def _on_line_type_changed(self, index: int):
        """路線の分類が変更されたときにプロジェクトデータを更新する"""
        line_id = self.line_id_display.text()
        line_data = self.project.lines.get(line_id)
        if line_data:
            line_data["line_type"] = self.line_type_combo.currentData()
            if hasattr(self.parent(), "set_modified"):
                self.parent().set_modified(True)

    def _on_line_symbol_changed(self, text: str):
        """路線記号が変更されたときにプロジェクトデータを更新する"""
        line_id = self.line_id_display.text()
        line_data = self.project.lines.get(line_id)
        if line_data:
            line_data["line_symbol"] = text if text else None
            if hasattr(self.parent(), "set_modified"):
                self.parent().set_modified(True)
            # リストウィジェットの表示も更新
            selected_items = self.line_list_widget.selectedItems()
            if selected_items and selected_items[0].data(Qt.UserRole) == line_id:
                symbol = line_data.get("line_symbol") or ""
                name = self.project.get_localized_text(line_data.get("line_name"))
                color = line_data.get("line_color", "#333333")
                display_text = f"<b style='color: {color};'>[{symbol}]</b> {name}" if symbol else name
                selected_items[0].setText(display_text)

    def _on_inbound_direction_changed(self, state: int):
        """編成の前位向きと列車の上り向きが一致するチェックボックスの状態が変更されたときにプロジェクトデータを更新する"""
        line_id = self.line_id_display.text()
        line_data = self.project.lines.get(line_id)
        if line_data:
            # state引数との比較よりもisChecked()を直接参照する方が確実
            line_data["inbound_direction_is_forward_direction"] = self.inbound_direction_checkbox.isChecked()
            if hasattr(self.parent(), "set_modified"):
                self.parent().set_modified(True)

    def _on_loop_line_changed(self, index: int):
        """環状路線の向き設定が変更されたときにプロジェクトデータを更新する"""
        line_id = self.line_id_display.text()
        line_data = self.project.lines.get(line_id)
        if line_data:
            line_data["clockwise_is_inbound"] = self.loop_line_combo.currentData()
            if hasattr(self.parent(), "set_modified"):
                self.parent().set_modified(True)

    def _on_line_color_changed(self, new_color_hex: str):
        """色が変更されたときにプロジェクトデータとリスト表示を更新する"""
        if self.current_selected_line_data:
            self.current_selected_line_data["line_color"] = new_color_hex

            # リスト側の色表示も更新する
            selected_items = self.line_list_widget.selectedItems()
            if selected_items:
                symbol = self.current_selected_line_data.get("line_symbol") or ""
                name = self.project.get_localized_text(self.current_selected_line_data.get("line_name"))
                display_text = f"<b style='color: {new_color_hex};'>[{symbol}]</b> {name}" if symbol else name
                selected_items[0].setText(display_text)

            if hasattr(self.parent(), "set_modified"):
                self.parent().set_modified(True)

    def _on_add_line(self):
        """路線の追加ダイアログを表示する"""
        dialog = AddLineDialog(self, self.project)
        if dialog.exec() == QDialog.Accepted:
            if dialog.new_line_radio.isChecked():
                # 新規作成モード
                line_id = dialog.id_edit.text().strip()
                line_name = dialog.name_edit.text().strip()

                # プロジェクトデータに新規路線を追加
                self.project.lines[line_id] = {
                    "line_id": line_id,
                    "line_name": {self.project.metadata.get("language", "ja"): line_name} if line_name else {},
                    "line_type": "rail",
                    "line_color": "#333333",
                    "line_symbol": None,
                    "inbound_direction_is_forward_direction": True,
                    "clockwise_is_inbound": None,
                    "station_entries": [],
                    "agency_ids": []
                }
                if "en" not in self.project.lines[line_id]["line_name"]:
                    self.project.lines[line_id]["line_name"]["en"] = id_to_en_name(line_id)
                self.project.lines_order.append(line_id)
            else:
                # インポートモード
                imported_project = dialog._imported_project
                checked_line_ids = dialog.get_checked_import_line_ids()
                self._import_lines_from_project(imported_project, checked_line_ids)

            # リスト表示を更新
            self._populate_line_list()

            # 変更フラグを立てる
            if hasattr(self.parent(), "set_modified"):
                self.parent().set_modified(True)
            # 新しく追加された路線を選択状態にする
            if self.line_list_widget.count() > 0:
                self.line_list_widget.setCurrentRow(self.line_list_widget.count() - 1)

    def _import_lines_from_project(self, imported_project: OptDiaProject, line_ids: list):
        """他のプロジェクトから指定された路線と駅データを現在のプロジェクトにインポートする"""
        existing_station_ids = set(self.project.stations.keys())

        for line_id in line_ids:
            src_line = imported_project.lines.get(line_id)
            if not src_line:
                continue

            # 路線に含まれる駅をインポート
            new_station_entries = []
            for entry in src_line.get("station_entries", []):
                src_station_id = entry.get("station_id")
                src_station_data = imported_project.stations.get(src_station_id)

                if src_station_id in existing_station_ids:
                    # 既存駅: station_entry のみ追加（発着番線IDが存在しない場合はNone）
                    current_station = self.project.stations.get(src_station_id, {})
                    current_track_ids = set(current_station.get("tracks", {}).keys())

                    inbound_track = entry.get("inbound_main_track")
                    outbound_track = entry.get("outbound_main_track")
                    # 現在の駅に存在しない発着番線IDはNoneとみなす
                    if inbound_track not in current_track_ids:
                        inbound_track = None
                    if outbound_track not in current_track_ids:
                        outbound_track = None

                    new_entry = {
                        "station_entry_id": generate_random_id(12),
                        "station_id": src_station_id,
                        "station_number": entry.get("station_number"),
                        "operating_kilometers": None,
                        "inbound_main_track": inbound_track,
                        "outbound_main_track": outbound_track,
                        "absolute_standard_running_time": entry.get("absolute_standard_running_time"),
                    }
                else:
                    # 新規駅: 駅データとstation_entryを追加
                    if src_station_data:
                        station_copy = copy.deepcopy(src_station_data)
                        # tracks を辞書+順序リスト形式に正規化
                        if "tracks" in station_copy and isinstance(station_copy["tracks"], list):
                            tracks_dict = {}
                            tracks_order = []
                            for t in station_copy["tracks"]:
                                tid = t.get("track_id")
                                if tid:
                                    tracks_dict[tid] = t
                                    tracks_order.append(tid)
                            station_copy["tracks"] = tracks_dict
                            station_copy["tracks_order"] = tracks_order
                        elif "tracks" not in station_copy:
                            station_copy["tracks"] = {}
                            station_copy["tracks_order"] = []
                        self.project.stations[src_station_id] = station_copy
                        existing_station_ids.add(src_station_id)

                    new_entry = {
                        "station_entry_id": generate_random_id(12),
                        "station_id": src_station_id,
                        "station_number": entry.get("station_number"),
                        "operating_kilometers": None,
                        "inbound_main_track": entry.get("inbound_main_track"),
                        "outbound_main_track": entry.get("outbound_main_track"),
                        "absolute_standard_running_time": entry.get("absolute_standard_running_time"),
                    }

                new_station_entries.append(new_entry)

            # 路線データをコピーしてプロジェクトに追加
            line_copy = copy.deepcopy(src_line)
            line_copy["station_entries"] = new_station_entries
            self.project.lines[line_id] = line_copy
            self.project.lines_order.append(line_id)

            # station_entry_to_station_id を更新
            for entry in new_station_entries:
                eid = entry.get("station_entry_id")
                sid = entry.get("station_id")
                if eid and sid:
                    self.project.station_entry_to_station_id[eid] = sid

    def _populate_station_list(self, line_data: dict):
        """選択された路線に紐づく駅をリストに表示する"""
        self.station_list_widget.clear()
        station_entries = line_data.get("station_entries", [])
        for station_item in station_entries:
            station_entry_id = station_item.get("station_entry_id")
            # QListWidgetItemの作成とIDの紐付け
            item = QListWidgetItem()
            item.setData(Qt.UserRole, station_entry_id)
            self.station_list_widget.addItem(item)
            # 表示文字列とスタイルの更新
            self._update_station_list_item_display(item, station_entry_id)

        # 駅の有無に応じて右側の表示を切り替え、あれば最初の駅を選択
        if self.station_list_widget.count() > 0:
            self.station_right_stack.setCurrentWidget(self.station_editor_form_widget)
            self.station_list_widget.setCurrentRow(0)
        else:
            self.station_right_stack.setCurrentWidget(self.station_empty_placeholder)
            self._set_station_editing_enabled(False)

    def _update_station_list_label(self, line_name: str):
        """駅リストのラベルを路線名に合わせて更新する（9文字以上の場合は切り詰め）"""
        if not line_name:
            self.station_list_label.setText("<b>駅</b>")
            return

        display_name = (line_name[:8] + "..") if len(line_name) >= 9 else line_name
        self.station_list_label.setText(f"<b>{display_name}の駅</b>")

    def _on_station_selected(self):
        """駅リストの選択が変更されたとき、右側のフォームを更新する"""
        selected_items = self.station_list_widget.selectedItems()
        if not selected_items or not self.current_selected_line_data:
            self._set_station_editing_enabled(False)
            return

        station_entry_id = selected_items[0].data(Qt.UserRole)
        line_station_item = next((s for s in self.current_selected_line_data.get("station_entries", []) if s.get("station_entry_id") == station_entry_id), None)
        if not line_station_item:
            self._set_station_editing_enabled(False)
            return

        station_id = line_station_item.get("station_id")
        station_data = self.project.stations.get(station_id)

        if not station_data:
            self._set_station_editing_enabled(False)
            return

        self._set_station_editing_enabled(True)

        self.station_id_edit.setText(station_id)

        # UI更新中のシグナルをブロック
        self.station_name_edit.blockSignals(True)
        self.station_kana_edit.blockSignals(True)
        self.station_number_edit.blockSignals(True)
        self.operating_kilometers_spin.blockSignals(True)
        self.running_time_spin.blockSignals(True)
        self.station_initial_edit.blockSignals(True)
        self.is_major_station_checkbox.blockSignals(True)
        self.is_signal_station_checkbox.blockSignals(True)
        self.show_arrival_time_checkbox.blockSignals(True)
        self.show_track_name_checkbox.blockSignals(True)
        self.show_track_allocation_chart_checkbox.blockSignals(True)
        self.latitude_spin.blockSignals(True)
        self.longitude_spin.blockSignals(True)

        self.station_name_edit.setText(self.project.get_localized_text(station_data.get("station_name")))
        self.station_kana_edit.setText(self.project.get_localized_text(station_data.get("station_name"), lang="ja-Hira", default=""))
        self.station_number_edit.setText(line_station_item.get("station_number") or "")
        km = line_station_item.get("operating_kilometers")
        self.operating_kilometers_spin.setValue(km if km is not None else -0.1)
        rt = line_station_item.get("absolute_standard_running_time")
        self.running_time_spin.setValue(rt if rt is not None else -1)

        lat = station_data.get("latitude")
        self.latitude_spin.setValue(lat if lat is not None else -90.000001)
        lon = station_data.get("longitude")
        self.longitude_spin.setValue(lon if lon is not None else -180.000000)

        # 発着番線コンボボックスの更新
        self.inbound_track_combo.blockSignals(True)
        self.outbound_track_combo.blockSignals(True)
        self.inbound_track_combo.clear()
        self.outbound_track_combo.clear()
        self.inbound_track_combo.addItem("未設定", None)
        self.outbound_track_combo.addItem("未設定", None)

        tracks = station_data.get("tracks", {})
        tracks_order = station_data.get("tracks_order", [])
        for tid in tracks_order:
            t_data = tracks.get(tid)
            if t_data:
                t_name = self.project.get_localized_text(t_data.get("track_name"), default=tid)
                self.inbound_track_combo.addItem(t_name, tid)
                self.outbound_track_combo.addItem(t_name, tid)

        # 保存されている値を設定
        idx_in = self.inbound_track_combo.findData(line_station_item.get("inbound_main_track"))
        self.inbound_track_combo.setCurrentIndex(idx_in if idx_in >= 0 else 0)
        idx_out = self.outbound_track_combo.findData(line_station_item.get("outbound_main_track"))
        self.outbound_track_combo.setCurrentIndex(idx_out if idx_out >= 0 else 0)

        self.inbound_track_combo.blockSignals(False)
        self.outbound_track_combo.blockSignals(False)

        self.station_initial_edit.setText(self.project.get_localized_text(station_data.get("station_short_name")))
        self.station_code_edit.setText(station_data.get("station_code", "") or "")
        self.is_major_station_checkbox.setChecked(station_data.get("is_major_station", False))
        self.is_signal_station_checkbox.setChecked(station_data.get("is_signal_station", False))
        self.show_arrival_time_checkbox.setChecked(station_data.get("show_arrival_time", False))
        self.show_track_name_checkbox.setChecked(station_data.get("show_track_name", False))
        self.show_track_allocation_chart_checkbox.setChecked(station_data.get("show_track_allocation_chart", False))

        self._populate_track_list(station_data)

        self.station_name_edit.blockSignals(False)
        self.station_kana_edit.blockSignals(False)
        self.station_number_edit.blockSignals(False)
        self.operating_kilometers_spin.blockSignals(False)
        self.running_time_spin.blockSignals(False)
        self.station_initial_edit.blockSignals(False)
        self.station_code_edit.blockSignals(False)
        self.is_major_station_checkbox.blockSignals(False)
        self.is_signal_station_checkbox.blockSignals(False)
        self.show_arrival_time_checkbox.blockSignals(False)
        self.show_track_name_checkbox.blockSignals(False)
        self.show_track_allocation_chart_checkbox.blockSignals(False)
        self.latitude_spin.blockSignals(False)
        self.longitude_spin.blockSignals(False)

    def _on_station_initial_editing_finished(self):
        # _on_station_base_info_changed が呼ばれるため、ここでは modified フラグは立てない
        # (textChanged で既にフラグが立つか、editingFinished で再度立つため)
        """駅の1文字表記入力欄のフォーカスが外れたときに、2文字目以降を削除する"""
        text = self.station_initial_edit.text()
        if len(text) > 1:
            self.station_initial_edit.setText(text[0])
        # textChangedシグナルが発火するので、別途_on_station_base_info_changedを呼ぶ必要はない


    def _on_station_base_info_changed(self):
        """駅の基本情報が変更されたとき、プロジェクトデータを更新する"""
        station_id = self.station_id_edit.text()
        if not station_id: return
        station_data = self.project.stations.get(station_id)
        if not station_data: return

        self.project.set_localized_text(station_data, "station_name", self.station_name_edit.text(), lang=self.project.metadata.get("language", "ja"))
        self.project.set_localized_text(station_data, "station_name", self.station_kana_edit.text(), lang="ja-Hira")

        initial_text = self.station_initial_edit.text().strip()
        if initial_text:
            self.project.set_localized_text(station_data, "station_short_name", initial_text, lang=self.project.metadata.get("language", "ja"))
        else:
            station_data["station_short_name"] = None
        code_text = self.station_code_edit.text().strip()
        station_data["station_code"] = code_text if code_text else None
        station_data["is_major_station"] = self.is_major_station_checkbox.isChecked()
        station_data["is_signal_station"] = self.is_signal_station_checkbox.isChecked()
        station_data["show_arrival_time"] = self.show_arrival_time_checkbox.isChecked()
        station_data["show_track_name"] = self.show_track_name_checkbox.isChecked()
        station_data["show_track_allocation_chart"] = self.show_track_allocation_chart_checkbox.isChecked()

        lat_val = self.latitude_spin.value()
        station_data["latitude"] = lat_val if lat_val != -90.000001 else None
        lon_val = self.longitude_spin.value()
        station_data["longitude"] = lon_val if lon_val != -180.000000 else None

        # リストの表示更新は、該当する項目が選択されている場合のみ行う
        selected_items = self.station_list_widget.selectedItems()
        if selected_items:
            station_entry_id = selected_items[0].data(Qt.UserRole)
            self._update_station_list_item_display(selected_items[0], station_entry_id)

        if hasattr(self.parent(), "set_modified"):
            self.parent().set_modified(True)

    def _on_is_signal_station_changed(self, state: int):
        """「信号場」チェックボックスの状態が変更されたとき、確認ダイアログを表示してからプロジェクトデータを更新する"""
        is_checked = self.is_signal_station_checkbox.isChecked()
        # チェックを行う操作（通常駅 → 信号場）のときだけ確認を行う
        if is_checked:
            station_id = self.station_id_edit.text()
            station_data = self.project.stations.get(station_id) if station_id else None
            if station_data:
                tracks = station_data.get("tracks", {})
                tracks_order = station_data.get("tracks_order", [])
                has_any_track = len(tracks_order) > 0
                if has_any_track:
                    reply = QMessageBox.question(
                        self,
                        "確認",
                        "この駅の発着番線を全て旅客の乗降が不可能として設定しますか？",
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                        QMessageBox.StandardButton.No
                    )
                    if reply == QMessageBox.StandardButton.Yes:
                        for tid in tracks_order:
                            track = tracks.get(tid)
                            if track is not None:
                                track["available_for_passengers"] = False
                        self._populate_track_list(station_data)
        self._on_station_base_info_changed()

    def _on_line_station_info_changed(self):
        """特定の路線に関連する駅情報が変更されたとき、プロジェクトデータを更新する"""
        selected_items = self.station_list_widget.selectedItems()
        if not selected_items or not self.current_selected_line_data: return
        station_entry_id = selected_items[0].data(Qt.UserRole)

        line_station_item = next((s for s in self.current_selected_line_data.get("station_entries", [])
                                  if s.get("station_entry_id") == station_entry_id), None)
        if not line_station_item: return

        num = self.station_number_edit.text().strip()
        line_station_item["station_number"] = num if num else None

        km_val = self.operating_kilometers_spin.value()
        line_station_item["operating_kilometers"] = km_val if km_val != -0.1 else None

        val = self.running_time_spin.value()
        line_station_item["absolute_standard_running_time"] = val if val != -1 else None

        line_station_item["inbound_main_track"] = self.inbound_track_combo.currentData()
        line_station_item["outbound_main_track"] = self.outbound_track_combo.currentData()

        self._update_station_list_item_display(selected_items[0], station_entry_id)

        if hasattr(self.parent(), "set_modified"):
            self.parent().set_modified(True)

    def _populate_track_list(self, station_data: dict):
        """駅の発着番線リストを表示する"""
        self.track_list_widget.clear()
        tracks = station_data.get("tracks", {})
        tracks_order = station_data.get("tracks_order", [])
        for tid in tracks_order:
            track = tracks.get(tid)
            if track:
                track_name = self.project.get_localized_text(track.get("track_name"), default=tid)
                short_name = self.project.get_localized_text(track.get("track_short_name"))
                display_name = f"{track_name} ({short_name})" if short_name else track_name
                item = QListWidgetItem(display_name)
                item.setData(Qt.UserRole, tid)
                # available_for_passengers が False の発着番線は灰色文字で表示
                if not track.get("available_for_passengers", True):
                    item.setForeground(QColor("#999999"))
                self.track_list_widget.addItem(item)

    def _on_add_track(self):
        """発着番線の追加ダイアログを表示し、プロジェクトデータに反映する"""
        station_id = self.station_id_edit.text()
        if not station_id:
            return
        station_data = self.project.stations.get(station_id)
        if not station_data:
            return

        dialog = AddTrackDialog(self, station_data)
        if dialog.exec() == QDialog.Accepted:
            track_id = dialog.id_edit.text().strip()
            track_name = dialog.number_edit.text().strip()
            track_short_name = dialog.short_number_edit.text().strip()

            if "tracks" not in station_data: station_data["tracks"] = {}
            if "tracks_order" not in station_data: station_data["tracks_order"] = []

            station_data["tracks"][track_id] = {
                "track_id": track_id,
                "track_name": {self.project.metadata.get("language", "ja"): track_name} if track_name else {},
                "track_short_name": {self.project.metadata.get("language", "ja"): track_short_name} if track_short_name else {},
                "available_for_passengers": dialog.available_for_passengers_checkbox.isChecked()
            }
            if "en" not in station_data["tracks"][track_id]["track_name"]:
                station_data["tracks"][track_id]["track_name"]["en"] = id_to_en_name(track_id)
            if "en" not in station_data["tracks"][track_id]["track_short_name"]:
                station_data["tracks"][track_id]["track_short_name"]["en"] = id_to_en_name(track_id)
            station_data["tracks_order"].append(track_id)

            self._populate_track_list(station_data)
            self._on_station_selected()
            if hasattr(self.parent(), "set_modified"):
                self.parent().set_modified(True)

    def _on_edit_track(self):
        """選択中の発着番線の情報を編集するダイアログを表示する"""
        selected_items = self.track_list_widget.selectedItems()
        if not selected_items:
            return

        track_id = selected_items[0].data(Qt.UserRole)
        station_id = self.station_id_edit.text()
        station_data = self.project.stations.get(station_id)
        if not station_data:
            return

        track_data = station_data.get("tracks", {}).get(track_id)
        if not track_data:
            return

        dialog = EditTrackDialog(self, track_id,
                                 self.project.get_localized_text(track_data.get("track_name")),
                                 self.project.get_localized_text(track_data.get("track_short_name")),
                                 track_data.get("available_for_passengers", True))
        if dialog.exec() == QDialog.Accepted:
            self.project.set_localized_text(track_data, "track_name", dialog.number_edit.text().strip(), lang=self.project.metadata.get("language", "ja"))
            self.project.set_localized_text(track_data, "track_short_name", dialog.short_number_edit.text().strip(), lang=self.project.metadata.get("language", "ja"))
            track_data["available_for_passengers"] = dialog.available_for_passengers_checkbox.isChecked()

            self._populate_track_list(station_data)
            self._on_station_selected()

            # 編集していた項目を再選択する
            for i in range(self.track_list_widget.count()):
                if self.track_list_widget.item(i).data(Qt.UserRole) == track_id:
                    self.track_list_widget.setCurrentRow(i)
                    break

            if hasattr(self.parent(), "set_modified"):
                self.parent().set_modified(True)

    def _on_line_list_context_menu(self, pos):
        """路線リストを右クリックしたときにコンテキストメニューを表示する"""
        item = self.line_list_widget.itemAt(pos)
        if item is None:
            return
        line_id = item.data(Qt.UserRole)
        menu = QMenu(self)
        delete_action = menu.addAction("この路線を削除")
        action = menu.exec(self.line_list_widget.viewport().mapToGlobal(pos))
        if action == delete_action:
            self._delete_line(line_id)

    def _on_delete_line(self):
        """現在選択中の路線を削除する（削除ボタン用）"""
        if self.current_selected_line_id:
            self._delete_line(self.current_selected_line_id)

    def _delete_line(self, line_id: str):
        """指定された路線IDの路線を削除し、関連する運行系統や列車データ、孤立駅をクリーンアップする"""
        if not line_id or line_id not in self.project.lines:
            return

        reply = QMessageBox.question(
            self,
            "路線の削除",
            "この路線を削除しますか？\n"
            "この路線を削除すると、時刻表からはこの路線内の発着時刻が全て削除され、"
            "この路線のみに登録されている駅の情報も失われます。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        # 1. 削除対象の路線に含まれていた駅を特定（後で孤立駅チェックに使用）
        line_data = self.project.lines[line_id]
        stations_in_line = [s["station_id"] for s in line_data.get("station_entries", [])]

        # 2. 全ての運行系統の区間設定（line_segments）から削除対象路線を削除
        for route in self.project.routes.values():
            if "line_segments" in route:
                route["line_segments"] = [seg for seg in route["line_segments"] if seg.get("line_id") != line_id]

        # 3. 全ての列車の経由駅情報（stops）から削除対象路線のデータを削除
        for route in self.project.routes.values():
            # 運行系統から削除された線区の segment_id 一覧を事前に取得
            valid_segment_ids = {seg["segment_id"] for seg in route.get("line_segments", []) if "segment_id" in seg}
            for train_key in ["inbound_trains", "outbound_trains"]:
                trains_dict = route.get(train_key, {})
                for train in trains_dict.values():
                    if "stops" in train:
                        train["stops"] = [stop for stop in train["stops"] if stop.get("segment_id") in valid_segment_ids]

        # 4. プロジェクトの路線データ本体から削除
        del self.project.lines[line_id]
        if line_id in self.project.lines_order:
            self.project.lines_order.remove(line_id)

        # 5. 他の路線で使用されていない駅をプロジェクトの駅情報から削除
        for sid in stations_in_line:
            is_used_elsewhere = False
            for other_line in self.project.lines.values():
                if any(s.get("station_id") == sid for s in other_line.get("station_entries", [])):
                    is_used_elsewhere = True
                    break

            if not is_used_elsewhere and sid in self.project.stations:
                del self.project.stations[sid]

        # 6. UIの更新
        if self.current_selected_line_id == line_id:
            self.current_selected_line_id = None
            self.current_selected_line_data = None
        self._populate_line_list()

        if hasattr(self.parent(), "set_modified"):
            self.parent().set_modified(True)

    def _on_calc_running_time(self):
        """この路線の基準運転時分を入力済み時刻表から自動算出してstation_entriesに反映する"""
        if not self.current_selected_line_id:
            return

        line_id = self.current_selected_line_id
        line_data = self.project.lines.get(line_id)
        if not line_data:
            return

        line_name = self.project.get_localized_text(line_data.get("line_name"), default=line_id)
        station_entries = line_data.get("station_entries", [])
        n = len(station_entries)

        if n == 0:
            QMessageBox.critical(self, "エラー", "基準運転時分を計算すべき駅が登録されていません")
            return

        # 確認ダイアログ
        reply = QMessageBox.question(
            self,
            "確認",
            f"{line_name}の各駅の起点からの基準運転時分を計算しますか？\n既に入力されている値は上書きされます。",
            QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel
        )
        if reply != QMessageBox.StandardButton.Ok:
            return

        station_ids = [s["station_id"] for s in station_entries]

        # この路線に属するsegment_idの集合を収集
        line_segment_ids = set()
        for route in self.project.routes.values():
            for seg in route.get("line_segments", []):
                if seg.get("line_id") == line_id and seg.get("segment_id"):
                    line_segment_ids.add(seg["segment_id"])

        # 全運行系統のマスター列車を収集
        all_trains = []
        for route in self.project.routes.values():
            for key in ["inbound_trains", "outbound_trains"]:
                all_trains.extend(route.get(key, {}).values())

        def parse_time(s):
            """hh:mm:ss 形式(hh>=24可)の時刻文字列を秒数に変換する"""
            if not s:
                return None
            try:
                h, m, sec = s.split(":")
                return int(h) * 3600 + int(m) * 60 + int(sec)
            except Exception:
                return None

        def get_times_forward(a_id, b_id):
            """
            この路線の区間内で、stopsの順序でaが先にbが後に現れる列車の
            移動時間(秒)リストを返す。両駅とも停車(stop_type != 0)が条件。
            移動時間 > 0 のもののみ返す。
            """
            times = []
            for train in all_trains:
                stops = [s for s in train.get("stops", [])
                         if s.get("segment_id") in line_segment_ids]
                last_a_stop = None
                for stop in stops:
                    sid = self.project.station_entry_to_station_id.get(stop.get("station_entry_id"))
                    st = stop.get("stop_type", 0)
                    if sid == a_id and st != 0:
                        last_a_stop = stop
                    elif sid == b_id and st != 0 and last_a_stop is not None:
                        # dep_a: 発車時刻優先、なければ到着時刻
                        dep_a = (parse_time(last_a_stop.get("departure_time"))
                                 or parse_time(last_a_stop.get("arrival_time")))
                        # arr_b: 到着時刻優先、なければ発車時刻
                        arr_b = (parse_time(stop.get("arrival_time"))
                                 or parse_time(stop.get("departure_time")))
                        if dep_a is not None and arr_b is not None:
                            tt = arr_b - dep_a
                            if tt > 0:
                                times.append(tt)
                        last_a_stop = None
            return times

        def min_fwd(a_id, b_id):
            """a→b方向の最小移動時間。なければNone。"""
            t = get_times_forward(a_id, b_id)
            return min(t) if t else None

        def any_stop_both(a_id, b_id):
            """いずれかの方向でa・b両方に停車する列車が存在するか確認する"""
            return bool(get_times_forward(a_id, b_id)
                        or get_times_forward(b_id, a_id))

        def min_either(a_id, b_id):
            """a↔b間の最小移動時間(両方向の中での最小)。なければNone。"""
            t = get_times_forward(a_id, b_id) + get_times_forward(b_id, a_id)
            return min(t) if t else None

        def direct_pair_time(i):
            """
            隣接駅ペア(i, i+1)の駅間基準運転時分を直接計算する。
            両方向の最小時間の平均を四捨五入して返す。計算不能な場合はNone。
            """
            A, B = station_ids[i], station_ids[i + 1]
            fwd_t = get_times_forward(A, B)
            rev_t = get_times_forward(B, A)
            mins = []
            if fwd_t:
                mins.append(min(fwd_t))
            if rev_t:
                mins.append(min(rev_t))
            return round(sum(mins) / len(mins)) if mins else None

        # 第1パス: 隣接駅ペアごとの駅間基準運転時分を直接計算
        inter_times = [direct_pair_time(i) for i in range(n - 1)]

        # 第2パス: Noneのペアにフォールバック処理を適用
        for i in range(n - 1):
            if inter_times[i] is not None:
                continue

            A = station_ids[i]
            B = station_ids[i + 1]
            C = station_ids[i - 1] if i > 0 else None
            D = station_ids[i + 2] if i + 2 < n else None
            result = None

            # アプローチ1: C→B の最小時間 − C→A の最小時間 = A→B (CはAの前の駅)
            if C is not None and any_stop_both(C, A):
                min_cb = min_fwd(C, B)
                min_ca = min_fwd(C, A)
                if min_cb is not None and min_ca is not None:
                    result = round(min_cb - min_ca)

            # アプローチ2: A→D の最小時間 − B→D の最小時間 = A→B (DはBの後の駅)
            if result is None and D is not None and any_stop_both(B, D):
                min_ad = min_fwd(A, D)
                min_bd = min_fwd(B, D)
                if min_ad is not None and min_bd is not None:
                    result = round(min_ad - min_bd)

            # アプローチ3: C→B の最小時間 ÷ 2 を C→A 及び A→B の駅間基準運転時分とする
            if result is None and C is not None:
                min_cb = min_either(C, B)
                if min_cb is not None:
                    half = round(min_cb / 2)
                    # C→A (pair i-1) が未計算の場合のみ上書きする
                    if inter_times[i - 1] is None:
                        inter_times[i - 1] = half
                    result = half

            # アプローチ4: A→D の最小時間 ÷ 2 を A→B 及び B→D の駅間基準運転時分とする
            if result is None and D is not None:
                min_ad = min_either(A, D)
                if min_ad is not None:
                    half = round(min_ad / 2)
                    result = half
                    # B→D (pair i+1) が未計算の場合のみ上書きする
                    if i + 1 < n - 1 and inter_times[i + 1] is None:
                        inter_times[i + 1] = half

            if result is None:
                QMessageBox.critical(
                    self, "エラー",
                    "基準運転時分の算出に必要な時刻が入力されていない区間が存在します"
                )
                return

            inter_times[i] = result

        # 各駅の absolute_standard_running_time を更新
        # 起点駅(最初の駅)は 0
        station_entries[0]["absolute_standard_running_time"] = 0
        cumulative = 0
        for i in range(1, n):
            cumulative += inter_times[i - 1]
            station_entries[i]["absolute_standard_running_time"] = cumulative

        if hasattr(self.parent(), "set_modified"):
            self.parent().set_modified(True)

        # 駅選択中であればフォームの表示を更新する
        self._on_station_selected()

        QMessageBox.information(self, "情報", "基準運転時分の計算が完了しました。")

    def _on_station_list_context_menu(self, pos):
        """駅リストを右クリックしたときにコンテキストメニューを表示する"""
        item = self.station_list_widget.itemAt(pos)
        if item is None:
            return
        station_entry_id = item.data(Qt.UserRole)
        menu = QMenu(self)
        duplicate_action = menu.addAction("同じ駅を挿入")
        delete_action = menu.addAction("この駅を削除")
        action = menu.exec(self.station_list_widget.viewport().mapToGlobal(pos))
        if action == duplicate_action:
            self._on_duplicate_station_entry(station_entry_id)
        elif action == delete_action:
            self._delete_station(station_entry_id)

    def _on_duplicate_station_entry(self, station_entry_id: str):
        """指定されたstation_entry_idに対応するoptdia_line_station_entryを複製する（station_entry_idのみ新規生成）"""
        if not self.current_selected_line_data:
            return

        station_entries = self.current_selected_line_data.get("station_entries", [])
        source_entry = next((s for s in station_entries if s.get("station_entry_id") == station_entry_id), None)
        if not source_entry:
            return

        # 元のエントリをディープコピーし、station_entry_idのみ新しく生成する
        new_entry = copy.deepcopy(source_entry)
        new_entry_id = generate_random_id(12)
        new_entry["station_entry_id"] = new_entry_id

        # 複製元エントリの直後に挿入する
        insert_index = next((i for i, s in enumerate(station_entries) if s.get("station_entry_id") == station_entry_id), len(station_entries) - 1)
        station_entries.insert(insert_index + 1, new_entry)

        # station_entry_to_station_id を更新
        if hasattr(self.project, "station_entry_to_station_id"):
            self.project.station_entry_to_station_id[new_entry_id] = new_entry.get("station_id", "")

        # UIの更新
        self._populate_station_list(self.current_selected_line_data)

        # 複製された駅を選択状態にする
        for i in range(self.station_list_widget.count()):
            if self.station_list_widget.item(i).data(Qt.UserRole) == new_entry_id:
                self.station_list_widget.setCurrentRow(i)
                break

        if hasattr(self.parent(), "set_modified"):
            self.parent().set_modified(True)

    def _on_delete_station(self):
        """現在選択中の駅を削除する（削除ボタン用）"""
        if not self.current_selected_line_id or not self.current_selected_line_data:
            return

        selected_items = self.station_list_widget.selectedItems()
        if not selected_items:
            return

        station_entry_id = selected_items[0].data(Qt.UserRole)
        self._delete_station(station_entry_id)

    def _delete_station(self, station_entry_id: str):
        """指定されたstation_entry_idに対応するoptdia_line_station_entryを削除し、必要に応じてプロジェクト全体から削除する"""
        if not self.current_selected_line_id or not self.current_selected_line_data:
            return

        line_station_item = next((s for s in self.current_selected_line_data.get("station_entries", [])
                                  if s.get("station_entry_id") == station_entry_id), None)
        if not line_station_item:
            return
        station_id = line_station_item.get("station_id")
        station_data = self.project.stations.get(station_id)
        if not station_data:
            return

        line_name = self.project.get_localized_text(self.current_selected_line_data.get("line_name"), default=self.current_selected_line_id)

        # 1. 運行系統の制約チェック
        # 全ての運行系統を走査し、編集中の路線の部分区間の始点・終点になっていないか確認
        for route in self.project.routes.values():
            for seg in route.get("line_segments", []):
                if seg.get("line_id") == self.current_selected_line_id:
                    start_val = seg.get("start_station_entry", seg.get("start_station"))
                    end_val = seg.get("end_station_entry", seg.get("end_station"))
                    if start_val == station_entry_id or end_val == station_entry_id:
                        QMessageBox.warning(
                            self,
                            "エラー",
                            "この駅は運行系統で部分区間の始点または終点として設定されているため削除できません"
                        )
                        return

        # 2. 路線からの削除確認
        reply = QMessageBox.question(
            self,
            "駅の削除",
            f"「{line_name}」からこの駅を削除しますか？\n"
            "駅を削除すると、時刻表の列車に設定されているこの駅の発着時刻も削除されます。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        # 3. 孤立駅（他路線・他エントリでの利用有無）のチェック
        other_using = False
        for lid, line in self.project.lines.items():
            for s in line.get("station_entries", []):
                if s.get("station_entry_id") != station_entry_id and s.get("station_id") == station_id:
                    other_using = True
                    break
            if other_using:
                break

        if not other_using:
            reply = QMessageBox.question(
                self,
                "確認",
                f"この駅は「{line_name}」以外の路線には登録されていません。このまま削除を実行すると駅情報は全て失われます。\n"
                "よろしいですか？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No
            )
            if reply != QMessageBox.StandardButton.Yes:
                return

        # 4. 実際の削除処理
        # A. 路線情報の駅リストから削除
        self.current_selected_line_data["station_entries"] = [
            s for s in self.current_selected_line_data.get("station_entries", [])
            if s.get("station_entry_id") != station_entry_id
        ]
        if hasattr(self.project, "station_entry_to_station_id") and station_entry_id in self.project.station_entry_to_station_id:
            del self.project.station_entry_to_station_id[station_entry_id]

        # B. 全ての列車の発着情報を検査し、削除対象の駅エントリーの経由駅データを削除
        for route in self.project.routes.values():
            for train_key in ["inbound_trains", "outbound_trains"]:
                trains_dict = route.get(train_key, {})
                for train in trains_dict.values():
                    if "stops" in train:
                        train["stops"] = [
                            stop for stop in train["stops"]
                            if stop.get("station_entry_id") != station_entry_id
                        ]

        # C. 他の路線で使用されていない場合は、プロジェクト全体の駅情報からも削除
        if not other_using:
            if station_id in self.project.stations:
                del self.project.stations[station_id]

        # 5. UIの更新
        self._populate_station_list(self.current_selected_line_data)

        if hasattr(self.parent(), "set_modified"):
            self.parent().set_modified(True)

    def _on_delete_track(self):
        """選択中の発着番線を削除する"""
        selected_items = self.track_list_widget.selectedItems()
        if not selected_items:
            return

        track_id = selected_items[0].data(Qt.UserRole)
        station_id = self.station_id_edit.text()
        station_data = self.project.stations.get(station_id)
        if not station_data:
            return

        reply = QMessageBox.question(
            self,
            "発着番線の削除",
            "この駅から選択中の発着番線を削除しますか？\n"
            "発着番線を削除すると、時刻表の列車に設定されているこの発着番線の情報も失われます。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )

        if reply == QMessageBox.StandardButton.Yes:
            # 1. プロジェクトデータ（駅情報）から削除
            if "tracks" in station_data and track_id in station_data["tracks"]:
                del station_data["tracks"][track_id]
            if "tracks_order" in station_data and track_id in station_data["tracks_order"]:
                station_data["tracks_order"].remove(track_id)

            # 2. 全ての列車の発着情報を検査し、削除した番線設定を解除
            entry_ids_for_station = {
                entry.get("station_entry_id")
                for line in self.project.lines.values()
                for entry in line.get("station_entries", [])
                if entry.get("station_id") == station_id
            }
            for route in self.project.routes.values():
                for train_key in ["inbound_trains", "outbound_trains"]:
                    trains_dict = route.get(train_key, {})
                    for train in trains_dict.values():
                        for stop in train.get("stops", []):
                            eid = stop.get("station_entry_id")
                            sid = stop.get("station_id")
                            if (eid in entry_ids_for_station or sid == station_id) and stop.get("track_id") == track_id:
                                stop["track_id"] = None

            # UIの更新
            self._populate_track_list(station_data)
            self._on_station_selected()

            if hasattr(self.parent(), "set_modified"):
                self.parent().set_modified(True)

    def _on_tracks_reordered(self, parent, start, end, destination, row):
        """並び替えられた発着番線リストの状態をプロジェクトデータに反映する"""
        station_id = self.station_id_edit.text()
        if not station_id:
            return
        station_data = self.project.stations.get(station_id)
        if not station_data:
            return

        new_tracks_order = []
        for i in range(self.track_list_widget.count()):
            item = self.track_list_widget.item(i)
            tid = item.data(Qt.UserRole)
            new_tracks_order.append(tid)

        station_data["tracks_order"] = new_tracks_order
        self._on_station_selected()

        if hasattr(self.parent(), "set_modified"):
            self.parent().set_modified(True)


    def _update_station_list_item_display(self, item, station_entry_id):
        """駅リストの表示文字列とスタイルを最新の状態に更新する"""
        if not self.current_selected_line_data: return
        line_station_item = next((s for s in self.current_selected_line_data.get("station_entries", [])
                                  if s.get("station_entry_id") == station_entry_id), None)
        if not line_station_item: return
        station_id = line_station_item.get("station_id")
        station_data = self.project.stations.get(station_id)
        if not station_data: return

        name = self.project.get_localized_text(station_data.get("station_name"), default=station_id)
        number = line_station_item.get("station_number")
        item.setText(f"[{number}] {name}" if number else name)

        # スタイルの設定
        is_major = station_data.get("is_major_station", False)
        is_signal = station_data.get("is_signal_station", False)

        font = item.font()
        if is_signal:
            # 信号場は灰色、太字解除
            item.setForeground(QColor("#999999"))
            font.setBold(False)
        elif is_major:
            # 主要駅は太字、文字色はデフォルト
            item.setForeground(Qt.black)
            font.setBold(True)
        else:
            # それ以外は標準
            item.setForeground(Qt.black)
            font.setBold(False)
        item.setFont(font)

    def _on_add_station(self):
        """駅の追加ダイアログを表示し、プロジェクトデータに反映する"""
        if not self.current_selected_line_id:
            return

        dialog = AddStationDialog(self, self.project)
        if dialog.exec() == QDialog.Accepted:
            if dialog.new_station_radio.isChecked():
                # 新規駅の作成
                station_id = dialog.station_id_edit.text().strip()
                station_name = dialog.station_name_edit.text().strip()

                self.project.stations[station_id] = {
                    "station_id": station_id,
                    "station_name": {self.project.metadata.get("language", "ja"): station_name, "ja-Hira": dialog.station_name_kana_edit.text().strip()} if station_name else {"ja-Hira": dialog.station_name_kana_edit.text().strip()}, # 駅名, 駅名(かな)
                    "station_short_name": None,
                    "station_code": None,
                    "is_major_station": False,
                    "is_signal_station": False,
                    "show_arrival_time": False,
                    "show_track_name": False,
                    "show_track_allocation_chart": False,
                    "latitude": None,
                    "longitude": None,
                    "tracks": {},
                    "tracks_order": []
                }
                if "en" not in self.project.stations[station_id]["station_name"]:
                    self.project.stations[station_id]["station_name"]["en"] = id_to_en_name(station_id)

                # 発着番線の自動追加
                if dialog.auto_track_checkbox.isChecked():
                    start = dialog.track_start_spin.value()
                    end = dialog.track_end_spin.value()
                    suffix = dialog.track_suffix_edit.text()
                    if start <= end:
                        for i in range(start, end + 1):
                            tid = str(i)
                            self.project.stations[station_id]["tracks"][tid] = {
                                "track_id": tid,
                                "track_name": {self.project.metadata.get("language", "ja"): f"{i}{suffix}"},
                                "track_short_name": {self.project.metadata.get("language", "ja"): str(i)},
                                "available_for_passengers": True
                            }
                            if "en" not in self.project.stations[station_id]["tracks"][tid]["track_name"]:
                                self.project.stations[station_id]["tracks"][tid]["track_name"]["en"] = id_to_en_name(tid)
                            if "en" not in self.project.stations[station_id]["tracks"][tid]["track_short_name"]:
                                self.project.stations[station_id]["tracks"][tid]["track_short_name"]["en"] = id_to_en_name(tid)
                            self.project.stations[station_id]["tracks_order"].append(tid)

                new_station_id = station_id
            else:
                # 既存駅の参照
                new_station_id = dialog.station_combo.currentData()

            # 発着番線情報の自動設定（プロジェクトデータ上での並び順に従い、最初を下り、最後を上り本線とする）
            inbound_main = None
            outbound_main = None
            st_data = self.project.stations.get(new_station_id)
            if st_data and "tracks_order" in st_data and st_data["tracks_order"]:
                tids = st_data["tracks_order"]
                if tids:
                    outbound_main = tids[0]
                    inbound_main = tids[-1]

            # 選択中の路線の駅リストに追加
            station_entries = self.current_selected_line_data.get("station_entries", [])

            station_entry_id = generate_random_id(12)
            station_entries.append({
                "station_entry_id": station_entry_id,
                "station_id": new_station_id,
                "station_number": None,
                "operating_kilometers": None,
                "inbound_main_track": inbound_main,
                "outbound_main_track": outbound_main,
                "absolute_standard_running_time": None
            })
            if hasattr(self.project, "station_entry_to_station_id"):
                self.project.station_entry_to_station_id[station_entry_id] = new_station_id
            self.current_selected_line_data["station_entries"] = station_entries

            # UI更新
            self._populate_station_list(self.current_selected_line_data)

            # 新しく追加された駅を選択状態にする
            for i in range(self.station_list_widget.count()):
                if self.station_list_widget.item(i).data(Qt.UserRole) == station_entry_id:
                    self.station_list_widget.setCurrentRow(i)
                    break

            if hasattr(self.parent(), "set_modified"):
                self.parent().set_modified(True)

    def _on_track_list_context_menu(self, pos):
        """発着番線リストで項目を右クリックしたときにコンテキストメニューを表示する"""
        item = self.track_list_widget.itemAt(pos)
        if item is None:
            return

        self.track_list_widget.setCurrentItem(item)

        menu = QMenu(self)
        edit_action = menu.addAction("この発着番線を編集")
        delete_action = menu.addAction("この発着番線を削除")

        action = menu.exec(self.track_list_widget.viewport().mapToGlobal(pos))
        if action == edit_action:
            self._on_edit_track()
        elif action == delete_action:
            self._on_delete_track()

    def _populate_line_agency_list(self, line_data: dict):
        """選択中の路線を管轄する事業者のリストを表示する"""
        self.line_agency_list_widget.clear()
        if not line_data:
            return

        agency_ids = line_data.get("agency_ids", [])
        for aid in agency_ids:
            agency = self.project.agencies.get(aid, {})
            short_name = self.project.get_localized_text(agency.get("agency_short_name")) or self.project.get_localized_text(agency.get("agency_name")) or aid
            item = QListWidgetItem(short_name)
            item.setData(Qt.UserRole, aid)
            self.line_agency_list_widget.addItem(item)

    def _on_add_line_agency(self):
        """路線に鉄道事業者を追加するダイアログを表示する"""
        if not self.current_selected_line_data:
            return

        registered_aids = set(self.current_selected_line_data.get("agency_ids", []))
        available_agencies = []
        for aid in self.project.agencies_order:
            if aid not in registered_aids:
                agency = self.project.agencies.get(aid, {})
                short_name = self.project.get_localized_text(agency.get("agency_short_name")) or self.project.get_localized_text(agency.get("agency_name")) or aid
                available_agencies.append((aid, short_name))

        if not available_agencies:
            QMessageBox.information(
                self,
                "路線に鉄道事業者を追加",
                "追加可能な鉄道事業者が見つかりません。\nプロジェクトデータに未登録の鉄道事業者を追加する場合は 鉄道事業者情報の編集 から事業者情報を登録してください。"
            )
            return

        dialog = AddLineAgencyDialog(self, available_agencies)
        if dialog.exec() == QDialog.Accepted:
            selected_aid = dialog.get_selected_agency_id()
            if selected_aid:
                if "agency_ids" not in self.current_selected_line_data:
                    self.current_selected_line_data["agency_ids"] = []
                self.current_selected_line_data["agency_ids"].append(selected_aid)
                self._populate_line_agency_list(self.current_selected_line_data)

                # 追加した項目を選択状態にする
                for i in range(self.line_agency_list_widget.count()):
                    if self.line_agency_list_widget.item(i).data(Qt.UserRole) == selected_aid:
                        self.line_agency_list_widget.setCurrentRow(i)
                        break

                if hasattr(self.parent(), "set_modified"):
                    self.parent().set_modified(True)

    def _on_delete_line_agency(self):
        """選択中の事業者を路線の管轄事業者から除外する"""
        if not self.current_selected_line_data:
            return

        selected_items = self.line_agency_list_widget.selectedItems()
        if not selected_items:
            return

        agency_id = selected_items[0].data(Qt.UserRole)
        self._delete_line_agency(agency_id)

    def _delete_line_agency(self, agency_id: str):
        """指定された事業者を路線の管轄事業者から除外する"""
        if not self.current_selected_line_data:
            return

        agency = self.project.agencies.get(agency_id, {})
        short_name = self.project.get_localized_text(agency.get("agency_short_name")) or self.project.get_localized_text(agency.get("agency_name")) or agency_id

        reply = QMessageBox.question(
            self,
            "確認",
            f"{short_name} をこの路線の管轄事業者から除外しますか？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        agency_ids = self.current_selected_line_data.get("agency_ids", [])
        if agency_id in agency_ids:
            agency_ids.remove(agency_id)

        self._populate_line_agency_list(self.current_selected_line_data)

        if hasattr(self.parent(), "set_modified"):
            self.parent().set_modified(True)

    def _open_agency_editor(self, initial_agency_id: str | None = None):
        """鉄道事業者情報編集ダイアログを開く"""
        dialog = AgencyEditorDialog(self, self.project, initial_agency_id=initial_agency_id)
        dialog.exec()
        # ダイアログ終了後、管轄事業者の表示名称やリストの整合性を更新
        if self.current_selected_line_data:
            self._populate_line_agency_list(self.current_selected_line_data)

    def _on_line_agency_list_context_menu(self, pos):
        """路線を管轄する鉄道事業者のリストのコンテキストメニューを表示する"""
        item = self.line_agency_list_widget.itemAt(pos)
        if item is None:
            return

        self.line_agency_list_widget.setCurrentItem(item)
        agency_id = item.data(Qt.UserRole)

        menu = QMenu(self)
        edit_action = menu.addAction("この事業者の情報を編集")
        delete_action = menu.addAction("この事業者を路線から削除")

        action = menu.exec(self.line_agency_list_widget.viewport().mapToGlobal(pos))
        if action == edit_action:
            self._open_agency_editor(initial_agency_id=agency_id)
        elif action == delete_action:
            self._delete_line_agency(agency_id)

