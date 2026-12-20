# -*- coding: utf-8 -*-
"""
Kanade 桌面宠物
- 无边框、透明、始终置顶
- 左键拖动
- 单击轮流触发：跳跃 / 压扁回弹 / 左右抖动
- 互动时随机气泡（不遮挡角色）
- 右键菜单：调整大小 / 置顶开关 / 退出
- 鼠标滚轮缩放
"""
import sys
import os

# 确保在 Windows GUI 无控制台环境下，C 级底层 stdout/stderr 不会因无效句柄导致 live2d C++ 崩溃
if sys.platform == "win32":
    try:
        if getattr(sys, "frozen", False):
            _log_dir = os.path.dirname(sys.executable)
        else:
            _log_dir = os.path.dirname(os.path.abspath(__file__))
        _log_path = os.path.join(_log_dir, "run.log")
        _log_fd = os.open(_log_path, os.O_WRONLY | os.O_CREAT | os.O_APPEND)
        os.dup2(_log_fd, 1)
        os.dup2(_log_fd, 2)
        os.close(_log_fd)
        sys.stdout = open(_log_path, "a", encoding="utf-8", buffering=1)
        sys.stderr = open(_log_path, "a", encoding="utf-8", buffering=1)
    except Exception:
        pass
import json
import re
import time
import random
import ctypes
from ctypes import wintypes
from typing import Optional

from PySide6.QtCore import (Qt, QTimer, QPoint, QPointF, QRect, QSize, QUrl,
                            QElapsedTimer, Signal,
                            QPropertyAnimation, QEasingCurve,
                            QParallelAnimationGroup, QSequentialAnimationGroup,
                            Property, QObject)
from PySide6.QtGui import (QPixmap, QPainter, QAction, QCursor, QFont,
                           QColor, QPainterPath, QBrush, QPen, QIcon,
                           QFontMetrics, QSurfaceFormat, QGuiApplication)
from PySide6.QtWidgets import (QApplication, QWidget, QLabel, QMenu,
                               QSystemTrayIcon, QLineEdit, QVBoxLayout,
                               QInputDialog, QMessageBox, QDialog,
                               QFormLayout, QDialogButtonBox, QPushButton,
                               QComboBox, QCheckBox,
                               QHBoxLayout, QGroupBox)
from PySide6.QtNetwork import QHostAddress, QNetworkRequest, QNetworkAccessManager

from pet_renderer import (make_renderer, ImageRenderer, PetRenderer,
                          LIVE2D_AVAILABLE)
from character_dialog import CharacterDialog
from updater import request_update_check, parse_update_response, UpdateDialog
from ai_chat import DirectAIClient, request_models, parse_models_response
from persona_dialog import PersonaDialog
from motion_editor_dialog import MotionEditorDialog
from memory_dialog import MemoryDialog
from app_launcher import AppLauncher, parse_open_tag
from app_drawer_dialog import AppDrawerDialog


# --------------------------- 配置区 ---------------------------
VERSION = "1.6.1"
IMAGE_FILE = "1.png"
OPEN_COMMAND = re.compile(r"^(?:请|帮我|麻烦|麻烦帮我)?(?:打开|启动|运行|开一下|开下)\s*(.+)$")
DEFAULT_HEIGHT = 260        # 默认宠物高度（像素）
MIN_HEIGHT = 120
MAX_HEIGHT = 800
WHEEL_STEP = 20             # 滚轮每次缩放像素

# 点击穿透常量
WM_NCHITTEST = 0x0084
HTTRANSPARENT = -1
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
BUBBLE_DURATION_MS = 2200   # 气泡显示时间

# 待机动画配置
IDLE_TRIGGER_MS = 25 * 1000        # 无交互多久后开始播放待机动作（25 秒，让角色自然生动）
IDLE_INTERVAL_MIN_MS = 20 * 1000   # 待机动作之间的最小间隔（20 秒）
IDLE_INTERVAL_MAX_MS = 45 * 1000   # 待机动作之间的最大间隔（45 秒）
IDLE_BUBBLE_CHANCE = 0.35           # 待机时冒独白气泡的概率

# 主动搭话配置
PROACTIVE_MIN_MINUTES = 20          # 主动搭话最小间隔（分钟）
PROACTIVE_MAX_MINUTES = 60          # 主动搭话最大间隔（分钟）

# 通用默认台词库（温和、通用、适用于任意角色立绘/模型）
DEFAULT_DIALOGUES = [
    "[emotion:curious]……嗯？怎么啦？",
    "[emotion:neutral]……在呢，随时叫我。",
    "[emotion:happy]戳到我啦，嘿嘿~",
    "[emotion:neutral]……有什么我能帮你的吗？",
    "[emotion:happy]今天也要元气满满哦！",
    "[emotion:neutral]……屏幕看久了，记得喝口水休息一下眼睛哦。",
    "[emotion:shy]……突然戳我一下，吓了一小跳。",
    "[emotion:happy]一直在这里陪着你呢。",
    "[emotion:neutral]……工作/学习辛苦啦。",
    "[emotion:curious]在忙什么呢？能跟我说说吗？",
    "[emotion:happy]……很高兴能陪伴在你身边。",
    "[emotion:neutral]……嗯，我随时都在听着。",
    "[emotion:shy]……揉揉头？",
    "[emotion:happy]……今天过得还顺利吗？",
    "[emotion:neutral]累了的话，不妨稍微放松一下吧。",
]

DEFAULT_IDLE_DIALOGUES = [
    "[emotion:neutral]……好安静呀。",
    "[emotion:curious]……你在认真做什么呢？",
    "[emotion:sleepy]……稍微发呆一下，也很舒服呢。",
    "[emotion:neutral]……不知不觉，时间过得好快。",
    "[emotion:curious]……窗外的天气怎么样呢？",
    "[emotion:sleepy]……打了个小小的哈欠。",
    "[emotion:neutral]……你不说话，我也安静陪着你。",
    "[emotion:neutral]……坐久了记得活动活动筋骨哦。",
    "[emotion:curious]……悄悄看你一眼。",
    "[emotion:neutral]……静静待在桌面上也挺安心的。",
]


def load_dialogues(model_path: str = "") -> tuple[list[str], list[str], str]:
    """
    加载交互台词库。
    优先级：
    1. 当前 Live2D 模型同目录下的 dialogues.json（支持角色模型专属定制台词）
    2. 程序根目录下的 dialogues.json
    3. 内置的通用默认台词 (DEFAULT_DIALOGUES, DEFAULT_IDLE_DIALOGUES)
    返回: (click_dialogues, idle_dialogues, character_name)
    """
    candidates = []
    if model_path and os.path.exists(model_path):
        model_dir = os.path.dirname(model_path) if os.path.isfile(model_path) else model_path
        candidates.append(os.path.join(model_dir, "dialogues.json"))

    base_dir = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
    candidates.append(os.path.join(base_dir, "dialogues.json"))

    for c_path in candidates:
        if os.path.exists(c_path):
            try:
                with open(c_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                click_lines = data.get("click_dialogues", [])
                idle_lines = data.get("idle_dialogues", [])
                name = str(data.get("character_name", "")).strip() or "桌宠"
                if click_lines:
                    return (
                        click_lines,
                        idle_lines if idle_lines else DEFAULT_IDLE_DIALOGUES,
                        name
                    )
            except Exception as e:
                print(f"[Dialogues] load error from {c_path}: {e}")

    return DEFAULT_DIALOGUES, DEFAULT_IDLE_DIALOGUES, "桌宠"


def resource_path(relative_path: str) -> str:
    """获取资源文件路径（兼容 PyInstaller 单文件打包）"""
    if hasattr(sys, "_MEIPASS"):
        return os.path.join(sys._MEIPASS, relative_path)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), relative_path)

# --------------------------- 开机自启辅助函数 ---------------------------
REG_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
REG_APP_NAME = "AsaPet"


def is_autostart_enabled() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_RUN_KEY, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, REG_APP_NAME)
            return bool(val)
    except FileNotFoundError:
        return False
    except Exception as e:
        print(f"[AutoStart] check error: {e}")
        return False


def set_autostart_enabled(enable: bool) -> bool:
    if sys.platform != "win32":
        return False
    try:
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, REG_RUN_KEY) as key:
            if enable:
                if getattr(sys, "frozen", False):
                    cmd = f'"{sys.executable}"'
                else:
                    python_exe = sys.executable
                    pythonw_exe = os.path.join(os.path.dirname(python_exe), "pythonw.exe")
                    exe_to_use = pythonw_exe if os.path.exists(pythonw_exe) else python_exe
                    script_path = os.path.abspath(__file__)
                    cmd = f'"{exe_to_use}" "{script_path}"'
                winreg.SetValueEx(key, REG_APP_NAME, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, REG_APP_NAME)
                except FileNotFoundError:
                    pass
        return True
    except Exception as e:
        print(f"[AutoStart] set error: {e}")
        return False



# --------------------------- 气泡窗口 ---------------------------
class BubbleWindow(QWidget):
    """独立的对话气泡窗口，显示在角色上方，不遮挡角色。"""

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.Tool
            | Qt.WindowTransparentForInput  # 不接收鼠标事件，避免遮挡
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)

        self._text = ""
        self._padding_x = 14
        self._padding_y = 10
        self._tail_h = 10
        self._radius = 12
        self._font = QFont("Microsoft YaHei", 11, QFont.Bold)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self.hide)

    def show_text(self, text: str, anchor_top_center: QPoint, duration_ms: int = BUBBLE_DURATION_MS):
        self._text = text

        # 计算所需大小（支持自动换行）
        fm = QFontMetrics(self._font)
        max_w = 360  # 气泡最大宽度
        # 用 boundingRect 计算换行后的实际尺寸
        bounding = fm.boundingRect(
            QRect(0, 0, max_w, 10000),
            Qt.TextWordWrap | Qt.AlignCenter,
            text,
        )
        text_w = min(max_w, max(bounding.width(), fm.horizontalAdvance("字字字字")))
        text_h = bounding.height()
        w = text_w + self._padding_x * 2
        h = text_h + self._padding_y * 2 + self._tail_h
        self.resize(w, h)

        # 定位：将气泡底部尾巴中心贴在 anchor_top_center（角色顶部中心）上方 4 px
        x = anchor_top_center.x() - w // 2
        y = anchor_top_center.y() - h - 4

        # 屏幕边界修正
        active_screen = QGuiApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        screen = active_screen.availableGeometry()
        if x < screen.left():
            x = screen.left() + 2
        if x + w > screen.right():
            x = screen.right() - w - 2
        if y < screen.top():
            y = anchor_top_center.y() + 4  # 若上方不够就放到下方（尾巴仍向下画）

        self.move(x, y)
        self.show()
        self.raise_()
        self._hide_timer.start(duration_ms)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)

        w = self.width()
        h = self.height()
        body_rect = QRect(0, 0, w, h - self._tail_h)

        # 气泡主体（圆角矩形 + 底部小三角尾巴）
        path = QPainterPath()
        path.addRoundedRect(body_rect, self._radius, self._radius)

        tail = QPainterPath()
        cx = w // 2
        by = h - self._tail_h
        tail.moveTo(cx - 8, by)
        tail.lineTo(cx + 8, by)
        tail.lineTo(cx, h - 1)
        tail.closeSubpath()

        full = path.united(tail)

        p.setPen(QPen(QColor(80, 80, 100, 220), 1.5))
        p.setBrush(QBrush(QColor(255, 255, 255, 235)))
        p.drawPath(full)

        # 文本（支持自动换行）
        p.setPen(QColor(50, 50, 60))
        p.setFont(self._font)
        text_rect = body_rect.adjusted(
            self._padding_x, self._padding_y,
            -self._padding_x, -self._padding_y,
        )
        p.drawText(
            text_rect,
            Qt.TextWordWrap | Qt.AlignVCenter | Qt.AlignLeft,
            self._text,
        )


# --------------------------- 桌宠主窗口 ---------------------------
class PetWindow(QWidget):
    def __init__(self):
        super().__init__()

        # 先读配置——渲染载体（图片 / Live2D）以及 API 参数都从这里来
        self._config = load_config()

        # 窗口属性：无边框、透明、置顶、任务栏隐藏
        self._always_on_top = True
        self._apply_window_flags()
        self.setAttribute(Qt.WA_TranslucentBackground)

        # 动态加载角色台词库（优先读取角色专属 dialogues.json，否则中立兜底）
        self._dialogues, self._idle_dialogues, self._char_name = load_dialogues(
            self._config.get("live2d_model_path", "")
        )

        # 初始尺寸
        self._pet_height = DEFAULT_HEIGHT

        # 渲染载体（QLabel+PNG 或 QOpenGLWidget+Live2D）
        self._renderer: PetRenderer = self._make_renderer_from_config()
        self._renderer.natural_size_changed.connect(
            self._on_renderer_natural_size_changed)
        self._renderer.tray_icon_changed.connect(self._refresh_tray_icon)
        self._renderer.actions_ready.connect(self._refresh_ai_actions)
        self._apply_pet_size()

        # 定位到屏幕右下角
        active_screen = QGuiApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        screen = active_screen.availableGeometry()
        self.move(screen.right() - self.width() - 40,
                  screen.bottom() - self.height() - 40)

        # 拖动状态
        self._drag_pos = None
        self._is_dragging = False
        self._press_pos = None

        # 点击穿透动态切换（光标在透明区域时开启 WS_EX_TRANSPARENT，在角色身上时关闭）
        self._is_click_through = False
        self._menu_open = False
        self._click_through_timer = QTimer(self)
        self._click_through_timer.setInterval(30)  # ~33fps 轮询光标位置
        self._click_through_timer.timeout.connect(self._check_click_through)

        # 滚轮缩放合并（见 wheelEvent）
        self._pending_zoom_height: Optional[int] = None
        self._zoom_timer = QTimer(self)
        self._zoom_timer.setInterval(40)
        self._zoom_timer.setSingleShot(True)
        self._zoom_timer.timeout.connect(self._apply_pending_zoom)

        # 物理掉落相关
        self._phys_vx = 0.0          # 水平速度 (px/frame)
        self._phys_vy = 0.0          # 垂直速度 (px/frame)
        self._phys_x = 0.0           # 浮点位置 x
        self._phys_y = 0.0           # 浮点位置 y
        self._phys_active = False
        self._physics_enabled = (self._config.get("pet_mode", "image") == "image")
        self._phys_timer = QTimer(self)
        self._phys_timer.setInterval(16)  # ~60fps
        self._phys_timer.timeout.connect(self._physics_step)
        self._drag_velocity_tracker = []  # [(timestamp_ms, QPoint), ...]

        # 气泡
        self._bubble = BubbleWindow()

        # 互动状态
        self._interaction_index = 0
        self._interactions = [
            self._interact_jump,
            self._interact_squash,
            self._interact_shake,
        ]
        self._anim = None  # 保持引用，避免被 GC

        # 基础几何（用于动画中还原）
        self._base_pos = self.pos()
        self._base_size = self.size()

        # 对话客户端：统一用 self._chat 引用当前生效的客户端
        self._chat = self._make_chat_client()
        self._connect_chat_signals()
        self._chat.start()
        QApplication.instance().aboutToQuit.connect(self._chat.stop)
        self._refresh_ai_actions()

        # 应用扫描与启动器
        self._app_launcher = AppLauncher.get_instance()
        self._update_manager = QNetworkAccessManager(self)
        self._update_reply = None

        # 清理旧版本遗留的 .old 临时备份文件
        self._cleanup_old_files()

        # 聊天输入窗口
        self._chat_input = ChatInputWindow()
        self._chat_input.message_sent.connect(self._on_user_send)

        # 系统托盘（备用，确保能退出）
        self._init_tray()

        # ---------- 待机动画 ----------
        # 无交互多久后开始播放待机动作；每次动作后再随机间隔触发下一次
        self._idle_enabled = bool(self._config.get("idle_animation", True))
        self._last_interaction_ms = self._elapsed_ms()
        self._idle_timer = QTimer(self)
        self._idle_timer.setSingleShot(True)
        self._idle_timer.timeout.connect(self._on_idle_tick)
        self._idle_actions = [
            self._idle_tilt,        # 微微歪头
            self._idle_breathe,     # 轻微呼吸
            self._idle_doze,        # 打瞌睡
            self._idle_look_around, # 左右张望
        ]
        self._idle_action_index = 0

        # ---------- 主动搭话 ----------
        # 定时发送主动搭话特殊提示，让 LLM 生成一句话
        self._proactive_enabled = bool(self._config.get("proactive_chat", False))
        self._proactive_timer = QTimer(self)
        self._proactive_timer.setSingleShot(True)
        self._proactive_timer.timeout.connect(self._on_proactive_tick)

        # ---------- 开机自启 ----------
        self._autostart_enabled = is_autostart_enabled()


    # ---------- 窗口标志 ----------
    def _apply_window_flags(self):
        flags = (Qt.FramelessWindowHint | Qt.Tool
                 | Qt.WindowSystemMenuHint)
        if self._always_on_top:
            flags |= Qt.WindowStaysOnTopHint
        self.setWindowFlags(flags)

    # ---------- 渲染载体 ----------
    def _make_renderer_from_config(self) -> PetRenderer:
        """按 config 的 pet_mode 创建 renderer。Live2D 失败时回退到图片。"""
        mode = self._config.get("pet_mode", "image")
        images = (self._config.get("image_path"), IMAGE_FILE, resource_path(IMAGE_FILE))
        img = next((path for path in images if path and os.path.isfile(path)), "")
        l2d = self._config.get("live2d_model_path", "")
        try:
            return make_renderer(mode, img or resource_path("app.ico"), l2d, self)
        except Exception as e:
            print(f"[Renderer] failed to build {mode}: {e}")
            err = str(e)
            QTimer.singleShot(1500, lambda: self._show_bubble(
                f"角色加载失败：{err}\n请右键选择「切换角色…」。",
                duration_ms=6000))
            if mode == "live2d" and img:
                try:
                    return ImageRenderer(img, self)
                except RuntimeError:
                    pass
            return ImageRenderer(resource_path("app.ico"), self)

    # ---------- 对话客户端 ----------
    def _make_chat_client(self):
        return DirectAIClient(self._config, parent=self)

    def _connect_chat_signals(self):
        self._chat.reply_received.connect(self._on_bot_reply)
        self._chat.error_occurred.connect(self._on_chat_error)
        self._chat.motion_requested.connect(self._on_ai_motion_requested)

    def _on_chat_error(self, message: str):
        self._show_bubble(message)

    def _apply_pet_size(self):
        """按当前 pet_height 让 renderer 重排显示。renderer 自己会 resize 窗口。"""
        size = self._renderer.set_display_height(self._pet_height)
        self._base_size = QSize(size.width(), size.height())

    def _on_renderer_natural_size_changed(self):
        """Live2D 模型加载完拿到真实画布宽高比时触发。以中心为锚点原子重排。"""
        old_geom = self.geometry()
        anchor = old_geom.center()
        new_size = self._renderer.natural_size_for_height(self._pet_height)
        self.setGeometry(anchor.x() - new_size.width() // 2,
                         anchor.y() - new_size.height() // 2,
                         new_size.width(), new_size.height())
        self._renderer.layout_for_size(new_size)
        self._base_size = QSize(new_size.width(), new_size.height())
        self._base_pos = self.pos()

    def _refresh_tray_icon(self):
        """renderer 通知托盘图标变了（或切换角色时）。回落顺序：renderer → 1.png → app.ico"""
        if not hasattr(self, "_tray"):
            return
        icon = self._renderer.tray_icon()
        if icon.isNull():
            icon = self._fallback_tray_icon()
        if not icon.isNull():
            self._tray.setIcon(icon)

    def _fallback_tray_icon(self) -> QIcon:
        """托盘图标兜底：优先 1.png（角色原画），其次 app.ico"""
        for name in (IMAGE_FILE, "app.ico"):
            p = resource_path(name)
            if os.path.exists(p):
                ic = QIcon(p)
                if not ic.isNull():
                    return ic
        return QIcon()

    # ---------- 系统托盘 ----------
    def _init_tray(self):
        icon = self._renderer.tray_icon()
        if icon.isNull():
            icon = self._fallback_tray_icon()
        self._tray = QSystemTrayIcon(icon, self)
        menu = QMenu()
        act_show = QAction("显示 / 隐藏", self)
        act_show.triggered.connect(self._toggle_visible)
        act_quit = QAction("退出", self)
        act_quit.triggered.connect(QApplication.instance().quit)
        menu.addAction(act_show)
        menu.addSeparator()
        menu.addAction(act_quit)
        self._tray.setContextMenu(menu)
        self._tray.setToolTip(f"{self._char_name} · AsaPet 桌面宠物" if self._char_name != "桌宠" else "AsaPet 桌面宠物")
        self._tray.show()

    def _toggle_visible(self):
        self.setVisible(not self.isVisible())

    def showEvent(self, event):
        super().showEvent(event)
        self._click_through_timer.start()
        self._schedule_idle_check(IDLE_TRIGGER_MS)
        self._schedule_proactive()
        if self._anim is not None and self._anim.state() == QPropertyAnimation.Paused:
            self._anim.resume()
        if self._phys_active:
            self._phys_timer.start()

    def hideEvent(self, event):
        self._click_through_timer.stop()
        self._idle_timer.stop()
        self._proactive_timer.stop()
        self._phys_timer.stop()
        if self._anim is not None and self._anim.state() == QPropertyAnimation.Running:
            self._anim.pause()
        self._bubble.hide()
        self._chat_input.hide()
        super().hideEvent(event)

    # ---------- 点击穿透 ----------
    def _set_click_through(self, enable: bool):
        if sys.platform != "win32":
            return
        if self._is_click_through == enable:
            return
        hwnd = int(self.winId())
        ex_style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
        if enable:
            ex_style |= WS_EX_TRANSPARENT
        else:
            ex_style &= ~WS_EX_TRANSPARENT
        ctypes.windll.user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex_style)
        self._is_click_through = enable

    def _check_click_through(self):
        if sys.platform != "win32":
            return
        # 正在拖动或右键菜单弹出时，保持不穿透以捕获交互
        if self._is_dragging or self._menu_open:
            if self._is_click_through:
                self._set_click_through(False)
            return

        cursor_pos = QCursor.pos()
        local = self.mapFromGlobal(cursor_pos)
        if self.rect().contains(local):
            self._renderer.prepare_hit_test()
            alpha = self._renderer.alpha_at(local)
            # 光标悬停在角色身上（不透明度 > 10） -> 关闭穿透，允许交互与拖动
            if alpha > 10:
                if self._is_click_through:
                    self._set_click_through(False)
                return

        # 光标在透明背景区域或窗口外 -> 开启 WS_EX_TRANSPARENT，点击穿透至下层软件/桌面
        if not self._is_click_through:
            self._set_click_through(True)

    def nativeEvent(self, eventType, message):
        if sys.platform == "win32" and eventType == b"windows_generic_MSG" \
                and not self._is_dragging:
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_NCHITTEST:
                local = self.mapFromGlobal(QCursor.pos())
                if self.rect().contains(local):
                    alpha = self._renderer.alpha_at(local)
                    if alpha <= 10:
                        return True, HTTRANSPARENT
        return super().nativeEvent(eventType, message)

    # ---------- 鼠标事件 ----------
    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            # 停止物理模拟（如果正在进行）
            self._stop_physics()
            self._note_interaction()
            self._press_pos = event.globalPosition().toPoint()
            self._drag_pos = self._press_pos - self.frameGeometry().topLeft()
            self._is_dragging = False
            self._drag_velocity_tracker.clear()
            self._drag_velocity_tracker.append(
                (self._elapsed_ms(), event.globalPosition().toPoint())
            )
            event.accept()
        elif event.button() == Qt.RightButton:
            self._show_context_menu(event.globalPosition().toPoint())
            event.accept()

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton and self._drag_pos is not None:
            gp = event.globalPosition().toPoint()
            # 超过阈值才视为拖动
            if not self._is_dragging:
                if (gp - self._press_pos).manhattanLength() > 4:
                    self._is_dragging = True
            if self._is_dragging:
                self.move(gp - self._drag_pos)
                self._base_pos = self.pos()
                # 记录轨迹用于计算释放速度（只保留最近 5 个点）
                now = self._elapsed_ms()
                self._drag_velocity_tracker.append((now, gp))
                if len(self._drag_velocity_tracker) > 5:
                    self._drag_velocity_tracker.pop(0)
                event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            if not self._is_dragging:
                # 视为点击 -> 触发互动
                self._trigger_next_interaction()
            else:
                # 拖动释放
                if self._physics_enabled:
                    self._start_physics_from_drag()
                else:
                    self._base_pos = self.pos()
            self._drag_pos = None
            self._is_dragging = False
            event.accept()

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        step = WHEEL_STEP if delta > 0 else -WHEEL_STEP
        # 滚轮合并：连续滚动只累积目标高度，每 ~40ms 应用一次。
        # 每格都立刻重排的话，GL 帧总比窗口几何晚一拍，连续触发看起来就是抖。
        base = self._pending_zoom_height if self._pending_zoom_height is not None \
            else self._pet_height
        self._pending_zoom_height = max(MIN_HEIGHT, min(MAX_HEIGHT, base + step))
        if not self._zoom_timer.isActive():
            self._zoom_timer.start()
        self._note_interaction()
        event.accept()

    def _apply_pending_zoom(self):
        if self._pending_zoom_height is None:
            return
        target = self._pending_zoom_height
        self._pending_zoom_height = None
        self._resize_pet(target)

    # ---------- 右键菜单 ----------
    def _show_context_menu(self, global_pos):
        menu = QMenu(self)

        size_menu = menu.addMenu("调整大小")
        for label, h in [("小 (160)", 160), ("中 (260)", 260),
                         ("大 (400)", 400), ("超大 (600)", 600)]:
            act = QAction(label, self)
            act.triggered.connect(lambda _=False, hh=h: self._resize_pet(hh))
            size_menu.addAction(act)

        top_act = QAction("始终置顶", self, checkable=True)
        top_act.setChecked(self._always_on_top)
        top_act.triggered.connect(self._toggle_always_on_top)
        menu.addAction(top_act)

        phys_act = QAction("物理掉落", self, checkable=True)
        phys_act.setChecked(self._physics_enabled)
        phys_act.triggered.connect(self._toggle_physics)
        menu.addAction(phys_act)

        switch_act = QAction("切换角色…", self)
        switch_act.triggered.connect(self._open_character_dialog)
        menu.addAction(switch_act)

        if self._config.get("pet_mode", "image") == "live2d":
            motion_act = QAction("动作精简…", self)
            motion_act.triggered.connect(self._open_motion_editor)
            menu.addAction(motion_act)

            ai_motion_act = QAction("AI自主选动作", self, checkable=True)
            ai_motion_act.setChecked(self._config.get("ai_motion_picking", False))
            ai_motion_act.triggered.connect(self._toggle_ai_motion_picking)
            menu.addAction(ai_motion_act)

        drawer_act = QAction("应用抽屉（快捷启动）…", self)
        drawer_act.triggered.connect(self._open_app_drawer)
        menu.addAction(drawer_act)

        menu.addSeparator()

        chat_status = "已配置" if self._chat.connected else "未配置"
        chat_label = f"和{self._char_name}聊天…（{chat_status}）" if self._char_name != "桌宠" else f"发起对话…（{chat_status}）"
        chat_act = QAction(chat_label, self)
        chat_act.triggered.connect(self._toggle_chat_input)
        menu.addAction(chat_act)

        model_name = self._config.get("api_model", "（未配置）")
        model_act = QAction(f"模型：{model_name}", self)
        model_act.triggered.connect(self._open_api_settings)
        menu.addAction(model_act)

        persona_act = QAction("编辑人设…", self)
        persona_act.triggered.connect(self._open_persona_dialog)
        menu.addAction(persona_act)

        memory_act = QAction("记忆管理…", self)
        memory_act.triggered.connect(self._open_memory_dialog)
        menu.addAction(memory_act)

        menu.addSeparator()

        idle_act = QAction("待机动画", self, checkable=True)
        idle_act.setChecked(self._idle_enabled)
        idle_act.triggered.connect(self._toggle_idle)
        menu.addAction(idle_act)

        proactive_act = QAction("主动搭话", self, checkable=True)
        proactive_act.setChecked(self._proactive_enabled)
        proactive_act.triggered.connect(self._toggle_proactive)
        menu.addAction(proactive_act)

        autostart_act = QAction("开机自启", self, checkable=True)
        autostart_act.setChecked(self._autostart_enabled)
        autostart_act.triggered.connect(self._toggle_autostart)
        menu.addAction(autostart_act)

        menu.addSeparator()

        update_act = QAction(f"检查更新（当前 v{VERSION}）", self)
        update_act.setEnabled(self._update_reply is None)
        update_act.triggered.connect(self._check_for_update)
        menu.addAction(update_act)

        quit_act = QAction("退出程序", self)
        quit_act.triggered.connect(QApplication.instance().quit)
        menu.addAction(quit_act)

        self._menu_open = True
        try:
            menu.exec(global_pos)
        finally:
            self._menu_open = False

    def _toggle_always_on_top(self):
        self._always_on_top = not self._always_on_top
        # 记录位置，重置窗口 flag 后需要重新 show
        pos = self.pos()
        self._apply_window_flags()
        self.show()
        self.move(pos)

    def _cleanup_old_files(self):
        """清理自动更新时产生的 .old 历史程序备份"""
        try:
            exe_path = sys.executable if getattr(sys, "frozen", False) else os.path.join(
                os.path.dirname(os.path.abspath(__file__)), "dist", "AsaPet.exe"
            )
            old_path = exe_path + ".old"
            if os.path.exists(old_path):
                os.remove(old_path)
        except Exception:
            pass

    def _toggle_physics(self):
        self._physics_enabled = not self._physics_enabled
        if not self._physics_enabled:
            self._stop_physics()

    def _show_centered_info(self, title: str, text: str):
        """在屏幕中央弹出信息框，避免遮挡桌宠"""
        mb = QMessageBox(QMessageBox.Information, title, text, QMessageBox.Ok, None)
        mb.setWindowFlags(mb.windowFlags() | Qt.WindowStaysOnTopHint)
        mb.adjustSize()
        active_screen = QGuiApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        screen = active_screen.availableGeometry()
        mb.move(screen.center().x() - mb.width() // 2, screen.center().y() - mb.height() // 2)
        mb.exec()

    def _show_centered_question(self, title: str, text: str) -> bool:
        """在屏幕中央弹出确认框，避免遮挡桌宠"""
        mb = QMessageBox(QMessageBox.Question, title, text, QMessageBox.Yes | QMessageBox.No, None)
        mb.setWindowFlags(mb.windowFlags() | Qt.WindowStaysOnTopHint)
        mb.adjustSize()
        active_screen = QGuiApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        screen = active_screen.availableGeometry()
        mb.move(screen.center().x() - mb.width() // 2, screen.center().y() - mb.height() // 2)
        return mb.exec() == QMessageBox.Yes

    def _check_for_update(self):
        """右键菜单"检查更新"入口，所有弹窗始终在屏幕中心展示。"""
        if self._update_reply is not None:
            return
        self._update_reply = request_update_check(self._update_manager)
        self._update_reply.finished.connect(self._on_update_checked)
        self._show_bubble("正在检查更新…")

    def _on_update_checked(self):
        reply = self._update_reply
        self._update_reply = None
        reply.deleteLater()
        try:
            info = parse_update_response(reply, VERSION)
        except ValueError as error:
            self._show_centered_info("检查更新失败", str(error))
            return
        if info is None:
            self._show_centered_info("检查更新", f"当前已是最新版本 v{VERSION}")
            return
        yes = self._show_centered_question(
            "发现新版本",
            f"新版本 v{info['version']}（当前 v{VERSION}）\n\n"
            f"更新说明：\n{info['notes'][:300]}\n\n"
            f"是否立即更新？（全自动秒级下载与安全替换）",
        )
        if not yes:
            return
        project_dir = os.path.dirname(os.path.abspath(__file__))
        dl_url = info["download_url"]
        dlg = UpdateDialog(dl_url, project_dir, parent=None)
        if dlg.exec() == QDialog.Accepted and dlg.new_exe_path:
            self._show_centered_info("更新完成", "更新完成！即将自动重启进入新版本...")
            os.startfile(dlg.new_exe_path)
            QApplication.instance().quit()

    def _resize_pet(self, new_height: int):
        new_height = max(MIN_HEIGHT, min(MAX_HEIGHT, int(new_height)))
        if new_height == self._pet_height:
            return
        old_geom = self.geometry()
        anchor = old_geom.center()
        self._pet_height = new_height
        new_size = self._renderer.natural_size_for_height(new_height)
        self.setGeometry(anchor.x() - new_size.width() // 2,
                         anchor.y() - new_size.height() // 2,
                         new_size.width(), new_size.height())
        self._renderer.layout_for_size(new_size)
        self._base_size = QSize(new_size.width(), new_size.height())
        self._base_pos = self.pos()

    # ---------- 互动 ----------
    def _trigger_next_interaction(self):
        """单击释放的顶层反应：委托给渲染层做动画/动作，同时发 poke/兜底气泡。"""
        self._renderer.on_click(self)

        # 戳一戳：优先发 poke 事件给对话后端；连不上/未配置时 fallback 到本地台词
        if self._chat.connected:
            ok = self._chat.send_poke_event()
            if not ok:
                self._show_random_bubble()
            # 否则等对话后端通过 _on_bot_reply 回消息
        else:
            self._show_random_bubble()

    def run_click_animation(self):
        """图片模式的窗口级点击动画（jump/squash/shake 轮播）。由 ImageRenderer 调用。"""
        # 若正在动画，忽略
        if self._anim is not None and self._anim.state() == QPropertyAnimation.Running:
            return
        self._base_pos = self.pos()
        self._base_size = self.size()

        action = self._interactions[self._interaction_index % len(self._interactions)]
        self._interaction_index += 1
        action()

    def _show_random_bubble(self):
        raw = random.choice(self._dialogues)
        from pet_renderer import parse_emotion_tag
        emotion, text = parse_emotion_tag(raw)
        anchor = self.mapToGlobal(QPoint(self.width() // 2, 0))
        self._bubble.show_text(text, anchor)
        if emotion:
            self._renderer.on_message(raw, self)

    def _show_bubble(self, text: str, duration_ms: int = None):
        """在气泡里显示指定文本；根据文字长度自动延长显示时间"""
        if not self.isVisible():
            return
        anchor = self.mapToGlobal(QPoint(self.width() // 2, 0))
        if duration_ms is None:
            # 每个字符 120ms，最少 2s，最多 12s
            duration_ms = max(2000, min(12000, len(text) * 120))
        self._bubble.show_text(text, anchor, duration_ms=duration_ms)

    # ---------- 聊天相关 ----------
    def _toggle_chat_input(self):
        if self._chat_input.isVisible():
            self._chat_input.hide()
        else:
            self._chat_input.show_near(self.pos(), self.size())

    def _open_app_drawer(self):
        """打开应用抽屉/快捷启动窗口"""
        dlg = AppDrawerDialog(self)
        dlg.exec()

    def _on_user_send(self, text: str):
        """用户在输入框按回车发送消息"""
        clean_user = text.strip()
        self._note_interaction()

        # 本地离线快速检查：若未配置 API，但用户明确输入了“打开/启动xxx”，依然支持直接本地唤起！
        if not self._chat.connected:
            command = OPEN_COMMAND.match(clean_user)
            if command:
                kw = command.group(1).strip()
                ok, app_name = self._app_launcher.find_and_launch(kw)
                if ok:
                    self._show_bubble(f"……嗯，帮你把「{app_name}」打开了。")
                    return
                else:
                    self._show_bubble(f"……唔，电脑里没找到「{kw}」呢。")
                    return
            self._show_bubble("……还没配置 API key 呢，右键点击「模型」填一下吧。")
            return

        self._chat.send_user_message(text)

    def _on_bot_reply(self, text: str, user_message: str):
        """对话后端回复到达，显示在气泡里并检测应用启动意图"""
        if not text:
            return

        # 1. 优先解析 [open:xxx] 软件启动标签
        open_kw, text_without_open = parse_open_tag(text)

        # 2. 解析 [emotion:xxx] 表情动作标签
        from pet_renderer import parse_emotion_tag
        _, clean_text = parse_emotion_tag(text_without_open)
        self._show_bubble(clean_text)

        # 3. 渲染层动作反应：优先根据当前对话匹配动作，若开启AI自主选动作后续会以FORCE优先级无缝接管
        self._renderer.on_message(text, self, pick_body=True)

        # 4. 执行应用启动
        if not user_message:
            return
        if open_kw:
            self._handle_app_launch(open_kw)
        elif command := OPEN_COMMAND.match(user_message.strip()):
            self._handle_app_launch(command.group(1).strip(), show_fail_bubble=False)

    def _handle_app_launch(self, keyword: str, show_fail_bubble: bool = True):
        """在后台执行应用检索与启动"""
        ok, app_name = self._app_launcher.find_and_launch(keyword)
        if not ok and show_fail_bubble:
            QTimer.singleShot(2500, lambda: self._show_bubble(
                f"……唔，电脑里好像没有找到「{keyword}」呢（可以在右键「应用抽屉」里查看）。",
                duration_ms=4500
            ))

    def _ai_motion_picking_active(self) -> bool:
        return bool(
            self._config.get("ai_motion_picking", False)
            and hasattr(self._renderer, "get_available_actions")
        )

    def _on_ai_motion_requested(self, name: str):
        """DirectAIClient 选出动作后触发：AI 主动选的动作直接播放。"""
        if hasattr(self._renderer, "play_action"):
            self._renderer.play_action(name)

    def _toggle_ai_motion_picking(self):
        self._config["ai_motion_picking"] = not self._config.get("ai_motion_picking", False)
        save_config(self._config)
        self._refresh_ai_actions()

    def _refresh_ai_actions(self):
        """把可选动作列表同步给 AI 客户端（开启了自主选动作且为 Live2D 时有效）。"""
        if (self._config.get("ai_motion_picking", False)
                and hasattr(self._renderer, "get_available_actions")):
            if hasattr(self._chat, "set_available_actions"):
                self._chat.set_available_actions(self._renderer.get_available_actions())
        elif hasattr(self._chat, "set_available_actions"):
            self._chat.set_available_actions([])

    def _open_api_settings(self):
        dlg = ApiSettingsDialog(self._config, self)
        if dlg.exec() == QDialog.Accepted:
            new_cfg = dlg.get_config()
            self._config = new_cfg
            save_config(new_cfg)
            self._chat.update_config(new_cfg)
            self._refresh_ai_actions()
            self._show_bubble("……好，设置更新好了。", duration_ms=2000)

    def _open_persona_dialog(self):
        dlg = PersonaDialog(self)
        if dlg.exec() == QDialog.Accepted:
            if hasattr(self._chat, "reload_persona"):
                self._chat.reload_persona()
            self._show_bubble("……嗯，我记住了。", duration_ms=1800)

    def _open_memory_dialog(self):
        dlg = MemoryDialog(self._chat, self._config, save_cb=self._save_config_from_dialog, parent=self)
        dlg.exec()

    def _save_config_from_dialog(self, new_cfg: dict):
        self._config.update(new_cfg)
        save_config(self._config)

    # ---------- 切换角色（图片 / Live2D） ----------
    def _open_character_dialog(self):
        dlg = CharacterDialog(
            current_mode=self._config.get("pet_mode", "image"),
            image_path=self._config.get("image_path", ""),
            live2d_path=self._config.get("live2d_model_path", ""),
            parent=self,
        )
        if dlg.exec() != QDialog.Accepted:
            return
        mode, img, l2d = dlg.result_value()
        self._config["pet_mode"] = mode
        self._config["image_path"] = img
        self._config["live2d_model_path"] = l2d
        save_config(self._config)
        self._swap_renderer()

    def _open_motion_editor(self):
        """右键菜单"动作精简…"入口，只在 Live2D 模式下可用。"""
        dlg = MotionEditorDialog(self._renderer, self)
        if dlg.exec() == QDialog.Accepted:
            self._show_bubble("……嗯，动作整理好了。", duration_ms=1800)
            self._refresh_ai_actions()

    def _swap_renderer(self):
        """
        原地更换渲染载体：停动画/物理 → 销毁旧 widget → 建新的 → 重排尺寸 → 更新托盘。
        Live2D 的 GL 上下文会随着 widget 析构一起清掉。
        """
        # 停掉一切正在跑的动画
        if self._anim is not None and self._anim.state() == QPropertyAnimation.Running:
            self._anim.stop()
        self._anim = None
        self._stop_physics()

        # 断开旧 renderer 的信号，销毁其 widget
        try:
            self._renderer.natural_size_changed.disconnect(
                self._on_renderer_natural_size_changed)
        except (TypeError, RuntimeError):
            pass
        try:
            self._renderer.tray_icon_changed.disconnect(self._refresh_tray_icon)
        except (TypeError, RuntimeError):
            pass
        self._renderer.actions_ready.disconnect(self._refresh_ai_actions)
        old_widget = self._renderer.widget()
        self._renderer.cleanup()
        if old_widget is not None:
            old_widget.hide()
            old_widget.setParent(None)
            old_widget.deleteLater()

        # 重新加载新角色的台词库与名字
        self._dialogues, self._idle_dialogues, self._char_name = load_dialogues(
            self._config.get("live2d_model_path", "")
        )
        if hasattr(self, "_tray"):
            self._tray.setToolTip(f"{self._char_name} · AsaPet 桌面宠物" if self._char_name != "桌宠" else "AsaPet 桌面宠物")

        # 建新 renderer；失败时 _make_renderer_from_config 会自动回退到图片
        self._renderer = self._make_renderer_from_config()
        self._renderer.natural_size_changed.connect(
            self._on_renderer_natural_size_changed)
        self._renderer.tray_icon_changed.connect(self._refresh_tray_icon)
        self._renderer.actions_ready.connect(self._refresh_ai_actions)
        self._physics_enabled = (self._config.get("pet_mode", "image") == "image")
        self._apply_pet_size()
        self._renderer.widget().show()

        # 更新托盘图标（图片模式立即有；Live2D 先回落 app.ico，等截图后由 tray_icon_changed 再更新）
        self._refresh_tray_icon()
        self._refresh_ai_actions()

        self._show_bubble("……嗯，换了个样子。", duration_ms=1600)

    # ---------- 待机动画 ----------
    def _note_interaction(self):
        """任何用户交互都调用一下：拖动、点击、滚轮、聊天，重置空闲计时。"""
        self._last_interaction_ms = self._elapsed_ms()

    def _schedule_idle_check(self, delay_ms: int):
        """安排下一次待机检查/触发。"""
        if not self._idle_enabled:
            return
        self._idle_timer.start(max(1000, int(delay_ms)))

    def _on_idle_tick(self):
        """待机计时器到点：如果确实空闲够久，就播放一个待机动作。"""
        if not self._idle_enabled:
            return
        idle_for = self._elapsed_ms() - self._last_interaction_ms
        if idle_for < IDLE_TRIGGER_MS:
            # 还没达到空闲阈值，再等剩余时间
            self._schedule_idle_check(IDLE_TRIGGER_MS - idle_for)
            return
        # 若当前正在动画/物理模拟，稍后再试
        anim_running = (self._anim is not None
                        and self._anim.state() == QPropertyAnimation.Running)
        if anim_running or self._phys_active:
            self._schedule_idle_check(5000)
            return

        # 让渲染层挑一个待机动作（图片：窗口动画；Live2D：StartMotion）
        self._renderer.on_idle(self)

        # 有一定概率冒个独白气泡（不依赖具体载体）
        if random.random() < IDLE_BUBBLE_CHANCE:
            raw = random.choice(self._idle_dialogues)
            from pet_renderer import parse_emotion_tag
            emotion, clean = parse_emotion_tag(raw)
            self._show_bubble(clean, duration_ms=2500)
            if emotion:
                self._renderer.on_message(raw, self)

        # 再等一段随机时间做下一次待机
        next_delay = random.randint(IDLE_INTERVAL_MIN_MS, IDLE_INTERVAL_MAX_MS)
        self._schedule_idle_check(next_delay)

    def run_idle_animation(self):
        """图片模式的窗口级 idle 动画。由 ImageRenderer 调用。"""
        action = random.choice(self._idle_actions)
        self._base_pos = self.pos()
        self._base_size = self.size()
        action()

    # ---- 待机动作：微微歪头（水平轻晃一下）----
    def _idle_tilt(self):
        base = self._base_pos
        amp = max(3, self.width() // 60)
        seq = QSequentialAnimationGroup(self)
        offsets = [amp, 0, -amp, 0]
        prev = base
        for off in offsets:
            target = QPoint(base.x() + off, base.y())
            a = QPropertyAnimation(self, b"pos")
            a.setDuration(420)
            a.setStartValue(prev)
            a.setEndValue(target)
            a.setEasingCurve(QEasingCurve.InOutSine)
            seq.addAnimation(a)
            prev = target
        seq.finished.connect(lambda: self.move(base))
        self._anim = seq
        seq.start()

    # ---- 待机动作：轻微呼吸（上下 1~2 px 缓慢起伏）----
    def _idle_breathe(self):
        base = self._base_pos
        amp = max(2, self.height() // 120)
        seq = QSequentialAnimationGroup(self)
        cycle = [(-amp, 900), (0, 900), (-amp, 900), (0, 900)]
        prev = base
        for dy, dur in cycle:
            target = QPoint(base.x(), base.y() + dy)
            a = QPropertyAnimation(self, b"pos")
            a.setDuration(dur)
            a.setStartValue(prev)
            a.setEndValue(target)
            a.setEasingCurve(QEasingCurve.InOutSine)
            seq.addAnimation(a)
            prev = target
        seq.finished.connect(lambda: self.move(base))
        self._anim = seq
        seq.start()

    # ---- 待机动作：打瞌睡（缓慢压扁一点点，再慢慢恢复）----
    def _idle_doze(self):
        base_w = self._base_size.width()
        base_h = self._base_size.height()
        base_pos = self._base_pos

        squash_h = int(base_h * 0.94)
        squash_w = int(base_w * 1.04)
        squash_pos = QPoint(base_pos.x() - (squash_w - base_w) // 2,
                            base_pos.y() + (base_h - squash_h))

        seq = QSequentialAnimationGroup(self)
        for target_size, target_pos, dur in [
            (QSize(squash_w, squash_h), squash_pos, 1400),
            (QSize(base_w, base_h), base_pos, 1400),
        ]:
            grp = QParallelAnimationGroup(self)
            a_size = QPropertyAnimation(self, b"size")
            a_size.setDuration(dur)
            a_size.setEndValue(target_size)
            a_size.setEasingCurve(QEasingCurve.InOutSine)
            a_pos = QPropertyAnimation(self, b"pos")
            a_pos.setDuration(dur)
            a_pos.setEndValue(target_pos)
            a_pos.setEasingCurve(QEasingCurve.InOutSine)
            grp.addAnimation(a_size)
            grp.addAnimation(a_pos)
            seq.addAnimation(grp)

        def _restore():
            self.resize(base_w, base_h)
            self.move(base_pos)

        seq.finished.connect(_restore)
        self._anim = seq
        # 临时放开尺寸限制
        self.setMinimumSize(1, 1)
        self.setMaximumSize(16777215, 16777215)
        seq.start()

    # ---- 待机动作：左右张望（比互动版本更慢更小幅）----
    def _idle_look_around(self):
        base = self._base_pos
        amp = max(4, self.width() // 40)
        seq = QSequentialAnimationGroup(self)
        offsets = [amp, 0, -amp, 0]
        prev = base
        for off in offsets:
            target = QPoint(base.x() + off, base.y())
            a = QPropertyAnimation(self, b"pos")
            a.setDuration(520)
            a.setStartValue(prev)
            a.setEndValue(target)
            a.setEasingCurve(QEasingCurve.InOutSine)
            seq.addAnimation(a)
            prev = target
        seq.finished.connect(lambda: self.move(base))
        self._anim = seq
        seq.start()

    # ---------- 主动搭话 ----------
    def _schedule_proactive(self):
        """安排下一次主动搭话（随机分钟数）"""
        if not self._proactive_enabled:
            return
        minutes = random.randint(PROACTIVE_MIN_MINUTES, PROACTIVE_MAX_MINUTES)
        self._proactive_timer.start(minutes * 60 * 1000)

    def _on_proactive_tick(self):
        """
        主动搭话触发：
        - 若配置了 API：发一条"提示 LLM 主动搭话"的隐藏消息，等回复冒气泡
        - 若未配置：直接冒一个本地独白气泡
        """
        if not self._proactive_enabled:
            return

        anim_running = (self._anim is not None
                        and self._anim.state() == QPropertyAnimation.Running)
        if anim_running or self._phys_active:
            # 忙的时候先跳过，1 分钟后再看
            self._proactive_timer.start(60 * 1000)
            return

        if self._chat.connected:
            # 给 LLM 的"暗号"提示词：告诉它"该主动搭话了"
            nickname = self._config.get("nickname", "诶嘿")
            hint = f"[系统提示]距离上次对话已过去一段时间，请你（奏）主动对{nickname}说一句简短温柔的话，不要重复以前说过的内容。"
            self._chat.send_user_message(hint)
        else:
            # 离线：直接来一句本地独白
            raw = random.choice(self._idle_dialogues)
            from pet_renderer import parse_emotion_tag
            emotion, clean = parse_emotion_tag(raw)
            self._show_bubble(clean, duration_ms=3000)
            if emotion:
                self._renderer.on_message(raw, self)

        # 安排下一次
        self._schedule_proactive()

    def _toggle_idle(self):
        self._idle_enabled = not self._idle_enabled
        self._config["idle_animation"] = self._idle_enabled
        save_config(self._config)
        if self._idle_enabled:
            self._last_interaction_ms = self._elapsed_ms()
            self._schedule_idle_check(IDLE_TRIGGER_MS)
            self._show_bubble("……好，我会自己待着的。", duration_ms=1800)
        else:
            self._idle_timer.stop()
            self._show_bubble("……嗯，我会一直看着你。", duration_ms=1800)

    def _toggle_proactive(self):
        self._proactive_enabled = not self._proactive_enabled
        self._config["proactive_chat"] = self._proactive_enabled
        save_config(self._config)
        if self._proactive_enabled:
            self._schedule_proactive()
            self._show_bubble("……那我，偶尔来找你说话，可以吗？", duration_ms=2400)
        else:
            self._proactive_timer.stop()
            self._show_bubble("……好，不打扰你了。", duration_ms=2000)

    # ---- 动作 1：跳跃 ----
    def _toggle_autostart(self):
        new_state = not self._autostart_enabled
        ok = set_autostart_enabled(new_state)
        if ok:
            self._autostart_enabled = new_state
            self._config["auto_start"] = new_state
            save_config(self._config)
            msg = "[emotion:happy]……开机自启已开启。" if new_state else "[emotion:neutral]……开机自启已关闭。"
            self._show_bubble(msg, duration_ms=2000)
        else:
            self._show_bubble("……设置开机自启失败了。", duration_ms=2500)

    def _interact_jump(self):
        start = self._base_pos
        peak = QPoint(start.x(), start.y() - int(self.height() * 0.35))

        up = QPropertyAnimation(self, b"pos")
        up.setDuration(240)
        up.setStartValue(start)
        up.setEndValue(peak)
        up.setEasingCurve(QEasingCurve.OutQuad)

        down = QPropertyAnimation(self, b"pos")
        down.setDuration(260)
        down.setStartValue(peak)
        down.setEndValue(start)
        down.setEasingCurve(QEasingCurve.InQuad)

        seq = QSequentialAnimationGroup(self)
        seq.addAnimation(up)
        seq.addAnimation(down)
        seq.finished.connect(lambda: self.move(start))
        self._anim = seq
        seq.start()

    # ---- 动作 2：压扁回弹 ----
    def _interact_squash(self):
        base_w = self._base_size.width()
        base_h = self._base_size.height()
        base_pos = self._base_pos

        squash_h = int(base_h * 0.72)
        squash_w = int(base_w * 1.18)
        squash_pos = QPoint(base_pos.x() - (squash_w - base_w) // 2,
                            base_pos.y() + (base_h - squash_h))

        stretch_h = int(base_h * 1.15)
        stretch_w = int(base_w * 0.92)
        stretch_pos = QPoint(base_pos.x() + (base_w - stretch_w) // 2,
                             base_pos.y() - (stretch_h - base_h))

        seq = QSequentialAnimationGroup(self)

        for target_size, target_pos, dur, ease in [
            (QSize(squash_w, squash_h), squash_pos, 130, QEasingCurve.OutQuad),
            (QSize(stretch_w, stretch_h), stretch_pos, 160, QEasingCurve.OutQuad),
            (QSize(base_w, base_h), base_pos, 180, QEasingCurve.OutBounce),
        ]:
            grp = QParallelAnimationGroup(self)
            a_size = QPropertyAnimation(self, b"size")
            a_size.setDuration(dur)
            a_size.setEndValue(target_size)
            a_size.setEasingCurve(ease)
            a_pos = QPropertyAnimation(self, b"pos")
            a_pos.setDuration(dur)
            a_pos.setEndValue(target_pos)
            a_pos.setEasingCurve(ease)
            grp.addAnimation(a_size)
            grp.addAnimation(a_pos)
            seq.addAnimation(grp)

        def _restore():
            self.resize(base_w, base_h)
            self.move(base_pos)

        seq.finished.connect(_restore)
        self._anim = seq
        # 由于使用 setFixedSize 会限制 size 动画，这里临时放开尺寸限制
        self.setMinimumSize(1, 1)
        self.setMaximumSize(16777215, 16777215)
        seq.start()

    # ---- 动作 3：左右抖动 ----
    def _interact_shake(self):
        base = self._base_pos
        amp = max(8, self.width() // 20)

        seq = QSequentialAnimationGroup(self)
        offsets = [amp, -amp, int(amp * 0.7), int(-amp * 0.7),
                   int(amp * 0.4), int(-amp * 0.4), 0]
        prev = base
        for off in offsets:
            target = QPoint(base.x() + off, base.y())
            a = QPropertyAnimation(self, b"pos")
            a.setDuration(60)
            a.setStartValue(prev)
            a.setEndValue(target)
            a.setEasingCurve(QEasingCurve.InOutSine)
            seq.addAnimation(a)
            prev = target
        seq.finished.connect(lambda: self.move(base))
        self._anim = seq
        seq.start()

    # ---------- 物理掉落 + 弹跳 ----------
    @staticmethod
    def _elapsed_ms():
        """返回一个单调递增的毫秒时间戳"""
        import time
        return int(time.perf_counter() * 1000)

    def _stop_physics(self):
        if self._phys_active:
            self._phys_timer.stop()
            self._phys_active = False

    def _start_physics_from_drag(self):
        """根据拖动轨迹计算释放速度，启动物理模拟"""
        vx, vy = 0.0, 0.0
        tracker = self._drag_velocity_tracker
        if len(tracker) >= 2:
            # 取最早和最晚的采样点算平均速度
            t0, p0 = tracker[0]
            t1, p1 = tracker[-1]
            dt = max(1, t1 - t0)  # ms
            # 转为 px / 16ms (一帧)
            vx = (p1.x() - p0.x()) / dt * 16.0
            vy = (p1.y() - p0.y()) / dt * 16.0

        # 限速，避免飞出太远
        max_v = 45.0
        vx = max(-max_v, min(max_v, vx))
        vy = max(-max_v, min(max_v, vy))

        self._phys_vx = vx
        self._phys_vy = vy
        pos = self.pos()
        self._phys_x = float(pos.x())
        self._phys_y = float(pos.y())
        self._phys_active = True
        self._phys_timer.start()

    def _physics_step(self):
        """每帧物理更新：重力加速、位置移动、地面/墙壁碰撞反弹（缓降）"""
        GRAVITY = 0.35        # 重力加速度 (px/frame^2)，越小掉得越慢
        AIR_DRAG = 0.985      # 空气阻力（每帧 vy 乘以此值），让下降有终端速度
        BOUNCE = 0.45         # 弹性系数（落地反弹保留的速度比例）
        FRICTION_X = 0.94     # 水平摩擦
        MAX_FALL_SPEED = 9.0  # 下落终端速度上限
        STOP_THRESHOLD = 0.6  # 速度低于此且在地面则停止

        active_screen = QGuiApplication.screenAt(self.geometry().center()) or QApplication.primaryScreen()
        screen = active_screen.availableGeometry()
        pet_w = self.width()
        pet_h = self.height()

        # 地面 = 屏幕可用区域底部
        floor_y = screen.bottom() - pet_h + 1
        ceil_y = screen.top()
        left_x = screen.left()
        right_x = screen.right() - pet_w + 1

        # 更新速度
        self._phys_vy += GRAVITY
        self._phys_vy *= AIR_DRAG  # 空气阻力
        if self._phys_vy > MAX_FALL_SPEED:
            self._phys_vy = MAX_FALL_SPEED  # 终端速度
        self._phys_vx *= FRICTION_X

        # 更新位置
        self._phys_x += self._phys_vx
        self._phys_y += self._phys_vy

        # 碰撞检测 - 地面
        if self._phys_y >= floor_y:
            self._phys_y = floor_y
            self._phys_vy = -abs(self._phys_vy) * BOUNCE

        # 碰撞检测 - 天花板
        if self._phys_y < ceil_y:
            self._phys_y = ceil_y
            self._phys_vy = abs(self._phys_vy) * BOUNCE

        # 碰撞检测 - 左墙
        if self._phys_x < left_x:
            self._phys_x = left_x
            self._phys_vx = abs(self._phys_vx) * BOUNCE

        # 碰撞检测 - 右墙
        if self._phys_x > right_x:
            self._phys_x = right_x
            self._phys_vx = -abs(self._phys_vx) * BOUNCE

        # 移动窗口
        self.move(int(self._phys_x), int(self._phys_y))

        # 判断是否停止：在地面附近且速度很小
        on_floor = abs(self._phys_y - floor_y) < 2
        speed = abs(self._phys_vx) + abs(self._phys_vy)
        if on_floor and speed < STOP_THRESHOLD:
            self._phys_y = floor_y
            self.move(int(self._phys_x), int(self._phys_y))
            self._stop_physics()
            self._base_pos = self.pos()


# -------------------- 配置文件 --------------------
def config_path() -> str:
    """配置文件路径：exe 同目录下 config.json"""
    if hasattr(sys, "_MEIPASS"):
        # 打包后：放在 exe 所在目录
        base = os.path.dirname(sys.executable)
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, "config.json")


DEFAULT_CONFIG = {
    "nickname": "诶嘿",                # 奏对你的称呼
    # 直连 API（OpenAI 兼容接口，如 DeepSeek / Kimi / 智谱 / SiliconFlow / OpenAI / Gemini 等）
    "api_base_url": "",                # 例如 https://api.deepseek.com/v1
    "api_key": "",
    "api_model": "",                   # 例如 deepseek-chat
    # AI 自主选动作用的独立模型（留空则复用主对话模型）
    "motion_api_base_url": "",
    "motion_api_key": "",
    "motion_api_model": "",
    # 载体：图片 or Live2D
    "pet_mode": "image",               # "image" | "live2d"
    "image_path": "",                  # 空 → 用内置 1.png
    "live2d_model_path": "",           # xxx.model3.json 的绝对路径
    "ai_motion_picking": False,        # Live2D 时，让 AI 自己选一个动作配合回复
    "auto_memory": True,               # 对话中自动提炼长期记忆
    "auto_start": False,               # 是否开机自启
}


def load_config() -> dict:
    path = config_path()
    cfg = dict(DEFAULT_CONFIG)
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                cfg.update(json.load(f))
        except Exception as e:
            print(f"[Config] load error: {e}")
    return cfg


def save_config(cfg: dict):
    path = config_path()
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"[Config] save error: {e}")


# -------------------- API 与模型设置对话框 --------------------
class ApiSettingsDialog(QDialog):
    """
    配置 Base URL, API Key, 主对话模型及可选的动作模型。
    """

    def __init__(self, config: dict, parent=None):
        super().__init__(parent)
        self._base_config = dict(config)
        self.setWindowTitle("API 与模型设置")
        self.setWindowFlags(self.windowFlags() | Qt.WindowStaysOnTopHint)
        self.resize(480, 420)

        self._nickname = QLineEdit(str(config.get("nickname", "诶嘿")))
        self._nickname.setPlaceholderText("奏对你的称呼（例如：诶嘿、老师、制作人）")

        self._api_base_url = QLineEdit(config.get("api_base_url", ""))
        self._api_base_url.setPlaceholderText("例如 https://api.deepseek.com/v1")
        self._api_key = QLineEdit(config.get("api_key", ""))
        self._api_key.setEchoMode(QLineEdit.Password)
        self._api_key.setPlaceholderText("从服务商后台获取的 API key")

        self._api_model = QComboBox()
        self._api_model.setEditable(True)
        saved_model = config.get("api_model", "")
        if saved_model:
            self._api_model.addItem(saved_model)
            self._api_model.setCurrentText(saved_model)
        self._api_model.lineEdit().setPlaceholderText("例如 deepseek-chat，或点「获取」自动拉取")
        self._fetch_btn = QPushButton("获取")
        self._fetch_btn.setFixedWidth(48)
        self._fetch_btn.setToolTip("从服务商 /models 接口获取可用模型列表")
        self._fetch_btn.clicked.connect(self._fetch_models)
        self._manager = QNetworkAccessManager(self)

        model_row = QHBoxLayout()
        model_row.addWidget(self._api_model, 1)
        model_row.addWidget(self._fetch_btn)
        model_widget = QWidget()
        model_widget.setLayout(model_row)

        self._auto_memory = QCheckBox("启用对话自动记忆（在聊天中自动学习喜好与习惯）")
        self._auto_memory.setChecked(config.get("auto_memory", True))

        direct_form = QFormLayout()
        direct_form.addRow("你的昵称", self._nickname)
        direct_form.addRow("Base URL", self._api_base_url)
        direct_form.addRow("API Key", self._api_key)
        direct_form.addRow("主模型", model_widget)
        direct_form.addRow(self._auto_memory)
        self._direct_group = QGroupBox("主对话模型设置")
        self._direct_group.setLayout(direct_form)

        # AI 自主选动作用的独立模型
        self._motion_api_base_url = QLineEdit(config.get("motion_api_base_url", ""))
        self._motion_api_base_url.setPlaceholderText("留空=复用主对话模型；本地如 http://127.0.0.1:11434/v1")
        self._motion_api_key = QLineEdit(config.get("motion_api_key", ""))
        self._motion_api_key.setEchoMode(QLineEdit.Password)
        self._motion_api_key.setPlaceholderText("本地部署通常留空即可")

        self._motion_api_model = QComboBox()
        self._motion_api_model.setEditable(True)
        saved_motion_model = config.get("motion_api_model", "")
        if saved_motion_model:
            self._motion_api_model.addItem(saved_motion_model)
            self._motion_api_model.setCurrentText(saved_motion_model)
        self._motion_api_model.lineEdit().setPlaceholderText("例如 deepseek-r1，或点「获取」自动拉取")
        self._motion_fetch_btn = QPushButton("获取")
        self._motion_fetch_btn.setFixedWidth(48)
        self._motion_fetch_btn.setToolTip("从服务商 /models 接口获取可用模型列表")
        self._motion_fetch_btn.clicked.connect(self._fetch_motion_models)

        motion_model_row = QHBoxLayout()
        motion_model_row.addWidget(self._motion_api_model, 1)
        motion_model_row.addWidget(self._motion_fetch_btn)
        motion_model_widget = QWidget()
        motion_model_widget.setLayout(motion_model_row)

        motion_form = QFormLayout()
        motion_form.addRow("Base URL", self._motion_api_base_url)
        motion_form.addRow("API Key", self._motion_api_key)
        motion_form.addRow("动作模型", motion_model_widget)
        motion_note = QLabel(
            "建议指到免费或本地部署的小模型（如本地 Ollama 跑 deepseek-r1），这样自动选动作不会消耗主对话的 token。"
        )
        motion_note.setWordWrap(True)
        motion_note.setStyleSheet("color: #666; font-size: 11px;")

        motion_layout = QVBoxLayout()
        motion_layout.addLayout(motion_form)
        motion_layout.addWidget(motion_note)
        self._motion_group = QGroupBox("AI 自主选动作模型（可选）")
        self._motion_group.setLayout(motion_layout)

        note = QLabel(
            "· 支持任何 OpenAI 兼容接口（DeepSeek / Kimi / 智谱 / SiliconFlow / OpenAI / Gemini 等）。\n"
            "· 原生支持本地对话历史与长期记忆（可在右键「记忆管理…」中查看与编辑）。"
        )
        note.setWordWrap(True)
        note.setStyleSheet("color: #666; font-size: 11px;")

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(self._direct_group)
        layout.addWidget(self._motion_group)
        layout.addWidget(note)
        layout.addWidget(buttons)

    def _fetch_motion_models(self):
        base_url = self._motion_api_base_url.text().strip() or self._api_base_url.text().strip()
        api_key = self._motion_api_key.text().strip() or self._api_key.text().strip()
        if not base_url:
            QMessageBox.warning(self, "获取模型", "先填一下 Base URL 吧。")
            return

        self._motion_fetch_btn.setEnabled(False)
        self._motion_fetch_btn.setText("…")
        reply = request_models(self._manager, base_url, api_key)
        reply.finished.connect(lambda: self._on_motion_models_fetched(reply))

    def _on_motion_models_fetched(self, reply):
        self._motion_fetch_btn.setEnabled(True)
        self._motion_fetch_btn.setText("获取")
        ids, error = parse_models_response(reply)
        reply.deleteLater()
        if error:
            QMessageBox.warning(self, "获取模型", f"……{error}")
            return

        current = self._motion_api_model.currentText().strip()
        self._motion_api_model.clear()
        self._motion_api_model.addItems(ids)
        if current and current in ids:
            self._motion_api_model.setCurrentText(current)
        elif current:
            self._motion_api_model.insertItem(0, current)
            self._motion_api_model.setCurrentIndex(0)

    def _fetch_models(self):
        base_url = self._api_base_url.text().strip()
        api_key = self._api_key.text().strip()
        if not base_url:
            QMessageBox.warning(self, "获取模型", "先填一下 Base URL 吧。")
            return

        self._fetch_btn.setEnabled(False)
        self._fetch_btn.setText("…")
        reply = request_models(self._manager, base_url, api_key)
        reply.finished.connect(lambda: self._on_models_fetched(reply))

    def _on_models_fetched(self, reply):
        self._fetch_btn.setEnabled(True)
        self._fetch_btn.setText("获取")
        ids, error = parse_models_response(reply)
        reply.deleteLater()
        if error:
            QMessageBox.warning(self, "获取模型", f"……{error}")
            return

        current = self._api_model.currentText().strip()
        self._api_model.clear()
        self._api_model.addItems(ids)
        if current and current in ids:
            self._api_model.setCurrentText(current)
        elif current:
            self._api_model.insertItem(0, current)
            self._api_model.setCurrentIndex(0)

    def get_config(self) -> dict:
        cfg = dict(self._base_config)
        cfg["nickname"] = self._nickname.text().strip() or "诶嘿"
        cfg["api_base_url"] = self._api_base_url.text().strip()
        cfg["api_key"] = self._api_key.text().strip()
        cfg["api_model"] = self._api_model.currentText().strip()
        cfg["auto_memory"] = self._auto_memory.isChecked()
        cfg["motion_api_base_url"] = self._motion_api_base_url.text().strip()
        cfg["motion_api_key"] = self._motion_api_key.text().strip()
        cfg["motion_api_model"] = self._motion_api_model.currentText().strip()
        return cfg


class ChatInputWindow(QWidget):
    """浮动在桌宠旁边的小输入框"""
    message_sent = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedSize(280, 40)

        self._input = QLineEdit(self)
        self._input.setPlaceholderText("和奏说点什么……")
        self._input.setGeometry(4, 4, 272, 32)
        self._input.setFont(QFont("Microsoft YaHei", 10))
        self._input.setStyleSheet(
            "QLineEdit {"
            "  background: rgba(255,255,255,230);"
            "  border: 1.5px solid rgba(100,100,140,180);"
            "  border-radius: 14px;"
            "  padding: 4px 12px;"
            "}"
        )
        self._input.returnPressed.connect(self._on_enter)

    def _on_enter(self):
        text = self._input.text().strip()
        if text:
            self.message_sent.emit(text)
            self._input.clear()

    def show_near(self, pet_pos: QPoint, pet_size: QSize):
        """显示在桌宠左侧或右侧"""
        active_screen = QGuiApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        screen = active_screen.availableGeometry()
        x = pet_pos.x() - self.width() - 8
        y = pet_pos.y() + pet_size.height() // 2 - self.height() // 2
        if x < screen.left():
            x = pet_pos.x() + pet_size.width() + 8
        self.move(x, y)
        self.show()
        self._input.setFocus()


# --------------------------- 入口 ---------------------------
def main():
    # 确保工作目录为程序所在目录（开机自启或快捷方式启动时工作目录可能是 System32）
    if getattr(sys, "frozen", False):
        os.chdir(os.path.dirname(sys.executable))
    else:
        os.chdir(os.path.dirname(os.path.abspath(__file__)))

    # 高 DPI 支持
    if hasattr(Qt, "AA_EnableHighDpiScaling"):
        QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    if hasattr(Qt, "AA_UseHighDpiPixmaps"):
        QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)

    # 让 QOpenGLWidget 拿到带 alpha 通道的默认 surface 格式——Live2D 模式下透明背景所需
    fmt = QSurfaceFormat()
    fmt.setAlphaBufferSize(8)
    QSurfaceFormat.setDefaultFormat(fmt)

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)  # 关闭窗口时不退出，靠菜单退出

    pet = PetWindow()
    pet.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    if sys.argv[1:] == ["--check-live2d"]:
        sys.exit(0 if LIVE2D_AVAILABLE else 1)
    main()
