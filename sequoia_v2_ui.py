import csv
import calendar
import threading
import tkinter as tk
from datetime import datetime
from tkinter import filedialog, messagebox, ttk

from akshare_update import update_all_etfs_from_akshare, update_all_stocks_from_akshare, update_stock_from_akshare
from config import AK_REFRESH_START_DATE, COLUMNS, DB_PATH, STOCK_NAMES, STRATEGIES
from database import (
    add_watchlist_symbol,
    create_watchlist_category,
    delete_watchlist_category,
    fetch_watchlist_categories,
    fetch_stock_list,
    fetch_stock_rows,
    fetch_watchlist,
    initialize_database,
    lookup_stock_name,
    remove_watchlist_symbol,
    rename_watchlist_category,
    update_watchlist_category,
)
from indicators import (
    add_moving_averages,
    score_strategy,
    technical_signals,
    volume_ratio_at,
)
from paper_trading import delete_order, get_account_overview, get_profit_calendar, place_order, set_initial_cash


class SequoiaChart(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Sequoia V2 K线行情")
        self.geometry("1680x900")
        self.minsize(1280, 700)
        self.configure(bg="#ffffff")

        self.rows: list[dict[str, object]] = []
        self.display_rows: list[dict[str, object]] = []
        self.hover_index: int | None = None
        self.view_start = 0
        self.view_end = 0
        self.dragging = False
        self.drag_start_x = 0
        self.drag_view_start = 0
        self.drag_view_end = 0
        self.drag_last_shift = 0
        self.updating = False
        self.watchlist_window: tk.Toplevel | None = None
        self.watchlist_tree: ttk.Treeview | None = None
        self.watchlist_category_tree: ttk.Treeview | None = None
        self.watchlist_category_var: tk.StringVar | None = None
        self.watchlist_category_box: ttk.Combobox | None = None
        self.watchlist_new_category_var: tk.StringVar | None = None
        self.refreshing_watchlist_categories = False
        self.sidebar_tree: ttk.Treeview | None = None
        self.stock_list_tree: ttk.Treeview | None = None
        self.current_view = "list"
        self.paper_window: tk.Toplevel | None = None
        self.paper_positions_tree: ttk.Treeview | None = None
        self.paper_orders_tree: ttk.Treeview | None = None
        self.paper_position_profit_tags_ready = False
        self.strategy_canvas: tk.Canvas | None = None
        self.strategy_canvas_window: int | None = None
        self.strategy_content: tk.Frame | None = None
        self.strategy_stock_label: tk.Label | None = None
        self.score_label: tk.Label | None = None
        self.score_detail_label: tk.Label | None = None
        self.signal_detail_label: tk.Label | None = None
        self.paper_summary_label: tk.Label | None = None
        self.metric_name_labels: list[tk.Label] = []
        self.resize_job: str | None = None
        self.last_window_size: tuple[int, int] = (0, 0)
        self.last_header_mode: str | None = None
        self.last_strategy_wraplength = 0
        self.strategy_resize_job: str | None = None
        self.code_label: tk.Label | None = None
        self.date_label: tk.Label | None = None
        self.change_amount_label: tk.Label | None = None
        self.change_percent_label: tk.Label | None = None
        self.sidebar_collapsed = False
        self.sidebar_title_label: tk.Label | None = None
        self.sidebar_add_button: tk.Button | None = None
        self.sidebar_toggle_button: tk.Button | None = None
        self.sidebar_table_frame: tk.Frame | None = None
        self.sidebar_category_var: tk.StringVar | None = None
        self.sidebar_category_box: ttk.Combobox | None = None
        self.stock_score_cache: dict[str, tuple[int, str]] = {}
        self.stock_list_rows: list[dict[str, object]] = []
        self.stock_list_sort_column: str | None = None
        self.stock_list_sort_desc = False
        self.paper_sell_button: tk.Button | None = None
        self.paper_price_entry: tk.Entry | None = None
        self.paper_required_cash_var: tk.StringVar | None = None
        self.paper_required_cash_entry: tk.Entry | None = None

        self.symbol_var = tk.StringVar(value="000823")
        self.strategy_var = tk.StringVar(value=STRATEGIES[0])
        self.score_var = tk.StringVar(value="评分 --")
        self.score_detail_var = tk.StringVar(value="查询后显示策略评分")
        self.signal_detail_var = tk.StringVar(value="进入个股后显示技术信号")
        self.paper_summary_var = tk.StringVar(value="总资产 --\n现金 --\n浮盈 --")
        self.status_var = tk.StringVar(value="准备查询")

        self.price_area: tuple[int, int, int, int] = (0, 0, 0, 0)
        self.volume_area: tuple[int, int, int, int] = (0, 0, 0, 0)

        self._build_layout()
        self._initialize_database_safe()
        self.refresh_sidebar_watchlist()
        self.refresh_paper_summary()
        self.bind("<Configure>", self._on_resize)
        self.after(80, self.show_stock_list)

    def _initialize_database_safe(self) -> None:
        try:
            initialize_database()
        except Exception as exc:
            self.status_var.set(f"数据库初始化受阻，已以只读现有结构继续启动: {exc}")

    def _build_layout(self) -> None:
        self.root_frame = tk.Frame(self, bg="#ffffff")
        self.root_frame.pack(fill=tk.BOTH, expand=True)
        self.root_frame.grid_rowconfigure(0, weight=1)
        self.root_frame.grid_columnconfigure(0, weight=0)
        self.root_frame.grid_columnconfigure(1, weight=1)
        self.root_frame.grid_columnconfigure(2, weight=0)

        self.sidebar = tk.Frame(self.root_frame, width=340, bg="#f8fafc", highlightbackground="#e5e7eb", highlightthickness=1)
        self.sidebar.grid(row=0, column=0, sticky="ns")
        self.sidebar.grid_propagate(False)
        self._build_sidebar()

        main = tk.Frame(self.root_frame, bg="#ffffff")
        main.grid(row=0, column=1, sticky="nsew")

        self.strategy_panel = tk.Frame(self.root_frame, width=300, bg="#f8fafc", highlightbackground="#e5e7eb", highlightthickness=1)
        self.strategy_panel.grid(row=0, column=2, sticky="ns")
        self.strategy_panel.grid_propagate(False)
        self._build_strategy_panel()

        self.header = tk.Frame(main, height=116, bg="#ffffff", highlightbackground="#eeeeee", highlightthickness=1)
        self.header.pack(fill=tk.X)
        self.header.pack_propagate(False)
        self._build_header()

        self.content_frame = tk.Frame(main, bg="#ffffff")
        self.content_frame.pack(fill=tk.BOTH, expand=True)

        self.list_frame = tk.Frame(self.content_frame, bg="#ffffff")
        self._build_stock_list_view()

        self.chart_frame = tk.Frame(self.content_frame, bg="#ffffff")
        self.canvas = tk.Canvas(self.chart_frame, bg="#ffffff", highlightthickness=0, cursor="crosshair")
        self.canvas.pack(fill=tk.BOTH, expand=True)
        self.canvas.bind("<Motion>", self._on_mouse_move)
        self.canvas.bind("<Leave>", self._on_mouse_leave)
        self.canvas.bind("<MouseWheel>", self._on_mouse_wheel)
        self.canvas.bind("<Button-4>", self._on_mouse_wheel)
        self.canvas.bind("<Button-5>", self._on_mouse_wheel)
        self.canvas.bind("<ButtonPress-1>", self._on_drag_start)
        self.canvas.bind("<B1-Motion>", self._on_drag_move)
        self.canvas.bind("<ButtonRelease-1>", self._on_drag_end)

        self.footer = tk.Frame(main, height=28, bg="#ffffff", highlightbackground="#eeeeee", highlightthickness=1)
        self.footer.pack(fill=tk.X)
        self.footer.pack_propagate(False)
        tk.Label(
            self.footer,
            textvariable=self.status_var,
            bg="#ffffff",
            fg="#475569",
            font=("Microsoft YaHei UI", 9),
            anchor="w",
        ).pack(side=tk.LEFT, padx=12, fill=tk.Y)

    def _build_sidebar(self) -> None:
        header = tk.Frame(self.sidebar, bg="#f8fafc")
        header.pack(fill=tk.X, padx=8, pady=(10, 6))
        header.grid_columnconfigure(0, weight=1)
        self.sidebar_title_label = tk.Label(
            header,
            text="自选",
            bg="#f8fafc",
            fg="#111827",
            font=("Microsoft YaHei UI", 11, "bold"),
            anchor="w",
        )
        self.sidebar_title_label.grid(row=0, column=0, sticky="w")
        self.sidebar_add_button = tk.Button(
            header,
            text="+",
            command=self.add_current_to_watchlist,
            bg="#e5e7eb",
            fg="#111827",
            relief=tk.FLAT,
            width=3,
        )
        self.sidebar_add_button.grid(row=0, column=1, padx=(4, 4))
        self.sidebar_toggle_button = tk.Button(
            header,
            text="<",
            command=self.toggle_sidebar,
            bg="#e5e7eb",
            fg="#111827",
            relief=tk.FLAT,
            width=3,
        )
        self.sidebar_toggle_button.grid(row=0, column=2)

        self.sidebar_table_frame = tk.Frame(self.sidebar, bg="#f8fafc")
        self.sidebar_table_frame.pack(fill=tk.BOTH, expand=True, padx=8, pady=(0, 8))
        tree = ttk.Treeview(
            self.sidebar_table_frame,
            columns=("up_count", "down_count", "close", "change_pct"),
            show="tree headings",
            selectmode="browse",
        )
        tree.heading("#0", text="名称")
        tree.heading("up_count", text="⬆")
        tree.heading("down_count", text="⬇")
        tree.heading("close", text="股价")
        tree.heading("change_pct", text="涨跌")
        tree.column("#0", width=174, minwidth=140, anchor=tk.W, stretch=True)
        tree.column("up_count", width=38, minwidth=34, anchor=tk.CENTER, stretch=False)
        tree.column("down_count", width=38, minwidth=34, anchor=tk.CENTER, stretch=False)
        tree.column("close", width=72, minwidth=66, anchor=tk.E, stretch=False)
        tree.column("change_pct", width=82, minwidth=76, anchor=tk.E, stretch=False)
        y_scroll = ttk.Scrollbar(self.sidebar_table_frame, orient=tk.VERTICAL, command=tree.yview)
        tree.configure(yscrollcommand=y_scroll.set)
        tree.grid(row=0, column=0, sticky="nsew")
        y_scroll.grid(row=0, column=1, sticky="ns")
        self.sidebar_table_frame.rowconfigure(0, weight=1)
        self.sidebar_table_frame.columnconfigure(0, weight=1)
        tree.bind("<<TreeviewSelect>>", lambda _event: self.query_selected_sidebar_stock())
        tree.tag_configure("category", foreground="#111827")
        tree.tag_configure("up", foreground="#dc2626")
        tree.tag_configure("down", foreground="#16a34a")
        tree.tag_configure("flat", foreground="#64748b")
        self.sidebar_tree = tree
        self._apply_sidebar_state()

    def toggle_sidebar(self) -> None:
        self.sidebar_collapsed = not self.sidebar_collapsed
        self._apply_sidebar_state()
        self._layout_header_for_width(self.winfo_width())
        if self.display_rows:
            self._draw_chart()

    def _apply_sidebar_state(self) -> None:
        width = 46 if self.sidebar_collapsed else 340
        self.sidebar.configure(width=width)
        self.root_frame.grid_columnconfigure(0, minsize=width)
        if self.sidebar_table_frame is not None:
            if self.sidebar_collapsed:
                self.sidebar_table_frame.pack_forget()
            else:
                self.sidebar_table_frame.pack(fill=tk.BOTH, expand=True, padx=8, pady=(0, 8))
        if self.sidebar_title_label is not None:
            self.sidebar_title_label.configure(text="自" if self.sidebar_collapsed else "自选")
        if self.sidebar_add_button is not None:
            self.sidebar_add_button.grid_remove() if self.sidebar_collapsed else self.sidebar_add_button.grid()
        if self.sidebar_toggle_button is not None:
            self.sidebar_toggle_button.configure(text=">" if self.sidebar_collapsed else "<")

    def _build_stock_list_view(self) -> None:
        toolbar = tk.Frame(self.list_frame, bg="#ffffff")
        toolbar.pack(fill=tk.X, padx=18, pady=(16, 10))
        tk.Label(
            toolbar,
            text="证券列表",
            bg="#ffffff",
            fg="#111827",
            font=("Microsoft YaHei UI", 16, "bold"),
        ).pack(side=tk.LEFT)

        self.stock_search_var = tk.StringVar()
        self.asset_filter_var = tk.StringVar(value="全部")
        search_entry = tk.Entry(
            toolbar,
            textvariable=self.stock_search_var,
            width=24,
            relief=tk.FLAT,
            highlightthickness=1,
            highlightbackground="#dbe3ef",
            highlightcolor="#94a3b8",
            font=("Microsoft YaHei UI", 10),
        )
        search_entry.pack(side=tk.LEFT, padx=(18, 8), ipady=5)
        search_entry.bind("<Return>", lambda _event: self.refresh_stock_list())

        asset_filter = ttk.Combobox(
            toolbar,
            textvariable=self.asset_filter_var,
            values=("全部", "股票", "ETF"),
            state="readonly",
            width=7,
        )
        asset_filter.pack(side=tk.LEFT, padx=(0, 8))
        asset_filter.bind("<<ComboboxSelected>>", lambda _event: self.refresh_stock_list())

        tk.Button(
            toolbar,
            text="搜索",
            command=self.refresh_stock_list,
            bg="#111827",
            fg="#ffffff",
            relief=tk.FLAT,
            padx=14,
            pady=5,
        ).pack(side=tk.LEFT)
        tk.Button(
            toolbar,
            text="刷新",
            command=self.refresh_stock_list,
            bg="#f1f5f9",
            fg="#111827",
            relief=tk.FLAT,
            padx=14,
            pady=5,
        ).pack(side=tk.LEFT, padx=(8, 0))
        tk.Button(
            toolbar,
            text="加自选",
            command=self.add_selected_stock_to_watchlist,
            bg="#f1f5f9",
            fg="#111827",
            relief=tk.FLAT,
            padx=14,
            pady=5,
        ).pack(side=tk.LEFT, padx=(8, 0))
        self.update_all_etf_button = tk.Button(
            toolbar,
            text="更新全部ETF",
            command=self.update_all_etfs,
            bg="#f1f5f9",
            fg="#111827",
            relief=tk.FLAT,
            padx=14,
            pady=5,
        )
        self.update_all_etf_button.pack(side=tk.LEFT, padx=(8, 0))
        self.update_all_stock_button = tk.Button(
            toolbar,
            text="更新全部股票",
            command=self.update_all_stocks,
            bg="#f1f5f9",
            fg="#111827",
            relief=tk.FLAT,
            padx=14,
            pady=5,
        )
        self.update_all_stock_button.pack(side=tk.LEFT, padx=(8, 0))

        table_frame = tk.Frame(self.list_frame, bg="#ffffff")
        table_frame.pack(fill=tk.BOTH, expand=True, padx=18, pady=(0, 16))
        tree = ttk.Treeview(
            table_frame,
            columns=("asset_type", "symbol", "name", "latest_date", "close", "count", "score"),
            show="headings",
            selectmode="browse",
        )
        headings = {
            "asset_type": "类型",
            "symbol": "代码",
            "name": "名称",
            "latest_date": "最新日期",
            "close": "收盘",
            "count": "记录数",
            "score": "评分",
        }
        widths = {
            "asset_type": 70,
            "symbol": 100,
            "name": 160,
            "latest_date": 120,
            "close": 100,
            "count": 100,
            "score": 80,
        }
        for column, text in headings.items():
            tree.heading(column, text=text, command=lambda col=column: self.sort_stock_list_by(col))
            tree.column(column, width=widths[column], anchor=tk.CENTER)
        tree.column("name", anchor=tk.W)

        y_scroll = ttk.Scrollbar(table_frame, orient=tk.VERTICAL, command=tree.yview)
        tree.configure(yscrollcommand=y_scroll.set)
        tree.grid(row=0, column=0, sticky="nsew")
        y_scroll.grid(row=0, column=1, sticky="ns")
        table_frame.rowconfigure(0, weight=1)
        table_frame.columnconfigure(0, weight=1)
        tree.bind("<Double-1>", lambda _event: self.open_selected_stock_from_list())
        tree.bind("<Return>", lambda _event: self.open_selected_stock_from_list())
        self.stock_list_tree = tree

    def _build_strategy_panel(self) -> None:
        container = tk.Frame(self.strategy_panel, bg="#f8fafc")
        container.pack(fill=tk.BOTH, expand=True)

        canvas = tk.Canvas(container, bg="#f8fafc", highlightthickness=0, bd=0)
        scrollbar = ttk.Scrollbar(container, orient=tk.VERTICAL, command=canvas.yview)
        content = tk.Frame(canvas, bg="#f8fafc")
        window_id = canvas.create_window((0, 0), window=content, anchor="nw")
        canvas.configure(yscrollcommand=scrollbar.set)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        content.bind("<Configure>", lambda _event: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", self._on_strategy_panel_resize)

        self.strategy_canvas = canvas
        self.strategy_canvas_window = window_id
        self.strategy_content = content
        panel = content

        tk.Label(
            panel,
            text="策略评分",
            bg="#f8fafc",
            fg="#111827",
            font=("Microsoft YaHei UI", 13, "bold"),
            anchor="w",
        ).pack(fill=tk.X, padx=14, pady=(14, 8))

        self.strategy_stock_label = tk.Label(
            panel,
            text="未选择股票",
            bg="#f8fafc",
            fg="#64748b",
            font=("Microsoft YaHei UI", 10),
            anchor="w",
            justify=tk.LEFT,
        )
        self.strategy_stock_label.pack(fill=tk.X, padx=14, pady=(0, 12))

        tk.Label(
            panel,
            text="策略",
            bg="#f8fafc",
            fg="#64748b",
            font=("Microsoft YaHei UI", 9),
            anchor="w",
        ).pack(fill=tk.X, padx=14)
        strategy_box = ttk.Combobox(
            panel,
            textvariable=self.strategy_var,
            values=STRATEGIES,
            state="readonly",
            width=18,
        )
        strategy_box.pack(fill=tk.X, padx=14, pady=(4, 14))
        strategy_box.bind("<<ComboboxSelected>>", lambda _event: self.update_strategy_score())

        self.score_label = tk.Label(
            panel,
            textvariable=self.score_var,
            bg="#f8fafc",
            fg="#111827",
            font=("Arial", 28, "bold"),
            anchor="w",
        )
        self.score_label.pack(fill=tk.X, padx=14)

        tk.Label(
            panel,
            text="评分说明",
            bg="#f8fafc",
            fg="#64748b",
            font=("Microsoft YaHei UI", 9),
            anchor="w",
        ).pack(fill=tk.X, padx=14, pady=(18, 4))
        self.score_detail_label = tk.Label(
            panel,
            textvariable=self.score_detail_var,
            bg="#f8fafc",
            fg="#334155",
            font=("Microsoft YaHei UI", 10),
            justify=tk.LEFT,
            anchor="nw",
            wraplength=240,
        )
        self.score_detail_label.pack(fill=tk.X, padx=14)

        tk.Label(
            panel,
            text="技术信号",
            bg="#f8fafc",
            fg="#64748b",
            font=("Microsoft YaHei UI", 9),
            anchor="w",
        ).pack(fill=tk.X, padx=14, pady=(12, 4))
        self.signal_detail_label = tk.Label(
            panel,
            textvariable=self.signal_detail_var,
            bg="#f8fafc",
            fg="#334155",
            font=("Microsoft YaHei UI", 10),
            justify=tk.LEFT,
            anchor="nw",
            wraplength=240,
        )
        self.signal_detail_label.pack(fill=tk.X, padx=14)

        tk.Label(
            panel,
            text="模拟交易",
            bg="#f8fafc",
            fg="#64748b",
            font=("Microsoft YaHei UI", 9),
            anchor="w",
        ).pack(fill=tk.X, padx=14, pady=(22, 4))
        self.paper_summary_label = tk.Label(
            panel,
            textvariable=self.paper_summary_var,
            bg="#f8fafc",
            fg="#334155",
            font=("Microsoft YaHei UI", 10),
            justify=tk.LEFT,
            anchor="nw",
            wraplength=240,
        )
        self.paper_summary_label.pack(fill=tk.X, padx=14)
        tk.Button(
            panel,
            text="模拟交易",
            command=self.open_paper_trading_window,
            bg="#111827",
            fg="#ffffff",
            relief=tk.FLAT,
            padx=12,
            pady=6,
        ).pack(fill=tk.X, padx=14, pady=(12, 0))

    def _build_header(self) -> None:
        self.left_info_frame = tk.Frame(self.header, bg="#ffffff")
        self.left_info_frame.grid(row=0, column=0, sticky="w", padx=18, pady=10)
        self.left_info_frame.grid_columnconfigure(0, weight=0, minsize=96)
        self.left_info_frame.grid_columnconfigure(1, weight=0, minsize=126)
        self.left_info_frame.grid_columnconfigure(2, weight=0, minsize=94)

        self.name_label = tk.Label(
            self.left_info_frame,
            text="--",
            bg="#ffffff",
            fg="#111827",
            font=("Microsoft YaHei UI", 15, "bold"),
            anchor="w",
        )
        self.name_label.grid(row=0, column=0, columnspan=3, sticky="ew")

        self.code_label = tk.Label(
            self.left_info_frame,
            text="",
            bg="#ffffff",
            fg="#334155",
            font=("Microsoft YaHei UI", 10),
            anchor="w",
        )
        self.code_label.grid(row=1, column=0, sticky="w", pady=(4, 0))

        self.date_label = tk.Label(
            self.left_info_frame,
            text="",
            bg="#ffffff",
            fg="#334155",
            font=("Microsoft YaHei UI", 10),
            anchor="w",
        )
        self.date_label.grid(row=1, column=1, sticky="w", padx=(10, 0), pady=(4, 0))

        self.price_label = tk.Label(
            self.left_info_frame,
            text="--",
            bg="#ffffff",
            fg="#ff2f1f",
            font=("Arial", 18),
            anchor="w",
        )
        self.price_label.grid(row=2, column=0, sticky="w", pady=(12, 0))

        self.change_amount_label = tk.Label(
            self.left_info_frame,
            text="",
            bg="#ffffff",
            fg="#ff2f1f",
            font=("Arial", 11),
            anchor="e",
        )
        self.change_amount_label.grid(row=2, column=1, sticky="e", padx=(14, 6), pady=(12, 0))

        self.change_percent_label = tk.Label(
            self.left_info_frame,
            text="",
            bg="#ffffff",
            fg="#ff2f1f",
            font=("Arial", 11),
            anchor="e",
        )
        self.change_percent_label.grid(row=2, column=2, sticky="e", pady=(12, 0))

        self.symbol_label = self.date_label
        self.change_label = self.change_percent_label

        self.metrics_frame = tk.Frame(self.header, bg="#ffffff")
        self.metrics_frame.grid(row=0, column=1, sticky="w", padx=24, pady=10)
        self.metric_labels: dict[str, tk.Label] = {}
        metric_names = ["高", "低", "开", "收", "成交量", "成交额", "BIAS6", "BIAS12", "BIAS24"]
        for index, label_text in enumerate(metric_names):
            row = index % 3
            col = index // 3
            name_label = tk.Label(
                self.metrics_frame,
                text=label_text,
                bg="#ffffff",
                fg="#64748b",
                font=("Microsoft YaHei UI", 10),
                anchor="w",
            )
            name_label.grid(row=row, column=col * 2, sticky="w", pady=2)
            self.metric_name_labels.append(name_label)
            value = tk.Label(
                self.metrics_frame,
                text="--",
                bg="#ffffff",
                fg="#111827",
                font=("Arial", 10),
                anchor="e",
            )
            value.grid(row=row, column=col * 2 + 1, sticky="e", padx=(6, 10), pady=2)
            self.metric_labels[label_text] = value
        self._set_metric_column_widths(48, 84)

        self.controls_frame = tk.Frame(self.header, bg="#ffffff")
        self.controls_frame.grid(row=0, column=2, sticky="e", padx=16, pady=10)
        controls = self.controls_frame
        tk.Button(
            controls,
            text="列表",
            command=self.show_stock_list,
            bg="#f1f5f9",
            fg="#111827",
            relief=tk.FLAT,
            padx=14,
            pady=4,
        ).grid(row=0, column=0, padx=(10, 4))
        tk.Button(
            controls,
            text="导出",
            command=self.export_current_rows,
            bg="#f1f5f9",
            fg="#111827",
            relief=tk.FLAT,
            padx=14,
            pady=4,
        ).grid(row=0, column=1, padx=4)
        self.update_button = tk.Button(
            controls,
            text="AK更新",
            command=self.update_from_akshare,
            bg="#f1f5f9",
            fg="#111827",
            relief=tk.FLAT,
            padx=14,
            pady=4,
        )
        self.update_button.grid(row=0, column=2, padx=4)
        tk.Button(
            controls,
            text="加自选",
            command=self.add_current_to_watchlist,
            bg="#f1f5f9",
            fg="#111827",
            relief=tk.FLAT,
            padx=14,
            pady=4,
        ).grid(row=0, column=3, padx=4)
        tk.Button(
            controls,
            text="自选",
            command=self.open_watchlist_window,
            bg="#f1f5f9",
            fg="#111827",
            relief=tk.FLAT,
            padx=14,
            pady=4,
        ).grid(row=0, column=4, padx=4)
        tk.Button(
            controls,
            text="模拟",
            command=self.open_paper_trading_window,
            bg="#f1f5f9",
            fg="#111827",
            relief=tk.FLAT,
            padx=14,
            pady=4,
        ).grid(row=0, column=5, padx=4)

        self.header.columnconfigure(0, weight=1)
        self.header.columnconfigure(1, weight=1)
        self.header.columnconfigure(2, weight=0)
        self._layout_header_for_width(self.winfo_width())

    def _add_control(
        self,
        parent: tk.Frame,
        label: str,
        variable: tk.StringVar,
        column: int,
        width: int,
    ) -> None:
        offset = column * 2
        tk.Label(parent, text=label, bg="#ffffff", fg="#64748b", font=("Microsoft YaHei UI", 9)).grid(
            row=0, column=offset, padx=(0, 4)
        )
        entry = tk.Entry(
            parent,
            textvariable=variable,
            width=width,
            relief=tk.FLAT,
            highlightthickness=1,
            highlightbackground="#dbe3ef",
            highlightcolor="#94a3b8",
            font=("Consolas", 10),
        )
        entry.grid(row=0, column=offset + 1, padx=(0, 8), ipady=4)
        entry.bind("<Return>", lambda _event: self.query_data())

    def _layout_header_for_width(self, width: int) -> None:
        if not hasattr(self, "left_info_frame"):
            return

        sidebar_width = 46 if self.sidebar_collapsed else 240 if width < 980 else 340
        strategy_width = 240 if width < 980 else 300
        content_width = max(720, width - sidebar_width - strategy_width)
        header_mode = "compact" if content_width < 900 else "medium" if content_width < 1300 else "wide"
        if (
            header_mode == self.last_header_mode
            and int(self.sidebar.cget("width")) == sidebar_width
            and int(self.strategy_panel.cget("width")) == strategy_width
        ):
            return
        self.last_header_mode = header_mode

        self.sidebar.configure(width=sidebar_width)
        self.strategy_panel.configure(width=strategy_width)
        self.root_frame.grid_columnconfigure(0, minsize=sidebar_width)
        self.root_frame.grid_columnconfigure(2, minsize=strategy_width)
        self._update_strategy_wraplength(strategy_width - 28)

        self.left_info_frame.grid_forget()
        self.metrics_frame.grid_forget()
        self.controls_frame.grid_forget()
        self.header.columnconfigure(0, weight=0)
        self.header.columnconfigure(1, weight=0)
        self.header.columnconfigure(2, weight=0)

        if header_mode == "compact":
            self.header.configure(height=192)
            self.left_info_frame.grid(row=0, column=0, columnspan=2, sticky="ew", padx=12, pady=(8, 2))
            self.metrics_frame.grid(row=1, column=0, sticky="ew", padx=12, pady=(2, 4))
            self.controls_frame.grid(row=2, column=0, columnspan=2, sticky="ew", padx=12, pady=(2, 8))
            self.header.columnconfigure(0, weight=1)
            self.header.columnconfigure(1, weight=1)
            self.name_label.configure(font=("Microsoft YaHei UI", 13, "bold"))
            self.code_label.configure(font=("Microsoft YaHei UI", 9))
            self.date_label.configure(font=("Microsoft YaHei UI", 9))
            self.price_label.configure(font=("Arial", 16))
            self.change_amount_label.configure(font=("Arial", 10))
            self.change_percent_label.configure(font=("Arial", 10))
            for label in self.metric_name_labels:
                label.configure(font=("Microsoft YaHei UI", 9))
            for value in self.metric_labels.values():
                value.configure(font=("Arial", 9))
            self._set_header_info_widths(86, 116, 88)
            self._set_metric_column_widths(46, 90)
        elif header_mode == "medium":
            self.header.configure(height=156)
            self.left_info_frame.grid(row=0, column=0, sticky="w", padx=12, pady=(8, 2))
            self.metrics_frame.grid(row=0, column=1, sticky="ew", padx=12, pady=(8, 2))
            self.controls_frame.grid(row=1, column=0, columnspan=3, sticky="ew", padx=12, pady=(2, 8))
            self.header.columnconfigure(0, weight=1)
            self.header.columnconfigure(1, weight=1)
            self.name_label.configure(font=("Microsoft YaHei UI", 14, "bold"))
            self.code_label.configure(font=("Microsoft YaHei UI", 9))
            self.date_label.configure(font=("Microsoft YaHei UI", 9))
            self.price_label.configure(font=("Arial", 17))
            self.change_amount_label.configure(font=("Arial", 10))
            self.change_percent_label.configure(font=("Arial", 10))
            for label in self.metric_name_labels:
                label.configure(font=("Microsoft YaHei UI", 9))
            for value in self.metric_labels.values():
                value.configure(font=("Arial", 10))
            self._set_header_info_widths(92, 122, 94)
            self._set_metric_column_widths(50, 100)
        else:
            self.header.configure(height=148)
            self.left_info_frame.grid(row=0, column=0, sticky="w", padx=18, pady=(10, 2))
            self.metrics_frame.grid(row=0, column=1, sticky="ew", padx=18, pady=(10, 2))
            self.controls_frame.grid(row=1, column=0, columnspan=3, sticky="e", padx=16, pady=(2, 10))
            self.header.columnconfigure(0, weight=1)
            self.header.columnconfigure(1, weight=3)
            self.name_label.configure(font=("Microsoft YaHei UI", 15, "bold"))
            self.code_label.configure(font=("Microsoft YaHei UI", 10))
            self.date_label.configure(font=("Microsoft YaHei UI", 10))
            self.price_label.configure(font=("Arial", 18))
            self.change_amount_label.configure(font=("Arial", 11))
            self.change_percent_label.configure(font=("Arial", 11))
            for label in self.metric_name_labels:
                label.configure(font=("Microsoft YaHei UI", 10))
            for value in self.metric_labels.values():
                value.configure(font=("Arial", 10))
            self._set_header_info_widths(96, 126, 100)
            self._set_metric_column_widths(52, 118)

    def _set_header_info_widths(self, code_width: int, date_width: int, pct_width: int) -> None:
        self.left_info_frame.grid_columnconfigure(0, minsize=code_width)
        self.left_info_frame.grid_columnconfigure(1, minsize=date_width)
        self.left_info_frame.grid_columnconfigure(2, minsize=pct_width)

    def _set_metric_column_widths(self, name_width: int, value_width: int) -> None:
        for group in range(3):
            self.metrics_frame.grid_columnconfigure(group * 2, minsize=name_width, weight=0)
            self.metrics_frame.grid_columnconfigure(group * 2 + 1, minsize=value_width, weight=0)

    def _on_strategy_panel_resize(self, event: tk.Event) -> None:
        if self.strategy_canvas is None or self.strategy_canvas_window is None:
            return
        self.strategy_canvas.itemconfigure(self.strategy_canvas_window, width=event.width)
        if self.strategy_resize_job is not None:
            self.after_cancel(self.strategy_resize_job)
        self.strategy_resize_job = self.after(120, lambda width=event.width: self._handle_strategy_resize(width))

    def _handle_strategy_resize(self, width: int) -> None:
        self.strategy_resize_job = None
        self._update_strategy_wraplength(width - 28)

    def _update_strategy_wraplength(self, width: int) -> None:
        wraplength = max(140, width)
        if abs(wraplength - self.last_strategy_wraplength) < 12:
            return
        self.last_strategy_wraplength = wraplength
        for label in (
            self.strategy_stock_label,
            self.score_detail_label,
            self.signal_detail_label,
            self.paper_summary_label,
        ):
            if label is not None:
                label.configure(wraplength=wraplength)

    def update_from_akshare(self) -> None:
        if self.updating:
            return

        symbol = self._ak_update_symbol()
        if not symbol:
            messagebox.showinfo("缺少代码", "请先在证券列表搜索框输入 6 位代码，或进入某只证券的K线图")
            return

        self.updating = True
        self._set_update_buttons_state(tk.DISABLED)
        self.status_var.set(f"正在使用 AKShare 从 {AK_REFRESH_START_DATE} 重刷 {symbol} ...")

        worker = threading.Thread(target=self._akshare_update_worker, args=(symbol,), daemon=True)
        worker.start()

    def _ak_update_symbol(self) -> str:
        if self.current_view == "list":
            keyword = self.stock_search_var.get().strip() if hasattr(self, "stock_search_var") else ""
            if keyword.isdigit() and len(keyword) <= 6:
                return keyword.zfill(6)
        return self.symbol_var.get().strip().zfill(6)

    def update_all_etfs(self) -> None:
        if self.updating:
            return

        self.updating = True
        self._set_update_buttons_state(tk.DISABLED)
        self.status_var.set(f"正在使用 AKShare 从 {AK_REFRESH_START_DATE} 批量更新全部ETF ...")

        worker = threading.Thread(target=self._update_all_etfs_worker, daemon=True)
        worker.start()

    def update_all_stocks(self) -> None:
        if self.updating:
            return

        self.updating = True
        self._set_update_buttons_state(tk.DISABLED)
        self.status_var.set(f"正在使用 AKShare 从 {AK_REFRESH_START_DATE} 批量更新全部股票 ...")

        worker = threading.Thread(target=self._update_all_stocks_worker, daemon=True)
        worker.start()

    def _update_all_etfs_worker(self) -> None:
        try:
            def progress(index: int, total: int, symbol: str, name: str) -> None:
                self.after(0, lambda: self.status_var.set(f"ETF更新进度 {index}/{total}: {symbol} {name}"))

            result = update_all_etfs_from_akshare(progress)
            self.after(0, lambda: self._finish_all_etfs_update(result))
        except ModuleNotFoundError as exc:
            if exc.name == "akshare":
                message = "未安装 akshare，请先运行 pip install akshare"
            else:
                message = str(exc)
            self.after(0, lambda: self._fail_akshare_update(message))
        except Exception as exc:
            self.after(0, lambda: self._fail_akshare_update(str(exc)))

    def _update_all_stocks_worker(self) -> None:
        try:
            def progress(index: int, total: int, symbol: str, name: str) -> None:
                self.after(0, lambda: self.status_var.set(f"股票更新进度 {index}/{total}: {symbol} {name}"))

            result = update_all_stocks_from_akshare(progress)
            self.after(0, lambda: self._finish_all_stocks_update(result))
        except ModuleNotFoundError as exc:
            if exc.name == "akshare":
                message = "未安装 akshare，请先运行 pip install akshare"
            else:
                message = str(exc)
            self.after(0, lambda: self._fail_akshare_update(message))
        except Exception as exc:
            self.after(0, lambda: self._fail_akshare_update(str(exc)))

    def _finish_all_etfs_update(self, result: dict[str, object]) -> None:
        self.updating = False
        self._set_update_buttons_state(tk.NORMAL)
        self.asset_filter_var.set("ETF")
        self.refresh_stock_list()
        self.status_var.set(
            f"全部ETF更新完成: 成功 {result['success_count']}/{result['total']}，"
            f"写入 {result['row_count']} 行，失败 {result['failed_count']}"
        )

    def _finish_all_stocks_update(self, result: dict[str, object]) -> None:
        self.updating = False
        self._set_update_buttons_state(tk.NORMAL)
        self.asset_filter_var.set("股票")
        self.refresh_stock_list()
        self.status_var.set(
            f"全部股票更新完成: 成功 {result['success_count']}/{result['total']}，"
            f"写入 {result['row_count']} 行，失败 {result['failed_count']}"
        )

    def _set_update_buttons_state(self, state: str) -> None:
        self.update_button.configure(state=state, text="更新中..." if state == tk.DISABLED else "AK更新")
        if hasattr(self, "update_all_etf_button"):
            self.update_all_etf_button.configure(state=state, text="更新中..." if state == tk.DISABLED else "更新全部ETF")
        if hasattr(self, "update_all_stock_button"):
            self.update_all_stock_button.configure(state=state, text="更新中..." if state == tk.DISABLED else "更新全部股票")

    def _akshare_update_worker(self, symbol: str) -> None:
        try:
            result = update_stock_from_akshare(symbol)
            name_count = int(result["stock_name_count"])
            row_count = int(result["row_count"])
            if row_count:
                message = f"名称更新 {name_count} 条，行情写入 {row_count} 行"
            else:
                message = f"名称更新 {name_count} 条，没有新行情"
            self.after(0, lambda: self._finish_akshare_update(symbol, row_count, message))
        except ModuleNotFoundError as exc:
            if exc.name == "akshare":
                message = "未安装 akshare，请先运行 pip install akshare"
            else:
                message = str(exc)
            self.after(0, lambda: self._fail_akshare_update(message))
        except Exception as exc:
            self.after(0, lambda: self._fail_akshare_update(str(exc)))

    def add_current_to_watchlist(self) -> None:
        symbol = self.symbol_var.get().strip()
        if not symbol:
            messagebox.showinfo("缺少代码", "请先输入股票代码")
            return

        self._ensure_stock_name()
        try:
            add_watchlist_symbol(symbol)
            self.status_var.set(f"已加入自选: {self._stock_display_name(symbol)} {symbol.zfill(6)}")
            self.refresh_watchlist_window()
            self.refresh_sidebar_watchlist()
        except Exception as exc:
            messagebox.showerror("加入自选失败", str(exc))

    def open_watchlist_window(self) -> None:
        if self.watchlist_window is not None and self.watchlist_window.winfo_exists():
            self.watchlist_window.lift()
            self.refresh_watchlist_window()
            return

        window = tk.Toplevel(self)
        window.title("自选股")
        window.geometry("1080x560")
        window.minsize(980, 460)
        window.configure(bg="#ffffff")
        window.protocol("WM_DELETE_WINDOW", self._close_watchlist_window)
        self.watchlist_window = window

        toolbar = tk.Frame(window, bg="#ffffff")
        toolbar.pack(fill=tk.X, padx=12, pady=(12, 8))
        tk.Button(
            toolbar,
            text="查询选中",
            command=self.query_selected_watchlist_stock,
            bg="#111827",
            fg="#ffffff",
            relief=tk.FLAT,
            padx=12,
            pady=5,
        ).pack(side=tk.LEFT)
        tk.Button(
            toolbar,
            text="删除选中",
            command=self.remove_selected_watchlist_stock,
            bg="#f1f5f9",
            fg="#111827",
            relief=tk.FLAT,
            padx=12,
            pady=5,
        ).pack(side=tk.LEFT, padx=(8, 0))
        tk.Button(
            toolbar,
            text="刷新",
            command=self.refresh_watchlist_window,
            bg="#f1f5f9",
            fg="#111827",
            relief=tk.FLAT,
            padx=12,
            pady=5,
        ).pack(side=tk.LEFT, padx=(8, 0))
        self.watchlist_new_category_var = tk.StringVar()
        tk.Entry(
            toolbar,
            textvariable=self.watchlist_new_category_var,
            width=14,
            relief=tk.FLAT,
            highlightthickness=1,
            highlightbackground="#dbe3ef",
            highlightcolor="#94a3b8",
            font=("Microsoft YaHei UI", 10),
        ).pack(side=tk.LEFT, padx=(16, 6), ipady=4)
        tk.Button(
            toolbar,
            text="新建分类",
            command=self.create_watchlist_category_from_input,
            bg="#f1f5f9",
            fg="#111827",
            relief=tk.FLAT,
            padx=12,
            pady=5,
        ).pack(side=tk.LEFT, padx=(0, 0))
        tk.Button(
            toolbar,
            text="删除分类",
            command=self.delete_selected_watchlist_category,
            bg="#f1f5f9",
            fg="#111827",
            relief=tk.FLAT,
            padx=12,
            pady=5,
        ).pack(side=tk.LEFT, padx=(8, 0))
        tk.Button(
            toolbar,
            text="重命名分类",
            command=self.rename_selected_watchlist_category,
            bg="#f1f5f9",
            fg="#111827",
            relief=tk.FLAT,
            padx=12,
            pady=5,
        ).pack(side=tk.LEFT, padx=(8, 0))
        self.watchlist_category_var = tk.StringVar(value="默认")
        self.watchlist_category_box = ttk.Combobox(toolbar, textvariable=self.watchlist_category_var, width=12, state="readonly")
        self.watchlist_category_box.pack(side=tk.LEFT, padx=(16, 6))
        tk.Button(
            toolbar,
            text="移动到分类",
            command=self.set_selected_watchlist_category,
            bg="#f1f5f9",
            fg="#111827",
            relief=tk.FLAT,
            padx=12,
            pady=5,
        ).pack(side=tk.LEFT, padx=(6, 0))

        body = tk.Frame(window, bg="#ffffff")
        body.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 12))
        body.grid_columnconfigure(0, weight=0, minsize=180)
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(0, weight=1)

        category_frame = tk.Frame(body, bg="#ffffff")
        category_frame.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        tk.Label(category_frame, text="分类", bg="#ffffff", fg="#111827", font=("Microsoft YaHei UI", 11, "bold")).pack(anchor="w")
        category_tree = ttk.Treeview(category_frame, columns=("name", "count"), show="headings", selectmode="browse")
        category_tree.heading("name", text="分类")
        category_tree.heading("count", text="数量")
        category_tree.column("name", width=110, anchor=tk.W)
        category_tree.column("count", width=50, anchor=tk.E)
        category_tree.pack(fill=tk.BOTH, expand=True, pady=(8, 0))
        category_tree.bind("<<TreeviewSelect>>", self._on_watchlist_category_select)
        self.watchlist_category_tree = category_tree

        table_frame = tk.Frame(body, bg="#ffffff")
        table_frame.grid(row=0, column=1, sticky="nsew")
        tree = ttk.Treeview(table_frame, columns=("symbol", "name", "close", "change_pct", "added_at"), show="headings")
        tree.heading("symbol", text="代码")
        tree.heading("name", text="名称")
        tree.heading("close", text="股价")
        tree.heading("change_pct", text="当日涨跌")
        tree.heading("added_at", text="加入时间")
        tree.column("symbol", width=90, anchor=tk.CENTER)
        tree.column("name", width=140, anchor=tk.W)
        tree.column("close", width=80, anchor=tk.E)
        tree.column("change_pct", width=90, anchor=tk.E)
        tree.column("added_at", width=180, anchor=tk.CENTER)
        y_scroll = ttk.Scrollbar(table_frame, orient=tk.VERTICAL, command=tree.yview)
        tree.configure(yscrollcommand=y_scroll.set)
        tree.grid(row=0, column=0, sticky="nsew")
        y_scroll.grid(row=0, column=1, sticky="ns")
        table_frame.rowconfigure(0, weight=1)
        table_frame.columnconfigure(0, weight=1)

        tree.bind("<Double-1>", lambda _event: self.query_selected_watchlist_stock())
        tree.bind("<<TreeviewSelect>>", lambda _event: self._sync_watchlist_category_input())
        self.watchlist_tree = tree
        self.refresh_watchlist_categories_view()
        self.refresh_watchlist_window()

    def refresh_watchlist_window(self) -> None:
        if self.watchlist_tree is None:
            return
        if self.watchlist_window is None or not self.watchlist_window.winfo_exists():
            return

        selected_category = self._selected_watchlist_category()
        self.watchlist_tree.delete(*self.watchlist_tree.get_children())
        for row in self._load_watchlist_rows(selected_category):
            change_pct = row["change_pct"]
            self.watchlist_tree.insert(
                "",
                tk.END,
                values=(
                    row["symbol"],
                    row["name"],
                    self._fmt_price(row["close"]) if row["close"] is not None else "",
                    f"{float(change_pct):+.2f}%" if change_pct is not None else "",
                    row["added_at"],
                ),
            )

    def refresh_watchlist_categories_view(self) -> None:
        if self.watchlist_category_tree is None:
            return
        self.refreshing_watchlist_categories = True
        selected = self._selected_watchlist_category()
        rows = self._load_watchlist_rows()
        counts: dict[str, int] = {"全部": len(rows)}
        for row in rows:
            category = str(row["category"])
            counts[category] = counts.get(category, 0) + 1
        for category in fetch_watchlist_categories():
            counts.setdefault(category, 0)

        self.watchlist_category_tree.delete(*self.watchlist_category_tree.get_children())
        selected_item = ""
        for category, count in counts.items():
            item = self.watchlist_category_tree.insert("", tk.END, values=(category, count))
            if category == selected:
                selected_item = item
        if selected_item:
            self.watchlist_category_tree.selection_set(selected_item)
            self.watchlist_category_tree.focus(selected_item)
        elif self.watchlist_category_tree.get_children():
            first = self.watchlist_category_tree.get_children()[0]
            self.watchlist_category_tree.selection_set(first)
            self.watchlist_category_tree.focus(first)

        if self.watchlist_category_box is not None:
            self.watchlist_category_box.configure(values=fetch_watchlist_categories())
        self.refreshing_watchlist_categories = False

    def refresh_watchlist_all(self) -> None:
        self.refresh_watchlist_categories_view()
        self.refresh_watchlist_window()

    def _watchlist_change_counts(self, rows: list[dict[str, object]]) -> tuple[int, int]:
        up_count = 0
        down_count = 0
        for row in rows:
            change_pct = row.get("change_pct")
            if change_pct is None:
                continue
            value = float(change_pct)
            if value > 0:
                up_count += 1
            elif value < 0:
                down_count += 1
        return up_count, down_count

    def refresh_sidebar_watchlist(self) -> None:
        if self.sidebar_tree is None:
            return

        current_symbol = self.symbol_var.get().strip().zfill(6)
        open_categories = {
            str(self.sidebar_tree.item(item, "text")).split("  ")[0]
            for item in self.sidebar_tree.get_children("")
            if self.sidebar_tree.item(item, "open")
        }
        self.sidebar_tree.delete(*self.sidebar_tree.get_children())
        rows = self._load_watchlist_rows()
        grouped: dict[str, list[dict[str, object]]] = {}
        for row in rows:
            grouped.setdefault(str(row["category"]), []).append(row)

        categories = fetch_watchlist_categories()
        for category in categories:
            items = grouped.get(category, [])
            up_count, down_count = self._watchlist_change_counts(items)
            parent = self.sidebar_tree.insert(
                "",
                tk.END,
                text=f"{category}  ({len(items)})",
                values=(f"⬆{up_count}", f"⬇{down_count}", "", ""),
                open=(category in open_categories or category == "默认"),
                tags=("category",),
            )
            for row in items:
                change_pct = row["change_pct"]
                tag = "up" if change_pct is not None and float(change_pct) > 0 else "down" if change_pct is not None and float(change_pct) < 0 else "flat"
                item_id = self.sidebar_tree.insert(
                    parent,
                    tk.END,
                    text=f"{row['name']} {row['symbol']}",
                    values=(
                        "",
                        "",
                        self._fmt_price(row["close"]) if row["close"] is not None else "--",
                        f"{float(change_pct):+.2f}%" if change_pct is not None else "--",
                    ),
                    tags=(tag,),
                )
                if row["symbol"] == current_symbol:
                    self.sidebar_tree.selection_set(item_id)
                    self.sidebar_tree.focus(item_id)

        extra_categories = [category for category in grouped if category not in categories]
        for category in extra_categories:
            items = grouped.get(category, [])
            up_count, down_count = self._watchlist_change_counts(items)
            parent = self.sidebar_tree.insert(
                "",
                tk.END,
                text=f"{category}  ({len(items)})",
                values=(f"⬆{up_count}", f"⬇{down_count}", "", ""),
                open=(category in open_categories),
                tags=("category",),
            )
            for row in items:
                change_pct = row["change_pct"]
                tag = "up" if change_pct is not None and float(change_pct) > 0 else "down" if change_pct is not None and float(change_pct) < 0 else "flat"
                item_id = self.sidebar_tree.insert(
                    parent,
                    tk.END,
                    text=f"{row['name']} {row['symbol']}",
                    values=(
                        "",
                        "",
                        self._fmt_price(row["close"]) if row["close"] is not None else "--",
                        f"{float(change_pct):+.2f}%" if change_pct is not None else "--",
                    ),
                    tags=(tag,),
                )
                if row["symbol"] == current_symbol:
                    self.sidebar_tree.selection_set(item_id)
                    self.sidebar_tree.focus(item_id)

    def show_stock_list(self) -> None:
        self.current_view = "list"
        self.chart_frame.pack_forget()
        self.list_frame.pack(fill=tk.BOTH, expand=True)
        self.refresh_stock_list()
        self.status_var.set("证券列表：双击股票或ETF进入K线图")

    def show_chart_view(self) -> None:
        self.current_view = "chart"
        self.list_frame.pack_forget()
        self.chart_frame.pack(fill=tk.BOTH, expand=True)
        self.update_idletasks()

    def refresh_stock_list(self) -> None:
        if self.stock_list_tree is None:
            return

        self.stock_list_rows = []
        for row in self._load_stock_list_rows(self.stock_search_var.get().strip()):
            row_data = dict(row)
            row_data["score"] = self._stock_score_text(str(row["symbol"]), int(row["count"]))
            self.stock_list_rows.append(row_data)
        self._apply_stock_list_sort()
        self._render_stock_list_rows()

    def _render_stock_list_rows(self) -> None:
        if self.stock_list_tree is None:
            return
        self.stock_list_tree.delete(*self.stock_list_tree.get_children())
        for row in self.stock_list_rows:
            self.stock_list_tree.insert(
                "",
                tk.END,
                values=(
                    row["asset_type_label"],
                    row["symbol"],
                    row["name"],
                    row["latest_date"],
                    self._fmt_price(row["close"]) if row["close"] is not None else "",
                    row["count"],
                    row["score"],
                ),
            )

    def _load_stock_list_rows(self, keyword: str = "") -> list[dict[str, object]]:
        asset_map = {"全部": "all", "股票": "stock", "ETF": "etf"}
        return fetch_stock_list(keyword, asset_map.get(self.asset_filter_var.get(), "all"))

    def sort_stock_list_by(self, column: str) -> None:
        if self.stock_list_sort_column == column:
            self.stock_list_sort_desc = not self.stock_list_sort_desc
        else:
            self.stock_list_sort_column = column
            self.stock_list_sort_desc = True
        self._apply_stock_list_sort()
        self._render_stock_list_rows()

    def _apply_stock_list_sort(self) -> None:
        column = self.stock_list_sort_column
        if not column:
            return
        self.stock_list_rows.sort(key=lambda row: self._stock_list_sort_key(row, column), reverse=self.stock_list_sort_desc)

    def _stock_list_sort_key(self, row: dict[str, object], column: str) -> object:
        if column == "asset_type":
            return str(row.get("asset_type_label") or "")
        if column in {"symbol", "name", "latest_date"}:
            return str(row.get(column) or "")
        if column in {"close", "count"}:
            value = row.get(column)
            return float(value) if value is not None else float("-inf")
        if column == "score":
            value = row.get("score")
            return float(value) if value not in (None, "") else float("-inf")
        return str(row.get(column) or "")

    def _stock_score_text(self, symbol: str, row_count: int) -> str:
        cached = self.stock_score_cache.get(symbol)
        if cached is not None and cached[0] == row_count:
            return cached[1]
        try:
            rows = fetch_stock_rows(symbol)
            add_moving_averages(rows)
            score, _details = score_strategy(rows, "综合评分")
            score_text = f"{score:.0f}"
        except Exception:
            score_text = ""
        self.stock_score_cache[symbol] = (row_count, score_text)
        return score_text

    def open_selected_stock_from_list(self) -> None:
        if self.stock_list_tree is None:
            return
        selection = self.stock_list_tree.selection()
        if not selection:
            return
        values = self.stock_list_tree.item(selection[0], "values")
        if not values:
            return
        self.symbol_var.set(str(values[1]))
        self.query_data()

    def add_selected_stock_to_watchlist(self) -> None:
        if self.stock_list_tree is None:
            return
        selection = self.stock_list_tree.selection()
        if not selection:
            messagebox.showinfo("未选择证券", "请先在证券列表中选择一只股票或ETF")
            return
        values = self.stock_list_tree.item(selection[0], "values")
        if not values:
            return

        symbol = str(values[1]).zfill(6)
        name = str(values[2]) if len(values) > 2 else self._stock_display_name(symbol)
        try:
            add_watchlist_symbol(symbol)
            self.refresh_sidebar_watchlist()
            if self.watchlist_window is not None and self.watchlist_window.winfo_exists():
                self.refresh_watchlist_all()
            self.status_var.set(f"已加入自选: {name} {symbol}")
        except Exception as exc:
            messagebox.showerror("加入自选失败", str(exc))

    def _load_watchlist_rows(self, category: str | None = None) -> list[dict[str, object]]:
        return fetch_watchlist(category)

    def query_selected_watchlist_stock(self) -> None:
        symbol = self._selected_watchlist_symbol()
        if not symbol:
            return
        self.symbol_var.set(symbol)
        self.query_data()

    def query_selected_sidebar_stock(self) -> None:
        if self.sidebar_tree is None:
            return
        selection = self.sidebar_tree.selection()
        if not selection:
            return
        item_id = selection[0]
        if not self.sidebar_tree.parent(item_id):
            return
        text = str(self.sidebar_tree.item(item_id, "text"))
        symbol = text.split()[-1]
        if symbol == self.symbol_var.get().strip().zfill(6):
            return
        self.symbol_var.set(symbol)
        self.query_data()

    def remove_selected_watchlist_stock(self) -> None:
        symbol = self._selected_watchlist_symbol()
        if not symbol:
            return

        remove_watchlist_symbol(symbol)
        self.status_var.set(f"已从自选删除: {symbol}")
        self.refresh_watchlist_all()
        self.refresh_sidebar_watchlist()

    def set_selected_watchlist_category(self) -> None:
        symbol = self._selected_watchlist_symbol()
        if not symbol or self.watchlist_category_var is None:
            return
        category = self.watchlist_category_var.get().strip() or "默认"
        update_watchlist_category(symbol, category)
        if self.watchlist_category_box is not None:
            self.watchlist_category_box.configure(values=fetch_watchlist_categories())
        self.refresh_watchlist_all()
        self.refresh_sidebar_watchlist()
        self.status_var.set(f"已设置自选分类: {symbol} -> {category}")

    def _sync_watchlist_category_input(self) -> None:
        if self.watchlist_tree is None or self.watchlist_category_var is None:
            return
        selection = self.watchlist_tree.selection()
        if not selection:
            return
        values = self.watchlist_tree.item(selection[0], "values")
        if values:
            selected_category = self._selected_watchlist_category()
            if selected_category and selected_category != "全部":
                self.watchlist_category_var.set(selected_category)

    def create_watchlist_category_from_input(self) -> None:
        if self.watchlist_new_category_var is None:
            return
        category = self.watchlist_new_category_var.get().strip()
        try:
            create_watchlist_category(category)
            self.watchlist_new_category_var.set("")
            self.refresh_watchlist_all()
            self.refresh_sidebar_watchlist()
            self.status_var.set(f"已创建自选分类: {category}")
        except Exception as exc:
            messagebox.showerror("创建分类失败", str(exc))

    def rename_selected_watchlist_category(self) -> None:
        old_name = self._selected_watchlist_category()
        if not old_name or old_name == "全部":
            return
        if self.watchlist_new_category_var is None:
            return
        new_name = self.watchlist_new_category_var.get().strip()
        try:
            rename_watchlist_category(old_name or "", new_name)
            self.watchlist_new_category_var.set("")
            self.refresh_watchlist_all()
            self.refresh_sidebar_watchlist()
            self.status_var.set(f"已重命名自选分类: {old_name} -> {new_name}")
        except Exception as exc:
            messagebox.showerror("重命名分类失败", str(exc))

    def delete_selected_watchlist_category(self) -> None:
        category = self._selected_watchlist_category()
        if not category or category == "全部":
            return
        try:
            delete_watchlist_category(category)
            self.refresh_watchlist_all()
            self.refresh_sidebar_watchlist()
            self.status_var.set(f"已删除自选分类: {category}")
        except Exception as exc:
            messagebox.showerror("删除分类失败", str(exc))

    def _on_watchlist_category_select(self, _event: tk.Event) -> None:
        category = self._selected_watchlist_category()
        if self.watchlist_new_category_var is not None and category and category != "全部":
            self.watchlist_new_category_var.set(category)
        self.refresh_watchlist_window()

    def _selected_watchlist_category(self) -> str | None:
        if self.watchlist_category_tree is None:
            return None
        selection = self.watchlist_category_tree.selection()
        if not selection:
            return None
        values = self.watchlist_category_tree.item(selection[0], "values")
        return str(values[0]) if values else None

    def _selected_watchlist_symbol(self) -> str | None:
        if self.watchlist_tree is None:
            return None
        selection = self.watchlist_tree.selection()
        if not selection:
            return None
        values = self.watchlist_tree.item(selection[0], "values")
        return str(values[0]) if values else None

    def _close_watchlist_window(self) -> None:
        if self.watchlist_window is not None:
            self.watchlist_window.destroy()
        self.watchlist_window = None
        self.watchlist_tree = None
        self.watchlist_category_tree = None
        self.watchlist_category_var = None
        self.watchlist_category_box = None
        self.watchlist_new_category_var = None

    def _stock_display_name(self, symbol: str) -> str:
        symbol = symbol.zfill(6)
        if symbol in STOCK_NAMES:
            return STOCK_NAMES[symbol]
        name = self._lookup_stock_name_from_db(symbol)
        if name:
            STOCK_NAMES[symbol] = name
            return name
        return symbol

    def refresh_paper_summary(self) -> None:
        try:
            overview = get_account_overview()
            self.paper_summary_var.set(
                f"总资产 {self._fmt_money(overview['total_assets'])}\n"
                f"现金 {self._fmt_money(overview['cash'])}\n"
                f"浮盈 {self._fmt_money(overview['total_profit'])}"
            )
        except Exception:
            self.paper_summary_var.set("总资产 --\n现金 --\n浮盈 --")

    def open_paper_trading_window(self) -> None:
        if self.paper_window is not None and self.paper_window.winfo_exists():
            self.paper_window.lift()
            self.refresh_paper_trading_window()
            return

        window = tk.Toplevel(self)
        window.title("模拟交易")
        window.geometry("1320x720")
        window.minsize(1120, 620)
        window.configure(bg="#ffffff")
        window.protocol("WM_DELETE_WINDOW", self._close_paper_window)
        self.paper_window = window

        top = tk.Frame(window, bg="#ffffff")
        top.pack(fill=tk.X, padx=14, pady=(14, 10))
        for column in range(12):
            top.grid_columnconfigure(column, weight=0)
        top.grid_columnconfigure(7, weight=1)
        self.paper_symbol_var = tk.StringVar(value=self.symbol_var.get().strip().zfill(6))
        self.paper_quantity_var = tk.StringVar(value="100")
        self.paper_price_var = tk.StringVar()
        self.paper_required_cash_var = tk.StringVar()
        self.paper_initial_cash_var = tk.StringVar()
        self.paper_status_var = tk.StringVar(value="按最新收盘价成交")
        self.paper_symbol_var.trace_add("write", lambda *_args: self._refresh_paper_price())
        self.paper_quantity_var.trace_add("write", lambda *_args: self._refresh_paper_price())

        self._add_trade_input(top, "代码", self.paper_symbol_var, 0, 10)
        self._add_trade_input(top, "数量", self.paper_quantity_var, 1, 8)
        self._add_trade_input(top, "单股价格", self.paper_price_var, 2, 10, readonly=True)
        self._add_trade_input(top, "所需资金", self.paper_required_cash_var, 3, 12, readonly=True)
        self._add_trade_input(top, "初始资金", self.paper_initial_cash_var, 4, 12)
        tk.Button(
            top,
            text="买入",
            command=lambda: self.submit_paper_order("buy"),
            bg="#dc2626",
            fg="#ffffff",
            relief=tk.FLAT,
            padx=12,
            pady=5,
        ).grid(row=0, column=10, padx=(10, 4))
        self.paper_sell_button = tk.Button(
            top,
            text="卖出",
            command=lambda: self.submit_paper_order("sell"),
            bg="#16a34a",
            fg="#ffffff",
            relief=tk.FLAT,
            padx=14,
            pady=5,
            state=tk.DISABLED,
        )
        self.paper_sell_button.grid(row=0, column=11, padx=4)
        tk.Button(
            top,
            text="重置资金",
            command=self.reset_paper_account,
            bg="#f1f5f9",
            fg="#111827",
            relief=tk.FLAT,
            padx=14,
            pady=5,
        ).grid(row=0, column=12, padx=4)
        tk.Button(
            top,
            text="删除成交",
            command=self.delete_selected_paper_order,
            bg="#f1f5f9",
            fg="#111827",
            relief=tk.FLAT,
            padx=14,
            pady=5,
        ).grid(row=0, column=13, padx=4)
        tk.Button(
            top,
            text="收益日历",
            command=self.open_profit_calendar_window,
            bg="#f1f5f9",
            fg="#111827",
            relief=tk.FLAT,
            padx=14,
            pady=5,
        ).grid(row=0, column=14, padx=4)
        tk.Label(
            top,
            textvariable=self.paper_status_var,
            bg="#ffffff",
            fg="#64748b",
            font=("Microsoft YaHei UI", 9),
            anchor="w",
        ).grid(row=1, column=0, columnspan=15, sticky="ew", pady=(8, 0))

        summary = tk.Frame(window, bg="#ffffff")
        summary.pack(fill=tk.X, padx=14, pady=(0, 10))
        self.paper_window_summary_var = tk.StringVar(value="")
        tk.Label(
            summary,
            textvariable=self.paper_window_summary_var,
            bg="#ffffff",
            fg="#111827",
            font=("Microsoft YaHei UI", 10),
            anchor="w",
            justify=tk.LEFT,
        ).pack(fill=tk.X)

        body = tk.Frame(window, bg="#ffffff")
        body.pack(fill=tk.BOTH, expand=True, padx=14, pady=(0, 14))
        paned = ttk.Panedwindow(body, orient=tk.HORIZONTAL)
        paned.pack(fill=tk.BOTH, expand=True)

        left = tk.Frame(body, bg="#ffffff")
        left.configure(width=700)
        tk.Label(left, text="持仓", bg="#ffffff", fg="#111827", font=("Microsoft YaHei UI", 11, "bold")).pack(anchor="w")
        pos_frame = tk.Frame(left, bg="#ffffff")
        pos_frame.pack(fill=tk.BOTH, expand=True, pady=(8, 0))
        pos_tree = ttk.Treeview(
            pos_frame,
            columns=("market_value", "profit", "cost_price", "daily_profit"),
            show="headings",
            selectmode="browse",
        )
        for key, text, width in (
            ("market_value", "市值", 160),
            ("profit", "盈亏", 160),
            ("cost_price", "成本/现价", 160),
            ("daily_profit", "当日盈亏", 160),
        ):
            pos_tree.heading(key, text=text)
            pos_tree.column(key, width=width, minwidth=120, anchor=tk.CENTER, stretch=True)
        pos_scroll = ttk.Scrollbar(pos_frame, orient=tk.VERTICAL, command=pos_tree.yview)
        pos_tree.configure(yscrollcommand=pos_scroll.set)
        pos_tree.grid(row=0, column=0, sticky="nsew")
        pos_scroll.grid(row=0, column=1, sticky="ns")
        pos_frame.rowconfigure(0, weight=1)
        pos_frame.columnconfigure(0, weight=1)
        pos_tree.bind("<<TreeviewSelect>>", lambda _event: self._on_paper_position_select())
        pos_tree.bind("<Double-1>", lambda _event: self._fill_symbol_from_position())
        pos_tree.tag_configure("profit_up", foreground="#dc2626")
        pos_tree.tag_configure("profit_down", foreground="#16a34a")
        pos_tree.tag_configure("profit_flat", foreground="#64748b")
        style = ttk.Style(self)
        style.configure("PaperPosition.Treeview", rowheight=58, font=("Microsoft YaHei UI", 10))
        style.configure("PaperPosition.Treeview.Heading", font=("Microsoft YaHei UI", 10, "bold"))
        pos_tree.configure(style="PaperPosition.Treeview")
        self.paper_positions_tree = pos_tree

        right = tk.Frame(body, bg="#ffffff")
        right.configure(width=420)
        tk.Label(right, text="成交记录", bg="#ffffff", fg="#111827", font=("Microsoft YaHei UI", 11, "bold")).pack(anchor="w")
        order_frame = tk.Frame(right, bg="#ffffff")
        order_frame.pack(fill=tk.BOTH, expand=True, pady=(8, 0))
        order_tree = ttk.Treeview(
            order_frame,
            columns=("id", "created_at", "symbol", "side", "quantity", "price", "amount"),
            show="headings",
            selectmode="browse",
        )
        for key, text, width in (
            ("id", "ID", 60),
            ("created_at", "时间", 140),
            ("symbol", "代码", 80),
            ("side", "方向", 60),
            ("quantity", "数量", 70),
            ("price", "价格", 80),
            ("amount", "金额", 90),
        ):
            order_tree.heading(key, text=text)
            order_tree.column(key, width=width, minwidth=60, anchor=tk.CENTER, stretch=True)
        order_scroll = ttk.Scrollbar(order_frame, orient=tk.VERTICAL, command=order_tree.yview)
        order_tree.configure(yscrollcommand=order_scroll.set)
        order_tree.grid(row=0, column=0, sticky="nsew")
        order_scroll.grid(row=0, column=1, sticky="ns")
        order_frame.rowconfigure(0, weight=1)
        order_frame.columnconfigure(0, weight=1)
        self.paper_orders_tree = order_tree
        paned.add(left, weight=5)
        paned.add(right, weight=3)

        self.refresh_paper_trading_window()

    def _add_trade_input(
        self,
        parent: tk.Frame,
        label: str,
        variable: tk.StringVar,
        column: int,
        width: int,
        readonly: bool = False,
    ) -> None:
        offset = column * 2
        tk.Label(parent, text=label, bg="#ffffff", fg="#64748b", font=("Microsoft YaHei UI", 9)).grid(
            row=0, column=offset, padx=(0, 4)
        )
        entry = tk.Entry(
            parent,
            textvariable=variable,
            width=width,
            relief=tk.FLAT,
            highlightthickness=1,
            highlightbackground="#dbe3ef",
            highlightcolor="#94a3b8",
            font=("Consolas", 10),
            state="readonly" if readonly else "normal",
            readonlybackground="#f8fafc" if readonly else None,
        )
        entry.grid(row=0, column=offset + 1, padx=(0, 8), ipady=4)
        if label == "单股价格":
            self.paper_price_entry = entry
        elif label == "所需资金":
            self.paper_required_cash_entry = entry

    def _set_paper_price_value(self, value: str) -> None:
        if self.paper_price_entry is not None:
            self.paper_price_entry.configure(state="normal")
        self.paper_price_var.set(value)
        if self.paper_price_entry is not None:
            self.paper_price_entry.configure(state="readonly")

    def _set_paper_required_cash_value(self, value: str) -> None:
        if self.paper_required_cash_entry is not None:
            self.paper_required_cash_entry.configure(state="normal")
        if self.paper_required_cash_var is not None:
            self.paper_required_cash_var.set(value)
        if self.paper_required_cash_entry is not None:
            self.paper_required_cash_entry.configure(state="readonly")

    def submit_paper_order(self, side: str) -> None:
        try:
            symbol = self.paper_symbol_var.get().strip().zfill(6)
            quantity = int(self.paper_quantity_var.get().strip())
            if quantity % 100 != 0:
                raise ValueError("数量必须是100的整数倍")
            if side == "sell":
                selected_symbol = self._selected_paper_position_symbol()
                if not selected_symbol:
                    raise ValueError("卖出前必须先点击持仓")
                symbol = selected_symbol
                self.paper_symbol_var.set(symbol)
            result = place_order(symbol, side, quantity)
            side_text = "买入" if side == "buy" else "卖出"
            self.paper_status_var.set(
                f"{side_text}成功: {result['symbol']} {result['quantity']} 股 @ {self._fmt_price(result['price'])}"
            )
            self.refresh_paper_trading_window()
            self.refresh_paper_summary()
        except Exception as exc:
            messagebox.showerror("模拟交易失败", str(exc))

    def reset_paper_account(self) -> None:
        try:
            amount = float(self.paper_initial_cash_var.get().strip())
            set_initial_cash(amount)
            self.paper_status_var.set(f"已重置模拟账户，初始资金 {self._fmt_money(amount)}")
            self.refresh_paper_trading_window()
            self.refresh_paper_summary()
        except Exception as exc:
            messagebox.showerror("重置模拟账户失败", str(exc))

    def delete_selected_paper_order(self) -> None:
        if self.paper_orders_tree is None:
            return
        selection = self.paper_orders_tree.selection()
        if not selection:
            return
        values = self.paper_orders_tree.item(selection[0], "values")
        if not values:
            return
        try:
            delete_order(int(values[0]))
            self.paper_status_var.set(f"已删除成交记录 ID {values[0]}")
            self.refresh_paper_trading_window()
            self.refresh_paper_summary()
        except Exception as exc:
            messagebox.showerror("删除成交失败", str(exc))

    def open_profit_calendar_window(self) -> None:
        window = tk.Toplevel(self.paper_window or self)
        window.title("收益日历")
        window.geometry("920x640")
        window.minsize(760, 520)
        window.configure(bg="#ffffff")

        rows = get_profit_calendar()
        by_date = {str(row["date"]): row for row in rows}
        if rows:
            latest_date = str(rows[0]["date"])
            year, month, _day = [int(part) for part in latest_date.split("-")]
        else:
            today = datetime.now()
            year, month = today.year, today.month

        title = tk.Label(
            window,
            text=f"{year}-{month:02d} 收益日历",
            bg="#ffffff",
            fg="#111827",
            font=("Microsoft YaHei UI", 14, "bold"),
        )
        title.pack(anchor="w", padx=14, pady=(14, 8))

        calendar_frame = tk.Frame(window, bg="#ffffff")
        calendar_frame.pack(fill=tk.BOTH, expand=True, padx=14, pady=(0, 14))
        weekdays = ("一", "二", "三", "四", "五", "六", "日")
        for col, text in enumerate(weekdays):
            calendar_frame.grid_columnconfigure(col, weight=1, uniform="calendar")
            tk.Label(
                calendar_frame,
                text=text,
                bg="#f8fafc",
                fg="#64748b",
                font=("Microsoft YaHei UI", 10, "bold"),
                pady=6,
            ).grid(row=0, column=col, sticky="ew", padx=2, pady=(0, 4))

        weeks = calendar.Calendar(firstweekday=0).monthdatescalendar(year, month)
        for row_index, week in enumerate(weeks, start=1):
            calendar_frame.grid_rowconfigure(row_index, weight=1, uniform="calendar")
            for col_index, day in enumerate(week):
                day_key = day.strftime("%Y-%m-%d")
                data = by_date.get(day_key)
                in_month = day.month == month
                cell = tk.Frame(
                    calendar_frame,
                    bg="#ffffff" if in_month else "#f8fafc",
                    highlightbackground="#e5e7eb",
                    highlightthickness=1,
                )
                cell.grid(row=row_index, column=col_index, sticky="nsew", padx=2, pady=2)
                day_fg = "#111827" if in_month else "#cbd5e1"
                tk.Label(
                    cell,
                    text=str(day.day),
                    bg=cell["bg"],
                    fg=day_fg,
                    font=("Arial", 10, "bold"),
                    anchor="w",
                ).pack(fill=tk.X, padx=8, pady=(6, 2))
                if data is None:
                    continue
                day_profit = float(data["day_profit"])
                color = "#dc2626" if day_profit > 0 else "#16a34a" if day_profit < 0 else "#64748b"
                tk.Label(
                    cell,
                    text=f"{day_profit:+.2f}",
                    bg=cell["bg"],
                    fg=color,
                    font=("Arial", 13, "bold"),
                    anchor="w",
                ).pack(fill=tk.X, padx=8)
                detail = (
                    f"实现 {float(data['realized_profit']):+.2f}\n"
                    f"浮盈 {float(data['floating_profit']):+.2f}\n"
                    f"资产 {self._fmt_money(float(data['total_assets']))}"
                )
                tk.Label(
                    cell,
                    text=detail,
                    bg=cell["bg"],
                    fg="#475569",
                    font=("Microsoft YaHei UI", 9),
                    justify=tk.LEFT,
                    anchor="nw",
                ).pack(fill=tk.BOTH, expand=True, padx=8, pady=(2, 6))

    def refresh_paper_trading_window(self) -> None:
        overview = get_account_overview()
        self.paper_window_summary_var.set(
            f"初始资金 {self._fmt_money(overview['initial_cash'])}    "
            f"现金 {self._fmt_money(overview['cash'])}    "
            f"持仓市值 {self._fmt_money(overview['market_value'])}    "
            f"总资产 {self._fmt_money(overview['total_assets'])}    "
            f"总盈亏 {self._fmt_money(overview['total_profit'])}"
        )
        self.paper_initial_cash_var.set(str(int(overview["initial_cash"])) if float(overview["initial_cash"]).is_integer() else str(overview["initial_cash"]))
        if self.paper_positions_tree is not None:
            self.paper_positions_tree.delete(*self.paper_positions_tree.get_children())
            for row in overview["positions"]:
                profit = float(row["profit"])
                tag = "profit_up" if profit > 0 else "profit_down" if profit < 0 else "profit_flat"
                market_value_text = (
                    f"{row['name']}\n{self._fmt_money(float(row['market_value']))}"
                )
                profit_text = (
                    f"{self._fmt_money(profit)}\n{float(row['profit_rate']):+.3f}%"
                )
                cost_price_text = (
                    f"{self._fmt_price(row['avg_cost'])}\n{self._fmt_price(row['latest_price'])}"
                )
                daily_profit = float(row["daily_profit"])
                daily_profit_text = (
                    f"{daily_profit:+.2f}\n{float(row['daily_profit_rate']):+.3f}%"
                )
                self.paper_positions_tree.insert(
                    "",
                    tk.END,
                    values=(
                        market_value_text,
                        profit_text,
                        cost_price_text,
                        daily_profit_text,
                    ),
                    tags=(tag,),
                )

        if self.paper_orders_tree is not None:
            self.paper_orders_tree.delete(*self.paper_orders_tree.get_children())
            for row in overview["orders"]:
                self.paper_orders_tree.insert(
                    "",
                    tk.END,
                    values=(
                        row["id"],
                        row["created_at"],
                        row["symbol"],
                        "买入" if row["side"] == "buy" else "卖出",
                        row["quantity"],
                        self._fmt_price(row["price"]),
                        self._fmt_money(row["amount"]),
                    ),
                )
        self._update_paper_sell_state()

    def _fill_symbol_from_position(self) -> None:
        if self.paper_positions_tree is None:
            return
        selection = self.paper_positions_tree.selection()
        if not selection:
            return
        values = self.paper_positions_tree.item(selection[0], "values")
        if values:
            self.paper_symbol_var.set(str(values[0]))
            self._refresh_paper_price()
            self._update_paper_sell_state()

    def _selected_paper_position_symbol(self) -> str | None:
        if self.paper_positions_tree is None:
            return None
        selection = self.paper_positions_tree.selection()
        if not selection:
            return None
        index = self.paper_positions_tree.index(selection[0])
        overview = get_account_overview()
        positions = overview.get("positions", [])
        if 0 <= index < len(positions):
            return str(positions[index]["symbol"])
        return None

    def _on_paper_position_select(self) -> None:
        symbol = self._selected_paper_position_symbol()
        if symbol:
            self.paper_symbol_var.set(symbol)
        self._refresh_paper_price()
        self._update_paper_sell_state()

    def _refresh_paper_price(self) -> None:
        try:
            symbol = self.paper_symbol_var.get().strip().zfill(6)
            if not symbol:
                self._set_paper_price_value("")
                self._set_paper_required_cash_value("")
                return
            rows = fetch_stock_rows(symbol)
            if not rows:
                self._set_paper_price_value("")
                self._set_paper_required_cash_value("")
                return
            price = float(rows[-1]["close"])
            self._set_paper_price_value(self._fmt_price(price))
            quantity_text = self.paper_quantity_var.get().strip()
            quantity = int(quantity_text) if quantity_text else 0
            required_cash = price * quantity if quantity > 0 else 0.0
            self._set_paper_required_cash_value(self._fmt_money(required_cash))
        except Exception:
            self._set_paper_price_value("")
            self._set_paper_required_cash_value("")

    def _update_paper_sell_state(self) -> None:
        if self.paper_sell_button is None:
            return
        self.paper_sell_button.configure(
            state=tk.NORMAL if self._selected_paper_position_symbol() else tk.DISABLED
        )

    def _close_paper_window(self) -> None:
        if self.paper_window is not None:
            self.paper_window.destroy()
        self.paper_window = None
        self.paper_positions_tree = None
        self.paper_orders_tree = None
        self.paper_sell_button = None
        self.paper_price_entry = None

    def _finish_akshare_update(self, symbol: str, count: int, message: str | None) -> None:
        self.updating = False
        self._set_update_buttons_state(tk.NORMAL)
        self.status_var.set(f"{symbol} AKShare更新完成: {message or f'写入 {count} 行'}")
        self.query_data()

    def _fail_akshare_update(self, message: str) -> None:
        self.updating = False
        self._set_update_buttons_state(tk.NORMAL)
        self.status_var.set("AKShare更新失败")
        messagebox.showerror("AKShare更新失败", message)

    def query_data(self) -> None:
        try:
            self.show_chart_view()
            self.rows = fetch_stock_rows(self.symbol_var.get().strip())
            self._ensure_stock_name()
            add_moving_averages(self.rows)
            self.view_start = 0
            self.view_end = len(self.rows)
            self._refresh_display_rows()
            self._update_header()
            self.update_strategy_score()
            self.refresh_sidebar_watchlist()
            self.refresh_paper_summary()
            self._draw_chart()
            self.status_var.set(self._build_status())
        except Exception as exc:
            messagebox.showerror("查询失败", str(exc))
            self.status_var.set("查询失败")

    def _ensure_stock_name(self) -> None:
        symbol = self.symbol_var.get().strip()
        if not symbol or symbol in STOCK_NAMES:
            return

        name = self._lookup_stock_name_from_db(symbol)
        if name:
            STOCK_NAMES[symbol] = name

    def _lookup_stock_name_from_db(self, symbol: str) -> str | None:
        try:
            return lookup_stock_name(symbol)
        except Exception:
            return None

    def update_strategy_score(self) -> None:
        if not self.rows:
            self.score_var.set("评分 --")
            self.score_detail_var.set("没有可评分的数据")
            self.signal_detail_var.set("进入个股后显示技术信号")
            self.strategy_stock_label.configure(text="未选择股票")
            self.score_label.configure(fg="#111827")
            return

        score, details = score_strategy(self.rows, self.strategy_var.get())
        signals = technical_signals(self.rows)
        color = "#dc2626" if score >= 75 else "#f97316" if score >= 55 else "#16a34a" if score >= 40 else "#64748b"
        symbol = str(self.rows[-1]["symbol"])
        self.strategy_stock_label.configure(text=f"{STOCK_NAMES.get(symbol, symbol)}  {symbol}")
        self.score_var.set(f"{score:.0f}分")
        self.score_detail_var.set("\n".join(details[:4]))
        self.signal_detail_var.set("\n".join(signals["summary"]))
        self.score_label.configure(fg=color)

    def _refresh_display_rows(self) -> None:
        if not self.rows:
            self.display_rows = []
            self.view_start = 0
            self.view_end = 0
            self.hover_index = None
            return

        min_visible = min(20, len(self.rows))
        self.view_start = max(0, min(self.view_start, len(self.rows) - min_visible))
        self.view_end = max(self.view_start + min_visible, min(self.view_end, len(self.rows)))
        self.view_end = min(self.view_end, len(self.rows))
        self.display_rows = self.rows[self.view_start : self.view_end]
        if self.hover_index is not None:
            self.hover_index = max(0, min(len(self.display_rows) - 1, self.hover_index))

    def _update_header(self, index: int | None = None) -> None:
        if not self.display_rows:
            self.name_label.configure(text="无数据")
            if self.code_label is not None:
                self.code_label.configure(text="")
            if self.date_label is not None:
                self.date_label.configure(text="")
            if self.change_amount_label is not None:
                self.change_amount_label.configure(text="")
            if self.change_percent_label is not None:
                self.change_percent_label.configure(text="")
            for value in self.metric_labels.values():
                value.configure(text="--")
            return

        if index is None:
            index = len(self.display_rows) - 1
        index = max(0, min(len(self.display_rows) - 1, index))

        current = self.display_rows[index]
        global_index = self.view_start + index
        previous = self.rows[global_index - 1] if global_index > 0 else current
        close = float(current["close"])
        prev_close = float(previous["close"])
        change = close - prev_close
        pct = change / prev_close * 100 if prev_close else 0
        color = "#ff2f1f" if change >= 0 else "#00a86b"

        symbol = str(current["symbol"])
        stock_name = STOCK_NAMES.get(symbol, symbol)
        self.name_label.configure(text=stock_name)
        if self.code_label is not None:
            self.code_label.configure(text=symbol)
        if self.date_label is not None:
            self.date_label.configure(text=str(current["date"]))
        self.price_label.configure(text=self._fmt_price(close), fg=color)
        if self.change_amount_label is not None:
            self.change_amount_label.configure(text=f"{change:+.2f}", fg=color)
        if self.change_percent_label is not None:
            self.change_percent_label.configure(text=f"{pct:+.2f}%", fg=color)

        metrics = {
            "高": self._fmt_price(current["high"]),
            "低": self._fmt_price(current["low"]),
            "开": self._fmt_price(current["open"]),
            "收": self._fmt_price(current["close"]),
            "成交量": self._fmt_volume(float(current["volume"])),
            "成交额": self._fmt_money(float(current["turnover"])),
            "BIAS6": self._fmt_percent_value(current.get("bias6")),
            "BIAS12": self._fmt_percent_value(current.get("bias12")),
            "BIAS24": self._fmt_percent_value(current.get("bias24")),
        }
        for key, value in metrics.items():
            self.metric_labels[key].configure(text=value)

        self.metric_labels["高"].configure(fg="#ff2f1f")
        self.metric_labels["低"].configure(fg="#00a86b")
        self.metric_labels["开"].configure(fg="#ff2f1f" if float(current["open"]) >= prev_close else "#00a86b")
        self.metric_labels["收"].configure(fg=color)
        for key in ("BIAS6", "BIAS12", "BIAS24"):
            value = current.get(key.lower())
            if value is not None:
                bias_color = "#ff2f1f" if float(value) >= 0 else "#00a86b"
                self.metric_labels[key].configure(fg=bias_color)

    def _draw_chart(self) -> None:
        self.canvas.delete("all")
        width = self.canvas.winfo_width()
        height = self.canvas.winfo_height()
        if width < 500 or height < 300:
            return

        if not self.display_rows:
            self.canvas.create_text(width / 2, height / 2, text="没有查询到数据", fill="#64748b")
            return

        left = 8
        top = 28
        right = width - 86
        volume_height = max(88, int(height * 0.18))
        bottom_axis = 34
        volume_top = height - volume_height - bottom_axis
        price_bottom = volume_top - 8

        self.price_area = (left, top, right, price_bottom)
        self.volume_area = (left, volume_top, right, height - bottom_axis)

        lows = [float(row["low"]) for row in self.display_rows]
        highs = [float(row["high"]) for row in self.display_rows]
        ma_values = [
            float(row[key])
            for row in self.display_rows
            for key in ("ma5", "ma10", "ma20", "ma30", "ma60")
            if row.get(key) is not None
        ]
        price_min = min(lows + ma_values)
        price_max = max(highs + ma_values)
        padding = (price_max - price_min) * 0.08 or 1
        price_min -= padding
        price_max += padding

        max_volume = max(float(row["volume"]) for row in self.display_rows) or 1

        self._draw_grid(left, right, top, price_bottom, volume_top, height - bottom_axis, price_min, price_max)
        self._draw_ma_legend()
        self._draw_candles(left, right, top, price_bottom, price_min, price_max)
        self._draw_ma_lines(left, right, top, price_bottom, price_min, price_max)
        self._draw_signal_markers(left, right, top, price_bottom, price_min, price_max)
        self._draw_volume(left, right, volume_top, height - bottom_axis, max_volume)
        self._draw_date_axis(left, right, height - bottom_axis + 6)

        active_index = self.hover_index if self.hover_index is not None else len(self.display_rows) - 1
        latest = self.display_rows[active_index]
        latest_close = float(latest["close"])
        y = self._price_to_y(latest_close, top, price_bottom, price_min, price_max)
        self.canvas.create_line(left, y, right, y, fill="#ff9d9d", dash=(2, 3))
        self.canvas.create_rectangle(right + 6, y - 12, right + 62, y + 12, fill="#ff2f1f", outline="#ff2f1f")
        self.canvas.create_text(right + 34, y, text=self._fmt_price(latest_close), fill="#ffffff", font=("Arial", 9, "bold"))

        if self.hover_index is not None:
            self._draw_hover(price_min, price_max, max_volume)

    def _draw_grid(
        self,
        left: int,
        right: int,
        top: int,
        price_bottom: int,
        volume_top: int,
        volume_bottom: int,
        price_min: float,
        price_max: float,
    ) -> None:
        for index in range(8):
            y = top + (price_bottom - top) * index / 7
            price = price_max - (price_max - price_min) * index / 7
            self.canvas.create_line(left, y, right, y, fill="#f0f2f5")
            anchor = "nw" if index == 0 else "sw" if index == 7 else "w"
            self.canvas.create_text(right + 10, y, text=self._fmt_price(price), fill="#111827", anchor=anchor, font=("Arial", 8))

        for index in range(10):
            x = left + (right - left) * index / 9
            self.canvas.create_line(x, top, x, volume_bottom, fill="#f3f4f6")

        self.canvas.create_line(left, price_bottom, right, price_bottom, fill="#e5e7eb")
        self.canvas.create_line(left, volume_top, right, volume_top, fill="#e5e7eb")
        self.canvas.create_text(left + 10, volume_top + 20, text="VOL", fill="#111827", anchor="w", font=("Arial", 9))

    def _draw_ma_legend(self) -> None:
        if not self.display_rows:
            return

        latest = self.display_rows[-1]
        items = [
            ("MA", "#111827", None),
            ("ma5", "#2f6bff", latest.get("ma5")),
            ("ma10", "#ff9500", latest.get("ma10")),
            ("ma20", "#ff5aa5", latest.get("ma20")),
            ("ma30", "#00b8b0", latest.get("ma30")),
            ("ma60", "#6f42ff", latest.get("ma60")),
        ]
        x = 10
        for name, color, value in items:
            text = name.upper() if value is None else f"{name}:{self._fmt_price(value)}"
            item_id = self.canvas.create_text(x, 18, text=text, fill=color, anchor="w", font=("Arial", 9))
            bbox = self.canvas.bbox(item_id)
            x = (bbox[2] if bbox else x + 42) + 10

    def _draw_candles(
        self,
        left: int,
        right: int,
        top: int,
        bottom: int,
        price_min: float,
        price_max: float,
    ) -> None:
        count = len(self.display_rows)
        slot = (right - left) / max(count, 1)
        body_width = max(2, min(9, slot * 0.58))

        for index, row in enumerate(self.display_rows):
            x = left + slot * index + slot / 2
            open_price = float(row["open"])
            close_price = float(row["close"])
            high = float(row["high"])
            low = float(row["low"])
            color = "#ff3b26" if close_price >= open_price else "#00a878"

            y_open = self._price_to_y(open_price, top, bottom, price_min, price_max)
            y_close = self._price_to_y(close_price, top, bottom, price_min, price_max)
            y_high = self._price_to_y(high, top, bottom, price_min, price_max)
            y_low = self._price_to_y(low, top, bottom, price_min, price_max)

            self.canvas.create_line(x, y_high, x, y_low, fill=color)
            upper = min(y_open, y_close)
            lower = max(y_open, y_close)
            if lower - upper < 1:
                self.canvas.create_line(x - body_width / 2, y_close, x + body_width / 2, y_close, fill=color, width=2)
            else:
                self.canvas.create_rectangle(
                    x - body_width / 2,
                    upper,
                    x + body_width / 2,
                    lower,
                    fill=color,
                    outline=color,
                )

    def _draw_ma_lines(
        self,
        left: int,
        right: int,
        top: int,
        bottom: int,
        price_min: float,
        price_max: float,
    ) -> None:
        colors = {
            "ma5": "#2f6bff",
            "ma10": "#ff9500",
            "ma20": "#ff5aa5",
            "ma30": "#00b8b0",
            "ma60": "#6f42ff",
        }
        count = len(self.display_rows)
        slot = (right - left) / max(count, 1)

        for key, color in colors.items():
            points = []
            for index, row in enumerate(self.display_rows):
                value = row.get(key)
                if value is None:
                    if len(points) >= 4:
                        self.canvas.create_line(points, fill=color, width=1.2, smooth=True)
                    points = []
                    continue
                x = left + slot * index + slot / 2
                y = self._price_to_y(float(value), top, bottom, price_min, price_max)
                points.extend([x, y])
            if len(points) >= 4:
                self.canvas.create_line(points, fill=color, width=1.2, smooth=True)

    def _draw_signal_markers(
        self,
        left: int,
        right: int,
        top: int,
        bottom: int,
        price_min: float,
        price_max: float,
    ) -> None:
        signals = technical_signals(self.rows)
        support = signals["support"]
        resistance = signals["resistance"]

        if isinstance(resistance, (int, float)) and price_min <= resistance <= price_max:
            y = self._price_to_y(float(resistance), top, bottom, price_min, price_max)
            self.canvas.create_line(left, y, right, y, fill="#ef4444", dash=(5, 3), width=1.2)
            self.canvas.create_text(left + 8, y - 6, text=f"压力 {self._fmt_price(resistance)}", fill="#ef4444", anchor="w", font=("Microsoft YaHei UI", 9))

        if isinstance(support, (int, float)) and price_min <= support <= price_max:
            y = self._price_to_y(float(support), top, bottom, price_min, price_max)
            self.canvas.create_line(left, y, right, y, fill="#16a34a", dash=(5, 3), width=1.2)
            self.canvas.create_text(left + 8, y + 6, text=f"支撑 {self._fmt_price(support)}", fill="#16a34a", anchor="w", font=("Microsoft YaHei UI", 9))

        count = len(self.display_rows)
        slot = (right - left) / max(count, 1)
        for cross in signals["golden_crosses"]:
            local_index = int(cross["index"]) - self.view_start
            if not (0 <= local_index < count):
                continue
            row = self.display_rows[local_index]
            x = left + slot * local_index + slot / 2
            y = self._price_to_y(float(row["low"]), top, bottom, price_min, price_max)
            self.canvas.create_polygon(x, y + 10, x - 5, y + 20, x + 5, y + 20, fill="#f59e0b", outline="#b45309")
            self.canvas.create_text(x + 8, y + 18, text="金叉", fill="#b45309", anchor="w", font=("Microsoft YaHei UI", 8))

    def _draw_volume(
        self,
        left: int,
        right: int,
        top: int,
        bottom: int,
        max_volume: float,
    ) -> None:
        count = len(self.display_rows)
        slot = (right - left) / max(count, 1)
        bar_width = max(1, min(8, slot * 0.58))

        for index, row in enumerate(self.display_rows):
            x = left + slot * index + slot / 2
            open_price = float(row["open"])
            close_price = float(row["close"])
            color = "#ff3b26" if close_price >= open_price else "#00a878"
            volume = float(row["volume"])
            y = bottom - (bottom - top) * volume / max_volume
            self.canvas.create_rectangle(x - bar_width / 2, y, x + bar_width / 2, bottom, fill=color, outline=color)
            global_index = self.view_start + index
            volume_ratio = volume_ratio_at(self.rows, global_index)
            if volume_ratio is not None and volume_ratio >= 1.5:
                marker_color = "#dc2626" if volume_ratio >= 2.0 else "#f97316"
                self.canvas.create_oval(x - 3, y - 8, x + 3, y - 2, fill=marker_color, outline="")

        self.canvas.create_text(right + 10, top + 8, text=self._fmt_volume(max_volume), fill="#111827", anchor="nw", font=("Arial", 8))
        self.canvas.create_text(right + 10, (top + bottom) / 2, text=self._fmt_volume(max_volume / 2), fill="#111827", anchor="w", font=("Arial", 8))
        self.canvas.create_text(right + 10, bottom, text="0", fill="#111827", anchor="sw", font=("Arial", 8))

        active_index = self.hover_index if self.hover_index is not None else len(self.display_rows) - 1
        latest = self.display_rows[active_index]
        self.canvas.create_text(
            left + 42,
            top + 20,
            text=f"volume:{self._fmt_volume(float(latest['volume']))}",
            fill="#2f6bff",
            anchor="w",
            font=("Arial", 9),
        )

    def _draw_date_axis(self, left: int, right: int, y: int) -> None:
        count = len(self.display_rows)
        if count == 0:
            return

        slot = (right - left) / max(count, 1)
        label_count = min(9, count)
        used: set[int] = set()
        for index in range(label_count):
            row_index = round(index * (count - 1) / max(label_count - 1, 1))
            if row_index in used:
                continue
            used.add(row_index)
            date = str(self.display_rows[row_index]["date"])
            text = date[5:]
            x = left + slot * row_index + slot / 2
            anchor = "w" if row_index == 0 else "e" if row_index == count - 1 else "n"
            if row_index == 0:
                x = left + 2
            elif row_index == count - 1:
                x = right - 2
            self.canvas.create_text(x, y, text=text, fill="#111827", anchor=anchor, font=("Arial", 8))

    def _draw_hover(self, price_min: float, price_max: float, max_volume: float) -> None:
        if self.hover_index is None or not (0 <= self.hover_index < len(self.display_rows)):
            return

        left, top, right, price_bottom = self.price_area
        volume_left, volume_top, volume_right, volume_bottom = self.volume_area
        count = len(self.display_rows)
        slot = (right - left) / max(count, 1)
        x = left + slot * self.hover_index + slot / 2
        row = self.display_rows[self.hover_index]
        close = float(row["close"])
        y = self._price_to_y(close, top, price_bottom, price_min, price_max)

        self.canvas.create_line(x, top, x, volume_bottom, fill="#9ca3af", dash=(3, 3))
        self.canvas.create_line(left, y, right, y, fill="#9ca3af", dash=(3, 3))
        self.canvas.create_rectangle(x - 42, volume_bottom + 2, x + 42, volume_bottom + 22, fill="#111827", outline="")
        self.canvas.create_text(x, volume_bottom + 12, text=str(row["date"]), fill="#ffffff", font=("Arial", 8))

        panel_x = x + 12 if x < (left + right) / 2 else x - 188
        panel_y = top + 34
        self.canvas.create_rectangle(panel_x, panel_y, panel_x + 176, panel_y + 150, fill="#ffffff", outline="#d1d5db")
        info = [
            ("日期", row["date"]),
            ("开", self._fmt_price(row["open"])),
            ("高", self._fmt_price(row["high"])),
            ("低", self._fmt_price(row["low"])),
            ("收", self._fmt_price(row["close"])),
            ("成交量", self._fmt_volume(float(row["volume"]))),
            ("成交额", self._fmt_money(float(row["turnover"]))),
        ]
        for index, (label, value) in enumerate(info):
            y = panel_y + 16 + index * 20
            self.canvas.create_text(panel_x + 12, y, text=label, fill="#64748b", anchor="w", font=("Microsoft YaHei UI", 9))
            self.canvas.create_text(panel_x + 164, y, text=value, fill="#111827", anchor="e", font=("Arial", 9))

    def _on_mouse_move(self, event: tk.Event) -> None:
        if self.dragging:
            return

        if not self.display_rows:
            return

        left, top, right, bottom = self.price_area
        _, volume_top, _, volume_bottom = self.volume_area
        if not (left <= event.x <= right and top <= event.y <= volume_bottom):
            if self.hover_index is not None:
                self.hover_index = None
                self._update_header()
                self._draw_chart()
            return

        count = len(self.display_rows)
        slot = (right - left) / max(count, 1)
        index = int((event.x - left) / slot)
        index = max(0, min(count - 1, index))
        if index != self.hover_index:
            self.hover_index = index
            self._update_header(index)
            self._draw_chart()

    def _on_mouse_leave(self, _event: tk.Event) -> None:
        if self.hover_index is not None:
            self.hover_index = None
            self._update_header()
            self._draw_chart()

    def _on_mouse_wheel(self, event: tk.Event) -> str:
        if not self.rows:
            return "break"

        direction = self._wheel_direction(event)
        if direction == 0:
            return "break"

        left, top, right, _bottom = self.price_area
        _, _volume_top, _, volume_bottom = self.volume_area
        if not (left <= event.x <= right and top <= event.y <= volume_bottom):
            return "break"

        total = len(self.rows)
        current_count = max(1, self.view_end - self.view_start)
        min_count = min(20, total)
        if direction > 0:
            new_count = max(min_count, int(current_count * 0.82))
        else:
            new_count = min(total, max(min_count, int(current_count * 1.22)))

        if new_count == current_count:
            return "break"

        slot = (right - left) / max(len(self.display_rows), 1)
        local_index = int((event.x - left) / slot)
        local_index = max(0, min(len(self.display_rows) - 1, local_index))
        anchor_global = self.view_start + local_index
        anchor_ratio = local_index / max(current_count - 1, 1)

        new_start = round(anchor_global - anchor_ratio * (new_count - 1))
        new_start = max(0, min(total - new_count, new_start))
        self.view_start = new_start
        self.view_end = new_start + new_count
        self.hover_index = max(0, min(new_count - 1, anchor_global - self.view_start))

        self._refresh_display_rows()
        self._update_header(self.hover_index)
        self._draw_chart()
        self.status_var.set(self._build_status())
        return "break"

    def _on_drag_start(self, event: tk.Event) -> str:
        if not self.display_rows:
            return "break"

        left, top, right, _bottom = self.price_area
        _, _volume_top, _, volume_bottom = self.volume_area
        if not (left <= event.x <= right and top <= event.y <= volume_bottom):
            return "break"

        self.dragging = True
        self.drag_start_x = event.x
        self.drag_view_start = self.view_start
        self.drag_view_end = self.view_end
        self.drag_last_shift = 0
        self.hover_index = None
        self.canvas.configure(cursor="fleur")
        self._update_header()
        self._draw_chart()
        return "break"

    def _on_drag_move(self, event: tk.Event) -> str:
        if not self.dragging or not self.rows or not self.display_rows:
            return "break"

        left, _top, right, _bottom = self.price_area
        visible_count = self.drag_view_end - self.drag_view_start
        if visible_count <= 0:
            return "break"

        slot = (right - left) / max(visible_count, 1)
        if slot <= 0:
            return "break"

        # Dragging right reveals earlier dates; dragging left reveals later dates.
        shift = round((self.drag_start_x - event.x) / slot)
        total = len(self.rows)
        max_start = max(0, total - visible_count)
        new_start = max(0, min(max_start, self.drag_view_start + shift))
        new_end = new_start + visible_count

        if new_start == self.view_start and shift == self.drag_last_shift:
            return "break"

        self.drag_last_shift = shift
        self.view_start = new_start
        self.view_end = new_end
        self.hover_index = None
        self._refresh_display_rows()
        self._update_header()
        self._draw_chart()
        self.status_var.set(self._build_status())
        return "break"

    def _on_drag_end(self, event: tk.Event) -> str:
        if not self.dragging:
            return "break"

        self.dragging = False
        self.canvas.configure(cursor="crosshair")
        self._on_mouse_move(event)
        return "break"

    def _wheel_direction(self, event: tk.Event) -> int:
        delta = getattr(event, "delta", 0)
        if delta:
            return 1 if delta > 0 else -1

        button = getattr(event, "num", 0)
        if button == 4:
            return 1
        if button == 5:
            return -1
        return 0

    def _on_resize(self, _event: tk.Event) -> None:
        if _event.widget is not self:
            return

        size = (_event.width, _event.height)
        if size == self.last_window_size:
            return
        self.last_window_size = size

        self._layout_header_for_width(_event.width)

        if self.resize_job is not None:
            self.after_cancel(self.resize_job)
        if self.display_rows:
            self.resize_job = self.after(140, self._handle_resize_redraw)

    def _handle_resize_redraw(self) -> None:
        self.resize_job = None
        if self.display_rows:
            self._draw_chart()

    def _price_to_y(self, value: float, top: float, bottom: float, price_min: float, price_max: float) -> float:
        return bottom - (value - price_min) / (price_max - price_min) * (bottom - top)

    def _fmt_price(self, value: object) -> str:
        return f"{float(value):.2f}"

    def _fmt_percent_value(self, value: object) -> str:
        if value is None:
            return "--"
        return f"{float(value):+.2f}%"

    def _fmt_volume(self, value: float) -> str:
        if value >= 100000000:
            return f"{value / 100000000:.2f}亿"
        if value >= 10000:
            return f"{value / 10000:.2f}万"
        return f"{value:.0f}"

    def _fmt_money(self, value: float) -> str:
        if value >= 100000000:
            return f"{value / 100000000:.2f}亿"
        if value >= 10000:
            return f"{value / 10000:.2f}万"
        return f"{value:.0f}"

    def _build_status(self) -> str:
        if not self.display_rows:
            return f"数据库: {DB_PATH.name}"

        first = self.display_rows[0]
        last = self.display_rows[-1]
        return (
            f"{first['symbol']}  {first['date']} 至 {last['date']}  "
            f"可见 {len(self.display_rows)} / 全部 {len(self.rows)} 根K线  |  滚轮缩放，拖动平移  |  数据库: {DB_PATH.name}"
        )

    def export_current_rows(self) -> None:
        if not self.display_rows:
            return

        output_path = filedialog.asksaveasfilename(
            title="导出 CSV",
            defaultextension=".csv",
            filetypes=[("CSV 文件", "*.csv"), ("所有文件", "*.*")],
            initialfile=f"{self.display_rows[-1]['symbol']}_visible_kline.csv",
        )
        if not output_path:
            return
        with open(output_path, "w", newline="", encoding="utf-8-sig") as file:
            writer = csv.DictWriter(file, fieldnames=COLUMNS)
            writer.writeheader()
            writer.writerows({key: row[key] for key in COLUMNS} for row in self.display_rows)

        self.status_var.set(f"已导出 {len(self.display_rows)} 行到 {output_path}")


def main() -> None:
    app = SequoiaChart()
    app.mainloop()


if __name__ == "__main__":
    main()
