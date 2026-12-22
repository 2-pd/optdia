import copy
import os
import json
import random
import string
import gzip
from PySide6.QtWidgets import QMessageBox

# プロジェクトファイルの仕様バージョン (optdia_project.ts の定義に準拠)
PROJECT_SCHEMA_VERSION = "2027.01.001"
DEFAULT_PROJECT_LANGUAGE = "ja"


class SchemaVersionError(Exception):
    """プロジェクトファイルの仕様バージョンがアプリケーションより新しい場合に発生する例外"""
    pass


# ランダムな英数字からなるIDを生成する関数
def generate_random_id(id_length: int = 16) -> str:
    chars = string.ascii_letters + string.digits
    return "".join(random.choices(chars, k=id_length))


def id_to_en_name(entity_id: str) -> str:
    """IDから英語表記の名称を生成する（先頭小文字を大文字化、アンダーバーを半角スペースに置換）"""
    if not entity_id:
        return ""
    name = entity_id.replace("_", " ")
    if name and "a" <= name[0] <= "z":
        name = name[0].upper() + name[1:]
    return name


def is_newer_schema_version(file_version: str, current_version: str) -> bool:
    """
    バージョン番号文字列をピリオドで分割し、整数キャストして大小比較を行う。
    file_version が current_version より大きい場合に True を返す。
    """
    try:
        file_parts = [int(x) for x in str(file_version).split(".")]
        curr_parts = [int(x) for x in str(current_version).split(".")]
        return file_parts > curr_parts
    except (ValueError, TypeError, AttributeError):
        return False


def is_older_schema_version(file_version: str, target_version: str) -> bool:
    """
    バージョン番号文字列をピリオドで分割し、整数キャストして大小比較を行う。
    file_version が target_version より小さい場合に True を返す。
    """
    try:
        file_parts = [int(x) for x in str(file_version).split(".")]
        target_parts = [int(x) for x in str(target_version).split(".")]
        return file_parts < target_parts
    except (ValueError, TypeError, AttributeError):
        return True


def migrate_to_2026_09_002(data: dict) -> dict:
    """
    2026.09.002 未満の仕様で作成されたプロジェクトデータ辞書を 2026.09.002 の仕様へ移行する。
    - optdia_line_station_entry に station_entry_id (英数字12文字) を追加
    - optdia_train_stop の station_id を station_entry_id に置換
    - optdia_line_segment の start_station と end_station を start_station_entry と end_station_entry に置換
    - metadata.project_schema_version を 2026.09.002 に更新
    """
    entities = data.get("entities", {})
    lines = entities.get("lines", [])

    # line_id -> {station_id: station_entry_id} のマッピングおよび駅ID全体のフォールバック用辞書
    line_station_to_entry_id = {}
    station_to_entry_ids = {}

    for line in lines:
        line_id = line.get("line_id")
        line_station_to_entry_id[line_id] = {}
        for entry in line.get("station_list", []):
            if not entry.get("station_entry_id"):
                entry["station_entry_id"] = generate_random_id(12)
            sid = entry.get("station_id")
            eid = entry["station_entry_id"]
            if sid:
                line_station_to_entry_id[line_id][sid] = eid
                station_to_entry_ids.setdefault(sid, []).append(eid)

    routes = entities.get("routes", [])
    for route in routes:
        # segment_id -> line_id マッピングおよび line_segments の移行
        segment_to_line = {}
        for seg in route.get("line_segments", []):
            seg_id = seg.get("segment_id")
            lid = seg.get("line_id")
            if seg_id and lid:
                segment_to_line[seg_id] = lid

            if "start_station" in seg and "start_station_entry" not in seg:
                start_sid = seg.get("start_station")
                start_eid = line_station_to_entry_id.get(lid, {}).get(start_sid) or (station_to_entry_ids.get(start_sid, [None])[0])
                seg["start_station_entry"] = start_eid
            if "end_station" in seg and "end_station_entry" not in seg:
                end_sid = seg.get("end_station")
                end_eid = line_station_to_entry_id.get(lid, {}).get(end_sid) or (station_to_entry_ids.get(end_sid, [None])[0])
                seg["end_station_entry"] = end_eid
            if "start_station" in seg:
                del seg["start_station"]
            if "end_station" in seg:
                del seg["end_station"]

        # inbound_trains と outbound_trains 内の stops を更新
        for train_key in ["inbound_trains", "outbound_trains"]:
            trains = route.get(train_key, {})
            train_items = trains.values() if isinstance(trains, dict) else trains
            for train in train_items:
                for stop in train.get("stops", []):
                    sid = stop.get("station_id")
                    if not stop.get("station_entry_id"):
                        seg_id = stop.get("segment_id")
                        lid = segment_to_line.get(seg_id)
                        entry_id = None
                        if lid and lid in line_station_to_entry_id and sid in line_station_to_entry_id[lid]:
                            entry_id = line_station_to_entry_id[lid][sid]
                        elif sid and sid in station_to_entry_ids and station_to_entry_ids[sid]:
                            entry_id = station_to_entry_ids[sid][0]
                        else:
                            entry_id = generate_random_id(12)
                        stop["station_entry_id"] = entry_id

                    if "station_id" in stop:
                        del stop["station_id"]

    if "metadata" in data:
        data["metadata"]["project_schema_version"] = "2026.09.002"

    return data


def migrate_to_2026_10_001(data: dict) -> dict:
    """
    2026.09.002 の仕様で作成されたプロジェクトデータ辞書を 2026.10.001 の仕様へ移行する。
    - metadata に railroad_id, timetable_revision_date, timezone, publishers を追加
    - entities に agencies を追加
    - optdia_line の station_list を station_entries にリネーム
    - optdia_line に line_type と agency_ids を追加
    - optdia_station に latitude と longitude を追加
    - optdia_line_station_entry に operating_kilometers を追加
    - metadata.project_schema_version を 2026.10.001 に更新
    """
    metadata = data.setdefault("metadata", {})
    metadata.setdefault("railroad_id", None)
    metadata.setdefault("timetable_revision_date", None)
    metadata.setdefault("timezone", "Asia/Tokyo")
    metadata.setdefault("publishers", [])

    entities = data.setdefault("entities", {})
    entities.setdefault("agencies", [])

    for line in entities.get("lines", []):
        # station_list → station_entries へリネーム
        if "station_list" in line and "station_entries" not in line:
            line["station_entries"] = line.pop("station_list")
        # 新規キーのデフォルト値を設定
        line.setdefault("line_type", "rail")
        line.setdefault("agency_ids", [])
        # station_entries 内の各エントリに operating_kilometers を追加
        for entry in line.get("station_entries", []):
            entry.setdefault("operating_kilometers", None)

    for station in entities.get("stations", {}).values():
        station.setdefault("latitude", None)
        station.setdefault("longitude", None)

    metadata["project_schema_version"] = "2026.10.001"

    return data


def migrate_to_2026_11_001(data: dict) -> dict:
    """
    2026.10.001 の仕様で作成されたプロジェクトデータ辞書を 2026.11.001 の仕様へ移行する。
    - optdia_line に clockwise_is_inbound を追加 (デフォルト値: null)
    - optdia_station に station_code を追加 (デフォルト値: null)
    - optdia_station に show_track_allocation_chart を追加 (デフォルト値: False)
    - optdia_station_track に available_for_passengers を追加 (デフォルト値: 所属駅の is_signal_station が True なら False、False なら True)
    - optdia_train_type に train_type_code を追加 (デフォルト値: null)
    - optdia_operation に shunting_operations を追加 (デフォルト値: [])
    - optdia_operation_group に operation_group_code を追加 (デフォルト値: null)
    - metadata.project_schema_version を 2026.11.001 に更新
    """
    entities = data.setdefault("entities", {})

    for line in entities.get("lines", []):
        line.setdefault("clockwise_is_inbound", None)

    for station in entities.get("stations", {}).values():
        station.setdefault("station_code", None)
        station.setdefault("show_track_allocation_chart", False)
        for track in station.get("tracks", []):
            track.setdefault("available_for_passengers", not station.get("is_signal_station", False))

    for train_type in entities.get("train_types", []):
        train_type.setdefault("train_type_code", None)

    for diagram in entities.get("diagrams", []):
        for operation in diagram.get("operations", {}).values():
            operation.setdefault("shunting_operations", [])
        for operation_group in diagram.get("operation_groups", []):
            operation_group.setdefault("operation_group_code", None)

    data.setdefault("metadata", {})["project_schema_version"] = "2026.11.001"

    return data


def _to_localized_dict(
    value,
    lang: str = DEFAULT_PROJECT_LANGUAGE,
    en_name: str = None,
    allow_none: bool = False,
    is_name: bool = False,
    ja_hira: str = None,
):
    """文字列またはNoneを多言語辞書形式に変換する"""
    if value is None:
        if allow_none:
            return None
        result = {}
    elif isinstance(value, dict):
        result = dict(value)
    else:
        result = {lang: str(value)}
    if en_name is not None and "en" not in result:
        result["en"] = en_name
    if is_name and "ja-Hira" not in result:
        result["ja-Hira"] = "" if ja_hira is None else str(ja_hira)
    return result


def migrate_to_2027_01_001(data: dict) -> dict:
    """
    2026.11.001 の仕様で作成されたプロジェクトデータ辞書を 2027.01.001 の仕様へ移行する。
    - metadata に language (デフォルト: "ja") と time_resolution_seconds (既存移行時: 1) を追加
    - 各名称・説明文・備考等の文字列フィールドを多言語辞書形式 (optdia_localized_name / optdia_localized_text) に変換
    - ID を持つエンティティの名称・短縮名には、ID から生成した英語名称 ("en") を追加
    - optdia_localized_name 型の全ての辞書に "ja-Hira" キーを追加 (station_name 以外は空文字列)
    - 各種キー名変更 (station_name_kana 統合, station_initial -> station_short_name,
      diagram_initial -> diagram_short_name, train_type/operation/operation_group の色キー変更,
      formations_can_changed -> formations_can_be_changed)
    - metadata.project_schema_version を 2027.01.001 に更新
    """
    metadata = data.setdefault("metadata", {})
    lang = metadata.setdefault("language", DEFAULT_PROJECT_LANGUAGE)
    metadata.setdefault("time_resolution_seconds", 1)

    railroad_id = metadata.get("railroad_id")
    railroad_en = id_to_en_name(railroad_id) if railroad_id else None
    metadata["railroad_name"] = _to_localized_dict(
        metadata.get("railroad_name", ""), lang=lang, en_name=railroad_en, is_name=True
    )
    metadata["description"] = _to_localized_dict(metadata.get("description", ""), lang=lang)
    metadata["license_text"] = _to_localized_dict(metadata.get("license_text", ""), lang=lang)

    for pub in metadata.get("publishers", []):
        if isinstance(pub, dict):
            pub["publisher_name"] = _to_localized_dict(
                pub.get("publisher_name", ""), lang=lang, is_name=True
            )
            pub["publisher_description"] = _to_localized_dict(pub.get("publisher_description", ""), lang=lang)

    entities = data.setdefault("entities", {})

    for agency in entities.get("agencies", []):
        en_name = id_to_en_name(agency.get("agency_id", "")) or None
        agency["agency_name"] = _to_localized_dict(
            agency.get("agency_name", ""), lang=lang, en_name=en_name, is_name=True
        )
        agency["agency_short_name"] = _to_localized_dict(
            agency.get("agency_short_name", ""), lang=lang, en_name=en_name
        )

    for line in entities.get("lines", []):
        en_name = id_to_en_name(line.get("line_id", "")) or None
        line["line_name"] = _to_localized_dict(
            line.get("line_name", ""), lang=lang, en_name=en_name, is_name=True
        )

    for station_id, station in entities.get("stations", {}).items():
        en_name = id_to_en_name(station_id) or None
        kana = station.pop("station_name_kana", "")
        station["station_name"] = _to_localized_dict(
            station.get("station_name", ""), lang=lang, en_name=en_name, is_name=True, ja_hira=kana
        )
        if "station_initial" in station and "station_short_name" not in station:
            station_short_raw = station.pop("station_initial")
        else:
            station.pop("station_initial", None)
            station_short_raw = station.get("station_short_name")
        station["station_short_name"] = _to_localized_dict(
            station_short_raw, lang=lang, en_name=en_name, allow_none=True
        )
        for track in station.get("tracks", []):
            track_en = id_to_en_name(track.get("track_id", "")) or None
            track["track_name"] = _to_localized_dict(
                track.get("track_name", ""), lang=lang, en_name=track_en, is_name=True
            )
            track["track_short_name"] = _to_localized_dict(
                track.get("track_short_name", ""), lang=lang, en_name=track_en
            )

    for route in entities.get("routes", []):
        en_name = id_to_en_name(route.get("route_id", "")) or None
        route["route_name"] = _to_localized_dict(
            route.get("route_name", ""), lang=lang, en_name=en_name, is_name=True
        )
        for train_key in ["inbound_trains", "outbound_trains"]:
            trains = route.get(train_key, {})
            train_items = trains.values() if isinstance(trains, dict) else trains
            for train in train_items:
                if isinstance(train, dict):
                    train["note"] = _to_localized_dict(train.get("note", ""), lang=lang)
        for diagram_trains in route.get("trains_by_diagram", {}).values():
            for train_key in ["inbound_trains", "outbound_trains"]:
                d_trains = diagram_trains.get(train_key, [])
                d_items = d_trains.values() if isinstance(d_trains, dict) else d_trains
                for d_train in d_items:
                    if isinstance(d_train, dict):
                        d_train["destination"] = _to_localized_dict(
                            d_train.get("destination"), lang=lang, allow_none=True, is_name=True
                        )

    for train_type in entities.get("train_types", []):
        train_type["train_type_name"] = _to_localized_dict(
            train_type.get("train_type_name", ""), lang=lang, is_name=True
        )
        train_type["train_type_short_name"] = _to_localized_dict(
            train_type.get("train_type_short_name", ""), lang=lang
        )
        train_type["train_name"] = _to_localized_dict(
            train_type.get("train_name"), lang=lang, allow_none=True, is_name=True
        )
        if "main_color" in train_type and "primary_color" not in train_type:
            train_type["primary_color"] = train_type.pop("main_color")
        else:
            train_type.pop("main_color", None)
        train_type.setdefault("primary_color", "#333333")
        train_type.setdefault("secondary_color", None)
        train_type.setdefault("timetable_text_color", "#333333")
        if "background_color" in train_type and "timetable_background_color" not in train_type:
            train_type["timetable_background_color"] = train_type.pop("background_color")
        else:
            train_type.pop("background_color", None)
        train_type.setdefault("timetable_background_color", "#ffffff")

    for diagram in entities.get("diagrams", []):
        en_name = id_to_en_name(diagram.get("diagram_id", "")) or None
        diagram["diagram_name"] = _to_localized_dict(
            diagram.get("diagram_name", ""), lang=lang, en_name=en_name, is_name=True
        )
        if "diagram_initial" in diagram and "diagram_short_name" not in diagram:
            diagram_short_raw = diagram.pop("diagram_initial")
        else:
            diagram.pop("diagram_initial", None)
            diagram_short_raw = diagram.get("diagram_short_name", "")
        diagram["diagram_short_name"] = _to_localized_dict(
            diagram_short_raw, lang=lang, en_name=en_name
        )
        for op in diagram.get("operations", {}).values():
            if isinstance(op, dict):
                if "main_color" in op and "background_color" not in op:
                    op["background_color"] = op.pop("main_color")
                else:
                    op.pop("main_color", None)
                op.setdefault("background_color", "#ffffff")
                op["start_location"] = _to_localized_dict(op.get("start_location", ""), lang=lang)
                op["start_track"] = _to_localized_dict(op.get("start_track"), lang=lang, allow_none=True)
                op["end_location"] = _to_localized_dict(op.get("end_location", ""), lang=lang)
                op["end_track"] = _to_localized_dict(op.get("end_track"), lang=lang, allow_none=True)
                op["note"] = _to_localized_dict(op.get("note", ""), lang=lang)
                for ev in op.get("temporary_stabling_events", []):
                    if isinstance(ev, dict):
                        ev["stabled_location"] = _to_localized_dict(ev.get("stabled_location", ""), lang=lang)
                        ev["note"] = _to_localized_dict(ev.get("note", ""), lang=lang)
                        if "formations_can_changed" in ev and "formations_can_be_changed" not in ev:
                            ev["formations_can_be_changed"] = ev.pop("formations_can_changed")
                        else:
                            ev.pop("formations_can_changed", None)
                for sh in op.get("shunting_operations", []):
                    if isinstance(sh, dict):
                        sh["note"] = _to_localized_dict(sh.get("note", ""), lang=lang)
        for og in diagram.get("operation_groups", []):
            if isinstance(og, dict):
                og["operation_group_name"] = _to_localized_dict(
                    og.get("operation_group_name", ""), lang=lang, is_name=True
                )
                if "main_color" in og and "background_color" not in og:
                    og["background_color"] = og.pop("main_color")
                else:
                    og.pop("main_color", None)
                og.setdefault("background_color", "#ffffff")

    metadata["project_schema_version"] = "2027.01.001"

    return data


class OptDiaProject:
    """
    optdia_project.ts の定義に基づくプロジェクトデータ管理クラス。
    ID を持つオブジェクトの配列を、高速検索用の辞書と順序保持用のリストに分割して保持します。
    """

    def __init__(self, data: dict = None):
        # 引数 data はプロジェクトファイル(JSON)をパースした辞書
        if data is None:
            data = {}

        # スキーマバージョンに応じた移行処理を順に実行
        is_new_project = not data
        file_version = data.get("metadata", {}).get("project_schema_version", "")
        if not is_new_project:
            if is_older_schema_version(file_version, "2026.09.002"):
                data = migrate_to_2026_09_002(data)
            if is_older_schema_version(data.get("metadata", {}).get("project_schema_version", ""), "2026.10.001"):
                data = migrate_to_2026_10_001(data)
            if is_older_schema_version(data.get("metadata", {}).get("project_schema_version", ""), "2026.11.001"):
                data = migrate_to_2026_11_001(data)
            if is_older_schema_version(data.get("metadata", {}).get("project_schema_version", ""), "2027.01.001"):
                data = migrate_to_2027_01_001(data)

        # メタデータの読み込みと最小限の初期値設定
        self.metadata = data.get("metadata", {})
        # 指定されたキーが存在しない場合にデフォルト値をセット
        self.metadata.setdefault("railroad_id", None)
        self.metadata.setdefault("language", DEFAULT_PROJECT_LANGUAGE)
        self.metadata.setdefault("railroad_name", {})
        self.metadata.setdefault("timetable_revision_date", None)
        self.metadata.setdefault("description", {})
        self.metadata.setdefault("license_text", {})
        self.metadata.setdefault("timezone", "Asia/Tokyo")
        self.metadata.setdefault("time_resolution_seconds", 60 if is_new_project else 1)
        self.metadata.setdefault("publishers", [])
        self.metadata.setdefault("project_schema_version", PROJECT_SCHEMA_VERSION)

        entities = data.get("entities", {})

        # TS定義で配列かつ内部に個別のIDを持つものを、高速検索用の辞書と順序リストに分割
        # 各エンティティごとに定義された ID キーを指定

        # 鉄道事業者 (agencies: optdia_agency[])
        self.agencies, self.agencies_order = self._split_collection(entities.get("agencies", []), "agency_id")

        # 路線 (lines: optdia_line[])
        self.lines, self.lines_order = self._split_collection(entities.get("lines", []), "line_id")

        # station_entry_id から station_id を検索するための連想配列を構築
        self.station_entry_to_station_id = {}
        for line in self.lines.values():
            for entry in line.get("station_entries", []):
                eid = entry.get("station_entry_id")
                sid = entry.get("station_id")
                if eid and sid:
                    self.station_entry_to_station_id[eid] = sid

        # 駅 (stations): 連想配列だが、内部の tracks (optdia_station_track[]) を分割
        self.stations = entities.get("stations", {})
        for station in self.stations.values():
            if "tracks" in station:
                station["tracks"], station["tracks_order"] = self._split_collection(station["tracks"], "track_id")

        # 運行系統 (routes: optdia_route[])
        self.routes, self.routes_order = self._split_collection(entities.get("routes", []), "route_id")
        for route in self.routes.values():
            # 定義に基づき、運行系統が直接保持する列車辞書(optdia_train_dict)を確保
            route.setdefault("inbound_trains", {})
            route.setdefault("outbound_trains", {})

            tbd = route.get("trains_by_diagram", {})
            for diagram_trains in tbd.values():
                # 各ダイヤ内の列車(optdia_diagram_train[])を辞書分割し、保存対象フラグを付与
                for key in ["inbound_trains", "outbound_trains"]:
                    if key in diagram_trains:
                        diagram_trains[key], diagram_trains[f"{key}_order"] = self._split_collection(
                            diagram_trains[key], "train_id"
                        )
                        for d_train in diagram_trains[key].values():
                            d_train["to_be_saved"] = True

        # 列車種別 (train_types: optdia_train_type[])
        self.train_types, self.train_types_order = self._split_collection(entities.get("train_types", []), "train_type_id")

        # 運転ダイヤ (diagrams: optdia_diagram[])
        self.diagrams, self.diagrams_order = self._split_collection(entities.get("diagrams", []), "diagram_id")
        for diag in self.diagrams.values():
            diag["operations"] = diag.get("operations", {})
            diag["operation_groups"], diag["operation_groups_order"] = self._split_collection(
                diag.get("operation_groups", []), "operation_group_id"
            )

        # 期間別の運行区分情報 (calendar_periods: optdia_calendar_period[])
        self.calendar_periods = entities.get("calendar_periods", [])

        # 例外の運行日情報 (date_exceptions: optdia_date_exceptions)
        self.date_exceptions = entities.get("date_exceptions", {})

        # 各マスタ列車 (optdia_train) に、その列車が運転されるダイヤのIDを配列として保持する一時キーを追加
        # このキーは保存時には除去される
        for route_id in self.routes_order:
            route = self.routes[route_id]
            for train_key in ["inbound_trains", "outbound_trains"]:
                for train_id, m_train in route.get(train_key, {}).items():
                    m_train["_diagram_ids"] = [] # 一時キーを初期化
                    m_train["_preceding_trains"] = [] # 連続する列車としてこの列車を指定している列車の逆引き情報

            # 各ダイヤを走査し、マスタ列車にダイヤIDを紐付ける
            # あわせて、ダイヤ別列車に連続する列車の逆引き情報を紐付ける
            for diagram_id in self.diagrams_order:
                tbd_for_diagram = route.get("trains_by_diagram", {}).get(diagram_id, {})
                for train_key in ["inbound_trains", "outbound_trains"]:
                    direction = "inbound" if train_key == "inbound_trains" else "outbound"
                    d_trains_for_diagram = tbd_for_diagram.get(train_key, {})
                    for d_train_id, d_train in d_trains_for_diagram.items():
                        m_train = route.get(train_key, {}).get(d_train_id)
                        if m_train is not None and diagram_id not in m_train["_diagram_ids"]:
                            m_train["_diagram_ids"].append(diagram_id)

                        # 連続する列車の逆引き情報を設定
                        for sub in d_train.get("subsequent_trains", []):
                            sub_rid = sub.get("route_id")
                            sub_dir = sub.get("direction")
                            sub_tid = sub.get("train_id")
                            if sub_rid and sub_dir and sub_tid:
                                sub_route = self.routes.get(sub_rid)
                                if sub_route:
                                    sub_key = "inbound_trains" if sub_dir == "inbound" else "outbound_trains"
                                    target_m_train = sub_route.get(sub_key, {}).get(sub_tid)
                                    if target_m_train is not None:
                                        target_preceding = target_m_train.setdefault("_preceding_trains", [])
                                        entry = {"route_id": route_id, "direction": direction, "train_id": d_train_id}
                                        if entry not in target_preceding:
                                            target_preceding.append(entry)

        # プロジェクトファイルを開くときに全ての列車データ(optdia_train)を検査
        # stopsの最後の駅について、発時刻がNoneであり、かつ、その駅のshow_arrival_timeがTrueでないならば、着時刻の値を発時刻に代入
        for route in self.routes.values():
            for train_key in ["inbound_trains", "outbound_trains"]:
                for train in route.get(train_key, {}).values():
                    stops = train.get("stops", [])
                    if stops:
                        last_stop = stops[-1]
                        if last_stop.get("departure_time") is None:
                            station_entry_id = last_stop.get("station_entry_id")
                            station_id = self.station_entry_to_station_id.get(station_entry_id)
                            station = self.stations.get(station_id, {})
                            if not station.get("show_arrival_time", False):
                                last_stop["departure_time"] = last_stop.get("arrival_time")

        # 運用 (optdia_operation) からその運用に属する列車 (optdia_diagram_train) を逆引きするデータ
        # 構造: {diagram_id: {operation_id: [{route_id, direction, train_id}, ...]}}
        # このデータは保存時には除去される (一時的な管理用データ)
        self.operation_train_lookup: dict = {}
        self._build_operation_train_lookup()

    def get_localized_text(self, value, lang: str = None, default: str = "") -> str:
        """
        多言語辞書(optdia_localized_name / optdia_localized_text)から指定言語の文字列を取得する。
        lang を省略した場合はプロジェクトメタデータの "language" を使用する。
        """
        if value is None:
            return default
        if isinstance(value, str):
            return value
        if isinstance(value, dict):
            target_lang = lang if lang is not None else self.metadata.get("language", DEFAULT_PROJECT_LANGUAGE)
            if target_lang in value and value[target_lang] is not None:
                return value[target_lang]
            if DEFAULT_PROJECT_LANGUAGE in value and value[DEFAULT_PROJECT_LANGUAGE] is not None:
                return value[DEFAULT_PROJECT_LANGUAGE]
            for v in value.values():
                if v is not None:
                    return v
        return default

    def set_localized_text(self, container: dict, key: str, text, lang: str = None, allow_none: bool = False):
        """
        コンテナの指定キーの多言語辞書に指定言語の文字列を設定する。
        lang を省略した場合はプロジェクトメタデータの "language" を使用する。
        """
        if text is None and allow_none:
            container[key] = None
            return
        target_lang = lang if lang is not None else self.metadata.get("language", DEFAULT_PROJECT_LANGUAGE)
        current = container.get(key)
        if not isinstance(current, dict):
            current = {}
        current[target_lang] = "" if text is None else str(text)
        container[key] = current

    @staticmethod
    def round_time_str(time_str: str, resolution_seconds: int) -> str:
        """hh:mm:ss 形式の時刻文字列を指定された分解能(秒)に合わせて四捨五入する"""
        if not time_str or not isinstance(time_str, str) or resolution_seconds <= 1:
            return time_str
        parts = time_str.split(":")
        if len(parts) != 3:
            return time_str
        try:
            h, m, s = int(parts[0]), int(parts[1]), int(parts[2])
        except ValueError:
            return time_str
        total_seconds = h * 3600 + m * 60 + s
        remainder = total_seconds % resolution_seconds
        if remainder * 2 >= resolution_seconds:
            rounded_seconds = total_seconds - remainder + resolution_seconds
        else:
            rounded_seconds = total_seconds - remainder
        nh = rounded_seconds // 3600
        nm = (rounded_seconds % 3600) // 60
        ns = rounded_seconds % 60
        return f"{nh:02d}:{nm:02d}:{ns:02d}"

    def round_all_times(self, resolution_seconds: int):
        """プロジェクトデータ内の全ての hh:mm:ss 形式の時刻を指定された分解能(秒)に合わせて四捨五入する"""
        if resolution_seconds <= 1:
            return

        # 列車 stops の arrival_time / departure_time
        for route in self.routes.values():
            for train_key in ("inbound_trains", "outbound_trains"):
                for train in route.get(train_key, {}).values():
                    for stop in train.get("stops", []):
                        if stop.get("arrival_time") is not None:
                            stop["arrival_time"] = self.round_time_str(stop["arrival_time"], resolution_seconds)
                        if stop.get("departure_time") is not None:
                            stop["departure_time"] = self.round_time_str(stop["departure_time"], resolution_seconds)

        # 運用 / 一時入庫 / 駅構内入換 の時刻
        for diagram in self.diagrams.values():
            for op in diagram.get("operations", {}).values():
                if op.get("start_time") is not None:
                    op["start_time"] = self.round_time_str(op["start_time"], resolution_seconds)
                if op.get("end_time") is not None:
                    op["end_time"] = self.round_time_str(op["end_time"], resolution_seconds)
                for ev in op.get("temporary_stabling_events", []):
                    if ev.get("start_time") is not None:
                        ev["start_time"] = self.round_time_str(ev["start_time"], resolution_seconds)
                    if ev.get("end_time") is not None:
                        ev["end_time"] = self.round_time_str(ev["end_time"], resolution_seconds)
                for sh in op.get("shunting_operations", []):
                    if sh.get("shunting_time") is not None:
                        sh["shunting_time"] = self.round_time_str(sh["shunting_time"], resolution_seconds)

    def _normalize_train_stops_for_save(self, stops):
        """保存用に、不要なデータの削除と、同一駅・同一区間の連続するデータの統合を行う"""
        if not stops:
            return []

        # 着時刻と発時刻が共に None のデータを削除
        stops = [
            s for s in stops
            if not (s.get("arrival_time") is None and s.get("departure_time") is None)
        ]

        merged_stops = []
        i = 0
        while i < len(stops):
            s1 = stops[i]
            # 最後の要素でなく、かつ「s1が着のみ」「s2が発のみ」かつ「同一駅・同一区間」なら統合
            if i + 1 < len(stops):
                s2 = stops[i+1]
                if (s1.get("station_entry_id") == s2.get("station_entry_id") and
                    s1.get("segment_id") == s2.get("segment_id") and
                    s1.get("arrival_time") and not s1.get("departure_time") and
                    not s2.get("arrival_time") and s2.get("departure_time")):

                    combined = s1.copy()
                    combined["departure_time"] = s2["departure_time"]
                    merged_stops.append(combined)
                    i += 2
                    continue

            merged_stops.append(s1)
            i += 1
        return merged_stops

    def _build_operation_train_lookup(self):
        """operation_train_lookup をゼロから再構築する（ファイル読み込み時などの初期構築用）"""
        self.operation_train_lookup = {}
        for diagram_id in self.diagrams_order:
            op_dict = {}
            for route_id in self.routes_order:
                route = self.routes[route_id]
                tbd = route.get("trains_by_diagram", {}).get(diagram_id, {})
                for train_key in ["inbound_trains", "outbound_trains"]:
                    direction = "inbound" if train_key == "inbound_trains" else "outbound"
                    for train_id, d_train in tbd.get(train_key, {}).items():
                        for op_entry in d_train.get("operations", []):
                            op_id = op_entry.get("operation_id") if isinstance(op_entry, dict) else op_entry
                            if op_id:
                                entry = {"route_id": route_id, "direction": direction, "train_id": train_id}
                                op_dict.setdefault(op_id, [])
                                if entry not in op_dict[op_id]:
                                    op_dict[op_id].append(entry)
            self.operation_train_lookup[diagram_id] = op_dict

    def update_operation_train_lookup(self, diagram_id: str, route_id: str, direction: str, train_id: str, old_ops: list, new_ops: list):
        """
        特定の列車について、担当運用リストの変更（old_ops → new_ops）に伴う operation_train_lookup の部分更新を行う。
        - diagram_id: 対象の運転ダイヤID
        - route_id: 対象の運行系統ID
        - direction: "inbound" or "outbound"
        - train_id: 対象の列車ID
        - old_ops: 変更前の担当運用リスト (optdia_train_operation[])
        - new_ops: 変更後の担当運用リスト (optdia_train_operation[])
        """
        op_dict = self.operation_train_lookup.setdefault(diagram_id, {})
        entry = {"route_id": route_id, "direction": direction, "train_id": train_id}

        old_op_ids = {(op.get("operation_id") if isinstance(op, dict) else op) for op in (old_ops or [])}
        new_op_ids = {(op.get("operation_id") if isinstance(op, dict) else op) for op in (new_ops or [])}
        old_op_ids.discard(None)
        new_op_ids.discard(None)

        # 削除された運用IDについてエントリを除去
        for op_id in old_op_ids - new_op_ids:
            trains = op_dict.get(op_id)
            if trains is not None:
                try:
                    trains.remove(entry)
                except ValueError:
                    pass
                if not trains:
                    del op_dict[op_id]

        # 追加された運用IDについてエントリを登録
        for op_id in new_op_ids - old_op_ids:
            op_dict.setdefault(op_id, [])
            if entry not in op_dict[op_id]:
                op_dict[op_id].append(entry)

    def _split_collection(self, items: list, id_key: str):
        """
        指定された ID キーを含むオブジェクトの配列を、ID をキーとした辞書と、ID の順序リストに分割する。
        """
        item_dict = {}
        item_order = []

        for item in items:
            # 引数で指定された id_key を使用して ID を取得
            item_id = item.get(id_key)
            if item_id:
                item_dict[item_id] = item
                item_order.append(item_id)

        return item_dict, item_order

    def add_subsequent_link(self, from_route_id: str, from_direction: str, from_train_id: str, to_sub: dict):
        """1つの連続列車参照 (from -> to) の逆引き情報を追加する"""
        if not to_sub:
            return
        sub_rid = to_sub.get("route_id")
        sub_dir = to_sub.get("direction")
        sub_tid = to_sub.get("train_id")
        if sub_rid and sub_dir and sub_tid:
            sub_route = self.routes.get(sub_rid)
            if sub_route:
                sub_key = "inbound_trains" if sub_dir == "inbound" else "outbound_trains"
                target_m_train = sub_route.get(sub_key, {}).get(sub_tid)
                if target_m_train is not None:
                    target_preceding = target_m_train.setdefault("_preceding_trains", [])
                    entry = {"route_id": from_route_id, "direction": from_direction, "train_id": from_train_id}
                    if entry not in target_preceding:
                        target_preceding.append(entry)

    def remove_subsequent_link(self, from_route_id: str, from_direction: str, from_train_id: str, to_sub: dict):
        """1つの連続列車参照 (from -> to) の逆引き情報を削除する（他ダイヤで同一参照が残っていない場合のみ）"""
        if not to_sub:
            return
        sub_rid = to_sub.get("route_id")
        sub_dir = to_sub.get("direction")
        sub_tid = to_sub.get("train_id")
        if not (sub_rid and sub_dir and sub_tid):
            return

        # 他のダイヤで from_train_id が同一の sub を参照しているか確認
        route = self.routes.get(from_route_id, {})
        train_key = "inbound_trains" if from_direction == "inbound" else "outbound_trains"
        still_exists = False
        for diag_id in self.diagrams_order:
            tbd = route.get("trains_by_diagram", {}).get(diag_id, {})
            d_tr = tbd.get(train_key, {}).get(from_train_id)
            if d_tr:
                for s in d_tr.get("subsequent_trains", []):
                    if (s.get("route_id") == sub_rid and
                        s.get("direction") == sub_dir and
                        s.get("train_id") == sub_tid):
                        still_exists = True
                        break
            if still_exists:
                break

        if not still_exists:
            sub_route = self.routes.get(sub_rid)
            if sub_route:
                sub_key = "inbound_trains" if sub_dir == "inbound" else "outbound_trains"
                target_m_train = sub_route.get(sub_key, {}).get(sub_tid)
                if target_m_train and "_preceding_trains" in target_m_train:
                    entry = {"route_id": from_route_id, "direction": from_direction, "train_id": from_train_id}
                    target_m_train["_preceding_trains"] = [
                        p for p in target_m_train["_preceding_trains"] if p != entry
                    ]

    def update_train_subsequent_links(self, from_route_id: str, from_direction: str, from_train_id: str, old_subs: list, new_subs: list):
        """特定の列車について、連続列車リストの変更（old_subs -> new_subs）に伴う逆引き情報のみを更新する"""
        old_set = {(s.get("route_id"), s.get("direction"), s.get("train_id")) for s in (old_subs or []) if s.get("train_id")}
        new_set = {(s.get("route_id"), s.get("direction"), s.get("train_id")) for s in (new_subs or []) if s.get("train_id")}

        # 削除された参照
        removed = old_set - new_set
        for r_id, d_dir, t_id in removed:
            self.remove_subsequent_link(from_route_id, from_direction, from_train_id, {
                "route_id": r_id, "direction": d_dir, "train_id": t_id
            })

        # 追加された参照
        added = new_set - old_set
        for r_id, d_dir, t_id in added:
            self.add_subsequent_link(from_route_id, from_direction, from_train_id, {
                "route_id": r_id, "direction": d_dir, "train_id": t_id
            })

    def remove_all_train_links(self, route_id: str, direction: str, train_id: str):
        """列車が全削除される際に、その列車自身が参照していた先と、その列車を参照していた元の両方の逆引き関係を更新する"""
        entry = {"route_id": route_id, "direction": direction, "train_id": train_id}

        # 1. この列車を参照していた先行列車（_preceding_trains）からのリンクをクリア
        #    （先行列車の d_train 側は削除されないが、この列車自体のマスタが消えるため）
        #    マスタ列車の _preceding_trains を参照
        train_key = "inbound_trains" if direction == "inbound" else "outbound_trains"
        m_train = self.routes.get(route_id, {}).get(train_key, {}).get(train_id)
        if m_train and "_preceding_trains" in m_train:
            m_train["_preceding_trains"] = []

        # 2. この列車が指していた後続列車の _preceding_trains から entry を削除
        route = self.routes.get(route_id, {})
        for diag_id in self.diagrams_order:
            tbd = route.get("trains_by_diagram", {}).get(diag_id, {})
            d_train = tbd.get(train_key, {}).get(train_id)
            if d_train:
                for sub in d_train.get("subsequent_trains", []):
                    sub_rid = sub.get("route_id")
                    sub_dir = sub.get("direction")
                    sub_tid = sub.get("train_id")
                    if sub_rid and sub_dir and sub_tid:
                        sub_route = self.routes.get(sub_rid)
                        if sub_route:
                            sub_key = "inbound_trains" if sub_dir == "inbound" else "outbound_trains"
                            target_m_train = sub_route.get(sub_key, {}).get(sub_tid)
                            if target_m_train and "_preceding_trains" in target_m_train:
                                target_m_train["_preceding_trains"] = [
                                    p for p in target_m_train["_preceding_trains"] if p != entry
                                ]

    def update_subsequent_reverse_lookup(self):
        """プロジェクト内のすべての列車の連続列車逆引き情報(_preceding_trains)を再構築する（ファイル読込時等の初期構築用）"""
        for route_id in self.routes_order:
            route = self.routes.get(route_id, {})
            for train_key in ["inbound_trains", "outbound_trains"]:
                for m_train in route.get(train_key, {}).values():
                    m_train["_preceding_trains"] = []

        for route_id in self.routes_order:
            route = self.routes.get(route_id, {})
            for diagram_id in self.diagrams_order:
                tbd = route.get("trains_by_diagram", {}).get(diagram_id, {})
                for train_key in ["inbound_trains", "outbound_trains"]:
                    direction = "inbound" if train_key == "inbound_trains" else "outbound"
                    for d_train_id, d_train in tbd.get(train_key, {}).items():
                        for sub in d_train.get("subsequent_trains", []):
                            self.add_subsequent_link(route_id, direction, d_train_id, sub)

    def _clean_train_for_export(self, train_data: dict):
        """保存用に列車データから一時的な管理用フラグやインデックスを削除する"""
        excluded_keys = {
            "to_be_saved", "_diagram_ids", "_stop_map", "_preceding_trains"
        }
        clean_train = {k: v for k, v in train_data.items() if k not in excluded_keys}
        if "stops" in clean_train:
            # 保存直前に、不要なデータの削除と、同一駅・路線の連続するデータの統合を行う
            stops = self._normalize_train_stops_for_save(clean_train["stops"])
            cleaned_stops = [
                {sk: sv for sk, sv in stop.items() if sk != "stop_idx"}
                for stop in stops
            ]
            if cleaned_stops:
                if cleaned_stops[0].get("arrival_time") is not None:
                    cleaned_stops[0]["arrival_time"] = None
                if cleaned_stops[-1].get("departure_time") is not None:
                    cleaned_stops[-1]["departure_time"] = None
            clean_train["stops"] = cleaned_stops
        return clean_train

    def to_dict(self):
        """
        保存時などに元の配列形式に戻すための変換メソッド (オプション)
        """
        # 駅データの復元 (tracks を配列に戻す)
        stations_export = {}
        for sid, s in self.stations.items():
            s_copy = s.copy()
            if "tracks" in s and "tracks_order" in s:
                s_copy["tracks"] = [s["tracks"][tid] for tid in s["tracks_order"]]
                del s_copy["tracks_order"]
            stations_export[sid] = s_copy

        # 運行系統データの復元 (inbound/outbound_trains を配列に戻す)
        routes_export = []
        for rid in self.routes_order:
            r = self.routes[rid]
            r_copy = r.copy()

            # 1. いずれかのダイヤで使用されている(保存対象の)列車IDを収集
            active_tids = set()
            if "trains_by_diagram" in r:
                for dt in r["trains_by_diagram"].values():
                    for key in ["inbound_trains", "outbound_trains"]:
                        if key in dt:
                            for tid, d_train in dt[key].items():
                                if d_train.get("to_be_saved"):
                                    active_tids.add(tid)

            # 2. 運行系統直下の列車辞書の復元（使用されている列車のみを抽出し、停車駅を正規化）
            for key in ["inbound_trains", "outbound_trains"]:
                if key in r:
                    r_copy[key] = {
                        tid: self._clean_train_for_export(t)
                        for tid, t in r[key].items()
                        if tid in active_tids
                    }

            # 3. ダイヤ別の列車情報の復元 (optdia_diagram_train を配列に戻す)
            if "trains_by_diagram" in r:
                new_tbd = {}
                for did, dt in r["trains_by_diagram"].items():
                    dt_copy = dt.copy()
                    for key in ["inbound_trains", "outbound_trains"]:
                        order_key = f"{key}_order"
                        if key in dt and order_key in dt:
                            dt_copy[key] = [
                                {k: v for k, v in dt[key][tid].items() if k != "to_be_saved"}
                                for tid in dt[order_key]
                                if dt[key][tid].get("to_be_saved") is True
                            ]
                            del dt_copy[order_key]
                    new_tbd[did] = dt_copy
                r_copy["trains_by_diagram"] = new_tbd
            routes_export.append(r_copy)

        diagrams_export = []
        for did in self.diagrams_order:
            diag = self.diagrams[did]
            diag_copy = diag.copy()
            if "operation_groups" in diag and "operation_groups_order" in diag:
                diag_copy["operation_groups"] = [
                    diag["operation_groups"][ogid]
                    for ogid in diag["operation_groups_order"]
                ]
                del diag_copy["operation_groups_order"]
            diagrams_export.append(diag_copy)

        return {
            "metadata": self.metadata,
            "entities": {
                "agencies": [self.agencies[aid] for aid in self.agencies_order],
                "lines": [self.lines[lid] for lid in self.lines_order],
                "stations": stations_export,
                "routes": routes_export,
                "train_types": [self.train_types[ttid] for ttid in self.train_types_order],
                "diagrams": diagrams_export,
                "calendar_periods": self.calendar_periods,
                "date_exceptions": self.date_exceptions
            }
        }

    def save_project(self, filepath: str):
        """
        プロジェクトデータを指定されたパスに JSON 形式で保存します。
        拡張子が .optd の場合は gzip 圧縮を行います。
        """
        # 保存前にプロジェクトデータ全体をディープコピーすることでデータの破損を防ぐ
        project_copy = copy.deepcopy(self)
        data = project_copy.to_dict()
        is_compressed = filepath.lower().endswith(".optd")
        open_func = gzip.open if is_compressed else open

        with open_func(filepath, "wt", encoding="utf-8") as f:
            if is_compressed:
                # 圧縮保存 (.optd) の場合は、ファイルサイズを最小化するためインデントと余分な空白を削除
                json.dump(data, f, ensure_ascii=False, separators=(',', ':'))
            else:
                # 非圧縮保存 (.optdia) の場合は、テキストエディタ等での可読性を考慮してインデント付きで保存
                json.dump(data, f, ensure_ascii=False, indent=4)

        # 保存成功時に自動バックアップファイルが存在していれば削除する
        dir_name = os.path.dirname(filepath)
        base_name = os.path.basename(filepath)
        autobackup_path = os.path.join(dir_name, f".autobackup__{base_name}")
        if os.path.exists(autobackup_path):
            try:
                os.remove(autobackup_path)
            except OSError:
                pass


def load_project(filepath: str) -> OptDiaProject:
    """
    指定されたパスから JSON ファイルを読み込み、OptDiaProject インスタンスを生成します。
    拡張子が .optd の場合は gzip 展開を行います。
    """
    if not os.path.exists(filepath):
        raise FileNotFoundError(f"Project file not found: {filepath}")

    is_compressed = filepath.lower().endswith(".optd")
    open_func = gzip.open if is_compressed else open

    with open_func(filepath, "rt", encoding="utf-8") as f:
        data = json.load(f)

    file_schema_version = data.get("metadata", {}).get("project_schema_version", "")
    if is_newer_schema_version(file_schema_version, PROJECT_SCHEMA_VERSION):
        QMessageBox.critical(
            None,
            "エラー",
            "このプロジェクトファイルは現在ご利用の本アプリケーションより新しいバージョンで作成されたものです。\nこのファイルを編集するには本アプリケーションを新しいバージョンに更新してください。"
        )
        raise SchemaVersionError("Incompatible project schema version")

    return OptDiaProject(data)


def save_project(project: OptDiaProject, filepath: str):
    """
    OptDiaProject インスタンスを JSON ファイルとして保存します。
    """
    project.save_project(filepath)