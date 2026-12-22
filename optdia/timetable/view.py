import re
from PySide6.QtCore import Qt, Signal, QRect, QModelIndex, QTimer
from PySide6.QtGui import QColor, QPainter, QFont, QFontMetrics, QIcon, QPen, QPalette, QKeySequence, QActionGroup
from PySide6.QtWidgets import QHeaderView, QStyleOptionHeader, QStyle, QTableView, QSizePolicy, QVBoxLayout, QLabel, QMenu, QDialog, QAbstractItemView
from .model import StopTypeRole

# 時刻表テーブルの垂直ヘッダーのビュー
class TimetableVerticalHeader(QHeaderView):
    # 左右のクリックを通知するためのカスタムシグナル (セクション番号, ボタンの種類)
    section_mouse_pressed = Signal(int, Qt.MouseButton)

    def __init__(self, parent=None):
        super().__init__(Qt.Vertical, parent)

        # 各行の高さのデフォルト値を24pxに縮小
        self.setMinimumSectionSize(24)
        self.setDefaultSectionSize(24)

        # 行の高さは固定のため ResizeToContents は設定しない
        # padding: top right bottom left (左8px = 縦線6px + 余白2px、右4px)
        self.setStyleSheet("QHeaderView::section { padding: 0px 4px 0px 8px; margin: 0px; }")
        self.setDefaultAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.setSectionsClickable(True)
        self.section_mouse_pressed.connect(self._on_section_clicked)
        self._section_cache = {}
        self._color_current_bg = QColor("#dddddd")
        self._color_border = QColor("#dddddd")
        self._color_gray = QColor("#999999")
        self._normal_font = QFont(self.font())
        self._normal_font.setBold(False)
        self._bold_font = QFont(self.font())
        self._bold_font.setBold(True)
        self._fm_normal = QFontMetrics(self._normal_font)

    def mousePressEvent(self, event):
        # クリックされた位置のセクション（列または行）のインデックスを取得
        index = self.logicalIndexAt(event.position().toPoint())

        if index != -1:
            # 左右のボタンを判定
            if event.button() == Qt.LeftButton:
                self.section_mouse_pressed.emit(index, Qt.LeftButton)
            elif event.button() == Qt.RightButton:
                self.section_mouse_pressed.emit(index, Qt.RightButton)

        # シングルクリックで行全体が自動選択されないようQHeaderViewのデフォルト処理をバイパス
        logicalIndex = self.logicalIndexAt(event.pos())
        if logicalIndex >= 0:
            self.sectionClicked.emit(logicalIndex)
        event.accept()

    def select_table_row(self, logicalIndex):
        view = self.parent()
        if not view:
            return
        model = self.model()
        if not model:
            return

        view.selectRow(logicalIndex)

    def _on_section_clicked(self, logicalIndex, button):
        model = self.model()
        if not model or not hasattr(model, 'row_headers') or not hasattr(model, 'station_rows'):
            return
        is_station_row = logicalIndex >= len(model.row_headers) and logicalIndex <= model.rowCount() - 3
        if is_station_row:
            row_idx = logicalIndex - len(model.row_headers)
            if 0 <= row_idx < len(model.station_rows):
                station_row_data = model.station_rows[row_idx]
                stop_idx = station_row_data.get("stop_idx")
                if stop_idx is not None and stop_idx < len(model.full_stop_configs):
                    config = model.full_stop_configs[stop_idx]
                    station_id = config.get("station_id") or getattr(model.project, "station_entry_to_station_id", {}).get(config.get("station_entry_id"))
                    if button == Qt.RightButton:
                        line_id = config.get("line_id")
                        station_entry_id = config.get("station_entry_id")

                        # コンテキストメニューの表示
                        from PySide6.QtGui import QCursor
                        menu = QMenu(self)
                        edit_station_action = menu.addAction("駅情報を編集")
                        show_timetable_action = menu.addAction("この駅の時刻表を表示")
                        select_row_action = menu.addAction("この行を選択")

                        action = menu.exec(QCursor.pos())
                        if not action:
                            return

                        if action == edit_station_action:
                            from dialogs.line_station import LineStationEditorDialog
                            dialog = LineStationEditorDialog(self.window(), model.project)
                            # 該当する路線を選択
                            if line_id and line_id in model.project.lines:
                                for r in range(dialog.line_list_widget.count()):
                                    if dialog.line_list_widget.item(r).data(Qt.UserRole) == line_id:
                                        dialog.line_list_widget.setCurrentRow(r)
                                        break
                            # 該当する駅を選択
                            if station_entry_id or station_id:
                                for r in range(dialog.station_list_widget.count()):
                                    item_seid = dialog.station_list_widget.item(r).data(Qt.UserRole)
                                    if (station_entry_id and item_seid == station_entry_id) or (station_id and item_seid == station_id):
                                        dialog.station_list_widget.setCurrentRow(r)
                                        break
                            dialog.exec()
                        elif action == show_timetable_action:
                            if station_id:
                                from previews.station_timetable import StationTimetablePreviewDialog
                                dialog = StationTimetablePreviewDialog(
                                    parent=self.window(),
                                    project=model.project,
                                    station_id=station_id,
                                    diagram_id=model.diagram_id,
                                    initial_route_id=model.route_id,
                                    initial_direction=model.direction
                                )
                                dialog.exec()
                        else:
                            self.select_table_row(logicalIndex)
                    elif station_id:
                        from previews.station_timetable import StationTimetablePreviewDialog
                        dialog = StationTimetablePreviewDialog(
                            parent=self.window(),
                            project=model.project,
                            station_id=station_id,
                            diagram_id=model.diagram_id,
                            initial_route_id=model.route_id,
                            initial_direction=model.direction
                        )
                        dialog.exec()
        else:
            self.select_table_row(logicalIndex)


    def _get_section_render_data(self, model, logicalIndex, base_font, fm_normal):
        cache_key = (id(model), logicalIndex)
        if hasattr(self, '_section_cache') and cache_key in self._section_cache:
            return self._section_cache[cache_key]

        display_text = str(model.headerData(logicalIndex, Qt.Vertical, Qt.DisplayRole) or "").strip()
        text_alignment = model.headerData(logicalIndex, Qt.Vertical, Qt.TextAlignmentRole) or (Qt.AlignRight | Qt.AlignVCenter)

        is_station_row = logicalIndex >= len(model.row_headers)
        line_color_hex = None
        is_signal = False
        is_major = False
        station_name_part = display_text
        suffix_part = ""
        station_name_width = 0
        suffix_width = 0
        space_width = 0

        if is_station_row:
            row_idx = logicalIndex - len(model.row_headers)
            if 0 <= row_idx < len(model.station_rows):
                station_row_data = model.station_rows[row_idx]
                line_color_hex = station_row_data.get("line_color", "#333333")
                config = model.full_stop_configs[station_row_data["stop_idx"]]
                station_id = config.get("station_id") or getattr(model.project, "station_entry_to_station_id", {}).get(config.get("station_entry_id"))
                station_data = model.project.stations.get(station_id, {})
                is_signal = station_data.get("is_signal_station", False)
                is_major = station_data.get("is_major_station", False)

                if is_major:
                    match = re.match(r"^(.*?)\s*(\[発\]|\s*\[着\])?\s*$", display_text)
                    station_name_part = match.group(1).strip() if match else display_text.strip()
                    suffix_part = match.group(2).strip() if match and match.group(2) else ""
                    bold_font = QFont(base_font)
                    bold_font.setBold(True)
                    fm_bold = QFontMetrics(bold_font)
                    station_name_width = fm_bold.horizontalAdvance(station_name_part)
                    suffix_width = fm_normal.horizontalAdvance(suffix_part) if suffix_part else 0
                    space_width = fm_normal.horizontalAdvance(" ") if station_name_part and suffix_part else 0

        data = {
            'is_station_row': is_station_row,
            'line_color': QColor(line_color_hex) if line_color_hex else None,
            'display_text': display_text,
            'text_alignment': text_alignment,
            'is_signal': is_signal,
            'is_major': is_major,
            'station_name_part': station_name_part,
            'suffix_part': suffix_part,
            'station_name_width': station_name_width,
            'suffix_width': suffix_width,
            'space_width': space_width,
        }
        if not hasattr(self, '_section_cache'):
            self._section_cache = {}
        self._color_current_bg = QColor("#dddddd")
        self._color_border = QColor("#dddddd")
        self._color_gray = QColor("#999999")
        self._normal_font = QFont(self.font())
        self._normal_font.setBold(False)
        self._bold_font = QFont(self.font())
        self._bold_font.setBold(True)
        self._fm_normal = QFontMetrics(self._normal_font)
        self._section_cache[cache_key] = data
        return data

    def paintSection(self, painter, rect, logicalIndex):
        model = self.model()
        if not model or not hasattr(model, 'row_headers') or not hasattr(model, 'station_rows'):
            super().paintSection(painter, rect, logicalIndex)
            return

        painter.save()

        # フォーカスされている（カレントセルがある）行の背景色を #dddddd にする
        view = self.parent()
        is_current = view and view.currentIndex().isValid() and view.currentIndex().row() == logicalIndex
        palette = self.palette()
        bg_color = self._color_current_bg if is_current else palette.button().color()

        # 標準のヘッダー描画(CE_Header)を使うと上下に線が出るため、背景と右側の境界線を個別に描画する
        # これにより上下の枠線が非表示になる
        painter.fillRect(rect, bg_color)
        painter.setPen(self._color_border)
        painter.drawLine(rect.right(), rect.top(), rect.right(), rect.bottom())

        base_font = self._normal_font
        fm_normal = self._fm_normal
        sec_data = self._get_section_render_data(model, logicalIndex, base_font, fm_normal)

        if sec_data['line_color']:
            painter.fillRect(rect.left(), rect.top(), 6, rect.height(), sec_data['line_color'])

        trailing_space_width = fm_normal.horizontalAdvance(" ")
        text_left_padding, text_right_padding = 8, 4
        text_draw_rect = QRect(rect.left() + text_left_padding, rect.top(),
                               rect.width() - text_left_padding - text_right_padding - trailing_space_width, rect.height())

        painter.setFont(base_font)
        painter.setPen(palette.buttonText().color())

        if sec_data['is_signal']:
            painter.setPen(self._color_gray)

        if sec_data['is_major']:
            total_text_width = sec_data['station_name_width'] + sec_data['space_width'] + sec_data['suffix_width']
            start_x = text_draw_rect.right() - total_text_width

            painter.setFont(self._bold_font)
            painter.drawText(start_x, text_draw_rect.top(), sec_data['station_name_width'], text_draw_rect.height(),
                             Qt.AlignRight | Qt.AlignVCenter, sec_data['station_name_part'])
            if sec_data['suffix_part']:
                painter.setFont(base_font)
                painter.drawText(start_x + sec_data['station_name_width'] + sec_data['space_width'], text_draw_rect.top(),
                                 sec_data['suffix_width'], text_draw_rect.height(),
                                 Qt.AlignRight | Qt.AlignVCenter, sec_data['suffix_part'])
        else:
            painter.drawText(text_draw_rect, sec_data['text_alignment'], sec_data['display_text'])

        painter.restore()

# 時刻表テーブルの水平ヘッダーのビュー
class TimetableHorizontalHeader(QHeaderView):
    def __init__(self, parent=None):
        super().__init__(Qt.Horizontal, parent)
        self.setFixedHeight(12)
        self.setDefaultSectionSize(60)
        self.setSectionResizeMode(QHeaderView.Fixed)
        self.setSectionsMovable(True)
        self.setSectionsClickable(True)

        self.draggable_icon = QIcon(":/assets/draggable.png")
        self._color_bg = QColor("#f7f7f7")
        self._color_border = QColor("#dddddd")
        icon_width = 10
        icon_height = 8
        self._draggable_pixmap = self.draggable_icon.pixmap(icon_width, icon_height)
        self._icon_offset_x = (self.defaultSectionSize() - icon_width) // 2
        self._icon_offset_y = (self.height() - icon_height) // 2
        self._train_num_font = QFont(self.font())
        self._train_num_font.setPixelSize(10)

        self.sectionClicked.connect(self._on_section_clicked)

    def _on_section_clicked(self, logicalIndex):
        view = self.parent()
        if not view:
            return
        model = view.model()
        if not model:
            return
        # 水平ヘッダーがクリックされたときにその列のセルを全て選択状態にする
        view.selectColumn(logicalIndex)

    def paintSection(self, painter, rect, logicalIndex):
        painter.save()
        painter.fillRect(rect, self._color_bg)
        painter.setPen(self._color_border)
        painter.drawLine(rect.right(), rect.top(), rect.right(), rect.bottom())

        view = self.parent()
        show_train_num = False
        train_num_str = ""
        train_num_color = None
        if view and view.rowHeight(0) > 0 and view.rowViewportPosition(0) + view.rowHeight(0) <= 0:
            model = view.model()
            paint_cache = getattr(model, '_paint_cache', None) if model else None
            if paint_cache and 0 <= logicalIndex < len(paint_cache) and len(paint_cache[logicalIndex]) > 0:
                display_str, text_color, *_ = paint_cache[logicalIndex][0]
                show_train_num = True
                train_num_str = display_str or ""
                train_num_color = text_color

        if show_train_num:
            if train_num_str:
                painter.setFont(self._train_num_font)
                painter.setPen(train_num_color if train_num_color is not None else self.palette().text().color())
                painter.drawText(rect, Qt.AlignCenter, train_num_str)
            painter.restore()
            return

        painter.restore()

        # ヘッダーセルの中央にアイコンを描画
        painter.drawPixmap(rect.left() + self._icon_offset_x, rect.top() + self._icon_offset_y, self._draggable_pixmap)

# メインウィンドウの時刻表テーブルのビュー
class TimetableView(QTableView):
    def __init__(self, parent=None):
        super().__init__(parent)

        # スクロールをセル単位からピクセル単位に変更
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)

        # パレットの設定を行う
        self.init_palette()

        # 縦スクロール時に1行目の表示状態に応じて水平ヘッダーを再描画する
        self.verticalScrollBar().valueChanged.connect(lambda: self.horizontalHeader().viewport().update())

    def init_palette(self):
        # パレットを取得して選択色を書き換える
        palette = self.palette()

        # 選択中の背景色と文字色を設定
        palette.setColor(QPalette.ColorRole.Highlight, QColor("#99ccff"))

        # 自身（テーブルビュー）にパレットを適用
        self.setPalette(palette)

    def setModel(self, model):
        old_model = self.model()
        if old_model:
            try:
                old_model.modelReset.disconnect(self._schedule_update_row_heights)
                old_model.layoutChanged.disconnect(self._schedule_update_row_heights)
                old_model.dataChanged.disconnect(self._on_model_data_changed)
            except Exception:
                pass
        super().setModel(model)
        if model:
            model.modelReset.connect(self._schedule_update_row_heights)
            model.layoutChanged.connect(self._schedule_update_row_heights)
            model.dataChanged.connect(self._on_model_data_changed)

        # テーブルの外観設定
        self.setStyleSheet("QTableView, QHeaderView { font-size: 12px; }")
        self.setShowGrid(False)

        # セルの選択（カレント）状態が変わったときに垂直ヘッダーを再描画して背景色を更新する
        self.selectionModel().currentChanged.connect(lambda: self.verticalHeader().update())

        self.setup_horizontal_header()
        self._schedule_update_row_heights()

    def _on_model_data_changed(self, topLeft, bottomRight, roles=None):
        if not topLeft.isValid() or topLeft.row() == 0:
            self.horizontalHeader().viewport().update()

    def _schedule_update_row_heights(self):
        QTimer.singleShot(0, self.update_row_heights)
        self.horizontalHeader().viewport().update()

    def update_row_heights(self):
        """時刻表テーブルの各行の高さを設定する"""
        model = self.model()
        if not model or not hasattr(model, 'row_headers') or not hasattr(model, 'station_rows'):
            return
        v_header = self.verticalHeader()
        if hasattr(v_header, '_section_cache'):
            v_header._section_cache.clear()
        base_height = v_header.defaultSectionSize()

        num_headers = len(model.row_headers)
        num_stations = len(model.station_rows)
        total_rows = model.rowCount()

        # 全ての行（時刻表示行含む）をまずデフォルトの高さ（1行分）にリセット
        for r in range(total_rows):
            v_header.resizeSection(r, base_height)

        # 「行き先」行: 2行分の高さ
        if "行き先" in model.row_headers:
            dest_row = model.row_headers.index("行き先")
            if dest_row < total_rows:
                v_header.resizeSection(dest_row, base_height * 2)

        # 「連続する列車」行: 3行分の高さ
        subsequent_row = num_headers + num_stations
        if subsequent_row < total_rows:
            v_header.resizeSection(subsequent_row, base_height * 3)

        # 「備考」行: 4行分の高さ
        note_row = num_headers + num_stations + 1
        if note_row < total_rows:
            v_header.resizeSection(note_row, base_height * 4)

    def setup_horizontal_header(self):
        h_header = TimetableHorizontalHeader(self)
        h_header.sectionMoved.connect(self._on_section_moved)
        self.setHorizontalHeader(h_header)
        h_header.setVisible(True)

    def _on_section_moved(self, logicalIndex, oldVisualIndex, newVisualIndex):
        if oldVisualIndex == newVisualIndex:
            return

        from PySide6.QtCore import QTimer
        # sectionMovedイベントハンドラ実行中のオブジェクト自己破壊によるSegfaultを防ぐため遅延実行する
        QTimer.singleShot(0, lambda: self._perform_reorder(oldVisualIndex, newVisualIndex))

    def _perform_reorder(self, old_idx, new_idx):
        model = self.model()
        if not model:
            return
        model.move_train(old_idx, new_idx)
        self.setup_horizontal_header()

    def move_to_next_cell_and_edit(self, row=None, col=None):
        model = self.model()
        if row is None or col is None:
            current = self.currentIndex()
            if not current.isValid(): return False
            next_index = model._get_next_editable_index(current)
        else:
            next_index = model.index(row + 1, col)

        if next_index.isValid():
            self.setCurrentIndex(next_index)
            if hasattr(model, 'row_headers') and next_index.row() >= len(model.row_headers):
                self.edit(next_index)
            return True
        return False

    def wheelEvent(self, event: QWheelEvent):
        # Shiftキーが押されているときは横スクロール
        if event.modifiers() == Qt.KeyboardModifier.ShiftModifier:
            # ホイールの回転量を取得
            angle_delta = event.angleDelta().y()
            # 水平スクロールバーを取得
            hbar = self.horizontalScrollBar()
            if hbar:
                # 現在の値から、回転量に応じて値を増減させる
                hbar.setValue(hbar.value() - angle_delta)
            # イベントを処理したことをシステムに伝える
            event.accept()
        else:
            # Shiftが押されていないときは通常の上下スクロール
            super().wheelEvent(event)

    def keyPressEvent(self, event):
        model = self.model()
        if not model:
            super().keyPressEvent(event)
            return

        current = self.currentIndex()
        num_headers = len(model.row_headers) if hasattr(model, 'row_headers') else 0
        num_stations = len(model.station_rows) if hasattr(model, 'station_rows') else 0
        footer_subsequent_row = num_headers + num_stations
        footer_note_row = num_headers + num_stations + 1

        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            if current.isValid():
                r = current.row()
                delegate = self.itemDelegate(current)
                if hasattr(delegate, "_show_diagram_picker_menu") and r == 1:
                    delegate._show_diagram_picker_menu(current, model, self)
                    return
                elif hasattr(delegate, "_show_operation_picker_menu") and r == 2:
                    delegate._show_operation_picker_menu(current, model, self)
                    return
                elif hasattr(delegate, "_show_train_type_menu") and r == 4:
                    delegate._show_train_type_menu(current, model, self)
                    return
                elif hasattr(delegate, "_show_subsequent_train_dialog") and r == footer_subsequent_row:
                    delegate._show_subsequent_train_dialog(current, model, self)
                    return
                elif hasattr(delegate, "_show_note_popup") and r == footer_note_row:
                    delegate._show_note_popup(current, model, self)
                    return

            if self.move_to_next_cell_and_edit():
                return

        elif event.matches(QKeySequence.Cut) or (event.modifiers() == Qt.ControlModifier and event.key() == Qt.Key_X):
            if self.cut_selection():
                return

        elif event.matches(QKeySequence.Copy) or (event.modifiers() == Qt.ControlModifier and event.key() == Qt.Key_C):
            if self.copy_selection():
                return

        elif event.matches(QKeySequence.Paste) or (event.modifiers() == Qt.ControlModifier and event.key() == Qt.Key_V):
            if self.paste_selection():
                return

        elif event.key() == Qt.Key_Delete:
            if self.clear_selected_cells():
                return

        super().keyPressEvent(event)

    def clear_selected_cells(self):
        """選択されているセル（運転日行以外）のデータをクリアし、履歴イベントを登録する"""
        model = self.model()
        if not model or not hasattr(model, 'project') or not model.route_id or not model.diagram_id:
            return False

        indexes = self.selectedIndexes()
        if not indexes:
            return False

        from core.events import (
            ChangeTrainNumberEvent, RemoveTrainOperationEvent,
            ChangeTrainCarCountEvent, ChangeTrainTypeEvent,
            ChangeTrainNamedNumberEvent, ChangeTrainDestinationEvent,
            RemoveTrainStopEvent, ChangeTrainStopEvent,
            RemoveSubsequentTrainEvent, ChangeTrainNoteEvent
        )
        import copy

        num_headers = len(model.row_headers)
        num_stations = len(model.station_rows)
        footer_subsequent_row = num_headers + num_stations
        footer_note_row = num_headers + num_stations + 1

        route = model.project.routes.get(model.route_id, {})
        tbd = route.get("trains_by_diagram", {}).get(model.diagram_id, {})
        train_key = "inbound_trains" if model.direction == "inbound" else "outbound_trains"
        d_trains = tbd.get(train_key, {})
        m_trains = route.get(train_key, {})

        # 列ごとに選択されたインデックスを整理
        cols_map = {}
        for idx in indexes:
            cols_map.setdefault(idx.column(), []).append(idx)

        events_to_push = []
        affected_cols = set()

        for col, col_indexes in cols_map.items():
            if col >= len(model.train_ids):
                continue
            train_id = model.train_ids[col]
            d_train = d_trains.get(train_id)
            m_train = m_trains.get(train_id)
            if not d_train or not m_train:
                continue

            col_changed = False
            col_events = []

            # 行ごとにソート
            col_indexes.sort(key=lambda x: x.row())

            # ストップ変更処理用の事前スナップショット（駅行が含まれる場合）
            all_stops_before = {s["stop_idx"]: copy.deepcopy(s) for s in m_train.get("stops", []) if "stop_idx" in s}

            for idx in col_indexes:
                row = idx.row()
                if row == 1:
                    # 運転日行はクリア対象外
                    continue

                if row == 0:  # 列車番号
                    old_num = m_train.get("train_number", "")
                    if old_num != "":
                        m_train["train_number"] = ""
                        col_events.append(ChangeTrainNumberEvent(model.route_id, model.direction, train_id, old_num, ""))
                        col_changed = True

                elif row == 2:  # 運用番号
                    ops = d_train.get("operations", [])
                    if ops:
                        for i, op in reversed(list(enumerate(ops))):
                            col_events.append(RemoveTrainOperationEvent(model.route_id, model.direction, train_id, model.diagram_id, i, op))
                        d_train["operations"] = []
                        col_changed = True

                elif row == 3:  # 両数
                    old_val = d_train.get("car_count")
                    if old_val is not None:
                        d_train["car_count"] = None
                        col_events.append(ChangeTrainCarCountEvent(model.route_id, model.direction, train_id, model.diagram_id, old_val, None))
                        col_changed = True

                elif row == 4:  # 種別・愛称
                    old_val = m_train.get("train_type_id")
                    if old_val is not None:
                        m_train["train_type_id"] = None
                        col_events.append(ChangeTrainTypeEvent(model.route_id, model.direction, train_id, old_val, None))
                        col_changed = True

                elif row == 5:  # 号数
                    old_val = m_train.get("named_train_number")
                    if old_val is not None:
                        m_train["named_train_number"] = None
                        col_events.append(ChangeTrainNamedNumberEvent(model.route_id, model.direction, train_id, old_val, None))
                        col_changed = True

                elif row == 6:  # 行き先
                    old_val = d_train.get("destination")
                    if old_val is not None:
                        lang = model.project.metadata.get("language")
                        col_events.append(ChangeTrainDestinationEvent(model.route_id, model.direction, train_id, model.diagram_id, old_val, None, lang=lang))
                        d_train["destination"] = None
                        col_changed = True

                elif row == footer_subsequent_row:  # 連続する列車
                    subs = d_train.get("subsequent_trains", [])
                    if subs:
                        for i, sub in reversed(list(enumerate(subs))):
                            col_events.append(RemoveSubsequentTrainEvent(model.route_id, model.direction, train_id, model.diagram_id, i, sub))
                        d_train["subsequent_trains"] = []
                        col_changed = True

                elif row == footer_note_row:  # 備考
                    old_note = m_train.get("note")
                    if old_note and model.project.get_localized_text(old_note) != "":
                        lang = model.project.metadata.get("language")
                        col_events.append(ChangeTrainNoteEvent(model.route_id, model.direction, train_id, old_note, {}, lang=lang))
                        m_train["note"] = {}
                        col_changed = True

                elif num_headers <= row < footer_subsequent_row:  # 駅行
                    row_idx = row - num_headers
                    if 0 <= row_idx < len(model.station_rows):
                        row_def = model.station_rows[row_idx]
                        stop_idx = row_def["stop_idx"]
                        config = model.full_stop_configs[stop_idx]
                        station_id = config.get("station_id") or getattr(model.project, "station_entry_to_station_id", {}).get(config.get("station_entry_id"))
                        station_data = model.project.stations.get(station_id, {})
                        is_seg_boundary = config.get("is_segment_start") or config.get("is_segment_end")
                        show_arr = is_seg_boundary or station_data.get("show_arrival_time", False)

                        stop = next((s for s in m_train.get("stops", []) if s.get("stop_idx") == stop_idx), None)
                        if stop:
                            time_key = "arrival_time" if row_def["type"] == "arr" else "departure_time"
                            if stop.get(time_key) is not None:
                                stop[time_key] = None
                                col_changed = True
                                # 中間駅で着時刻非表示の場合、発時刻のクリアに合わせて着時刻もクリア
                                if row_def["type"] == "dep" and not is_seg_boundary and not show_arr:
                                    stop["arrival_time"] = None

            # 駅行の変更差分をイベント化
            if col_changed and "stops" in m_train:
                # 完全に発着時刻が空になったstopの整理
                new_stops = []
                for s in m_train["stops"]:
                    s_idx = s.get("stop_idx")
                    old_s = all_stops_before.get(s_idx)
                    arr = s.get("arrival_time")
                    dep = s.get("departure_time")
                    if arr is None and dep is None:
                        # 全時刻がNoneになった場合はリストから削除
                        if old_s is not None:
                            old_idx = list(all_stops_before.keys()).index(s_idx)
                            col_events.append(RemoveTrainStopEvent(model.route_id, model.direction, train_id, old_idx, old_s))
                    else:
                        new_stops.append(s)
                        if old_s != s:
                            col_events.append(ChangeTrainStopEvent(model.route_id, model.direction, train_id, s_idx, old_s, s))
                m_train["stops"] = new_stops

            if col_changed:
                events_to_push.extend(col_events)
                affected_cols.add(col)

        if events_to_push:
            if model.history_manager:
                model.history_manager.push_events(events_to_push)
            model.clear_destination_cache()
            for col in affected_cols:
                train_id = model.train_ids[col]
                m_train = m_trains.get(train_id)
                if m_train:
                    model._normalize_train_stops(m_train)
                if hasattr(model, '_update_paint_cache_for_col'):
                    model._update_paint_cache_for_col(col)
                model.dataChanged.emit(
                    model.index(0, col),
                    model.index(model.rowCount() - 1, col),
                    [Qt.DisplayRole, Qt.EditRole, Qt.ForegroundRole, Qt.BackgroundRole, StopTypeRole]
                )
            return True

        return False

    def contextMenuEvent(self, event):
        index = self.indexAt(event.pos())
        if not index.isValid():
            super().contextMenuEvent(event)
            return

        model = self.model()
        if not model or not hasattr(model, 'train_ids') or not model.route_id or not model.diagram_id:
            super().contextMenuEvent(event)
            return

        col = index.column()
        row = index.row()
        if col < 0 or col >= len(model.train_ids):
            super().contextMenuEvent(event)
            return

        # 選択されている列の集合を取得
        selected_indexes = self.selectedIndexes()
        if index in selected_indexes:
            selected_cols = sorted(list(set(idx.column() for idx in selected_indexes if 0 <= idx.column() < len(model.train_ids))))
        else:
            selected_cols = [col]

        if not selected_cols:
            selected_cols = [col]

        menu = QMenu(self)

        # クリップボード操作項目
        copy_action = menu.addAction("コピー")
        cut_action = menu.addAction("切り取り")
        paste_action = menu.addAction("貼り付け")
        menu.addSeparator()

        # 共通列車操作項目
        add_left_action = menu.addAction("左に列車を追加")
        add_right_action = menu.addAction("右に列車を追加")
        dup_action = menu.addAction("この列車を複製")
        dup_cond_action = menu.addAction("条件を指定して列車を複製")
        del_action = menu.addAction("この列車を削除")

        # 各駅停車時刻のセルの場合は、「客扱い情報」と「この駅で列車を分割」を後ろに追加
        passenger_menu = None
        split_action = None
        stop_action = None
        pass_action = None
        op_stop_action = None

        if hasattr(model, 'row_headers') and hasattr(model, 'station_rows'):
            if len(model.row_headers) <= row < len(model.row_headers) + len(model.station_rows):
                menu.addSeparator()

                passenger_menu = QMenu("客扱い情報", menu)
                group = QActionGroup(self)

                current_value = index.data(StopTypeRole)
                if current_value is None:
                    current_value = 1  # デフォルトは停車

                stop_action = passenger_menu.addAction("停車")
                stop_action.setCheckable(True)
                stop_action.setData(1)
                group.addAction(stop_action)
                if current_value == 1:
                    stop_action.setChecked(True)

                pass_action = passenger_menu.addAction("通過")
                pass_action.setCheckable(True)
                pass_action.setData(0)
                group.addAction(pass_action)
                if current_value == 0:
                    pass_action.setChecked(True)

                op_stop_action = passenger_menu.addAction("運転停車")
                op_stop_action.setCheckable(True)
                op_stop_action.setData(-1)
                group.addAction(op_stop_action)
                if current_value == -1:
                    op_stop_action.setChecked(True)

                menu.addMenu(passenger_menu)
                split_action = menu.addAction("この駅で列車を分割")

        selected_action = menu.exec(event.globalPos())
        if not selected_action:
            return

        from .dialogs import (
            add_empty_trains, duplicate_trains, DuplicateTrainWithConditionsDialog,
            delete_trains, split_train_at_cell
        )

        if selected_action == copy_action:
            self.copy_selection()
        elif selected_action == cut_action:
            self.cut_selection()
        elif selected_action == paste_action:
            self.paste_selection()
        elif selected_action == add_left_action:
            add_empty_trains(model, selected_cols, "left")
        elif selected_action == add_right_action:
            add_empty_trains(model, selected_cols, "right")
        elif selected_action == dup_action:
            duplicate_trains(model, selected_cols, offset_minutes=0, duplicate_subsequent=False)
        elif selected_action == dup_cond_action:
            dialog = DuplicateTrainWithConditionsDialog(self)
            if dialog.exec() == QDialog.Accepted:
                offset_min = dialog.get_offset_minutes()
                dup_subs = dialog.should_duplicate_subsequent()
                t_inc = dialog.get_train_num_increment()
                n_inc = dialog.get_named_num_increment()
                repeat_sec = dialog.get_repeat_until_time_seconds() if dialog.is_repeat_until_enabled() else None
                duplicate_trains(
                    model, selected_cols,
                    offset_minutes=offset_min,
                    duplicate_subsequent=dup_subs,
                    train_num_inc=t_inc,
                    named_num_inc=n_inc,
                    repeat_until_seconds=repeat_sec
                )
        elif selected_action == del_action:
            delete_trains(self, model, selected_cols)
        elif selected_action in (stop_action, pass_action, op_stop_action):
            new_val = selected_action.data()
            target_indexes = [idx for idx in selected_indexes if len(model.row_headers) <= idx.row() < len(model.row_headers) + len(model.station_rows)]
            if not target_indexes or index not in selected_indexes:
                target_indexes = [index]
            if len(target_indexes) > 1:
                model.begin_batch()
            for tgt_idx in target_indexes:
                model.setData(tgt_idx, new_val, StopTypeRole)
            if len(target_indexes) > 1:
                model.end_batch()
        elif selected_action == split_action:
            split_train_at_cell(self, model, index, selected_cols)

    def copy_selection(self) -> bool:
        """選択されているセルのデータをクリップボードにコピーする"""
        model = self.model()
        if not model or not hasattr(model, 'copy_cells'):
            return False
        selected_indexes = self.selectedIndexes()
        if not selected_indexes:
            current = self.currentIndex()
            if current.isValid():
                selected_indexes = [current]
            else:
                return False
        return model.copy_cells(selected_indexes)

    def cut_selection(self) -> bool:
        """選択されているセルのデータをコピーし、クリアする"""
        if self.copy_selection():
            self.clear_selected_cells()
            return True
        return False

    def paste_selection(self) -> bool:
        """クリップボードのデータをカレントセル（または選択セルの左上）へ貼り付ける"""
        model = self.model()
        if not model or not hasattr(model, 'paste_cells'):
            return False
        selected_indexes = self.selectedIndexes()
        target_shape = None
        if selected_indexes:
            min_r = min(idx.row() for idx in selected_indexes)
            max_r = max(idx.row() for idx in selected_indexes)
            min_c = min(idx.column() for idx in selected_indexes)
            max_c = max(idx.column() for idx in selected_indexes)
            start_index = model.index(min_r, min_c)
            target_shape = (max_r - min_r + 1, max_c - min_c + 1)
        else:
            start_index = self.currentIndex()

        if not start_index.isValid():
            return False
        return model.paste_cells(start_index, target_shape=target_shape, parent_widget=self.window())


