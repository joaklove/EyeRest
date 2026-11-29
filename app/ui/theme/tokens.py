"""EyeRest Design Tokens（V0.7「芽芽陪伴」）。

方案 3 的视觉真源：薰衣草画布、奶油纸卡、珊瑚操作、叶绿守护。
旧 token 名全部保留，业务页面无需感知改名；需要区分语义的颜色
另设 CORAL / LEAF / LAVENDER / SUN / SKY，避免所有强调都挤在 PRIMARY。
"""

from __future__ import annotations

from PySide6.QtGui import QColor, QFont

# ----------------------------------------------------------------------
# 颜色（Color）
# ----------------------------------------------------------------------

# 背景
BG_CANVAS = "#E9E2FF"          # 薰衣草画布
BG_SURFACE = "#FFFDF7"         # 奶油纸卡
BG_SOFT = "#F3EDF8"            # 弱化底
BG_RAISED = "#FFFFFF"          # 浮层

# 边框
BORDER = "#D9CFE6"
BORDER_SOFT = "#E8DFF0"
BORDER_FOCUS = "#E66D58"

# 文字
TEXT_PRIMARY = "#39304F"
TEXT_SECONDARY = "#695D7C"
TEXT_MUTED = "#8C7F9F"
TEXT_DISABLED = "#C7BCD5"
TEXT_INVERTED = "#FFFFFF"

# 主色 = 叶绿：守护、完成、Toggle、进度起点
PRIMARY = "#69B99B"
PRIMARY_HOVER = "#58AA8C"
PRIMARY_PRESSED = "#3F8C71"
PRIMARY_SOFT = "#DFF2E7"
PRIMARY_TEXT = "#3F8C71"

# 珊瑚 = 品牌与主要操作
CORAL = "#FF8F78"
CORAL_DEEP = "#E66D58"
CORAL_SOFT = "#FFE3DA"

# 信息蓝（远眺）
INFO = "#8BC4E8"
INFO_DEEP = "#528EB6"
INFO_SOFT = "#E4F3FC"

# 兼容旧强调色语义：现指向珊瑚
ACCENT = CORAL
ACCENT_DEEP = CORAL_DEEP
ACCENT_SOFT = CORAL_SOFT

# 方案 3 的语义色
LAVENDER = "#E9E2FF"
LAVENDER_DEEP = "#CFC0FF"
LAVENDER_TEXT = "#8B72BC"
CREAM = "#FFF9EC"
PAPER = "#FFFDF7"
INK = TEXT_PRIMARY
MUTED = TEXT_SECONDARY
LEAF = PRIMARY
LEAF_DEEP = PRIMARY_PRESSED
LEAF_SOFT = PRIMARY_SOFT
SUN = "#F6CA62"
SUN_SOFT = "#FFF1C9"
SKY = INFO
SKY_DEEP = INFO_DEEP

# 状态
WARNING = "#D9A441"
WARNING_SOFT = SUN_SOFT
DANGER = "#DF7468"
DANGER_SOFT = "#FBE3DF"
SUCCESS = PRIMARY

# 节奏卡片四类
RHYTHM_BLINK = PRIMARY
RHYTHM_LOOK = INFO
RHYTHM_MOVE = CORAL
RHYTHM_DEEP = LAVENDER_TEXT

# 顶部导航（旧 Sidebar token 名保留给导出工具）
SIDEBAR_BG = BG_CANVAS
SIDEBAR_ITEM_HOVER = "#F3EDF8"
SIDEBAR_ITEM_ACTIVE_BG = BG_SURFACE
SIDEBAR_ITEM_ACTIVE_TEXT = TEXT_PRIMARY

# 阴影
SHADOW_CARD = "0 8px 20px rgba(77, 54, 113, 0.08)"
SHADOW_RAISED = "0 14px 30px rgba(77, 54, 113, 0.12)"
SHADOW_FOCUS = "0 0 0 3px rgba(230, 109, 88, 0.28)"

# ----------------------------------------------------------------------
# 遮罩与浮层（PositionEditor 编辑态）
# ----------------------------------------------------------------------
# alpha 用 0-1 小数，QSS 与 CSS 同义。
OVERLAY_SCRIM_RGBA: tuple[int, int, int, float] = (57, 48, 79, 0.55)
OVERLAY_TIP_BG_RGBA: tuple[int, int, int, float] = (57, 48, 79, 0.92)
OVERLAY_TIP_TEXT = "#FFFFFF"

# 视觉提示卡（真卡 + 编辑预览共用）
CUE_CARD_BG_RGBA: tuple[int, int, int, float] = (255, 253, 247, 0.96)
CUE_CARD_BORDER_RGBA: tuple[int, int, int, float] = (207, 192, 255, 0.72)


def rgba(value: tuple[int, int, int, float]) -> str:
    """``(r, g, b, a)`` -> Qt QSS 与 CSS 共同合法的 rgba() 字符串。"""
    r, g, b, a = value
    return f"rgba({r}, {g}, {b}, {a})"


def to_qcolor(value: tuple[int, int, int, float]) -> QColor:
    """``(r, g, b, a)`` -> QColor。"""
    r, g, b, a = value
    return QColor.fromRgbF(r / 255.0, g / 255.0, b / 255.0, a)


OVERLAY_SCRIM = rgba(OVERLAY_SCRIM_RGBA)
OVERLAY_TIP_BG = rgba(OVERLAY_TIP_BG_RGBA)
CUE_CARD_BG = rgba(CUE_CARD_BG_RGBA)
CUE_CARD_BORDER = rgba(CUE_CARD_BORDER_RGBA)

# ----------------------------------------------------------------------
# 字体（Typography）
# ----------------------------------------------------------------------

FONT_FAMILY = '"Segoe UI", "Microsoft YaHei UI", "PingFang SC", sans-serif'
FONT_DISPLAY: str | None = None

DISPLAY = 32
H1 = 22
H2 = 18
H3 = 16
BODY = 14
SECONDARY = 13
CAPTION = 12

WEIGHT_BOLD = QFont.Weight.Bold
WEIGHT_MEDIUM = QFont.Weight.Medium
WEIGHT_REGULAR = QFont.Weight.Normal

# ----------------------------------------------------------------------
# 间距（Spacing）
# ----------------------------------------------------------------------

SPACE_1 = 4
SPACE_2 = 8
SPACE_3 = 12
SPACE_4 = 16
SPACE_5 = 20
SPACE_6 = 24
SPACE_8 = 32
SPACE_10 = 40

# ----------------------------------------------------------------------
# 圆角（Radius）
# ----------------------------------------------------------------------

RADIUS_SM = 8
RADIUS_MD = 14
RADIUS_LG = 20
RADIUS_XL = 28
RADIUS_PILL = 999
RADIUS_CUE_CARD = 22

# 按钮几何（保留既有回归契约）
RADIUS_BUTTON = 16
BUTTON_PAD_V = SPACE_3
BUTTON_PAD_H = SPACE_6

# ----------------------------------------------------------------------
# 尺寸（Sizing）
# ----------------------------------------------------------------------

SIDEBAR_WIDTH = 200
WINDOW_DEFAULT_W = 900
WINDOW_DEFAULT_H = 680
WINDOW_MIN_W = 820
WINDOW_MIN_H = 600
