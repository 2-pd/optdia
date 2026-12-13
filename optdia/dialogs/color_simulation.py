from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from common.gui_utils import (
    _format_hex_rgb,
    _linear_to_srgb,
    _parse_hex_rgb,
    _srgb_to_linear,
    create_color_square_pixmap,
    simulate_deuteranopia,
    simulate_protanopia,
)


def calculate_relative_luminance(color: QColor) -> float:
    """リニアRGBから計算される相対輝度を算出 (WCAG 2.x準拠)"""
    def channel_luminance(c_val: int) -> float:
        c = c_val / 255.0
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r = channel_luminance(color.red())
    g = channel_luminance(color.green())
    b = channel_luminance(color.blue())
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _luminance_to_gray_hex(rel_lum: float) -> str:
    """相対輝度と同じ輝度を持つグレーの16進カラーコードを返す"""
    c = max(0.0, min(1.0, rel_lum))
    srgb = 12.92 * c if c <= 0.0031308 else 1.055 * (c ** (1.0 / 2.4)) - 0.055
    val = max(0, min(255, int(round(srgb * 255.0))))
    return f"#{val:02x}{val:02x}{val:02x}"


def _shift_hue(color: QColor, delta_deg: float) -> str:
    """色相をdelta_deg度ずらした色の16進カラーコードを返す"""
    h, s, v, a = color.getHsvF()
    if h < 0:
        h = 0.0
    new_h = (h + delta_deg / 360.0) % 1.0
    shifted = QColor.fromHsvF(new_h, max(0.0, s), max(0.0, v), max(0.0, a))
    return shifted.name()


def _rgb_to_lms(r: float, g: float, b: float) -> tuple[float, float, float]:
    """リニアRGBをLMS空間に変換する"""
    l = 0.31399022 * r + 0.63951294 * g + 0.04649755 * b
    m = 0.15537241 * r + 0.75789446 * g + 0.08670142 * b
    s = 0.01775239 * r + 0.10944209 * g + 0.87256922 * b
    return (l, m, s)


def _lms_to_rgb(l: float, m: float, s: float) -> tuple[float, float, float]:
    """LMS空間をリニアRGBに変換する"""
    r = 5.47221206 * l - 4.64196010 * m + 0.16963708 * s
    g = -1.12524190 * l + 2.29317094 * m - 0.16789520 * s
    b = 0.02980165 * l - 0.19318073 * m + 1.16364789 * s
    return (r, g, b)


def _find_confusion_color(color: QColor, is_protan: bool) -> str:
    """LMS空間を用いてP型またはD型色覚で混同しやすい色を導出する（彩度100%時はクランプ探索で緩和）"""
    orig_hex = color.name()
    r_s, g_s, b_s = _parse_hex_rgb(orig_hex)
    r, g, b = _srgb_to_linear(r_s), _srgb_to_linear(g_s), _srgb_to_linear(b_s)
    l_orig, m_orig, s_orig = _rgb_to_lms(r, g, b)

    best_hex = orig_hex
    best_dist = -1.0
    for i in range(201):
        cand_val = i / 200.0
        rc, gc, bc = (
            _lms_to_rgb(cand_val, m_orig, s_orig)
            if is_protan
            else _lms_to_rgb(l_orig, cand_val, s_orig)
        )
        if 0.0 <= rc <= 1.0 and 0.0 <= gc <= 1.0 and 0.0 <= bc <= 1.0:
            dist = abs(cand_val - (l_orig if is_protan else m_orig))
            if dist > best_dist:
                cand_hex = _format_hex_rgb(
                    _linear_to_srgb(rc), _linear_to_srgb(gc), _linear_to_srgb(bc)
                )
                if cand_hex != orig_hex:
                    best_dist = dist
                    best_hex = cand_hex

    if best_hex != orig_hex:
        return best_hex

    # 彩度100%等で厳密解が同一色になる場合は、クランプ後のシミュレーション結果が近く元の色と異なる色を探索
    sim_fn = simulate_protanopia if is_protan else simulate_deuteranopia
    orig_sim = _parse_hex_rgb(sim_fn(orig_hex))
    best_score = float("inf")
    for i in range(201):
        cand_val = i / 200.0
        rc, gc, bc = (
            _lms_to_rgb(cand_val, m_orig, s_orig)
            if is_protan
            else _lms_to_rgb(l_orig, cand_val, s_orig)
        )
        rc = max(0.0, min(1.0, rc))
        gc = max(0.0, min(1.0, gc))
        bc = max(0.0, min(1.0, bc))
        cand_hex = _format_hex_rgb(
            _linear_to_srgb(rc), _linear_to_srgb(gc), _linear_to_srgb(bc)
        )
        if cand_hex == orig_hex:
            continue
        cand_sim = _parse_hex_rgb(sim_fn(cand_hex))
        sim_diff = sum((a - b) ** 2 for a, b in zip(orig_sim, cand_sim))
        orig_diff = (rc - r) ** 2 + (gc - g) ** 2 + (bc - b) ** 2
        if orig_diff < 0.02:
            continue
        score = sim_diff - 0.05 * orig_diff
        if score < best_score:
            best_score = score
            best_hex = cand_hex

    return best_hex


def _protan_confusion_color(color: QColor) -> str:
    """LMS空間でM・Sを固定しLを変化させて、P型色覚で混同しやすい色を導出する"""
    return _find_confusion_color(color, is_protan=True)


def _deutan_confusion_color(color: QColor) -> str:
    """LMS空間でL・Sを固定しMを変化させて、D型色覚で混同しやすい色を導出する"""
    return _find_confusion_color(color, is_protan=False)


def _suggest_fixed_color(color_hex: str, target_is_foreground: bool) -> str:
    """彩度と明度が問題ない範囲に収まるよう修正したカラーコードを返す"""
    color = QColor(color_hex)
    if not color.isValid():
        return color_hex

    h, s, v, a = color.getHsvF()
    if h < 0:
        h = 0.0

    # 先に彩度を調整（彩度を下げると相対輝度が上がるため）
    rel_lum = calculate_relative_luminance(color)
    if s >= 0.85 and rel_lum >= 0.2:
        s = 0.80

    # 明度の調整（8bit丸め後の色でも条件を満たすまで調整）
    for _ in range(100):
        cand = QColor(QColor.fromHsvF(h, s, v, a).name())
        rel_lum = calculate_relative_luminance(cand)
        if target_is_foreground:
            contrast = (1.0 + 0.05) / (rel_lum + 0.05)
            if contrast >= 3.0:
                break
            v = max(0.0, v - 0.02)
        else:
            contrast = (rel_lum + 0.05) / 0.05
            if contrast >= 3.0:
                break
            v = min(1.0, v + 0.02)

    # 最終的な彩度チェック
    cand = QColor(QColor.fromHsvF(h, s, v, a).name())
    if cand.hsvSaturationF() >= 0.85 and calculate_relative_luminance(cand) >= 0.2:
        s = 0.80

    return QColor.fromHsvF(h, s, v, a).name()


class ColorSimulationDialog(QDialog):
    """選択中の色について色覚特性・グレースケール印刷・彩度明度を確認するダイアログ"""

    colorApplied = Signal(str)

    def __init__(self, color_hex: str, target_is_foreground: bool = True, parent=None):
        super().__init__(parent)
        self._color_hex = color_hex
        self._target_is_foreground = target_is_foreground
        self._suggested_hex = color_hex

        self.setWindowTitle("色のシミュレーション")
        self.setFixedSize(640, 640)
        self._init_ui()

    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setSpacing(12)
        main_layout.setContentsMargins(15, 15, 15, 15)

        # 1. 選択中のカラーコードを表示する行（中央揃え）
        code_font = QFont()
        code_font.setPixelSize(16)

        selected_row_layout = QHBoxLayout()
        selected_row_layout.setSpacing(6)
        selected_row_layout.addStretch()

        selected_prefix_label = QLabel("選択中の色:")
        selected_prefix_label.setFont(code_font)
        selected_row_layout.addWidget(selected_prefix_label)

        selected_pixmap = create_color_square_pixmap(self._color_hex, size=30)
        selected_square = QLabel()
        selected_square.setPixmap(selected_pixmap)
        selected_square.setFixedSize(selected_pixmap.width() + 2, selected_pixmap.height() + 2)
        selected_square.setStyleSheet("border: 1px solid #cccccc;")
        selected_row_layout.addWidget(selected_square)

        self.color_code_label = QLabel(self._color_hex)
        self.color_code_label.setFont(code_font)
        self.color_code_label.setStyleSheet("font-size: 18px; font-weight: bold;")
        selected_row_layout.addWidget(self.color_code_label)

        selected_row_layout.addStretch()
        main_layout.addLayout(selected_row_layout)

        main_layout.addSpacing(10)

        # 2. 色覚特性のシミュレーション
        cvd_heading = QLabel("色覚特性のシミュレーション")
        cvd_heading.setFont(code_font)
        main_layout.addWidget(cvd_heading)

        cvd_columns_layout = QHBoxLayout()
        cvd_columns_layout.setSpacing(12)

        for title, vision_type in [
            ("一般色覚", "normal"),
            ("P型色覚", "p"),
            ("D型色覚", "d"),
        ]:
            col_layout = QVBoxLayout()
            col_layout.setSpacing(4)
            col_label = QLabel(title)
            col_label.setAlignment(Qt.AlignCenter)
            col_layout.addWidget(col_label)

            sample_pixmap = self._create_cvd_sample_pixmap(vision_type)
            sample_label = QLabel()
            sample_label.setPixmap(sample_pixmap)
            sample_label.setFixedSize(sample_pixmap.width() + 2, sample_pixmap.height() + 2)
            sample_label.setStyleSheet("border: 1px solid #cccccc;")
            sample_label.setAlignment(Qt.AlignCenter)
            col_layout.addWidget(sample_label, alignment=Qt.AlignCenter)

            cvd_columns_layout.addLayout(col_layout)

        main_layout.addLayout(cvd_columns_layout)

        main_layout.addSpacing(20)

        # 3. グレースケール印刷シミュレーション
        gray_heading = QLabel("グレースケール印刷シミュレーション")
        gray_heading.setFont(code_font)
        main_layout.addWidget(gray_heading)

        base_color = QColor(self._color_hex)
        rel_lum = calculate_relative_luminance(base_color) if base_color.isValid() else 0.0
        gray_hex = _luminance_to_gray_hex(rel_lum)

        gray_grid = QGridLayout()
        gray_grid.setSpacing(6)

        specs = [
            (0, 0, "#ffffff", self._color_hex),
            (0, 1, "#ffffff", gray_hex),
            (0, 2, "#000000", self._color_hex),
            (0, 3, "#000000", gray_hex),
            (1, 0, self._color_hex, "#ffffff"),
            (1, 1, gray_hex, "#ffffff"),
            (1, 2, self._color_hex, "#000000"),
            (1, 3, gray_hex, "#000000"),
        ]
        for row, col, bg_hex, fg_hex in specs:
            text_pixmap = self._create_text_sample_pixmap(bg_hex, fg_hex)
            lbl = QLabel()
            lbl.setPixmap(text_pixmap)
            lbl.setFixedSize(text_pixmap.width() + 2, text_pixmap.height() + 2)
            lbl.setStyleSheet("border: 1px solid #cccccc;")
            lbl.setAlignment(Qt.AlignCenter)
            gray_grid.addWidget(lbl, row, col, alignment=Qt.AlignCenter)

        main_layout.addLayout(gray_grid)

        main_layout.addSpacing(20)

        # 4. 彩度と明度の警告エリア
        warning_area_layout = QVBoxLayout()
        warning_area_layout.setSpacing(6)

        saturation_issue = False
        lightness_issue = False
        lightness_msg = "✔ 選択中の色の明度は問題ありません"

        if base_color.isValid():
            hsv_saturation = base_color.hsvSaturationF()
            if hsv_saturation >= 0.85 and rel_lum >= 0.2:
                saturation_issue = True

            if self._target_is_foreground:
                contrast_with_white = (1.0 + 0.05) / (rel_lum + 0.05)
                if contrast_with_white < 3.0:
                    lightness_issue = True
                    lightness_msg = "！ 選択中の色の明度は高すぎます"
            else:
                contrast_with_black = (rel_lum + 0.05) / 0.05
                if contrast_with_black < 3.0:
                    lightness_issue = True
                    lightness_msg = "！ 選択中の色の明度は低すぎます"

        sat_label = QLabel(
            "！ 選択中の色の彩度は高すぎます" if saturation_issue else "✔ 選択中の色の彩度は問題ありません"
        )
        sat_label.setStyleSheet("color: #cc6600;" if saturation_issue else "color: #008000;")
        sat_label.setFont(code_font)
        warning_area_layout.addWidget(sat_label)

        light_label = QLabel(lightness_msg)
        light_label.setStyleSheet("color: #cc6600;" if lightness_issue else "color: #008000;")
        light_label.setFont(code_font)
        warning_area_layout.addWidget(light_label)

        # 修正提案エリア
        if saturation_issue or lightness_issue:
            self._suggested_hex = _suggest_fixed_color(self._color_hex, self._target_is_foreground)
            suggestion_widget = QWidget()
            suggestion_layout = QHBoxLayout(suggestion_widget)
            suggestion_layout.setContentsMargins(0, 4, 0, 0)
            suggestion_layout.setSpacing(8)

            suggestion_layout.addWidget(QLabel("おすすめの修正案:"))

            suggested_pixmap = create_color_square_pixmap(self._suggested_hex, size=24)
            suggested_square = QLabel()
            suggested_square.setPixmap(suggested_pixmap)
            suggested_square.setFixedSize(suggested_pixmap.width() + 2, suggested_pixmap.height() + 2)
            suggested_square.setStyleSheet("border: 1px solid #cccccc;")
            suggestion_layout.addWidget(suggested_square)

            suggested_code_label = QLabel(self._suggested_hex)
            suggested_code_label.setFont(code_font)
            suggestion_layout.addWidget(suggested_code_label)

            apply_btn = QPushButton("選択中の色をこの色に変更")
            apply_btn.clicked.connect(self._on_apply_suggested_color)
            suggestion_layout.addWidget(apply_btn)
            suggestion_layout.addStretch()

            warning_area_layout.addWidget(suggestion_widget)

        main_layout.addLayout(warning_area_layout)

        main_layout.addStretch()

        # 5. 右に寄ったOKボタン
        btn_layout = QHBoxLayout()
        btn_layout.addStretch()
        ok_btn = QPushButton("OK")
        ok_btn.clicked.connect(self.accept)
        ok_btn.setProperty("class", "ok_button")
        btn_layout.addWidget(ok_btn)
        main_layout.addLayout(btn_layout)

    def _convert_for_vision(self, color_hex: str, vision_type: str) -> str:
        if vision_type == "p":
            return simulate_protanopia(color_hex)
        if vision_type == "d":
            return simulate_deuteranopia(color_hex)
        return color_hex

    def _create_cvd_sample_pixmap(self, vision_type: str) -> QPixmap:
        base_color = QColor(self._color_hex)
        rel_lum = calculate_relative_luminance(base_color) if base_color.isValid() else 0.0
        gray_hex = _luminance_to_gray_hex(rel_lum)

        compare_colors = [
            "#ffffff",
            "#000000",
            gray_hex,
            _protan_confusion_color(base_color),
            _deutan_confusion_color(base_color),
            _shift_hue(base_color, 30.0),
            _shift_hue(base_color, -30.0),
        ]

        cell_w = 25
        half_h = 40
        total_w = cell_w * len(compare_colors)
        total_h = half_h * 2

        pixmap = QPixmap(total_w, total_h)
        top_hex = self._convert_for_vision(self._color_hex, vision_type)

        painter = QPainter(pixmap)
        painter.fillRect(0, 0, total_w, half_h, QColor(top_hex))
        for idx, cmp_hex in enumerate(compare_colors):
            converted_cmp = self._convert_for_vision(cmp_hex, vision_type)
            painter.fillRect(idx * cell_w, half_h, cell_w, half_h, QColor(converted_cmp))
        painter.end()
        return pixmap

    def _create_text_sample_pixmap(self, bg_hex: str, fg_hex: str) -> QPixmap:
        w, h = 140, 60
        pixmap = QPixmap(w, h)
        pixmap.fill(QColor(bg_hex))

        painter = QPainter(pixmap)
        painter.setPen(QColor(fg_hex))
        font = QFont()
        font.setPixelSize(30)
        painter.setFont(font)
        painter.drawText(pixmap.rect(), Qt.AlignCenter, "Aa123")
        painter.end()
        return pixmap

    def _on_apply_suggested_color(self):
        self.colorApplied.emit(self._suggested_hex)
        self.accept()
