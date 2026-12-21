/* --------------------------------------------------------------------------------
 *
 *   鉄道ダイヤグラム編集ソフト OptDia  プロジェクトファイル(.optdia)内部構造
 *
 * --------------------------------------------------------------------------------
 */


// 仕様バージョン 2027.01.001

// OptDiaでは、鉄道ダイヤグラムデータを以下のオブジェクト「optdia_project」に適合するJSON文字列として、拡張子「.optdia」のファイルに保存する。
// 「optdia_project」オブジェクトに適合するJSON文字列をgzip圧縮して保存したファイルも利用可能であり、その場合の拡張子は「.optd」となる。


// optdiaファイルの基底となるオブジェクト
export interface optdia_project {
    metadata: optdia_project_metadata; // プロジェクトファイルのメタデータ(下記)
    entities: optdia_project_entities; // プロジェクトのコンテンツ本体(下記)
}


// プロジェクトの主たる言語として指定可能な言語コード(BCP 47準拠)
type optdia_language_codes = "ja" | "en" | "zh-Hant" | "zh-Hans" | "ko";
// 日本語、英語、中国語(繁体字)、中国語(簡体字)、韓国語

// キーに言語コード、値にその言語で記述された文字列を格納する連想配列型
type optdia_localized_text = Partial<Record<optdia_language_codes, string>>;


// optdia_localized_nameのキーに使用可能な言語コード
type optdia_localized_name_keys = optdia_language_codes | "ja-Hira";
// optdia_language_codes ∪ 日本語平仮名(ふりがな用)

// キーに言語コード(ふりがなも登録可能)、値にその言語で記述された名称を格納する連想配列型
type optdia_localized_name = Partial<Record<optdia_localized_name_keys, string>>;


// プロジェクトファイルのメタデータを格納するオブジェクト
interface optdia_project_metadata {
    railroad_id: string | null; // 路線系統ID(未入力の場合はnull)
    language: optdia_language_codes; // プロジェクトファイルで使用する主たる言語
    railroad_name: optdia_localized_name; // 路線系統名
    timetable_revision_date: string | null; // ダイヤ改正日(YYYY-MM-DD形式、未入力の場合はnull)
    description: optdia_localized_text; // 路線系統についての説明文
    license_text: optdia_localized_text; // プロジェクトファイルのライセンス文
    timezone: string; // プロジェクトファイルで使用される時刻のタイムゾーンのIANA time zone identifier (デフォルト値は Asia/Tokyo)
    time_resolution_seconds: 1 | 2 | 5 | 10 | 15 | 20 | 30 | 60; // 時刻の分解能(秒単位)
    publishers: optdia_publisher[]; // プロジェクトファイルの作成者情報を表示順に配列で
    project_schema_version: string; // プロジェクトファイルの仕様バージョン
}


// プロジェクトファイルの作成者情報を格納するオブジェクト
interface optdia_publisher {
    publisher_name: optdia_localized_name; // プロジェクトファイルの作成者名
    publisher_url: string | null; // プロジェクトファイルの作成者情報を閲覧できるURL
    publisher_description: optdia_localized_text; // 作成者についての説明文
}


// プロジェクトのコンテンツ本体を格納するオブジェクト
interface optdia_project_entities {
    agencies: optdia_agency[]; // 鉄道事業者の情報を表示順に配列で
    lines: optdia_line[]; // 各路線の情報(下記)を表示順に配列で
    stations: optdia_station_dict; // 各駅の情報(下記)を連想配列で
    routes: optdia_route[]; // 運行系統の情報(下記)を表示順に配列で
    train_types: optdia_train_type[]; // 各列車種別の情報(下記)を表示順に配列で
    diagrams: optdia_diagram[]; // 運転ダイヤの情報(下記)を表示順に配列で
    calendar_periods: optdia_calendar_period[]; // 期間別の運行区分情報を期間の開始日の順に配列で
    date_exceptions: optdia_date_exceptions; // 例外の運行日情報を連想配列で
}


// 鉄道事業者の情報を格納するオブジェクト
interface optdia_agency {
    agency_id: string; // 事業者ID
    agency_name: optdia_localized_name; // 事業者名
    agency_short_name: optdia_localized_text; // 事業者名の省略表記
    agency_url: string | null; // 事業者公式サイトのURL
}


// 路線情報を格納するオブジェクト
interface optdia_line {
    line_id: string; // 路線ID
    line_name: optdia_localized_name; // 路線名
    line_type: "rail" | "metro" | "high_speed_rail" | "tram" | "agt" | "monorail" | "funicular" | "bus"; // 路線の分類(普通鉄道、地下鉄、高速鉄道、路面電車・ライトレール、新交通システム、モノレール、ケーブルカー、バス・DMV)
    line_color: string; // 路線の色(デフォルト値は #333333)
    line_symbol: string | null; // 路線記号等(1〜2文字の英数字または1文字のマルチバイト文字)
    inbound_direction_is_forward_direction: boolean; // 編成の前位向きと列車の上り向きが一致するか否か
    clockwise_is_inbound: boolean | null; // 環状路線で上り列車が時計回り運転となるか否か(環状路線でない場合はnull)
    station_entries: optdia_line_station_entry[]; // 路線に駅を紐付ける情報(下記)を起点側の駅のものから順に配列で
    agency_ids: string[]; // 路線を管轄する鉄道事業者の事業者IDを表示順に配列で
}


// 駅IDと駅情報のペアを格納するオブジェクト
interface optdia_station_dict {
    [station_id: string]: optdia_station; // 各駅の情報(下記)
}


// 駅情報を格納するオブジェクト
interface optdia_station {
    station_name: optdia_localized_name; // 駅名
    station_short_name: optdia_localized_text | null; // 駅名の省略表記(漢字・仮名の場合は可能な限り1文字とすることを推奨、使用しない場合はnull)
    is_major_station: boolean; // 主要駅か否か
    is_signal_station: boolean; // 信号場か否か
    show_arrival_time: boolean; // 時刻表で着時刻を表示するか否か
    show_track_name: boolean; // 時刻表で発着番線を表示するか否か
    show_track_allocation_chart: boolean; // 運行ダイヤグラムで発着番線占有状況を表示するか否か
    latitude: number | null; // 駅の緯度(小数点以下は6桁まで)
    longitude: number | null; // 駅の経度(小数点以下は6桁まで)
    station_code: string | null; // 列車番号の自動生成に使用する駅コード
    tracks: optdia_station_track[]; // 発着番線情報(下記)を表示順に配列で
}


// 発着番線情報を格納するオブジェクト
interface optdia_station_track {
    track_id: string; // 発着番線ID(異なる駅との重複は制限されない)
    track_name: optdia_localized_name; // 発着番線名(アルファベット等も使用可能)
    track_short_name: optdia_localized_text; // 発着番線名の省略表記
    available_for_passengers: boolean; // 旅客の乗降が可能か否か
}


// 路線に駅情報を紐付けるためのオブジェクト
interface optdia_line_station_entry {
    station_entry_id: string; // 路線-駅対応ID(ランダムな英数字12文字)
    station_id: string; // 駅ID
    station_number: string | null; // 駅番号
    operating_kilometers: number | null; // 起点からのキロ程(小数点以下1桁、未入力の場合はnull)
    inbound_main_track: string | null; // 上り本線の発着番線ID
    outbound_main_track: string | null; // 下り本線の発着番線ID
    absolute_standard_running_time: number | null; // 起点駅からの基準運転時分(秒単位、未入力の場合はnull)
}


// 運行系統情報を格納するオブジェクト
interface optdia_route {
    route_id: string; // 運行系統ID
    route_name: optdia_localized_name; // 運行系統名
    line_segments: optdia_line_segment[]; // 路線の部分区間(下記)を下り列車の経由順に配列で
    inbound_trains: optdia_train_dict; // 上り列車情報(下記)を連想配列で
    outbound_trains: optdia_train_dict; // 下り列車情報(基本構造は上り列車と同じ)を連想配列で
    trains_by_diagram: optdia_route_diagram_dict; // ダイヤ別の上下列車情報(下記)
}


// 路線の部分区間情報を格納するオブジェクト
interface optdia_line_segment {
    segment_id: string; // 部分区間ID(ランダムな英数字12文字)
    line_id: string; // 路線ID
    start_station_entry: string; // 区間の始点となる駅の路線-駅対応ID
    end_station_entry: string; // 区間の終点となる駅の路線-駅対応ID(始点と終点の位置関係が路線情報での駅の順序と逆の場合は、路線が逆向きで経路に配置されていることを意味する)
}


// 列車IDと列車情報のペアを格納するオブジェクト
interface optdia_train_dict {
    [train_id: string]: optdia_train; // 各列車の情報(下記、キーはランダムな英数字16文字)
}


// 運転ダイヤIDとそのダイヤで運転される列車の情報のペアを格納するオブジェクト
interface optdia_route_diagram_dict {
    [diagram_id: string]: optdia_route_diagram_trains; // 各ダイヤの上下列車情報(下記)
}


// 運行系統・運転ダイヤ別の上下列車情報を格納するオブジェクト
interface optdia_route_diagram_trains {
    inbound_trains: optdia_diagram_train[]; // 上り列車の情報(下記)を表示順に配列で
    outbound_trains: optdia_diagram_train[]; // 下り列車の情報(個々のオブジェクトの構造は上り列車と同じ)を表示順に配列で
}


// 列車種別情報を格納するオブジェクト
interface optdia_train_type {
    train_type_id: string; // 列車種別ID(ランダムな英数字12文字)
    train_type_name: optdia_localized_name; // 列車種別名
    train_type_short_name: optdia_localized_text; // 列車種別の短縮名
    train_name: optdia_localized_name | null; // 列車愛称(ない場合はnull)
    is_in_service: boolean; // 営業列車の種別か否か
    primary_color: string; // 列車種別の主色(デフォルト値は #333333)
    secondary_color: string | null; // 列車種別の副色(主色と十分な明度差のある色を推奨、設定しない場合はnull)
    timetable_text_color: string; // 時刻表での時刻文字色(デフォルト値は #333333)
    timetable_background_color: string; // 時刻表での背景色(デフォルト値は #ffffff)
    line_weight: "thin" | "normal" | "bold"; // ダイヤグラムでの線の太さ(細、標準、太)
    line_style: "solid" | "dashed" | "dotted"; // ダイヤグラムでの線スタイル(実線、破線、点線)
    train_type_code: string | null; // 列車番号の自動生成に使用する列車種別コード
}


// 運転ダイヤ情報を格納するオブジェクト
interface optdia_diagram {
    diagram_id: string; // 運転ダイヤID
    diagram_name: optdia_localized_name; // 運転ダイヤ名
    diagram_short_name: optdia_localized_text; // 運転ダイヤ名の短縮表記(可能な限り1文字とすることを推奨)
    background_color: string; // 駅時刻表等での運転ダイヤの背景色(デフォルト値は #cccccc)
    operations: optdia_operation_dict; // 各車両運用の情報(下記)を連想配列で
    operation_groups: optdia_operation_group[]; // 各車両運用グループの情報(下記)を表示順に配列で
}


// 列車情報を格納するオブジェクト
interface optdia_train {
    train_number: string; // 列車番号(アルファベット等も使用可能)
    train_type_id: string | null; // 列車種別ID
    named_train_number: number | null; // 列車の号数
    note: optdia_localized_text; // 備考
    stops: optdia_train_stop[]; // 経由駅情報(下記)を経由順に配列で
}


// 運転ダイヤ別の列車情報を格納するオブジェクト
interface optdia_diagram_train {
    train_id: string; // 列車ID
    operations: optdia_train_operation[]; // 列車の担当運用情報(下記)を前位側(方反でない場合を基準とする)から順に配列で
    car_count: null | number; // 両数(nullの場合は担当運用の所定両数の合計値が指定されたものとみなす)
    destination: null | optdia_localized_name; // 行き先表示(nullの場合は終着駅の駅名が指定されたものとみなす)
    subsequent_trains: optdia_subsequent_train_identifier[]; // 連続する列車の識別情報(下記)
}


// 連続する列車の識別情報
interface optdia_subsequent_train_identifier {
    route_id: string; // 運行系統ID
    direction: "inbound" | "outbound"; // 方向(上りまたは下り)
    train_id: string; // 列車ID
}


// 列車の経由駅情報
interface optdia_train_stop {
    segment_id: string; // 部分区間ID
    station_entry_id: string; // 路線-駅対応ID
    track_id: string | null; // 発着番線ID
    arrival_time: string | null; // 到着時刻(hh:mm:ss形式)
    departure_time: string | null; // 発車時刻(hh:mm:ss形式)
    stop_type: 1 | 0 | -1; // 客扱い情報(1:停車、0:通過、-1運転停車)
}


// 車両運用IDと車両運用情報のペアを格納するオブジェクト
interface optdia_operation_dict {
    [operation_id: string]: optdia_operation; // 各車両運用の情報(下記、キーはランダムな英数字16文字)
}


// 車両運用情報を格納するオブジェクト
interface optdia_operation {
    operation_number: string; // 運用番号(アルファベットや漢字等も使用可能)
    car_count: number; // 運用の所定両数
    min_car_count: number; // 運用に充当可能な最低の編成両数
    max_car_count: number; // 運用に充当可能な最大の編成両数
    background_color: string; // 運用表での背景色(デフォルト値は #ffffff)
    start_location: optdia_localized_text; // 運用の出庫場所名
    start_track: optdia_localized_text | null; // 運用の出庫場所の発着番線等(発着番線等が規定されていない場合はnull)
    start_time: string | null; // 運用の出庫時間(hh:mm:ss形式、出庫しない場合や未設定の場合はnull)
    end_location: optdia_localized_text; // 運用の入庫場所名
    end_track: optdia_localized_text | null; // 運用の入庫場所の発着番線等(発着番線等が規定されていない場合はnull)
    end_time: string | null; // 運用の入庫時間(hh:mm:ss形式、入庫しない場合や未設定の場合はnull)
    note: optdia_localized_text; // 備考
    temporary_stabling_events: optdia_temporary_stabling_event[]; // 一時入庫の情報(下記)を時系列順に配列で
    shunting_operations: optdia_shunting_operation[]; // 駅構内入換の情報(下記)を時系列順に配列で
}


// 一時入庫の情報
interface optdia_temporary_stabling_event {
    stabled_location: optdia_localized_text; // 入庫場所名
    start_time: string; // 入庫時刻(hh:mm:ss形式)
    end_time: string; // 出庫時刻(hh:mm:ss形式)
    formations_can_be_changed: boolean; // 編成が変更される可能性があるか否か
    note: optdia_localized_text; // 備考
}


// 駅構内入換の情報
interface optdia_shunting_operation {
    station_id: string; // 駅ID
    shunting_time: string; // 入換時刻(hh:mm:ss形式)
    origin_track: string; // 移動元番線の発着番線ID
    destination_track: string; // 移動先番線の発着番線ID
    note: optdia_localized_text; // 備考
}


// 列車の担当運用を格納するオブジェクト
interface optdia_train_operation {
    operation_id: string; // 車両運用ID
    formation_is_reversed: boolean; // 方反(編成の向きが逆転している状態)か否か
}


// 車両運用グループの情報を格納するオブジェクト
interface optdia_operation_group {
    operation_group_id: string; // 運用グループID(ランダムな英数字12文字)
    operation_group_name: optdia_localized_name; // 運用グループ名
    background_color: string; // 運用グループの背景色(デフォルト値は #ffffff)
    operation_group_code: string | null; // 列車番号の自動生成に使用する運用グループコード
    operations: string[]; // グループに属する車両運用のIDを表示順に配列で
}


// 期間別の運行区分情報を格納するためのオブジェクト
interface optdia_calendar_period {
    start_date: string | null; // 期間の開始日(YYYY-MM-DD形式、未定義の場合はnull)
    end_date: string | null; // 期間の終了日(YYYY-MM-DD形式、無期限の場合はnull)
    sunday: string | null; // 日曜に施行される運転ダイヤのID(未定義の場合はnull)
    monday: string | null; // 月曜に施行される運転ダイヤのID(未定義の場合はnull)
    tuesday: string | null; // 火曜に施行される運転ダイヤのID(未定義の場合はnull)
    wednesday: string | null; // 水曜に施行される運転ダイヤのID(未定義の場合はnull)
    thursday: string | null; // 木曜に施行される運転ダイヤのID(未定義の場合はnull)
    friday: string | null; // 金曜に施行される運転ダイヤのID(未定義の場合はnull)
    saturday: string | null; // 土曜に施行される運転ダイヤのID(未定義の場合はnull)
}


// 例外の運行日情報(例外のダイヤが施行される日付とその日の運転ダイヤのIDのペア)を格納するオブジェクト
interface optdia_date_exceptions {
    [iso_date: string]: string; // 運転ダイヤID(キーはYYYY-MM-DD形式の日付)
}
