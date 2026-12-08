from PySide6.QtCore import Qt, QEvent, QTimer, QRect
from PySide6.QtGui import QColor, QPen
from PySide6.QtWidgets import (
    QStyledItemDelegate, QStyleOptionViewItem, QApplication, QStyle, QLineEdit, QAbstractItemDelegate, QDialog
)
from timetable.dialogs import TrainTypePicker, TrackPicker, OperationPickerDialog, NotePopup
from timetable.model import StopTypeRole

# メインウィンドウの時刻表テーブルで使用するデリゲート
class TimetableDelegate(QStyledItemDelegate):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._color_border = QColor("#dddddd")
        self._color_gray = QColor("#999999")
        self._color_track_bg = QColor("#f7f7f7")
        self._color_track_text = QColor("#333333")
        self._color_selected_border = QColor("#55aaff")

        self._pen_unplanned = QPen(self._color_gray)
        self._pen_unplanned.setWidth(2)
        self._pen_unplanned.setStyle(Qt.DotLine)

        self._pen_same_station_dash = QPen(self._color_border)
        self._pen_same_station_dash.setStyle(Qt.DashLine)

        self._pen_segment_solid = QPen(self._color_border)
        self._pen_segment_solid.setStyle(Qt.SolidLine)

        self._pen_selected = QPen(self._color_selected_border)
        self._pen_selected.setWidth(1)

    def paint(self, painter, option, index):
        row, col, model = index.row(), index.column(), index.model()
        num_headers = len(model.row_headers) if hasattr(model, 'row_headers') else 0
        num_stations = len(model.station_rows) if hasattr(model, 'station_rows') else 0
        footer_row_idx = num_headers + num_stations

        paint_cache = getattr(model, '_paint_cache', None)
        if not paint_cache or col >= len(paint_cache) or row >= len(paint_cache[col]):
            super().paint(painter, option, index)
            return

        display_str, text_color, bg_color, is_center_aligned, passenger_handling, track_str = paint_cache[col][row]

        text_option = QStyleOptionViewItem(option)
        self.initStyleOption(text_option, index)
        text_option.text = ""
        if bg_color is not None:
            text_option.backgroundBrush = bg_color
        style = text_option.widget.style() if text_option.widget else QApplication.style()

        # フッター行（連続する列車）の描画
        if row == footer_row_idx:
            painter.save()
            style.drawControl(QStyle.CE_ItemViewItem, text_option, painter)

            if display_str:
                line_h = painter.fontMetrics().height()
                total_h = len(display_str) * line_h
                start_y = option.rect.top() + (option.rect.height() - total_h) // 2
                painter.setFont(text_option.font)
                for idx_line, (num_str, col_obj) in enumerate(zip(display_str, text_color)):
                    line_rect = QRect(option.rect.left(), start_y + idx_line * line_h, option.rect.width(), line_h)
                    painter.setPen(col_obj)
                    painter.drawText(line_rect, Qt.AlignCenter, num_str)

            painter.setPen(self._color_border) # 右側の境界線
            painter.drawLine(option.rect.right(), option.rect.top(), option.rect.right(), option.rect.bottom())
            painter.drawLine(option.rect.left(), option.rect.bottom(), option.rect.right(), option.rect.bottom())
            painter.restore()
            return

        # 番線ボックスの描画
        if track_str is not None:
            track_box_width = 15
            track_rect = QRect(option.rect.left(), option.rect.top(), track_box_width, option.rect.height())
            painter.save()
            painter.fillRect(track_rect, self._color_track_bg)
            painter.setPen(self._color_track_text)
            font = painter.font()
            font.setPointSize(10)
            painter.setFont(font)
            painter.drawText(track_rect, Qt.AlignCenter, track_str)
            painter.restore()
            text_option.rect.setLeft(option.rect.left() + track_box_width)

        style.drawControl(QStyle.CE_ItemViewItem, text_option, painter)

        if row < num_headers:
            color = text_color if text_color is not None else (self._color_gray if row == 6 else text_option.palette.text().color())
            alignment = Qt.AlignCenter | Qt.TextWordWrap if row == 6 else Qt.AlignCenter
            painter.save()
            painter.setPen(color)
            painter.setFont(text_option.font)
            painter.drawText(text_option.rect, alignment, display_str)
            painter.restore()
        else:
            painter.save()
            if row < footer_row_idx:
                if is_center_aligned:
                    if not (option.state & (QStyle.State_HasFocus | QStyle.State_Selected)):
                        painter.setPen(text_color or self._color_gray)
                        painter.drawText(option.rect, Qt.AlignCenter, display_str)
                else:
                    painter.setPen(text_color or self._color_gray)
                    painter.setFont(text_option.font)
                    painter.drawText(text_option.rect, Qt.AlignRight | Qt.AlignVCenter, display_str)
            elif display_str:
                painter.setPen(text_color or text_option.palette.text().color())
                painter.setFont(text_option.font)
                painter.drawText(text_option.rect, Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, display_str)
            painter.restore()

        # 通過・運転停車の縦線描画
        if row >= num_headers and row < footer_row_idx and passenger_handling in (0, -1):
            if not (option.state & QStyle.State_HasFocus):
                painter.save()
                if passenger_handling == -1:  # 運転停車
                    painter.setPen(self._pen_unplanned)
                    x = option.rect.left() + 19
                    painter.drawLine(x, option.rect.top(), x, option.rect.bottom())
                else:  # 通過
                    painter.fillRect(option.rect.left() + 18, option.rect.top(), 2, option.rect.height(), self._color_gray)
                painter.restore()

        painter.save()
        painter.setPen(self._color_border)
        rect = option.rect
        painter.drawLine(rect.right(), rect.top(), rect.right(), rect.bottom())
        # 下部の枠線を描画
        if row == num_headers - 1 or row == footer_row_idx - 1 or row == footer_row_idx + 1:
            painter.setPen(self._color_gray) # 境界（行き先の下、または最後の駅の下、または備考の下）を少し濃い色で強調
            painter.drawLine(rect.left(), rect.bottom(), rect.right(), rect.bottom())
        elif row < num_headers:
            painter.drawLine(rect.left(), rect.bottom(), rect.right(), rect.bottom())
        elif num_headers <= row < footer_row_idx - 1:
            # 駅行間（最終駅行の前まで）の罫線描画
            row_idx = row - num_headers
            if hasattr(model, 'station_rows') and hasattr(model, 'full_stop_configs'):
                if 0 <= row_idx < len(model.station_rows) - 1:
                    station_row_data = model.station_rows[row_idx]
                    next_row_data = model.station_rows[row_idx + 1]
                    curr_stop_idx = station_row_data.get("stop_idx")
                    next_stop_idx = next_row_data.get("stop_idx")

                    if curr_stop_idx == next_stop_idx:
                        # 同一駅の発着行間: 破線
                        painter.setPen(self._pen_same_station_dash)
                        painter.drawLine(rect.left(), rect.bottom(), rect.right(), rect.bottom())
                    elif curr_stop_idx is not None and next_stop_idx is not None and curr_stop_idx < len(model.full_stop_configs) and next_stop_idx < len(model.full_stop_configs):
                        curr_cfg = model.full_stop_configs[curr_stop_idx]
                        next_cfg = model.full_stop_configs[next_stop_idx]
                        if curr_cfg.get("segment_id") != next_cfg.get("segment_id"):
                            # 部分区間の境界: 実線
                            painter.setPen(self._pen_segment_solid)
                            painter.drawLine(rect.left(), rect.bottom(), rect.right(), rect.bottom())

        # セルが選択されていれば濃い枠線を描画
        if option.state & QStyle.State_Selected:
            # ハイライト枠線の色と太さを設定
            painter.setPen(self._pen_selected)

            # 太さの分だけ内側に補正してセルの内側に枠線を描画
            rect = option.rect
            painter.drawRect(
                rect.x() + 0.5, rect.y() + 0.5, rect.width() - 1, rect.height() - 1
            )

        painter.restore()

    def sizeHint(self, option, index):
        # 1行あたりの標準的な高さを計算（フォント高さ＋上下パディングの目安）
        line_height = option.fontMetrics.height() + 8
        size = super().sizeHint(option, index)
        row = index.row()

        if row == 3: # 両数
            size.setHeight(max(line_height, 32))
        elif row == 6: # 行き先
            # 入力内容（折り返し数）に関わらず、高さを1行分の2倍に固定
            size.setHeight(line_height * 2)

        model = index.model()
        num_headers = len(model.row_headers) if hasattr(model, 'row_headers') else 0
        num_stations = len(model.station_rows) if hasattr(model, 'station_rows') else 0
        if row == num_headers + num_stations:
            # フッターも同様に3行分に固定
            size.setHeight(line_height * 3)
        elif row == num_headers + num_stations + 1:
            # 備考は4行分に固定
            size.setHeight(line_height * 4)
        return size

    def editorEvent(self, event, model, option, index):
        row, model = index.row(), index.model()
        num_headers = len(model.row_headers) if hasattr(model, 'row_headers') else 0

        # 番線表示エリア (左側15px) のクリック検知
        if event.type() == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton and row >= num_headers:
            if event.position().x() < option.rect.left() + 15:
                if self._is_track_editable(index, model):
                    self._show_track_menu(index, model, option.widget)
                    return True

        if event.type() == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton and index.row() == 1: # 運転日行
            self._show_diagram_picker_menu(index, model, option.widget)
            return True
        if event.type() == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton and index.row() == 2: # 運用番号行
            self._show_operation_picker_menu(index, model, option.widget)
            return True
        if event.type() == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton and index.row() == 4: # 種別・愛称行
            self._show_train_type_menu(index, model, option.widget)
            return True

        num_stations = len(model.station_rows) if hasattr(model, 'station_rows') else 0
        footer_row_idx = num_headers + num_stations
        if event.type() == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton and index.row() == footer_row_idx: # 連続する列車行
            self._show_subsequent_train_dialog(index, model, option.widget)
            return True
        if event.type() == QEvent.MouseButtonRelease and event.button() == Qt.LeftButton and index.row() == footer_row_idx + 1: # 備考行
            self._show_note_popup(index, model, option.widget)
            return True
        return super().editorEvent(event, model, option, index)

    def _show_subsequent_train_dialog(self, index, model, widget):
        from timetable.dialogs import SubsequentTrainDialog
        if not model.route_id or not model.diagram_id:
            return
        col = index.column()
        if col >= len(model.train_ids):
            return
        route = model.project.routes.get(model.route_id)
        if not route:
            return
        tbd = route.get("trains_by_diagram", {}).get(model.diagram_id, {})
        train_key = "inbound_trains" if model.direction == "inbound" else "outbound_trains"
        train_id = model.train_ids[col]

        d_train = tbd.get(train_key, {}).get(train_id)
        m_train = route.get(train_key, {}).get(train_id)

        if d_train:
            dialog = SubsequentTrainDialog(widget, model.project, d_train, m_train, model.diagram_id,
                                           model.route_id, model.direction)
            if dialog.exec() == QDialog.Accepted:
                model.setData(index, None, Qt.EditRole)

    def _show_train_type_menu(self, index, model, widget):
        train_id = model.train_ids[index.column()]
        route = model.project.routes.get(model.route_id)
        # 列車種別(train_type_id)は運行系統が持つマスタ列車情報を参照する
        train_key = "inbound_trains" if model.direction == "inbound" else "outbound_trains"
        current_id = route.get(train_key, {}).get(train_id, {}).get("train_type_id")
        picker = TrainTypePicker(widget, model.project, current_id)
        pos = widget.viewport().mapToGlobal(widget.visualRect(index).bottomLeft())
        picker.move(pos)
        if picker.exec() == QDialog.Accepted:
            selected_indexes = widget.selectedIndexes() if hasattr(widget, 'selectedIndexes') else []
            target_cols = [idx.column() for idx in selected_indexes if idx.row() == index.row()]
            if index.column() not in target_cols:
                target_cols = [index.column()]
            if len(target_cols) > 1:
                model.begin_batch()
            for col in target_cols:
                if 0 <= col < len(model.train_ids):
                    model.setData(model.index(index.row(), col), picker.selected_id, Qt.EditRole)
            if len(target_cols) > 1:
                model.end_batch()

    def _show_operation_picker_menu(self, index, model, widget):
        # 担当運用選択ポップアップを表示
        train_id = model.train_ids[index.column()]
        route_id = model.route_id
        diagram_id = model.diagram_id
        direction = model.direction
        picker = OperationPickerDialog(widget, model.project, diagram_id, route_id, direction, train_id)
        pos = widget.viewport().mapToGlobal(widget.visualRect(index).bottomLeft())
        picker.move(pos)
        picker.exec()
        col = index.column()
        if hasattr(model, '_update_paint_cache_for_col'):
            model._update_paint_cache_for_col(col)
        model.dataChanged.emit(
            model.index(0, col),
            model.index(model.rowCount() - 1, col),
            [Qt.DisplayRole, Qt.BackgroundRole, Qt.ForegroundRole]
        )

    def _show_diagram_picker_menu(self, index, model, widget):
        from timetable.dialogs import DiagramPicker
        selected_indexes = widget.selectedIndexes() if hasattr(widget, 'selectedIndexes') else []
        target_cols = [idx.column() for idx in selected_indexes if idx.row() == index.row()]
        if index.column() not in target_cols:
            target_cols = [index.column()]

        target_train_ids = [model.train_ids[col] for col in target_cols if 0 <= col < len(model.train_ids)]
        if not target_train_ids:
            return

        route_id = model.route_id
        diagram_id = model.diagram_id
        direction = model.direction

        picker = DiagramPicker(widget, model.project, target_train_ids, diagram_id, route_id, direction)
        # 表示位置をセルの左下に合わせる
        rect = widget.visualRect(index)
        pos = widget.viewport().mapToGlobal(rect.bottomLeft())
        picker.move(pos)
        if picker.exec() == QDialog.Accepted:
            # update_data は beginResetModel/endResetModel を呼び出して全体を再描画するため、
            # 選択セルがリセットされてしまう。現在の選択状態を保存して復元する。
            current_index = widget.currentIndex() if hasattr(widget, 'currentIndex') else None
            selected_indexes = widget.selectedIndexes() if hasattr(widget, 'selectedIndexes') else []
            # DiagramPickerがモデルを直接更新するため、ここではmodel.update_dataを呼び出す
            # model.update_dataはbeginResetModel/endResetModelを呼び出し、テーブル全体を再描画する
            model.update_data(route_id, diagram_id, direction)
            # 選択状態を復元する
            if current_index and current_index.isValid():
                restored_index = model.index(current_index.row(), current_index.column())
                if restored_index.isValid():
                    widget.setCurrentIndex(restored_index)
                    # 複数セルが選択されていた場合も復元する
                    if len(selected_indexes) > 1 and hasattr(widget, 'selectionModel'):
                        sel_model = widget.selectionModel()
                        if sel_model:
                            from PySide6.QtCore import QItemSelection, QItemSelectionModel
                            selection = QItemSelection()
                            for idx in selected_indexes:
                                r_idx = model.index(idx.row(), idx.column())
                                if r_idx.isValid():
                                    selection.select(r_idx, r_idx)
                            sel_model.select(selection, QItemSelectionModel.Select)


    def _show_note_popup(self, index, model, widget):
        train_id = model.train_ids[index.column()]
        route = model.project.routes.get(model.route_id)
        train_key = "inbound_trains" if model.direction == "inbound" else "outbound_trains"
        m_train = route.get(train_key, {}).get(train_id, {})
        current_note = m_train.get("note", "")

        picker = NotePopup(widget, current_note)
        rect = widget.visualRect(index)
        pos = widget.viewport().mapToGlobal(rect.topLeft())
        # セルの上側に表示されるよう、ポップアップの高さ(200px)分Y座標を引く
        picker.move(pos.x(), pos.y() - 200)

        if picker.exec() == QDialog.Accepted:
            new_note = picker.get_text()
            model.setData(index, new_note, Qt.EditRole)

    def _is_track_editable(self, index, model):
        row_idx = index.row() - len(model.row_headers)
        row_def = model.station_rows[row_idx]
        config = model.full_stop_configs[row_def["stop_idx"]]
        station_id = config.get("station_id") or getattr(model.project, "station_entry_to_station_id", {}).get(config.get("station_entry_id"))
        station_data = model.project.stations.get(station_id, {})
        return station_data.get("show_track_name", False)

    def _show_track_menu(self, index, model, widget):
        from timetable.model import TrackIdRole
        row, col = index.row(), index.column()
        num_headers = len(model.row_headers)
        row_def = model.station_rows[row - num_headers]
        config = model.full_stop_configs[row_def["stop_idx"]]
        station_id = config.get("station_id") or getattr(model.project, "station_entry_to_station_id", {}).get(config.get("station_entry_id"))
        station_data = model.project.stations.get(station_id, {})

        # 現在の番線IDを取得
        train_id = model.train_ids[col]
        route = model.project.routes.get(model.route_id)
        train_key = "inbound_trains" if model.direction == "inbound" else "outbound_trains"
        # 停車駅(stops)は運行系統が持つマスタ列車情報を参照する
        m_train = route.get(train_key, {}).get(train_id, {})
        stop = next((s for s in m_train.get("stops", []) if s.get("stop_idx") == row_def["stop_idx"]), None)
        current_track_id = stop.get("track_id") if stop else None

        picker = TrackPicker(widget, station_data, current_track_id)
        # 表示位置をセルの左下に合わせる
        rect = widget.visualRect(index)
        pos = widget.viewport().mapToGlobal(rect.bottomLeft())
        picker.move(pos)
        if picker.exec() == QDialog.Accepted: model.setData(index, picker.selected_id, TrackIdRole)

    def setEditorData(self, editor, index):
        super().setEditorData(editor, index)
        if isinstance(editor, QLineEdit):
            editor.deselect()
            editor.setCursorPosition(len(editor.text()))

    def setModelData(self, editor, model, index):
        super().setModelData(editor, model, index)

    def createEditor(self, parent, option, index):
        editor = super().createEditor(parent, option, index)
        # 「運転日」行 (index 1) はクリックでダイアログを開くためエディタ不要
        # 「運用番号」行 (index 2) はデリゲートで処理するためエディタ不要
        # 上記の行は編集不可
        if index.row() == 1 or index.row() == 2:
            return None

        if isinstance(editor, QLineEdit):
            # モデルに定義されたアライメントをエディタにも適用
            alignment = index.data(Qt.TextAlignmentRole)
            if alignment:
                editor.setAlignment(alignment)

            editor.installEventFilter(self)
            model = index.model()
            if hasattr(model, 'row_headers') and index.row() >= len(model.row_headers):
                if self._is_track_editable(index, model):
                    # 編集開始時に番線表示エリアを隠すため、入力テキストの開始位置を右にずらす
                    editor.setTextMargins(15, 0, 0, 0)
        return editor

    def eventFilter(self, obj, event):
        if event.type() == QEvent.KeyPress and event.key() in (Qt.Key_Return, Qt.Key_Enter) and isinstance(obj, QLineEdit):
            editor = obj
            view = self.parent()
            idx = view.currentIndex()
            r, c = idx.row(), idx.column()
            self.commitData.emit(editor)
            self.closeEditor.emit(editor, QAbstractItemDelegate.SubmitModelCache)
            QTimer.singleShot(0, lambda: view.move_to_next_cell_and_edit(r, c))
            return True
        return super().eventFilter(obj, event)
