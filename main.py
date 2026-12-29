import ctypes
import json
import sys
from ctypes import wintypes
from pathlib import Path
from tempfile import NamedTemporaryFile
from PyQt5.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
                             QLabel, QSlider, QPushButton, QFrame, QGroupBox,
                             QSpinBox, QAbstractSpinBox, QComboBox, QInputDialog, QMessageBox,
                             QStyledItemDelegate, QDialog, QDialogButtonBox, QLineEdit, QCheckBox,
                             QSizeGrip)
from PyQt5.QtGui import QPainter, QPainterPath, QColor, QFont, QRegion
from PyQt5.QtCore import QAbstractNativeEventFilter, Qt, QPoint, QRect, QRectF, QSize, pyqtSignal
# 开启高DPI支持
QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)


# ==========================================
# 【新增组件】：带具体数值显示的滑块
# ==========================================
class LabeledSlider(QWidget):
    valueChangedSignal = pyqtSignal(int)

    # 增加 spin_min 参数
    def __init__(self, label_text, slider_min, slider_max, default_val, spin_min=None, spin_max=None):
        super().__init__()
        self.setStyleSheet("background-color: transparent;")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.label = QLabel(label_text)
        self.label.setFixedWidth(65)

        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(slider_min, slider_max)  # 滑块本身的负数下限
        self.slider.setValue(default_val)

        self.spinbox = QSpinBox()
        # 判断是否有专门传入的 spin_min
        actual_spin_min = spin_min if spin_min is not None else slider_min
        actual_spin_max = spin_max if spin_max is not None else slider_max

        self.spinbox.setRange(actual_spin_min, actual_spin_max)  # 输入框的负数下限
        self.spinbox.setValue(default_val)
        self.spinbox.setFixedWidth(60)
        self.spinbox.setButtonSymbols(QAbstractSpinBox.NoButtons)

        layout.addWidget(self.label)
        layout.addWidget(self.slider)
        layout.addWidget(self.spinbox)

        self.slider.valueChanged.connect(self.on_slider_changed)
        self.spinbox.valueChanged.connect(self.on_spin_changed)

    def on_slider_changed(self, val):
        self.spinbox.blockSignals(True)
        self.spinbox.setValue(val)
        self.spinbox.blockSignals(False)
        self.valueChangedSignal.emit(val)

    def on_spin_changed(self, val):
        self.slider.blockSignals(True)
        if val > self.slider.maximum():
            self.slider.setValue(self.slider.maximum())
        elif val < self.slider.minimum():
            self.slider.setValue(self.slider.minimum())
        else:
            self.slider.setValue(val)
        self.slider.blockSignals(False)
        self.valueChangedSignal.emit(val)

    def value(self):
        return self.spinbox.value()

    def valueChanged(self):
        return self.valueChangedSignal


# ==========================================
# 1. 全屏准星覆盖层类
# ==========================================
# CHP1 uses comma-separated signed decimal integers in this fixed order.
# Append new fields only. A missing trailing field uses the receiver's default.
PRESET_CODE_FIELDS = (
    "gap", "length", "thickness", "red", "green", "blue", "opacity",
    "outline_red", "outline_green", "outline_blue", "outline_opacity",
    "outline_width", "outline_enabled", "offset_x", "offset_y", "preview_background",
)


def encode_preset_code(parameters):
    return "CHP1:" + ",".join(str(int(parameters[field])) for field in PRESET_CODE_FIELDS)


def decode_preset_code(code, defaults):
    prefix, _, payload = code.strip().partition(":")
    tokens = payload.split(",")
    if prefix != "CHP1" or len(tokens) < 16:
        raise ValueError("无法识别的准星预设代码")
    values = [int(token) for token in tokens]
    parameters = defaults.copy()
    for field, value in zip(PRESET_CODE_FIELDS, values):
        if type(defaults[field]) is bool:
            if value not in (0, 1):
                raise ValueError("无效的预设开关值")
            value = bool(value)
        parameters[field] = value
    return parameters


def draw_crosshair(painter, cx, cy, gap, length, thickness, color,
                   outline_width=0, outline_color=None):
    if length == 0:
        return

    # Align the rectangles to physical pixels even at fractional display scales.
    scale = painter.device().devicePixelRatioF()
    cx, cy = round(cx * scale), round(cy * scale)
    half = thickness // 2
    # Odd widths are centered on the upper-left pixel of the central 2x2.
    odd = thickness % 2
    left, top = cx - odd, cy - odd
    near, far = sorted((gap, gap + length))
    span = far - near

    body = QRegion()
    outline = QRegion()
    for x, y, width, height in (
        (left - far, top - half, span, thickness),
        (cx + near, top - half, span, thickness),
        (left - half, top - far, thickness, span),
        (left - half, cy + near, thickness, span),
    ):
        rect = QRect(x, y, width, height)
        body |= QRegion(rect)
        if outline_width and outline_color.alpha():
            outline |= QRegion(rect.adjusted(
                -outline_width, -outline_width, outline_width, outline_width
            ))

    for region, fill in ((outline - body, outline_color), (body, color)):
        for rect in region.rects():
            painter.fillRect(QRectF(
                rect.x() / scale, rect.y() / scale,
                rect.width() / scale, rect.height() / scale
            ), fill)


class CrosshairOverlay(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.FramelessWindowHint |
            Qt.WindowStaysOnTopHint |
            Qt.Tool |
            Qt.WindowTransparentForInput
        )
        self.setAttribute(Qt.WA_TranslucentBackground)

        screen_rect = QApplication.primaryScreen().geometry()
        self.screen_w = screen_rect.width()
        self.screen_h = screen_rect.height()
        self.setGeometry(0, 0, self.screen_w, self.screen_h)

        self.gap = 5
        self.length = 15
        self.thickness = 2
        self.color = QColor(255, 0, 0)
        self.outline_width = 0
        self.outline_color = None
        self.offset_x = 0
        self.offset_y = 0

    def set_params(self, gap, length, thickness, color, outline_width=0, outline_color=None):
        self.gap = gap
        self.length = length
        self.thickness = thickness
        self.color = color
        self.outline_width = outline_width
        self.outline_color = outline_color
        self.update()

    def set_offset(self, x, y):
        self.offset_x = x
        self.offset_y = y
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, False)

        cx = (self.screen_w // 2) + self.offset_x
        cy = (self.screen_h // 2) + self.offset_y
        draw_crosshair(painter, cx, cy, self.gap, self.length, self.thickness,
                       self.color, self.outline_width, self.outline_color)


# ==========================================
# 2. 准星预览小部件
# ==========================================
class PreviewWidget(QWidget):
    background_changed = pyqtSignal()
    BACKGROUND_COLORS = (
        "#1e1e1e", "#ce9398", "#d9aa87", "#a9bda9",
        "#91b9b8", "#9eb5c9", "#b9aaca",
    )

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(150, 150)
        self.background_index = 0
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        for arrow, step, label in (("‹", -1, "上一个背景颜色"), ("›", 1, "下一个背景颜色")):
            button = QPushButton(arrow)
            button.setFixedSize(34, 34)
            button.setStyleSheet("font-size: 20px; padding: 0;")
            button.setAccessibleName(label)
            button.setToolTip(label)
            button.clicked.connect(lambda checked=False, delta=step: self.cycle_background(delta))
            if step == 1:
                layout.addStretch()
            layout.addWidget(button, alignment=Qt.AlignVCenter)

        self.gap, self.length, self.thickness = 5, 15, 2
        self.color = QColor(255, 0, 0)
        self.outline_width = 0
        self.outline_color = None

    def cycle_background(self, step):
        self.background_index = (self.background_index + step) % len(self.BACKGROUND_COLORS)
        self.update()
        self.background_changed.emit()

    def update_preview(self, gap, length, thickness, color, outline_width=0, outline_color=None):
        self.gap = gap
        self.length = length
        self.thickness = thickness
        self.color = color
        self.outline_width = outline_width
        self.outline_color = outline_color
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        cx, cy = self.width() // 2, self.height() // 2
        side = self.width() / 2
        background = QRectF(cx - side / 2, cy - side / 2, side, side)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(self.BACKGROUND_COLORS[self.background_index]))
        painter.drawRoundedRect(background, 5, 5)
        painter.setRenderHint(QPainter.Antialiasing, False)
        draw_crosshair(painter, cx, cy, self.gap, self.length, self.thickness,
                       self.color, self.outline_width, self.outline_color)


# ==========================================
# 3. 控制面板类（全面换装 LabeledSlider）
# ==========================================
class GlobalHotkey(QAbstractNativeEventFilter):
    HOTKEY_ID = 1
    WM_HOTKEY = 0x0312
    MOD_NOREPEAT = 0x4000
    VK_F4 = 0x73

    def __init__(self, app, window, callback):
        super().__init__()
        self.app = app
        self.callback = callback
        self.window_handle = wintypes.HWND(int(window.winId())) if sys.platform == "win32" else None
        self.registered = self.window_handle is not None and bool(
            ctypes.windll.user32.RegisterHotKey(
                self.window_handle, self.HOTKEY_ID, self.MOD_NOREPEAT, self.VK_F4
            )
        )
        if self.registered:
            app.installNativeEventFilter(self)
            app.aboutToQuit.connect(self.unregister)

    def nativeEventFilter(self, event_type, message):
        if event_type in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            msg = wintypes.MSG.from_address(int(message))
            if (msg.hWnd == self.window_handle.value
                    and msg.message == self.WM_HOTKEY and msg.wParam == self.HOTKEY_ID):
                self.callback()
                return True, 0
        return False, 0

    def unregister(self):
        self.app.removeNativeEventFilter(self)
        ctypes.windll.user32.UnregisterHotKey(self.window_handle, self.HOTKEY_ID)
        self.registered = False


class PresetComboBox(QComboBox):
    def __init__(self):
        super().__init__()
        self.setItemDelegate(QStyledItemDelegate(self))

    def showPopup(self):
        if not self.count():
            return

        view = self.view()
        view.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        for index in range(self.count()):
            self.setItemData(index, QSize(self.width(), self.height()), Qt.SizeHintRole)

        super().showPopup()
        popup = view.window()
        popup.resize(self.width(), popup.height())
        shape = QPainterPath()
        shape.addRoundedRect(QRectF(popup.rect()), 5, 5)
        popup.setMask(QRegion(shape.toFillPolygon().toPolygon()))


class PanelTitleBar(QFrame):
    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        self.setObjectName("panel_title_bar")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(15, 4, 6, 4)
        layout.setSpacing(4)
        title = QLabel(panel.windowTitle())
        title.setAttribute(Qt.WA_TransparentForMouseEvents)
        layout.addWidget(title, stretch=1)
        for symbol, name, action in (
            ("−", "最小化", panel.showMinimized),
            ("□", "最大化或还原", self.toggle_maximized),
            ("×", "关闭", panel.close),
        ):
            button = QPushButton(symbol)
            button.setFixedSize(32, 28)
            button.setAccessibleName(name)
            button.setToolTip(name)
            button.clicked.connect(action)
            layout.addWidget(button)

    def toggle_maximized(self):
        if self.panel.isMaximized():
            self.panel.showNormal()
        else:
            self.panel.showMaximized()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.panel.windowHandle().startSystemMove():
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.toggle_maximized()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)


class ControlPanel(QWidget):
    def __init__(self, overlay, preset_path=None):
        super().__init__()
        self.overlay = overlay
        self.offset_x = 0
        self.offset_y = 0
        self.is_overlay_visible = True

        self.setWindowTitle("准星控制面板")
        self.setWindowFlag(Qt.FramelessWindowHint)
        self.resize(1170, 510)

        self.setStyleSheet("""
            /* 1. 全局默认设置 */
            QWidget {
                background-color: #1e1e1e;
                color: #e0e0e0;
                font-family: 'Microsoft YaHei';
                font-size: 12px;
            }

            /* 2. 修复文字方块：强制所有标签透明 */
            QLabel {
                background-color: transparent;
            }

            /* 3. 分组框样式 */
            QGroupBox {
                border: 1px solid #333333;
                border-radius: 8px;
                background-color: #252526;
            }
            QLabel[sectionTitle="true"] {
                color: #4daaf8;
                font-weight: bold;
                background-color: transparent;
            }

            /* 4. 按钮样式 */
            QPushButton {
                background-color: #3c3c3c;
                border: none;
                border-radius: 5px;
                padding: 8px;
                color: #ffffff;
            }
            QPushButton:hover { background-color: #4c4c4c; }
            QPushButton:pressed { background-color: #005a9e; }
            QPushButton#btn_reset { color: #ff6b6b; font-weight: bold; }

            QFrame#panel_title_bar {
                background-color: #252526;
                border-bottom: 1px solid #333333;
            }
            QFrame#panel_title_bar QLabel { font-weight: bold; }
            QFrame#panel_title_bar QPushButton { padding: 0; font-size: 16px; }

            QComboBox#preset_list {
                combobox-popup: 0;
                background-color: #3c3c3c;
                color: #ffffff;
                border: 1px solid #4c4c4c;
                border-radius: 5px;
                padding: 7px 26px 7px 8px;
            }
            QComboBox#preset_list:hover { background-color: #4c4c4c; }
            QComboBox#preset_list:focus, QComboBox#preset_list:on {
                border-color: #4daaf8;
            }
            QComboBox#preset_list::drop-down {
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 24px;
                border: none;
            }
            QComboBox#preset_list QAbstractItemView {
                background-color: #252526;
                color: #e0e0e0;
                border: none;
                border-radius: 5px;
                selection-background-color: #005a9e;
                selection-color: #ffffff;
                outline: none;
            }
            QComboBox#preset_list QAbstractItemView::item { padding-left: 8px; }

            /* 5. 滑块样式 */
            QSlider {
                background-color: transparent; /* 【新增】让滑块控件本身的矩形底框透明 */
            }
            QSlider::groove:horizontal {
                height: 6px;
                background: #3c3c3c;
                border-radius: 3px;
            }
            QSlider::sub-page:horizontal {
                background: #4daaf8;
                border-radius: 3px;
            }
            QSlider::handle:horizontal {
                background: #ffffff;
                width: 14px;
                height: 14px;
                margin: -4px 0;
                border-radius: 7px;
            }
            QSlider::handle:horizontal:hover { background: #4daaf8; }

            /* 6. 修复输入框直角：清理外围和内部 QLineEdit */
            QSpinBox {
                background-color: #1e1e1e;
                border: 1px solid #3c3c3c;
                border-radius: 4px;
                color: #4daaf8;
                font-weight: bold;
                padding: 2px;
                outline: none; /* 去掉点击时的虚线框 */
            }
            /* 核心：把 QSpinBox 内部的文本输入框完全透明化 */
            QSpinBox QLineEdit {
                background-color: transparent;
                border: none;
                color: #4daaf8;
            }
            QSpinBox:focus { 
                border: 1px solid #4daaf8; 
            }
        """)

        window_layout = QVBoxLayout(self)
        window_layout.setContentsMargins(0, 0, 0, 0)
        window_layout.setSpacing(0)
        window_layout.addWidget(PanelTitleBar(self))
        main_layout = QHBoxLayout()
        main_layout.setSpacing(15)
        main_layout.setContentsMargins(15, 15, 15, 0)
        window_layout.addLayout(main_layout, stretch=1)
        window_layout.addWidget(QSizeGrip(self), alignment=Qt.AlignRight)

        # ================= 左侧：仅保留预览 =================
        left_layout = QVBoxLayout()

        left_layout.addStretch()

        left_layout.addWidget(QLabel("<b>准星预览</b>", alignment=Qt.AlignCenter))
        self.preview = PreviewWidget()
        self.preview.setFixedSize(200, 200)
        left_layout.addWidget(self.preview, alignment=Qt.AlignCenter)

        left_layout.addStretch()

        main_layout.addLayout(left_layout, stretch=1)

        # ================= 中间：形状参数 + 显隐按钮 =================
        middle_layout = QVBoxLayout()

        group_shape = QGroupBox()
        shape_layout = QVBoxLayout()
        shape_layout.setSpacing(15)
        self.add_section_title(shape_layout, "形状参数")

        self.slider_gap = LabeledSlider("中心间隙:", -20, 20, 2, spin_min=-9999, spin_max=9999)
        self.slider_length = LabeledSlider("线条长度:", -20, 20, 6, spin_min=-9999, spin_max=9999)
        self.slider_thickness = LabeledSlider("线条粗细:", 1, 15, 2, spin_min=1, spin_max=9999)

        shape_layout.addWidget(self.slider_gap)
        shape_layout.addWidget(self.slider_length)
        shape_layout.addWidget(self.slider_thickness)
        self.slider_body_opacity = LabeledSlider("不透明度", 0, 100, 100)
        self.slider_body_opacity.spinbox.setSuffix("%")

        group_shape.setLayout(shape_layout)
        middle_layout.addWidget(group_shape)

        outline_group = QGroupBox()
        outline_section = QVBoxLayout(outline_group)
        self.outline_enabled = QCheckBox()
        self.outline_enabled.setAccessibleName("准星轮廓")
        self.outline_enabled.setStyleSheet("""
            QCheckBox { background: transparent; }
            QCheckBox::indicator { width: 24px; height: 24px; }
        """)
        self.add_section_title(outline_section, "准星轮廓", self.outline_enabled)
        outline_controls = QWidget()
        outline_controls.setStyleSheet("background: transparent;")
        outline_controls.setEnabled(False)
        self.outline_enabled.toggled.connect(outline_controls.setEnabled)
        outline_section.addWidget(outline_controls)
        outline_layout = QVBoxLayout(outline_controls)
        outline_layout.setContentsMargins(0, 0, 0, 0)
        outline_layout.setSpacing(10)
        self.outline_rgb = [
            LabeledSlider(label, 0, 255, 0)
            for label in ("R (红):", "G (绿):", "B (蓝):")
        ]
        self.slider_outline_opacity = LabeledSlider("不透明度", 0, 100, 100)
        self.slider_outline_opacity.spinbox.setSuffix("%")
        self.slider_outline_width = LabeledSlider("轮廓粗细", 1, 10, 1)
        for slider in (*self.outline_rgb, self.slider_outline_opacity, self.slider_outline_width):
            outline_layout.addWidget(slider)

        outline_preview = QHBoxLayout()
        outline_preview.addWidget(QLabel("当前颜色:"))
        self.outline_color_swatch = QFrame()
        self.outline_color_swatch.setFixedSize(80, 24)
        self.outline_color_swatch.setAccessibleName("当前轮廓颜色")
        outline_preview.addWidget(self.outline_color_swatch)
        outline_preview.addStretch()
        outline_layout.addLayout(outline_preview)
        middle_layout.addWidget(outline_group)

        middle_layout.addSpacing(15)
        self.global_hotkey = GlobalHotkey(QApplication.instance(), self, self.toggle_crosshair)
        self.hotkey_hint = " (快捷键 F4)" if self.global_hotkey.registered else " (F4 不可用)"
        self.btn_toggle = QPushButton("隐藏准星" + self.hotkey_hint)
        self.btn_toggle.setFixedHeight(50)
        self.btn_toggle.setStyleSheet("font-size: 14px; font-weight: bold; background-color: #005a9e;")
        self.btn_toggle.clicked.connect(self.toggle_crosshair)
        middle_layout.addWidget(self.btn_toggle)

        # 【修改3】：删除了 middle_layout.addStretch()
        main_layout.addLayout(middle_layout, stretch=1)

        # ================= 右侧：颜色与位置 =================
        right_layout = QVBoxLayout()

        # 颜色区
        group_color = QGroupBox()
        color_layout = QVBoxLayout()
        color_layout.setSpacing(10)
        self.add_section_title(color_layout, "颜色调整 (RGB)")

        self.slider_r = LabeledSlider("R (红):", 0, 255, 0)
        self.slider_g = LabeledSlider("G (绿):", 0, 255, 255)
        self.slider_b = LabeledSlider("B (蓝):", 0, 255, 0)

        color_layout.addWidget(self.slider_r)
        color_layout.addWidget(self.slider_g)
        color_layout.addWidget(self.slider_b)
        color_layout.addWidget(self.slider_body_opacity)

        h_color = QHBoxLayout()
        h_color.addWidget(QLabel("当前颜色:"))
        self.color_block = QFrame()
        self.color_block.setFixedSize(80, 24)
        self.color_block.setStyleSheet("background-color: rgb(255,0,0); border-radius: 4px;")
        h_color.addWidget(self.color_block)
        h_color.addStretch()
        color_layout.addLayout(h_color)
        group_color.setLayout(color_layout)
        right_layout.addWidget(group_color)

        # 位置微调区
        group_offset = QGroupBox()
        offset_layout = QVBoxLayout()
        self.add_section_title(offset_layout, "位置微调")

        grid_offset = QGridLayout()
        btn_up = QPushButton("↑")
        btn_down = QPushButton("↓")
        btn_left = QPushButton("←")
        btn_right = QPushButton("→")
        btn_reset = QPushButton("复位")
        btn_reset.setObjectName("btn_reset")

        btn_up.clicked.connect(lambda: self.move_offset(0, -1))
        btn_down.clicked.connect(lambda: self.move_offset(0, 1))
        btn_left.clicked.connect(lambda: self.move_offset(-1, 0))
        btn_right.clicked.connect(lambda: self.move_offset(1, 0))
        btn_reset.clicked.connect(self.reset_offset)

        grid_offset.addWidget(btn_up, 0, 1)
        grid_offset.addWidget(btn_left, 1, 0)
        grid_offset.addWidget(btn_reset, 1, 1)
        grid_offset.addWidget(btn_right, 1, 2)
        grid_offset.addWidget(btn_down, 2, 1)
        for column in range(3):
            grid_offset.setColumnStretch(column, 1)

        self.lbl_offset = QLabel("当前偏移: X=0, Y=0")
        self.lbl_offset.setAlignment(Qt.AlignCenter)

        offset_layout.addLayout(grid_offset)
        offset_layout.addWidget(self.lbl_offset)
        group_offset.setLayout(offset_layout)
        right_layout.addWidget(group_offset)

        # 【修改4】：删除了 right_layout.addStretch()
        main_layout.addLayout(right_layout, stretch=1)

        # ================= 绑定事件 =================
        self.preset_sliders = dict(zip(
            ("gap", "length", "thickness", "red", "green", "blue", "opacity",
             "outline_red", "outline_green", "outline_blue", "outline_opacity", "outline_width"),
            (self.slider_gap, self.slider_length, self.slider_thickness,
             self.slider_r, self.slider_g, self.slider_b, self.slider_body_opacity,
             *self.outline_rgb, self.slider_outline_opacity, self.slider_outline_width),
        ))
        base = Path(sys.executable if getattr(sys, "frozen", False) else __file__).resolve().parent
        self.preset_path = preset_path or base / "Crosshair_Preset" / "presets.json"
        self.default_preset = self.preset_parameters()
        self.applying_preset = False
        self.build_preset_panel(main_layout)
        for slider in self.preset_sliders.values():
            slider.valueChanged().connect(self.parameters_changed)
        self.outline_enabled.toggled.connect(self.parameters_changed)
        self.preview.background_changed.connect(self.save_current_preset)

        self.overlay.hide()
        self.overlay.show()

    def add_section_title(self, layout, title, control=None):
        header = QHBoxLayout()
        header.setContentsMargins(6, 0, 0, 0)
        header.setSpacing(8)
        label = QLabel(title)
        label.setProperty("sectionTitle", True)
        header.addWidget(label)
        if control is not None:
            header.addWidget(control)
        header.addStretch()
        layout.addLayout(header)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_window_shape()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == event.WindowStateChange:
            self.update_window_shape()

    def update_window_shape(self):
        if self.isMaximized():
            self.clearMask()
        else:
            shape = QPainterPath()
            shape.addRoundedRect(QRectF(self.rect()), 8, 8)
            self.setMask(QRegion(shape.toFillPolygon().toPolygon()))

    def build_preset_panel(self, main_layout):
        group = QGroupBox()
        layout = QVBoxLayout(group)
        self.add_section_title(layout, "准星预设")
        row = QHBoxLayout()
        self.preset_list = PresetComboBox()
        self.preset_list.setObjectName("preset_list")
        rename = QPushButton("重命名")
        delete = QPushButton("删除")
        row.addWidget(self.preset_list, stretch=1)
        row.addWidget(rename)
        row.addWidget(delete)
        layout.addLayout(row)
        new = QPushButton("新建预设")
        layout.addWidget(new)
        import_button = QPushButton("导入预设")
        import_button.clicked.connect(self.import_preset_code)
        layout.addWidget(import_button)
        copy_button = QPushButton("复制预设代码")
        copy_button.clicked.connect(self.copy_preset_code)
        layout.addWidget(copy_button)
        self.preset_status = QLabel()
        self.preset_status.setWordWrap(True)
        layout.addWidget(self.preset_status)
        layout.addStretch()
        main_layout.addWidget(group, stretch=1)

        self.presets = {"默认预设": self.default_preset.copy()}
        self.active_preset = "默认预设"
        self.preset_storage_ready = True
        try:
            data = json.loads(self.preset_path.read_text(encoding="utf-8"))
            presets = data["presets"]
            if not isinstance(presets, dict) or not presets or any(
                not isinstance(params, dict) for params in presets.values()
            ):
                raise ValueError("预设列表格式无效")
            self.presets = presets
            active = data.get("active")
            self.active_preset = active if isinstance(active, str) and active in presets else next(iter(presets))
        except FileNotFoundError:
            self.write_presets(self.presets, self.active_preset)
        except (OSError, ValueError, KeyError, TypeError):
            self.preset_storage_ready = False
            self.preset_status.setText("无法读取预设文件，请检查文件格式或访问权限。")
            group.setEnabled(False)

        self.refresh_preset_list()
        self.apply_preset()
        self.preset_list.currentTextChanged.connect(self.select_preset)
        new.clicked.connect(self.new_preset)
        rename.clicked.connect(self.rename_preset)
        delete.clicked.connect(self.delete_preset)

    def copy_preset_code(self):
        QApplication.clipboard().setText(encode_preset_code(self.preset_parameters()))
        self.preset_status.setText("预设代码已复制到剪贴板。")

    def import_preset_code(self):
        dialog = QDialog(self, Qt.Dialog | Qt.FramelessWindowHint)
        dialog.setWindowTitle("导入预设")
        dialog.setMinimumWidth(390)
        dialog.setObjectName("preset_import_dialog")
        dialog.setStyleSheet("""
            QDialog#preset_import_dialog {
                background-color: #252526;
                border: 1px solid #4c4c4c;
                border-radius: 5px;
            }
            QLineEdit {
                background-color: #3c3c3c;
                color: #ffffff;
                border: 1px solid #4c4c4c;
                border-radius: 5px;
                padding: 7px 8px;
                selection-background-color: #005a9e;
            }
            QLineEdit:focus { border-color: #4daaf8; }
        """)
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(15, 15, 15, 15)
        layout.addWidget(QLabel("导入预设"))
        entry = QLineEdit()
        entry.setPlaceholderText("粘贴准星预设代码")
        entry.setAccessibleName("准星预设代码")
        layout.addWidget(entry)
        buttons = QDialogButtonBox()
        confirm = buttons.addButton("确定", QDialogButtonBox.AcceptRole)
        buttons.addButton("取消", QDialogButtonBox.RejectRole)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        confirm.setDefault(True)
        entry.setFocus()
        dialog.adjustSize()
        shape = QPainterPath()
        shape.addRoundedRect(QRectF(dialog.rect()), 5, 5)
        dialog.setMask(QRegion(shape.toFillPolygon().toPolygon()))
        accepted = dialog.exec_() == QDialog.Accepted
        code = entry.text()
        dialog.deleteLater()
        if not accepted:
            return

        try:
            parameters = decode_preset_code(code, self.default_preset)
            for key, slider in self.preset_sliders.items():
                if not slider.spinbox.minimum() <= parameters[key] <= slider.spinbox.maximum():
                    raise ValueError("预设参数超出范围")
            if not 0 <= parameters["preview_background"] < len(self.preview.BACKGROUND_COLORS):
                raise ValueError("预览背景超出范围")
        except ValueError:
            QMessageBox.warning(self, "导入预设", "预设代码无效或参数超出范围。")
            return

        presets = {**self.presets, self.active_preset: parameters}
        if self.change_presets(presets, self.active_preset):
            self.preset_status.setText("预设代码已应用到当前预设。")

    def preset_parameters(self):
        return {
            **{key: slider.value() for key, slider in self.preset_sliders.items()},
            "outline_enabled": self.outline_enabled.isChecked(),
            "offset_x": self.offset_x,
            "offset_y": self.offset_y,
            "preview_background": self.preview.background_index,
        }

    def write_presets(self, presets, active):
        if not self.preset_storage_ready:
            return False
        temporary_path = None
        try:
            self.preset_path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.preset_path.parent,
                                    suffix=".tmp", delete=False) as file:
                temporary_path = Path(file.name)
                json.dump({"active": active, "presets": presets}, file, ensure_ascii=False, indent=2)
            temporary_path.replace(self.preset_path)
        except OSError:
            if temporary_path is not None:
                try:
                    temporary_path.unlink(missing_ok=True)
                except OSError:
                    pass
            self.preset_status.setText("保存预设失败，请检查程序目录的写入权限。")
            return False
        self.preset_status.clear()
        return True

    def refresh_preset_list(self):
        self.preset_list.blockSignals(True)
        self.preset_list.clear()
        self.preset_list.addItems(list(self.presets))
        self.preset_list.setCurrentText(self.active_preset)
        self.preset_list.blockSignals(False)

    def apply_preset(self):
        preset = self.presets[self.active_preset]
        values = {
            key: preset[key] if type(preset.get(key)) is type(default) else default
            for key, default in self.default_preset.items()
        }
        self.applying_preset = True
        try:
            for key, slider in self.preset_sliders.items():
                slider.spinbox.setValue(values[key])
            self.outline_enabled.setChecked(values["outline_enabled"])
            self.offset_x, self.offset_y = values["offset_x"], values["offset_y"]
            self.update_offset()
            self.preview.background_index = values["preview_background"] % len(self.preview.BACKGROUND_COLORS)
            self.update_all()
        finally:
            self.applying_preset = False

    def save_current_preset(self):
        if not self.applying_preset:
            self.presets[self.active_preset] = self.preset_parameters()
            self.write_presets(self.presets, self.active_preset)

    def parameters_changed(self):
        if not self.applying_preset:
            self.update_all()
            self.save_current_preset()

    def select_preset(self, name):
        if name != self.active_preset:
            self.change_presets(self.presets, name)

    def change_presets(self, presets, active):
        saved = self.write_presets(presets, active)
        if saved:
            self.presets, self.active_preset = presets, active
            self.apply_preset()
        self.refresh_preset_list()
        return saved

    def ask_preset_name(self, title, current=""):
        name, accepted = QInputDialog.getText(self, title, "预设名称", text=current)
        name = name.strip()
        if not accepted or name == current:
            return None
        if not name or name in self.presets:
            self.preset_status.setText("请输入一个非空且未被使用的预设名称。")
            return None
        return name

    def new_preset(self):
        name = self.ask_preset_name("新建预设")
        if name:
            self.change_presets({**self.presets, name: self.default_preset.copy()}, name)

    def rename_preset(self):
        name = self.ask_preset_name("重命名预设", self.active_preset)
        if name:
            presets = {name if key == self.active_preset else key: params
                       for key, params in self.presets.items()}
            self.change_presets(presets, name)

    def delete_preset(self):
        if len(self.presets) == 1:
            QMessageBox.information(self, "准星预设", "你必须拥有至少一个准星预设")
            return
        presets = self.presets.copy()
        del presets[self.active_preset]
        self.change_presets(presets, next(iter(presets)))

    def update_all(self):
        gap = self.slider_gap.value()
        length = self.slider_length.value()
        thickness = self.slider_thickness.value()

        r = self.slider_r.value()
        g = self.slider_g.value()
        b = self.slider_b.value()
        color = QColor(r, g, b)
        color.setAlphaF(self.slider_body_opacity.value() / 100)
        outline_color = QColor(*(slider.value() for slider in self.outline_rgb))
        outline_color.setAlphaF(self.slider_outline_opacity.value() / 100)
        self.outline_color_swatch.setStyleSheet(
            f"background-color: rgba{outline_color.getRgb()};"
            "border: 1px solid #888; border-radius: 4px;"
        )
        outline_width = self.slider_outline_width.value() if self.outline_enabled.isChecked() else 0

        self.color_block.setStyleSheet(f"background-color: rgb({r},{g},{b}); border-radius: 4px;")
        self.preview.update_preview(gap, length, thickness, color, outline_width, outline_color)
        self.overlay.set_params(gap, length, thickness, color, outline_width, outline_color)

    def move_offset(self, dx, dy):
        self.offset_x += dx
        self.offset_y += dy
        self.update_offset()
        self.save_current_preset()

    def reset_offset(self):
        self.offset_x = 0
        self.offset_y = 0
        self.update_offset()
        self.save_current_preset()

    def update_offset(self):
        self.overlay.set_offset(self.offset_x, self.offset_y)
        self.lbl_offset.setText(f"当前偏移: X={self.offset_x}, Y={self.offset_y}")

    def toggle_crosshair(self):
        if self.is_overlay_visible:
            self.overlay.hide()
            self.is_overlay_visible = False
            self.btn_toggle.setText("显示准星" + self.hotkey_hint)
            self.btn_toggle.setStyleSheet(
                "font-size: 14px; font-weight: bold; background-color: #3c3c3c; color: #a0a0a0;")
        else:
            self.overlay.show()
            self.is_overlay_visible = True
            self.btn_toggle.setText("隐藏准星" + self.hotkey_hint)
            self.btn_toggle.setStyleSheet(
                "font-size: 14px; font-weight: bold; background-color: #005a9e; color: #ffffff;")

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Up:
            self.move_offset(0, -1)
        elif event.key() == Qt.Key_Down:
            self.move_offset(0, 1)
        elif event.key() == Qt.Key_Left:
            self.move_offset(-1, 0)
        elif event.key() == Qt.Key_Right:
            self.move_offset(1, 0)
        elif event.key() == Qt.Key_R:
            self.reset_offset()


# ==========================================
# 4. 主程序入口
# ==========================================
if __name__ == "__main__":
    app = QApplication(sys.argv)
    overlay_window = CrosshairOverlay()
    overlay_window.show()
    panel_window = ControlPanel(overlay_window)
    panel_window.show()
    sys.exit(app.exec_())
