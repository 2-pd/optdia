#!/usr/bin/env python3
# coding: utf-8

import sys
import os
import html
import subprocess
import webbrowser
from PySide6.QtCore import Qt, QFile, QTextStream, QSize, QTimer, QPoint, QModelIndex
from PySide6.QtGui import QIcon, QAction, QPixmap, QTransform
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QStyleFactory,
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QPushButton, QFileDialog, QMessageBox, QDialog, QLabel, QComboBox,
    QListWidget, QListWidgetItem, QStackedWidget, QLineEdit,
    QTabBar, QHeaderView, QMenu, QAbstractItemView, QFrame,
    QRadioButton, QCheckBox, QScrollArea, QButtonGroup
)
import assets_rc
from version import APP_NAME, __version__, MANUAL_URL
from core.project import OptDiaProject, load_project, SchemaVersionError
from core.history_manager import HistoryManager
from core.settings import AppSettings
from common.widgets import FadeToolButton, HoverPopupLabel, HoverPopupWindow
from dialogs.route import AddRouteDialog, SelectSegmentDialog, SplitSegmentDialog, RouteEditorDialog
from dialogs.diagram import AddDiagramDialog, DiagramEditorDialog
from dialogs.line_station import LineStationEditorDialog
from dialogs.train_type import AddTrainTypeDialog, TrainTypeEditorDialog
from dialogs.operation import VehicleOperationEditorDialog
from previews.operation_detail import OperationDetailPreviewDialog
from dialogs.agency import AgencyEditorDialog
from dialogs.project_meta import ProjectPropertiesDialog
from dialogs.preferences import PreferencesDialog
from dialogs.about import AboutDialog
from timetable.model import TimetableModel
from timetable.view import TimetableView, TimetableVerticalHeader
from timetable.delegate import TimetableDelegate
from timetable.dialogs import AutoGenerateTrainNumberDialog
from timeline.view import TimelineView, TimelineHeaderView
from timeline.dialogs import ExportTimelinePdfDialog
from diagram.view import DiagramView, DiagramHeaderView, DiagramStationView
from diagram.dialogs import ExportDiagramPdfDialog

# メインウィンドウ
class MainWindow(QMainWindow):
    def __init__(self, project: OptDiaProject, filepath: str = None):
        super().__init__()
        self.project = project
        self.filepath = filepath
        self.is_modified = False

        # 履歴管理クラスの初期化
        self.history_manager = HistoryManager(self)

        # 設定管理クラスの初期化
        self.app_settings = AppSettings()

        # 自動バックアップ管理用
        self.has_modified_since_last_autobackup = False
        self.autobackup_timer = QTimer(self)
        self.autobackup_timer.timeout.connect(self._on_autobackup_timer)
        self._update_autobackup_timer()

        # 初期タイトルと初期サイズ
        self._update_window_title()
        self.resize(1200, 700)
        self.app_settings.load_window_settings(self)

        # メニューバーの設定
        self._init_menu_bar()

        # セントラルウィジェットの設定
        central_widget = QWidget()
        self.setCentralWidget(central_widget)

        # メインとなる水平レイアウト
        main_layout = QHBoxLayout(central_widget)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # 左側のサイドバーウィジェット (幅240px固定)
        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(240)

        sidebar_layout = QVBoxLayout(sidebar)
        sidebar_layout.setContentsMargins(0, 0, 0, 0)
        sidebar_layout.setSpacing(0)

        # 1つ目のボタン: 路線・駅情報
        self.btn_lines = QPushButton("路線・駅情報")
        self.btn_lines.setIcon(QIcon(':/assets/line.png'))
        self.btn_lines.setIconSize(QSize(30, 30))
        self.btn_lines.clicked.connect(self._on_edit_lines_stations)
        self.btn_lines.setProperty("class", "sidebar_button")
        self.btn_lines.setCursor(Qt.PointingHandCursor)
        self.btn_lines.setToolTip("路線情報と駅情報の編集")
        sidebar_layout.addWidget(self.btn_lines)

        # 2つ目のボタン: 種別情報
        self.btn_types = QPushButton("種別情報")
        self.btn_types.setIcon(QIcon(':/assets/train_type.png'))
        self.btn_types.setIconSize(QSize(30, 30))
        self.btn_types.clicked.connect(self._on_edit_train_types)
        self.btn_types.setProperty("class", "sidebar_button")
        self.btn_types.setCursor(Qt.PointingHandCursor)
        self.btn_types.setToolTip("列車種別情報の編集")
        sidebar_layout.addWidget(self.btn_types)

        # 運行系統セクション
        route_section = QWidget()
        route_layout = QVBoxLayout(route_section)
        route_layout.setContentsMargins(5, 5, 5, 0)

        route_header_layout = QHBoxLayout()
        lbl_route = QLabel("運行系統")
        route_header_layout.addWidget(lbl_route)
        self.btn_edit_routes = QPushButton("編集")
        self.btn_edit_routes.setFixedWidth(60)
        self.btn_edit_routes.setIcon(QIcon(':/assets/edit.png'))
        self.btn_edit_routes.setIconSize(QSize(20, 20))
        self.btn_edit_routes.setProperty("class", "borderless_button")
        self.btn_edit_routes.setCursor(Qt.PointingHandCursor)
        self.btn_edit_routes.setToolTip("運行系統の編集")
        self.btn_edit_routes.clicked.connect(self._on_edit_routes)
        route_header_layout.addWidget(self.btn_edit_routes)
        route_layout.addLayout(route_header_layout)

        # 運行系統リスト
        self.route_list_widget = QListWidget()
        self.route_list_widget.setIconSize(QSize(24, 24))
        self.route_list_widget.setDragDropMode(QListWidget.InternalMove)
        self.route_list_widget.model().rowsMoved.connect(self._on_routes_reordered)
        self.route_list_widget.itemSelectionChanged.connect(lambda: self._on_timetable_settings_changed(reset_scroll_pos=False))
        self.route_list_widget.setContextMenuPolicy(Qt.CustomContextMenu)
        self.route_list_widget.customContextMenuRequested.connect(self._on_route_list_context_menu)
        route_layout.addWidget(self.route_list_widget)

        # サイドバーの残りスペースを2等分するため、stretch=1 を指定
        sidebar_layout.addWidget(route_section, 1)

        # ダイヤセクション
        diagram_section = QWidget()
        diagram_layout = QVBoxLayout(diagram_section)
        diagram_layout.setContentsMargins(5, 5, 5, 0)

        diagram_header_layout = QHBoxLayout()
        lbl_diagram = QLabel("ダイヤ")
        diagram_header_layout.addWidget(lbl_diagram)
        self.btn_edit_diagrams = QPushButton("編集")
        self.btn_edit_diagrams.setFixedWidth(60)
        self.btn_edit_diagrams.setIcon(QIcon(':/assets/edit.png'))
        self.btn_edit_diagrams.setIconSize(QSize(20, 20))
        self.btn_edit_diagrams.setProperty("class", "borderless_button")
        self.btn_edit_diagrams.setCursor(Qt.PointingHandCursor)
        self.btn_edit_diagrams.setToolTip("ダイヤの編集")
        self.btn_edit_diagrams.clicked.connect(self._on_edit_diagrams)
        diagram_header_layout.addWidget(self.btn_edit_diagrams)
        diagram_layout.addLayout(diagram_header_layout)

        # 運転ダイヤリスト
        self.diagram_list_widget = QListWidget()
        self.diagram_list_widget.setIconSize(QSize(24, 24))
        self.diagram_list_widget.setDragDropMode(QListWidget.InternalMove)
        self.diagram_list_widget.model().rowsMoved.connect(self._on_diagrams_reordered)
        self.diagram_list_widget.itemSelectionChanged.connect(self._on_diagram_selected_in_main_window)
        self.diagram_list_widget.setContextMenuPolicy(Qt.CustomContextMenu)
        self.diagram_list_widget.customContextMenuRequested.connect(self._on_diagram_list_context_menu)
        diagram_layout.addWidget(self.diagram_list_widget)

        # サイドバーの残りスペースを2等分するため、stretch=1 を指定
        sidebar_layout.addWidget(diagram_section, 1)

        # レイアウトにサイドバーを追加
        main_layout.addWidget(sidebar)

        # 右側のコンテンツ表示エリア (スタックドウィジェット)
        self.right_stack = QStackedWidget()

        # --- コンテンツありのページ ---
        self.timetable_page = QWidget()
        self.timetable_layout = QVBoxLayout(self.timetable_page)
        self.timetable_layout.setContentsMargins(0, 0, 0, 0)
        self.timetable_layout.setSpacing(0)

        # メインタブバー
        self.main_tab_bar = QTabBar()
        self.main_tab_bar.addTab(QIcon(":/assets/outbound.png"), "下り時刻表")
        self.main_tab_bar.addTab(QIcon(":/assets/inbound.png"), "上り時刻表")
        self.main_tab_bar.addTab(QIcon(":/assets/diagram.png"), "ダイヤグラム")
        self.main_tab_bar.addTab(QIcon(":/assets/timeline.png"), "車両運用表")
        self.main_tab_bar.setExpanding(False)
        self.main_tab_bar.setObjectName("main_tab_bar")
        self.main_tab_bar.currentChanged.connect(lambda: self._on_timetable_settings_changed(reset_scroll_pos=False))
        self.timetable_layout.addWidget(self.main_tab_bar)

        # 時刻表テーブル（下り・上りで別々のモデルインスタンスを保持）
        self.timetable_model_outbound = TimetableModel(self.project, self.history_manager)
        self.timetable_model_inbound = TimetableModel(self.project, self.history_manager)
        for m in (self.timetable_model_outbound, self.timetable_model_inbound):
            m.set_auto_fill_enabled(self.app_settings.load_auto_fill_enabled())
            m.set_adjust_later_enabled(self.app_settings.load_adjust_later_enabled())
            m.dataChanged.connect(lambda: self.set_modified(True))
            m.trainsReordered.connect(lambda: self.set_modified(True))
            m.modelReset.connect(self._update_train_search_state)
        self.timetable_model = self.timetable_model_outbound
        self._timetable_scroll_pos = {"outbound": (0, 0), "inbound": (0, 0)}
        self._prev_timetable_tab = 0
        self._timeline_scroll_pos = None
        self.timetable_view = TimetableView()
        self.timetable_view.setModel(self.timetable_model)
        self.timetable_view.selectionModel().currentChanged.connect(self._on_timetable_cell_current_changed)

        v_header = TimetableVerticalHeader(self.timetable_view)
        self.timetable_view.setVerticalHeader(v_header)

        # ボタン用デリゲートの適用
        self.timetable_delegate = TimetableDelegate(self.timetable_view)
        self.timetable_view.setItemDelegate(self.timetable_delegate)

        # 時刻表テーブル表示用のコンテナ（垂直レイアウト）
        self.timetable_table_container = QWidget()
        timetable_table_layout = QVBoxLayout(self.timetable_table_container)
        timetable_table_layout.setContentsMargins(0, 0, 0, 0)
        timetable_table_layout.setSpacing(0)

        # 検索バーウィジェット（高さ40px）
        self.timetable_search_bar = QWidget()
        self.timetable_search_bar.setFixedHeight(40)
        self.timetable_search_bar.setProperty("class", "header_bar")
        timetable_search_layout = QHBoxLayout(self.timetable_search_bar)
        timetable_search_layout.setContentsMargins(5, 0, 5, 0)
        timetable_search_layout.setSpacing(0)

        # 「編集機能」ラベルとホバーポップアップウィジェット
        self.lbl_timetable_edit_features = HoverPopupLabel('<img src=":/assets/magic_wand.png" style="width: 20; vertical-align: middle;"> <span style="font-size: 12px;">編集機能</span>')
        timetable_search_layout.addWidget(self.lbl_timetable_edit_features)
        self._init_timetable_edit_features_popup()

        timetable_search_layout.addSpacing(10)

        flip_h_transform = QTransform().scale(-1, 1)

        # 元に戻すボタン用のアイコンを読み込み、やり直しボタン用に左右反転したアイコンを生成
        undo_pixmap = QPixmap(":/assets/undo.png")
        undo_icon = QIcon(undo_pixmap) # 元に戻すボタン用のアイコン
        redo_pixmap = undo_pixmap.transformed(flip_h_transform)
        redo_icon = QIcon(redo_pixmap) # やり直しボタン用のアイコン

        self.btn_undo = FadeToolButton()
        self.btn_undo.setIcon(undo_icon)
        self.btn_undo.setFixedWidth(30)
        self.btn_undo.setFixedHeight(30)
        self.btn_undo.clicked.connect(self._on_undo)
        self.btn_undo.setToolTip("元に戻す")
        timetable_search_layout.addWidget(self.btn_undo)
        self.btn_undo.setEnabled(False)

        self.btn_redo = FadeToolButton()
        self.btn_redo.setIcon(redo_icon)
        self.btn_redo.setFixedWidth(30)
        self.btn_redo.setFixedHeight(30)
        self.btn_redo.clicked.connect(self._on_redo)
        self.btn_redo.setToolTip("やり直し")
        timetable_search_layout.addWidget(self.btn_redo)
        self.btn_redo.setEnabled(False)

        timetable_search_layout.addStretch(1)

        # 検索ボックス
        self.train_search_edit = QLineEdit()
        self.train_search_edit.addAction(QIcon(":/assets/search.png"), QLineEdit.ActionPosition.LeadingPosition)
        self.train_search_edit.setPlaceholderText("列車番号を検索")
        self.train_search_edit.setFixedWidth(160)
        self.train_search_edit.setFixedHeight(30)
        self.train_search_edit.setClearButtonEnabled(True)
        self.train_search_edit.textChanged.connect(self._on_train_search_text_changed)
        timetable_search_layout.addWidget(self.train_search_edit)

        # 検索にヒットした件数を表示するラベル
        self.train_search_label = QLabel()
        self.train_search_label.setFixedWidth(50)
        self.train_search_label.setProperty("class", "search_label")
        timetable_search_layout.addWidget(self.train_search_label)

        # 左移動ボタン用のアイコンを読み込み、右移動ボタン用に左右反転したアイコンを生成
        left_pixmap = QPixmap(":/assets/left.png")
        left_icon = QIcon(left_pixmap) # 左移動ボタン用のアイコン
        right_pixmap = left_pixmap.transformed(flip_h_transform)
        right_icon = QIcon(right_pixmap) # 右移動ボタン用のアイコン

        # 右移動ボタン
        self.btn_search_prev = FadeToolButton(disabled_opacity=0, active_tooltip="前の検索結果")
        self.btn_search_prev.setIcon(right_icon)
        self.btn_search_prev.setFixedWidth(25)
        self.btn_search_prev.setFixedHeight(30)
        self.btn_search_prev.setProperty("class", "borderless_button")
        self.btn_search_prev.clicked.connect(self._on_search_prev_clicked)
        timetable_search_layout.addWidget(self.btn_search_prev)

        # 左移動ボタン
        self.btn_search_next = FadeToolButton(disabled_opacity=0, active_tooltip="次の検索結果")
        self.btn_search_next.setIcon(left_icon)
        self.btn_search_next.setFixedWidth(25)
        self.btn_search_next.setFixedHeight(30)
        self.btn_search_next.setProperty("class", "borderless_button")
        self.btn_search_next.clicked.connect(self._on_search_next_clicked)
        timetable_search_layout.addWidget(self.btn_search_next)

        timetable_table_layout.addWidget(self.timetable_search_bar)
        timetable_table_layout.addWidget(self.timetable_view, stretch=1)

        # 時刻表テーブルと運用表示エリアを切り替えるスタックドウィジェット
        self.timetable_content_stack = QStackedWidget()
        self.timetable_content_stack.addWidget(self.timetable_table_container)

        # 運用表示エリア用の親ウィジェット
        self.operation_area_widget = QWidget()
        op_area_layout = QVBoxLayout(self.operation_area_widget)
        op_area_layout.setContentsMargins(0, 0, 0, 0)
        op_area_layout.setSpacing(0)

        # 運用表示エリアの上部コントロールバー (高さ40px)
        self.op_control_bar = QWidget()
        self.op_control_bar.setFixedHeight(40)
        self.op_control_bar.setProperty("class", "header_bar")
        op_control_layout = QHBoxLayout(self.op_control_bar)
        op_control_layout.setContentsMargins(5, 0, 5, 0)
        op_control_layout.setSpacing(0)

        self.op_group_combo = QComboBox()
        self.op_group_combo.setFixedWidth(280)
        self.op_group_combo.currentIndexChanged.connect(self._on_operation_group_changed)
        op_control_layout.addWidget(self.op_group_combo)

        self.btn_edit_operations = QPushButton("編集")
        self.btn_edit_operations.setFixedWidth(60)
        self.btn_edit_operations.setIcon(QIcon(':/assets/edit.png'))
        self.btn_edit_operations.setIconSize(QSize(20, 20))
        self.btn_edit_operations.setProperty("class", "borderless_button")
        self.btn_edit_operations.setCursor(Qt.PointingHandCursor)
        self.btn_edit_operations.setToolTip("運用グループの編集")
        self.btn_edit_operations.clicked.connect(self._on_edit_operations_clicked)
        op_control_layout.addWidget(self.btn_edit_operations)

        self.btn_op_undo = FadeToolButton()
        self.btn_op_undo.setIcon(undo_icon)
        self.btn_op_undo.setFixedWidth(30)
        self.btn_op_undo.setFixedHeight(30)
        self.btn_op_undo.clicked.connect(self._on_undo)
        self.btn_op_undo.setToolTip("元に戻す")
        self.btn_op_undo.setEnabled(False)
        op_control_layout.addWidget(self.btn_op_undo)

        self.btn_op_redo = FadeToolButton()
        self.btn_op_redo.setIcon(redo_icon)
        self.btn_op_redo.setFixedWidth(30)
        self.btn_op_redo.setFixedHeight(30)
        self.btn_op_redo.clicked.connect(self._on_redo)
        self.btn_op_redo.setToolTip("やり直し")
        self.btn_op_redo.setEnabled(False)
        op_control_layout.addWidget(self.btn_op_redo)

        op_control_layout.addStretch(1)

        # 「表示設定」ラベルとホバーポップアップウィジェット
        self.lbl_op_display_settings = HoverPopupLabel('<img src=":/assets/customize.png" style="width: 20; vertical-align: middle;"> <span style="font-size: 12px;">表示設定</span>')
        op_control_layout.addWidget(self.lbl_op_display_settings)
        self._init_op_display_settings_popup()

        op_control_layout.addSpacing(10)

        # 運用表示エリア用の検索ボックス
        self.op_search_edit = QLineEdit()
        self.op_search_edit.addAction(QIcon(":/assets/search.png"), QLineEdit.ActionPosition.LeadingPosition)
        self.op_search_edit.setPlaceholderText("運番・列番を検索")
        self.op_search_edit.setFixedWidth(160)
        self.op_search_edit.setFixedHeight(30)
        self.op_search_edit.setClearButtonEnabled(True)
        self.op_search_edit.textChanged.connect(self._on_op_search_text_changed)
        op_control_layout.addWidget(self.op_search_edit)

        # 検索にヒットした件数を表示するラベル
        self.op_search_label = QLabel()
        self.op_search_label.setFixedWidth(50)
        self.op_search_label.setProperty("class", "search_label")
        op_control_layout.addWidget(self.op_search_label)

        # 右移動ボタン (左右反転アイコン)
        self.btn_op_search_prev = FadeToolButton(disabled_opacity=0, active_tooltip="前の検索結果")
        self.btn_op_search_prev.setIcon(right_icon)
        self.btn_op_search_prev.setFixedWidth(25)
        self.btn_op_search_prev.setFixedHeight(30)
        self.btn_op_search_prev.setProperty("class", "borderless_button")
        self.btn_op_search_prev.clicked.connect(self._on_op_search_prev_clicked)
        self.btn_op_search_prev.setEnabled(False)
        op_control_layout.addWidget(self.btn_op_search_prev)

        # 左移動ボタン
        self.btn_op_search_next = FadeToolButton(disabled_opacity=0, active_tooltip="次の検索結果")
        self.btn_op_search_next.setIcon(left_icon)
        self.btn_op_search_next.setFixedWidth(25)
        self.btn_op_search_next.setFixedHeight(30)
        self.btn_op_search_next.setProperty("class", "borderless_button")
        self.btn_op_search_next.clicked.connect(self._on_op_search_next_clicked)
        self.btn_op_search_next.setEnabled(False)
        op_control_layout.addWidget(self.btn_op_search_next)

        self.current_op_highlight = None
        self.current_op_highlight_query = ""
        self.op_list_labels = {}

        op_area_layout.addWidget(self.op_control_bar)

        # 運用表示エリアの見出しバー (高さ40px)
        op_header_bar = QWidget()
        op_header_bar.setFixedHeight(40)
        op_header_bar.setProperty("class", "header_bar")
        op_header_layout = QHBoxLayout(op_header_bar)
        op_header_layout.setContentsMargins(0, 0, 0, 0)
        op_header_layout.setSpacing(0)

        lbl_op_num = QLabel("運用番号")
        lbl_op_num.setFixedWidth(100)
        lbl_op_num.setAlignment(Qt.AlignCenter)
        lbl_op_num.setStyleSheet("font-size: 14px; font-weight: bold;")

        lbl_op_se = QLabel("出入庫")
        lbl_op_se.setFixedWidth(140)
        lbl_op_se.setAlignment(Qt.AlignCenter)
        lbl_op_se.setStyleSheet("font-size: 14px; font-weight: bold; border-right: 1px solid #dddddd;")

        initial_timeline_scale = self._get_timeline_scale_x()
        self.timeline_header_view = TimelineHeaderView()
        self.timeline_header_view.scene.set_scale_x(initial_timeline_scale)

        op_header_layout.addWidget(lbl_op_num)
        op_header_layout.addWidget(lbl_op_se)
        op_header_layout.addWidget(self.timeline_header_view, stretch=1)

        op_area_layout.addWidget(op_header_bar)

        # 運用表示エリアの本体 (左側 リストウィジェット + 右側 運用ガントチャート)
        op_body_widget = QWidget()
        op_body_layout = QHBoxLayout(op_body_widget)
        op_body_layout.setContentsMargins(0, 0, 0, 0)
        op_body_layout.setSpacing(0)

        # 運用リスト (幅240px、項目高さ70px)
        self.op_list_widget = QListWidget()
        self.op_list_widget.setFixedWidth(240)
        self.op_list_widget.setFrameShape(QFrame.NoFrame)
        self.op_list_widget.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.op_list_widget.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.op_list_widget.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.op_list_widget.setObjectName("operation_list")
        op_body_layout.addWidget(self.op_list_widget)

        # 運用ガントチャート
        self.timeline_view = TimelineView()
        self.timeline_view.scene.set_scale_x(initial_timeline_scale)
        self.timeline_view.scene.set_history_manager(self.history_manager)
        op_body_layout.addWidget(self.timeline_view, stretch=1)

        op_area_layout.addWidget(op_body_widget, stretch=1)

        # スクロール同期設定
        self.op_list_widget.verticalScrollBar().valueChanged.connect(
            self.timeline_view.verticalScrollBar().setValue
        )
        self.timeline_view.verticalScrollBar().valueChanged.connect(
            self.op_list_widget.verticalScrollBar().setValue
        )
        self.timeline_view.horizontalScrollBar().valueChanged.connect(
            self.timeline_header_view.horizontalScrollBar().setValue
        )
        self.timeline_header_view.horizontalScrollBar().valueChanged.connect(
            self.timeline_view.horizontalScrollBar().setValue
        )
        self.timeline_view.horizontalScrollBar().rangeChanged.connect(
            lambda min_val, max_val: self._sync_op_list_viewport_margin()
        )
        self.timeline_view.verticalScrollBar().rangeChanged.connect(
            lambda min_val, max_val: self._sync_op_list_viewport_margin()
        )


        # ダイヤグラム表示エリア用の親ウィジェット
        self.diagram_area_widget = QWidget()
        diagram_area_layout = QVBoxLayout(self.diagram_area_widget)
        diagram_area_layout.setContentsMargins(0, 0, 0, 0)
        diagram_area_layout.setSpacing(0)

        # ダイヤグラム表示エリアのヘッダーウィジェット (高さ40px)
        self.diagram_header_widget = QWidget()
        self.diagram_header_widget.setFixedHeight(40)
        self.diagram_header_widget.setProperty("class", "header_bar")
        diagram_header_layout = QHBoxLayout(self.diagram_header_widget)
        diagram_header_layout.setContentsMargins(5, 0, 5, 0)
        diagram_header_layout.setSpacing(0)

        self.diagram_line_combo = QComboBox()
        self.diagram_line_combo.setFixedWidth(280)
        self.diagram_line_combo.currentIndexChanged.connect(self._on_diagram_line_combo_changed)
        diagram_header_layout.addWidget(self.diagram_line_combo)

        diagram_header_layout.addSpacing(10)

        # 「フィルタ」ラベルとホバーポップアップウィジェット
        self.lbl_diagram_filter = HoverPopupLabel('<img src=":/assets/filter.png" style="width: 20; vertical-align: middle;"> <span style="font-size: 12px;">フィルタ</span>')
        diagram_header_layout.addWidget(self.lbl_diagram_filter)
        self._init_diagram_filter_popup()

        self.btn_diag_undo = FadeToolButton()
        self.btn_diag_undo.setIcon(undo_icon)
        self.btn_diag_undo.setFixedWidth(30)
        self.btn_diag_undo.setFixedHeight(30)
        self.btn_diag_undo.clicked.connect(self._on_undo)
        self.btn_diag_undo.setToolTip("元に戻す")
        self.btn_diag_undo.setEnabled(False)
        diagram_header_layout.addWidget(self.btn_diag_undo)

        self.btn_diag_redo = FadeToolButton()
        self.btn_diag_redo.setIcon(redo_icon)
        self.btn_diag_redo.setFixedWidth(30)
        self.btn_diag_redo.setFixedHeight(30)
        self.btn_diag_redo.clicked.connect(self._on_redo)
        self.btn_diag_redo.setToolTip("やり直し")
        self.btn_diag_redo.setEnabled(False)
        diagram_header_layout.addWidget(self.btn_diag_redo)

        diagram_header_layout.addStretch(1)

        # 「表示設定」ラベルとホバーポップアップウィジェット
        self.lbl_diagram_display_settings = HoverPopupLabel('<img src=":/assets/customize.png" style="width: 20; vertical-align: middle;"> <span style="font-size: 12px;">表示設定</span>')
        diagram_header_layout.addWidget(self.lbl_diagram_display_settings)
        self._init_diagram_display_settings_popup()

        diagram_header_layout.addSpacing(10)

        # 運行ダイヤグラム用の検索ボックス
        self.diag_search_edit = QLineEdit()
        self.diag_search_edit.addAction(QIcon(":/assets/search.png"), QLineEdit.ActionPosition.LeadingPosition)
        self.diag_search_edit.setPlaceholderText("列車番号を検索")
        self.diag_search_edit.setFixedWidth(160)
        self.diag_search_edit.setFixedHeight(30)
        self.diag_search_edit.setClearButtonEnabled(True)
        self.diag_search_edit.textChanged.connect(self._on_diag_search_text_changed)
        diagram_header_layout.addWidget(self.diag_search_edit)

        # 検索にヒットした件数を表示するラベル
        self.diag_search_label = QLabel()
        self.diag_search_label.setFixedWidth(50)
        self.diag_search_label.setProperty("class", "search_label")
        diagram_header_layout.addWidget(self.diag_search_label)

        # 右移動ボタン (左右反転アイコン)
        self.btn_diag_search_prev = FadeToolButton(disabled_opacity=0, active_tooltip="前の検索結果")
        self.btn_diag_search_prev.setIcon(right_icon)
        self.btn_diag_search_prev.setFixedWidth(25)
        self.btn_diag_search_prev.setFixedHeight(30)
        self.btn_diag_search_prev.setProperty("class", "borderless_button")
        self.btn_diag_search_prev.clicked.connect(self._on_diag_search_prev_clicked)
        diagram_header_layout.addWidget(self.btn_diag_search_prev)

        # 左移動ボタン
        self.btn_diag_search_next = FadeToolButton(disabled_opacity=0, active_tooltip="次の検索結果")
        self.btn_diag_search_next.setIcon(left_icon)
        self.btn_diag_search_next.setFixedWidth(25)
        self.btn_diag_search_next.setFixedHeight(30)
        self.btn_diag_search_next.setProperty("class", "borderless_button")
        self.btn_diag_search_next.clicked.connect(self._on_diag_search_next_clicked)
        diagram_header_layout.addWidget(self.btn_diag_search_next)

        diagram_area_layout.addWidget(self.diagram_header_widget)

        # ダイヤグラム表示用のグラフィックスビュー群（グリッドレイアウトで上下左右に配置）
        diagram_grid_widget = QWidget()
        diagram_grid_layout = QGridLayout(diagram_grid_widget)
        diagram_grid_layout.setContentsMargins(0, 0, 0, 0)
        diagram_grid_layout.setSpacing(0)

        self.diagram_header_view = DiagramHeaderView()
        self.diagram_station_view = DiagramStationView()
        self.diagram_view = DiagramView()

        diagram_grid_layout.addWidget(self.diagram_header_view, 0, 1)
        diagram_grid_layout.addWidget(self.diagram_station_view, 1, 0)
        diagram_grid_layout.addWidget(self.diagram_view, 1, 1)

        diagram_grid_layout.setRowStretch(0, 0)
        diagram_grid_layout.setRowStretch(1, 1)
        diagram_grid_layout.setColumnStretch(0, 0)
        diagram_grid_layout.setColumnStretch(1, 1)

        # スクロール同期設定
        # 左右スクロール同期 (DiagramView <-> DiagramHeaderView)
        self.diagram_view.horizontalScrollBar().valueChanged.connect(
            self.diagram_header_view.horizontalScrollBar().setValue
        )
        self.diagram_header_view.horizontalScrollBar().valueChanged.connect(
            self.diagram_view.horizontalScrollBar().setValue
        )
        # 上下スクロール同期 (DiagramView <-> DiagramStationView)
        self.diagram_view.verticalScrollBar().valueChanged.connect(
            self.diagram_station_view.verticalScrollBar().setValue
        )
        self.diagram_station_view.verticalScrollBar().valueChanged.connect(
            self.diagram_view.verticalScrollBar().setValue
        )

        diagram_area_layout.addWidget(diagram_grid_widget, stretch=1)

        self.timetable_content_stack.addWidget(self.diagram_area_widget)
        self.timetable_content_stack.addWidget(self.operation_area_widget)

        self.timetable_layout.addWidget(self.timetable_content_stack)

        self.right_stack.addWidget(self.timetable_page)

        # --- コンテンツなしのプレースホルダーページ ---
        self.placeholder_page = QWidget()
        placeholder_layout = QVBoxLayout(self.placeholder_page)
        placeholder_label = QLabel("時刻表を編集するには、路線情報・運行系統・ダイヤの設定を完了してください")
        placeholder_label.setAlignment(Qt.AlignCenter)
        placeholder_label.setProperty("class", "placeholder_label")
        placeholder_layout.addWidget(placeholder_label)

        self.right_stack.addWidget(self.placeholder_page)

        main_layout.addWidget(self.right_stack, stretch=1)

        # 初期リストの構築
        self._populate_route_list()
        self._populate_diagram_list()

        # 初期選択の設定
        if self.route_list_widget.count() > 0:
            self.route_list_widget.setCurrentRow(0)
        if self.diagram_list_widget.count() > 0:
            self.diagram_list_widget.setCurrentRow(0)

        self._on_timetable_settings_changed()

    def _populate_route_list(self):
        """プロジェクトに登録されている運行系統をサイドバーのリストに表示する"""
        self.route_list_widget.clear()
        for rid in self.project.routes_order:
            route = self.project.routes[rid]
            item = QListWidgetItem(self.project.get_localized_text(route.get("route_name"), default=rid))
            item.setIcon(QIcon(':/assets/route.png'))
            item.setData(Qt.UserRole, rid)
            self.route_list_widget.addItem(item)

    def _populate_diagram_list(self):
        """プロジェクトに登録されている運転ダイヤをサイドバーのリストに表示する"""
        self.diagram_list_widget.clear()
        for did in self.project.diagrams_order:
            diag = self.project.diagrams[did]
            item = QListWidgetItem(self.project.get_localized_text(diag.get("diagram_name"), default=did))
            item.setIcon(QIcon(':/assets/dia.png'))
            item.setData(Qt.UserRole, did)
            self.diagram_list_widget.addItem(item)

    def _get_autobackup_path(self, filepath: str = None) -> str | None:
        """指定されたファイルパス（省略時はself.filepath）に対する自動バックアップファイルパスを返す"""
        path = filepath or self.filepath
        if not path:
            return None
        dir_name = os.path.dirname(path)
        base_name = os.path.basename(path)
        return os.path.join(dir_name, f".autobackup__{base_name}")

    def _delete_autobackup_file(self, filepath: str = None):
        """自動バックアップファイルが存在していれば削除する"""
        autobackup_path = self._get_autobackup_path(filepath)
        if autobackup_path and os.path.exists(autobackup_path):
            try:
                os.remove(autobackup_path)
            except OSError:
                pass

    def _update_autobackup_timer(self):
        """設定値に基づいて自動バックアップタイマーを更新・再起動する"""
        interval = self.app_settings.load_autobackup_interval()
        if interval is not None and interval > 0:
            self.autobackup_timer.start(interval * 60 * 1000)
        else:
            self.autobackup_timer.stop()

    def _on_autobackup_timer(self):
        """タイマー実行時: 更新がありファイル名が設定されていれば自動バックアップファイルを保存する"""
        interval = self.app_settings.load_autobackup_interval()
        if interval is None:
            return
        if self.filepath and self.has_modified_since_last_autobackup:
            autobackup_path = self._get_autobackup_path()
            if autobackup_path:
                try:
                    self.project.save_project(autobackup_path)
                    self.has_modified_since_last_autobackup = False
                except Exception:
                    pass

    def closeEvent(self, event):
        """閉じるイベントを捕捉し、未保存の変更がある場合に確認する"""
        if not self.is_modified:
            self._delete_autobackup_file()
            self.app_settings.save_window_settings(self)
            event.accept()
            return

        reply = QMessageBox.question(
            self,
            "プロジェクトを保存しますか？",
            f"{APP_NAME}を閉じる前に現在のプロジェクトへの変更を保存しますか？",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Save
        )

        if reply == QMessageBox.StandardButton.Save:
            self._on_save_project()
            if not self.is_modified:  # 保存が完了（フラグがクリア）したなら閉じる
                self._delete_autobackup_file()
                self.app_settings.save_window_settings(self)
                event.accept()
            else:  # 保存ダイアログでキャンセルされた場合は閉じない
                event.ignore()
        elif reply == QMessageBox.StandardButton.Discard:
            self._delete_autobackup_file()
            self.app_settings.save_window_settings(self)
            event.accept()
        else:
            event.ignore()

    def set_modified(self, modified: bool):
        """変更フラグを更新し、タイトルバーに反映させる"""
        self.has_modified_since_last_autobackup = True
        if self.is_modified != modified:
            self.is_modified = modified
            self._update_window_title()

    def _update_window_title(self):
        """ファイル名を含めてウィンドウタイトルを更新する"""
        base_app_title = f"{APP_NAME} v{__version__}"

        # railroad_name が設定されていればそれを優先
        railroad_name = self.project.get_localized_text(self.project.metadata.get("railroad_name"))
        if railroad_name:
            project_display_name = railroad_name
        else:
            project_display_name = os.path.basename(self.filepath) if self.filepath else "路線系統名未設定"

        status_mark = "*" if self.is_modified else ""
        self.setWindowTitle(f"{project_display_name}{status_mark} - {base_app_title}")

    def _init_menu_bar(self):
        """メニューバーを初期化し、基本項目を追加する"""
        menu_bar = self.menuBar()

        # ファイル(F)
        file_menu = menu_bar.addMenu("ファイル(&F)")
        new_project_action = file_menu.addAction("新規プロジェクト(&N)")
        new_project_action.setShortcut("Ctrl+N")
        new_project_action.triggered.connect(self._on_new_project)
        open_project_action = file_menu.addAction("プロジェクトを開く(&O)")
        open_project_action.setShortcut("Ctrl+O")
        open_project_action.triggered.connect(self._on_open_project)
        self.recent_files_menu = file_menu.addMenu("最近開いたプロジェクト(&R)")
        self._update_recent_files_menu() # メニューを初期化
        file_menu.addSeparator()
        save_action = file_menu.addAction("上書き保存(&S)")
        save_action.setShortcut("Ctrl+S")
        save_action.triggered.connect(self._on_save_project)
        save_as_action = file_menu.addAction("名前を付けて保存(&A)")
        save_as_action.setShortcut("Ctrl+Shift+S")
        save_as_action.triggered.connect(self._on_save_as_project)
        file_menu.addSeparator()
        import_csv_action = file_menu.addAction("時刻表をCSVからインポート")
        import_csv_action.triggered.connect(self._on_import_csv)
        export_menu = file_menu.addMenu("エクスポート")
        export_diagram_pdf_action = export_menu.addAction("運行ダイヤグラムをPDFにエクスポート")
        export_diagram_pdf_action.triggered.connect(self._on_export_diagram_pdf)
        export_timeline_pdf_action = export_menu.addAction("車両運用表をPDFにエクスポート")
        export_timeline_pdf_action.triggered.connect(self._on_export_timeline_pdf)
        export_csv_action = export_menu.addAction("時刻表をCSVにエクスポート")
        export_csv_action.triggered.connect(self._on_export_csv)
        file_menu.addSeparator()
        properties_action = file_menu.addAction("プロジェクトのプロパティ")
        properties_action.triggered.connect(self._on_project_properties)
        agency_action = file_menu.addAction("鉄道事業者情報の編集")
        agency_action.triggered.connect(self._on_edit_agencies)
        file_menu.addSeparator()
        exit_action = file_menu.addAction("終了(&Q)")
        exit_action.setShortcut("Ctrl+Q")
        exit_action.triggered.connect(self.close)

        # 編集(E)
        edit_menu = menu_bar.addMenu("編集(&E)")

        # 「元に戻す」
        self.undo_action = edit_menu.addAction("元に戻す(&U)")
        self.undo_action.setShortcut("Ctrl+Z")
        self.undo_action.triggered.connect(self._on_undo)
        self.undo_action.setEnabled(False)

        # 「やり直し」
        self.redo_action = edit_menu.addAction("やり直し(&R)")
        self.redo_action.setShortcut("Ctrl+Y")
        self.redo_action.triggered.connect(self._on_redo)
        self.redo_action.setEnabled(False)

        self.history_manager.historyChanged.connect(self._update_undo_redo_actions)

        # 設定(S)
        settings_menu = menu_bar.addMenu("設定(&S)")
        preferences_action = settings_menu.addAction("環境設定")
        preferences_action.triggered.connect(self._on_preferences)

        # ヘルプ(H)
        help_menu = menu_bar.addMenu("ヘルプ(&H)")
        open_manual_action = help_menu.addAction("オンラインマニュアル(&H)")
        open_manual_action.triggered.connect(lambda: webbrowser.open(MANUAL_URL))
        help_menu.addSeparator()
        about_action = help_menu.addAction(f"{APP_NAME}について(&A)")
        about_action.triggered.connect(self._on_about)

    def _update_undo_redo_actions(self):
        can_undo = self.history_manager.can_undo()
        can_redo = self.history_manager.can_redo()
        self.undo_action.setEnabled(can_undo)
        self.redo_action.setEnabled(can_redo)
        for btn in (self.btn_undo, self.btn_op_undo, self.btn_diag_undo):
            btn.setEnabled(can_undo)
        for btn in (self.btn_redo, self.btn_op_redo, self.btn_diag_redo):
            btn.setEnabled(can_redo)

    def _on_undo(self):
        if self.history_manager.undo(self.project):
            self.set_modified(True)
            if self.main_tab_bar.currentIndex() == 2:
                self._update_diagram_view()

    def _on_redo(self):
        if self.history_manager.redo(self.project):
            self.set_modified(True)
            if self.main_tab_bar.currentIndex() == 2:
                self._update_diagram_view()

    def _on_auto_fill_triggered(self, checked: bool):
        """「同じ種別の列車から時刻を補完」チェックボックスのトリガーハンドラ"""
        self.timetable_model_outbound.set_auto_fill_enabled(checked)
        self.timetable_model_inbound.set_auto_fill_enabled(checked)
        self.app_settings.save_auto_fill_enabled(checked)

    def _on_adjust_later_triggered(self, checked: bool):
        """「発着時刻の変更時に後の駅の発着時刻も増減」チェックボックスのトリガーハンドラ"""
        self.timetable_model_outbound.set_adjust_later_enabled(checked)
        self.timetable_model_inbound.set_adjust_later_enabled(checked)
        self.app_settings.save_adjust_later_enabled(checked)

    def _on_auto_generate_train_number(self):
        """「列車番号の自動生成」アクションのハンドラ"""
        # メインウィンドウで時刻表テーブルが表示されているか判定
        is_timetable_visible = (
            self.right_stack.currentIndex() == 0 and
            self.timetable_content_stack.currentIndex() == 0 and
            self.main_tab_bar.currentIndex() in (0, 1)
        )
        if not is_timetable_visible:
            QMessageBox.critical(self, "エラー", "この機能は時刻表の編集中にのみ使用可能です")
            return

        route_item = self.route_list_widget.currentItem()
        diagram_item = self.diagram_list_widget.currentItem()
        route_id = route_item.data(Qt.UserRole) if route_item else None
        diagram_id = diagram_item.data(Qt.UserRole) if diagram_item else None

        if not route_id or not diagram_id:
            QMessageBox.critical(self, "エラー", "この機能は時刻表の編集中にのみ使用可能です")
            return

        def on_completed(events):
            if events:
                self.set_modified(True)
                self.timetable_model.update_data(self.timetable_model.route_id, self.timetable_model.diagram_id, self.timetable_model.direction)
                self.timetable_model.dataChanged.emit(QModelIndex(), QModelIndex(), [])

        dialog = AutoGenerateTrainNumberDialog(
            self,
            self.project,
            route_id,
            diagram_id,
            history_manager=self.history_manager,
            on_completed=on_completed
        )
        dialog.exec()

    def _update_recent_files_menu(self):
        """最近開いたプロジェクトメニューを更新する"""
        self.recent_files_menu.clear()
        recent_files = self.app_settings.load_recent_files()

        if not recent_files:
            no_recent_action = self.recent_files_menu.addAction("最近開いたプロジェクトはありません")
            no_recent_action.setEnabled(False)
            return

        for i, filepath in enumerate(recent_files):
            # ファイル名のみを表示し、ツールチップにフルパスを表示
            filename = os.path.basename(filepath)
            action = self.recent_files_menu.addAction(f"&{i+1} {filename}")
            action.setToolTip(filepath)
            action.setData(filepath) # アクションにファイルパスを紐付け
            action.triggered.connect(self._open_recent_file)

    def _open_recent_file(self):
        """最近開いたプロジェクトメニューから選択されたファイルを開く"""
        action = self.sender() # シグナルを送信したアクションを取得
        if action:
            filepath = action.data()
            # 現在のプロジェクトが変更されている場合は別プロセスで開く
            if self.is_modified:
                subprocess.Popen([sys.executable, sys.argv[0], filepath])
            else:
                self._load_project_in_current_window(filepath)

    def _on_new_project(self):
        """新規プロジェクトとして、新しくアプリを起動する"""
        # 現在実行中の Python インタープリタとスクリプトパスを使用して、引数なしで新しいプロセスを開始
        subprocess.Popen([sys.executable, sys.argv[0]])

    def _on_open_project(self):
        """プロジェクトを開くダイアログを表示し、条件に応じて現在のプロセスまたは別プロセスで開く"""
        filepath, _ = QFileDialog.getOpenFileName(
            self,
            "プロジェクトを開く",
            "",
            "OptDiaプロジェクトファイル (*.optdia *.optd)"
        )
        if not filepath:
            return

        # 現在のプロジェクトが「編集されていない新規状態」であれば、現在のプロセスでロードする
        if self.filepath is None and not self.is_modified:
            self._load_project_in_current_window(filepath)
        else:
            # それ以外（既にファイルを開いているか、変更がある場合）は別プロセスで開く
            subprocess.Popen([sys.executable, sys.argv[0], filepath])

    def _on_save_project(self):
        """現在のファイルパスに上書き保存する。パスがない場合は名前を付けて保存を実行する"""
        if self.filepath:
            # save_projectが成功した場合のみrecent_filesに追加
            if self._save_project_to_path(self.filepath):
                self.app_settings.add_recent_file(self.filepath)
            self.set_modified(False)
            self.has_modified_since_last_autobackup = False
        else:
            self._on_save_as_project()

    def _on_save_as_project(self):
        """名前を付けて保存ダイアログを表示し、プロジェクトを保存する"""
        filepath, selected_filter = QFileDialog.getSaveFileName(
            self,
            "名前を付けて保存",
            "",
            "OptDiaプロジェクトファイル (*.optd);;非圧縮OptDiaプロジェクトファイル (*.optdia)"
        )
        if filepath:
            # 拡張子が指定されていない場合に補完する
            if not (filepath.lower().endswith(".optdia") or filepath.lower().endswith(".optd")):
                if ".optd" in selected_filter:
                    filepath += ".optd"
                else:
                    filepath += ".optdia"

            if self._save_project_to_path(filepath):
                self.filepath = filepath
                self.set_modified(False)
                self.has_modified_since_last_autobackup = False
                self._update_window_title()
                self.app_settings.add_recent_file(filepath)
                self._update_recent_files_menu()

    def _on_export_diagram_pdf(self):
        """運行ダイヤグラムをPDFにエクスポートする"""
        is_diagram_visible = (
            self.right_stack.currentWidget() == self.timetable_page
            and self.timetable_content_stack.currentWidget() == self.diagram_area_widget
        )
        if not is_diagram_visible:
            QMessageBox.warning(
                self,
                "エラー",
                "この機能は運行ダイヤグラムを表示した状態でしか実行できません",
            )
            return

        filepath, _ = QFileDialog.getSaveFileName(
            self,
            "運行ダイヤグラムをPDFにエクスポート",
            "",
            "PDFファイル (*.pdf)",
        )
        if not filepath:
            return
        if not filepath.lower().endswith(".pdf"):
            filepath += ".pdf"

        dialog = ExportDiagramPdfDialog(
            filepath=filepath,
            header_scene=self.diagram_header_view.scene,
            station_scene=self.diagram_station_view.scene,
            diagram_scene=self.diagram_view.scene,
            parent=self,
        )
        dialog.exec()

    def _on_export_timeline_pdf(self):
        """車両運用表をPDFにエクスポートする"""
        is_timeline_visible = (
            self.right_stack.currentWidget() == self.timetable_page
            and self.timetable_content_stack.currentWidget() == self.operation_area_widget
        )
        if not is_timeline_visible:
            QMessageBox.warning(
                self,
                "エラー",
                "この機能は車両運用表を表示した状態でしか実行できません",
            )
            return

        filepath, _ = QFileDialog.getSaveFileName(
            self,
            "車両運用表をPDFにエクスポート",
            "",
            "PDFファイル (*.pdf)",
        )
        if not filepath:
            return
        if not filepath.lower().endswith(".pdf"):
            filepath += ".pdf"

        dialog = ExportTimelinePdfDialog(
            filepath=filepath,
            header_scene=self.timeline_header_view.scene,
            timeline_scene=self.timeline_view.scene,
            op_list_widget=self.op_list_widget,
            parent=self,
        )
        dialog.exec()

    def _on_import_csv(self):
        """時刻表をCSVからインポートする"""
        from timetable.import_csv import import_timetable_from_csv
        import_timetable_from_csv(self)

    def _on_export_csv(self):
        """時刻表をCSVにエクスポートする"""
        from timetable.export_csv import export_timetable_to_csv
        export_timetable_to_csv(self)

    def _save_project_to_path(self, filepath: str) -> bool:
        """指定されたパスにプロジェクトを保存する。成功したらTrueを返す。"""
        try:
            self.project.save_project(filepath)
            return True
        except Exception as e:
            QMessageBox.critical(self, "保存エラー", f"プロジェクトの保存中にエラーが発生しました:\n{e}")
            return False

    def _load_project_in_current_window(self, filepath: str):
        """現在のウィンドウでプロジェクトをロードする"""
        autobackup_path = self._get_autobackup_path(filepath)
        load_target_path = filepath
        is_restored_from_backup = False

        if autobackup_path and os.path.exists(autobackup_path):
            reply = QMessageBox.question(
                self,
                "バックアップの復元確認",
                "このプロジェクトファイルの自動バックアップが見つかりました。\nバックアップされたデータを復元しますか？",
                QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Ok
            )
            if reply == QMessageBox.StandardButton.Ok:
                load_target_path = autobackup_path
                is_restored_from_backup = True

        try:
            self.project = load_project(load_target_path)
            self.history_manager.clear()
            self.timetable_model_outbound.project = self.project
            self.timetable_model_inbound.project = self.project
            self.filepath = filepath
            self.has_modified_since_last_autobackup = False
            if is_restored_from_backup:
                self.set_modified(True)
            else:
                self.set_modified(False)
            self._update_window_title()
            self._populate_route_list()
            self._populate_diagram_list()

            # 初期選択の設定
            if self.route_list_widget.count() > 0:
                self.route_list_widget.setCurrentRow(0)
            if self.diagram_list_widget.count() > 0:
                self.diagram_list_widget.setCurrentRow(0)
            self._on_timetable_settings_changed()
            self.app_settings.add_recent_file(filepath) # 成功したら最近開いたファイルに追加
            self._update_recent_files_menu()
        except SchemaVersionError:
            pass
        except Exception as e:
            QMessageBox.critical(self, "エラー", f"プロジェクトファイルの読み込み中にエラーが発生しました:\n{e}\nファイルが破損している可能性があります。")

    def _on_project_properties(self):
        """プロジェクトのプロパティダイアログを表示する"""
        dialog = ProjectPropertiesDialog(self, self.project)
        if dialog.exec() == QDialog.Accepted:
            self.set_modified(True)

    def _on_edit_agencies(self):
        """鉄道事業者情報編集ダイアログを表示する"""
        dialog = AgencyEditorDialog(self, self.project)
        dialog.exec()

    def _on_preferences(self):
        """環境設定ダイアログを表示する"""
        dialog = PreferencesDialog(self, self.app_settings)
        if dialog.exec() == QDialog.Accepted:
            self._update_autobackup_timer()
            self._update_diagram_view()

    def _on_about(self):
        """バージョン情報を表示する"""
        dialog = AboutDialog(self)
        dialog.exec()

    def _on_edit_lines_stations(self):
        """路線・駅情報編集ダイアログを表示する"""
        dialog = LineStationEditorDialog(self, self.project)
        dialog.exec()
        self._on_timetable_settings_changed()

    def _on_edit_train_types(self):
        """種別情報編集ダイアログを表示する"""
        dialog = TrainTypeEditorDialog(self, self.project)
        dialog.exec()
        self._on_timetable_settings_changed()

    def _on_route_list_context_menu(self, pos: QPoint):
        """運行系統リストの右クリックメニューを表示する"""
        item = self.route_list_widget.itemAt(pos)
        if item is None:
            return
        self.route_list_widget.setCurrentItem(item)
        menu = QMenu(self)
        edit_action = menu.addAction("この運行系統を編集")
        action = menu.exec(self.route_list_widget.viewport().mapToGlobal(pos))
        if action == edit_action:
            self._on_edit_routes()

    def _on_diagram_list_context_menu(self, pos: QPoint):
        """運転ダイヤリストの右クリックメニューを表示する"""
        item = self.diagram_list_widget.itemAt(pos)
        if item is None:
            return
        self.diagram_list_widget.setCurrentItem(item)
        menu = QMenu(self)
        edit_action = menu.addAction("この運転ダイヤを編集")
        action = menu.exec(self.diagram_list_widget.viewport().mapToGlobal(pos))
        if action == edit_action:
            self._on_edit_diagrams()

    def _on_edit_routes(self):
        """運行系統編集ウィンドウを表示する"""
        selected_items = self.route_list_widget.selectedItems()
        initial_route_id = selected_items[0].data(Qt.UserRole) if selected_items else None

        dialog = RouteEditorDialog(self, self.project, initial_route_id)
        dialog.exec()
        self._populate_route_list()

        # 運行系統が存在し、かつ何も選択されていない場合は最初の運行系統を選択する
        if self.route_list_widget.count() > 0 and not self.route_list_widget.selectedItems():
            self.route_list_widget.setCurrentRow(0)

        self._on_timetable_settings_changed()

    def _on_edit_diagrams(self):
        """運転ダイヤ情報編集ウィンドウを表示する"""
        selected_items = self.diagram_list_widget.selectedItems()
        initial_diagram_id = selected_items[0].data(Qt.UserRole) if selected_items else None

        dialog = DiagramEditorDialog(self, self.project, initial_diagram_id)
        dialog.exec()
        self._populate_diagram_list()

        # ダイヤが存在し、かつ何も選択されていない場合は最初のダイヤを選択する
        if self.diagram_list_widget.count() > 0 and not self.diagram_list_widget.selectedItems():
            self.diagram_list_widget.setCurrentRow(0)

        self._on_timetable_settings_changed()

    def _on_diagram_selected_in_main_window(self):
        """メインウィンドウのダイヤリストで選択が変更されたときに表示を更新する"""
        self._on_timetable_settings_changed()

    def _on_timetable_settings_changed(self, reset_scroll_pos: bool = True):
        """サイドバーの選択やタブの切り替え時に、時刻表テーブルの表示内容を更新する"""
        if not self.project.routes or not self.project.diagrams:
            self.right_stack.setCurrentIndex(1)
        else:
            self.right_stack.setCurrentIndex(0)

        # タブのインデックスに基づいて表示エリア（スタックドウィジェット）を切り替える
        tab_index = self.main_tab_bar.currentIndex()
        if tab_index == 2:
            self.timetable_content_stack.setCurrentIndex(1)
            # ダイヤグラムタブ選択時
            # 運行系統リストの有効/無効は路線選択コンボボックスの状態に応じる
            self._update_diagram_line_combo()
            self._update_diagram_filter_content()
            is_route_selected = (self.diagram_line_combo.currentData() == "route")
            self.route_list_widget.setEnabled(is_route_selected)
        elif tab_index == 3:
            self.timetable_content_stack.setCurrentIndex(2)
            # "車両運用表"タブが選択されたときは運行系統リストを無効化
            self.route_list_widget.setEnabled(False)
        else:
            self.timetable_content_stack.setCurrentIndex(0)
            # 時刻表タブが選択されたときは運行系統リストを有効化
            self.route_list_widget.setEnabled(True)

        route_item = self.route_list_widget.currentItem()
        diagram_item = self.diagram_list_widget.currentItem()

        route_id = route_item.data(Qt.UserRole) if route_item else None
        diagram_id = diagram_item.data(Qt.UserRole) if diagram_item else None

        # 方面の切り替え（「ダイヤグラム」「車両運用表」タブ選択時は仮に outbound と扱う）
        if self._prev_timetable_tab in (0, 1) and self._prev_timetable_tab != tab_index:
            prev_dir = "inbound" if self._prev_timetable_tab == 1 else "outbound"
            self._timetable_scroll_pos[prev_dir] = (
                self.timetable_view.horizontalScrollBar().value(),
                self.timetable_view.verticalScrollBar().value(),
            )
        elif self._prev_timetable_tab == 3 and self._prev_timetable_tab != tab_index:
            self._timeline_scroll_pos = (
                self.timeline_view.horizontalScrollBar().value(),
                self.timeline_view.verticalScrollBar().value(),
            )
        prev_tab = self._prev_timetable_tab
        self._prev_timetable_tab = tab_index

        direction = "inbound" if tab_index == 1 else "outbound"
        if tab_index in (0, 1):
            target_model = self.timetable_model_inbound if tab_index == 1 else self.timetable_model_outbound
            if self.timetable_model is not target_model:
                self.timetable_model = target_model
                self.timetable_view.setModel(self.timetable_model)
                self.timetable_view.selectionModel().currentChanged.connect(self._on_timetable_cell_current_changed)

        self.timetable_model.update_data(route_id, diagram_id, direction)

        if tab_index in (0, 1) and prev_tab != tab_index:
            h_val, v_val = self._timetable_scroll_pos[direction]
            self.timetable_view.horizontalScrollBar().setValue(h_val)
            self.timetable_view.verticalScrollBar().setValue(v_val)

        if tab_index == 2:
            if not getattr(self, "_diagram_initialized", False):
                reset_scroll_pos = True
                self._diagram_initialized = True
            self._update_diagram_view(reset_scroll_pos=reset_scroll_pos)
        elif tab_index == 3:
            self._update_op_group_combo()
            if prev_tab != 3 and self._timeline_scroll_pos is not None:
                h_val, v_val = self._timeline_scroll_pos
                self.timeline_view.horizontalScrollBar().setValue(h_val)
                self.timeline_view.verticalScrollBar().setValue(v_val)
            self.timeline_header_view.horizontalScrollBar().setValue(
                self.timeline_view.horizontalScrollBar().value()
            )

    def _get_matching_train_columns(self, query: str):
        """検索文字列に一致する列車番号を持つ列インデックスのリストを返す"""
        query = query.strip()
        if not query:
            return []

        matches = []
        for col in range(self.timetable_model.columnCount()):
            num = str(self.timetable_model.data(self.timetable_model.index(0, col), Qt.DisplayRole) or "").strip()
            if query in num:
                matches.append(col)
        return matches

    def _update_train_search_state(self, auto_select_first=False):
        """検索ボックスの入力状態に基づいてラベルとボタン状態を更新する"""
        query = self.train_search_edit.text().strip()
        if not query:
            self.train_search_label.setText("")
            self.btn_search_prev.setEnabled(False)
            self.btn_search_next.setEnabled(False)
            return

        matches = self._get_matching_train_columns(query)
        total = len(matches)

        if total == 0:
            self.train_search_label.setText("該当無し")
            self.train_search_label.setStyleSheet("color: #cc3333;")
            self.btn_search_prev.setEnabled(False)
            self.btn_search_next.setEnabled(False)
        else:
            self.btn_search_prev.setEnabled(True)
            self.btn_search_next.setEnabled(True)
            current_col = self.timetable_view.currentIndex().column()

            if auto_select_first:
                target_col = matches[0]
                self._select_train_column(target_col)
                current_rank = 1
            else:
                if current_col in matches:
                    current_rank = matches.index(current_col) + 1
                else:
                    current_rank = "-"

            self.train_search_label.setText(f"{current_rank}/{total}")
            self.train_search_label.setStyleSheet("color: #333333;")

    def _select_train_column(self, col: int):
        """指定した列の列車番号セル（行0）を選択してスクロールする"""
        idx = self.timetable_model.index(0, col)
        if idx.isValid():
            self.timetable_view.setCurrentIndex(idx)
            self.timetable_view.scrollTo(idx, QAbstractItemView.PositionAtCenter)

    def edit_train_in_timetable(self, route_id: str, direction: str, train_id: str):
        """指定された列車を時刻表で編集するためにタブを切り替え、該当列車の列車番号セルを選択する"""
        # 1. 運行系統の選択を切り替え（該当の route_id があれば）
        if route_id and hasattr(self, "route_list_widget"):
            for i in range(self.route_list_widget.count()):
                item = self.route_list_widget.item(i)
                if item and item.data(Qt.UserRole) == route_id:
                    self.route_list_widget.setCurrentRow(i)
                    break

        # 2. 上り/下りに応じてタブを切り替え
        # 0: 下り時刻表, 1: 上り時刻表
        tab_index = 1 if direction == "inbound" else 0
        if self.main_tab_bar.currentIndex() != tab_index:
            self.main_tab_bar.setCurrentIndex(tab_index)
        else:
            # 既に該当タブが開かれている場合でも、運行系統やデータの更新を確実に行う
            self._on_timetable_settings_changed()

        # 3. 時刻表モデル内の列車列を探して選択
        if train_id in self.timetable_model.train_ids:
            col = self.timetable_model.train_ids.index(train_id)
            self._select_train_column(col)

    def _on_train_search_text_changed(self, text: str):
        """列車番号検索テキストが変更されたときの処理"""
        self._update_train_search_state(auto_select_first=True)

    def _on_timetable_cell_current_changed(self, current, previous):
        """時刻表テーブルのセル選択が変更されたときに検索結果ラベルの現在位置を更新する"""
        query = self.train_search_edit.text().strip()
        if not query:
            return
        matches = self._get_matching_train_columns(query)
        total = len(matches)
        if total == 0:
            return
        current_col = current.column()
        if current_col in matches:
            current_rank = matches.index(current_col) + 1
        else:
            current_rank = "-"
        self.train_search_label.setText(f"{current_rank}/{total}")

    def _on_search_next_clicked(self):
        """左移動ボタンがクリックされたときの処理"""
        query = self.train_search_edit.text().strip()
        if not query:
            return
        matches = self._get_matching_train_columns(query)
        if not matches:
            return

        current_col = self.timetable_view.currentIndex().column()
        # 現在選択中のセルより後(右側)にある最初の列車
        next_cols = [c for c in matches if c > current_col]
        if next_cols:
            target_col = next_cols[0]
        else:
            # 検索結果の最後の列車以降のセルが選択されている場合は検索結果の最初に戻る
            target_col = matches[0]

        self._select_train_column(target_col)

    def _on_search_prev_clicked(self):
        """右移動ボタンがクリックされたときの処理"""
        query = self.train_search_edit.text().strip()
        if not query:
            return
        matches = self._get_matching_train_columns(query)
        if not matches:
            return

        current_col = self.timetable_view.currentIndex().column()
        # 現在選択中のセルより前(左側)にある最後の列車
        prev_cols = [c for c in matches if c < current_col]
        if prev_cols:
            target_col = prev_cols[-1]
        else:
            # 検索結果の最初の列車以前のセルが選択されている場合は検索結果の最後に戻る
            target_col = matches[-1]

        self._select_train_column(target_col)

    def _update_op_group_combo(self):
        """選択されているダイヤに応じて運用グループのコンボボックス表示内容を更新する"""
        diagram_item = self.diagram_list_widget.currentItem()
        diagram_id = diagram_item.data(Qt.UserRole) if diagram_item else None

        diagram = self.project.diagrams.get(diagram_id, {}) if diagram_id else {}
        op_groups_order = diagram.get("operation_groups_order", [])
        op_groups = diagram.get("operation_groups", {})

        current_og_id = self.op_group_combo.currentData()

        self.op_group_combo.blockSignals(True)
        self.op_group_combo.clear()

        if not op_groups_order:
            self.op_group_combo.setEnabled(False)
        else:
            self.op_group_combo.setEnabled(True)
            for og_id in op_groups_order:
                og = op_groups.get(og_id, {})
                og_name = self.project.get_localized_text(og.get("operation_group_name"))
                self.op_group_combo.addItem(og_name, og_id)

            # 以前選択していたIDがあれば再選択
            idx = self.op_group_combo.findData(current_og_id)
            if idx >= 0:
                self.op_group_combo.setCurrentIndex(idx)
            else:
                self.op_group_combo.setCurrentIndex(0)

        self.op_group_combo.blockSignals(False)

        self._update_op_list_widget()

    def _on_operation_group_changed(self, index: int):
        """運用グループのコンボボックス選択が変化したときにリストを更新する"""
        self._update_op_list_widget(reset_scroll_pos=False)

    def _update_op_list_widget(self, reset_scroll_pos: bool = True):
        """コンボボックスで選択中の運用グループに属する運用番号をリスト表示する"""
        self.op_list_widget.clear()
        self.op_list_labels = {}

        diagram_item = self.diagram_list_widget.currentItem()
        diagram_id = diagram_item.data(Qt.UserRole) if diagram_item else None

        og_id = self.op_group_combo.currentData()

        if diagram_id:
            diagram = self.project.diagrams.get(diagram_id, {})
            op_groups = diagram.get("operation_groups", {})
            operations = diagram.get("operations", {})

            if og_id and og_id in op_groups:
                og = op_groups[og_id]
                op_ids = og.get("operations", [])
                for op_id in op_ids:
                    op = operations.get(op_id, {})
                    op_num = op.get("operation_number", "")
                    car_count = op.get("car_count", 0)
                    start_loc = self.project.get_localized_text(op.get("start_location"))
                    if not start_loc:
                        start_loc = "？"
                    start_track = self.project.get_localized_text(op.get("start_track"))
                    end_loc = self.project.get_localized_text(op.get("end_location"))
                    if not end_loc:
                        end_loc = "？"
                    end_track = self.project.get_localized_text(op.get("end_track"))

                    # 出庫表示: 出庫場所名 (発着番線等があれば空白区切りで付加)
                    start_text = f"{start_loc}<span style='font-size: 10px; color: gray;'>({start_track})</span>".strip() if start_track else start_loc
                    # 入庫表示: 入庫場所名 (発着番線等があれば空白区切りで付加)
                    end_text = f"{end_loc}<span style='font-size: 10px; color: gray;'>({end_track})</span>".strip() if end_track else end_loc

                    # 出入庫時刻の取得 (hh:mm - hh:mm, Noneのときは --:--)
                    start_time_str = op.get("start_time")
                    if start_time_str:
                        try:
                            parts = start_time_str.split(":")
                            start_time_disp = f"{int(parts[0]):02d}:{int(parts[1]):02d}"
                        except (ValueError, IndexError):
                            start_time_disp = "--:--"
                    else:
                        start_time_disp = "--:--"

                    end_time_str = op.get("end_time")
                    if end_time_str:
                        try:
                            parts = end_time_str.split(":")
                            end_time_disp = f"{int(parts[0]):02d}:{int(parts[1]):02d}"
                        except (ValueError, IndexError):
                            end_time_disp = "--:--"
                    else:
                        end_time_disp = "--:--"

                    time_text = f"{start_time_disp} - {end_time_disp}"

                    item = QListWidgetItem()
                    item.setSizeHint(QSize(240, 70))
                    item_widget = QWidget()
                    item_layout = QHBoxLayout(item_widget)
                    item_layout.setContentsMargins(0, 0, 0, 0)
                    item_layout.setSpacing(0)

                    main_color = op.get("background_color", "#ffffff")

                    # 左側ラベル: 1行目 運用番号 (14px), 2行目 所定両数 (12px, グレー)
                    left_label = QLabel(f"<b style='font-size: 14px; text-decoration: underline;'>{op_num}</b><br/><span style='font-size: 12px; color: gray;'>({car_count}両)</span>")
                    left_label.setAlignment(Qt.AlignCenter | Qt.AlignVCenter)
                    left_label.setStyleSheet(f"background-color: {main_color};")
                    left_label.setFixedWidth(100)
                    left_label.setCursor(Qt.PointingHandCursor)
                    self.op_list_labels[op_id] = (left_label, op_num, car_count, item)

                    def make_click_handler(d_id, g_id, o_id, o_data):
                        def mouse_press(event):
                            if event.button() == Qt.LeftButton:
                                dialog = OperationDetailPreviewDialog(self, self.project, d_id, o_data, o_id, g_id)
                                dialog.exec()
                        return mouse_press

                    left_label.mousePressEvent = make_click_handler(diagram_id, og_id, op_id, op)

                    # 右側ラベル: 1行目 出庫場所等, 2行目 入庫場所等, 3行目 出入庫時間
                    right_label = QLabel(f"○{start_text}<br/>△{end_text}<br/>{time_text}")
                    right_label.setAlignment(Qt.AlignCenter | Qt.AlignVCenter)
                    right_label.setStyleSheet("background-color: #f7f7f7;")
                    right_label.setFixedWidth(140)

                    item_layout.addWidget(left_label)
                    item_layout.addWidget(right_label)

                    self.op_list_widget.addItem(item)
                    self.op_list_widget.setItemWidget(item, item_widget)

        self.timeline_view.update_timeline(self.project, diagram_id, og_id)
        self._sync_op_list_viewport_margin()

        if reset_scroll_pos:
            # 4時0分の縦線（4 * 60 * scale_x px）が表示領域の左端になる位置にスクロール
            scroll_pos = int(4 * 60 * self.timeline_view.scene.scale_x)
            self.timeline_view.horizontalScrollBar().setValue(scroll_pos)
            self.timeline_header_view.horizontalScrollBar().setValue(scroll_pos)


    def _sync_op_list_viewport_margin(self):
        """運用リストウィジェットの底面マージンを運用表の水平スクロールバー高さに合わせ、見出しシーンの幅に垂直スクロールバー幅を反映する"""
        h_bar = self.timeline_view.horizontalScrollBar()
        is_h_visible = (self.timeline_view.horizontalScrollBarPolicy() == Qt.ScrollBarAlwaysOn) or h_bar.isVisible()
        margin_bottom = h_bar.height() if is_h_visible else 0
        self.op_list_widget.setViewportMargins(0, 0, 0, margin_bottom)

        v_bar = self.timeline_view.verticalScrollBar()
        # シーン高さとビューポート高さから垂直スクロールバーの必要有無を動的に判定
        scene_height = self.timeline_view.scene.sceneRect().height() if self.timeline_view.scene else 0
        viewport_height = self.timeline_view.viewport().height()
        is_v_needed = (self.timeline_view.verticalScrollBarPolicy() == Qt.ScrollBarAlwaysOn) or (
            self.timeline_view.verticalScrollBarPolicy() != Qt.ScrollBarAlwaysOff and scene_height > viewport_height and viewport_height > 0
        )
        right_margin = v_bar.width() if is_v_needed else 0
        self.timeline_header_view.update_header(right_margin)



    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._sync_op_list_viewport_margin()

    def _open_operation_editor(self, diagram_id: str, group_id: str = None, op_id: str = None):
        """指定した運用を選択した状態で車両運用情報編集ダイアログを開く"""
        dialog = VehicleOperationEditorDialog(self, self.project, diagram_id, group_id, op_id)
        dialog.exec()
        self._update_op_group_combo()

    def _on_edit_operations_clicked(self):
        """運用表上部の編集ボタンを押したときに車両運用情報編集ダイアログを開く"""
        diagram_item = self.diagram_list_widget.currentItem()
        diagram_id = diagram_item.data(Qt.UserRole) if diagram_item else None
        if not diagram_id:
            return

        initial_group_id = self.op_group_combo.currentData()
        self._open_operation_editor(diagram_id, initial_group_id)

    def _on_diagrams_reordered(self, parent, start, end, destination, row):
        """サイドバーでの運転ダイヤの並び替えをプロジェクトデータに反映する"""
        new_order = []
        for i in range(self.diagram_list_widget.count()):
            item = self.diagram_list_widget.item(i)
            new_order.append(item.data(Qt.UserRole))

        self.project.diagrams_order = new_order
        self.set_modified(True)
        self._on_timetable_settings_changed()


    def _on_routes_reordered(self, parent, start, end, destination, row):
        """サイドバーでの運行系統の並び替えをプロジェクトデータに反映する"""
        new_order = []
        for i in range(self.route_list_widget.count()):
            item = self.route_list_widget.item(i)
            new_order.append(item.data(Qt.UserRole))

        self.project.routes_order = new_order
        self.set_modified(True)
        self._on_timetable_settings_changed()

    def _update_diagram_line_combo(self):
        """ダイヤグラム上部の路線選択コンボボックスの選択肢を更新する"""
        current_data = self.diagram_line_combo.currentData()

        self.diagram_line_combo.blockSignals(True)
        self.diagram_line_combo.clear()

        # 選択肢1: 「選択中の運行系統」
        self.diagram_line_combo.addItem("選択中の運行系統", "route")

        # 選択肢2以降: プロジェクトデータに登録されている各路線
        for lid in self.project.lines_order:
            line = self.project.lines.get(lid, {})
            line_name = self.project.get_localized_text(line.get("line_name"), default=lid)
            self.diagram_line_combo.addItem(line_name, lid)

        # 以前選択していた値があれば再選択
        if current_data is not None:
            idx = self.diagram_line_combo.findData(current_data)
            if idx >= 0:
                self.diagram_line_combo.setCurrentIndex(idx)
            else:
                self.diagram_line_combo.setCurrentIndex(0)
        else:
            self.diagram_line_combo.setCurrentIndex(0)

        self.diagram_line_combo.blockSignals(False)

    def _on_diagram_line_combo_changed(self, index: int):
        """ダイヤグラム上部の路線選択コンボボックスの変更時"""
        selected_target = self.diagram_line_combo.currentData()
        # 「選択中の運行系統」が選択されている場合は運行系統リストを有効化、それ以外は無効化
        is_route_selected = (selected_target == "route")
        self.route_list_widget.setEnabled(is_route_selected)
        self._update_diagram_view()

    def _init_diagram_filter_popup(self):
        """ダイヤグラムの「フィルタ」ポップアップウィジェットを初期化する"""
        self.diagram_filter_popup = HoverPopupWindow(self.lbl_diagram_filter)
        self.diagram_filter_popup.setFixedWidth(240)

        frame = QFrame(self.diagram_filter_popup)
        frame.setProperty("class", "popup_frame")
        popup_layout = QVBoxLayout(self.diagram_filter_popup)
        popup_layout.setContentsMargins(0, 0, 0, 0)
        popup_layout.addWidget(frame)

        frame_layout = QVBoxLayout(frame)
        frame_layout.setContentsMargins(10, 10, 10, 10)
        frame_layout.setSpacing(5)

        # 上下列車表示フィルタコンボボックス
        self.diagram_direction_combo = QComboBox()
        self.diagram_direction_combo.setFixedHeight(28)
        self.diagram_direction_combo.addItem("上下列車を表示", "both")
        self.diagram_direction_combo.addItem("上り列車のみ表示", "inbound")
        self.diagram_direction_combo.addItem("下り列車のみ表示", "outbound")
        self.diagram_direction_combo.setCurrentIndex(0)
        self.diagram_direction_combo.currentIndexChanged.connect(self._on_diagram_direction_filter_changed)
        frame_layout.addWidget(self.diagram_direction_combo)

        frame_layout.addSpacing(5)

        lbl_target = QLabel("表示フィルタリング対象:")
        lbl_target.setStyleSheet("font-weight: bold;")
        frame_layout.addWidget(lbl_target)

        self.radio_filter_all = QRadioButton("全て表示")
        self.radio_filter_type = QRadioButton("列車種別")
        self.radio_filter_operation = QRadioButton("車両運用")

        self.filter_button_group = QButtonGroup(self)
        self.filter_button_group.addButton(self.radio_filter_all, 0)
        self.filter_button_group.addButton(self.radio_filter_type, 1)
        self.filter_button_group.addButton(self.radio_filter_operation, 2)
        self.radio_filter_all.setChecked(True)

        self.filter_button_group.idToggled.connect(self._on_filter_target_radio_toggled)

        self.radio_filter_all.setCursor(Qt.PointingHandCursor)
        self.radio_filter_type.setCursor(Qt.PointingHandCursor)
        self.radio_filter_operation.setCursor(Qt.PointingHandCursor)

        frame_layout.addWidget(self.radio_filter_all)
        frame_layout.addWidget(self.radio_filter_type)
        frame_layout.addWidget(self.radio_filter_operation)

        # スタックドウィジェット
        self.diagram_filter_stack = QStackedWidget()

        # ページ0: 「全て表示」選択時（表示内容なし）
        page_all = QWidget()
        self.diagram_filter_stack.addWidget(page_all)

        # ページ1: 「列車種別」選択時（スクロール可能領域内に各列車種別のチェックボックス）
        page_type = QWidget()
        page_type_layout = QVBoxLayout(page_type)
        page_type_layout.setContentsMargins(0, 5, 0, 0)
        page_type_layout.setSpacing(4)

        self.type_filter_scroll = QScrollArea()
        self.type_filter_scroll.setWidgetResizable(True)
        self.type_filter_scroll.setMaximumHeight(180)
        self.type_filter_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.type_filter_scroll.setFrameShape(QFrame.NoFrame)

        self.type_filter_container = QWidget()
        self.type_filter_container.setProperty("class", "scroll_content")
        self.type_filter_layout = QVBoxLayout(self.type_filter_container)
        self.type_filter_layout.setContentsMargins(4, 4, 4, 4)
        self.type_filter_layout.setSpacing(4)
        self.type_filter_layout.setAlignment(Qt.AlignTop)
        self.type_filter_scroll.setWidget(self.type_filter_container)

        page_type_layout.addWidget(self.type_filter_scroll)
        self.diagram_filter_stack.addWidget(page_type)

        # ページ2: 「車両運用」選択時
        page_op = QWidget()
        page_op_layout = QVBoxLayout(page_op)
        page_op_layout.setContentsMargins(0, 5, 0, 0)
        page_op_layout.setSpacing(4)

        lbl_op_group = QLabel("運用グループ:")
        page_op_layout.addWidget(lbl_op_group)

        self.filter_op_group_combo = QComboBox()
        self.filter_op_group_combo.setFixedHeight(28)
        self.filter_op_group_combo.currentIndexChanged.connect(self._on_filter_op_group_changed)
        page_op_layout.addWidget(self.filter_op_group_combo)

        lbl_op_num = QLabel("運用番号:")
        page_op_layout.addWidget(lbl_op_num)

        self.filter_op_num_combo = QComboBox()
        self.filter_op_num_combo.setFixedHeight(28)
        self.filter_op_num_combo.currentIndexChanged.connect(self._on_filter_op_num_changed)
        page_op_layout.addWidget(self.filter_op_num_combo)

        page_op_layout.addStretch()

        self.diagram_filter_stack.addWidget(page_op)

        frame_layout.addWidget(self.diagram_filter_stack)

        self.type_checkboxes = {}  # {tt_id: QCheckBox}

    def _on_diagram_direction_filter_changed(self, index: int):
        """上下列車表示フィルタコンボボックス変更時"""
        self._update_diagram_view()

    def _init_timetable_edit_features_popup(self):
        """時刻表テーブル上部の「編集機能」ポップアップウィジェットを初期化する"""
        self.timetable_edit_features_popup = HoverPopupWindow(self.lbl_timetable_edit_features)

        frame = QFrame(self.timetable_edit_features_popup)
        frame.setProperty("class", "popup_frame")
        popup_layout = QVBoxLayout(self.timetable_edit_features_popup)
        popup_layout.setContentsMargins(0, 0, 0, 0)
        popup_layout.addWidget(frame)

        frame_layout = QVBoxLayout(frame)
        frame_layout.setContentsMargins(10, 10, 10, 10)
        frame_layout.setSpacing(8)

        # 「同じ種別の列車から時刻を補完」チェックボックス
        self.auto_fill_checkbox = QCheckBox("同じ種別の列車から時刻を補完")
        self.auto_fill_checkbox.setChecked(self.app_settings.load_auto_fill_enabled())
        self.auto_fill_checkbox.toggled.connect(self._on_auto_fill_triggered)
        frame_layout.addWidget(self.auto_fill_checkbox)

        # 「発着時刻の変更時に後の駅の発着時刻も増減」チェックボックス
        self.adjust_later_checkbox = QCheckBox("発着時刻の変更時に後の駅の発着時刻も増減")
        self.adjust_later_checkbox.setChecked(self.app_settings.load_adjust_later_enabled())
        self.adjust_later_checkbox.toggled.connect(self._on_adjust_later_triggered)
        frame_layout.addWidget(self.adjust_later_checkbox)

        # 「列車番号の自動生成」ボタン
        self.btn_auto_generate_train_number = QPushButton("列車番号の自動生成")
        self.btn_auto_generate_train_number.setProperty("class", "text_button")
        self.btn_auto_generate_train_number.clicked.connect(self._on_auto_generate_train_number)
        frame_layout.addWidget(self.btn_auto_generate_train_number)

    def _init_op_display_settings_popup(self):
        """運用表示エリアの「表示設定」ポップアップウィジェットを初期化する"""
        self.op_settings_popup = HoverPopupWindow(self.lbl_op_display_settings)
        self.op_settings_popup.setFixedWidth(180)

        frame = QFrame(self.op_settings_popup)
        frame.setProperty("class", "popup_frame")
        popup_layout = QVBoxLayout(self.op_settings_popup)
        popup_layout.setContentsMargins(0, 0, 0, 0)
        popup_layout.addWidget(frame)

        frame_layout = QVBoxLayout(frame)
        frame_layout.setContentsMargins(10, 10, 10, 10)
        frame_layout.setSpacing(5)

        # 運用表示エリアの表示幅コンボボックス (狭め: 1px/分, 標準: 2px/分, やや広め: 3px/分, 広め: 4px/分)
        lbl_op_width = QLabel("表示幅:")
        frame_layout.addWidget(lbl_op_width)

        self.timeline_width_combo = QComboBox()
        self.timeline_width_combo.setFixedHeight(28)
        self.timeline_width_combo.addItem("狭め", "narrow")
        self.timeline_width_combo.addItem("標準", "standard")
        self.timeline_width_combo.addItem("やや広め", "slightly_wide")
        self.timeline_width_combo.addItem("広め", "wide")

        saved_timeline_width = self.app_settings.load_timeline_width_scale()
        idx_tw = self.timeline_width_combo.findData(saved_timeline_width)
        if idx_tw >= 0:
            self.timeline_width_combo.setCurrentIndex(idx_tw)
        else:
            self.timeline_width_combo.setCurrentIndex(1)  # 標準
        self.timeline_width_combo.currentIndexChanged.connect(self._on_timeline_width_changed)
        frame_layout.addWidget(self.timeline_width_combo)

    def _init_diagram_display_settings_popup(self):
        """ダイヤグラムの「表示設定」ポップアップウィジェットを初期化する"""
        self.diagram_settings_popup = HoverPopupWindow(self.lbl_diagram_display_settings)
        self.diagram_settings_popup.setFixedWidth(210)

        frame = QFrame(self.diagram_settings_popup)
        frame.setProperty("class", "popup_frame")
        popup_layout = QVBoxLayout(self.diagram_settings_popup)
        popup_layout.setContentsMargins(0, 0, 0, 0)
        popup_layout.addWidget(frame)

        frame_layout = QVBoxLayout(frame)
        frame_layout.setContentsMargins(10, 10, 10, 10)
        frame_layout.setSpacing(5)

        # ダイヤグラム表示幅コンボボックス
        lbl_diag_width = QLabel("表示幅:")
        frame_layout.addWidget(lbl_diag_width)

        self.diagram_width_combo = QComboBox()
        self.diagram_width_combo.setFixedHeight(28)
        self.diagram_width_combo.addItem("狭め", "narrow")
        self.diagram_width_combo.addItem("標準", "standard")
        self.diagram_width_combo.addItem("やや広め", "slightly_wide")
        self.diagram_width_combo.addItem("広め", "wide")

        saved_diag_width = self.app_settings.load_diagram_width_scale()
        idx_dw = self.diagram_width_combo.findData(saved_diag_width)
        if idx_dw >= 0:
            self.diagram_width_combo.setCurrentIndex(idx_dw)
        else:
            self.diagram_width_combo.setCurrentIndex(1) # 標準
        self.diagram_width_combo.currentIndexChanged.connect(self._on_diagram_width_changed)
        frame_layout.addWidget(self.diagram_width_combo)

        # ダイヤグラム表示高さコンボボックス
        lbl_diag_height = QLabel("表示高さ:")
        frame_layout.addWidget(lbl_diag_height)

        self.diagram_height_combo = QComboBox()
        self.diagram_height_combo.setFixedHeight(28)
        self.diagram_height_combo.addItem("自動", "auto")
        self.diagram_height_combo.addItem("狭め", "narrow")
        self.diagram_height_combo.addItem("標準", "standard")
        self.diagram_height_combo.addItem("やや広め", "slightly_wide")
        self.diagram_height_combo.addItem("広め", "wide")

        saved_diag_height = self.app_settings.load_diagram_height_scale()
        idx_dh = self.diagram_height_combo.findData(saved_diag_height)
        if idx_dh >= 0:
            self.diagram_height_combo.setCurrentIndex(idx_dh)
        else:
            self.diagram_height_combo.setCurrentIndex(0) # デフォルトは「自動」
        self.diagram_height_combo.currentIndexChanged.connect(self._on_diagram_height_changed)
        frame_layout.addWidget(self.diagram_height_combo)

        frame_layout.addSpacing(10)

        # 「発着番線占有表を表示」チェックボックス
        self.cb_show_track_allocation_chart = QCheckBox("発着番線占有表を表示")
        self.cb_show_track_allocation_chart.setChecked(self.app_settings.load_diagram_show_track_allocation_chart())
        self.cb_show_track_allocation_chart.toggled.connect(self._on_diagram_show_track_allocation_chart_toggled)
        frame_layout.addWidget(self.cb_show_track_allocation_chart)

        # 「非主要駅の時刻も正確に描画」チェックボックス
        self.cb_accurate_minor_station_times = QCheckBox("非主要駅の時刻も正確に描画")
        self.cb_accurate_minor_station_times.setChecked(self.app_settings.load_diagram_accurate_minor_station_times())
        self.cb_accurate_minor_station_times.toggled.connect(self._on_diagram_accurate_minor_station_times_toggled)
        frame_layout.addWidget(self.cb_accurate_minor_station_times)

    def _on_diagram_show_track_allocation_chart_toggled(self, checked: bool):
        """「発着番線占有表を表示」チェックボックス切り替え時"""
        self.app_settings.save_diagram_show_track_allocation_chart(checked)
        self._update_diagram_view()

    def _on_diagram_accurate_minor_station_times_toggled(self, checked: bool):
        """「非主要駅の時刻も正確に描画」チェックボックス切り替え時"""
        self.app_settings.save_diagram_accurate_minor_station_times(checked)
        self._update_diagram_view()

    def _on_filter_target_radio_toggled(self, btn_id: int, checked: bool):
        """フィルタ対象ラジオボタンの切り替え時"""
        if not checked:
            return
        self.diagram_filter_stack.setCurrentIndex(btn_id)
        if btn_id == 1:
            self._update_diagram_type_filter()
        elif btn_id == 2:
            self._update_filter_op_group_combo()
        self._update_diagram_view()

    def _update_diagram_filter_content(self):
        """プロジェクトデータや選択中ダイヤに応じてフィルタポップアップの各種項目を更新する"""
        self._update_diagram_type_filter()
        self._update_filter_op_group_combo()

    def _update_diagram_type_filter(self):
        """プロジェクトデータに存在する全ての列車種別をチェックボックスとして構築する"""
        if not hasattr(self, "type_checkboxes"):
            return

        # 以前のチェック状態を保持
        prev_states = {ttid: cb.isChecked() for ttid, cb in self.type_checkboxes.items()}

        # 既存のチェックボックスをレイアウトから削除
        while self.type_filter_layout.count() > 0:
            item = self.type_filter_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()

        self.type_checkboxes = {}

        for ttid in self.project.train_types_order:
            tt = self.project.train_types.get(ttid, {})
            tt_name = self.project.get_localized_text(tt.get("train_type_name"), default=ttid)
            t_name = self.project.get_localized_text(tt.get("train_name"))
            display_text = f"{tt_name} {t_name}" if t_name else tt_name

            cb = QCheckBox(display_text)
            cb.setFixedHeight(24)
            cb.setCursor(Qt.PointingHandCursor)
            # 以前の状態があれば復元、なければFalse（デフォルトでチェックなし）
            is_checked = prev_states.get(ttid, False)
            cb.setChecked(is_checked)
            cb.toggled.connect(lambda checked, _ttid=ttid: self._on_type_checkbox_toggled(_ttid, checked))

            self.type_filter_layout.addWidget(cb)
            self.type_checkboxes[ttid] = cb

    def _on_type_checkbox_toggled(self, ttid: str, checked: bool):
        """列車種別チェックボックス変更時"""
        self._update_diagram_view()

    def _update_filter_op_group_combo(self):
        """選択されているダイヤに応じて車両運用グループのコンボボックスを更新する"""
        if not hasattr(self, "filter_op_group_combo"):
            return

        diagram_item = self.diagram_list_widget.currentItem()
        diagram_id = diagram_item.data(Qt.UserRole) if diagram_item else None

        diagram = self.project.diagrams.get(diagram_id, {}) if diagram_id else {}
        op_groups_order = diagram.get("operation_groups_order", [])
        op_groups = diagram.get("operation_groups", {})

        current_og_id = self.filter_op_group_combo.currentData()

        self.filter_op_group_combo.blockSignals(True)
        self.filter_op_group_combo.clear()

        if not op_groups_order:
            self.filter_op_group_combo.setEnabled(False)
        else:
            self.filter_op_group_combo.setEnabled(True)
            for og_id in op_groups_order:
                og = op_groups.get(og_id, {})
                og_name = self.project.get_localized_text(og.get("operation_group_name"))
                self.filter_op_group_combo.addItem(og_name, og_id)

            idx = self.filter_op_group_combo.findData(current_og_id)
            if idx >= 0:
                self.filter_op_group_combo.setCurrentIndex(idx)
            else:
                self.filter_op_group_combo.setCurrentIndex(0)

        self.filter_op_group_combo.blockSignals(False)
        self._update_filter_op_num_combo()

    def _on_filter_op_group_changed(self, index: int):
        """運用グループコンボボックス変更時"""
        self._update_filter_op_num_combo()
        self._update_diagram_view()

    def _update_filter_op_num_combo(self):
        """選択中の運用グループに属する運用番号コンボボックスの選択肢を更新する"""
        if not hasattr(self, "filter_op_num_combo"):
            return

        diagram_item = self.diagram_list_widget.currentItem()
        diagram_id = diagram_item.data(Qt.UserRole) if diagram_item else None
        diagram = self.project.diagrams.get(diagram_id, {}) if diagram_id else {}

        current_og_id = self.filter_op_group_combo.currentData()
        op_groups = diagram.get("operation_groups", {})
        operations = diagram.get("operations", {})

        current_op_id = self.filter_op_num_combo.currentData()

        self.filter_op_num_combo.blockSignals(True)
        self.filter_op_num_combo.clear()

        if not current_og_id or current_og_id not in op_groups:
            self.filter_op_num_combo.setEnabled(False)
        else:
            self.filter_op_num_combo.setEnabled(True)
            # 最上部に「全ての運用」を追加
            self.filter_op_num_combo.addItem("全ての運用", "__ALL__")

            og = op_groups[current_og_id]
            for op_id in og.get("operations", []):
                op = operations.get(op_id, {})
                op_num = op.get("operation_number", op_id)
                self.filter_op_num_combo.addItem(str(op_num), op_id)

            idx = self.filter_op_num_combo.findData(current_op_id)
            if idx >= 0:
                self.filter_op_num_combo.setCurrentIndex(idx)
            else:
                self.filter_op_num_combo.setCurrentIndex(0)

        self.filter_op_num_combo.blockSignals(False)

    def _on_filter_op_num_changed(self, index: int):
        """運用番号コンボボックス変更時"""
        self._update_diagram_view()

    def _get_timeline_scale_x(self) -> float:
        """選択中の運用ガントチャート表示幅に応じたスケール値 (px/分) を返す"""
        key = self.timeline_width_combo.currentData() if hasattr(self, "timeline_width_combo") else "standard"
        mapping = {
            "narrow": 1.0,
            "standard": 2.0,
            "slightly_wide": 3.0,
            "wide": 4.0
        }
        return mapping.get(key, 2.0)

    def _get_diagram_scale_x(self) -> float:
        """選択中のダイヤグラム表示幅に応じたスケール値 (px/分) を返す"""
        key = self.diagram_width_combo.currentData() if hasattr(self, "diagram_width_combo") else "standard"
        mapping = {
            "narrow": 3.0,
            "standard": 6.0,
            "slightly_wide": 15.0,
            "wide": 30.0
        }
        return mapping.get(key, 6.0)

    def _get_diagram_scale_y(self, selected_target=None, route_id=None) -> float:
        """選択中のダイヤグラム表示高さに応じたスケール値 (px/秒) を返す"""
        key = self.diagram_height_combo.currentData() if hasattr(self, "diagram_height_combo") else "standard"
        if key == "auto":
            # ビューの表示高さにシーンの上下サイズがちょうど収まる倍率を計算
            if hasattr(self, "diagram_view") and hasattr(self.diagram_view, "scene"):
                viewport_h = self.diagram_view.viewport().height()
                # 初期化直後などでビューポートの高さがまだ確定していない場合のフォールバック
                if viewport_h <= 0:
                    viewport_h = self.diagram_view.height()
                target = selected_target or (self.diagram_line_combo.currentData() if hasattr(self, "diagram_line_combo") else "route") or "route"
                if route_id is None and hasattr(self, "route_list_widget"):
                    item = self.route_list_widget.currentItem()
                    route_id = item.data(Qt.UserRole) if item else None
                show_track_chart = self.cb_show_track_allocation_chart.isChecked() if hasattr(self, "cb_show_track_allocation_chart") else self.app_settings.load_diagram_show_track_allocation_chart()
                auto_scale = self.diagram_view.scene.calculate_auto_scale_y(viewport_h, self.project, target, route_id, show_track_allocation_chart=show_track_chart)
                if auto_scale is not None and auto_scale > 0:
                    return auto_scale
            return 1.0 / 3.0

        mapping = {
            "narrow": 1.0 / 6.0,
            "standard": 1.0 / 3.0,
            "slightly_wide": 1.0 / 2.0,
            "wide": 1.0
        }
        return mapping.get(key, 1.0 / 3.0)

    def _on_timeline_width_changed(self, index: int):
        """運用ガントチャートの表示幅コンボボックス変更時"""
        key = self.timeline_width_combo.currentData()
        if key:
            self.app_settings.save_timeline_width_scale(key)
        scale_x = self._get_timeline_scale_x()
        self.timeline_view.scene.set_scale_x(scale_x)
        self.timeline_header_view.scene.set_scale_x(scale_x)
        self._update_op_list_widget()
        self._sync_op_list_viewport_margin()

    def _on_diagram_width_changed(self, index: int):
        """ダイヤグラムの表示幅コンボボックス変更時"""
        key = self.diagram_width_combo.currentData()
        if key:
            self.app_settings.save_diagram_width_scale(key)
        self._update_diagram_view(reset_scroll_pos=True)

    def _on_diagram_height_changed(self, index: int):
        """ダイヤグラムの表示高さコンボボックス変更時"""
        key = self.diagram_height_combo.currentData()
        if key:
            self.app_settings.save_diagram_height_scale(key)
        self._update_diagram_view()

    def _update_diagram_view(self, reset_scroll_pos: bool = False):
        """ダイヤグラムビューの描画内容を更新する"""
        selected_target = self.diagram_line_combo.currentData() or "route"

        route_item = self.route_list_widget.currentItem()
        diagram_item = self.diagram_list_widget.currentItem()

        route_id = route_item.data(Qt.UserRole) if route_item else None
        diagram_id = diagram_item.data(Qt.UserRole) if diagram_item else None

        filter_train_type_ids = None
        filter_operation_ids = None

        if hasattr(self, "radio_filter_type") and self.radio_filter_type.isChecked():
            # チェックされている列車種別IDの集合
            filter_train_type_ids = {
                ttid for ttid, cb in self.type_checkboxes.items() if cb.isChecked()
            }
        elif hasattr(self, "radio_filter_operation") and self.radio_filter_operation.isChecked():
            # 選択されている運用ID
            selected_op = self.filter_op_num_combo.currentData() if hasattr(self, "filter_op_num_combo") else None
            if selected_op == "__ALL__":
                # グループ内の全ての運用ID
                current_og_id = self.filter_op_group_combo.currentData() if hasattr(self, "filter_op_group_combo") else None
                diagram = self.project.diagrams.get(diagram_id, {}) if diagram_id else {}
                og = diagram.get("operation_groups", {}).get(current_og_id, {})
                filter_operation_ids = set(og.get("operations", []))
            elif selected_op:
                filter_operation_ids = {selected_op}
            else:
                filter_operation_ids = set()

        show_track_chart = self.cb_show_track_allocation_chart.isChecked() if hasattr(self, "cb_show_track_allocation_chart") else self.app_settings.load_diagram_show_track_allocation_chart()

        scale_x = self._get_diagram_scale_x()
        scale_y = self._get_diagram_scale_y(selected_target=selected_target, route_id=route_id)

        self.diagram_view.scene.set_scales(scale_x, scale_y)
        self.diagram_header_view.scene.set_scale_x(scale_x)

        filter_direction = self.diagram_direction_combo.currentData() if hasattr(self, "diagram_direction_combo") else "both"
        grid_color = self.app_settings.load_diagram_grid_color()
        show_1min_grid = self.app_settings.load_diagram_show_1min_grid()
        accurate_minor_station_times = (
            self.cb_accurate_minor_station_times.isChecked()
            if hasattr(self, "cb_accurate_minor_station_times")
            else self.app_settings.load_diagram_accurate_minor_station_times()
        )

        self.diagram_header_view.scene.set_grid_color(grid_color)
        self.diagram_station_view.scene.set_grid_color(grid_color)

        stations_data = self.diagram_view.update_diagram(
            self.project, selected_target, route_id, diagram_id,
            filter_train_type_ids=filter_train_type_ids,
            filter_operation_ids=filter_operation_ids,
            show_track_allocation_chart=show_track_chart,
            filter_direction=filter_direction,
            grid_color=grid_color,
            show_1min_grid=show_1min_grid,
            accurate_minor_station_times=accurate_minor_station_times
        )
        self.diagram_header_view.update_header()
        self.diagram_station_view.update_stations(self.project, stations_data)

        # 運行ダイヤグラムの検索ハイライト状態を更新
        if hasattr(self, "diag_search_edit"):
            self._update_diagram_search_state(auto_select_first=False)

        if reset_scroll_pos:
            # 4時0分の縦線（4 * 60 * scale_x px）が表示領域の左端になる位置にスクロール
            scroll_pos = int(4 * 60 * scale_x)
            self.diagram_view.horizontalScrollBar().setValue(scroll_pos)
            self.diagram_header_view.horizontalScrollBar().setValue(scroll_pos)

    def _update_diagram_search_state(self, auto_select_first=False):
        """運行ダイヤグラム検索ボックスの入力状態に基づいてラベル、ボタン状態、ハイライトを更新する"""
        query = self.diag_search_edit.text().strip()
        if not query:
            self.diag_search_label.setText("")
            self.btn_diag_search_prev.setEnabled(False)
            self.btn_diag_search_next.setEnabled(False)
            self.diagram_view.scene.clear_highlight()
            return

        matches = self.diagram_view.scene.get_matching_trains(query)
        total = len(matches)

        if total == 0:
            self.diag_search_label.setText("該当無し")
            self.diag_search_label.setStyleSheet("color: #cc3333;")
            self.btn_diag_search_prev.setEnabled(False)
            self.btn_diag_search_next.setEnabled(False)
            self.diagram_view.scene.clear_highlight()
        else:
            self.btn_diag_search_prev.setEnabled(True)
            self.btn_diag_search_next.setEnabled(True)

            current_highlight = self.diagram_view.scene.current_highlight_train
            if auto_select_first:
                target_train = matches[0]
                self._select_diagram_train(target_train, query)
                current_rank = 1
            else:
                if current_highlight in matches:
                    current_rank = matches.index(current_highlight) + 1
                    # 既に選択中の列車を再ハイライト（更新時）
                    self._select_diagram_train(current_highlight, query, scroll=False)
                else:
                    target_train = matches[0]
                    self._select_diagram_train(target_train, query)
                    current_rank = 1

            self.diag_search_label.setText(f"{current_rank}/{total}")
            self.diag_search_label.setStyleSheet("color: #333333;")

    def _select_diagram_train(self, train_data, query: str, scroll: bool = True):
        """指定した列車をハイライトし、中央にスクロールする"""
        self.diagram_view.scene.highlight_train(train_data, query)
        if scroll and train_data:
            p0 = train_data.get("p0", (0, 0))
            # 横スクロール位置を中心付近に合わせる
            viewport_w = self.diagram_view.viewport().width()
            target_h_val = int(p0[0] - viewport_w / 2)
            self.diagram_view.horizontalScrollBar().setValue(max(0, target_h_val))
            # 縦スクロール位置も合わせる
            viewport_h = self.diagram_view.viewport().height()
            target_v_val = int(p0[1] - viewport_h / 2)
            self.diagram_view.verticalScrollBar().setValue(max(0, target_v_val))

    def _on_diag_search_text_changed(self, text: str):
        """運行ダイヤグラム検索テキスト変更時の処理"""
        self._update_diagram_search_state(auto_select_first=True)

    def _on_diag_search_next_clicked(self):
        """運行ダイヤグラム検索の左移動ボタン（右＝時間進行方向の次へ）クリック時の処理"""
        query = self.diag_search_edit.text().strip()
        if not query:
            return
        matches = self.diagram_view.scene.get_matching_trains(query)
        if not matches:
            return

        current_highlight = self.diagram_view.scene.current_highlight_train
        if current_highlight in matches:
            curr_idx = matches.index(current_highlight)
            target_idx = (curr_idx + 1) % len(matches)
        else:
            target_idx = 0

        target_train = matches[target_idx]
        self._select_diagram_train(target_train, query)
        self.diag_search_label.setText(f"{target_idx + 1}/{len(matches)}")
        self.diag_search_label.setStyleSheet("color: #333333;")

    def _get_op_search_matches(self, query: str) -> list:
        """現在のダイヤの全運用グループから、運用番号・列車番号が query に一致する候補リストを返す"""
        if not query or not self.project:
            return []

        diagram_item = self.diagram_list_widget.currentItem()
        diagram_id = diagram_item.data(Qt.UserRole) if diagram_item else None
        if not diagram_id:
            return []

        diagram = self.project.diagrams.get(diagram_id, {})
        op_groups = diagram.get("operation_groups", {})
        operations = diagram.get("operations", {})
        og_order = diagram.get("operation_groups_order", list(op_groups.keys()))
        diag_lookup = getattr(self.project, "operation_train_lookup", {}).get(diagram_id, {})

        matches = []
        for og_id in og_order:
            og = op_groups.get(og_id)
            if not og:
                continue
            for row_idx, op_id in enumerate(og.get("operations", [])):
                op = operations.get(op_id, {})
                op_num = op.get("operation_number", "")
                if query in op_num:
                    matches.append({
                        "type": "operation",
                        "og_id": og_id,
                        "op_id": op_id,
                        "row_idx": row_idx,
                        "operation_number": op_num,
                    })

                # この運用に紐づく列車を検索
                train_entries = diag_lookup.get(op_id, [])
                matched_trains = []
                for entry in train_entries:
                    route_id = entry["route_id"]
                    direction = entry["direction"]
                    direction_key = "inbound_trains" if direction == "inbound" else "outbound_trains"
                    route = self.project.routes.get(route_id, {})
                    m_train = route.get(direction_key, {}).get(entry["train_id"], {})
                    t_num = m_train.get("train_number", "")
                    if query in t_num:
                        # 発車時刻でソートするために取得
                        tbd = route.get("trains_by_diagram", {}).get(diagram_id, {})
                        d_train = tbd.get(direction_key, {}).get(entry["train_id"], {})
                        stations = d_train.get("stations", {})
                        first_dep = 999999
                        for st_data in stations.values():
                            dep_str = st_data.get("departure") or st_data.get("arrival")
                            if dep_str:
                                m = self.timeline_view.scene._time_to_minutes(dep_str)
                                if m is not None and m < first_dep:
                                    first_dep = m
                        matched_trains.append({
                            "type": "train",
                            "og_id": og_id,
                            "op_id": op_id,
                            "row_idx": row_idx,
                            "route_id": route_id,
                            "direction_key": direction_key,
                            "train_id": entry["train_id"],
                            "train_number": t_num,
                            "first_dep": first_dep,
                        })
                matched_trains.sort(key=lambda x: x["first_dep"])
                matches.extend(matched_trains)

        return matches

    def _clear_op_highlight(self):
        """運用表示エリアの検索ハイライトをすべて解除する"""
        if hasattr(self, "timeline_view") and self.timeline_view.scene:
            self.timeline_view.scene.clear_highlight()
        for op_id, (left_label, op_num, car_count, _item) in getattr(self, "op_list_labels", {}).items():
            left_label.setText(
                f"<b style='font-size: 14px; text-decoration: underline;'>{html.escape(op_num)}</b>"
                f"<br/><span style='font-size: 12px; color: gray;'>({car_count}両)</span>"
            )
        self.current_op_highlight = None
        self.current_op_highlight_query = ""

    def _apply_op_highlight(self, match: dict, query: str, scroll: bool = True):
        """指定した検索結果（運用または列車）をハイライトし、必要に応じてスクロールする"""
        self._clear_op_highlight()
        if not match:
            return

        self.current_op_highlight = match
        self.current_op_highlight_query = query
        op_id = match["op_id"]

        if match["type"] == "operation":
            info = self.op_list_labels.get(op_id)
            if info:
                left_label, op_num, car_count, list_item = info
                escaped_num = html.escape(op_num)
                escaped_query = html.escape(query)
                highlighted_num = escaped_num.replace(
                    escaped_query,
                    f"<span style='background-color: #ffee00;'>{escaped_query}</span>"
                )
                left_label.setText(
                    f"<b style='font-size: 14px; text-decoration: underline;'>{highlighted_num}</b>"
                    f"<br/><span style='font-size: 12px; color: gray;'>({car_count}両)</span>"
                )
                if scroll:
                    self.op_list_widget.scrollToItem(list_item)
                    viewport_h = self.timeline_view.viewport().height()
                    row_y = match.get("row_idx", 0) * 70 + 35
                    self.timeline_view.verticalScrollBar().setValue(max(0, int(row_y - viewport_h / 2)))

        elif match["type"] == "train":
            item = self.timeline_view.scene.highlight_train(
                op_id, match["route_id"], match["direction_key"], match["train_id"], query
            )
            if scroll:
                info = self.op_list_labels.get(op_id)
                if info:
                    self.op_list_widget.scrollToItem(info[3])
                if item:
                    center = item.rect().center()
                    viewport_w = self.timeline_view.viewport().width()
                    viewport_h = self.timeline_view.viewport().height()
                    self.timeline_view.horizontalScrollBar().setValue(max(0, int(center.x() - viewport_w / 2)))
                    self.timeline_view.verticalScrollBar().setValue(max(0, int(center.y() - viewport_h / 2)))

    def _select_op_search_match(self, match: dict, query: str, scroll: bool = True):
        """指定した検索結果を選択し、必要なら運用グループを切り替えてハイライト・スクロールする"""
        if not match:
            return
        og_id = match["og_id"]
        if self.op_group_combo.currentData() != og_id:
            idx = self.op_group_combo.findData(og_id)
            if idx >= 0:
                self.op_group_combo.setCurrentIndex(idx)
        self._apply_op_highlight(match, query, scroll=scroll)

    def _update_op_search_state(self, auto_select_first: bool = False):
        """運用表示エリア検索ボックスの入力状態に基づいてラベル、ボタン状態、ハイライトを更新する"""
        query = self.op_search_edit.text().strip()
        if not query:
            self.op_search_label.setText("")
            self.btn_op_search_prev.setEnabled(False)
            self.btn_op_search_next.setEnabled(False)
            self._clear_op_highlight()
            return

        matches = self._get_op_search_matches(query)
        total = len(matches)

        if total == 0:
            self.op_search_label.setText("該当無し")
            self.op_search_label.setStyleSheet("color: #cc3333;")
            self.btn_op_search_prev.setEnabled(False)
            self.btn_op_search_next.setEnabled(False)
            self._clear_op_highlight()
        else:
            self.btn_op_search_prev.setEnabled(True)
            self.btn_op_search_next.setEnabled(True)

            if auto_select_first:
                # 現在表示中の運用グループ以降で最初の検索結果を優先
                current_og_id = self.op_group_combo.currentData()
                diagram_item = self.diagram_list_widget.currentItem()
                diagram_id = diagram_item.data(Qt.UserRole) if diagram_item else None
                diagram = self.project.diagrams.get(diagram_id, {}) if (self.project and diagram_id) else {}
                op_groups = diagram.get("operation_groups", {})
                og_order = diagram.get("operation_groups_order", list(op_groups.keys()))
                current_og_idx = og_order.index(current_og_id) if current_og_id in og_order else 0

                target_idx = 0
                for i, m in enumerate(matches):
                    m_og_idx = og_order.index(m["og_id"]) if m["og_id"] in og_order else -1
                    if m_og_idx >= current_og_idx:
                        target_idx = i
                        break

                target_match = matches[target_idx]
                self._select_op_search_match(target_match, query, scroll=True)
                current_rank = target_idx + 1
            else:
                if self.current_op_highlight in matches:
                    current_rank = matches.index(self.current_op_highlight) + 1
                    self._select_op_search_match(self.current_op_highlight, query, scroll=False)
                else:
                    target_match = matches[0]
                    self._select_op_search_match(target_match, query, scroll=True)
                    current_rank = 1

            self.op_search_label.setText(f"{current_rank}/{total}")
            self.op_search_label.setStyleSheet("color: #333333;")

    def _on_op_search_text_changed(self, text: str):
        """運用表示エリア検索テキスト変更時の処理"""
        self._update_op_search_state(auto_select_first=True)

    def _on_op_search_next_clicked(self):
        """運用表示エリア検索の次へボタンクリック時の処理"""
        query = self.op_search_edit.text().strip()
        if not query:
            return
        matches = self._get_op_search_matches(query)
        if not matches:
            return

        if self.current_op_highlight in matches:
            curr_idx = matches.index(self.current_op_highlight)
            target_idx = (curr_idx + 1) % len(matches)
        else:
            target_idx = 0

        self._select_op_search_match(matches[target_idx], query, scroll=True)
        self.op_search_label.setText(f"{target_idx + 1}/{len(matches)}")
        self.op_search_label.setStyleSheet("color: #333333;")

    def _on_op_search_prev_clicked(self):
        """運用表示エリア検索の前へボタンクリック時の処理"""
        query = self.op_search_edit.text().strip()
        if not query:
            return
        matches = self._get_op_search_matches(query)
        if not matches:
            return

        if self.current_op_highlight in matches:
            curr_idx = matches.index(self.current_op_highlight)
            target_idx = (curr_idx - 1) % len(matches)
        else:
            target_idx = len(matches) - 1

        self._select_op_search_match(matches[target_idx], query, scroll=True)
        self.op_search_label.setText(f"{target_idx + 1}/{len(matches)}")
        self.op_search_label.setStyleSheet("color: #333333;")

    def _on_diag_search_prev_clicked(self):
        """運行ダイヤグラム検索の右移動ボタン（左＝時間前の列車へ）クリック時の処理"""
        query = self.diag_search_edit.text().strip()
        if not query:
            return
        matches = self.diagram_view.scene.get_matching_trains(query)
        if not matches:
            return

        current_highlight = self.diagram_view.scene.current_highlight_train
        if current_highlight in matches:
            curr_idx = matches.index(current_highlight)
            target_idx = (curr_idx - 1) % len(matches)
        else:
            target_idx = len(matches) - 1

        target_train = matches[target_idx]
        self._select_diagram_train(target_train, query)
        self.diag_search_label.setText(f"{target_idx + 1}/{len(matches)}")
        self.diag_search_label.setStyleSheet("color: #333333;")

    def _get_op_search_matches(self, query: str) -> list:
        """現在のダイヤの全運用グループから、運用番号・列車番号が query に一致する候補リストを返す"""
        if not query or not self.project:
            return []

        diagram_item = self.diagram_list_widget.currentItem()
        diagram_id = diagram_item.data(Qt.UserRole) if diagram_item else None
        if not diagram_id:
            return []

        diagram = self.project.diagrams.get(diagram_id, {})
        op_groups = diagram.get("operation_groups", {})
        operations = diagram.get("operations", {})
        og_order = diagram.get("operation_groups_order", list(op_groups.keys()))
        diag_lookup = getattr(self.project, "operation_train_lookup", {}).get(diagram_id, {})

        matches = []
        for og_id in og_order:
            og = op_groups.get(og_id)
            if not og:
                continue
            for row_idx, op_id in enumerate(og.get("operations", [])):
                op = operations.get(op_id, {})
                op_num = op.get("operation_number", "")
                if query in op_num:
                    matches.append({
                        "type": "operation",
                        "og_id": og_id,
                        "op_id": op_id,
                        "row_idx": row_idx,
                        "operation_number": op_num,
                    })

                # この運用に紐づく列車を検索
                train_entries = diag_lookup.get(op_id, [])
                matched_trains = []
                for entry in train_entries:
                    route_id = entry["route_id"]
                    direction = entry["direction"]
                    direction_key = "inbound_trains" if direction == "inbound" else "outbound_trains"
                    route = self.project.routes.get(route_id, {})
                    m_train = route.get(direction_key, {}).get(entry["train_id"], {})
                    t_num = m_train.get("train_number", "")
                    if query in t_num:
                        # 発車時刻でソートするために取得
                        tbd = route.get("trains_by_diagram", {}).get(diagram_id, {})
                        d_train = tbd.get(direction_key, {}).get(entry["train_id"], {})
                        stations = d_train.get("stations", {})
                        first_dep = 999999
                        for st_data in stations.values():
                            dep_str = st_data.get("departure") or st_data.get("arrival")
                            if dep_str:
                                m = self.timeline_view.scene._time_to_minutes(dep_str)
                                if m is not None and m < first_dep:
                                    first_dep = m
                        matched_trains.append({
                            "type": "train",
                            "og_id": og_id,
                            "op_id": op_id,
                            "row_idx": row_idx,
                            "route_id": route_id,
                            "direction_key": direction_key,
                            "train_id": entry["train_id"],
                            "train_number": t_num,
                            "first_dep": first_dep,
                        })
                matched_trains.sort(key=lambda x: x["first_dep"])
                matches.extend(matched_trains)

        return matches

    def _clear_op_highlight(self):
        """運用表示エリアの検索ハイライトをすべて解除する"""
        if hasattr(self, "timeline_view") and self.timeline_view.scene:
            self.timeline_view.scene.clear_highlight()
        for op_id, (left_label, op_num, car_count, _item) in getattr(self, "op_list_labels", {}).items():
            left_label.setText(
                f"<b style='font-size: 14px; text-decoration: underline;'>{html.escape(op_num)}</b>"
                f"<br/><span style='font-size: 12px; color: gray;'>({car_count}両)</span>"
            )
        self.current_op_highlight = None
        self.current_op_highlight_query = ""

    def _apply_op_highlight(self, match: dict, query: str, scroll: bool = True):
        """指定した検索結果（運用または列車）をハイライトし、必要に応じてスクロールする"""
        self._clear_op_highlight()
        if not match:
            return

        self.current_op_highlight = match
        self.current_op_highlight_query = query
        op_id = match["op_id"]

        if match["type"] == "operation":
            info = self.op_list_labels.get(op_id)
            if info:
                left_label, op_num, car_count, list_item = info
                escaped_num = html.escape(op_num)
                escaped_query = html.escape(query)
                highlighted_num = escaped_num.replace(
                    escaped_query,
                    f"<span style='background-color: #ffee00;'>{escaped_query}</span>"
                )
                left_label.setText(
                    f"<b style='font-size: 14px; text-decoration: underline;'>{highlighted_num}</b>"
                    f"<br/><span style='font-size: 12px; color: gray;'>({car_count}両)</span>"
                )
                if scroll:
                    self.op_list_widget.scrollToItem(list_item)
                    viewport_h = self.timeline_view.viewport().height()
                    row_y = match.get("row_idx", 0) * 70 + 35
                    self.timeline_view.verticalScrollBar().setValue(max(0, int(row_y - viewport_h / 2)))

        elif match["type"] == "train":
            item = self.timeline_view.scene.highlight_train(
                op_id, match["route_id"], match["direction_key"], match["train_id"], query
            )
            if scroll:
                info = self.op_list_labels.get(op_id)
                if info:
                    self.op_list_widget.scrollToItem(info[3])
                if item:
                    center = item.rect().center()
                    viewport_w = self.timeline_view.viewport().width()
                    viewport_h = self.timeline_view.viewport().height()
                    self.timeline_view.horizontalScrollBar().setValue(max(0, int(center.x() - viewport_w / 2)))
                    self.timeline_view.verticalScrollBar().setValue(max(0, int(center.y() - viewport_h / 2)))

    def _select_op_search_match(self, match: dict, query: str, scroll: bool = True):
        """指定した検索結果を選択し、必要なら運用グループを切り替えてハイライト・スクロールする"""
        if not match:
            return
        og_id = match["og_id"]
        if self.op_group_combo.currentData() != og_id:
            idx = self.op_group_combo.findData(og_id)
            if idx >= 0:
                self.op_group_combo.setCurrentIndex(idx)
        self._apply_op_highlight(match, query, scroll=scroll)

    def _update_op_search_state(self, auto_select_first: bool = False):
        """運用表示エリア検索ボックスの入力状態に基づいてラベル、ボタン状態、ハイライトを更新する"""
        query = self.op_search_edit.text().strip()
        if not query:
            self.op_search_label.setText("")
            self.btn_op_search_prev.setEnabled(False)
            self.btn_op_search_next.setEnabled(False)
            self._clear_op_highlight()
            return

        matches = self._get_op_search_matches(query)
        total = len(matches)

        if total == 0:
            self.op_search_label.setText("該当無し")
            self.op_search_label.setStyleSheet("color: #cc3333;")
            self.btn_op_search_prev.setEnabled(False)
            self.btn_op_search_next.setEnabled(False)
            self._clear_op_highlight()
        else:
            self.btn_op_search_prev.setEnabled(True)
            self.btn_op_search_next.setEnabled(True)

            if auto_select_first:
                # 現在表示中の運用グループ以降で最初の検索結果を優先
                current_og_id = self.op_group_combo.currentData()
                diagram_item = self.diagram_list_widget.currentItem()
                diagram_id = diagram_item.data(Qt.UserRole) if diagram_item else None
                diagram = self.project.diagrams.get(diagram_id, {}) if (self.project and diagram_id) else {}
                op_groups = diagram.get("operation_groups", {})
                og_order = diagram.get("operation_groups_order", list(op_groups.keys()))
                current_og_idx = og_order.index(current_og_id) if current_og_id in og_order else 0

                target_idx = 0
                for i, m in enumerate(matches):
                    m_og_idx = og_order.index(m["og_id"]) if m["og_id"] in og_order else -1
                    if m_og_idx >= current_og_idx:
                        target_idx = i
                        break

                target_match = matches[target_idx]
                self._select_op_search_match(target_match, query, scroll=True)
                current_rank = target_idx + 1
            else:
                if self.current_op_highlight in matches:
                    current_rank = matches.index(self.current_op_highlight) + 1
                    self._select_op_search_match(self.current_op_highlight, query, scroll=False)
                else:
                    target_match = matches[0]
                    self._select_op_search_match(target_match, query, scroll=True)
                    current_rank = 1

            self.op_search_label.setText(f"{current_rank}/{total}")
            self.op_search_label.setStyleSheet("color: #333333;")

    def _on_op_search_text_changed(self, text: str):
        """運用表示エリア検索テキスト変更時の処理"""
        self._update_op_search_state(auto_select_first=True)

    def _on_op_search_next_clicked(self):
        """運用表示エリア検索の次へボタンクリック時の処理"""
        query = self.op_search_edit.text().strip()
        if not query:
            return
        matches = self._get_op_search_matches(query)
        if not matches:
            return

        if self.current_op_highlight in matches:
            curr_idx = matches.index(self.current_op_highlight)
            target_idx = (curr_idx + 1) % len(matches)
        else:
            target_idx = 0

        self._select_op_search_match(matches[target_idx], query, scroll=True)
        self.op_search_label.setText(f"{target_idx + 1}/{len(matches)}")
        self.op_search_label.setStyleSheet("color: #333333;")

    def _on_op_search_prev_clicked(self):
        """運用表示エリア検索の前へボタンクリック時の処理"""
        query = self.op_search_edit.text().strip()
        if not query:
            return
        matches = self._get_op_search_matches(query)
        if not matches:
            return

        if self.current_op_highlight in matches:
            curr_idx = matches.index(self.current_op_highlight)
            target_idx = (curr_idx - 1) % len(matches)
        else:
            target_idx = len(matches) - 1

        self._select_op_search_match(matches[target_idx], query, scroll=True)
        self.op_search_label.setText(f"{target_idx + 1}/{len(matches)}")
        self.op_search_label.setStyleSheet("color: #333333;")


# アプリ起動処理
def main():
    app = QApplication(sys.argv)

    # アプリケーションアイコンの設定
    app.setWindowIcon(QIcon(":/assets/app_icon.ico"))

    # UIスタイルの設定
    app.setStyle(QStyleFactory.create("Fusion"))
    file = QFile(":/assets/style.css")
    if file.open(QFile.ReadOnly | QFile.Text):
        stream = QTextStream(file)
        app.setStyleSheet(stream.readAll())

    # コマンドライン引数でファイルパスが指定されている場合はロード、
    # そうでない場合は新規プロジェクトを生成
    filepath = sys.argv[1] if len(sys.argv) > 1 else None
    is_restored_from_backup = False
    if filepath:
        load_target_path = filepath
        dir_name = os.path.dirname(filepath)
        base_name = os.path.basename(filepath)
        autobackup_path = os.path.join(dir_name, f".autobackup__{base_name}")
        if os.path.exists(autobackup_path):
            reply = QMessageBox.question(
                None,
                "バックアップの復元確認",
                "このプロジェクトファイルの自動バックアップが見つかりました。\nバックアップされたデータを復元しますか？",
                QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Ok
            )
            if reply == QMessageBox.StandardButton.Ok:
                load_target_path = autobackup_path
                is_restored_from_backup = True

        try:
            project = load_project(load_target_path)
        except SchemaVersionError:
            project = OptDiaProject()
            filepath = None
            is_restored_from_backup = False
        except Exception:
            QMessageBox.critical(None, "エラー", "このファイルは破損しています")
            project = OptDiaProject()
            filepath = None
            is_restored_from_backup = False
    else:
        project = OptDiaProject()

    window = MainWindow(project, filepath)
    if is_restored_from_backup:
        window.set_modified(True)

    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
