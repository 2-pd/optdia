from PySide6.QtCore import QSettings
from version import APP_NAME, ORGANIZATION_NAME

class AppSettings:
    """
    アプリケーションの設定を管理するクラス。
    """
    MAX_RECENT_FILES = 10 # 最大で10個の最近開いたファイルを保持
    MAX_TRAIN_NUMBER_PATTERNS = 10 # 最大で10セットの列車番号付番規則履歴を保持

    def __init__(self):
        # 組織名とアプリケーション名を使用してQSettingsを初期化
        self.settings = QSettings(ORGANIZATION_NAME, APP_NAME)

    def save_window_settings(self, window):
        """メインウィンドウのサイズ、位置、最大化状態などを保存する"""
        self.settings.setValue("main_window/geometry", window.saveGeometry())
        self.settings.setValue("main_window/windowState", window.saveState())

    def load_window_settings(self, window):
        """メインウィンドウの状態を復元する"""
        geometry = self.settings.value("main_window/geometry")
        if geometry:
            window.restoreGeometry(geometry)

        state = self.settings.value("main_window/windowState")
        if state:
            window.restoreState(state)

    def add_recent_file(self, filepath: str):
        """最近開いたファイルリストにファイルパスを追加する"""
        recent_files = self.load_recent_files()
        if filepath in recent_files:
            recent_files.remove(filepath) # 既存の場合は一度削除して先頭に移動
        recent_files.insert(0, filepath)
        # 最大数を超えたら古いものを削除
        while len(recent_files) > self.MAX_RECENT_FILES:
            recent_files.pop()
        self.settings.setValue("recent_files/list", recent_files)

    def load_recent_files(self) -> list[str]:
        """最近開いたファイルリストを読み込む"""
        files = self.settings.value("recent_files/list", [])
        # QSettings(INI形式)は要素が1つの場合にリストではなく文字列を返すことがあるため補正
        if isinstance(files, str):
            return [files]
        return files if files is not None else []

    def save_auto_fill_enabled(self, enabled: bool):
        """同じ種別の列車から時刻を補完する設定を保存する"""
        self.settings.setValue("edit/auto_fill", enabled)

    def load_auto_fill_enabled(self) -> bool:
        """同じ種別の列車から時刻を補完する設定を読み込む"""
        val = self.settings.value("edit/auto_fill", False)
        if isinstance(val, str):
            return val.lower() in ("true", "1")
        return bool(val)

    def save_adjust_later_enabled(self, enabled: bool):
        """発着時刻の変更時に後の駅の発着時刻も増減する設定を保存する"""
        self.settings.setValue("edit/adjust_later", enabled)

    def load_adjust_later_enabled(self) -> bool:
        """発着時刻の変更時に後の駅の発着時刻も増減する設定を読み込む"""
        val = self.settings.value("edit/adjust_later", False)
        if isinstance(val, str):
            return val.lower() in ("true", "1")
        return bool(val)

    MAX_RECENT_COLORS = 10 # 最大で10個の色選択履歴を保持

    def add_recent_color(self, color_hex: str):
        """色選択履歴に色コードを追加する"""
        recent_colors = self.load_recent_colors()
        if color_hex in recent_colors:
            recent_colors.remove(color_hex)
        recent_colors.insert(0, color_hex)
        while len(recent_colors) > self.MAX_RECENT_COLORS:
            recent_colors.pop()
        self.settings.setValue("color_history/list", recent_colors)

    def load_recent_colors(self) -> list[str]:
        """色選択履歴を読み込む"""
        colors = self.settings.value("color_history/list", [])
        if isinstance(colors, str):
            return [colors]
        return list(colors) if colors is not None else []

    def save_timeline_width_scale(self, scale_key: str):
        """運用ガントチャートの表示幅設定を保存する"""
        self.settings.setValue("timeline/width_scale", scale_key)

    def load_timeline_width_scale(self) -> str:
        """運用ガントチャートの表示幅設定を読み込む（デフォルト: 'standard'）"""
        return self.settings.value("timeline/width_scale", "standard")

    def save_diagram_width_scale(self, scale_key: str):
        """ダイヤグラムの表示幅設定を保存する"""
        self.settings.setValue("diagram/width_scale", scale_key)

    def load_diagram_width_scale(self) -> str:
        """ダイヤグラムの表示幅設定を読み込む（デフォルト: 'standard'）"""
        return self.settings.value("diagram/width_scale", "standard")

    def save_diagram_height_scale(self, scale_key: str):
        """ダイヤグラムの表示高さ設定を保存する"""
        self.settings.setValue("diagram/height_scale", scale_key)

    def load_diagram_height_scale(self) -> str:
        """ダイヤグラムの表示高さ設定を読み込む（デフォルト: 'auto'）"""
        return self.settings.value("diagram/height_scale", "auto")

    def save_diagram_show_track_allocation_chart(self, enabled: bool):
        """発着番線占有表を表示する設定を保存する"""
        self.settings.setValue("diagram/show_track_allocation_chart", enabled)

    def load_diagram_show_track_allocation_chart(self) -> bool:
        """発着番線占有表を表示する設定を読み込む（デフォルト: False）"""
        val = self.settings.value("diagram/show_track_allocation_chart", False)
        if isinstance(val, str):
            return val.lower() in ("true", "1")
        return bool(val)

    def save_autobackup_interval(self, interval: int | None):
        """自動バックアップ間隔（分、無効時はNone）を保存する"""
        if interval is None:
            self.settings.setValue("backup/autobackup_interval", "disabled")
        else:
            self.settings.setValue("backup/autobackup_interval", int(interval))

    def load_autobackup_interval(self) -> int | None:
        """自動バックアップ間隔（分、無効時はNone）を読み込む"""
        val = self.settings.value("backup/autobackup_interval", None)
        if val is None or str(val).lower() in ("disabled", "none", ""):
            return None
        try:
            return int(val)
        except (ValueError, TypeError):
            return None

    def add_train_number_pattern(self, inbound_pattern: str, outbound_pattern: str):
        """列車番号の付番規則（上り・下りセット）を履歴に追加する"""
        patterns = self.load_train_number_patterns()
        entry = [inbound_pattern, outbound_pattern]
        if entry in patterns:
            patterns.remove(entry)
        patterns.insert(0, entry)
        while len(patterns) > self.MAX_TRAIN_NUMBER_PATTERNS:
            patterns.pop()
        self.settings.setValue("train_number/patterns", patterns)

    def load_train_number_patterns(self) -> list[list[str]]:
        """列車番号の付番規則履歴を読み込む"""
        patterns = self.settings.value("train_number/patterns", [])
        if not patterns:
            return []
        result = []
        for item in patterns:
            if isinstance(item, (list, tuple)) and len(item) == 2:
                result.append([str(item[0]), str(item[1])])
        return result

    def save_diagram_grid_color(self, color_name: str):
        """ダイヤグラムの罫線と駅名の色設定を保存する"""
        self.settings.setValue("diagram/grid_color", color_name)

    def load_diagram_grid_color(self) -> str:
        """ダイヤグラムの罫線と駅名の色設定を読み込む（デフォルト: 'gray'）"""
        val = self.settings.value("diagram/grid_color", "gray")
        return str(val) if val else "gray"

    def save_diagram_show_1min_grid(self, enabled: bool):
        """ダイヤグラムの罫線を1分間隔で描画する設定を保存する"""
        self.settings.setValue("diagram/show_1min_grid", enabled)

    def load_diagram_show_1min_grid(self) -> bool:
        """ダイヤグラムの罫線を1分間隔で描画する設定を読み込む（デフォルト: False）"""
        val = self.settings.value("diagram/show_1min_grid", False)
        if isinstance(val, str):
            return val.lower() in ("true", "1")
        return bool(val)

    def save_diagram_accurate_minor_station_times(self, enabled: bool):
        """非主要駅の時刻も正確に描画する設定を保存する"""
        self.settings.setValue("diagram/accurate_minor_station_times", enabled)

    def load_diagram_accurate_minor_station_times(self) -> bool:
        """非主要駅の時刻も正確に描画する設定を読み込む（デフォルト: False）"""
        val = self.settings.value("diagram/accurate_minor_station_times", False)
        if isinstance(val, str):
            return val.lower() in ("true", "1")
        return bool(val)