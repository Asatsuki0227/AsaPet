# -*- coding: utf-8 -*-
"""
桌宠渲染层抽象。

两种载体：
- ImageRenderer  —— 单张透明 PNG，用 QLabel 显示，交互靠窗口级 QPropertyAnimation（跳/压/抖）
- Live2DRenderer —— Cubism 3+ Live2D 模型，用 QOpenGLWidget + live2d-py 渲染，交互靠 StartMotion

PetWindow 只维护窗口壳（拖动/托盘/菜单/气泡/AstrBot），把「点击时做什么」「待机时做什么」
「收到消息时做什么」委托给当前 renderer。

Live2D 依赖 live2d-py（`pip install live2d-py`，需 Python ≥ 3.11）。若未安装，Live2DRenderer
构造时抛 RuntimeError，图片模式仍可正常使用。
"""
from __future__ import annotations

import os
import json
import random
import time
from typing import Callable, Optional

from PySide6.QtCore import Qt, QObject, QPoint, QSize, QTimer, Signal
from PySide6.QtGui import QIcon, QImage, QPixmap
from PySide6.QtWidgets import QLabel, QWidget

# live2d-py 是可选依赖：图片模式下不需要
try:
    import live2d.v3 as _live2d  # noqa: F401
    from PySide6.QtOpenGLWidgets import QOpenGLWidget
    LIVE2D_AVAILABLE = True
except Exception as error:
    LIVE2D_ERROR = f"Live2D 加载失败（{type(error).__name__}: {error}）。请使用完整发布包或按 requirements.txt 安装源码依赖。"
    print(LIVE2D_ERROR)
    _live2d = None
    QOpenGLWidget = None  # type: ignore
    LIVE2D_AVAILABLE = False


# --------------------------- 抽象基类 ---------------------------
class PetRenderer(QObject):
    """
    渲染载体基类。子类实现具体的显示与交互反应。

    natural_size_changed —— Live2D 场景里，模型加载完后才知道画布宽高比；发这个信号让
    PetWindow 重新按 pet_height 计算窗口尺寸。图片模式 __init__ 里同步就能算好，不发。
    tray_icon_changed —— Live2D 模式启动一小段时间后从渲染画面截图当托盘图标，用这个信号
    通知 PetWindow 去 setIcon。图片模式一次到位不用发。
    """
    natural_size_changed = Signal()
    tray_icon_changed = Signal()
    actions_ready = Signal()

    def prepare_hit_test(self) -> None:
        pass

    def widget(self) -> QWidget:
        raise NotImplementedError

    def natural_size_for_height(self, h: int) -> QSize:
        raise NotImplementedError

    def layout_for_size(self, size: QSize) -> None:
        raise NotImplementedError

    def set_display_height(self, h: int) -> QSize:
        raise NotImplementedError

    def tray_icon(self) -> QIcon:
        raise NotImplementedError

    def on_click(self, window) -> None:
        pass

    def on_idle(self, window) -> None:
        pass

    def on_message(self, text: str, window, pick_body: bool = True) -> None:
        pass

    def cleanup(self) -> None:
        pass

    def alpha_at(self, point: QPoint) -> int:
        """给点击穿透用：返回窗口局部坐标 point 处的不透明度（0-255）。
        不知道怎么查的渲染器保持 255（不透明/不穿透），不会比现在更差。"""
        return 255


# --------------------------- 图片模式 ---------------------------
class ImageRenderer(PetRenderer):

    def __init__(self, image_path: str, parent_widget: QWidget):
        super().__init__()
        pix = QPixmap(image_path)
        if pix.isNull():
            raise RuntimeError(f"无法加载图片: {image_path}")
        self._original = pix
        self._scaled: Optional[QPixmap] = None
        self._scaled_image: Optional[QImage] = None
        self._parent_widget = parent_widget
        self._label = QLabel(parent_widget)
        self._label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._label.setScaledContents(True)

    def widget(self) -> QWidget:
        return self._label

    def natural_size_for_height(self, h: int) -> QSize:
        ow = self._original.width()
        oh = self._original.height()
        return QSize(max(1, int(ow * h / oh)), h)

    def layout_for_size(self, size: QSize) -> None:
        w, h = size.width(), size.height()
        self._scaled = self._original.scaled(
            w, h, Qt.KeepAspectRatio, Qt.SmoothTransformation
        )
        self._scaled_image = self._scaled.toImage()
        self._label.setPixmap(self._scaled)
        self._label.setGeometry(0, 0, w, h)

    def alpha_at(self, point: QPoint) -> int:
        img = self._scaled_image
        if img is None or not img.rect().contains(point):
            return 255
        return img.pixelColor(point).alpha()

    def set_display_height(self, h: int) -> QSize:
        size = self.natural_size_for_height(h)
        self._parent_widget.resize(size)
        self.layout_for_size(size)
        return size

    def tray_icon(self) -> QIcon:
        if self._scaled is not None:
            return QIcon(self._scaled)
        return QIcon(self._original)

    def on_click(self, window) -> None:
        window.run_click_animation()

    def on_idle(self, window) -> None:
        window.run_idle_animation()


# --------------------------- Live2D 模式 ---------------------------
_MOOD_BUCKETS: dict[str, tuple[list[str], list[str]]] = {
    "happy":   (["glad", "delicious", "guts", "jump", "wink"],
                ["face_smile", "face_sparkling", "face_e"]),
    "sad":     (["sad", "trouble", "sigh"],
                ["face_sad", "face_cry"]),
    "angry":   (["angry", "shakehead"],
                ["face_angry"]),
    "shy":     (["shy", "blushed", "cheek"],
                ["face_shy", "face_hawawa"]),
    "sleepy":  (["sleep", "dizzy", "yurayura"],
                ["face_closeeye", "face_sleepy", "face_tired"]),
    "tease":   (["piece", "smug", "wink", "thumb"],
                ["face_smile", "face_e"]),
    "curious": (["tilthead", "lookaround", "lookaway", "lookleft", "lookright"],
                ["face_baffling", "face_normal"]),
    "neutral": (["nod", "pose", "forward", "relief", "fidget"],
                ["face_normal", "face_breath"]),
}

_IDLE_MOODS = ["neutral", "sleepy"]

# 情绪标签正则：匹配 [emotion:xxx] 或 [表情:xxx]
import re
_EMOTION_TAG_RE = re.compile(r"\[(?:emotion|表情)[：:]([a-zA-Z_]+)\]")

# 没有情绪标签时，从回复文字（动作描写 + 对话）里猜情绪。
# 按人设里常见的措辞分组关键词——不要求 AI 输出任何额外标签，纯靠文本本身判断。
_MOOD_KEYWORDS: dict[str, tuple[str, ...]] = {
    "happy":   ("笑", "开心", "高兴", "期待", "雀跃", "心动", "暖", "欣慰", "喜欢"),
    "sad":     ("难过", "伤心", "叹气", "叹了口气", "低落", "哭", "失落", "心疼",
                "愧疚", "罪恶感", "抱歉", "对不起", "沉默", "沮丧", "疲惫地"),
    "angry":   ("生气", "愠怒", "皱眉", "不满", "恼", "咬紧", "冷了下来"),
    "shy":     ("害羞", "脸红", "不好意思", "脸颊", "别过脸", "低下头", "小声",
                "耳朵红", "扭了扭", "捂住"),
    "sleepy":  ("困", "睡", "打哈欠", "没精神", "犯困", "眼皮", "昏昏沉沉"),
    "tease":   ("调皮", "逗", "促狭", "眨眼", "笑着说", "戳"),
    "curious": ("疑惑", "好奇", "歪头", "歪了", "不解", "思考", "？", "什么意思",
                "……是吗", "停顿"),
}


def guess_mood_from_text(text: str) -> str:
    """
    没有 [emotion:xxx] 标签时的兜底：按关键词命中数挑一个情绪桶，
    全都不中就落到 neutral（比纯随机更贴合安静低能量的人设，也不会跟话对不上）。
    """
    best_mood = "neutral"
    best_hits = 0
    for mood, keywords in _MOOD_KEYWORDS.items():
        hits = sum(1 for kw in keywords if kw in text)
        if hits > best_hits:
            best_hits = hits
            best_mood = mood
    return best_mood


# 具体动作词 → 模型动作组名里的关键片段（比情绪桶更精确，命中就直接播这个动作，
# 不用再从一整桶里随机抽）。value 是当前 Live2D 模型（v2_17kanade）动作命名里的
# 片段，比如 "w-adult01-nod" 的 "nod"。换模型后，这些片段如果对不上就自然落回情绪桶。
_ACTION_KEYWORDS: dict[str, tuple[str, ...]] = {
    "nod":       ("点头", "点了点头", "点点头"),
    "shakehead": ("摇头", "摇了摇头", "摇摇头"),
    "tilthead":  ("歪头", "歪了歪头", "歪了一下头", "侧过头", "偏了偏头"),
    "sigh":      ("叹气", "叹了口气", "轻叹", "叹了一声", "叹息"),
    "blushed":   ("脸红", "红了脸", "脸颊泛红", "耳朵红", "红着脸"),
    "cheek":     ("捂住脸", "捂脸", "摸了摸脸颊", "捂着脸"),
    "wink":      ("眨眼", "眨了眨眼", "眨眼睛", "眨了一下眼"),
    # 模型里没有「揉眼睛」这个动作，映到最接近的闭眼/困倦动作
    "sleep":     ("打哈欠", "犯困", "闭上眼", "闭起眼", "打了个哈欠",
                  "揉眼睛", "揉了揉眼睛", "揉着眼睛", "揉眼"),
    "yurayura":  ("摇摇晃晃", "晃了晃", "身体摇晃", "晃了晃身体"),
    "dizzy":     ("头晕", "眼前发黑", "晕乎乎"),
    "lookaway":  ("看向别处", "移开视线", "转过头去", "别过脸", "转开视线"),
    "lookdown":  ("低下头", "垂下眼", "垂着眼", "低着头", "垂下眼睛"),
    "lookleft":  ("看向左边", "望向左侧", "看向左侧"),
    "lookright": ("看向右边", "望向右侧", "看向右侧"),
    "lookaround": ("四处看", "环顾四周", "张望", "四处张望"),
    "think":     ("思考", "想了想", "陷入思考", "沉思", "想了一会"),
    "fidget":    ("坐立不安", "小动作", "手指绞在一起", "不自然地动了动"),
    "trouble":   ("为难", "不知所措", "手足无措"),
    "relief":    ("松了口气", "松了一口气", "放松下来"),
}


def guess_specific_action(text: str) -> Optional[str]:
    """
    比 guess_mood_from_text 更精确一层：找具体动作词（点头/摇头/歪头/叹气/
    揉眼睛……），命中就返回对应的动作片段，交给 MotionPicker.pick_specific
    直接定位那个动作，而不是从一整个情绪桶里随机抽。没命中返回 None，
    调用方应回退到情绪桶。
    """
    best_kw = None
    best_hits = 0
    for kw, phrases in _ACTION_KEYWORDS.items():
        hits = sum(1 for p in phrases if p in text)
        if hits > best_hits:
            best_hits = hits
            best_kw = kw
    return best_kw


def _generate_motion_map(all_groups: list[str]) -> dict[str, list[str]]:
    """按关键词自动把 group 分到各情绪桶里，返回映射 dict。"""
    import re
    mapping: dict[str, list[str]] = {}
    for mood, (body_keywords, face_prefixes) in _MOOD_BUCKETS.items():
        hits = []
        for g in all_groups:
            if g.startswith("w-"):
                # 取最后一段去掉数字后缀作为关键词
                tail = g.rsplit("-", 1)[-1]
                tail_clean = re.sub(r"\d+$", "", tail).rstrip("B").rstrip("C")
                if tail_clean in body_keywords:
                    hits.append(g)
            elif g.startswith("face_"):
                if any(g.startswith(p) for p in face_prefixes):
                    hits.append(g)
        mapping[mood] = hits
    mapping.setdefault("click", mapping.get("happy", [])[:8] + mapping.get("tease", [])[:5])
    mapping.setdefault("idle", mapping.get("neutral", [])[:8] + mapping.get("sleepy", [])[:5])
    return mapping


def _load_or_create_motion_map(model_json_path: str, all_groups: list[str]) -> dict[str, list[str]]:
    """
    在模型同目录下找 motion_map.json。
    存在就读取（用户可能手动调过），不存在就自动生成一份。
    """
    model_dir = os.path.dirname(model_json_path)
    map_path = os.path.join(model_dir, "motion_map.json")
    if os.path.exists(map_path):
        try:
            with open(map_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    # 自动生成
    mapping = _generate_motion_map(all_groups)
    try:
        with open(map_path, "w", encoding="utf-8") as f:
            json.dump(mapping, f, ensure_ascii=False, indent=2)
    except Exception:
        pass
    return mapping


# 眨眼参数：固定表情时不锁这两个，交给 SetAutoBlinkEnable 继续驱动
_EYE_OPEN_PARAMS = {"ParamEyeLOpen", "ParamEyeROpen"}


def _load_face_params(model_json_path: str, group: str) -> dict[str, float]:
    """
    把 face_xxx motion 的参数曲线读成 {param_id: value}。

    face_* 的 motion3.json 里每条 Parameter 曲线首尾值恒定（Segments = [t0, v0, type, t1, v1]），
    所以取 v0 就等价于「这个表情下该参数应该是多少」。解析失败返回空 dict，静默降级。
    """
    try:
        model_dir = os.path.dirname(model_json_path)
        with open(model_json_path, "r", encoding="utf-8") as f:
            model_json = json.load(f)
        entries = model_json.get("FileReferences", {}).get("Motions", {}).get(group, [])
        if not entries:
            return {}
        rel = entries[0].get("File", "")
        if not rel:
            return {}
        motion_path = os.path.join(model_dir, rel)
        with open(motion_path, "r", encoding="utf-8") as f:
            motion_json = json.load(f)
        params: dict[str, float] = {}
        for curve in motion_json.get("Curves", []):
            if curve.get("Target") != "Parameter":
                continue
            pid = curve.get("Id")
            if pid in _EYE_OPEN_PARAMS:
                continue  # 眨眼交给 SetAutoBlinkEnable，不锁死
            segments = curve.get("Segments", [])
            if pid and len(segments) >= 2:
                params[pid] = float(segments[1])
        return params
    except Exception as e:
        print(f"[Live2D] load face params({group}) failed: {e}")
        return {}


def parse_emotion_tag(text: str) -> tuple[Optional[str], str]:
    """
    从文本中提取 [emotion:xxx] 标签。
    返回 (emotion_or_None, 去掉标签后的文本)。
    """
    m = _EMOTION_TAG_RE.search(text)
    if m:
        emotion = m.group(1).lower()
        clean_text = text[:m.start()] + text[m.end():]
        return emotion, clean_text.strip()
    return None, text


class MotionPicker:

    _COMMON_IDLE = ("Idle", "idle", "")
    _COMMON_TAP = ("TapBody", "tap_body", "Tap", "tap")

    def __init__(self, all_groups: list[str], motion_map: Optional[dict[str, list[str]]] = None):
        self._all_groups = list(all_groups)
        self._all_body = [g for g in all_groups if g.startswith("w-")]
        self._all_face = [g for g in all_groups if g.startswith("face_")]
        if not self._all_body and not self._all_face:
            self._all_body = [g for g in all_groups]

        if motion_map:
            # 从用户自定义映射文件初始化，只保留模型里实际存在的 group
            group_set = set(all_groups)
            self._map: dict[str, list[str]] = {}
            for mood, groups in motion_map.items():
                valid = [g for g in groups if g in group_set]
                self._map[mood] = valid
        else:
            # 按关键词分桶
            import re as _re
            self._map = {}
            for mood, (body_keywords, face_prefixes) in _MOOD_BUCKETS.items():
                body_hits = []
                for g in self._all_body:
                    tail = g.rsplit("-", 1)[-1]
                    tail_clean = _re.sub(r"\d+$", "", tail).rstrip("B").rstrip("C")
                    if tail_clean in body_keywords:
                        body_hits.append(g)
                face_hits = [g for g in self._all_face
                             if any(g.startswith(p) for p in face_prefixes)]
                self._map[mood] = body_hits + face_hits
            # 官方命名兜底
            neutral_extra = [g for g in self._all_groups
                             if any(g == n or g.startswith(n) for n in self._COMMON_IDLE if n)]
            if neutral_extra:
                self._map["neutral"] = self._map.get("neutral", []) + neutral_extra
            happy_extra = [g for g in self._all_groups
                           if any(g == n or g.startswith(n) for n in self._COMMON_TAP if n)]
            if happy_extra:
                self._map["happy"] = self._map.get("happy", []) + happy_extra

    def pick(self, mood: str) -> Optional[str]:
        """
        从指定情绪桶里随机挑一个身体动作返回。

        表情由「固定表情」机制单独负责（见 Live2DGLWidget.set_fixed_face），所以这里
        只挑身体动作，不会回落到 face_* —— 否则播表情就没身体动作了。
        """
        groups = [g for g in self._map.get(mood, []) if g.startswith("w-")]
        if not groups:
            groups = self._all_body
        if not groups:
            groups = self._all_groups
        return random.choice(groups) if groups else None

    def pick_specific(self, action_keyword: str) -> Optional[str]:
        """
        按动作关键片段（比如 "nod"、"sigh"）直接定位一个具体身体动作，而不是
        从情绪桶随机抽。命名规则跟 _generate_motion_map 一致：group 名去掉最后
        一段数字/B/C 后缀，剩下部分要等于这个关键片段。没找到返回 None，调用方
        应回退到情绪桶随机（guess_mood_from_text 那条路）。
        """
        import re as _re
        matches = []
        for g in self._all_body:
            tail = g.rsplit("-", 1)[-1]
            tail_clean = _re.sub(r"\d+$", "", tail).rstrip("B").rstrip("C")
            if tail_clean == action_keyword:
                matches.append(g)
        return random.choice(matches) if matches else None

    def available_moods(self) -> list[str]:
        """返回有至少一个动作的情绪列表。"""
        return [m for m, g in self._map.items() if g]

    def get_map(self) -> dict[str, list[str]]:
        """拷贝一份当前的情绪→动作映射，给动作编辑界面展示用。"""
        return {mood: list(groups) for mood, groups in self._map.items()}

    def set_map(self, mapping: dict[str, list[str]]) -> None:
        """用编辑界面保存的结果替换当前映射（只保留模型里确实存在的组名）。"""
        group_set = set(self._all_groups)
        self._map = {
            mood: [g for g in groups if g in group_set]
            for mood, groups in mapping.items()
        }

    def pick_face(self, mood: str) -> Optional[str]:
        """从指定情绪桶里随机挑一个表情（face_*）返回，没有就 None。"""
        faces = [g for g in self._map.get(mood, []) if g.startswith("face_")]
        return random.choice(faces) if faces else None


class Live2DGLWidget(QOpenGLWidget if LIVE2D_AVAILABLE else QWidget):
    model_ready = Signal(float)

    def __init__(self, model_json_path: str, parent: Optional[QWidget] = None):
        if not LIVE2D_AVAILABLE:
            raise RuntimeError(LIVE2D_ERROR)
        super().__init__(parent)
        self._model_path = model_json_path
        self._model = None
        self._gl_inited = False
        self._picker: Optional[MotionPicker] = None
        self._all_groups: list[str] = []
        self._fixed_face_name: Optional[str] = None
        self._fixed_face_params: dict[str, float] = {}
        self._pending_face: Optional[str] = None
        self._action_in_progress = False
        self._action_start_time = 0.0
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_AlwaysStackOnTop, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAutoFillBackground(False)
        self._timer = QTimer(self)
        self._timer.setInterval(34)
        self._timer.timeout.connect(self.update)
        self._alpha_cache: Optional[QImage] = None
        self._alpha_timestamp = 0.0

    def showEvent(self, event):
        super().showEvent(event)
        if self._model is not None:
            self._timer.start()

    def hideEvent(self, event):
        self.cleanup()
        super().hideEvent(event)

    def prepare_hit_test(self) -> None:
        if self._model is None or not self.isVisible():
            return
        now = time.monotonic()
        if self._alpha_cache is not None and now - self._alpha_timestamp < 0.05:
            return
        try:
            img = self.grabFramebuffer()
            # grabFramebuffer() 返回物理像素（随 devicePixelRatio 放大），直接存原图。
            # alpha_at 查询时再做坐标换算，不在这里 scale 回逻辑尺寸——
            # scale+SmoothTransformation 会模糊 alpha 边缘，使判定出现宽约数像素的误差带。
            self._alpha_cache = img
            self._alpha_timestamp = now
        except Exception as e:
            print(f"[Live2D] alpha cache refresh failed: {e}")

    def alpha_at(self, point: QPoint) -> int:
        """
        point 是窗口逻辑坐标（来自 mapFromGlobal / 鼠标事件）。
        grabFramebuffer() 返回物理像素图，需乘以 devicePixelRatio 才能对齐。
        否则在 1.5x/2x DPI 缩放屏幕上坐标偏左上方，把不透明的模型身体
        错误读成透明区域，造成「模型穿透」点击失效。
        """
        img = self._alpha_cache
        if img is None:
            return 255
        dpr = self.devicePixelRatio()
        px = int(point.x() * dpr)
        py = int(point.y() * dpr)
        if not (0 <= px < img.width() and 0 <= py < img.height()):
            return 255
        return img.pixelColor(px, py).alpha()

    def picker(self) -> Optional[MotionPicker]:
        return self._picker

    def set_fixed_face(self, group: Optional[str]) -> None:
        """
        固定一个表情。传 None 取消固定，回到由身体动作自带表情驱动。

        实现方式不是 StartMotion（那样会顶掉身体动作），而是把表情解析成一组参数值，
        在每帧 Update() 之后覆盖写入。眨眼参数（ParamEyeLOpen/ROpen）被排除在外，
        始终交给 SetAutoBlinkEnable 驱动，所以固定表情期间眼睛照常眨。
        """
        if self._model is None:
            # GL 还没起来，记下来等 initializeGL 里补上
            self._pending_face = group
            return

        if not group:
            # 不调 ResetParameters —— 那会把身体/服装图层参数一起打回默认值，
            # 露出模型默认姿态里叠在一起的多余图层（之前的"四只手"就是这个原因）。
            # 清空覆盖表就够了：下一帧 Update() 会让当前动作重新接管所有参数。
            self._fixed_face_name = None
            self._fixed_face_params = {}
            return

        params = _load_face_params(self._model_path, group)
        if not params:
            return
        self._fixed_face_name = group
        self._fixed_face_params = params

    def start_motion(self, group: str, priority: int) -> None:
        if self._model is None or not group:
            return
        try:
            self._model.StartMotion(group, 0, priority)
            if priority > _live2d.MotionPriority.IDLE:
                self._action_in_progress = True
                self._action_start_time = time.monotonic()
                self._timer.setInterval(16)
        except Exception as e:
            print(f"[Live2D] StartMotion({group}) failed: {e}")

    def _return_to_rest_pose(self) -> None:
        """动作播完后平滑切回标准放松站姿，手臂自然垂下"""
        if self._model is None or self._picker is None:
            return
        rest_group = None
        for candidate in ["w-normal01-pose", "w-adult01-pose", "w-adult02-pose", "w-adult05-pose", "w-normal03-pose"]:
            if candidate in self._all_groups:
                rest_group = candidate
                break
        if not rest_group:
            neutrals = self._picker.get_map().get("neutral", [])
            for g in neutrals:
                if "pose" in g:
                    rest_group = g
                    break
        if not rest_group:
            rest_group = self._picker.pick("neutral")

        if rest_group:
            try:
                self._model.StartMotion(rest_group, 0, _live2d.MotionPriority.IDLE)
            except Exception as e:
                print(f"[Live2D] return to rest pose failed: {e}")

    def initializeGL(self):
        _live2d.glInit()
        self._gl_inited = True
        try:
            self._model = _live2d.LAppModel()
            self._model.LoadModelJson(self._model_path)
            self._model.SetAutoBlinkEnable(True)
            self._model.SetAutoBreathEnable(True)
            aspect = 0.0
            try:
                cw, ch = self._model.GetCanvasSize()
                if ch > 0:
                    aspect = float(cw) / float(ch)
            except Exception:
                pass
            try:
                groups = list(self._model.GetMotionGroups().keys())
            except Exception:
                try:
                    groups = list(self._model.GetMotionGroups())
                except Exception:
                    groups = []
            self._all_groups = groups
            motion_map = _load_or_create_motion_map(self._model_path, groups)
            self._picker = MotionPicker(groups, motion_map)
            # 如果模型有 Idle/idle group，起手播一个让模型进入正常姿态
            # （某些模型默认 pose 会叠显所有图层，需要 motion 设参数来隐藏多余的）
            idle_group = None
            for g in groups:
                if g.lower() in ("idle", ""):
                    idle_group = g
                    break
            if idle_group is None:
                for g in groups:
                    if "idle" in g.lower():
                        idle_group = g
                        break
            if idle_group is not None:
                self._model.StartMotion(idle_group, 0, _live2d.MotionPriority.IDLE)
            else:
                # 这个模型没有专门的 idle 分组，不播动作的话会一直停在默认
                # 绑定姿势（大字型）。从 neutral 桶随机挑一个动作代替。
                startup_group = self._picker.pick("neutral")
                if startup_group:
                    self._model.StartMotion(startup_group, 0, _live2d.MotionPriority.IDLE)
            # 默认锁一个中性表情；点击/对话会临时切换，待机时保持不变
            default_face = self._picker.pick_face("neutral")
            if default_face:
                self.set_fixed_face(default_face)
        except Exception as e:
            print(f"[Live2D] load model failed: {e}")
            self._model = None
        if self._model is not None:
            self.model_ready.emit(aspect)
            self._model.Resize(self.width(), self.height())
            if self.isVisible():
                self._timer.start()
            # GL 就绪前设过的固定表情，这时候才能真正应用
            if self._pending_face:
                pending, self._pending_face = self._pending_face, None
                self.set_fixed_face(pending)

    def resizeGL(self, w: int, h: int):
        self._alpha_cache = None
        if self._model is not None:
            try:
                self._model.Resize(w, h)
            except Exception as e:
                print(f"[Live2D] Resize failed: {e}")

    def paintGL(self):
        _live2d.clearBuffer()
        if self._model is not None:
            try:
                self._model.Update()

                # 动作播完（或超时4.0秒兜底）自动平滑回归自然放松站姿，手臂自然放下
                if self._action_in_progress:
                    if self._model.IsMotionFinished() or time.monotonic() - self._action_start_time > 4.0:
                        self._action_in_progress = False
                        self._timer.setInterval(34)
                        self._return_to_rest_pose()

                # Update() 刚把当前 motion 的曲线写进参数，这里覆盖掉脸部那几十个，
                # 于是身体照着动作走、表情保持用户选的那个。顺序不能反。
                if self._fixed_face_params:
                    for pid, val in self._fixed_face_params.items():
                        self._model.SetParameterValue(pid, val)
                self._model.Draw()
            except Exception as e:
                print(f"[Live2D] draw failed: {e}")

    def cleanup(self):
        self._timer.stop()
        self._alpha_cache = None


class Live2DRenderer(PetRenderer):
    _initialized = False
    # 贴身宽度（画布宽高比算出来的）留不出甩手摆衣服的空间，实测个别动作
    # 展开幅度能到贴身宽度的 1.24 倍（w-happy11-pose），这里统一放宽到 1.3
    # 倍作缓冲区；高度不受影响，只是横向多留白，模型会自动居中在留白中间。
    _WIDTH_MARGIN = 1.3

    def __init__(self, model_json_path: str, parent_widget: QWidget):
        super().__init__()
        if not LIVE2D_AVAILABLE:
            raise RuntimeError(LIVE2D_ERROR)
        if not os.path.exists(model_json_path):
            raise FileNotFoundError(f"找不到 Live2D 模型: {model_json_path}")

        if not Live2DRenderer._initialized:
            _live2d.init()
            Live2DRenderer._initialized = True

        self._model_path = model_json_path
        self._parent_widget = parent_widget
        self._widget = Live2DGLWidget(model_json_path, parent_widget)
        self._widget.model_ready.connect(self._on_model_ready)
        self._tray_icon = QIcon()
        self._aspect = 0.75

    def _on_model_ready(self, aspect: float):
        self.actions_ready.emit()
        if aspect > 0 and abs(aspect - self._aspect) > 1e-3:
            self._aspect = aspect
            self.natural_size_changed.emit()

    def widget(self) -> QWidget:
        return self._widget

    def natural_size_for_height(self, h: int) -> QSize:
        return QSize(max(1, int(h * self._aspect * self._WIDTH_MARGIN)), h)

    def layout_for_size(self, size: QSize) -> None:
        self._widget.setGeometry(0, 0, size.width(), size.height())

    def set_display_height(self, h: int) -> QSize:
        size = self.natural_size_for_height(h)
        self._parent_widget.resize(size)
        self.layout_for_size(size)
        return size

    def tray_icon(self) -> QIcon:
        return self._tray_icon

    def model_path(self) -> str:
        return self._model_path

    def get_motion_map(self) -> Optional[dict[str, list[str]]]:
        """给动作编辑界面用：拿当前模型的情绪→动作映射。模型没加载完时返回 None。"""
        picker = self._widget.picker()
        if picker is None:
            return None
        return picker.get_map()

    def set_motion_map(self, mapping: dict[str, list[str]]) -> None:
        """编辑界面保存后调用：更新内存里的映射，并持久化到 motion_map.json。"""
        picker = self._widget.picker()
        if picker is None:
            return
        picker.set_map(mapping)
        map_path = os.path.join(os.path.dirname(self._model_path), "motion_map.json")
        try:
            with open(map_path, "w", encoding="utf-8") as f:
                json.dump(mapping, f, ensure_ascii=False, indent=2)
        except Exception as e:
            print(f"[Live2D] save motion_map failed: {e}")

    def test_play(self, group: str) -> None:
        """
        编辑界面里点"试播"用，不经过情绪桶随机。

        face_* 表情不是靠 StartMotion 播的——它是被 set_fixed_face 覆盖写死在
        每帧参数上的（见 paintGL），直接 StartMotion 会被下一帧的固定表情参数
        盖掉，画面上什么变化都看不出来，像是"没播出来"。所以表情类动作要走
        set_fixed_face，身体动作才走 play_action/StartMotion。
        """
        if group.startswith("face_"):
            self._widget.set_fixed_face(group)
        else:
            self.play_action(group)

    def get_available_actions(self) -> list[str]:
        """给 AI 自主选动作用：精简后（motion_map 里实际保留）的身体动作名去重列表。"""
        picker = self._widget.picker()
        if picker is None:
            return []
        names = set()
        for groups in picker.get_map().values():
            for g in groups:
                if g.startswith("w-"):
                    names.add(g)
        return sorted(names)

    def play_action(self, group: str) -> None:
        """AI 主动选中一个动作后调用：直接播放，不经过情绪桶随机。"""
        self._widget.start_motion(group, _live2d.MotionPriority.FORCE)

    def prepare_hit_test(self) -> None:
        self._widget.prepare_hit_test()

    def alpha_at(self, point: QPoint) -> int:
        return self._widget.alpha_at(point)

    def _play_mood(self, mood: str, priority: int, switch_face: bool = False):
        picker = self._widget.picker()
        if picker is None:
            return
        group = picker.pick(mood)
        if group:
            self._widget.start_motion(group, priority)
        if switch_face:
            face = picker.pick_face(mood)
            if face:
                self._widget.set_fixed_face(face)

    def on_click(self, window) -> None:
        # 戳一戳：播放互动动作（click/happy 桶），让点击有即时的肢体回馈
        picker = self._widget.picker()
        if picker is None:
            return
        group = picker.pick("click") or picker.pick("happy")
        if group:
            self._widget.start_motion(group, _live2d.MotionPriority.NORMAL)
        face = picker.pick_face("happy") or picker.pick_face("neutral")
        if face:
            self._widget.set_fixed_face(face)

    def on_idle(self, window) -> None:
        # 待机：只动身体，脸保持不变，不然没人看的时候表情也在乱切很奇怪
        mood = random.choice(_IDLE_MOODS)
        self._play_mood(mood, _live2d.MotionPriority.IDLE)

    def on_message(self, text: str, window, pick_body: bool = True) -> None:
        emotion, clean_text = parse_emotion_tag(text)
        mood = emotion if emotion else guess_mood_from_text(clean_text)

        picker = self._widget.picker()
        if picker is None:
            return

        if pick_body:
            # 先找具体动作词（点头/摇头/歪头/揉眼睛……），命中就直接播这个动作，
            # 比先归到情绪桶再随机抽更贴文字。没命中的动作词才回退到情绪桶随机。
            action_kw = None if emotion else guess_specific_action(clean_text)
            group = picker.pick_specific(action_kw) if action_kw else None
            if not group:
                group = picker.pick(mood)
            if group:
                self._widget.start_motion(group, _live2d.MotionPriority.NORMAL)

        face = picker.pick_face(mood)
        if face:
            self._widget.set_fixed_face(face)

    def cleanup(self):
        self._widget.cleanup()


# --------------------------- 工厂 ---------------------------
def make_renderer(mode: str, image_path: str, live2d_path: str,
                  parent_widget: QWidget) -> PetRenderer:
    if mode == "live2d":
        return Live2DRenderer(live2d_path, parent_widget)
    return ImageRenderer(image_path, parent_widget)
