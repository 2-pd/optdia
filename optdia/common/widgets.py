from PySide6.QtCore import Qt, Signal, QTimer, QPoint, QRect, QEvent
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QIcon, QTransform, QFont, QCursor
from PySide6.QtWidgets import (
    QWidget, QLabel, QPushButton, QToolButton, QVBoxLayout, QHBoxLayout,
    QFrame, QColorDialog, QToolTip, QComboBox, QGraphicsOpacityEffect
)
from core.settings import AppSettings
from common.gui_utils import create_color_square_pixmap


# 無効化時に色が薄くなるツールボタン
class FadeToolButton(QToolButton):
    def __init__(self, parent=None, disabled_opacity=0.4, active_tooltip=""):
        super().__init__(parent)
        self.disabled_opacity = disabled_opacity
        self._active_tooltip = active_tooltip

        self._opacity_effect = QGraphicsOpacityEffect(self)
        self._opacity_effect.setOpacity(1.0)
        self.setGraphicsEffect(self._opacity_effect)
        self._update_enabled_state()

    def _update_enabled_state(self):
        enabled = self.isEnabled()
        opacity = 1.0 if enabled else self.disabled_opacity
        self._opacity_effect.setOpacity(opacity)
        if enabled:
            self.setCursor(Qt.PointingHandCursor)
            if self._active_tooltip:
                self.setToolTip(self._active_tooltip)
        else:
            self.unsetCursor()
            if self._active_tooltip:
                self.setToolTip("")

    def changeEvent(self, event: QEvent):
        super().changeEvent(event)
        # 有効・無効状態が変化したときに自動で透明度等を切り替える
        if event.type() == QEvent.Type.EnabledChange:
            self._update_enabled_state()


# クリック可能なカラーラベル
class ClickableColorLabel(QLabel):
    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.PointingHandCursor)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


# 色選択ウィジェット（正方形ピクスマップ、ボタン、色選択履歴QFrame）
class ColorPickerWidget(QWidget):
    colorChanged = Signal(str)

    def __init__(self, default_color: str = "#333333", target_is_foreground: bool = True, parent=None):
        super().__init__(parent)
        self._current_color = default_color
        self._target_is_foreground = target_is_foreground
        self._app_settings = AppSettings()

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(6)

        # 上部: 30pxの正方形ピクスマップと色コードボタン、警告ラベル
        top_layout = QHBoxLayout()
        top_layout.setContentsMargins(0, 0, 0, 0)
        top_layout.setSpacing(6)

        self.color_square = ClickableColorLabel()
        self.color_square.setFixedSize(45, 30)
        self.color_square.setStyleSheet("border: 1px solid #cccccc;")
        self.color_square.clicked.connect(self._open_color_dialog)
        top_layout.addWidget(self.color_square)

        self.color_button = QPushButton(self._current_color)
        self.color_button.clicked.connect(self._open_color_dialog)
        top_layout.addWidget(self.color_button)

        self.warning_label = ClickableColorLabel()
        self.warning_label.clicked.connect(self._open_simulation_dialog)
        top_layout.addWidget(self.warning_label)
        top_layout.addStretch()

        main_layout.addLayout(top_layout)

        # 下部: 枠線付きQFrame（履歴表示）
        self.history_frame = QFrame()
        self.history_frame.setFrameShape(QFrame.StyledPanel)
        self.history_frame.setFrameShadow(QFrame.Plain)
        self.history_frame.setStyleSheet("QFrame { border: 1px solid #cccccc; border-radius: 4px; padding: 2px; }")

        self.history_layout = QHBoxLayout(self.history_frame)
        self.history_layout.setContentsMargins(2, 2, 2, 2)
        self.history_layout.setSpacing(2)

        history_label = QLabel("履歴:")
        history_label.setStyleSheet("border: none;")
        self.history_layout.addWidget(history_label)

        self.history_colors_layout = QHBoxLayout()
        self.history_colors_layout.setContentsMargins(0, 0, 0, 0)
        self.history_colors_layout.setSpacing(2)
        self.history_layout.addLayout(self.history_colors_layout)
        self.history_layout.addStretch()

        main_layout.addWidget(self.history_frame)

        self._update_display(self._current_color)
        self.refresh_history()

    def set_color(self, color_hex: str):
        """色を設定し、表示を更新する（シグナルは発火しない）"""
        self._current_color = color_hex
        self._update_display(color_hex)

    def get_color(self) -> str:
        """現在の色コードを取得する"""
        return self._current_color

    def setEnabled(self, enabled: bool):
        super().setEnabled(enabled)
        self.color_square.setEnabled(enabled)
        self.color_button.setEnabled(enabled)
        self.warning_label.setEnabled(enabled)
        self.history_frame.setEnabled(enabled)

    def _update_display(self, color_hex: str):
        self.color_button.setText(color_hex)
        self.color_square.setPixmap(create_color_square_pixmap(color_hex, size=30, simulate_cvd=True))
        self._update_warning(color_hex)

    def _calculate_relative_luminance(self, color: QColor) -> float:
        """リニアRGBから計算される相対輝度を算出 (WCAG 2.x準拠)"""
        def channel_luminance(c_val: int) -> float:
            c = c_val / 255.0
            return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

        r = channel_luminance(color.red())
        g = channel_luminance(color.green())
        b = channel_luminance(color.blue())
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    def _update_warning(self, color_hex: str):
        color = QColor(color_hex)
        if not color.isValid():
            self.warning_label.setText("")
            return

        rel_lum = self._calculate_relative_luminance(color)
        warning_text = ""

        # ハレーション判定: HSVで彩度が85%以上かつ相対輝度が0.2以上
        hsv_saturation = color.hsvSaturationF()
        if hsv_saturation >= 0.85 and rel_lum >= 0.2:
            warning_text = "【注意】選択中の色は彩度が高すぎます"
        else:
            if self._target_is_foreground:
                # 白とのコントラスト比: (1.0 + 0.05) / (L + 0.05)
                contrast_with_white = (1.0 + 0.05) / (rel_lum + 0.05)
                if contrast_with_white < 3.0:
                    warning_text = "【注意】選択中の色は明度が高すぎます"
            else:
                # 黒とのコントラスト比: (L + 0.05) / (0.0 + 0.05)
                contrast_with_black = (rel_lum + 0.05) / 0.05
                if contrast_with_black < 3.0:
                    warning_text = "【注意】選択中の色は明度が低すぎます"

        if warning_text:
            self.warning_label.setStyleSheet("text-decoration: underline; color: #cc6600;")
            self.warning_label.setText(warning_text)
        else:
            self.warning_label.setStyleSheet("text-decoration: underline;")
            self.warning_label.setText("色覚特性のシミュレーション")

    def _open_simulation_dialog(self):
        if not self.isEnabled():
            return
        from dialogs.color_simulation import ColorSimulationDialog
        dlg = ColorSimulationDialog(
            self._current_color,
            target_is_foreground=self._target_is_foreground,
            parent=self,
        )
        dlg.colorApplied.connect(self._apply_and_save_color)
        dlg.exec()

    def _open_color_dialog(self):
        if not self.isEnabled():
            return
        initial_color = QColor(self._current_color if self._current_color else "#ffffff")
        color = QColorDialog.getColor(initial_color, self)
        if color.isValid():
            new_hex = color.name()
            self._apply_and_save_color(new_hex)

    def _on_history_color_clicked(self, color_hex: str):
        if not self.isEnabled():
            return
        self._apply_and_save_color(color_hex)

    def _apply_and_save_color(self, color_hex: str):
        self._app_settings.add_recent_color(color_hex)
        self.set_color(color_hex)
        self.refresh_history()
        self.colorChanged.emit(color_hex)

    def refresh_history(self):
        """履歴フレーム内の正方形ピクスマップを再描画する"""
        # 既存の履歴ウィジェットをクリア
        while self.history_colors_layout.count():
            item = self.history_colors_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()

        recent_colors = self._app_settings.load_recent_colors()
        for c_hex in recent_colors:
            label = ClickableColorLabel()
            label.setFixedSize(20, 20)
            label.setStyleSheet("border: 1px solid #cccccc;")
            label.setPixmap(create_color_square_pixmap(c_hex, size=20))
            label.setToolTip(c_hex)
            # クリックイベントのコールバック
            label.clicked.connect(lambda hex_val=c_hex: self._on_history_color_clicked(hex_val))
            self.history_colors_layout.addWidget(label)


# 線のサンプルを表示するためのカスタムウィジェット
class LineSampleWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(120, 60)
        self.line_color = QColor("#333333")
        self.line_weight = "normal"
        self.line_style = "solid"

    def set_line_properties(self, color_hex, weight, style):
        self.line_color = QColor(color_hex)
        self.line_weight = weight
        self.line_style = style
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        # 背景
        painter.fillRect(self.rect(), Qt.white)
        painter.setPen(QColor("#cccccc"))
        painter.drawRect(0, 0, self.width() - 1, self.height() - 1)

        # ペンの設定
        pen = QPen(self.line_color)

        # 太さのマッピング
        if self.line_weight == "thin":
            pen.setWidthF(0.6)
        elif self.line_weight == "bold":
            pen.setWidthF(1.8)
        else: # normal
            pen.setWidthF(1.2)

        # スタイルのマッピング
        if self.line_style == "dashed":
            pen.setStyle(Qt.DashLine)
        elif self.line_style == "dotted":
            pen.setStyle(Qt.DotLine)
        else: # solid
            pen.setStyle(Qt.SolidLine)

        painter.setPen(pen)
        w = self.width()
        h = self.height()
        margin = 15
        x0 = margin
        x1 = w * 2 // 5
        x2 = w * 3 // 5
        x3 = w - margin
        y_top = h // 5
        y_mid = h // 2
        y_bottom = h - y_top
        # 右上がり → 水平 → 右上がり
        path = [
            (x0, y_bottom),
            (x1, y_mid),
            (x2, y_mid),
            (x3, y_top),
        ]
        for i in range(len(path) - 1):
            painter.drawLine(path[i][0], path[i][1], path[i + 1][0], path[i + 1][1])


# アコーディオンウィジェット
class AccordionWidget(QWidget):
    toggled = Signal(bool)

    def __init__(self, title: str = "", parent=None):
        super().__init__(parent)
        self._is_expanded = False

        self._main_layout = QVBoxLayout(self)
        self._main_layout.setContentsMargins(0, 0, 0, 0)
        self._main_layout.setSpacing(0)

        # アイコンを読み込み、上下反転したアイコンを生成
        self.accordion_pixmap = QPixmap(":/assets/accordion.png")
        self.accordion_icon = QIcon(self.accordion_pixmap) # オリジナルのアイコン
        transform = QTransform().scale(1, -1)
        flipped_accordion_pixmap = self.accordion_pixmap.transformed(transform)
        self.flipped_accordion_icon = QIcon(flipped_accordion_pixmap) # 上下反転したアイコン

        # 見出しボタン (角丸なし、背景色は薄い灰色)
        self.header_button = QPushButton(title)
        self.header_button.setIcon(self.accordion_icon)
        self.header_button.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self.header_button.setStyleSheet("""
            QPushButton {
                border: 1px solid #cccccc;
                border-radius: 0px;
                background-color: #eeeeee;
                text-align: left;
                padding: 6px 10px;
                font-size: 13px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #dddddd;
            }
        """)
        self.header_button.setCursor(Qt.PointingHandCursor)
        self.header_button.clicked.connect(self.toggle)
        self._main_layout.addWidget(self.header_button)

        # コンテンツウィジェット (初期状態は非表示)
        self.content_widget = QWidget()
        self.content_widget.setVisible(False)
        self._main_layout.addWidget(self.content_widget)

    def set_title(self, title: str):
        self.header_button.setText(title)

    def title(self) -> str:
        return self.header_button.text()

    def set_content_widget(self, widget: QWidget):
        self._main_layout.removeWidget(self.content_widget)
        self.content_widget.deleteLater()
        self.content_widget = widget
        self.content_widget.setVisible(self._is_expanded)
        self._main_layout.addWidget(self.content_widget)

    def set_content_layout(self, layout):
        self.content_widget.setLayout(layout)

    def toggle(self):
        self.set_expanded(not self._is_expanded)

    def set_expanded(self, expanded: bool):
        self._is_expanded = expanded
        self.content_widget.setVisible(self._is_expanded)
        self.toggled.emit(self._is_expanded)

        if expanded:
            self.header_button.setIcon(self.flipped_accordion_icon)
        else:
            self.header_button.setIcon(self.accordion_icon)

    def is_expanded(self) -> bool:
        return self._is_expanded


# マウスホバーでポップアップを表示するラベル
class HoverPopupLabel(QLabel):
    def __init__(self, text: str, parent=None):
        super().__init__(text, parent)
        self.popup_widget = None
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)

    def set_popup_widget(self, widget: QWidget):
        self.popup_widget = widget

    def enterEvent(self, event):
        super().enterEvent(event)
        if self.popup_widget:
            self.popup_widget.show_below()

    def mouseReleaseEvent(self, event):
        # 左クリックされた場合にポップアップを強制表示(表示するポップアップが登録済みの場合のみ)
        if self.popup_widget and event.button() == Qt.MouseButton.LeftButton:
            # ボタンを離した際、マウスがまだこのラベルの上にある場合のみ実行
            if self.rect().contains(event.position().toPoint()):
                global_pos = event.globalPosition().toPoint()
                QTimer.singleShot(
                    50, self.popup_widget.show_below()
                )

        super().mouseReleaseEvent(event)


# ホバー時に表示されるポップアップウィジェット基底クラス
class HoverPopupWindow(QWidget):
    def __init__(self, parent_label: HoverPopupLabel):
        super().__init__(None, Qt.ToolTip | Qt.FramelessWindowHint)
        self.parent_label = parent_label
        self.parent_label.set_popup_widget(self)
        self.setAttribute(Qt.WA_AlwaysShowToolTips, True)

        self._check_timer = QTimer(self)
        self._check_timer.setInterval(100)
        self._check_timer.timeout.connect(self._check_mouse_hover)

    def show_below(self):
        self.adjustSize()
        pos = self.parent_label.mapToGlobal(QPoint(0, self.parent_label.height()))
        self.move(pos)
        self.show()
        self.raise_()
        self._check_timer.start()

    def hide_popup(self):
        self._check_timer.stop()
        self.hide()

    def _check_mouse_hover(self):
        # ポップアップ内のいずれかのコンボボックスのドロップダウンが開いている場合は閉じない
        for cb in self.findChildren(QComboBox):
            view = cb.view()
            if view and view.window() and view.window().isVisible():
                return

        cursor_pos = QCursor.pos()
        label_rect = QRect(self.parent_label.mapToGlobal(QPoint(0, 0)), self.parent_label.size())
        popup_rect = QRect(self.mapToGlobal(QPoint(0, 0)), self.size())
        if not label_rect.contains(cursor_pos) and not popup_rect.contains(cursor_pos):
            self.hide_popup()


# ヘルプ文付きラベル
class HelpLabel(QLabel):
    """
    QLabelを継承し、右上に小さな「？」を灰色(#888888)の太字で表示し、
    マウスホバーしたときにヘルプ文をツールチップで表示するカスタムウィジェット
    """
    def __init__(self, text: str = "", help_text: str = "", parent=None):
        super().__init__(text, parent)
        self._help_text = help_text
        if help_text:
            self.setToolTip(help_text)

        self.setContentsMargins(0, 0, 8, 0)
    def setHelpText(self, help_text: str):
        self._help_text = help_text
        self.setToolTip(help_text)

    def helpText(self) -> str:
        return self._help_text

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        badge_font = QFont(self.font())
        badge_font.setBold(True)
        badge_font.setPixelSize(10)
        painter.setFont(badge_font)
        painter.setPen(QColor("#888888"))

        fm = painter.fontMetrics()
        char_w = fm.horizontalAdvance("?")
        char_h = fm.ascent()
        x = max(0, self.width() - char_w - 1)
        y = char_h + 1
        painter.drawText(x, y, "?")
        painter.end()

    def mouseReleaseEvent(self, event):
        # 左クリックされた場合にツールチップを強制表示
        if event.button() == Qt.MouseButton.LeftButton:
            # ボタンを離した際、マウスがまだこのラベルの上にある場合のみ実行
            if self.rect().contains(event.position().toPoint()):
                global_pos = event.globalPosition().toPoint()
                QTimer.singleShot(
                    50,
                    lambda: QToolTip.showText(global_pos, self._help_text, self, self.rect()),
                )

        super().mouseReleaseEvent(event)