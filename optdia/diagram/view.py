import copy
from PySide6.QtWidgets import QGraphicsView, QMenu, QMessageBox, QGraphicsPathItem, QToolTip
from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QPainter, QWheelEvent
from .scene import DiagramScene, DiagramHeaderScene, DiagramStationScene
from .dialogs import AddTrainDialog, delete_train, OperationPickerDialog, AddShuntingOperationDialog, DeleteShuntingOperationDialog, delete_shunting_operations, EditShuntingOperationDialog, SetTrackAllocationDialog
from previews.train_detail import TrainDetailPreviewDialog

# 運行ダイヤグラムの上部ビュー（時刻ヘッダー）
class DiagramHeaderView(QGraphicsView):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.scene = DiagramHeaderScene(self)
        self.setScene(self.scene)
        self.setRenderHint(QPainter.Antialiasing)
        self.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.setFixedHeight(20)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

    def update_header(self):
        self.scene.update_header()


# 運行ダイヤグラムの左側ビュー（駅名）
class DiagramStationView(QGraphicsView):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.scene = DiagramStationScene(self)
        self.setScene(self.scene)
        self.setRenderHint(QPainter.Antialiasing)
        self.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.setFixedWidth(120)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

    def update_stations(self, project, stations_data):
        self.scene.update_stations(project, stations_data)


# 運行ダイヤグラムのメインビュー
class DiagramView(QGraphicsView):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.scene = DiagramScene(self)
        self.setScene(self.scene)
        self.setRenderHint(QPainter.Antialiasing)
        self.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setMouseTracking(True)

    def update_diagram(self, project, selected_target: str, route_id: str, diagram_id: str,
            filter_train_type_id: str = None,
            filter_train_type_ids: set = None,
            filter_operation_ids: set = None,
            show_track_allocation_chart: bool = False,
            filter_direction: str = "both",
            grid_color: str = "gray",
            show_1min_grid: bool = False,
            accurate_minor_station_times: bool = False):
        return self.scene.update_diagram(project, selected_target, route_id, diagram_id,
                filter_train_type_id=filter_train_type_id,
                filter_train_type_ids=filter_train_type_ids,
                filter_operation_ids=filter_operation_ids,
                show_track_allocation_chart=show_track_allocation_chart,
                filter_direction=filter_direction,
                grid_color=grid_color,
                show_1min_grid=show_1min_grid,
                accurate_minor_station_times=accurate_minor_station_times)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        main_win = self.window()
        if hasattr(main_win, "diagram_height_combo"):
            if main_win.diagram_height_combo.currentData() == "auto":
                if hasattr(main_win, "_update_diagram_view"):
                    main_win._update_diagram_view()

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

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        if not self.scene or not self.scene.project:
            QToolTip.hideText()
            return

        scene_pos = self.mapToScene(event.pos())
        project = self.scene.project
        diagram_id = self.scene.diagram_id

        # 1. 構内入換にホバーしているか判定
        shunting_segs = self.scene.get_shunting_segments_at(scene_pos.x(), scene_pos.y(), tolerance=5.0)
        if shunting_segs:
            seg = shunting_segs[0]
            st_obj = project.stations.get(seg.get("station_id"), {})
            tracks = st_obj.get("tracks", {}) if isinstance(st_obj, dict) else {}
            orig_id = seg.get("origin_track", "")
            dest_id = seg.get("destination_track", "")
            orig_name = project.get_localized_text(tracks.get(orig_id, {}).get("track_name"), default=orig_id) if isinstance(tracks, dict) else orig_id
            dest_name = project.get_localized_text(tracks.get(dest_id, {}).get("track_name"), default=dest_id) if isinstance(tracks, dict) else dest_id
            op_id = seg.get("operation_id")
            diag_id = seg.get("diagram_id") or diagram_id
            op_info = project.diagrams.get(diag_id, {}).get("operations", {}).get(op_id, {}) if diag_id and op_id else {}
            op_num = op_info.get("operation_number", op_id or "")
            note = project.get_localized_text(seg.get("note"))
            tooltip_text = f"{orig_name}→{dest_name}\n{op_num}\n{note}"
            QToolTip.showText(event.globalPos(), tooltip_text, self)
            return

        # 2. 発着番線占有表の水平線分・点線にホバーしているか判定
        track_segs = self.scene.get_track_allocation_segments_at(scene_pos.x(), scene_pos.y(), tolerance=5.0)
        if track_segs:
            seg = track_segs[0]
            op_id = seg.get("operation_id")
            diag_id = seg.get("diagram_id") or diagram_id
            op_info = project.diagrams.get(diag_id, {}).get("operations", {}).get(op_id, {}) if diag_id and op_id else {}
            op_num = op_info.get("operation_number", op_id or "")
            if op_num:
                QToolTip.showText(event.globalPos(), str(op_num), self)
                return

        # 3. 列車のパスまたは折り返し接続パスにホバーしているか判定
        rect = QRectF(scene_pos.x() - 4.0, scene_pos.y() - 4.0, 8.0, 8.0)
        items = [i for i in self.scene.items(rect) if isinstance(i, QGraphicsPathItem)]
        if items:
            train_data = self._find_train_by_path_items(items)
            if train_data:
                route_id = train_data.get("route_id")
                direction = train_data.get("direction")
                train_id = train_data.get("train_id")
                route = project.routes.get(route_id, {})
                train_key = "inbound_trains" if direction == "inbound" else "outbound_trains"
                m_train = route.get(train_key, {}).get(train_id, {})
                d_train = route.get("trains_by_diagram", {}).get(diagram_id, {}).get(train_key, {}).get(train_id, {})

                train_number = m_train.get("train_number", "")
                tt_id = m_train.get("train_type_id")
                tt_short = project.get_localized_text(project.train_types.get(tt_id, {}).get("train_type_short_name")) if tt_id else ""
                named_num = m_train.get("named_train_number")
                named_str = f" {named_num}号" if named_num is not None else ""

                op_nums = []
                op_car_counts = []
                operations = project.diagrams.get(diagram_id, {}).get("operations", {}) if diagram_id else {}
                for op_entry in d_train.get("operations", []):
                    op_id = op_entry.get("operation_id") if isinstance(op_entry, dict) else op_entry
                    if not op_id:
                        continue
                    op_info = operations.get(op_id, {})
                    op_nums.append(str(op_info.get("operation_number", op_id)))
                    op_car_counts.append(op_info.get("car_count", 0) or 0)

                op_nums_str = "+".join(op_nums)
                car_count = d_train.get("car_count")
                if car_count is None:
                    car_count = sum(op_car_counts)
                note = project.get_localized_text(d_train.get("note")) or project.get_localized_text(m_train.get("note")) or ""

                tooltip_text = f"{train_number} ({tt_short}{named_str})\n{op_nums_str} {car_count}両\n{note}"
                QToolTip.showText(event.globalPos(), tooltip_text, self)
                return

            for item in items:
                data = item.data(Qt.UserRole)
                if isinstance(data, dict) and data.get("type") == "turnaround_connection":
                    op_id = data.get("operation_id")
                    diag_id = data.get("diagram_id") or diagram_id
                    op_info = project.diagrams.get(diag_id, {}).get("operations", {}).get(op_id, {}) if diag_id and op_id else {}
                    op_num = op_info.get("operation_number", op_id or "")
                    if op_num:
                        QToolTip.showText(event.globalPos(), str(op_num), self)
                        return

        QToolTip.hideText()

    def mouseDoubleClickEvent(self, event):
        super().mouseDoubleClickEvent(event)
        scene_pos = self.mapToScene(event.pos())
        rect = QRectF(scene_pos.x() - 4.0, scene_pos.y() - 4.0, 8.0, 8.0)
        items = [i for i in self.scene.items(rect) if isinstance(i, QGraphicsPathItem)]

        # 発着番線占有表エリアの垂直線分(構内入換)をダブルクリックしたか判定
        shunting_segs = self.scene.get_shunting_segments_at(scene_pos.x(), scene_pos.y(), tolerance=5.0)
        if shunting_segs:
            self._handle_edit_shunting_action(scene_pos, shunting_segs)
            return

        # 発着番線占有表エリアの水平線分・点線をダブルクリックしたか判定
        track_segs = self.scene.get_track_allocation_segments_at(scene_pos.x(), scene_pos.y(), tolerance=5.0)
        if track_segs:
            self._handle_set_track_action(scene_pos, track_segs)
            return

        # 列車の途中停車駅における発着番線占有表の水平線分をダブルクリックしたか判定
        train_track_seg = self.scene.get_train_track_segment_at(scene_pos.x(), scene_pos.y(), tolerance=5.0)
        if train_track_seg:
            self._handle_set_train_track_action(train_track_seg)
            return

        if items:
            train_data = self._find_train_by_path_items(items)
            if train_data:
                self._handle_train_detail_action(train_data)

    def contextMenuEvent(self, event):
        scene_pos = self.mapToScene(event.pos())

        # クリック位置の周辺に列車のパスが存在するか判定
        # 半径4pxの矩形領域内にあるQGraphicsPathItemを探索
        rect = QRectF(scene_pos.x() - 4.0, scene_pos.y() - 4.0, 8.0, 8.0)
        items = [i for i in self.scene.items(rect) if isinstance(i, QGraphicsPathItem)]

        # 発着番線占有表エリアの垂直線分(構内入換)を右クリックしたか判定
        shunting_segs = self.scene.get_shunting_segments_at(scene_pos.x(), scene_pos.y(), tolerance=5.0)

        if shunting_segs:
            # 駅構内入換の垂直パス上での専用コンテキストメニュー
            menu = QMenu(self)
            edit_shunting_action = menu.addAction("この構内入換を編集")
            delete_shunting_action = menu.addAction("この構内入換を削除")
            add_train_action = menu.addAction("ここに列車を追加")
            selected_action = menu.exec(event.globalPos())
            if selected_action == edit_shunting_action:
                self._handle_edit_shunting_action(scene_pos, shunting_segs)
            elif selected_action == delete_shunting_action:
                self._handle_delete_shunting_action(scene_pos, shunting_segs)
            elif selected_action == add_train_action:
                self._handle_add_train_action(scene_pos)
            return


        # 発着番線占有表エリアの水平線分・点線を右クリックしたか判定
        track_segs = self.scene.get_track_allocation_segments_at(scene_pos.x(), scene_pos.y(), tolerance=5.0)

        if track_segs:
            # 発着番線占有表エリアでの専用コンテキストメニュー
            menu = QMenu(self)
            set_track_action = menu.addAction("発着番線を設定")
            set_shunting_action = menu.addAction("ここに構内入換を設定")
            add_train_action = menu.addAction("ここに列車を追加")
            selected_action = menu.exec(event.globalPos())
            if selected_action == set_track_action:
                self._handle_set_track_action(scene_pos, track_segs)
            elif selected_action == set_shunting_action:
                self._handle_add_shunting_action(scene_pos, track_segs)
            elif selected_action == add_train_action:
                self._handle_add_train_action(scene_pos)
            return

        if items:
            # 列車のパスが存在する場合はパス上専用のコンテキストメニューを表示
            # クリック位置に最も近い列車を特定する
            train_data = self._find_train_by_path_items(items)
            train_track_seg = self.scene.get_train_track_segment_at(scene_pos.x(), scene_pos.y(), tolerance=5.0)
            menu = QMenu(self)
            train_detail_action = menu.addAction("列車の詳細")
            edit_train_action = menu.addAction("この列車を時刻表で編集")
            set_operation_action = menu.addAction("この列車の運用番号を設定")
            set_train_track_action = menu.addAction("発着番線を変更") if train_track_seg else None
            add_train_action = menu.addAction("ここに列車を追加")
            delete_train_action = menu.addAction("この列車を削除")
            selected_action = menu.exec(event.globalPos())
            if selected_action == train_detail_action and train_data is not None:
                self._handle_train_detail_action(train_data)
            elif selected_action == edit_train_action and train_data is not None:
                self._handle_edit_train_action(train_data)
            elif selected_action == set_operation_action and train_data is not None:
                self._handle_set_operation_action(train_data)
            elif set_train_track_action is not None and selected_action == set_train_track_action:
                self._handle_set_train_track_action(train_track_seg)
            elif selected_action == add_train_action:
                self._handle_add_train_action(scene_pos)
            elif selected_action == delete_train_action and train_data is not None:
                self._handle_delete_train_action(train_data)
            return

        menu = QMenu(self)
        add_train_action = menu.addAction("ここに列車を追加")
        selected_action = menu.exec(event.globalPos())

        if selected_action == add_train_action:
            self._handle_add_train_action(scene_pos)

    def _find_train_by_path_items(self, path_items):
        """
        path_itemsのリストから、rendered_trainsリスト内で対応する列車データを返す。
        対応する列車が見つからない場合はNoneを返す。
        """
        path_item_set = set(id(item) for item in path_items)
        for train_data in self.scene.rendered_trains:
            for p_item in train_data.get("path_items", []):
                if id(p_item) in path_item_set:
                    return train_data
        return None

    def _handle_train_detail_action(self, train_data):
        parent_widget = self.window()
        project = getattr(self.scene, "project", None)
        if parent_widget and hasattr(parent_widget, "project"):
            project = parent_widget.project
        route_id = train_data.get("route_id")
        direction = train_data.get("direction")
        train_id = train_data.get("train_id")
        if project and route_id and direction and train_id:
            dialog = TrainDetailPreviewDialog(parent_widget, project, route_id, direction, train_id)
            dialog.exec()

    def _handle_edit_train_action(self, train_data):
        main_win = self.window()
        if main_win and hasattr(main_win, "edit_train_in_timetable"):
            route_id = train_data.get("route_id")
            direction = train_data.get("direction")
            train_id = train_data.get("train_id")
            main_win.edit_train_in_timetable(route_id, direction, train_id)

    def _handle_set_operation_action(self, train_data):
        main_win = self.window()
        project = getattr(main_win, "project", getattr(self.scene, "project", None))
        diagram_id = getattr(self.scene, "diagram_id", None)
        if not diagram_id and hasattr(main_win, "diagram_selector_combo"):
            diagram_id = main_win.diagram_selector_combo.currentData()
        route_id = train_data.get("route_id")
        direction = train_data.get("direction")
        train_id = train_data.get("train_id")

        if project and diagram_id and route_id and direction and train_id:
            dialog = OperationPickerDialog(self, project, diagram_id, route_id, direction, train_id)
            if dialog.exec():
                if hasattr(main_win, "set_modified"):
                    main_win.set_modified(True)
                if hasattr(main_win, "_update_diagram_view"):
                    main_win._update_diagram_view()
                if hasattr(main_win, "timetable_model") and main_win.timetable_model:
                    main_win.timetable_model.update_data(
                        main_win.timetable_model.route_id,
                        main_win.timetable_model.diagram_id,
                        main_win.timetable_model.direction
                    )

    def _handle_add_train_action(self, scene_pos):
        # メインウィンドウを探索
        main_win = self.window()

        # diagram_line_comboで「選択中の運行系統」以外が選択されているかを判定
        is_route_selected = True
        if hasattr(main_win, "diagram_line_combo"):
            combo_text = main_win.diagram_line_combo.currentText()
            combo_data = main_win.diagram_line_combo.currentData()
            if combo_text != "選択中の運行系統" and combo_data != "route":
                is_route_selected = False

        if not is_route_selected:
            QMessageBox.critical(
                self,
                "エラー",
                "路線単位でダイヤグラムを表示している状態では列車を追加できません。\n"
                "列車を追加するには運行系統別のダイヤグラム表示に切り替えてください。"
            )
            return

        # 運行系統および運転ダイヤIDの取得
        project = getattr(main_win, "project", self.scene.project)
        route_id = getattr(self.scene, "route_id", None)
        diagram_id = getattr(self.scene, "diagram_id", None)
        history_manager = getattr(main_win, "history_manager", None)

        if not project or not route_id or not diagram_id:
            return

        # 最も近い駅と時刻の計算
        stations_data = getattr(self.scene, "stations_data", []) or []
        default_station_id = None
        if stations_data:
            closest_st = min(stations_data, key=lambda st: abs(st["y"] - scene_pos.y()))
            default_station_id = closest_st.get("station_id")

        scale_x = getattr(self.scene, "scale_x", 6.0)
        total_minutes = max(0, scene_pos.x() / scale_x)
        default_hour = int(total_minutes // 60)
        default_minute = int(round(total_minutes % 60))
        if default_minute == 60:
            default_minute = 0
            default_hour += 1

        dlg = AddTrainDialog(
            self,
            project=project,
            route_id=route_id,
            diagram_id=diagram_id,
            history_manager=history_manager,
            default_station_id=default_station_id,
            default_hour=default_hour,
            default_minute=default_minute
        )

        if dlg.exec():
            # プロジェクトの変更フラグを設定し、ビューを再描画
            if hasattr(main_win, "set_modified"):
                main_win.set_modified(True)
            if hasattr(main_win, "_update_diagram_view"):
                main_win._update_diagram_view()
            if hasattr(main_win, "timetable_model"):
                main_win.timetable_model.update_data(
                    main_win.timetable_model.route_id,
                    main_win.timetable_model.diagram_id,
                    main_win.timetable_model.direction
                )

    def _handle_delete_train_action(self, train_data):
        """
        ダイヤグラム上の列車パスを右クリックして「この列車を削除」を選択したときの処理。
        """
        if delete_train(self, train_data):
            # ビューの更新
            main_win = self.window()

            if hasattr(main_win, "set_modified"):
                main_win.set_modified(True)
            if hasattr(main_win, "_update_diagram_view"):
                main_win._update_diagram_view()
            if hasattr(main_win, "timetable_model"):
                main_win.timetable_model.update_data(
                    main_win.timetable_model.route_id,
                    main_win.timetable_model.diagram_id,
                    main_win.timetable_model.direction
                )

    def _handle_edit_shunting_action(self, scene_pos, shunting_segs: list):
        """
        発着番線占有表エリアの垂直パス（入換パス）を右クリックして
        「この構内入換を編集」を選択したとき、またはダブルクリックしたときの処理。
        """
        main_win = self.window()
        project = getattr(main_win, "project", getattr(self.scene, "project", None))
        diagram_id = getattr(self.scene, "diagram_id", None)
        if not diagram_id and hasattr(main_win, "diagram_selector_combo"):
            diagram_id = main_win.diagram_selector_combo.currentData()

        if not project or not diagram_id:
            return

        history_manager = getattr(main_win, "history_manager", None)

        scale_x = getattr(self.scene, "scale_x", 6.0)
        diag_ops = project.diagrams.get(diagram_id, {}).get("operations", {})

        # クリック位置に存在する入換パスに対応する shunting_operations を収集
        seen_keys = set()
        shunting_candidates = []  # list of (operation_id, shunting_index, shunting_entry)

        for seg in shunting_segs:
            op_id = seg.get("operation_id")
            if not op_id:
                continue
            op_info = diag_ops.get(op_id)
            if op_info is None:
                continue

            shunting_ops = op_info.get("shunting_operations", []) or []
            seg_x = seg.get("x", 0)
            seg_time_sec = (seg_x / scale_x) * 60.0

            for idx, sh in enumerate(shunting_ops):
                sh_time_str = sh.get("shunting_time", "")
                sh_parts = sh_time_str.split(":")
                try:
                    sh_sec = int(sh_parts[0]) * 3600 + int(sh_parts[1]) * 60 + (int(sh_parts[2]) if len(sh_parts) > 2 else 0)
                except (ValueError, IndexError):
                    continue

                if abs(sh_sec - seg_time_sec) <= 1.0:
                    key = (op_id, idx)
                    if key not in seen_keys:
                        seen_keys.add(key)
                        shunting_candidates.append((op_id, idx, sh))

        if not shunting_candidates:
            return

        # 編集対象を1件に絞る（複数件の場合は最初の1件を対象とする）
        op_id, sh_idx, sh_entry = shunting_candidates[0]

        # ターゲットセグメントのシーン座標 (x, y1, y2) を特定する
        target_seg_coords = None
        for seg in shunting_segs:
            if seg.get("operation_id") == op_id:
                seg_x = seg.get("x", 0)
                seg_time_sec = (seg_x / scale_x) * 60.0
                sh_time_str = sh_entry.get("shunting_time", "")
                sh_parts = sh_time_str.split(":")
                try:
                    sh_sec = int(sh_parts[0]) * 3600 + int(sh_parts[1]) * 60 + (int(sh_parts[2]) if len(sh_parts) > 2 else 0)
                except (ValueError, IndexError):
                    sh_sec = -1
                if abs(sh_sec - seg_time_sec) <= 1.0:
                    target_seg_coords = (seg.get("x", 0), seg.get("y1", 0), seg.get("y2", 0))
                    break

        # ターゲットと全く同じ位置 (x, y1, y2) の他セグメントから co_located_candidates を収集
        co_located_candidates = []
        if target_seg_coords is not None:
            tx, ty1, ty2 = target_seg_coords
            seen_co_keys = {(op_id, sh_idx)}
            # シーン上の全入換セグメントを対象に完全一致判定
            all_shunting_segs = getattr(self.scene, "shunting_segments", [])
            for seg in all_shunting_segs:
                sx = seg.get("x", 0)
                sy1 = seg.get("y1", 0)
                sy2 = seg.get("y2", 0)
                if abs(sx - tx) < 0.01 and abs(sy1 - ty1) < 0.01 and abs(sy2 - ty2) < 0.01:
                    co_op_id = seg.get("operation_id")
                    if not co_op_id:
                        continue
                    co_op_info = diag_ops.get(co_op_id)
                    if co_op_info is None:
                        continue
                    co_shunting_ops = co_op_info.get("shunting_operations", []) or []
                    co_seg_time_sec = (sx / scale_x) * 60.0
                    for co_idx, co_sh in enumerate(co_shunting_ops):
                        co_sh_time_str = co_sh.get("shunting_time", "")
                        co_sh_parts = co_sh_time_str.split(":")
                        try:
                            co_sh_sec = int(co_sh_parts[0]) * 3600 + int(co_sh_parts[1]) * 60 + (int(co_sh_parts[2]) if len(co_sh_parts) > 2 else 0)
                        except (ValueError, IndexError):
                            continue
                        if abs(co_sh_sec - co_seg_time_sec) <= 1.0:
                            key = (co_op_id, co_idx)
                            if key not in seen_co_keys:
                                seen_co_keys.add(key)
                                co_located_candidates.append((co_op_id, co_idx, co_sh))

        dlg = EditShuntingOperationDialog(
            self,
            project=project,
            diagram_id=diagram_id,
            operation_id=op_id,
            shunting_index=sh_idx,
            shunting_entry=sh_entry,
            history_manager=history_manager,
            co_located_entries=co_located_candidates,
        )

        if dlg.exec():
            if hasattr(main_win, "set_modified"):
                main_win.set_modified(True)
            if hasattr(main_win, "_update_diagram_view"):
                main_win._update_diagram_view()

    def _handle_set_train_track_action(self, train_track_seg: dict):
        """
        列車の途中停車駅における発着番線占有表の水平線分を右クリックして
        「発着番線を変更」を選択、またはダブルクリックしたときの処理。
        """
        main_win = self.window()
        project = getattr(main_win, "project", getattr(self.scene, "project", None))
        diagram_id = getattr(self.scene, "diagram_id", None)
        if not diagram_id and hasattr(main_win, "diagram_selector_combo"):
            diagram_id = main_win.diagram_selector_combo.currentData()

        if not project or not diagram_id:
            return

        station_id = train_track_seg.get("station_id")
        if not station_id:
            return

        history_manager = getattr(main_win, "history_manager", None)

        dlg = SetTrackAllocationDialog(
            self,
            project=project,
            diagram_id=diagram_id,
            station_id=station_id,
            history_manager=history_manager,
            train_track_seg=train_track_seg,
        )
        if dlg.exec():
            if hasattr(main_win, "set_modified"):
                main_win.set_modified(True)
            if hasattr(main_win, "_update_diagram_view"):
                main_win._update_diagram_view()

    def _handle_delete_shunting_action(self, scene_pos, shunting_segs: list):
        """
        発着番線占有表エリアの垂直パス（入換パス）を右クリックして
        「この構内入換を削除」を選択したときの処理。
        """
        main_win = self.window()
        project = getattr(main_win, "project", getattr(self.scene, "project", None))
        diagram_id = getattr(self.scene, "diagram_id", None)
        if not diagram_id and hasattr(main_win, "diagram_selector_combo"):
            diagram_id = main_win.diagram_selector_combo.currentData()

        if not project or not diagram_id:
            return

        history_manager = getattr(main_win, "history_manager", None)

        # 右クリック位置に存在する入換パスに対応する shunting_operations を収集
        # vertical_shunting_segs の各セグメントから (operation_id, shunting_index, shunting_entry) を集める
        # クリック位置のX座標から入換時刻を推定し、該当する shunting_operations を特定する
        scale_x = getattr(self.scene, "scale_x", 6.0)
        click_time_min = scene_pos.x() / scale_x
        click_time_sec = click_time_min * 60.0

        diag_ops = project.diagrams.get(diagram_id, {}).get("operations", {})

        # 重複を防ぐため、(operation_id, shunting_index) をキーとして収集
        seen_keys = set()
        shunting_candidates = []  # list of (operation_id, shunting_index, shunting_entry)

        for seg in shunting_segs:
            op_id = seg.get("operation_id")
            if not op_id:
                continue
            op_info = diag_ops.get(op_id)
            if op_info is None:
                continue

            shunting_ops = op_info.get("shunting_operations", []) or []
            # セグメントのx1はシーン上での入換時刻に対応するX座標
            seg_x = seg.get("x", 0)
            seg_time_sec = (seg_x / scale_x) * 60.0

            # この時刻に最も近い shunting_operation を探す（1秒以内）
            for idx, sh in enumerate(shunting_ops):
                sh_time_str = sh.get("shunting_time", "")
                sh_parts = sh_time_str.split(":")
                try:
                    sh_sec = int(sh_parts[0]) * 3600 + int(sh_parts[1]) * 60 + (int(sh_parts[2]) if len(sh_parts) > 2 else 0)
                except (ValueError, IndexError):
                    continue

                if abs(sh_sec - seg_time_sec) <= 1.0:
                    key = (op_id, idx)
                    if key not in seen_keys:
                        seen_keys.add(key)
                        shunting_candidates.append((op_id, idx, sh))

        if not shunting_candidates:
            return

        if len(shunting_candidates) == 1:
            # 1件のみ: 確認ダイアログ
            op_id, sh_idx, sh_entry = shunting_candidates[0]
            reply = QMessageBox.question(
                self,
                "確認",
                "この構内入換を削除しますか？",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No
            )
            if reply != QMessageBox.Yes:
                return
            delete_shunting_operations([(op_id, sh_idx, sh_entry)], project, diagram_id, history_manager)
        else:
            # 複数件: 選択ダイアログ
            dlg = DeleteShuntingOperationDialog(self, project, diagram_id, shunting_candidates)
            if dlg.exec():
                selected = dlg.get_selected_candidates()
                if selected:
                    delete_shunting_operations(selected, project, diagram_id, history_manager)

        if hasattr(main_win, "set_modified"):
            main_win.set_modified(True)
        if hasattr(main_win, "_update_diagram_view"):
            main_win._update_diagram_view()

    def _handle_set_track_action(self, scene_pos, track_segs: list):
        """
        発着番線占有表エリアの水平線分または点線を右クリックして
        「発着番線を設定」を選択、またはダブルクリックしたときの処理。
        """
        main_win = self.window()
        project = getattr(main_win, "project", getattr(self.scene, "project", None))
        diagram_id = getattr(self.scene, "diagram_id", None)
        if not diagram_id and hasattr(main_win, "diagram_selector_combo"):
            diagram_id = main_win.diagram_selector_combo.currentData()

        if not project or not diagram_id:
            return

        station_id = track_segs[0].get("station_id") if track_segs else None
        if not station_id:
            return

        history_manager = getattr(main_win, "history_manager", None)

        dlg = SetTrackAllocationDialog(
            self,
            project=project,
            diagram_id=diagram_id,
            station_id=station_id,
            track_segs=track_segs,
            history_manager=history_manager,
        )
        if dlg.exec():
            if hasattr(main_win, "set_modified"):
                main_win.set_modified(True)
            if hasattr(main_win, "_update_diagram_view"):
                main_win._update_diagram_view()

    def _handle_set_train_track_action(self, train_track_seg: dict):
        """
        列車の途中停車駅における発着番線占有表の水平線分を右クリックして
        「発着番線を変更」を選択、またはダブルクリックしたときの処理。
        """
        main_win = self.window()
        project = getattr(main_win, "project", getattr(self.scene, "project", None))
        diagram_id = getattr(self.scene, "diagram_id", None)
        if not diagram_id and hasattr(main_win, "diagram_selector_combo"):
            diagram_id = main_win.diagram_selector_combo.currentData()

        if not project or not diagram_id:
            return

        station_id = train_track_seg.get("station_id")
        if not station_id:
            return

        history_manager = getattr(main_win, "history_manager", None)

        dlg = SetTrackAllocationDialog(
            self,
            project=project,
            diagram_id=diagram_id,
            station_id=station_id,
            history_manager=history_manager,
            train_track_seg=train_track_seg,
        )
        if dlg.exec():
            if hasattr(main_win, "set_modified"):
                main_win.set_modified(True)
            if hasattr(main_win, "_update_diagram_view"):
                main_win._update_diagram_view()

    def _handle_add_shunting_action(self, scene_pos, track_segs: list):
        """
        発着番線占有表エリアの水平線分または点線を右クリックして
        「ここに構内入換を設定」を選択したときの処理。
        """
        main_win = self.window()
        project = getattr(main_win, "project", getattr(self.scene, "project", None))
        diagram_id = getattr(self.scene, "diagram_id", None)
        if not diagram_id and hasattr(main_win, "diagram_selector_combo"):
            diagram_id = main_win.diagram_selector_combo.currentData()

        if not project or not diagram_id:
            return

        # クリック位置に存在するセグメントから情報を集約する
        # station_id: 最初のセグメントの始点の駅ID
        # operation_ids: 重複を除いた車両運用IDのリスト（最大5件）
        station_id = track_segs[0].get("station_id") if track_segs else None
        if not station_id:
            return

        seen_op_ids = []
        for seg in track_segs:
            op_id = seg.get("operation_id")
            if op_id and op_id not in seen_op_ids:
                seen_op_ids.append(op_id)
                if len(seen_op_ids) >= 5:
                    break

        # クリック位置に対応する時刻を計算
        scale_x = getattr(self.scene, "scale_x", 6.0)
        click_time_min = scene_pos.x() / scale_x
        click_time_sec = click_time_min * 60.0

        history_manager = getattr(main_win, "history_manager", None)
        default_origin_track = track_segs[0].get("origin_track") if track_segs else None
        default_dest_track = track_segs[0].get("destination_track") if track_segs else None

        dlg = AddShuntingOperationDialog(
            self,
            project=project,
            diagram_id=diagram_id,
            station_id=station_id,
            operation_ids=seen_op_ids,
            click_time_sec=click_time_sec,
            history_manager=history_manager,
            default_origin_track=default_origin_track,
            default_dest_track=default_dest_track,
        )

        if dlg.exec():
            if hasattr(main_win, "set_modified"):
                main_win.set_modified(True)
            if hasattr(main_win, "_update_diagram_view"):
                main_win._update_diagram_view()

    def _handle_set_train_track_action(self, train_track_seg: dict):
        """
        列車の途中停車駅における発着番線占有表の水平線分を右クリックして
        「発着番線を変更」を選択、またはダブルクリックしたときの処理。
        """
        main_win = self.window()
        project = getattr(main_win, "project", getattr(self.scene, "project", None))
        diagram_id = getattr(self.scene, "diagram_id", None)
        if not diagram_id and hasattr(main_win, "diagram_selector_combo"):
            diagram_id = main_win.diagram_selector_combo.currentData()

        if not project or not diagram_id:
            return

        station_id = train_track_seg.get("station_id")
        if not station_id:
            return

        history_manager = getattr(main_win, "history_manager", None)

        dlg = SetTrackAllocationDialog(
            self,
            project=project,
            diagram_id=diagram_id,
            station_id=station_id,
            history_manager=history_manager,
            train_track_seg=train_track_seg,
        )
        if dlg.exec():
            if hasattr(main_win, "set_modified"):
                main_win.set_modified(True)
            if hasattr(main_win, "_update_diagram_view"):
                main_win._update_diagram_view()
