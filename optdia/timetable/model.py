import re
import json
from typing import Optional, List, Dict, Any, Tuple
import copy
from PySide6.QtCore import Qt, QAbstractTableModel, QModelIndex, QTimer, Signal, QMimeData, QByteArray
from PySide6.QtGui import QColor, QClipboard
from PySide6.QtWidgets import QApplication, QMessageBox
from core.project import OptDiaProject, generate_random_id
from core.history_manager import HistoryManager
from core.events import (
    BaseTrainEvent, AddTrainEvent, RemoveTrainEvent, ReorderTrainsEvent, ChangeTrainNumberEvent,
    AddTrainDiagramEvent, RemoveTrainDiagramEvent, AddTrainOperationEvent,
    RemoveTrainOperationEvent, ChangeTrainOperationEvent, ChangeTrainCarCountEvent,
    ChangeTrainTypeEvent, ChangeTrainNamedNumberEvent, ChangeTrainDestinationEvent,
    AddTrainStopEvent, RemoveTrainStopEvent, ChangeTrainStopEvent,
    AddSubsequentTrainEvent, RemoveSubsequentTrainEvent, ChangeSubsequentTrainEvent,
    ChangeTrainNoteEvent
)

TrackIdRole = Qt.UserRole + 100
StopTypeRole = Qt.UserRole + 101


# メインウィンドウの時刻表テーブルに紐付けられるモデル
class TimetableModel(QAbstractTableModel):
    trainsReordered = Signal()

    def __init__(self, project: OptDiaProject, history_manager: Optional[HistoryManager] = None):
        super().__init__()
        self.project = project
        self.history_manager = history_manager
        self.route_id = None
        self.diagram_id = None
        self.direction = "outbound"
        self.row_headers = ["列車番号", "運転日", "運用番号", "両数", "種別・愛称", "号数", "行き先"]
        self.train_ids = []
        self.station_rows = []
        self.row_station_ids = []
        self.full_stop_sequence = []
        self.full_stop_configs = []
        self._stop_lookup = {}  # normalization 高速化用
        self._dest_cache = {}    # 行き先表示高速化用
        self._paint_cache = []   # 描画用2次元キャッシュ: [col][row] -> (display_str, text_color, bg_color, is_center_aligned, passenger_handling, track_str)
        self.auto_fill_enabled = False
        self.adjust_later_enabled = False
        self._batch_mode = False
        self._batch_events = []

        if self.history_manager:
            self.history_manager.undone.connect(self._on_history_changed)
            self.history_manager.redone.connect(self._on_history_changed)

    def set_history_manager(self, history_manager: HistoryManager):
        if self.history_manager:
            try:
                self.history_manager.undone.disconnect(self._on_history_changed)
                self.history_manager.redone.disconnect(self._on_history_changed)
            except Exception:
                pass
        self.history_manager = history_manager
        if self.history_manager:
            self.history_manager.undone.connect(self._on_history_changed)
            self.history_manager.redone.connect(self._on_history_changed)

    def _on_history_changed(self, events: list):
        """Undo/Redo 実行時に表示を更新する。変更のあった列以外の表示は更新しない"""
        self.clear_destination_cache()

        # 構造的な変更（列車の追加/削除/並び替え/運転日追加・削除など）があるかチェック
        structural = False
        affected_train_ids = set()
        for ev in events:
            if not isinstance(ev, BaseTrainEvent):
                continue

            affected_train_ids.add(ev.train_id)
            if isinstance(ev, (AddTrainEvent, RemoveTrainEvent, ReorderTrainsEvent, AddTrainDiagramEvent, RemoveTrainDiagramEvent)):
                structural = True

        if structural:
            self.update_data(self.route_id, self.diagram_id, self.direction)
        else:
            # マスタ列車の stops 逆引きマップを再構築
            if self.route_id:
                route = self.project.routes.get(self.route_id, {})
                train_key = "inbound_trains" if self.direction == "inbound" else "outbound_trains"
                for tid in affected_train_ids:
                    m_train = route.get(train_key, {}).get(tid)
                    if m_train:
                        self._normalize_train_stops(m_train)

            # 影響を受けた列のみキャッシュ更新＆dataChanged を発行
            for tid in affected_train_ids:
                if tid in self.train_ids:
                    col = self.train_ids.index(tid)
                    self._update_paint_cache_for_col(col)
                    m_train = route.get(train_key, {}).get(tid) if route else None
                    if m_train:
                        self._update_preceding_trains_cache(m_train)
                    self.dataChanged.emit(self.index(0, col), self.index(self.rowCount() - 1, col), [Qt.DisplayRole, Qt.EditRole, Qt.ForegroundRole, Qt.BackgroundRole, StopTypeRole])


    def set_auto_fill_enabled(self, enabled):
        self.auto_fill_enabled = enabled

    def set_adjust_later_enabled(self, enabled):
        self.adjust_later_enabled = enabled

    def begin_batch(self):
        """複数セルへの変更を1回のUndoエントリとしてまとめるバッチモードを開始する"""
        self._batch_mode = True
        self._batch_events = []

    def end_batch(self):
        """バッチモードを終了し、蓄積されたイベントをまとめてHistoryManagerに登録する"""
        self._batch_mode = False
        if self._batch_events and self.history_manager:
            self.history_manager.push_events(self._batch_events)
        self._batch_events = []

    def _push_events(self, events):
        """イベントをHistoryManagerに登録する。バッチモード中は蓄積する"""
        if not events:
            return
        if self._batch_mode:
            self._batch_events.extend(events)
        elif self.history_manager:
            self.history_manager.push_events(events)

    def _seconds_to_time(self, seconds: int):
        if seconds is None:
            return None
        seconds = max(0, seconds)
        hh = seconds // 3600
        mm = (seconds % 3600) // 60
        ss = seconds % 60
        return f"{hh:02d}:{mm:02d}:{ss:02d}"

    def move_train(self, from_idx, to_idx):
        if from_idx == to_idx:
            return

        tid_to_move = self.train_ids[from_idx]
        item = self.train_ids.pop(from_idx)
        self.train_ids.insert(to_idx, item)

        converted = False
        converted_tids = []
        if self.route_id and self.diagram_id:
            route = self.project.routes.get(self.route_id)
            if route:
                tbd = route.get("trains_by_diagram", {}).get(self.diagram_id, {})
                train_key = "inbound_trains" if self.direction == "inbound" else "outbound_trains"
                order_key = f"{train_key}_order"
                if order_key in tbd:
                    tbd[order_key][:] = self.train_ids

                    d_trains = tbd.get(train_key, {})
                    last_saved_idx = -1
                    for i in range(len(self.train_ids) - 1, -1, -1):
                        tid = self.train_ids[i]
                        t = d_trains.get(tid, {})
                        if t.get("to_be_saved"):
                            last_saved_idx = i
                            break

                    if last_saved_idx != -1:
                        for i in range(last_saved_idx):
                            tid = self.train_ids[i]
                            t = d_trains.get(tid)
                            if t and not t.get("to_be_saved"):
                                t["to_be_saved"] = True
                                converted_tids.append(tid)
                                converted = True

        if self.history_manager and self.route_id and self.diagram_id:
            ev = ReorderTrainsEvent(self.route_id, self.direction, tid_to_move, self.diagram_id, from_idx, to_idx, converted_tids)
            self.history_manager.push_events([ev])

        if converted:
            self.update_data(self.route_id, self.diagram_id, self.direction)
        else:
            if 0 <= from_idx < len(self._paint_cache) and 0 <= to_idx < len(self._paint_cache):
                item = self._paint_cache.pop(from_idx)
                self._paint_cache.insert(to_idx, item)
            self.beginResetModel()
            self.endResetModel()

        self.trainsReordered.emit()

    def _get_stations_in_segment(self, line_id, start_station_id, end_station_id):
        line_data = self.project.lines.get(line_id)
        if not line_data:
            return []
        line_station_ids = [s["station_id"] for s in line_data.get("station_entries", [])]
        try:
            idx_start = line_station_ids.index(start_station_id)
            idx_end = line_station_ids.index(end_station_id)
        except ValueError:
            return []
        stations = []
        if idx_start <= idx_end:
            for i in range(idx_start, idx_end + 1):
                stations.append(line_station_ids[i])
        else:
            for i in range(idx_start, idx_end - 1, -1):
                stations.append(line_station_ids[i])
        return stations

    def _format_time(self, text: str):
        if not text:
            return None
        table = str.maketrans("０１２３４５６７８９：", "0123456789:")
        text = text.translate(table)
        if not re.match(r"^[0-9:]+$", text):
            return None
        colon_count = text.count(':')
        hh, mm, ss = 0, 0, 0
        try:
            if colon_count == 0:
                s = text
                if len(s) <= 4:
                    s += "00"
                s = s.zfill(6)
                if len(s) != 6: return None
                hh, mm, ss = int(s[0:2]), int(s[2:4]), int(s[4:6])
            elif colon_count == 1:
                parts = text.split(':')
                if not parts[0] or not parts[1]: return None
                hh, mm, ss = int(parts[0]), int(parts[1]), 0
            elif colon_count == 2:
                parts = text.split(':')
                if not parts[0] or not parts[1] or not parts[2]: return None
                hh, mm, ss = int(parts[0]), int(parts[1]), int(parts[2])
            else:
                return None
        except ValueError:
            return None
        if 0 <= hh <= 99 and 0 <= mm < 60 and 0 <= ss < 60:
            return f"{hh:02d}:{mm:02d}:{ss:02d}"
        return None

    def _time_to_seconds(self, text: str):
        if not text: return None
        try:
            parts = text.split(':')
            if len(parts) == 3:
                h, m, s = map(int, parts)
                return h * 3600 + m * 60 + s
        except (ValueError, AttributeError):
            pass
        return None

    def update_data(self, route_id, diagram_id, direction):
        self.beginResetModel()
        self.route_id = route_id
        self.diagram_id = diagram_id
        self.direction = direction
        self.train_ids = []
        self.station_rows = []
        self.row_station_ids = []
        self.full_stop_sequence = []
        self.full_stop_configs = []
        self._dest_cache = {}

        if route_id and diagram_id:
            route = self.project.routes.get(route_id)
            if route:
                segments = route.get("line_segments", [])
                work_segments = []
                if direction == "inbound":
                    for seg in reversed(segments):
                        work_segments.append({
                            "segment_id": seg["segment_id"],
                            "line_id": seg["line_id"],
                            "start_station_entry": seg.get("end_station_entry"),
                            "end_station_entry": seg.get("start_station_entry")
                        })
                else:
                    work_segments = segments

                for seg in work_segments:
                    segment_id = seg["segment_id"]
                    line_id = seg["line_id"]
                    line_data = self.project.lines.get(line_id, {})
                    line_color = line_data.get("line_color", "#333333")

                    start_entry = seg.get("start_station_entry")
                    end_entry = seg.get("end_station_entry")

                    # 路線内での進行方向(inbound/outbound)を判定
                    line_station_entries = line_data.get("station_entries", [])
                    line_station_entry_ids = [s.get("station_entry_id") for s in line_station_entries]
                    try:
                        idx_start = line_station_entry_ids.index(start_entry)
                        idx_end = line_station_entry_ids.index(end_entry)
                    except ValueError:
                        line_station_ids = [s.get("station_id") for s in line_station_entries]
                        try:
                            idx_start = line_station_ids.index(start_entry)
                            idx_end = line_station_ids.index(end_entry)
                        except ValueError:
                            continue
                    seg_line_direction = "outbound" if idx_start <= idx_end else "inbound"

                    if idx_start <= idx_end:
                        segment_entries = line_station_entries[idx_start:idx_end + 1]
                    else:
                        segment_entries = line_station_entries[idx_start:idx_end - 1 if idx_end > 0 else None:-1] if idx_end > 0 else line_station_entries[idx_start::-1]

                    for i, ls_item in enumerate(segment_entries):
                        sid = ls_item.get("station_id")
                        station_entry_id = ls_item.get("station_entry_id")
                        track_id = ls_item.get("inbound_main_track" if seg_line_direction == "inbound" else "outbound_main_track")

                        is_current_segment_start = (i == 0)
                        is_current_segment_end = (i == len(segment_entries) - 1)

                        self.full_stop_sequence.append(sid)
                        self.full_stop_configs.append({
                            "segment_id": segment_id,
                            "station_entry_id": station_entry_id,
                            "station_id": sid,
                            "line_id": line_id,
                            "direction": seg_line_direction,
                            "track_id": track_id,
                            "is_segment_start": is_current_segment_start,
                            "is_segment_end": is_current_segment_end
                        })

                        stop_idx = len(self.full_stop_sequence) - 1
                        s_data = self.project.stations.get(sid, {})
                        name = self.project.get_localized_text(s_data.get("station_name"), default=sid)
                        show_arr = is_current_segment_start or is_current_segment_end or s_data.get("show_arrival_time", False)
                        if i == 0:
                            self.station_rows.append({"name": f"{name} [発]", "stop_idx": stop_idx, "type": "dep", "line_color": line_color})
                        elif i == len(segment_entries) - 1:
                            self.station_rows.append({"name": f"{name} [着]", "stop_idx": stop_idx, "type": "arr", "line_color": line_color})
                        elif show_arr:
                            self.station_rows.append({"name": f"{name} [着]", "stop_idx": stop_idx, "type": "arr", "line_color": line_color})
                            self.station_rows.append({"name": f"{name} [発]", "stop_idx": stop_idx, "type": "dep", "line_color": line_color})
                        else:
                            self.station_rows.append({"name": name, "stop_idx": stop_idx, "type": "dep", "line_color": line_color})

                # 駅情報の逆引き用マップ（normalizationの高速化用）
                self._stop_lookup = {}
                for i, cfg in enumerate(self.full_stop_configs):
                    key = (cfg.get("station_entry_id"), cfg["segment_id"])
                    if key not in self._stop_lookup: self._stop_lookup[key] = []
                    self._stop_lookup[key].append(i)

                tbd = route.get("trains_by_diagram", {}).get(diagram_id, {})
                train_key = "inbound_trains" if direction == "inbound" else "outbound_trains"
                order_key = f"{train_key}_order"

                # ダイヤ側の列車情報(optdia_diagram_train_dict)
                d_trains = tbd.get(train_key, {})
                # 運行系統側の列車実体情報(optdia_train_dict)
                m_trains = route.get(train_key, {})
                order = tbd.get(order_key, []) # 列車IDの順序リスト

                # 末尾に列車の空データを20本追加（これらの列車はプロジェクトデータの保存時に除去される）
                unsaved_count = sum(1 for tid in order if d_trains.get(tid, {}).get("to_be_saved") is False)
                needed = 20 - unsaved_count
                if needed > 0:
                    for _ in range(needed):
                        while True:
                            new_id = generate_random_id() # 16文字のランダムな英数字からなる列車IDを生成
                            if new_id not in d_trains: break
                        # ダイヤ側に参照用オブジェクトを作成
                        d_trains[new_id] = {
                            "train_id": new_id, "operations": [], "car_count": None,
                            "destination": None, "subsequent_trains": [], "to_be_saved": False
                        }
                        # 運行系統側に実体オブジェクトを作成
                        m_trains[new_id] = {
                            "train_number": "", "train_type_id": None,
                            "named_train_number": None, "note": {}, "stops": [], "_diagram_ids": [self.diagram_id]
                        }
                        order.append(new_id)
                self.train_ids = order

        self.row_station_ids = [None] * len(self.row_headers) + [
            self.full_stop_sequence[r_def["stop_idx"]]
            for r_def in self.station_rows
        ]
        self._normalize_all_trains()
        self._rebuild_paint_cache()
        self.endResetModel()

    def _normalize_all_trains(self):
        """現在の運行系統・ダイヤに含まれる全列車のストップデータを正規化（マージ・分割）する"""
        if not self.route_id or not self.diagram_id:
            return
        route = self.project.routes.get(self.route_id)
        if not route:
            return

        tbd = route.get("trains_by_diagram", {}).get(self.diagram_id, {})
        train_key = "inbound_trains" if self.direction == "inbound" else "outbound_trains"

        # ダイヤ側の列車属性を正規化（空文字列を行き先未設定として扱う）
        d_trains = tbd.get(train_key, {})
        for d_train in d_trains.values():
            if d_train.get("destination") == "":
                d_train["destination"] = None

        # 運行系統が持つマスタ列車のうち、現在の方面のものをすべて正規化する
        m_trains = route.get(train_key, {})
        for train in m_trains.values():
            self._normalize_train_stops(train)

    def _normalize_train_stops(self, train):
        """個別の列車の stops リストを現在の full_stop_configs に基づいて再構成（マージ・分割）する"""
        if not train.get("stops"):
            return

        # 空文字列を None に統一する（誤った仕様で作成されたデータへの対策）
        for s in train["stops"]:
            if s.get("arrival_time") == "": s["arrival_time"] = None
            if s.get("departure_time") == "": s["departure_time"] = None

        # 保存時に消去された stop_idx を、現在の駅順 (full_stop_configs) に基づいて復元する
        # JSONから読み込まれた直後は stop_idx が無いため、駅ID・路線ID・方向の並び順から推測する
        # 一時的に stop_idx が割り当てられた stops を格納するリスト
        stops_with_idx = []

        for s in train["stops"]:
            seid, seg_id = s.get("station_entry_id"), s.get("segment_id")
            # 高速な逆引きを使用して stop_idx を特定
            key = (seid, seg_id)
            candidates = self._stop_lookup.get(key, [])
            if len(candidates) == 1:
                s["stop_idx"] = candidates[0]
                stops_with_idx.append(s)
            elif len(candidates) > 1:
                matched = False
                for i in candidates:
                    cfg = self.full_stop_configs[i]
                    if ((not cfg.get("is_segment_start") or s.get("arrival_time") is None) and
                        (not cfg.get("is_segment_end") or s.get("departure_time") is None)):
                        s["stop_idx"] = i
                        stops_with_idx.append(s)
                        matched = True
                        break
                if not matched:
                    s["stop_idx"] = candidates[0]
                    stops_with_idx.append(s)

        # stop_idx に基づいてソート（これでテーブル上の並び順と一致する）
        train["stops"].sort(key=lambda x: x.get("stop_idx", 0))
        # stop_idx が割り当てられなかった stops はここで除外される
        train["stops"] = sorted(stops_with_idx, key=lambda x: x["stop_idx"])
        # 表示・編集時の高速アクセス用マップを作成
        train["_stop_map"] = {s["stop_idx"]: s for s in train["stops"]}

        # セグメントの境界フラグに基づいて None 値を補正
        for s in train["stops"]:
            idx = s.get("stop_idx")
            if idx is not None and idx < len(self.full_stop_configs):
                config = self.full_stop_configs[idx]

                if config.get("is_segment_start"):
                    s["arrival_time"] = None
                if config.get("is_segment_end"):
                    s["departure_time"] = None

    def flags(self, index):
        if not index.isValid(): return Qt.ItemIsEnabled

        # フッター行（ボタン行）はテキスト編集を無効にする
        num_rows_before_footer = len(self.row_headers) + len(self.station_rows)
        if index.row() == num_rows_before_footer:
            return Qt.ItemIsEnabled | Qt.ItemIsSelectable

        # 備考行 (num_rows_before_footer + 1) はクリックでポップアップを開くため標準の編集は無効化
        if index.row() == num_rows_before_footer + 1:
            return Qt.ItemIsEnabled | Qt.ItemIsSelectable

        # 「運転日」行 (index 1) と「運用番号」行 (index 2) は編集不可
        if index.row() == 2: # 運用番号行のみ編集不可
            return Qt.ItemIsEnabled | Qt.ItemIsSelectable

        return Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsEditable

    def setData(self, index, value, role=Qt.EditRole):
        if not index.isValid() or role not in (Qt.EditRole, TrackIdRole, StopTypeRole): return False
        col = index.column()
        row = index.row()
        if not self.route_id or not self.diagram_id or col >= len(self.train_ids): return False
        route = self.project.routes.get(self.route_id)
        tbd = route.get("trains_by_diagram", {}).get(self.diagram_id, {})
        train_key = "inbound_trains" if self.direction == "inbound" else "outbound_trains"

        d_trains = tbd.get(train_key, {})
        m_trains = route.get(train_key, {})

        train_id = self.train_ids[col]
        d_train = d_trains.get(train_id)
        m_train = m_trains.get(train_id)
        if not d_train or not m_train: return False

        events_to_push = []
        changed = False
        if role == StopTypeRole:
            if row >= len(self.row_headers):
                row_idx = row - len(self.row_headers)
                if row_idx < len(self.station_rows):
                    row_def = self.station_rows[row_idx]
                    stop_idx = row_def["stop_idx"]
                    config = self.full_stop_configs[stop_idx]
                    seg_id = config["segment_id"]
                    seid = config.get("station_entry_id")

                    if "stops" not in m_train: m_train["stops"] = []
                    stop = next((s for s in m_train["stops"] if s.get("stop_idx") == stop_idx), None)
                    if not stop:
                        stop = {
                            "segment_id": seg_id,
                            "station_entry_id": seid,
                            "track_id": config["track_id"],
                            "arrival_time": None,
                            "departure_time": None,
                            "stop_type": value,
                            "stop_idx": stop_idx
                        }
                        m_train["stops"].append(stop)
                        events_to_push.append(AddTrainStopEvent(self.route_id, self.direction, train_id, len(m_train["stops"]) - 1, stop))
                        changed = True
                    elif stop.get("stop_type") != value:
                        old_stop = copy.deepcopy(stop)
                        stop["stop_type"] = value
                        events_to_push.append(ChangeTrainStopEvent(self.route_id, self.direction, train_id, stop_idx, old_stop, stop))
                        changed = True

                    if changed:
                        m_train["stops"].sort(key=lambda x: x.get("stop_idx", 0))
                        try:
                            curr_idx = m_train["stops"].index(stop)
                            if curr_idx > 0:
                                prev_stop = m_train["stops"][curr_idx - 1]
                                if prev_stop.get("station_entry_id") == stop.get("station_entry_id"):
                                    old_p = copy.deepcopy(prev_stop)
                                    prev_stop["stop_type"] = value
                                    events_to_push.append(ChangeTrainStopEvent(self.route_id, self.direction, train_id, prev_stop.get("stop_idx"), old_p, prev_stop))
                            if curr_idx < len(m_train["stops"]) - 1:
                                next_stop = m_train["stops"][curr_idx + 1]
                                if next_stop.get("station_entry_id") == stop.get("station_entry_id"):
                                    old_n = copy.deepcopy(next_stop)
                                    next_stop["stop_type"] = value
                                    events_to_push.append(ChangeTrainStopEvent(self.route_id, self.direction, train_id, next_stop.get("stop_idx"), old_n, next_stop))
                        except ValueError:
                            pass

                        if self.history_manager and events_to_push:
                            self._push_events(events_to_push)
                        self._trigger_update(col, d_trains, index)
                    return changed
            return False

        changed = False
        if row == 0: # 列車番号
            if m_train.get("train_number") != value:
                old_num = m_train.get("train_number", "")
                m_train["train_number"] = value
                events_to_push.append(ChangeTrainNumberEvent(self.route_id, self.direction, train_id, old_num, value))
                changed = True
        elif row == 1 or row == 2: # 運転日または運用番号 (ボタンなので直接編集不可)
            # 運用番号はデリゲートで処理されるため、直接のテキスト入力は受け付けない
            return False
        elif row == 3: # 両数
            try:
                val = int(value) if value and value.strip() else None
                if d_train.get("car_count") != val:
                    old_cc = d_train.get("car_count")
                    d_train["car_count"] = val
                    events_to_push.append(ChangeTrainCarCountEvent(self.route_id, self.direction, train_id, self.diagram_id, old_cc, val))
                    changed = True
            except ValueError: return False
        elif row == 4: # 種別・愛称
            if m_train.get("train_type_id") != value:
                old_tt = m_train.get("train_type_id")
                m_train["train_type_id"] = value
                events_to_push.append(ChangeTrainTypeEvent(self.route_id, self.direction, train_id, old_tt, value))
                changed = True
        elif row == 5: # 号数
            try:
                val = int(value) if value and value.strip() else None
                if m_train.get("named_train_number") != val:
                    old_n = m_train.get("named_train_number")
                    m_train["named_train_number"] = val
                    events_to_push.append(ChangeTrainNamedNumberEvent(self.route_id, self.direction, train_id, old_n, val))
                    changed = True
            except ValueError: return False
        elif row == 6: # 行き先
            # 空文字列の場合は None に置き換えて保持する
            val = value if value else None
            lang = self.project.metadata.get("language")
            old_dest = copy.deepcopy(d_train.get("destination"))
            self.project.set_localized_text(d_train, "destination", val, lang=lang, allow_none=True)
            if d_train.get("destination") != old_dest:
                events_to_push.append(ChangeTrainDestinationEvent(self.route_id, self.direction, train_id, self.diagram_id, old_dest, val, lang=lang))
                changed = True
        elif row == len(self.row_headers) + len(self.station_rows) + 1: # 備考
            lang = self.project.metadata.get("language")
            old_note = copy.deepcopy(m_train.get("note"))
            self.project.set_localized_text(m_train, "note", value, lang=lang, allow_none=False)
            if m_train.get("note") != old_note:
                events_to_push.append(ChangeTrainNoteEvent(self.route_id, self.direction, train_id, old_note, value, lang=lang))
                changed = True
        elif row >= len(self.row_headers):
            row_idx = row - len(self.row_headers)
            if row_idx < len(self.station_rows):
                row_def = self.station_rows[row_idx]
                stop_idx = row_def["stop_idx"]
                config = self.full_stop_configs[stop_idx]
                seg_id = config["segment_id"]
                seid = config.get("station_entry_id")
                sid = config["station_id"]

                # 番線IDの更新処理
                if role == TrackIdRole:
                    stop = next((s for s in m_train.get("stops", []) if s.get("stop_idx") == stop_idx), None)
                    if not stop:
                        # 時刻未入力の状態で番線だけ選んだ場合、ストップデータを新規作成
                        initial_arr = None
                        initial_dep = None
                        stop = {
                            "segment_id": seg_id, "station_entry_id": seid,
                            "track_id": value,
                            "arrival_time": initial_arr, "departure_time": initial_dep,
                            "stop_type": 1, "stop_idx": stop_idx
                        }
                        m_train["stops"].append(stop)
                        events_to_push.append(AddTrainStopEvent(self.route_id, self.direction, train_id, len(m_train["stops"]) - 1, stop))
                        changed = True
                    elif stop.get("track_id") != value:
                        old_s = copy.deepcopy(stop)
                        stop["track_id"] = value
                        events_to_push.append(ChangeTrainStopEvent(self.route_id, self.direction, train_id, stop_idx, old_s, stop))
                        changed = True

                    if changed:
                        if self.history_manager and events_to_push:
                            self._push_events(events_to_push)
                        self._trigger_update(col, d_trains, index)
                    return changed

                if "stops" not in m_train: m_train["stops"] = []
                formatted_value = self._format_time(value)

                # Pre-edit check
                is_target_train = True
                for s in m_train.get("stops", []):
                    if s.get("arrival_time") is not None or s.get("departure_time") is not None:
                        is_target_train = False
                        break

                stations_with_time = set()
                for s in m_train.get("stops", []):
                    if s.get("arrival_time") is not None or s.get("departure_time") is not None:
                        stations_with_time.add(s.get("stop_idx"))
                has_multiple_stations = len(stations_with_time) >= 2

                # 管理用インデックス stop_idx を使用して、該当する駅訪問データを特定
                stop = next((s for s in m_train["stops"] if s.get("stop_idx") == stop_idx), None)
                old_stop_snapshot = copy.deepcopy(stop) if stop else None

                if not stop:
                    # 時刻が入力されていない場合は、新しいstopを作成しない
                    if formatted_value is None:
                        return False

                    # 運行系統内の路線ごとの始点駅であれば到着時刻をNoneに、終点駅であれば発車時刻をNoneに設定
                    initial_arrival_time = None
                    initial_departure_time = None

                    stop = {
                        "segment_id": seg_id,
                        "station_entry_id": seid,
                        "track_id": config["track_id"],
                        "arrival_time": initial_arrival_time,
                        "departure_time": initial_departure_time,
                        "stop_type": 1,
                        "stop_idx": stop_idx
                    }
                    m_train["stops"].append(stop)
                    m_train["stops"].sort(key=lambda x: x.get("stop_idx", 0))
                    try:
                        curr_idx = m_train["stops"].index(stop)
                        if curr_idx > 0:
                            prev_stop = m_train["stops"][curr_idx - 1]
                            if prev_stop.get("station_entry_id") == stop.get("station_entry_id"):
                                stop["stop_type"] = prev_stop.get("stop_type", 1)
                        if curr_idx < len(m_train["stops"]) - 1:
                            next_stop = m_train["stops"][curr_idx + 1]
                            if next_stop.get("station_entry_id") == stop.get("station_entry_id"):
                                stop["stop_type"] = next_stop.get("stop_type", 1)
                    except ValueError:
                        pass

                time_key = "arrival_time" if row_def["type"] == "arr" else "departure_time"
                other_key = "departure_time" if row_def["type"] == "arr" else "arrival_time"
                old_time_str = stop.get(time_key)

                # 他のストップが変更される可能性に備えて、全ストップの事前スナップショットを記録
                all_stops_before = {s["stop_idx"]: copy.deepcopy(s) for s in m_train.get("stops", []) if "stop_idx" in s}

                if stop.get(time_key) != formatted_value:
                    stop[time_key] = formatted_value
                    # ユーザーが着時刻または発時刻を入力し、かつ、もう一方の時刻が未入力（None）の場合のみ自動補完する
                    # 運行系統内の各路線の始点・終点での「着のみ」「発のみ」の定義を壊さないように判定
                    if formatted_value is not None and stop.get(other_key) is None:
                        config_for_stop = self.full_stop_configs[stop_idx]
                        station_data_for_stop = self.project.stations.get(config_for_stop["station_id"], {})
                        is_seg_boundary = config_for_stop.get("is_segment_start") or config_for_stop.get("is_segment_end")
                        show_arr_for_stop = is_seg_boundary or station_data_for_stop.get("show_arrival_time", False)
                        if (row_def["type"] == "arr" and not config_for_stop.get("is_segment_end")) or \
                           (row_def["type"] == "dep" and not is_seg_boundary and not show_arr_for_stop):
                            stop[other_key] = formatted_value

                    # 発時刻が編集（入力または削除）された場合、中間駅かつ着時刻非表示なら着時刻も連動させる
                    if row_def["type"] == "dep":
                        station_data = self.project.stations.get(config["station_id"], {})
                        is_seg_boundary = config.get("is_segment_start") or config.get("is_segment_end")
                        show_arr = is_seg_boundary or station_data.get("show_arrival_time", False)
                        if not is_seg_boundary and not show_arr:
                            stop["arrival_time"] = formatted_value

                    stop["track_id"] = config["track_id"]
                    changed = True

                    # 同じ種別の列車から時刻を補完
                    if self.auto_fill_enabled and is_target_train and formatted_value is not None:
                        target_type_id = m_train.get("train_type_id")
                        ref_m_train = None
                        for c in range(col - 1, -1, -1):
                            prev_id = self.train_ids[c]
                            prev_m = m_trains.get(prev_id)
                            if prev_m and prev_m.get("train_type_id") == target_type_id:
                                prev_stop = next((s for s in prev_m.get("stops", []) if s.get("stop_idx") == stop_idx), None)
                                if prev_stop and (prev_stop.get("arrival_time") is not None or prev_stop.get("departure_time") is not None):
                                    ref_m_train = prev_m
                                    break

                        if ref_m_train:
                            ref_stop = next((s for s in ref_m_train["stops"] if s.get("stop_idx") == stop_idx), None)
                            ref_time_str = None
                            if ref_stop:
                                if ref_stop.get(time_key) is not None:
                                    ref_time_str = ref_stop[time_key]
                                elif ref_stop.get(other_key) is not None:
                                    ref_time_str = ref_stop[other_key]

                            if ref_time_str is not None:
                                t_ref = self._time_to_seconds(ref_time_str)
                                t_input = self._time_to_seconds(formatted_value)
                                if t_ref is not None and t_input is not None:
                                    diff = t_input - t_ref
                                    for ref_stop_item in ref_m_train["stops"]:
                                        ref_idx = ref_stop_item.get("stop_idx")
                                        if ref_idx is not None and ref_idx > stop_idx:
                                            target_stop_item = next((s for s in m_train["stops"] if s.get("stop_idx") == ref_idx), None)
                                            if not target_stop_item:
                                                ref_cfg = self.full_stop_configs[ref_idx]
                                                target_stop_item = {
                                                    "segment_id": ref_cfg["segment_id"],
                                                    "station_entry_id": ref_stop_item.get("station_entry_id", ref_cfg.get("station_entry_id")),
                                                    "track_id": ref_stop_item.get("track_id", ref_cfg["track_id"]),
                                                    "arrival_time": None,
                                                    "departure_time": None,
                                                    "stop_type": ref_stop_item.get("stop_type", 1),
                                                    "stop_idx": ref_idx
                                                }
                                                m_train["stops"].append(target_stop_item)

                                            if ref_stop_item.get("arrival_time") is not None:
                                                t_arr = self._time_to_seconds(ref_stop_item["arrival_time"])
                                                target_stop_item["arrival_time"] = self._seconds_to_time(t_arr + diff)
                                            if ref_stop_item.get("departure_time") is not None:
                                                t_dep = self._time_to_seconds(ref_stop_item["departure_time"])
                                                target_stop_item["departure_time"] = self._seconds_to_time(t_dep + diff)
                                    m_train["stops"].sort(key=lambda x: x.get("stop_idx", 0))

                    # 発着時刻の変更時に後の駅の発着時刻も増減
                    elif self.adjust_later_enabled and has_multiple_stations:
                        if old_time_str is not None and formatted_value is not None and old_time_str != formatted_value:
                            t_old = self._time_to_seconds(old_time_str)
                            t_new = self._time_to_seconds(formatted_value)
                            if t_old is not None and t_new is not None:
                                diff = t_new - t_old
                                if row_def["type"] == "arr" and stop.get("departure_time") is not None:
                                    curr_dep = self._time_to_seconds(stop["departure_time"])
                                    if curr_dep is not None:
                                        stop["departure_time"] = self._seconds_to_time(curr_dep + diff)
                                for sub_stop in m_train.get("stops", []):
                                    sub_idx = sub_stop.get("stop_idx")
                                    if sub_idx is not None and sub_idx > stop_idx:
                                        if sub_stop.get("arrival_time") is not None:
                                            sub_arr = self._time_to_seconds(sub_stop["arrival_time"])
                                            sub_stop["arrival_time"] = self._seconds_to_time(sub_arr + diff)
                                        if sub_stop.get("departure_time") is not None:
                                            sub_dep = self._time_to_seconds(sub_stop["departure_time"])
                                            sub_stop["departure_time"] = self._seconds_to_time(sub_dep + diff)

                if changed:
                    # stops の差分からイベントを構築
                    for s in m_train.get("stops", []):
                        s_idx = s.get("stop_idx")
                        if s_idx not in all_stops_before:
                            events_to_push.append(AddTrainStopEvent(self.route_id, self.direction, train_id, m_train["stops"].index(s), s))
                        elif all_stops_before[s_idx] != s:
                            events_to_push.append(ChangeTrainStopEvent(self.route_id, self.direction, train_id, s_idx, all_stops_before[s_idx], s))

        if changed:
            if self.history_manager and events_to_push:
                self._push_events(events_to_push)
            self._trigger_update(col, d_trains, index)
            return True
        return False


    def clear_destination_cache(self):
        """行き先の表示キャッシュをクリアする"""
        self._dest_cache = {}

    def _trigger_update(self, col, d_trains, index):
        converted = False
        # 行き先表示（自動解決）は列車間の参照を含むため、時刻や属性の変更時はキャッシュをクリアする。
        # 影響範囲が広いため、安全のため全キャッシュをクリアする。
        self.clear_destination_cache()

        for i in range(col + 1):
            tid = self.train_ids[i]
            t = d_trains.get(tid)
            if t and not t.get("to_be_saved"):
                t["to_be_saved"] = True
                converted = True

        train_id = self.train_ids[col]
        route = self.project.routes.get(self.route_id)
        train_key = "inbound_trains" if self.direction == "inbound" else "outbound_trains"
        m_train = route.get(train_key, {}).get(train_id)
        if m_train:
            self._normalize_train_stops(m_train)

        if converted:
            # ダミー列車が実体化し、新しい空き枠を追加する必要がある場合は全体更新
            QTimer.singleShot(0, lambda: self.update_data(self.route_id, self.diagram_id, self.direction))
        else:
            # 単なるデータの更新であれば、キャッシュを更新してその列全体の再描画通知のみ行う（Resetを避ける）
            self._update_paint_cache_for_col(col)
            if m_train and index.row() in (0, 4):
                self._update_preceding_trains_cache(m_train)
            self.dataChanged.emit(self.index(0, col), self.index(self.rowCount() - 1, col), [Qt.DisplayRole, Qt.ForegroundRole])

    def _update_preceding_trains_cache(self, m_train: dict):
        """この列車を「連続する列車」として参照している列のキャッシュを更新する"""
        preceding = m_train.get("_preceding_trains")
        if not preceding:
            return
        footer_row_idx = len(self.row_headers) + len(self.station_rows)
        for p in preceding:
            if p.get("route_id") == self.route_id and p.get("direction") == self.direction:
                p_tid = p.get("train_id")
                if p_tid in self.train_ids:
                    p_col = self.train_ids.index(p_tid)
                    self._update_paint_cache_for_col(p_col)
                    idx = self.index(footer_row_idx, p_col)
                    self.dataChanged.emit(idx, idx, [Qt.DisplayRole, Qt.ForegroundRole])

    def _rebuild_paint_cache(self):
        """全列の描画用2次元キャッシュを再構築する"""
        self._paint_cache = [
            self._build_col_paint_cache(col) for col in range(len(self.train_ids))
        ]

    def _update_paint_cache_for_col(self, col: int):
        """指定列の描画用キャッシュを更新する"""
        if 0 <= col < len(self.train_ids):
            col_cache = self._build_col_paint_cache(col)
            if col < len(self._paint_cache):
                self._paint_cache[col] = col_cache
            else:
                self._rebuild_paint_cache()

    def _build_col_paint_cache(self, col: int) -> list:
        """1列車(1列)分の描画用キャッシュリストを構築する。
        各要素は (display_str, text_color, bg_color, is_center_aligned, passenger_handling, track_str) のタプル。
        """
        num_headers = len(self.row_headers)
        num_stations = len(self.station_rows)
        total_rows = num_headers + num_stations + 2
        if not self.route_id or not self.diagram_id or col < 0 or col >= len(self.train_ids):
            return [("", None, None, True, 1, None)] * total_rows

        route = self.project.routes.get(self.route_id)
        if not route:
            return [("", None, None, True, 1, None)] * total_rows

        tbd = route.get("trains_by_diagram", {}).get(self.diagram_id, {})
        train_key = "inbound_trains" if self.direction == "inbound" else "outbound_trains"
        d_trains = tbd.get(train_key, {})
        m_trains = route.get(train_key, {})
        train_id = self.train_ids[col]
        d_train = d_trains.get(train_id, {})
        m_train = m_trains.get(train_id, {})

        tt = self.project.train_types.get(m_train.get("train_type_id"))
        tt_bg_str = tt.get("timetable_background_color", "#ffffff") if tt else "#ffffff"
        bg_color = QColor(tt_bg_str) if tt_bg_str and tt_bg_str.lower() != "#ffffff" else None
        tt_primary_color = QColor(tt.get("primary_color", "#333333")) if tt else None
        tt_text_color = QColor(tt["timetable_text_color"]) if tt and tt.get("timetable_text_color") else QColor(Qt.black)
        if tt:
            fg = QColor(tt.get("timetable_text_color") or "#333333")
            bg = QColor(tt.get("timetable_background_color") or "#ffffff")
            tt_mid_color = QColor(
                (fg.red() + bg.red()) // 2,
                (fg.green() + bg.green()) // 2,
                (fg.blue() + bg.blue()) // 2,
            )
        else:
            tt_mid_color = None

        col_cache = []

        # row 0: 列車番号
        col_cache.append((m_train.get("train_number", ""), tt_primary_color, bg_color, True, 1, None))

        # row 1: 運転日
        diagram_ids = m_train.get("_diagram_ids", [])
        all_diagram_ids = self.project.diagrams_order
        if len(diagram_ids) == len(all_diagram_ids) and all(did in diagram_ids for did in all_diagram_ids):
            diag_str = "(毎日)"
        else:
            diagram_initials = [
                self.project.get_localized_text(self.project.diagrams[did].get("diagram_short_name"))
                for did in diagram_ids if did in self.project.diagrams
            ]
            if len(diagram_initials) > 4:
                diag_str = "".join(diagram_initials[:3]) + ".."
            else:
                diag_str = "".join(diagram_initials)
        col_cache.append((diag_str, None, bg_color, True, 1, None))

        # row 2: 運用番号
        operations_dict = self.project.diagrams.get(self.diagram_id, {}).get("operations", {})
        ops_list = d_train.get("operations", [])
        op_strs = []
        op_bg_color = bg_color
        for i, op in enumerate(ops_list):
            op_id = op.get("operation_id") if isinstance(op, dict) else op
            if op_id:
                op_data = operations_dict.get(op_id)
                if i == 0 and op_data:
                    op_c_str = op_data.get("background_color", "#ffffff")
                    op_bg_color = QColor(op_c_str) if op_c_str and op_c_str.lower() != "#ffffff" else None
                op_num = op_data.get("operation_number") if op_data else op_id
                op_strs.append(str(op_num))
        col_cache.append(("+".join(op_strs) if op_strs else "", None, op_bg_color, True, 1, None))

        # row 3: 両数
        raw_cc = d_train.get("car_count")
        cc = raw_cc
        if cc is None:
            total = 0
            for op in ops_list:
                op_id = op.get("operation_id") if isinstance(op, dict) else op
                op_data = operations_dict.get(op_id, {}) if op_id else {}
                total += op_data.get("car_count", 0)
            cc = total if total > 0 else None
        cc_str = f"{cc}両" if cc is not None else ""
        cc_color = QColor(Qt.darkGray) if raw_cc is None else None
        col_cache.append((cc_str, cc_color, bg_color, True, 1, None))

        # row 4: 種別・愛称
        tt_name = (self.project.get_localized_text(tt.get("train_type_short_name")) or self.project.get_localized_text(tt.get("train_type_name"))) if tt else ""
        tname = m_train.get("train_name")
        type_str = f"{tt_name} {tname}" if tname else tt_name
        col_cache.append((type_str, tt_primary_color, bg_color, True, 1, None))

        # row 5: 号数
        named_num = m_train.get("named_train_number")
        named_str = f"{named_num}号" if named_num is not None else ""
        col_cache.append((named_str, None, bg_color, True, 1, None))

        # row 6: 行き先
        if train_id in self._dest_cache:
            dest_str = self._dest_cache[train_id]
        else:
            raw_dest = self.project.get_localized_text(d_train.get("destination"))
            if raw_dest:
                dest_str = raw_dest[:8] + ".." if len(raw_dest) > 8 else raw_dest
            else:
                dest, is_branched = self._resolve_destination(d_train, m_train, self.diagram_id)
                dest_str = dest if is_branched else (dest[:8] + ".." if len(dest) > 8 else dest)
            self._dest_cache[train_id] = dest_str
        dest_color = QColor(Qt.black) if d_train.get("destination") else None
        col_cache.append((dest_str, dest_color, bg_color, True, 1, None))

        # 駅時刻行の事前計算（逆転時刻・プレースホルダー）
        stop_map = m_train.get("_stop_map")
        if stop_map is None:
            stop_map = {s["stop_idx"]: s for s in m_train.get("stops", []) if "stop_idx" in s}

        prev_secs = None
        rev_rows = set()
        timed_indices = set()
        for r_idx, r_def in enumerate(self.station_rows):
            stop = stop_map.get(r_def["stop_idx"])
            if not stop:
                continue
            time_val = stop.get("arrival_time" if r_def["type"] == "arr" else "departure_time")
            if time_val:
                timed_indices.add(r_def["stop_idx"])
                secs = self._time_to_seconds(time_val)
                if secs is not None:
                    if prev_secs is not None and secs < prev_secs:
                        rev_rows.add(num_headers + r_idx)
                    prev_secs = secs

        # プレースホルダー計算
        placeholder_by_stop_idx = {}
        if timed_indices:
            full_stops = self.full_stop_configs
            red_color = QColor("#cc3333")
            first_idx = min(timed_indices)
            last_idx = max(timed_indices)

            segments_with_time = {
                full_stops[t_idx]["segment_id"]
                for t_idx in timed_indices if t_idx < len(full_stops)
            }
            skipped_seg_ids = set()
            timed_boundary_station_ids = set()
            seg_boundary_station_map = {}

            if len(segments_with_time) > 1:
                all_segment_ids_ordered = []
                seen_segs = set()
                for cfg in full_stops:
                    seg_id = cfg["segment_id"]
                    if seg_id not in seen_segs:
                        all_segment_ids_ordered.append(seg_id)
                        seen_segs.add(seg_id)
                timed_seg_positions = sorted(
                    all_segment_ids_ordered.index(sid) for sid in segments_with_time
                    if sid in all_segment_ids_ordered
                )
                if timed_seg_positions[-1] - timed_seg_positions[0] + 1 != len(timed_seg_positions):
                    first_pos, last_pos = timed_seg_positions[0], timed_seg_positions[-1]
                    skipped_seg_ids = {
                        all_segment_ids_ordered[i]
                        for i in range(first_pos, last_pos + 1)
                        if all_segment_ids_ordered[i] not in segments_with_time
                    }
                    for cfg in full_stops:
                        sid = cfg.get("station_id")
                        if cfg["segment_id"] in segments_with_time:
                            if (cfg.get("is_segment_start") or cfg.get("is_segment_end")) and sid:
                                timed_boundary_station_ids.add(sid)
                        elif cfg["segment_id"] in skipped_seg_ids:
                            seg_id = cfg["segment_id"]
                            if seg_id not in seg_boundary_station_map:
                                seg_boundary_station_map[seg_id] = [None, None]
                            if cfg.get("is_segment_start"):
                                seg_boundary_station_map[seg_id][0] = sid
                            if cfg.get("is_segment_end"):
                                seg_boundary_station_map[seg_id][1] = sid

            for stop_idx, cfg in enumerate(full_stops):
                if stop_idx <= first_idx or stop_idx >= last_idx:
                    placeholder_by_stop_idx[stop_idx] = ("・・", None)
                else:
                    s_id = cfg.get("segment_id")
                    is_boundary = bool(cfg.get("is_segment_start") or cfg.get("is_segment_end"))
                    if s_id in segments_with_time:
                        placeholder_by_stop_idx[stop_idx] = ("ﾚ", red_color if is_boundary else None)
                    else:
                        is_pipe_red = False
                        if is_boundary and (s_id in skipped_seg_ids):
                            b_start, b_end = seg_boundary_station_map.get(s_id, (None, None))
                            if b_start in timed_boundary_station_ids and b_end in timed_boundary_station_ids:
                                is_pipe_red = True
                        placeholder_by_stop_idx[stop_idx] = ("| |", red_color if is_pipe_red else None)

        # 駅時刻行
        for r_idx, r_def in enumerate(self.station_rows):
            row = num_headers + r_idx
            stop_idx = r_def["stop_idx"]
            stop = stop_map.get(stop_idx)
            passenger_handling = stop.get("stop_type", 1) if stop else 1

            full_time = stop.get("arrival_time" if r_def["type"] == "arr" else "departure_time", "") if stop else ""
            display_time = full_time[:5] if (full_time and len(full_time) == 8) else full_time

            if display_time:
                display_str = display_time
                is_center = False
                if passenger_handling in (0, -1):
                    text_color = tt_mid_color
                elif row in rev_rows:
                    text_color = QColor("#ee3333")
                else:
                    text_color = tt_text_color
            else:
                if timed_indices:
                    display_str, text_color = placeholder_by_stop_idx.get(stop_idx, ("・・", None))
                else:
                    display_str, text_color = "・・", None
                is_center = True

            station_id = self.row_station_ids[row] if row < len(self.row_station_ids) else None
            station_data = self.project.stations.get(station_id, {}) if station_id else {}
            if station_data.get("show_track_name", False):
                track_id = stop.get("track_id") if stop else None
                track_data = station_data.get("tracks", {}).get(track_id) if track_id else None
                track_str = self.project.get_localized_text(track_data.get("track_short_name")) if track_data else ""
            else:
                track_str = None

            col_cache.append((display_str, text_color, bg_color, is_center, passenger_handling, track_str))

        # フッター行（連続する列車）
        subsequent_list = d_train.get("subsequent_trains") or []
        sub_strs = []
        sub_colors = []
        for item in subsequent_list[:3]:
            s_rid, s_dir, s_tid = item.get("route_id"), item.get("direction"), item.get("train_id")
            if s_tid:
                s_route = self.project.routes.get(s_rid)
                if s_route:
                    s_train_key = "inbound_trains" if s_dir == "inbound" else "outbound_trains"
                    s_m_train = s_route.get(s_train_key, {}).get(s_tid)
                    if s_m_train:
                        num = s_m_train.get("train_number") or "(番号なし)"
                        s_tt = self.project.train_types.get(s_m_train.get("train_type_id"))
                        color_str = s_tt.get("primary_color", "#333333") if s_tt else "#333333"
                        sub_strs.append(num)
                        sub_colors.append(QColor(color_str))
        col_cache.append((tuple(sub_strs), tuple(sub_colors), bg_color, True, 1, None))

        # 備考行
        col_cache.append((self.project.get_localized_text(m_train.get("note")), None, bg_color, False, 1, None))

        return col_cache

    def rowCount(self, parent=QModelIndex()):
        return len(self.row_headers) + len(self.station_rows) + 2

    def columnCount(self, parent=QModelIndex()):
        return len(self.train_ids)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid(): return None
        col, row = index.column(), index.row()
        if not self.route_id or not self.diagram_id: return None
        route = self.project.routes.get(self.route_id)
        if not route: return None
        tbd = route.get("trains_by_diagram", {}).get(self.diagram_id, {})
        train_key = "inbound_trains" if self.direction == "inbound" else "outbound_trains"

        d_trains = tbd.get(train_key, {})
        m_trains = route.get(train_key, {})

        if col >= len(self.train_ids): return None
        train_id = self.train_ids[col]

        d_train = d_trains.get(train_id, {})
        m_train = m_trains.get(train_id, {})

        if role == StopTypeRole:
            if row >= len(self.row_headers):
                row_idx = row - len(self.row_headers)
                if row_idx < len(self.station_rows):
                    row_def = self.station_rows[row_idx]
                    stop_map = m_train.get("_stop_map")
                    if stop_map is not None:
                        stop = stop_map.get(row_def["stop_idx"])
                    else:
                        stop = next((s for s in m_train.get("stops", []) if s.get("stop_idx") == row_def["stop_idx"]), None)
                    if stop:
                        return stop.get("stop_type", 1)
            return None

        if role == Qt.TextAlignmentRole:
            # フッター行と「運転日」行は中央揃え
            num_rows_before_footer = len(self.row_headers) + len(self.station_rows)
            if row == num_rows_before_footer or row == 1:
                return Qt.AlignCenter
            if row == num_rows_before_footer + 1:  # 備考行 (テキストを上寄せ表示)
                return Qt.AlignLeft | Qt.AlignTop
            if row < len(self.row_headers):
                return Qt.AlignCenter
            return Qt.AlignRight | Qt.AlignVCenter

        if role == Qt.BackgroundRole:
            # 「運用番号」行（row == 2）は列車の1つ目の車両運用のbackground_colorを背景色とする
            if row == 2:
                ops = d_train.get("operations", [])
                if ops: # 運用が設定されていない場合のみ背景色を変更
                    first_op = ops[0]
                    op_id = first_op.get("operation_id") if isinstance(first_op, dict) else first_op
                    if op_id:
                        op_data = self.project.diagrams.get(self.diagram_id, {}).get("operations", {}).get(op_id)
                        if op_data:
                            return QColor(op_data.get("background_color", "#ffffff"))

            tt = self.project.train_types.get(m_train.get("train_type_id"))
            return QColor(tt.get("timetable_background_color", "#ffffff")) if tt else None
        if role == Qt.ForegroundRole:
            if row == 0: # 列車番号
                tt = self.project.train_types.get(m_train.get("train_type_id"))
                if tt: return QColor(tt.get("primary_color", "#333333"))
            elif row == 1: # 運転日
                return None # デフォルトのテキスト色を使用
            elif row == 3: # 両数
                # 両数が指定されていない場合は灰色、そうでなければデフォルト色でテキストを表示
                if d_train.get("car_count") is None:
                    return QColor(Qt.darkGray)
                else:
                    return None
            elif row == 4: # 種別・愛称
                tt = self.project.train_types.get(m_train.get("train_type_id"))
                if tt: return QColor(tt.get("primary_color", "#333333"))
            elif row == 6: # 行き先
                if not d_train.get("destination"):
                    return QColor("#999999")
            if row >= len(self.row_headers):
                row_idx = row - len(self.row_headers)
                if row_idx < len(self.station_rows):
                    row_def = self.station_rows[row_idx]
                    stop_map = m_train.get("_stop_map")
                    if stop_map is not None:
                        stop = stop_map.get(row_def["stop_idx"])
                    else:
                        stop = next((s for s in m_train.get("stops", []) if s.get("stop_idx") == row_def["stop_idx"]), None)
                    tt = self.project.train_types.get(m_train.get("train_type_id"))
                    if stop and stop.get("stop_type", 1) in (0, -1):
                        if tt:
                            fg = QColor(tt.get("timetable_text_color") or "#333333")
                            bg = QColor(tt.get("timetable_background_color") or "#ffffff")
                            return QColor(
                                (fg.red() + bg.red()) // 2,
                                (fg.green() + bg.green()) // 2,
                                (fg.blue() + bg.blue()) // 2,
                            )
                        return QColor("#999999")

                    val = self.data(index, Qt.EditRole) # 秒を含む正確な時刻で比較
                    secs = self._time_to_seconds(val)
                    if secs is not None:
                        for r in range(row - 1, len(self.row_headers) - 1, -1):
                            p_val = self.data(self.index(r, col), Qt.EditRole)
                            p_secs = self._time_to_seconds(p_val)
                            if p_secs is not None:
                                if secs < p_secs: return QColor("#ee3333")
                                break

                    if tt and tt.get("timetable_text_color"):
                        return QColor(tt["timetable_text_color"])
            return None
        if role in (Qt.DisplayRole, Qt.EditRole):
            if row == 0: return m_train.get("train_number", "") # 列車番号
            elif row == 1: # 運転日
                diagram_ids = m_train.get("_diagram_ids", [])
                all_diagram_ids = self.project.diagrams_order

                if len(diagram_ids) == len(all_diagram_ids) and all(did in diagram_ids for did in all_diagram_ids):
                    return "(毎日)"

                diagram_initials = []
                for did in diagram_ids:
                    diagram_data = self.project.diagrams.get(did)
                    if diagram_data:
                        diagram_initials.append(self.project.get_localized_text(diagram_data.get("diagram_short_name")))

                if len(diagram_initials) > 4:
                    return "".join(diagram_initials[:3]) + ".."
                else:
                    return "".join(diagram_initials)
            elif row == 2: # 運用番号
                ops = []
                operations_dict = self.project.diagrams.get(self.diagram_id, {}).get("operations", {})
                for op in d_train.get("operations", []):
                    op_id = op.get("operation_id") if isinstance(op, dict) else op
                    if op_id:
                        op_data = operations_dict.get(op_id)
                        op_num = op_data.get("operation_number") if op_data else op_id
                        ops.append(str(op_num))
                return "+".join(ops) if ops else ""
            elif row == 3: # 両数
                cc = d_train.get("car_count")
                if cc is None:
                    # 運用内の所定両数を合計する
                    total = 0
                    for op in d_train.get("operations", []):
                        op_id = op.get("operation_id") if isinstance(op, dict) else op
                        op_data = self.project.diagrams.get(self.diagram_id, {}).get("operations", {}).get(op_id, {}) if op_id else {}
                        total += op_data.get("car_count", 0)
                    cc = total if total > 0 else None
                if role == Qt.DisplayRole:
                    return f"{cc}両" if cc is not None else ""
                else:
                    return str(cc) if cc is not None else ""
            elif row == 4: # 種別・愛称
                tt = self.project.train_types.get(m_train.get("train_type_id"))
                name = (self.project.get_localized_text(tt.get("train_type_short_name")) or self.project.get_localized_text(tt.get("train_type_name"))) if tt else ""
                tname = m_train.get("train_name")
                return f"{name} {tname}" if tname else name
            elif row == 5: # 号数
                val = m_train.get("named_train_number")
                if role == Qt.DisplayRole:
                    return f"{val}号" if val is not None else ""
                else:
                    return str(val) if val is not None else ""
            elif row == 6: # 行き先
                if train_id in self._dest_cache:
                    return self._dest_cache[train_id]

                raw_dest = self.project.get_localized_text(d_train.get("destination"))
                if raw_dest:
                    res = raw_dest[:8] + ".." if len(raw_dest) > 8 else raw_dest
                else:
                    # 自動表示ロジック（再帰探索が含まれるためキャッシュが有効）
                    dest, is_branched = self._resolve_destination(d_train, m_train, self.diagram_id)
                    if is_branched:
                        res = dest
                    else:
                        res = dest[:8] + ".." if len(dest) > 8 else dest

                self._dest_cache[train_id] = res
                return res
            elif row >= len(self.row_headers): # 駅時刻行
                row_idx = row - len(self.row_headers)
                if row_idx < len(self.station_rows):
                    row_def = self.station_rows[row_idx]

                    # stop_map を使用して O(1) でアクセス（next(...) による走査を回避）
                    stop_map = m_train.get("_stop_map")
                    if stop_map is not None:
                        stop = stop_map.get(row_def["stop_idx"])
                    else:
                        stop = next((s for s in m_train.get("stops", []) if s.get("stop_idx") == row_def["stop_idx"]), None)

                    if stop:
                        full_time = stop.get("arrival_time" if row_def["type"] == "arr" else "departure_time", "")
                        if role == Qt.DisplayRole:
                            # 非編集時は時と分だけを表示 (HH:MM)
                            if full_time and len(full_time) == 8: # "HH:MM:SS" 形式を想定
                                return full_time[:5] # "HH:MM" の部分を返す
                            return full_time # 不正な形式または空の場合はそのまま返す
                        elif role == Qt.EditRole:
                            # 編集時は秒まで含めた完全な時刻を表示 (HH:MM:SS)
                            return full_time

        if role in (Qt.DisplayRole, Qt.EditRole):
            num_rows_before_footer = len(self.row_headers) + len(self.station_rows)
            if row == num_rows_before_footer + 1:
                return self.project.get_localized_text(m_train.get("note"))

        if role == Qt.DisplayRole:
            # フッター行のセルにはデータは返さない（デリゲートでボタンを描画するため）
            num_rows_before_footer = len(self.row_headers) + len(self.station_rows)
            if row == num_rows_before_footer:
                return None
        return None

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Vertical:
            if role == Qt.DisplayRole:
                if 0 <= section < len(self.row_headers): return self.row_headers[section]
                row_idx = section - len(self.row_headers)
                if 0 <= row_idx < len(self.station_rows): return self.station_rows[row_idx]["name"]
                num_rows_before_footer = len(self.row_headers) + len(self.station_rows)
                if section == num_rows_before_footer: return "連続する列車"
                if section == num_rows_before_footer + 1: return "備考"
            elif role == Qt.TextAlignmentRole:
                if 0 <= section < len(self.row_headers): return Qt.AlignCenter
                num_rows_before_footer = len(self.row_headers) + len(self.station_rows)
                if section == num_rows_before_footer or section == num_rows_before_footer + 1: return Qt.AlignCenter
                return Qt.AlignRight | Qt.AlignVCenter
        return None

    def _get_next_editable_index(self, current_index: QModelIndex) -> QModelIndex:
        return self.index(current_index.row() + 1, current_index.column())

    def _get_terminal_station_name(self, train):
        """列車の発着時刻データのうち最後の駅名を返す"""
        stops = train.get("stops", [])
        if not stops:
            return ""
        timed_stops = [s for s in stops if s.get("arrival_time") or s.get("departure_time")]
        if not timed_stops:
            return ""
        last_stop = timed_stops[-1]
        station_entry_id = last_stop.get("station_entry_id")
        sid = self.project.station_entry_to_station_id.get(station_entry_id, last_stop.get("station_id"))
        station_data = self.project.stations.get(sid, {})
        return self.project.get_localized_text(station_data.get("station_name"), default=sid or "")

    def _get_train_pair_from_sub_info(self, sub_info, diagram_id):
        """subsequent_trains の情報から (diagram_train, master_train) を取得する"""
        rid = sub_info.get("route_id")
        direction = sub_info.get("direction")
        tid = sub_info.get("train_id")
        if not rid or not direction or not tid:
            return None, None
        route = self.project.routes.get(rid)
        if not route:
            return None, None

        tbd = route.get("trains_by_diagram", {}).get(diagram_id, {})
        train_key = "inbound_trains" if direction == "inbound" else "outbound_trains"

        d_train = tbd.get(train_key, {}).get(tid)
        m_train = route.get(train_key, {}).get(tid)
        return d_train, m_train

    def _resolve_destination(self, d_train, m_train, diagram_id, depth=0, force_single=False):
        """行き先を解決する。
        未入力で連続する列車が設定されている場合は「(連続)」を返し、
        連続する列車も無ければ終着駅を返す。
        Returns: (destination_string, is_branched)
        """
        dest = self.project.get_localized_text(d_train.get("destination"))
        if dest:
            return dest, False

        subs = d_train.get("subsequent_trains", [])
        if subs:
            return "(連続)", False

        return self._get_terminal_station_name(m_train), False

    def get_row_info(self, row: int) -> Dict[str, Any]:
        """指定された行の種類や追加情報を返す"""
        num_headers = len(self.row_headers)
        num_stations = len(self.station_rows)
        footer_subsequent_row = num_headers + num_stations
        footer_note_row = num_headers + num_stations + 1

        if row == 0:
            return {"kind": "train_number"}
        elif row == 1:
            return {"kind": "diagrams"}
        elif row == 2:
            return {"kind": "operations"}
        elif row == 3:
            return {"kind": "car_count"}
        elif row == 4:
            return {"kind": "train_type"}
        elif row == 5:
            return {"kind": "named_train_number"}
        elif row == 6:
            return {"kind": "destination"}
        elif num_headers <= row < footer_subsequent_row:
            row_idx = row - num_headers
            row_def = self.station_rows[row_idx]
            stop_idx = row_def["stop_idx"]
            config = self.full_stop_configs[stop_idx]
            return {
                "kind": "station_time",
                "stop_idx": stop_idx,
                "time_type": row_def["type"],
                "segment_id": config.get("segment_id"),
                "station_entry_id": config.get("station_entry_id"),
                "station_id": config.get("station_id")
            }
        elif row == footer_subsequent_row:
            return {"kind": "subsequent_trains"}
        elif row == footer_note_row:
            return {"kind": "note"}
        return {"kind": "unknown"}

    def copy_cells(self, selected_indexes: List[QModelIndex]) -> bool:
        """選択されているセルの内容を、text/plain と application/x-optdia-timetable-data でクリップボードに登録する"""
        if not selected_indexes or not self.route_id or not self.diagram_id:
            return False

        # 選択範囲の行・列の範囲を取得
        rows = sorted(list(set(idx.row() for idx in selected_indexes)))
        cols = sorted(list(set(idx.column() for idx in selected_indexes)))
        if not rows or not cols:
            return False

        min_row, max_row = rows[0], rows[-1]
        min_col, max_col = cols[0], cols[-1]

        route = self.project.routes.get(self.route_id, {})
        tbd = route.get("trains_by_diagram", {}).get(self.diagram_id, {})
        train_key = "inbound_trains" if self.direction == "inbound" else "outbound_trains"
        d_trains = tbd.get(train_key, {})
        m_trains = route.get(train_key, {})

        # 2次元グリッドの構築
        plain_text_rows = []
        custom_data_grid = []

        for r in range(min_row, max_row + 1):
            plain_row = []
            custom_row = []
            row_info = self.get_row_info(r)

            for c in range(min_col, max_col + 1):
                # 該当セルが選択されているか確認
                # 矩形範囲全体を走査（未選択セルは空値として扱う）
                is_selected = any(idx.row() == r and idx.column() == c for idx in selected_indexes)
                idx = self.index(r, c)

                if not is_selected or c >= len(self.train_ids):
                    plain_row.append("")
                    custom_row.append({
                        "kind": row_info.get("kind"),
                        "row_info": row_info,
                        "value": None,
                        "track_id": None,
                        "stop_type": None
                    })
                    continue

                train_id = self.train_ids[c]
                d_train = d_trains.get(train_id, {})
                m_train = m_trains.get(train_id, {})

                # 表示テキスト (DisplayRole) - 番線表示は除外
                display_str = str(self.data(idx, Qt.DisplayRole) or "")
                plain_row.append(display_str)

                # 独自形式データのセル情報
                cell_data = {
                    "kind": row_info.get("kind"),
                    "row_info": row_info,
                    "value": None,
                    "track_id": None,
                    "stop_type": None
                }

                kind = row_info.get("kind")
                if kind == "train_number":
                    cell_data["value"] = m_train.get("train_number", "")
                elif kind == "diagrams":
                    cell_data["value"] = copy.deepcopy(m_train.get("_diagram_ids", []))
                elif kind == "operations":
                    ops_data = []
                    diagram_ops = self.project.diagrams.get(self.diagram_id, {}).get("operations", {})
                    for op in d_train.get("operations", []):
                        op_id = op.get("operation_id") if isinstance(op, dict) else op
                        op_obj = diagram_ops.get(op_id, {}) if op_id else {}
                        op_num = op_obj.get("operation_number")
                        ops_data.append({
                            "operation_id": op_id,
                            "operation_number": op_num
                        })
                    cell_data["value"] = ops_data
                elif kind == "car_count":
                    cell_data["value"] = d_train.get("car_count")
                elif kind == "train_type":
                    tt_id = m_train.get("train_type_id")
                    tt_obj = self.project.train_types.get(tt_id, {}) if tt_id else {}
                    cell_data["value"] = tt_id
                    cell_data["train_type_info"] = {
                        "train_type_id": tt_id,
                        "train_type_name": tt_obj.get("train_type_name"),
                        "train_type_short_name": tt_obj.get("train_type_short_name"),
                        "train_name": tt_obj.get("train_name")
                    }
                elif kind == "named_train_number":
                    cell_data["value"] = m_train.get("named_train_number")
                elif kind == "destination":
                    cell_data["value"] = self.project.get_localized_text(d_train.get("destination"))
                elif kind == "subsequent_trains":
                    cell_data["value"] = copy.deepcopy(d_train.get("subsequent_trains", []))
                elif kind == "note":
                    cell_data["value"] = self.project.get_localized_text(m_train.get("note"))
                elif kind == "station_time":
                    stop_idx = row_info.get("stop_idx")
                    stop_map = m_train.get("_stop_map")
                    if stop_map is not None:
                        stop = stop_map.get(stop_idx)
                    else:
                        stop = next((s for s in m_train.get("stops", []) if s.get("stop_idx") == stop_idx), None)

                    if stop:
                        time_key = "arrival_time" if row_info.get("time_type") == "arr" else "departure_time"
                        cell_data["value"] = stop.get(time_key)  # hh:mm:ss または None
                        cell_data["track_id"] = stop.get("track_id")
                        cell_data["stop_type"] = stop.get("stop_type", 1)
                    else:
                        cell_data["value"] = None
                        cell_data["track_id"] = None
                        cell_data["stop_type"] = 1

                custom_row.append(cell_data)

            plain_text_rows.append("\t".join(plain_row))
            custom_data_grid.append(custom_row)

        plain_text = "\n".join(plain_text_rows)

        # 各列に対応する列車IDのリスト
        col_train_ids = []
        for c in range(min_col, max_col + 1):
            if c < len(self.train_ids):
                col_train_ids.append(self.train_ids[c])
            else:
                col_train_ids.append(None)

        payload = {
            "version": "1.0",
            "num_rows": len(custom_data_grid),
            "num_cols": len(custom_data_grid[0]) if custom_data_grid else 0,
            "train_ids": col_train_ids,
            "grid": custom_data_grid
        }
        json_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")

        mime_data = QMimeData()
        mime_data.setText(plain_text)
        mime_data.setData("application/x-optdia-timetable-data", QByteArray(json_bytes))

        clipboard = QApplication.clipboard()
        clipboard.setMimeData(mime_data)
        return True

    def paste_cells(self, start_index: QModelIndex, target_shape: Optional[Tuple[int, int]] = None, parent_widget=None) -> bool:
        """クリップボードからデータを取得し、start_index を左上として貼り付ける。
        target_shape が指定され、クリップボードの範囲より大きい場合はデータを反復して貼り付ける。"""
        if not start_index.isValid() or not self.route_id or not self.diagram_id:
            return False

        clipboard = QApplication.clipboard()
        mime_data = clipboard.mimeData()

        # MIMEタイプの検証
        if not mime_data.hasFormat("application/x-optdia-timetable-data"):
            QMessageBox.critical(parent_widget, "貼り付けエラー", "クリップボードに貼り付け可能な時刻表データがありません。")
            return False

        raw_data = bytes(mime_data.data("application/x-optdia-timetable-data"))
        try:
            payload = json.loads(raw_data.decode("utf-8"))
            src_grid = payload.get("grid", [])
            src_rows = payload.get("num_rows", len(src_grid))
            src_cols = payload.get("num_cols", len(src_grid[0]) if src_grid else 0)
            src_col_train_ids = payload.get("train_ids", [])
        except Exception:
            QMessageBox.critical(parent_widget, "貼り付けエラー", "クリップボードのデータ形式が不正です。")
            return False

        if not src_grid or src_rows == 0 or src_cols == 0:
            return False

        # 選択範囲のサイズに応じて反復（タイリング）
        if target_shape is not None:
            tgt_rows, tgt_cols = target_shape
            num_rows = max(src_rows, tgt_rows)
            num_cols = max(src_cols, tgt_cols)
        else:
            num_rows = src_rows
            num_cols = src_cols

        grid = []
        tiled_src_train_ids = []
        for r in range(num_rows):
            row_cells = []
            for c in range(num_cols):
                src_c = c % src_cols
                cell_copy = copy.deepcopy(src_grid[r % src_rows][src_c])
                row_cells.append(cell_copy)
            grid.append(row_cells)

        for c in range(num_cols):
            src_c = c % src_cols
            if src_col_train_ids and src_c < len(src_col_train_ids):
                tiled_src_train_ids.append(src_col_train_ids[src_c])
            else:
                tiled_src_train_ids.append(None)

        start_row = start_index.row()
        start_col = start_index.column()
        total_table_rows = self.rowCount()

        # --- 整合性チェック (貼り付け前に全体を検証) ---
        # 1. 行種類の適合性チェック
        for r_offset, row_cells in enumerate(grid):
            target_row = start_row + r_offset
            if target_row >= total_table_rows:
                # テーブルの行数を超える場合は貼り付け不可（またはエラー）
                QMessageBox.critical(parent_widget, "貼り付けエラー", "貼り付け先の行範囲がテーブルの行数を超えています。")
                return False

            target_row_info = self.get_row_info(target_row)
            target_kind = target_row_info.get("kind")

            for c_offset, cell in enumerate(row_cells):
                src_kind = cell.get("kind")
                # 行の種類の整合性
                # 駅発着時刻同士は許容（src_kind == "station_time" and target_kind == "station_time"）
                if src_kind != target_kind:
                    if not (src_kind == "station_time" and target_kind == "station_time"):
                        QMessageBox.critical(
                            parent_widget,
                            "貼り付けエラー",
                            f"異なる種類の行にデータを貼り付けることはできません。（{src_kind} → {target_kind}）"
                        )
                        return False

        # --- 列数がテーブルからはみ出す場合の自動列車追加 ---
        needed_cols = start_col + num_cols
        current_cols = len(self.train_ids)
        if needed_cols > current_cols:
            cols_to_add = needed_cols - current_cols
            route = self.project.routes.get(self.route_id, {})
            tbd = route.setdefault("trains_by_diagram", {}).setdefault(self.diagram_id, {})
            train_key = "inbound_trains" if self.direction == "inbound" else "outbound_trains"
            order_key = f"{train_key}_order"
            d_trains = tbd.setdefault(train_key, {})
            order = tbd.setdefault(order_key, [])
            m_trains = route.setdefault(train_key, {})

            add_train_events = []
            for _ in range(cols_to_add):
                while True:
                    new_id = generate_random_id()
                    if new_id not in d_trains and new_id not in m_trains:
                        break
                new_d = {
                    "train_id": new_id,
                    "operations": [],
                    "car_count": None,
                    "destination": None,
                    "subsequent_trains": [],
                    "to_be_saved": True
                }
                new_m = {
                    "train_number": "",
                    "train_type_id": None,
                    "named_train_number": None,
                    "note": "",
                    "stops": [],
                    "_diagram_ids": [self.diagram_id]
                }
                ins_idx = len(order)
                d_trains[new_id] = new_d
                m_trains[new_id] = new_m
                order.append(new_id)
                add_train_events.append(AddTrainEvent(self.route_id, self.direction, new_id, self.diagram_id, ins_idx, new_d, new_m))

            self.train_ids = order

        # クリップボード列車ID -> 貼り付け先列車ID のマップ作成（連続する列車の再割り当て用）
        src_train_id_to_dest = {}
        for c_offset in range(num_cols):
            dest_col = start_col + c_offset
            src_tid = tiled_src_train_ids[c_offset]
            if src_tid and dest_col < len(self.train_ids):
                # 最初の対応関係を記録（重複があっても最初または最新の列に対応付け）
                src_train_id_to_dest[src_tid] = {
                    "route_id": self.route_id,
                    "direction": self.direction,
                    "train_id": self.train_ids[dest_col]
                }

        # --- データの適用と履歴イベントの生成 ---
        route = self.project.routes.get(self.route_id, {})
        tbd = route.get("trains_by_diagram", {}).get(self.diagram_id, {})
        train_key = "inbound_trains" if self.direction == "inbound" else "outbound_trains"
        d_trains = tbd.get(train_key, {})
        m_trains = route.get(train_key, {})

        events_to_push = []
        if 'add_train_events' in locals() and add_train_events:
            events_to_push.extend(add_train_events)

        affected_cols = set()
        skipped_headers = []

        diagram_ops = self.project.diagrams.get(self.diagram_id, {}).get("operations", {})

        for c_offset in range(num_cols):
            col = start_col + c_offset
            if col >= len(self.train_ids):
                continue
            train_id = self.train_ids[col]
            d_train = d_trains.get(train_id)
            m_train = m_trains.get(train_id)
            if not d_train or not m_train:
                continue

            col_changed = False
            col_events = []
            all_stops_before = {s["stop_idx"]: copy.deepcopy(s) for s in m_train.get("stops", []) if "stop_idx" in s}

            for r_offset in range(num_rows):
                row = start_row + r_offset
                if row >= total_table_rows:
                    continue
                cell = grid[r_offset][c_offset]
                target_row_info = self.get_row_info(row)
                target_kind = target_row_info.get("kind")
                val = cell.get("value")

                if target_kind == "train_number":
                    new_val = str(val) if val is not None else ""
                    if m_train.get("train_number") != new_val:
                        old_val = m_train.get("train_number", "")
                        m_train["train_number"] = new_val
                        col_events.append(ChangeTrainNumberEvent(self.route_id, self.direction, train_id, old_val, new_val))
                        col_changed = True

                elif target_kind == "diagrams":
                    if isinstance(val, list):
                        raw_dids = list(val)
                        # 存在しない運転ダイヤIDは無視し、存在するもののみ抽出
                        valid_dids = [did for did in raw_dids if did in self.project.diagrams]
                        if any(did not in self.project.diagrams for did in raw_dids):
                            if "運転日" not in skipped_headers:
                                skipped_headers.append("運転日")
                        # 現在表示中の運転ダイヤが含まれていなければ自動追加
                        if self.diagram_id not in valid_dids:
                            valid_dids.append(self.diagram_id)

                        old_dids = list(m_train.get("_diagram_ids", []))
                        if old_dids != valid_dids:
                            # 削除されたダイヤと追加されたダイヤのイベントを生成
                            for did in old_dids:
                                if did not in valid_dids:
                                    tbd_old = route.get("trains_by_diagram", {}).get(did, {})
                                    dt_old = tbd_old.get(train_key, {}).get(train_id, {})
                                    ord_old = tbd_old.get(f"{train_key}_order", [])
                                    idx_old = ord_old.index(train_id) if train_id in ord_old else 0
                                    col_events.append(RemoveTrainDiagramEvent(self.route_id, self.direction, train_id, did, idx_old, dt_old))
                                    if train_id in ord_old: ord_old.remove(train_id)
                                    if train_id in tbd_old.get(train_key, {}): del tbd_old[train_key][train_id]
                            for did in valid_dids:
                                if did not in old_dids:
                                    tbd_new = route.setdefault("trains_by_diagram", {}).setdefault(did, {})
                                    dt_new = tbd_new.setdefault(train_key, {})
                                    ord_new = tbd_new.setdefault(f"{train_key}_order", [])
                                    dt_obj = {
                                        "train_id": train_id,
                                        "operations": [],
                                        "car_count": None,
                                        "destination": None,
                                        "subsequent_trains": [],
                                        "to_be_saved": True
                                    }
                                    dt_new[train_id] = dt_obj
                                    ord_new.append(train_id)
                                    col_events.append(AddTrainDiagramEvent(self.route_id, self.direction, train_id, did, len(ord_new) - 1, dt_obj))
                            m_train["_diagram_ids"] = valid_dids
                            col_changed = True

                elif target_kind == "operations":
                    if isinstance(val, list):
                        resolved_ops = []
                        has_skipped_op = False
                        for op_item in val:
                            if isinstance(op_item, dict):
                                op_id = op_item.get("operation_id")
                                op_num = op_item.get("operation_number")
                            else:
                                op_id = op_item
                                op_num = None

                            # 1. IDが現在のダイヤに存在するか確認
                            if op_id and op_id in diagram_ops:
                                resolved_ops.append({"operation_id": op_id})
                            elif op_num is not None:
                                # 2. 運用番号が一致する運用を検索
                                matched_id = None
                                for d_op_id, d_op in diagram_ops.items():
                                    if d_op.get("operation_number") == op_num or str(d_op.get("operation_number")) == str(op_num):
                                        matched_id = d_op_id
                                        break
                                if matched_id:
                                    resolved_ops.append({"operation_id": matched_id})
                                else:
                                    has_skipped_op = True
                            else:
                                has_skipped_op = True

                        if has_skipped_op and "運用番号" not in skipped_headers:
                            skipped_headers.append("運用番号")

                        old_ops = copy.deepcopy(d_train.get("operations", []))
                        if old_ops != resolved_ops:
                            d_train["operations"] = resolved_ops
                            col_events.append(ChangeTrainOperationEvent(self.route_id, self.direction, train_id, self.diagram_id, old_ops, resolved_ops))
                            col_changed = True

                elif target_kind == "car_count":
                    new_val = int(val) if val is not None and str(val).strip() != "" else None
                    if d_train.get("car_count") != new_val:
                        old_val = d_train.get("car_count")
                        d_train["car_count"] = new_val
                        col_events.append(ChangeTrainCarCountEvent(self.route_id, self.direction, train_id, self.diagram_id, old_val, new_val))
                        col_changed = True

                elif target_kind == "train_type":
                    tt_info = cell.get("train_type_info") or {}
                    raw_tt_id = val or tt_info.get("train_type_id")
                    resolved_tt_id = None

                    if raw_tt_id and raw_tt_id in self.project.train_types:
                        resolved_tt_id = raw_tt_id
                    elif raw_tt_id or tt_info:
                        tt_name = tt_info.get("train_type_name")
                        tt_short = tt_info.get("train_type_short_name")
                        t_name = tt_info.get("train_name")

                        # 検索条件: (train_type_name と train_name が共に一致) または (train_type_short_name が一致)
                        for p_tt_id, p_tt in self.project.train_types.items():
                            match1 = (tt_name is not None and p_tt.get("train_type_name") == tt_name and p_tt.get("train_name") == t_name)
                            match2 = (tt_short is not None and p_tt.get("train_type_short_name") == tt_short)
                            if match1 or match2:
                                resolved_tt_id = p_tt_id
                                break

                        if not resolved_tt_id and (raw_tt_id is not None or tt_name or tt_short):
                            if "種別・愛称" not in skipped_headers:
                                skipped_headers.append("種別・愛称")

                    if m_train.get("train_type_id") != resolved_tt_id:
                        old_val = m_train.get("train_type_id")
                        m_train["train_type_id"] = resolved_tt_id
                        col_events.append(ChangeTrainTypeEvent(self.route_id, self.direction, train_id, old_val, resolved_tt_id))
                        col_changed = True

                elif target_kind == "named_train_number":
                    new_val = int(val) if val is not None and str(val).strip() != "" else None
                    if m_train.get("named_train_number") != new_val:
                        old_val = m_train.get("named_train_number")
                        m_train["named_train_number"] = new_val
                        col_events.append(ChangeTrainNamedNumberEvent(self.route_id, self.direction, train_id, old_val, new_val))
                        col_changed = True

                elif target_kind == "destination":
                    lang = self.project.metadata.get("language")
                    old_val = copy.deepcopy(d_train.get("destination"))
                    if isinstance(val, dict):
                        new_val = copy.deepcopy(val)
                        if old_val != new_val:
                            d_train["destination"] = new_val
                            col_events.append(ChangeTrainDestinationEvent(self.route_id, self.direction, train_id, self.diagram_id, old_val, new_val))
                            col_changed = True
                    else:
                        new_val = val if val else None
                        self.project.set_localized_text(d_train, "destination", new_val, lang=lang, allow_none=True)
                        if d_train.get("destination") != old_val:
                            col_events.append(ChangeTrainDestinationEvent(self.route_id, self.direction, train_id, self.diagram_id, old_val, new_val, lang=lang))
                            col_changed = True

                elif target_kind == "subsequent_trains":
                    if isinstance(val, list):
                        resolved_subs = []
                        for sub in val:
                            s_rid = sub.get("route_id")
                            s_dir = sub.get("direction")
                            s_tid = sub.get("train_id")
                            if s_tid in src_train_id_to_dest:
                                # 同時にクリップボードにあった列の列車IDに置き換え
                                resolved_subs.append(copy.deepcopy(src_train_id_to_dest[s_tid]))
                            else:
                                # そのままの情報を検証して使用
                                if s_rid or s_dir or s_tid:
                                    sub_route = self.project.routes.get(s_rid)
                                    if sub_route:
                                        sub_train_key = "inbound_trains" if s_dir == "inbound" else "outbound_trains"
                                        if s_tid in sub_route.get(sub_train_key, {}):
                                            resolved_subs.append(copy.deepcopy(sub))
                                        else:
                                            if "連続する列車" not in skipped_headers:
                                                skipped_headers.append("連続する列車")
                                    else:
                                        if "連続する列車" not in skipped_headers:
                                            skipped_headers.append("連続する列車")

                        old_subs = copy.deepcopy(d_train.get("subsequent_trains", []))
                        if old_subs != resolved_subs:
                            d_train["subsequent_trains"] = resolved_subs
                            col_events.append(ChangeSubsequentTrainEvent(self.route_id, self.direction, train_id, self.diagram_id, old_subs, resolved_subs))
                            col_changed = True

                elif target_kind == "note":
                    lang = self.project.metadata.get("language")
                    old_val = copy.deepcopy(m_train.get("note"))
                    if isinstance(val, dict):
                        new_val = copy.deepcopy(val)
                        if old_val != new_val:
                            m_train["note"] = new_val
                            col_events.append(ChangeTrainNoteEvent(self.route_id, self.direction, train_id, old_val, new_val))
                            col_changed = True
                    else:
                        new_val = str(val) if val is not None else ""
                        self.project.set_localized_text(m_train, "note", new_val, lang=lang, allow_none=False)
                        if m_train.get("note") != old_val:
                            col_events.append(ChangeTrainNoteEvent(self.route_id, self.direction, train_id, old_val, new_val, lang=lang))
                            col_changed = True

                elif target_kind == "station_time":
                    stop_idx = target_row_info["stop_idx"]
                    config = self.full_stop_configs[stop_idx]
                    seg_id = config["segment_id"]
                    seid = config.get("station_entry_id")

                    if "stops" not in m_train:
                        m_train["stops"] = []

                    stop = next((s for s in m_train["stops"] if s.get("stop_idx") == stop_idx), None)

                    # コピー元とコピー先が同一駅かどうかで発着番線の扱いを決定
                    src_row_info = cell.get("row_info") or {}
                    src_station_id = src_row_info.get("station_id")
                    tgt_station_id = target_row_info.get("station_id")
                    is_same_station = (src_station_id is not None and src_station_id == tgt_station_id)

                    new_track_id = cell.get("track_id") if is_same_station else config.get("track_id")
                    new_stop_type = cell.get("stop_type", 1)
                    if new_stop_type is None:
                        new_stop_type = 1

                    raw_time = cell.get("value")
                    formatted_time = self._format_time(raw_time) if raw_time else None
                    time_key = "arrival_time" if target_row_info.get("time_type") == "arr" else "departure_time"

                    if not stop:
                        if formatted_time is not None or new_track_id is not None or new_stop_type != 1:
                            stop = {
                                "segment_id": seg_id,
                                "station_entry_id": seid,
                                "track_id": new_track_id,
                                "arrival_time": None,
                                "departure_time": None,
                                "stop_type": new_stop_type,
                                "stop_idx": stop_idx
                            }
                            stop[time_key] = formatted_time
                            m_train["stops"].append(stop)
                            col_changed = True
                    else:
                        if stop.get(time_key) != formatted_time:
                            stop[time_key] = formatted_time
                            col_changed = True
                        if is_same_station and cell.get("track_id") is not None and stop.get("track_id") != cell.get("track_id"):
                            stop["track_id"] = cell.get("track_id")
                            col_changed = True
                        if cell.get("stop_type") is not None and stop.get("stop_type") != new_stop_type:
                            stop["stop_type"] = new_stop_type
                            col_changed = True

            # 駅行の差分からイベントを生成
            if "stops" in m_train:
                m_train["stops"].sort(key=lambda x: x.get("stop_idx", 0))
                # 完全に空になったストップの除去、変更、追加を検出
                new_stops = []
                for s in m_train["stops"]:
                    s_idx = s.get("stop_idx")
                    old_s = all_stops_before.get(s_idx)
                    arr = s.get("arrival_time")
                    dep = s.get("departure_time")
                    if arr is None and dep is None and s.get("stop_type", 1) == 1 and s.get("track_id") == self.full_stop_configs[s_idx].get("track_id"):
                        if old_s is not None:
                            old_pos = list(all_stops_before.keys()).index(s_idx)
                            col_events.append(RemoveTrainStopEvent(self.route_id, self.direction, train_id, old_pos, old_s))
                            col_changed = True
                    else:
                        new_stops.append(s)
                        if old_s is None:
                            col_events.append(AddTrainStopEvent(self.route_id, self.direction, train_id, len(new_stops) - 1, s))
                            col_changed = True
                        elif old_s != s:
                            col_events.append(ChangeTrainStopEvent(self.route_id, self.direction, train_id, s_idx, old_s, s))
                            col_changed = True
                m_train["stops"] = new_stops

            if col_changed:
                events_to_push.extend(col_events)
                affected_cols.add(col)

        if events_to_push:
            if self.history_manager:
                self.history_manager.push_events(events_to_push)
            self.clear_destination_cache()

            # 保存フラグの更新
            converted = False
            for col in affected_cols:
                for i in range(col + 1):
                    tid = self.train_ids[i]
                    t = d_trains.get(tid)
                    if t and not t.get("to_be_saved"):
                        t["to_be_saved"] = True
                        converted = True
                m_t = m_trains.get(self.train_ids[col])
                if m_t:
                    self._normalize_train_stops(m_t)

            if converted or ('add_train_events' in locals() and add_train_events):
                self.update_data(self.route_id, self.diagram_id, self.direction)
            else:
                for col in affected_cols:
                    self._update_paint_cache_for_col(col)
                    self.dataChanged.emit(
                        self.index(0, col),
                        self.index(self.rowCount() - 1, col),
                        [Qt.DisplayRole, Qt.EditRole, Qt.ForegroundRole, Qt.BackgroundRole, StopTypeRole]
                    )

            if skipped_headers:
                joined_headers = "、".join(skipped_headers)
                QMessageBox.information(
                    parent_widget,
                    "貼り付けのスキップ",
                    f"現在編集中のデータに登録されていない{joined_headers}の貼り付けをスキップしました"
                )

            return True

        if skipped_headers:
            joined_headers = "、".join(skipped_headers)
            QMessageBox.information(
                parent_widget,
                "貼り付けのスキップ",
                f"現在編集中のデータに登録されていない{joined_headers}の貼り付けをスキップしました"
            )

        return False
