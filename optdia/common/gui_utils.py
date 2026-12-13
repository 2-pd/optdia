from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QColor, QPainter, QPixmap, QTextDocument, QAbstractTextDocumentLayout
from PySide6.QtWidgets import QStyledItemDelegate, QStyleOptionViewItem, QStyle


# 色覚特性による色の見え方の変化を計算するための関数群

def _srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

def _linear_to_srgb(c: float) -> float:
    c = max(0.0, min(1.0, c))
    return 12.92 * c if c <= 0.0031308 else 1.055 * (c ** (1.0 / 2.4)) - 0.055

def _parse_hex_rgb(color_hex: str) -> tuple[float, float, float]:
    h = color_hex.lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    if len(h) != 6:
        return (0.0, 0.0, 0.0)
    r = int(h[0:2], 16) / 255.0
    g = int(h[2:4], 16) / 255.0
    b = int(h[4:6], 16) / 255.0
    return (r, g, b)

def _format_hex_rgb(r: float, g: float, b: float) -> str:
    ri = max(0, min(255, int(round(r * 255.0))))
    gi = max(0, min(255, int(round(g * 255.0))))
    bi = max(0, min(255, int(round(b * 255.0))))
    return f"#{ri:02x}{gi:02x}{bi:02x}"

def simulate_color_vision(color_hex: str, vision_type: str) -> str:
    """RGBカラーコードからP型(protanopia)またはD型(deuteranopia)色覚での見え方を計算する（標準ライブラリのみ使用）"""
    r_srgb, g_srgb, b_srgb = _parse_hex_rgb(color_hex)
    r = _srgb_to_linear(r_srgb)
    g = _srgb_to_linear(g_srgb)
    b = _srgb_to_linear(b_srgb)

    vtype = vision_type.lower()
    if vtype in ("p", "protan", "protanopia"):
        # Viénot, Brettel, Mollon (1999) Protanopia simulation matrix
        sr = 0.170556992 * r + 0.829443014 * g
        sg = 0.170556991 * r + 0.829443008 * g
        sb = -0.004517144 * r + 0.004517144 * g + 1.0 * b
    elif vtype in ("d", "deutan", "deuteranopia"):
        # Viénot, Brettel, Mollon (1999) Deuteranopia simulation matrix
        sr = 0.33066007 * r + 0.66933993 * g
        sg = 0.33066007 * r + 0.66933993 * g
        sb = -0.02785538 * r + 0.02785538 * g + 1.0 * b
    else:
        sr, sg, sb = r, g, b

    return _format_hex_rgb(_linear_to_srgb(sr), _linear_to_srgb(sg), _linear_to_srgb(sb))

def simulate_protanopia(color_hex: str) -> str:
    """P型色覚の人が見たときの色を計算する"""
    return simulate_color_vision(color_hex, "p")

def simulate_deuteranopia(color_hex: str) -> str:
    """D型色覚の人が見たときの色を計算する"""
    return simulate_color_vision(color_hex, "d")


# リストボックス内の HTML (Rich Text) をレンダリングするためのデリゲート
class HtmlDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        options = QStyleOptionViewItem(option)
        self.initStyleOption(options, index)

        painter.save()
        doc = QTextDocument()
        doc.setDefaultFont(options.font)
        doc.setHtml(options.text)

        # 背景（選択状態など）の描画
        options.text = ""
        style = options.widget.style()
        style.drawControl(QStyle.CE_ItemViewItem, options, painter)

        # テキストの描画位置調整（垂直中央揃え）
        text_rect = style.subElementRect(QStyle.SE_ItemViewItemText, options, options.widget)
        painter.translate(text_rect.left(), text_rect.top() + (text_rect.height() - doc.size().height()) / 2)
        doc.documentLayout().draw(painter, QAbstractTextDocumentLayout.PaintContext())
        painter.restore()

    def sizeHint(self, option, index):
        options = QStyleOptionViewItem(option)
        self.initStyleOption(options, index)
        doc = QTextDocument()
        doc.setDefaultFont(options.font)
        doc.setHtml(options.text)
        return QSize(doc.idealWidth(), doc.size().height() + 4)  # 少し余白を追加


# 指定した色で塗りつぶされた正方形のピクスマップを作成するヘルパー関数
def create_color_square_pixmap(color_hex: str, size: int = 20, simulate_cvd: bool = False):
    if not simulate_cvd:
        pixmap = QPixmap(size, size)
        pixmap.fill(QColor(color_hex))
        return pixmap

    total_width = int(round(size * 1.5))
    extra_width = total_width - size
    half_height = size // 2

    pixmap = QPixmap(total_width, size)
    pixmap.fill(QColor(color_hex))

    painter = QPainter(pixmap)
    p_color = QColor(simulate_protanopia(color_hex))
    d_color = QColor(simulate_deuteranopia(color_hex))
    painter.fillRect(size, 0, extra_width, half_height, p_color)
    painter.fillRect(size, half_height, extra_width, size - half_height, d_color)
    painter.end()
    return pixmap