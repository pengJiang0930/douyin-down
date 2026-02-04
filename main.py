import customtkinter as ctk
import webbrowser
import threading
import time
import asyncio
import json
from pathlib import Path
from typing import List, Optional
from tkinter import messagebox

from loguru import logger

from core import (
    DouyinScraper,
    VideoInfo,
    VideoDataParser,
    MetadataExporter,
    AsyncDownloader,
    DownloadStatus,
    URLParser,
    sanitize_filename
)
from utils.config import get_config_manager, get_config, parse_cookie_string
from utils.download_record import download_record_manager

# 配置日志
logger.add("dy_down.log", rotation="10 MB", encoding="utf-8")

# 初始化配置管理器
config_manager = get_config_manager()
app_config = config_manager.load()

# 设置全局外观
ctk.set_appearance_mode("System")
ctk.set_default_color_theme("blue")

# 定义配色方案
COLORS = {
    "primary": "#3B82F6",        # 主色
    "primary_hover": "#2563EB",  # 主色悬停
    "success": "#10B981",        # 成功色
    "success_hover": "#059669",  # 成功色悬停
    "warning": "#F59E0B",        # 警告色
    "warning_hover": "#D97706",  # 警告色悬停
    "danger": "#EF4444",         # 危险色
    "danger_hover": "#DC2626",   # 危险色悬停
    "bg_light": "#F9FAFB",       # 背景浅色
    "bg_card": "#FFFFFF",        # 卡片背景
    "text_primary": "#1F2937",   # 主要文字
    "text_secondary": "#6B7280", # 次要文字
    "border": "#E5E7EB",         # 边框色
    "header_bg": "#1E3A5F",      # Header背景
}


class DouyinDownloaderApp(ctk.CTk):
    def __init__(self):
        super().__init__()

        # 1. 窗口配置
        self.title("dy-down - 抖音用户视频批量下载工具")
        self.configure(fg_color=COLORS["bg_light"])
        self.minsize(800, 600)

        # 2. 布局初始化
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)

        # --- 状态变量 ---
        self.videos: List[VideoInfo] = []
        self.scraper: Optional[DouyinScraper] = None
        self.downloader: Optional[AsyncDownloader] = None
        self.is_parsing = False
        self.is_downloading = False

        # 多用户下载队列
        self.user_queue: List[dict] = []  # [{"author_name": str, "url": str}, ...]
        self.current_user_index: int = 0
        self.is_auto_downloading: bool = False

        # 从配置文件加载设置
        self.download_path = app_config.download_path
        self.proxy = app_config.proxy
        self.cookie = app_config.cookie
        self.separate_image_folder = app_config.separate_image_folder

        # --- 顶部区域 (Header) ---
        self._create_header()

        # --- 输入区域 (Input Section) ---
        self._create_input_section()

        # --- 状态与统计 (Status Section) ---
        self._create_status_section()

        # --- 下载控制和进度区域 (合并) ---
        self._create_control_and_progress_section()

        # --- 底部栏 (Bottom Bar) ---
        self._create_bottom_bar()

        # 窗口内容渲染完成后，调整为最小所需尺寸
        self.update_idletasks()
        self._adjust_to_minimum_size()

    def _adjust_to_minimum_size(self):
        """调整窗口为最小所需尺寸"""
        self.update_idletasks()
        # 获取窗口所需的最小尺寸
        # min_width = self.winfo_reqwidth()
        # min_height = self.winfo_reqheight()
        min_width = 800
        min_height = 650
        print(f"最小尺寸: {min_width}x{min_height}")
        # 设置窗口尺寸为最小所需尺寸
        self.geometry(f"{min_width}x{min_height}")
        # 将窗口居中显示在屏幕上
        self._center_window_on_screen(min_width, min_height)

    def _center_window_on_screen(self, width, height):
        """将窗口居中显示在屏幕上"""
        screen_width = self.winfo_screenwidth()
        screen_height = self.winfo_screenheight()
        x = (screen_width - width) // 2
        y = (screen_height - height) // 2
        self.geometry(f"{width}x{height}+{x}+{y}")

    def _center_child_window(self, window, width, height):
        """将子窗口居中显示在父窗口上"""
        self.update_idletasks()
        # 获取父窗口的位置和尺寸
        parent_x = self.winfo_x()
        parent_y = self.winfo_y()
        parent_width = self.winfo_width()
        parent_height = self.winfo_height()
        # 计算居中位置
        x = parent_x + (parent_width - width) // 2
        y = parent_y + (parent_height - height) // 2
        window.geometry(f"{width}x{height}+{x}+{y}")

    def _create_header(self):
        """创建顶部Header区域"""
        self.header_frame = ctk.CTkFrame(self, fg_color=COLORS["header_bg"], corner_radius=0, height=70)
        self.header_frame.grid(row=0, column=0, padx=0, pady=0, sticky="ew")
        self.header_frame.grid_propagate(False)
        
        # 标题容器
        title_container = ctk.CTkFrame(self.header_frame, fg_color="transparent", corner_radius=0)
        title_container.pack(side="left", padx=30, pady=15)
        
        # 主标题
        self.title_label = ctk.CTkLabel(
            title_container, 
            text="dy-down", 
            font=ctk.CTkFont(size=26, weight="bold"), 
            text_color="white"
        )
        self.title_label.pack(side="left")
        
        # 版本号
        self.ver_label = ctk.CTkLabel(
            title_container, 
            text="v1.0.0", 
            font=ctk.CTkFont(size=13), 
            text_color="#94A3B8"
        )
        self.ver_label.pack(side="left", padx=(10, 0))
        
        # 副标题
        self.subtitle_label = ctk.CTkLabel(
            title_container, 
            text="抖音用户视频批量下载工具", 
            font=ctk.CTkFont(size=12), 
            text_color="#CBD5E1"
        )
        self.subtitle_label.pack(side="left", padx=(15, 0))
        
        # GitHub按钮
        self.github_btn = ctk.CTkButton(
            self.header_frame, 
            text="📦 GitHub", 
            width=110, 
            height=38, 
            font=ctk.CTkFont(size=13, weight="bold"),
            fg_color="transparent",
            hover_color="#334155",
            border_width=1,
            border_color="#475569",
            corner_radius=10,
            command=lambda: webbrowser.open("https://github.com/")
        )
        self.github_btn.pack(side="right", padx=30, pady=15)

    def _create_input_section(self):
        """创建输入区域"""
        self.input_frame = ctk.CTkFrame(
            self,
            fg_color=COLORS["bg_card"],
            corner_radius=16,
            border_width=1,
            border_color=COLORS["border"]
        )
        self.input_frame.grid(row=1, column=0, padx=30, pady=(25, 15), sticky="ew")

        # 区域标题
        input_label = ctk.CTkLabel(
            self.input_frame,
            text="🔗 用户主页链接",
            font=ctk.CTkFont(size=15, weight="bold"),
            text_color=COLORS["text_primary"]
        )
        input_label.pack(anchor="w", padx=20, pady=(20, 10))

        # 输入容器
        input_container = ctk.CTkFrame(self.input_frame, fg_color="transparent")
        input_container.pack(fill="x", padx=20, pady=(0, 12))

        # URL输入框
        self.url_input = ctk.CTkEntry(
            input_container,
            placeholder_text="https://www.douyin.com/user/xxx 或 https://v.douyin.com/xxx",
            height=48,
            font=ctk.CTkFont(size=13),
            border_width=2,
            corner_radius=12,
            border_color=COLORS["border"],
            fg_color=COLORS["bg_light"]
        )
        self.url_input.pack(side="left", padx=(0, 12), fill="x", expand=True)

        # 按钮容器
        btn_container = ctk.CTkFrame(input_container, fg_color="transparent")
        btn_container.pack(side="left")

        # 历史记录按钮
        self.history_btn = ctk.CTkButton(
            btn_container,
            text="📜 历史记录",
            width=120,
            height=48,
            font=ctk.CTkFont(size=14, weight="bold"),
            fg_color=COLORS["bg_light"],
            hover_color="#E5E7EB",
            text_color=COLORS["text_primary"],
            border_width=1,
            border_color=COLORS["border"],
            corner_radius=12,
            command=self.open_history_window
        )
        self.history_btn.pack(side="left", padx=(0, 8))

        # 解析按钮
        self.parse_btn = ctk.CTkButton(
            btn_container,
            text="🔍 解析用户",
            width=130,
            height=48,
            font=ctk.CTkFont(size=14, weight="bold"),
            fg_color=COLORS["primary"],
            hover_color=COLORS["primary_hover"],
            corner_radius=12,
            command=self.parse_user_thread
        )
        self.parse_btn.pack(side="left", padx=(0, 8))

        # 一键采集按钮
        self.auto_download_btn = ctk.CTkButton(
            btn_container,
            text="⚡ 一键采集",
            width=130,
            height=48,
            font=ctk.CTkFont(size=14, weight="bold"),
            fg_color=COLORS["success"],
            hover_color=COLORS["success_hover"],
            corner_radius=12,
            command=self.auto_download_thread
        )
        self.auto_download_btn.pack(side="left")

        # 用户队列显示栏
        self.user_queue_display_frame = ctk.CTkFrame(self.input_frame, fg_color=COLORS["bg_light"], corner_radius=8)
        self.user_queue_display_frame.pack(fill="x", padx=20, pady=(0, 15))

        # 队列标签
        self.user_queue_display_label = ctk.CTkLabel(
            self.user_queue_display_frame,
            text="📋 待处理用户: 无",
            font=ctk.CTkFont(size=12),
            text_color=COLORS["text_secondary"]
        )
        self.user_queue_display_label.pack(anchor="w", padx=12, pady=10)

    def _create_status_section(self):
        """创建状态统计区域"""
        self.status_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.status_frame.grid(row=2, column=0, padx=30, pady=10, sticky="ew")

        # 状态卡片
        status_card = ctk.CTkFrame(
            self.status_frame,
            fg_color="#ECFDF5",  # 浅绿色背景
            corner_radius=12,
            border_width=1,
            border_color="#A7F3D0"
        )
        status_card.pack(fill="x", padx=0, pady=0)

        # 左侧：状态图标和文字
        status_left = ctk.CTkFrame(status_card, fg_color="transparent")
        status_left.pack(side="left", padx=20, pady=12)

        self.status_icon = ctk.CTkLabel(
            status_left,
            text="✓",
            font=ctk.CTkFont(size=18, weight="bold"),
            text_color=COLORS["success"]
        )
        self.status_icon.pack(side="left", padx=(0, 8))

        self.status_text = ctk.CTkLabel(
            status_left,
            text="准备就绪",
            text_color=COLORS["success"],
            font=ctk.CTkFont(size=14, weight="bold")
        )
        self.status_text.pack(side="left")

        # 中间：用户队列显示
        self.user_queue_frame = ctk.CTkFrame(status_card, fg_color="transparent")
        self.user_queue_frame.pack(side="left", padx=(30, 0), fill="x", expand=True)

        self.user_queue_label = ctk.CTkLabel(
            self.user_queue_frame,
            text="",
            font=ctk.CTkFont(size=12),
            text_color=COLORS["text_secondary"]
        )
        self.user_queue_label.pack(side="left")

        # 右侧：作品数量统计
        self.video_count_label = ctk.CTkLabel(
            status_card,
            text="已发现作品: 0",
            text_color=COLORS["text_secondary"],
            font=ctk.CTkFont(size=13)
        )
        self.video_count_label.pack(side="right", padx=20, pady=12)

    def _create_control_and_progress_section(self):
        """创建下载控制和进度区域（合并）"""
        self.control_frame = ctk.CTkFrame(
            self, 
            fg_color=COLORS["bg_card"], 
            corner_radius=16,
            border_width=1,
            border_color=COLORS["border"]
        )
        self.control_frame.grid(row=3, column=0, padx=30, pady=15, sticky="ew")
        
        # 区域标题
        control_label = ctk.CTkLabel(
            self.control_frame, 
            text="⚙️ 下载控制", 
            font=ctk.CTkFont(size=15, weight="bold"), 
            text_color=COLORS["text_primary"]
        )
        control_label.pack(anchor="w", padx=20, pady=(20, 15))
        
        # ========== 第一行：控制按钮和并发控制 ==========
        first_row = ctk.CTkFrame(self.control_frame, fg_color="transparent")
        first_row.pack(fill="x", padx=20, pady=(0, 15))
        
        # 左侧：按钮容器
        btn_container = ctk.CTkFrame(first_row, fg_color="transparent")
        btn_container.pack(side="left")
        
        # 开始下载按钮
        self.start_btn = ctk.CTkButton(
            btn_container, 
            text="▶ 开始下载", 
            width=130, 
            height=42, 
            font=ctk.CTkFont(size=14, weight="bold"),
            fg_color=COLORS["success"],
            hover_color=COLORS["success_hover"],
            corner_radius=10,
            command=self.start_download
        )
        self.start_btn.pack(side="left", padx=(0, 8))
        
        # 暂停按钮
        self.pause_btn = ctk.CTkButton(
            btn_container, 
            text="⏸ 暂停", 
            width=130, 
            height=42, 
            font=ctk.CTkFont(size=14, weight="bold"),
            fg_color=COLORS["warning"],
            hover_color=COLORS["warning_hover"],
            corner_radius=10,
            command=self.pause_download
        )
        self.pause_btn.pack(side="left", padx=8)
        
        # 停止按钮
        self.stop_btn = ctk.CTkButton(
            btn_container, 
            text="⏹ 停止", 
            width=130, 
            height=42, 
            font=ctk.CTkFont(size=14, weight="bold"),
            fg_color=COLORS["danger"],
            hover_color=COLORS["danger_hover"],
            corner_radius=10,
            command=self.stop_download
        )
        self.stop_btn.pack(side="left", padx=8)
        
        # 右侧：并发数控制
        concurrency_frame = ctk.CTkFrame(first_row, fg_color="transparent")
        concurrency_frame.pack(side="right", padx=(20, 0))
        
        # 并发数标签
        concurrency_label = ctk.CTkLabel(
            concurrency_frame,
            text="并发数:",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color=COLORS["text_primary"]
        )
        concurrency_label.pack(side="left", padx=(0, 8))
        
        # 滑块
        self.concurrency_slider = ctk.CTkSlider(
            concurrency_frame, 
            from_=1, 
            to=20, 
            number_of_steps=19, 
            width=150, 
            height=6,
            button_color=COLORS["primary"],
            button_hover_color=COLORS["primary_hover"],
            progress_color=COLORS["primary"],
            command=self.update_concurrency
        )
        self.concurrency_slider.set(5)
        self.concurrency_slider.pack(side="left")
        
        # 数值显示
        self.concurrency_label = ctk.CTkLabel(
            concurrency_frame, 
            text="5", 
            font=ctk.CTkFont(size=14, weight="bold"), 
            text_color=COLORS["primary"],
            width=25
        )
        self.concurrency_label.pack(side="left", padx=(8, 0))
        
        # ========== 第二行：下载进度 ==========
        progress_row = ctk.CTkFrame(self.control_frame, fg_color="transparent")
        progress_row.pack(fill="x", padx=20, pady=(0, 20))
        
        # 进度信息行
        progress_info = ctk.CTkFrame(progress_row, fg_color="transparent")
        progress_info.pack(fill="x", pady=(0, 8))
        
        # 进度百分比
        self.progress_percent = ctk.CTkLabel(
            progress_info,
            text="0%",
            font=ctk.CTkFont(size=20, weight="bold"),
            text_color=COLORS["primary"]
        )
        self.progress_percent.pack(side="left")
        
        # 进度详情
        self.progress_detail = ctk.CTkLabel(
            progress_info,
            text="等待开始...",
            font=ctk.CTkFont(size=12),
            text_color=COLORS["text_secondary"]
        )
        self.progress_detail.pack(side="left", padx=(10, 0))
        
        # 速度显示
        self.speed_label = ctk.CTkLabel(
            progress_info,
            text="-- MB/s",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color=COLORS["text_primary"]
        )
        self.speed_label.pack(side="right")
        
        # 进度条
        self.progress_bar = ctk.CTkProgressBar(
            progress_row, 
            height=24, 
            corner_radius=12,
            progress_color=COLORS["success"],
            fg_color="#E5E7EB"
        )
        self.progress_bar.set(0)
        self.progress_bar.pack(fill="x")

    def _create_bottom_bar(self):
        """创建底部栏"""
        self.bottom_frame = ctk.CTkFrame(
            self, 
            height=60, 
            fg_color="#F3F4F6", 
            corner_radius=0
        )
        self.bottom_frame.grid(row=5, column=0, padx=0, pady=0, sticky="ew")
        self.bottom_frame.grid_propagate(False)
        
        # 状态日志（左侧）
        self.log_status = ctk.CTkLabel(
            self.bottom_frame, 
            text="💡 应用已启动，请输入用户主页链接开始解析", 
            text_color=COLORS["text_secondary"], 
            font=ctk.CTkFont(size=12)
        )
        self.log_status.pack(side="left", padx=25, pady=15)
        
        # 按钮容器（右侧）
        button_container = ctk.CTkFrame(self.bottom_frame, fg_color="transparent")
        button_container.pack(side="right", padx=20, pady=10)
        
        # 打开下载文件夹按钮
        self.open_folder_btn = ctk.CTkButton(
            button_container,
            text="📁 下载文件夹",
            width=130,
            height=38,
            font=ctk.CTkFont(size=12),
            fg_color=COLORS["bg_card"],
            hover_color="#E5E7EB",
            text_color=COLORS["text_primary"],
            border_width=1,
            border_color=COLORS["border"],
            corner_radius=10,
            command=self.open_download_folder
        )
        self.open_folder_btn.pack(side="left", padx=6)
        
        # 打开日志文件按钮
        self.open_log_btn = ctk.CTkButton(
            button_container,
            text="📄 查看日志",
            width=130,
            height=38,
            font=ctk.CTkFont(size=12),
            fg_color=COLORS["bg_card"],
            hover_color="#E5E7EB",
            text_color=COLORS["text_primary"],
            border_width=1,
            border_color=COLORS["border"],
            corner_radius=10,
            command=self.open_log_file
        )
        self.open_log_btn.pack(side="left", padx=6)
        
        # 设置按钮
        self.settings_btn = ctk.CTkButton(
            button_container, 
            text="⚙️ 设置", 
            width=100, 
            height=38, 
            font=ctk.CTkFont(size=13),
            fg_color=COLORS["bg_card"],
            hover_color="#E5E7EB",
            text_color=COLORS["text_primary"],
            border_width=1,
            border_color=COLORS["border"],
            corner_radius=10,
            command=self.open_config
        )
        self.settings_btn.pack(side="left", padx=6)

    def open_download_folder(self):
        """打开下载文件夹"""
        import os
        import subprocess
        
        path = Path(self.download_path)
        path.mkdir(parents=True, exist_ok=True)
        
        if os.name == 'nt':  # Windows
            subprocess.run(['explorer', str(path)])
        elif os.name == 'posix':  # macOS/Linux
            subprocess.run(['open', str(path)])

    def open_log_file(self):
        """打开日志文件"""
        import os
        import subprocess
        
        log_path = Path("dy_down.log")
        if not log_path.exists():
            # 创建空日志文件
            log_path.write_text("", encoding="utf-8")
        
        if os.name == 'nt':  # Windows
            os.startfile(str(log_path))
        elif os.name == 'posix':  # macOS/Linux
            subprocess.run(['open', str(log_path)])

    def log(self, message):
        """添加日志到文件"""
        logger.info(message)

    def update_concurrency(self, value):
        """更新并发数显示"""
        self.concurrency_label.configure(text=str(int(value)))

    def open_history_window(self):
        """打开历史记录窗口"""
        history_window = ctk.CTkToplevel(self)
        history_window.title("下载历史记录")
        history_window.transient(self)
        history_window.grab_set()
        # 居中显示在父窗口上
        self._center_child_window(history_window, 850, 450)
        
        # 主容器
        main_frame = ctk.CTkFrame(history_window, fg_color="transparent")
        main_frame.pack(fill="both", expand=True, padx=15, pady=15)
        
        # 标题
        title_label = ctk.CTkLabel(
            main_frame,
            text="📜 下载历史记录",
            font=ctk.CTkFont(size=18, weight="bold"),
            text_color=COLORS["text_primary"]
        )
        title_label.pack(anchor="w", pady=(0, 10))
        
        # 加载历史记录数据
        history_data = self._load_history_data()
        
        if not history_data:
            # 无记录提示
            empty_label = ctk.CTkLabel(
                main_frame,
                text="暂无下载记录",
                font=ctk.CTkFont(size=14),
                text_color=COLORS["text_secondary"]
            )
            empty_label.pack(expand=True)
        else:
            # 存储选中的记录
            selected_records = set()
            
            # 表格容器
            table_container = ctk.CTkFrame(main_frame, fg_color="transparent")
            table_container.pack(fill="both", expand=True)
            
            # 创建表格头部
            header_frame = ctk.CTkFrame(table_container, fg_color=COLORS["bg_light"], corner_radius=6, height=32)
            header_frame.pack(fill="x", pady=(0, 2))
            header_frame.pack_propagate(False)
            
            # 表头列宽定义
            col_widths = [30, 140, 80, 150, 380]
            headers = ["", "用户名", "数量", "最后下载时间", "最后视频ID"]
            
            for header, width in zip(headers, col_widths):
                label = ctk.CTkLabel(
                    header_frame,
                    text=header,
                    font=ctk.CTkFont(size=11, weight="bold"),
                    text_color=COLORS["text_primary"],
                    width=width
                )
                label.pack(side="left", padx=(5, 0), pady=6)
            
            # 创建滚动区域
            scroll_frame = ctk.CTkScrollableFrame(
                table_container,
                fg_color="transparent",
                corner_radius=0
            )
            scroll_frame.pack(fill="both", expand=True)
            
            # 存储所有复选框变量
            checkbox_vars = []
            
            def toggle_select_all():
                """全选/取消全选"""
                all_selected = len(selected_records) == len(history_data)
                if all_selected:
                    # 取消全选
                    selected_records.clear()
                    for var in checkbox_vars:
                        var.set(0)
                else:
                    # 全选
                    for i, record in enumerate(history_data):
                        selected_records.add(record["author_name"])
                        checkbox_vars[i].set(1)
            
            def on_checkbox_change(author_name, var):
                """复选框状态改变回调"""
                if var.get():
                    selected_records.add(author_name)
                else:
                    selected_records.discard(author_name)
            
            # 显示历史记录
            for record in history_data:
                row_frame = ctk.CTkFrame(scroll_frame, fg_color=COLORS["bg_card"], corner_radius=4, height=28)
                row_frame.pack(fill="x", pady=(0, 2))
                row_frame.pack_propagate(False)
                
                # 复选框
                checkbox_var = ctk.IntVar(value=0)
                checkbox_vars.append(checkbox_var)
                
                checkbox = ctk.CTkCheckBox(
                    row_frame,
                    text="",
                    variable=checkbox_var,
                    width=20,
                    height=20,
                    checkbox_width=16,
                    checkbox_height=16,
                    corner_radius=3,
                    border_width=2,
                    command=lambda name=record["author_name"], var=checkbox_var: on_checkbox_change(name, var)
                )
                checkbox.pack(side="left", padx=8, pady=4)
                
                # 用户名
                name_label = ctk.CTkLabel(
                    row_frame,
                    text=record["author_name"],
                    font=ctk.CTkFont(size=11),
                    text_color=COLORS["text_primary"],
                    width=140
                )
                name_label.pack(side="left", padx=(0, 5), pady=4)
                
                # 采集数量
                count_label = ctk.CTkLabel(
                    row_frame,
                    text=str(record["download_count"]),
                    font=ctk.CTkFont(size=11),
                    text_color=COLORS["text_primary"],
                    width=80
                )
                count_label.pack(side="left", padx=5, pady=4)
                
                # 最后下载时间
                time_label = ctk.CTkLabel(
                    row_frame,
                    text=record["last_download_time"],
                    font=ctk.CTkFont(size=11),
                    text_color=COLORS["text_secondary"],
                    width=150
                )
                time_label.pack(side="left", padx=5, pady=4)
                
                # 最后采集视频ID
                id_label = ctk.CTkLabel(
                    row_frame,
                    text=record["last_aweme_id"],
                    font=ctk.CTkFont(size=10),
                    text_color=COLORS["text_secondary"],
                    width=380
                )
                id_label.pack(side="left", padx=5, pady=4)
            
            # 底部按钮区域
            button_frame = ctk.CTkFrame(main_frame, fg_color="transparent")
            button_frame.pack(fill="x", pady=(10, 0))

            # 全选按钮
            select_all_btn = ctk.CTkButton(
                button_frame,
                text="☑ 全选",
                width=80,
                height=32,
                font=ctk.CTkFont(size=12),
                fg_color=COLORS["bg_light"],
                hover_color="#E5E7EB",
                text_color=COLORS["text_primary"],
                border_width=1,
                border_color=COLORS["border"],
                corner_radius=8,
                command=toggle_select_all
            )
            select_all_btn.pack(side="left", padx=(0, 10))

            # 选中数量显示
            count_label = ctk.CTkLabel(
                button_frame,
                text="已选择: 0",
                font=ctk.CTkFont(size=12),
                text_color=COLORS["text_secondary"]
            )
            count_label.pack(side="left")

            def update_count_label():
                """更新选中数量显示"""
                count_label.configure(text=f"已选择: {len(selected_records)}")
                # 根据选择状态启用/禁用确定按钮
                if len(selected_records) > 0:
                    confirm_btn.configure(state="normal", fg_color=COLORS["success"], hover_color=COLORS["success_hover"])
                else:
                    confirm_btn.configure(state="disabled", fg_color=COLORS["text_secondary"], hover_color=COLORS["text_secondary"])
                button_frame.after(100, update_count_label)

            # 关闭按钮
            close_btn = ctk.CTkButton(
                button_frame,
                text="取消",
                width=80,
                height=32,
                font=ctk.CTkFont(size=12),
                fg_color=COLORS["bg_light"],
                hover_color="#E5E7EB",
                text_color=COLORS["text_primary"],
                border_width=1,
                border_color=COLORS["border"],
                corner_radius=8,
                command=history_window.destroy
            )
            close_btn.pack(side="right", padx=(10, 0))

            # 确定按钮（初始禁用）
            confirm_btn = ctk.CTkButton(
                button_frame,
                text="✓ 确定",
                width=80,
                height=32,
                font=ctk.CTkFont(size=12, weight="bold"),
                fg_color=COLORS["text_secondary"],
                hover_color=COLORS["text_secondary"],
                text_color="white",
                corner_radius=8,
                state="disabled",
                command=lambda: self._on_history_confirm(selected_records, history_window)
            )
            confirm_btn.pack(side="right")

            update_count_label()

    def _load_history_data(self) -> list:
        """加载历史记录数据"""
        history_data = []

        try:
            record_dir = Path("./downloads/.records")
            if not record_dir.exists():
                return history_data

            for record_file in record_dir.glob("*_record.json"):
                try:
                    with open(record_file, 'r', encoding='utf-8') as f:
                        data = json.load(f)

                    if not data:
                        continue

                    # 提取作者名（去掉 _record.json 后缀）
                    author_name = record_file.stem.replace("_record", "")

                    # 统计下载数量
                    download_count = len(data)

                    # 获取最后下载时间、视频ID和用户URL
                    last_download_time = ""
                    last_aweme_id = ""
                    user_url = ""

                    for aweme_id, record in data.items():
                        if isinstance(record, dict):
                            if "download_time" in record and record["download_time"] > last_download_time:
                                last_download_time = record["download_time"]
                                last_aweme_id = aweme_id
                            if "user_url" in record and record["user_url"]:
                                user_url = record["user_url"]

                    history_data.append({
                        "author_name": author_name,
                        "download_count": download_count,
                        "last_download_time": last_download_time or "未知",
                        "last_aweme_id": last_aweme_id or "无",
                        "user_url": user_url
                    })
                except Exception as e:
                    logger.error(f"读取记录文件失败 {record_file}: {e}")
                    continue

            # 按最后下载时间排序（最新的在前）
            history_data.sort(key=lambda x: x["last_download_time"], reverse=True)

        except Exception as e:
            logger.error(f"加载历史记录失败: {e}")

        return history_data

    def _on_history_confirm(self, selected_records: set, history_window):
        """历史记录确定按钮回调"""
        if not selected_records:
            return

        # 获取选中用户的URL
        selected_urls = []
        for author_name in selected_records:
            url = download_record_manager.get_user_url(author_name)
            if url:
                selected_urls.append({
                    "author_name": author_name,
                    "url": url
                })

        if not selected_urls:
            messagebox.showwarning("提示", "选中的用户没有保存的URL信息")
            return

        # 关闭历史窗口
        history_window.destroy()

        # 将选中的用户URL设置到主页
        self._set_selected_users(selected_urls)

    def _set_selected_users(self, selected_urls: list):
        """设置选中的用户到主页"""
        if len(selected_urls) == 1:
            # 单个用户，直接填入输入框
            self.url_input.delete(0, "end")
            self.url_input.insert(0, selected_urls[0]["url"])
            self.user_queue = selected_urls
            self.current_user_index = 0
            self._update_user_queue_display()
            self.log(f"已加载用户: {selected_urls[0]['author_name']}")
        else:
            # 多个用户，显示在用户列表中
            self.user_queue = selected_urls
            self.current_user_index = 0
            self._update_user_queue_display()
            self.log(f"已加载 {len(selected_urls)} 个用户到下载队列")

    def _update_user_queue_display(self):
        """更新用户队列显示"""
        if not self.user_queue:
            self.user_queue_label.configure(text="")
            self._update_user_queue_display_bar()
            return

        total = len(self.user_queue)
        current = self.current_user_index + 1 if self.current_user_index < total else total

        if total == 1:
            # 单个用户
            self.user_queue_label.configure(
                text=f"当前用户: {self.user_queue[0]['author_name']}"
            )
        else:
            # 多个用户
            user_names = [u['author_name'] for u in self.user_queue]
            queue_text = f"队列 ({current}/{total}): {' → '.join(user_names)}"
            self.user_queue_label.configure(text=queue_text)

        # 更新输入区域下方的用户队列显示栏
        self._update_user_queue_display_bar()

    def _update_user_queue_display_bar(self):
        """更新输入区域下方的用户队列显示栏"""
        if not self.user_queue:
            self.user_queue_display_label.configure(text="📋 待处理用户: 无")
            self.user_queue_display_frame.configure(fg_color=COLORS["bg_light"])
            return

        total = len(self.user_queue)
        current = self.current_user_index

        # 构建显示文本，标注当前正在处理的用户
        display_parts = []
        for i, user in enumerate(self.user_queue):
            if i < current:
                # 已完成
                display_parts.append(f"✓ {user['author_name']}")
            elif i == current:
                # 当前处理中
                display_parts.append(f"▶ {user['author_name']}")
            else:
                # 待处理
                display_parts.append(f"○ {user['author_name']}")

        queue_text = " → ".join(display_parts)
        self.user_queue_display_label.configure(text=f"📋 待处理用户: {queue_text}")

        # 根据状态改变背景色
        if current >= total:
            # 全部完成
            self.user_queue_display_frame.configure(fg_color="#ECFDF5")  # 浅绿色
        elif current > 0:
            # 进行中
            self.user_queue_display_frame.configure(fg_color="#FEF3C7")  # 浅黄色
        else:
            # 未开始
            self.user_queue_display_frame.configure(fg_color=COLORS["bg_light"])

    def auto_download_thread(self):
        """一键采集（解析+下载）"""
        if self.is_parsing or self.is_downloading:
            messagebox.showwarning("警告", "正在处理中，请稍候...")
            return

        # 检查是否有用户队列
        if not self.user_queue:
            # 没有队列，使用当前输入框的URL
            url = self.url_input.get().strip()
            if not url:
                messagebox.showwarning("警告", "请输入用户主页链接或从历史记录选择用户")
                return
            if not URLParser.is_valid_douyin_url(url):
                messagebox.showwarning("警告", "请输入有效的抖音链接")
                return
            # 创建单用户队列
            self.user_queue = [{"author_name": "未知用户", "url": url}]
            self.current_user_index = 0
            self._update_user_queue_display()

        # 开始自动采集流程
        threading.Thread(target=self._run_auto_download_async, daemon=True).start()

    def _run_auto_download_async(self):
        """运行异步自动采集任务"""
        asyncio.run(self._auto_download_users())

    async def _auto_download_users(self):
        """自动采集所有用户（复用现有解析和下载逻辑）"""
        self.is_auto_downloading = True

        try:
            while self.current_user_index < len(self.user_queue):
                current_user = self.user_queue[self.current_user_index]

                # 更新显示
                self.after(0, lambda: self._update_user_queue_display())
                self.after(0, lambda u=current_user: self.log(f"开始处理用户: {u['author_name']}"))

                # 设置当前用户URL
                self.after(0, lambda u=current_user: self.url_input.delete(0, "end"))
                self.after(0, lambda u=current_user: self.url_input.insert(0, u["url"]))

                # 等待UI更新
                await asyncio.sleep(0.5)

                # 步骤1: 解析用户（复用现有方法）
                self.videos = []
                try:
                    await self._parse_user()

                    # 更新用户名（从解析结果中获取）
                    if self.videos and len(self.videos) > 0:
                        actual_name = self.videos[0].author_name
                        if actual_name != current_user["author_name"]:
                            current_user["author_name"] = actual_name
                            self.after(0, lambda: self._update_user_queue_display())

                    # 等待解析完成
                    while self.is_parsing:
                        await asyncio.sleep(0.1)

                    # 检查解析是否成功
                    if not self.videos:
                        self.after(0, lambda u=current_user: self.log(
                            f"用户 {u['author_name']} 解析失败，跳过下载"
                        ))
                        self.current_user_index += 1
                        self.after(0, lambda: self._update_user_queue_display())
                        continue

                    # 步骤2: 下载（复用现有方法）
                    await self._download_videos()

                    # 等待下载完成
                    while self.is_downloading:
                        await asyncio.sleep(0.1)

                except Exception as e:
                    error_msg = str(e)
                    logger.error(f"处理用户 {current_user['author_name']} 失败: {error_msg}")
                    self.after(0, lambda u=current_user, e=error_msg: self.log(
                        f"用户 {u['author_name']} 处理失败: {e}"
                    ))

                # 移动到下一个用户
                self.current_user_index += 1
                self.after(0, lambda: self._update_user_queue_display())

            # 所有用户处理完成
            self.after(0, lambda: self.log("所有用户处理完成！"))
            self.after(0, lambda: messagebox.showinfo(
                "完成", f"已完成 {len(self.user_queue)} 个用户的采集下载"
            ))

        finally:
            self.is_auto_downloading = False

    def parse_user_thread(self):
        """在新线程中启动解析"""
        if self.is_parsing:
            messagebox.showwarning("警告", "正在解析中，请稍候...")
            return
            
        url = self.url_input.get().strip()
        if not url:
            self.status_text.configure(text="错误：请输入URL", text_color=COLORS["danger"])
            self.log("错误：请输入用户主页 URL")
            return
        
        # 验证 URL
        if not URLParser.is_valid_douyin_url(url):
            self.status_text.configure(text="错误：无效的抖音链接", text_color=COLORS["danger"])
            self.log("错误：请输入有效的抖音用户主页链接")
            return
        
        threading.Thread(target=self._run_parse_async, daemon=True).start()

    def _run_parse_async(self):
        """运行异步解析任务"""
        asyncio.run(self._parse_user())

    async def _parse_user(self):
        """解析用户视频"""
        self.is_parsing = True
        self.videos = []
        
        try:
            self.after(0, lambda: self.status_text.configure(text="正在启动浏览器...", text_color=COLORS["primary"]))
            self.after(0, lambda: self.status_icon.configure(text="⟳", text_color=COLORS["primary"]))
            self.log("正在启动浏览器...")
            
            url = self.url_input.get().strip()
            
            # 创建 scraper 实例
            cookie_to_use = self.cookie if self.cookie else None
            if cookie_to_use:
                self.log("使用已保存的 Cookie 进行登录...")
            
            self.scraper = DouyinScraper(
                headless=True,
                proxy=self.proxy if self.proxy else None,
                cookie=cookie_to_use,
                on_progress_callback=self._on_parse_progress
            )
            
            await self.scraper.start()
            
            self.after(0, lambda: self.status_text.configure(text="正在解析用户视频...", text_color=COLORS["primary"]))
            self.after(0, lambda: self.log(f"开始解析链接: {url}"))
            
            # 获取视频列表
            videos = await self.scraper.fetch_user_videos(url)
            self.videos = videos
            
            # 统计视频和图片数量
            video_count = sum(1 for v in videos if not v.is_image_work)
            image_count = sum(1 for v in videos if v.is_image_work)
            
            # 更新 UI
            self.after(0, lambda: self._on_parse_complete(video_count, image_count))
            
        except Exception as e:
            error_msg = str(e)
            logger.error(f"解析失败: {error_msg}")
            self.after(0, lambda: self._on_parse_error(error_msg))
        finally:
            if self.scraper:
                await self.scraper.close()
            self.is_parsing = False

    def _on_parse_progress(self, current_count: int, max_count: int):
        """解析进度回调"""
        def update():
            self.video_count_label.configure(text=f"已发现作品: {current_count}")
            self.log_status.configure(text=f"正在解析... 已发现 {current_count} 个作品")
            # 每采集到5个作品就输出一次日志
            if current_count > 0 and current_count % 5 == 0:
                self.log(f"已采集 {current_count} 个作品...")
        self.after(0, update)

    def _on_parse_complete(self, video_count: int, image_count: int):
        """解析完成回调"""
        total_count = video_count + image_count
        self.status_text.configure(text="解析完成", text_color=COLORS["success"])
        self.status_icon.configure(text="✓", text_color=COLORS["success"])
        self.video_count_label.configure(text=f"共 {total_count} 个作品")
        self.log(f"成功获取用户数据，共 {video_count} 个视频，{image_count} 个图作品")
        self.log_status.configure(text=f"解析完成：{video_count} 个视频，{image_count} 个图作品")

    def _on_parse_error(self, error_msg: str):
        """解析错误回调"""
        self.status_text.configure(text=f"解析失败", text_color=COLORS["danger"])
        self.status_icon.configure(text="✗", text_color=COLORS["danger"])
        self.log(f"解析失败: {error_msg}")
        self.log_status.configure(text=f"解析失败: {error_msg[:50]}...")

    def start_download(self):
        """开始下载"""
        if not self.videos:
            messagebox.showwarning("警告", "请先解析用户视频")
            return
            
        if self.is_downloading:
            messagebox.showwarning("警告", "下载正在进行中")
            return
        
        threading.Thread(target=self._run_download_async, daemon=True).start()

    def _run_download_async(self):
        """运行异步下载任务"""
        asyncio.run(self._download_videos())

    async def _download_videos(self):
        """下载所有视频和图片作品"""
        self.is_downloading = True
        
        try:
            # 统计视频和图片数量
            video_count = sum(1 for v in self.videos if not v.is_image_work)
            image_work_count = sum(1 for v in self.videos if v.is_image_work)
            total_count = len(self.videos)
            
            self.after(0, lambda: self.status_text.configure(text="正在下载...", text_color=COLORS["primary"]))
            self.after(0, lambda: self.status_icon.configure(text="▼", text_color=COLORS["primary"]))
            self.after(0, lambda: self.log(f"开始下载：{video_count} 个视频，{image_work_count} 个图作品..."))
            
            concurrency = int(self.concurrency_slider.get())
            
            # 创建下载器
            self.downloader = AsyncDownloader(
                output_dir=self.download_path,
                concurrency=concurrency,
                proxy=self.proxy if self.proxy else None
            )
            
            async with self.downloader:
                # 添加下载任务
                skipped_count = 0
                skipped_by_record = 0
                
                # 用于跟踪每个作品的下载任务
                work_tracking = {}
                
                for i, video in enumerate(self.videos):
                    author_folder = sanitize_filename(video.author_name)
                    
                    # 首先检查作品ID是否已下载
                    if download_record_manager.is_downloaded(video.author_name, video.aweme_id):
                        skipped_by_record += 1
                        continue
                    
                    # 获取作品描述（标题），限制长度
                    desc = video.desc.strip() if video.desc else ""
                    # 清理描述中的特殊字符和换行
                    desc = desc.replace('\n', ' ').replace('\r', ' ').replace('/', '_').replace('\\', '_')
                    if len(desc) > 30:  # 限制描述长度
                        desc = desc[:30]
                    
                    # 初始化作品跟踪信息
                    work_key = (video.author_name, video.aweme_id)
                    work_tracking[work_key] = {
                        'work_type': 'image' if video.is_image_work else 'video',
                        'file_paths': [],
                        'task_ids': []
                    }
                    
                    # 构建文件路径（用于文件已存在的情况）
                    base_dir = Path(self.download_path) / author_folder
                    
                    if video.is_image_work:
                        # 图片作品处理
                        if self.separate_image_folder:
                            # 为每个图片作品创建单独文件夹
                            # 文件夹名包含描述
                            if desc:
                                work_folder = f"{sanitize_filename(video.author_name)}_{desc}_{video.aweme_id}"
                            else:
                                work_folder = f"{sanitize_filename(video.author_name)}_{video.create_time}_{video.aweme_id}"
                            work_folder = sanitize_filename(work_folder)
                            
                            for img_idx, img_url in enumerate(video.image_urls):
                                filename = f"{img_idx + 1}"
                                task = self.downloader.add_task(
                                    task_id=f"image_{i}_{img_idx}",
                                    url=img_url,
                                    filename=filename,
                                    subfolder=f"{author_folder}/{work_folder}"
                                )
                                if task is None:
                                    skipped_count += 1
                                    # 文件已存在，手动构建路径并记录
                                    file_path = base_dir / work_folder / f"{filename}.jpg"
                                    work_tracking[work_key]['file_paths'].append(str(file_path))
                                    work_tracking[work_key]['task_ids'].append(f"image_{i}_{img_idx}")
                                else:
                                    work_tracking[work_key]['file_paths'].append(str(task.filepath))
                                    work_tracking[work_key]['task_ids'].append(f"image_{i}_{img_idx}")
                        else:
                            # 图片和视频保存在同一目录
                            for img_idx, img_url in enumerate(video.image_urls):
                                if desc:
                                    filename = f"{video.author_name}_{desc}_{video.aweme_id}_{img_idx + 1}"
                                else:
                                    filename = f"{video.author_name}_{video.create_time}_{video.aweme_id}_{img_idx + 1}"
                                filename = sanitize_filename(filename)
                                task = self.downloader.add_task(
                                    task_id=f"image_{i}_{img_idx}",
                                    url=img_url,
                                    filename=filename,
                                    subfolder=author_folder
                                )
                                if task is None:
                                    skipped_count += 1
                                    # 文件已存在，手动构建路径并记录
                                    file_path = base_dir / f"{filename}.jpg"
                                    work_tracking[work_key]['file_paths'].append(str(file_path))
                                    work_tracking[work_key]['task_ids'].append(f"image_{i}_{img_idx}")
                                else:
                                    work_tracking[work_key]['file_paths'].append(str(task.filepath))
                                    work_tracking[work_key]['task_ids'].append(f"image_{i}_{img_idx}")
                    else:
                        # 视频作品处理
                        if desc:
                            filename = f"{video.author_name}_{desc}_{video.aweme_id}"
                        else:
                            filename = f"{video.author_name}_{video.create_time}_{video.aweme_id}"
                        filename = sanitize_filename(filename)
                        
                        task = self.downloader.add_task(
                            task_id=f"video_{i}",
                            url=video.video_url_no_watermark,
                            filename=filename,
                            subfolder=author_folder
                        )
                        if task is None:
                            skipped_count += 1
                            # 文件已存在，手动构建路径并记录
                            file_path = base_dir / f"{filename}.mp4"
                            work_tracking[work_key]['file_paths'].append(str(file_path))
                            work_tracking[work_key]['task_ids'].append(f"video_{i}")
                        else:
                            work_tracking[work_key]['file_paths'].append(str(task.filepath))
                            work_tracking[work_key]['task_ids'].append(f"video_{i}")
                
                # 记录跳过的文件数
                if skipped_by_record > 0:
                    self.after(0, lambda: self.log(f"检测到 {skipped_by_record} 个作品已下载过，将跳过"))
                if skipped_count > 0:
                    self.after(0, lambda: self.log(f"检测到 {skipped_count} 个文件已存在，将跳过下载"))
                
                # 检查是否有任务需要下载
                total_tasks = len(self.downloader._tasks)
                self.after(0, lambda: self.log(f"准备下载 {total_tasks} 个文件..."))
                
                if total_tasks == 0:
                    self.after(0, lambda: self.log("没有需要下载的文件"))
                    self.after(0, lambda: self._on_all_downloads_complete(0, 0, 0, 0))
                    return
                
                # 设置回调
                self.downloader.on_progress = self._on_download_progress
                self.downloader.on_complete = self._on_download_complete
                self.downloader.on_error = self._on_download_error
                
                # 开始下载
                results = await self.downloader.download_all()
                
                # 导出元数据
                await self._export_metadata()
                
                # 统计结果 - 区分视频和图片
                video_success = 0
                image_work_success = 0
                total_images = 0
                
                # 收集成功的任务ID（从下载结果中）
                successful_task_ids = set()
                for r in results:
                    if r.success:
                        successful_task_ids.add(r.task_id)
                
                # 下载完成后，记录成功的作品并统计
                recorded_count = 0
                for work_key, work_info in work_tracking.items():
                    author_name, aweme_id = work_key
                    task_ids = work_info['task_ids']
                    
                    if not task_ids:
                        continue
                    
                    # 检查该作品的所有任务是否都成功
                    all_success = True
                    for tid in task_ids:
                        # 如果任务在 successful_task_ids 中，说明下载成功
                        # 如果不在，说明文件已存在（也视为成功）
                        if tid not in successful_task_ids:
                            # 检查这个任务是否被添加到下载器
                            # 如果没添加，说明文件已存在
                            if tid in self.downloader._tasks:
                                # 任务在下载器中但不在成功列表，说明下载失败
                                all_success = False
                                break
                    
                    if all_success:
                        # 统计成功的作品
                        if work_info['work_type'] == 'video':
                            video_success += 1
                        else:
                            image_work_success += 1
                            total_images += len(task_ids)
                        
                        # 记录下载成功的作品（只要有一个任务是实际下载的）
                        has_downloaded_task = any(tid in successful_task_ids for tid in task_ids)
                        if has_downloaded_task:
                            # 获取当前用户URL
                            current_url = self.url_input.get().strip()
                            download_record_manager.add_record(
                                author_name=author_name,
                                aweme_id=aweme_id,
                                work_type=work_info['work_type'],
                                file_count=len(work_info['file_paths']),
                                file_paths=work_info['file_paths'],
                                user_url=current_url
                            )
                            recorded_count += 1
                
                if recorded_count > 0:
                    self.after(0, lambda: self.log(f"已记录 {recorded_count} 个成功下载的作品"))
                
                self.after(0, lambda: self._on_all_downloads_complete(video_success, image_work_success, total_images, len(results)))
                
        except Exception as e:
            error_msg = str(e)
            logger.error(f"下载失败: {error_msg}")
            self.after(0, lambda: self.log(f"下载出错: {error_msg}"))
        finally:
            self.is_downloading = False

    def _on_download_progress(self, task_id: str, current: int, total: int, progress: float):
        """下载进度回调"""
        def update():
            if total > 0:
                # 更新总体进度
                completed, total_tasks, overall_progress = self.downloader.get_all_progress()
                self.progress_bar.set(overall_progress)
                self.progress_percent.configure(text=f"{int(overall_progress * 100)}%")
                self.progress_detail.configure(text=f"已完成 {completed}/{total_tasks} 个文件")
                
                self.speed_label.configure(text=f"进度: {completed}/{total_tasks}")
                self.log_status.configure(text=f"正在下载... {completed}/{total_tasks} 完成")
        self.after(0, update)

    def _on_download_complete(self, result):
        """单个视频下载完成回调"""
        def update():
            self.log(f"✓ 下载完成: {result.task_id}")
            # 更新总体进度显示
            if self.downloader:
                completed, total_tasks, overall_progress = self.downloader.get_all_progress()
                self.progress_bar.set(overall_progress)
                self.progress_percent.configure(text=f"{int(overall_progress * 100)}%")
                self.progress_detail.configure(text=f"已完成 {completed}/{total_tasks} 个文件")
                self.speed_label.configure(text=f"进度: {completed}/{total_tasks}")
                self.log_status.configure(text=f"正在下载... {completed}/{total_tasks} 完成")
        self.after(0, update)

    def _on_download_error(self, task_id: str, error_msg: str):
        """下载错误回调"""
        def update():
            self.log(f"✗ 下载失败 [{task_id}]: {error_msg}")
        self.after(0, update)

    def _on_all_downloads_complete(self, video_success: int, image_work_success: int, total_images: int, total_count: int):
        """所有下载完成回调"""
        self.status_text.configure(text="下载完成", text_color=COLORS["success"])
        self.status_icon.configure(text="✓", text_color=COLORS["success"])

        # 构建提示信息
        if image_work_success > 0:
            msg = f"下载完成: {video_success} 个视频, {image_work_success} 个图作品（共 {total_images} 张图片）成功"
        else:
            msg = f"下载完成: {video_success} 个视频成功"

        self.log(msg)
        self.log_status.configure(text=msg)

        # 检查是否有队列中的下一个用户
        if self.user_queue and len(self.user_queue) > 1:
            self.current_user_index += 1
            if self.current_user_index < len(self.user_queue):
                # 继续下载下一个用户
                self._update_user_queue_display()
                self.after(2000, lambda: self._download_next_user())
                return

        # 所有用户下载完成
        if self.user_queue and len(self.user_queue) > 1:
            messagebox.showinfo("下载完成", f"所有用户下载完成！共完成 {len(self.user_queue)} 个用户。")
        else:
            messagebox.showinfo("下载完成", msg)

    def _download_next_user(self):
        """下载队列中的下一个用户"""
        if self.current_user_index < len(self.user_queue):
            next_user = self.user_queue[self.current_user_index]
            self.url_input.delete(0, "end")
            self.url_input.insert(0, next_user["url"])
            self.log(f"开始下载下一个用户: {next_user['author_name']}")
            # 重置状态并开始解析
            self.videos = []
            self.parse_user_thread()

    async def _export_metadata(self):
        """导出元数据"""
        try:
            parser = VideoDataParser()
            parsed_videos = []
            
            for video in self.videos:
                parsed = parser.parse_video_data({
                    'aweme_id': video.aweme_id,
                    'desc': video.desc,
                    'create_time': video.create_time,
                    'author': {
                        'nickname': video.author_name,
                        'unique_id': video.author_id
                    },
                    'video': {
                        'play_addr': {'url_list': [video.video_url_no_watermark]}
                    },
                    'statistics': {
                        'digg_count': video.like_count,
                        'comment_count': video.comment_count,
                        'share_count': video.share_count
                    }
                })
                if parsed:
                    parsed_videos.append(parsed)
            
            if parsed_videos:
                exporter = MetadataExporter(self.download_path)
                json_path, csv_path = exporter.export(parsed_videos)
                self.after(0, lambda: self.log(f"元数据已导出: {json_path.name}, {csv_path.name}"))
        except Exception as e:
            logger.error(f"导出元数据失败: {e}")

    def pause_download(self):
        """暂停下载"""
        if self.downloader:
            self.downloader.pause()
            self.status_text.configure(text="已暂停", text_color=COLORS["warning"])
            self.status_icon.configure(text="⏸", text_color=COLORS["warning"])
            self.log("任务已暂停")

    def stop_download(self):
        """停止下载"""
        if self.downloader:
            self.downloader.stop()
            self.status_text.configure(text="已停止", text_color=COLORS["danger"])
            self.status_icon.configure(text="⏹", text_color=COLORS["danger"])
            self.log("任务已强制停止")

    def open_config(self):
        """打开配置窗口"""
        config_window = ctk.CTkToplevel(self)
        config_window.title("设置")
        config_window.transient(self)
        config_window.grab_set()
        # 居中显示在父窗口上
        self._center_child_window(config_window, 500, 450)
        
        # 配置窗口内容
        config_frame = ctk.CTkFrame(config_window, fg_color="transparent")
        config_frame.pack(fill="both", expand=True, padx=25, pady=25)
        
        # 标题
        title_label = ctk.CTkLabel(
            config_frame, 
            text="⚙️ 应用设置", 
            font=ctk.CTkFont(size=20, weight="bold"),
            text_color=COLORS["text_primary"]
        )
        title_label.pack(anchor="w", pady=(0, 20))
        
        # 下载路径
        path_frame = ctk.CTkFrame(config_frame, fg_color="transparent")
        path_frame.pack(fill="x", pady=(0, 15))
        
        path_label = ctk.CTkLabel(
            path_frame, 
            text="📁 下载路径:", 
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color=COLORS["text_primary"]
        )
        path_label.pack(anchor="w")
        
        path_entry = ctk.CTkEntry(
            path_frame, 
            font=ctk.CTkFont(size=12),
            height=38,
            corner_radius=10,
            border_color=COLORS["border"]
        )
        path_entry.pack(fill="x", pady=(5, 0))
        path_entry.insert(0, self.download_path)
        
        # 代理设置
        proxy_frame = ctk.CTkFrame(config_frame, fg_color="transparent")
        proxy_frame.pack(fill="x", pady=(0, 15))
        
        proxy_label = ctk.CTkLabel(
            proxy_frame, 
            text="🌐 HTTP 代理 (可选):", 
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color=COLORS["text_primary"]
        )
        proxy_label.pack(anchor="w")
        
        proxy_entry = ctk.CTkEntry(
            proxy_frame, 
            placeholder_text="http://127.0.0.1:7890",
            font=ctk.CTkFont(size=12),
            height=38,
            corner_radius=10,
            border_color=COLORS["border"]
        )
        proxy_entry.pack(fill="x", pady=(5, 0))
        proxy_entry.insert(0, self.proxy if self.proxy else "")
        
        # Cookie 设置
        cookie_frame = ctk.CTkFrame(config_frame, fg_color="transparent")
        cookie_frame.pack(fill="x", pady=(0, 15))
        
        cookie_label = ctk.CTkLabel(
            cookie_frame, 
            text="🍪 Cookie (用于登录):", 
            font=ctk.CTkFont(size=13, weight="bold"),
            text_color=COLORS["text_primary"]
        )
        cookie_label.pack(anchor="w")
        
        cookie_text = ctk.CTkTextbox(
            cookie_frame, 
            height=80,
            font=ctk.CTkFont(size=11),
            corner_radius=10,
            border_color=COLORS["border"]
        )
        cookie_text.pack(fill="x", pady=(5, 0))
        cookie_text.insert("1.0", self.cookie if self.cookie else "")
        
        # 图片单独文件夹选项
        separate_frame = ctk.CTkFrame(config_frame, fg_color="transparent")
        separate_frame.pack(fill="x", pady=(0, 20))
        
        separate_var = ctk.BooleanVar(value=self.separate_image_folder)
        separate_check = ctk.CTkCheckBox(
            separate_frame,
            text="📂 图片作品保存到单独文件夹",
            variable=separate_var,
            font=ctk.CTkFont(size=12),
            checkbox_width=20,
            checkbox_height=20,
            corner_radius=6
        )
        separate_check.pack(anchor="w")
        
        # 按钮区域
        button_frame = ctk.CTkFrame(config_frame, fg_color="transparent")
        button_frame.pack(fill="x", pady=(10, 0))
        
        def save_config():
            self.download_path = path_entry.get().strip() or "./downloads"
            self.proxy = proxy_entry.get().strip() or None
            self.cookie = cookie_text.get("1.0", "end").strip() or None
            self.separate_image_folder = separate_var.get()
            
            # 保存到配置文件
            app_config.download_path = self.download_path
            app_config.proxy = self.proxy
            app_config.cookie = self.cookie
            app_config.separate_image_folder = self.separate_image_folder
            config_manager.save(app_config)
            
            self.log(f"配置已保存: 下载路径={self.download_path}, 代理={self.proxy or '无'}, Cookie={'已设置' if self.cookie else '无'}, 图片单独文件夹={'开启' if self.separate_image_folder else '关闭'}")
            config_window.destroy()
        
        save_btn = ctk.CTkButton(
            button_frame, 
            text="💾 保存配置", 
            width=130,
            height=42,
            font=ctk.CTkFont(size=14, weight="bold"),
            fg_color=COLORS["success"],
            hover_color=COLORS["success_hover"],
            corner_radius=10,
            command=save_config
        )
        save_btn.pack(side="right", padx=(10, 0))
        
        clear_cookie_btn = ctk.CTkButton(
            button_frame, 
            text="🗑️ 清空 Cookie", 
            width=130,
            height=42,
            font=ctk.CTkFont(size=14),
            fg_color=COLORS["danger"],
            hover_color=COLORS["danger_hover"],
            corner_radius=10,
            command=lambda: [cookie_text.delete("1.0", "end"), self.log("Cookie 已清空，请保存配置")]
        )
        clear_cookie_btn.pack(side="right")


def main():
    app = DouyinDownloaderApp()
    app.mainloop()


if __name__ == "__main__":
    main()
