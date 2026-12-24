import sys
from PyQt5.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
                             QLabel, QSlider, QPushButton, QFrame, QGroupBox,
                             QSpinBox, QAbstractSpinBox)
from PyQt5.QtGui import QPainter, QColor, QFont, QRegion
from PyQt5.QtCore import Qt, QPoint, QRect, QRectF, pyqtSignal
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
class ControlPanel(QWidget):
    def __init__(self, overlay):
        super().__init__()
        self.overlay = overlay
        self.offset_x = 0
        self.offset_y = 0
        self.is_overlay_visible = True

        self.setWindowTitle("准星控制面板")
        self.resize(850, 510)
        self.setWindowFlags(self.windowFlags() | Qt.WindowStaysOnTopHint)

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
                margin-top: 15px;
                padding-top: 15px;
                background-color: #252526;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                subcontrol-position: top left;
                padding: 0 5px;
                left: 10px;
                color: #4daaf8;
                font-weight: bold;
                background-color: transparent; /* 标题背景透明 */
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

        main_layout = QHBoxLayout(self)
        main_layout.setSpacing(15)
        main_layout.setContentsMargins(15, 15, 15, 15)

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

        group_shape = QGroupBox("形状参数")
        shape_layout = QVBoxLayout()
        shape_layout.setSpacing(15)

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

        self.outline_group = QGroupBox("准星轮廓")
        self.outline_group.setCheckable(True)
        self.outline_group.setChecked(False)
        outline_layout = QVBoxLayout(self.outline_group)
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
        middle_layout.addWidget(self.outline_group)

        middle_layout.addSpacing(15)
        self.btn_toggle = QPushButton("隐藏准星 (快捷键 F8)")
        self.btn_toggle.setFixedHeight(50)
        self.btn_toggle.setStyleSheet("font-size: 14px; font-weight: bold; background-color: #005a9e;")
        self.btn_toggle.clicked.connect(self.toggle_crosshair)
        middle_layout.addWidget(self.btn_toggle)

        # 【修改3】：删除了 middle_layout.addStretch()
        main_layout.addLayout(middle_layout, stretch=1)

        # ================= 右侧：颜色与位置 =================
        right_layout = QVBoxLayout()

        # 颜色区
        group_color = QGroupBox("颜色调整 (RGB)")
        color_layout = QVBoxLayout()
        color_layout.setSpacing(10)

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
        group_offset = QGroupBox("位置微调")
        offset_layout = QVBoxLayout()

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
        sliders = [self.slider_gap, self.slider_length, self.slider_thickness,
                   self.slider_r, self.slider_g, self.slider_b, self.slider_body_opacity,
                   *self.outline_rgb, self.slider_outline_opacity, self.slider_outline_width]
        for s in sliders:
            s.valueChanged().connect(self.update_all)
        self.outline_group.toggled.connect(self.update_all)

        self.update_all()
        self.overlay.hide()
        self.overlay.show()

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
        outline_width = self.slider_outline_width.value() if self.outline_group.isChecked() else 0

        self.color_block.setStyleSheet(f"background-color: rgb({r},{g},{b}); border-radius: 4px;")
        self.preview.update_preview(gap, length, thickness, color, outline_width, outline_color)
        self.overlay.set_params(gap, length, thickness, color, outline_width, outline_color)

    def move_offset(self, dx, dy):
        self.offset_x += dx
        self.offset_y += dy
        self.overlay.set_offset(self.offset_x, self.offset_y)
        self.lbl_offset.setText(f"当前偏移: X={self.offset_x}, Y={self.offset_y}")

    def reset_offset(self):
        self.offset_x = 0
        self.offset_y = 0
        self.overlay.set_offset(0, 0)
        self.lbl_offset.setText("当前偏移: X=0, Y=0")

    def toggle_crosshair(self):
        if self.is_overlay_visible:
            self.overlay.hide()
            self.is_overlay_visible = False
            self.btn_toggle.setText("显示准星 (快捷键 F8)")
            self.btn_toggle.setStyleSheet(
                "font-size: 14px; font-weight: bold; background-color: #3c3c3c; color: #a0a0a0;")
        else:
            self.overlay.show()
            self.is_overlay_visible = True
            self.btn_toggle.setText("隐藏准星 (快捷键 F8)")
            self.btn_toggle.setStyleSheet(
                "font-size: 14px; font-weight: bold; background-color: #005a9e; color: #ffffff;")

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_F8:
            self.toggle_crosshair()
        elif event.key() == Qt.Key_Up:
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
