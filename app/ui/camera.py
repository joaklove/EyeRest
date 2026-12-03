"""Dedicated camera monitoring page."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app.core.event_bus import EventBus, EventType
from app.i18n import get_translator, tr
from app.services.break_service import BreakService
from app.ui.camera_preview import CameraPreviewPanel
from app.ui.theme import tokens
from app.ui.theme.components import NoScrollSpinBox
from app.utils.logger import get_logger
from app.vision.smart_reminders import HabitReminderAdvisor, SmartReminderPlan

_log = get_logger(__name__)


class CameraPage(QWidget):
    """Camera controls, live preview, and explainable smart reminders."""

    recalibrate_requested = Signal()
    plan_refresh_requested = Signal()

    def __init__(
        self,
        break_service: BreakService,
        parent: QWidget | None = None,
        event_bus: EventBus | None = None,
    ) -> None:
        super().__init__(parent)
        self._service = break_service
        self._event_bus = event_bus
        self._loading = True
        self._vision_status = "stopped"
        self._plan: SmartReminderPlan | None = None
        self._title_label: QLabel | None = None
        self._toggle_button: QPushButton | None = None
        self._options_group: QGroupBox | None = None
        self._smart_group: QGroupBox | None = None
        self._plan_group: QGroupBox | None = None
        self._smart_hint: QLabel | None = None
        self._device_label: QLabel | None = None
        self._device_combo: QComboBox | None = None
        self._device_hint: QLabel | None = None
        self._checks: dict[str, QCheckBox] = {}
        self._check_labels: dict[str, QLabel] = {}
        self._sedentary_spin: NoScrollSpinBox | None = None
        self._blink_spin: NoScrollSpinBox | None = None
        self._sedentary_label: QLabel | None = None
        self._blink_label: QLabel | None = None
        self._smart_check: QCheckBox | None = None
        self._sensitivity_combo: QComboBox | None = None
        self._sensitivity_label: QLabel | None = None
        self._recalibrate_button: QPushButton | None = None
        self._plan_title: QLabel | None = None
        self._plan_detail: QLabel | None = None
        self._plan_effective: QLabel | None = None
        self._preview_panel = CameraPreviewPanel(self)

        self._build_ui()
        self.refresh_from_settings()
        self._plan = HabitReminderAdvisor(lambda _days: []).build(
            self._service.get_all_settings()
        )
        self._update_plan_ui()
        self._loading = False

        if self._event_bus is not None:
            self._event_bus.subscribe(
                EventType.SETTINGS_CHANGED, self._on_settings_changed
            )
        get_translator().add_listener(self._on_language_changed)

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        self.setStyleSheet(_PAGE_STYLE)
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(12)

        header = QHBoxLayout()
        header.setSpacing(12)
        self._title_label = QLabel(tr("camera.title"), self)
        self._title_label.setStyleSheet(
            f"color: {tokens.TEXT_PRIMARY}; font-size: {tokens.H1}px;"
            f" font-weight: {tokens.WEIGHT_BOLD};"
        )
        header.addWidget(self._title_label)
        header.addStretch(1)
        self._toggle_button = QPushButton(self)
        self._toggle_button.setObjectName("CameraToggleButton")
        self._toggle_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._toggle_button.setMinimumHeight(40)
        self._toggle_button.clicked.connect(self._on_toggle_clicked)
        header.addWidget(self._toggle_button)
        root.addLayout(header)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        content = QWidget(scroll)
        columns = QHBoxLayout(content)
        columns.setContentsMargins(0, 0, 8, 0)
        columns.setSpacing(18)

        left = QWidget(content)
        left.setMinimumWidth(300)
        left.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(14)
        left_layout.addWidget(self._preview_panel, 1)
        left_layout.addWidget(self._build_plan_group())
        columns.addWidget(left, 6)

        right = QWidget(content)
        right.setMinimumWidth(300)
        right.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(12)
        right_layout.addWidget(self._build_options_group())
        right_layout.addWidget(self._build_smart_group())
        right_layout.addStretch(1)
        columns.addWidget(right, 5)

        scroll.setWidget(content)
        root.addWidget(scroll, 1)

    def _build_options_group(self) -> QGroupBox:
        group = QGroupBox(tr("camera.options_title"), self)
        group.setStyleSheet(_GROUP_STYLE)
        self._options_group = group
        form = QFormLayout(group)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(8)

        self._device_combo = QComboBox(group)
        self._device_combo.setObjectName("CameraDeviceCombo")
        for index in range(4):
            self._device_combo.addItem(tr("camera.device_item", index=index), index)
        self._device_combo.currentIndexChanged.connect(self._on_device_changed)
        self._device_label = QLabel(tr("settings.camera_index"), group)
        form.addRow(self._device_label, self._device_combo)
        self._device_hint = QLabel(tr("camera.device_hint"), group)
        self._device_hint.setWordWrap(True)
        self._device_hint.setStyleSheet(
            f"color: {tokens.TEXT_SECONDARY}; font-size: {tokens.CAPTION}px;"
        )
        form.addRow("", self._device_hint)

        for key in (
            "camera_sedentary_enabled",
            "camera_posture_enabled",
            "camera_blink_enabled",
            "camera_float_enabled",
        ):
            check = QCheckBox(group)
            check.setCursor(Qt.CursorShape.PointingHandCursor)
            check.toggled.connect(
                lambda state, field=key: self._on_check_toggled(field, bool(state))
            )
            self._checks[key] = check
            label = QLabel(tr(f"settings.{key}"), group)
            label.setWordWrap(True)
            self._check_labels[key] = label
            row = QWidget(group)
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(0, 0, 0, 0)
            row_layout.setSpacing(10)
            row_layout.addWidget(check)
            row_layout.addWidget(label, 1)
            form.addRow(row)
            if key == "camera_float_enabled":
                hint = QLabel(tr("camera.float_hint_setting"), group)
                hint.setWordWrap(True)
                hint.setStyleSheet(
                    f"color: {tokens.TEXT_SECONDARY}; font-size: {tokens.CAPTION}px;"
                )
                form.addRow("", hint)

        self._sedentary_spin = NoScrollSpinBox(group)
        self._sedentary_spin.setRange(5, 120)
        self._sedentary_spin.setSuffix(f" {tr('common.unit_minutes')}")
        self._sedentary_spin.valueChanged.connect(
            lambda value: self._persist("sedentary_interval", int(value) * 60)
        )
        self._sedentary_label = QLabel(tr("settings.sedentary_interval"), group)
        form.addRow(self._sedentary_label, self._sedentary_spin)

        self._blink_spin = NoScrollSpinBox(group)
        self._blink_spin.setRange(5, 60)
        self._blink_spin.setSuffix(f" {tr('common.unit_seconds')}")
        self._blink_spin.valueChanged.connect(
            lambda value: self._persist("camera_blink_interval", int(value))
        )
        self._blink_label = QLabel(tr("settings.camera_blink_interval"), group)
        form.addRow(self._blink_label, self._blink_spin)

        self._recalibrate_button = QPushButton(tr("camera.recalibrate"), group)
        self._recalibrate_button.setObjectName("CameraRecalibrateButton")
        self._recalibrate_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._recalibrate_button.setMinimumHeight(36)
        self._recalibrate_button.clicked.connect(self.recalibrate_requested.emit)
        # 独占一整行：英文文案较长，放在字段列会被 QFormLayout 截断。
        form.addRow(self._recalibrate_button)
        return group

    def _build_smart_group(self) -> QGroupBox:
        group = QGroupBox(tr("camera.smart_title"), self)
        group.setStyleSheet(_GROUP_STYLE)
        self._smart_group = group
        layout = QVBoxLayout(group)
        layout.setContentsMargins(14, 14, 14, 12)
        layout.setSpacing(8)

        self._smart_check = QCheckBox(tr("camera.smart_enabled"), group)
        self._smart_check.setCursor(Qt.CursorShape.PointingHandCursor)
        self._smart_check.toggled.connect(
            lambda state: self._persist("camera_smart_enabled", bool(state))
        )
        layout.addWidget(self._smart_check)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(6)
        self._sensitivity_combo = QComboBox(group)
        self._sensitivity_combo.setObjectName("CameraSensitivityCombo")
        for value, key in (
            ("gentle", "camera.sensitivity_gentle"),
            ("standard", "camera.sensitivity_standard"),
            ("sensitive", "camera.sensitivity_sensitive"),
        ):
            self._sensitivity_combo.addItem(tr(key), value)
        self._sensitivity_combo.currentIndexChanged.connect(
            self._on_sensitivity_changed
        )
        self._sensitivity_label = QLabel(tr("camera.sensitivity"), group)
        form.addRow(self._sensitivity_label, self._sensitivity_combo)
        layout.addLayout(form)

        hint = QLabel(tr("camera.smart_hint"), group)
        hint.setObjectName("CameraSmartHint")
        self._smart_hint = hint
        hint.setWordWrap(True)
        hint.setStyleSheet(
            f"color: {tokens.TEXT_SECONDARY}; font-size: {tokens.CAPTION}px;"
        )
        layout.addWidget(hint)
        return group

    def _build_plan_group(self) -> QGroupBox:
        group = QGroupBox(tr("camera.plan_title"), self)
        group.setStyleSheet(_GROUP_STYLE)
        self._plan_group = group
        layout = QVBoxLayout(group)
        layout.setContentsMargins(14, 14, 14, 12)
        layout.setSpacing(6)
        self._plan_title = QLabel(group)
        self._plan_title.setWordWrap(True)
        self._plan_title.setStyleSheet(
            f"color: {tokens.TEXT_PRIMARY}; font-size: {tokens.BODY}px;"
            f" font-weight: {tokens.WEIGHT_BOLD};"
        )
        layout.addWidget(self._plan_title)
        self._plan_detail = QLabel(group)
        self._plan_detail.setWordWrap(True)
        self._plan_detail.setStyleSheet(
            f"color: {tokens.TEXT_SECONDARY}; font-size: {tokens.CAPTION}px;"
        )
        layout.addWidget(self._plan_detail)
        self._plan_effective = QLabel(group)
        self._plan_effective.setWordWrap(True)
        self._plan_effective.setStyleSheet(
            f"color: {tokens.PRIMARY_TEXT}; font-size: {tokens.CAPTION}px;"
        )
        layout.addWidget(self._plan_effective)
        return group

    # ------------------------------------------------------------------
    # Settings and state
    # ------------------------------------------------------------------
    @property
    def camera_preview_active(self) -> bool:
        return self._preview_panel.camera_preview_active

    @property
    def has_camera_frame(self) -> bool:
        return self._preview_panel.has_camera_frame

    def refresh_from_settings(self) -> None:
        settings = self._service.get_all_settings()
        self._loading = True
        try:
            if self._device_combo is not None:
                index = self._device_combo.findData(int(settings.get("camera_index", 0)))
                self._device_combo.setCurrentIndex(index if index >= 0 else 0)
            for key, check in self._checks.items():
                check.setChecked(bool(settings.get(key, False)))
            if self._sedentary_spin is not None:
                self._sedentary_spin.setValue(
                    max(5, min(120, round(int(settings.get("sedentary_interval", 2700)) / 60)))
                )
            if self._blink_spin is not None:
                self._blink_spin.setValue(
                    max(5, min(60, int(settings.get("camera_blink_interval", 15))))
                )
            if self._smart_check is not None:
                self._smart_check.setChecked(bool(settings.get("camera_smart_enabled", True)))
            if self._sensitivity_combo is not None:
                index = self._sensitivity_combo.findData(
                    str(settings.get("camera_sensitivity", "standard"))
                )
                self._sensitivity_combo.setCurrentIndex(index if index >= 0 else 1)
        finally:
            self._loading = False
        self._update_control_state()

    def _on_settings_changed(self, _payload: object) -> None:
        self.refresh_from_settings()
        self.plan_refresh_requested.emit()

    def _persist(self, key: str, value: Any) -> None:
        if self._loading:
            return
        try:
            self._service.set_setting(key, value)
        except Exception:  # noqa: BLE001 - keep the page usable after storage errors
            _log.exception("保存摄像头设置失败: %s", key)

    def _on_toggle_clicked(self, _checked: bool = False) -> None:
        enabled = not bool(self._service.get_setting("camera_enabled", False))
        self._persist("camera_enabled", enabled)

    def _on_device_changed(self, index: int) -> None:
        if self._loading or self._device_combo is None:
            return
        value = self._device_combo.itemData(index)
        if value is not None:
            self._persist("camera_index", int(value))

    def _on_check_toggled(self, key: str, value: bool) -> None:
        self._persist(key, value)
        self._update_control_state()

    def _on_sensitivity_changed(self, index: int) -> None:
        if self._loading or self._sensitivity_combo is None:
            return
        value = self._sensitivity_combo.itemData(index)
        if value is not None:
            self._persist("camera_sensitivity", str(value))

    def _update_control_state(self) -> None:
        if self._sedentary_spin is not None and self._sedentary_label is not None:
            enabled = bool(
                self._checks["camera_sedentary_enabled"].isChecked()
            )
            self._sedentary_spin.setEnabled(enabled)
            self._sedentary_label.setEnabled(enabled)
        if self._blink_spin is not None and self._blink_label is not None:
            enabled = bool(self._checks["camera_blink_enabled"].isChecked())
            self._blink_spin.setEnabled(enabled)
            self._blink_label.setEnabled(enabled)
        enabled = bool(self._service.get_setting("camera_enabled", False))
        if self._toggle_button is not None:
            self._toggle_button.setText(
                tr("camera.turn_off") if enabled else tr("camera.turn_on")
            )
            self._toggle_button.setToolTip(
                tr("camera.turn_off_hint") if enabled else tr("camera.turn_on_hint")
            )
            self._toggle_button.setStyleSheet(_toggle_style(enabled))
        if self._recalibrate_button is not None:
            self._recalibrate_button.setEnabled(self._vision_status == "running")

    def set_vision_status(self, status: str, error: str = "") -> None:
        self._vision_status = str(status)
        self._preview_panel.set_vision_status(status, error)
        self._update_control_state()

    def set_camera_preview_active(self, active: bool) -> None:
        self._preview_panel.set_camera_preview_active(active)

    def update_camera_frame(self, frame: Any) -> None:
        self._preview_panel.update_camera_frame(frame)

    def set_reminder_plan(self, plan: SmartReminderPlan) -> None:
        self._plan = plan
        self._update_plan_ui()

    def _update_plan_ui(self) -> None:
        plan = self._plan
        if plan is None or self._plan_title is None or self._plan_detail is None:
            return
        if not plan.smart_enabled:
            title = tr("camera.smart_off_title")
            detail = tr("camera.smart_off_detail")
        elif plan.learning:
            title = tr("camera.smart_learning_title")
            detail = tr("camera.smart_learning_detail")
        else:
            title = tr("camera.smart_active_title", days=plan.sample_days)
            reasons = [tr(f"camera.reason.{code}") for code in plan.reason_codes]
            detail = "\n".join(reasons) or tr("camera.reason.steady_rhythm")
        self._plan_title.setText(title)
        self._plan_detail.setText(detail)
        if self._plan_effective is not None:
            self._plan_effective.setText(
                tr(
                    "camera.effective_format",
                    sedentary=self._format_minutes(plan.sedentary_interval_seconds),
                    posture=self._format_seconds(plan.posture_dwell_seconds),
                    blink=self._format_seconds(plan.blink_interval_seconds),
                )
            )

    @staticmethod
    def _format_minutes(seconds: float) -> str:
        return f"{max(1.0, seconds / 60.0):g}"

    @staticmethod
    def _format_seconds(seconds: float) -> str:
        return f"{seconds:g}"

    # ------------------------------------------------------------------
    # Language and lifecycle
    # ------------------------------------------------------------------
    def retranslate_ui(self) -> None:
        if self._title_label is not None:
            self._title_label.setText(tr("camera.title"))
        if self._options_group is not None:
            self._options_group.setTitle(tr("camera.options_title"))
        if self._smart_group is not None:
            self._smart_group.setTitle(tr("camera.smart_title"))
        if self._plan_group is not None:
            self._plan_group.setTitle(tr("camera.plan_title"))
        if self._device_label is not None:
            self._device_label.setText(tr("settings.camera_index"))
        if self._device_combo is not None:
            for index in range(self._device_combo.count()):
                self._device_combo.setItemText(
                    index, tr("camera.device_item", index=index)
                )
        if self._device_hint is not None:
            self._device_hint.setText(tr("camera.device_hint"))
        for key, label in self._check_labels.items():
            label.setText(tr(f"settings.{key}"))
        if self._sedentary_label is not None:
            self._sedentary_label.setText(tr("settings.sedentary_interval"))
        if self._blink_label is not None:
            self._blink_label.setText(tr("settings.camera_blink_interval"))
        if self._sedentary_spin is not None:
            self._sedentary_spin.setSuffix(f" {tr('common.unit_minutes')}")
        if self._blink_spin is not None:
            self._blink_spin.setSuffix(f" {tr('common.unit_seconds')}")
        if self._smart_check is not None:
            self._smart_check.setText(tr("camera.smart_enabled"))
        if self._sensitivity_label is not None:
            self._sensitivity_label.setText(tr("camera.sensitivity"))
        if self._sensitivity_combo is not None:
            for index, key in enumerate(
                (
                    "camera.sensitivity_gentle",
                    "camera.sensitivity_standard",
                    "camera.sensitivity_sensitive",
                )
            ):
                self._sensitivity_combo.setItemText(index, tr(key))
        if self._recalibrate_button is not None:
            self._recalibrate_button.setText(tr("camera.recalibrate"))
        if self._smart_hint is not None:
            self._smart_hint.setText(tr("camera.smart_hint"))
        self._preview_panel.retranslate_ui()
        self._update_control_state()
        self._update_plan_ui()

    def _on_language_changed(self, _lang: str) -> None:
        self.retranslate_ui()

    def showEvent(self, event) -> None:  # noqa: N802 (Qt 命名)
        super().showEvent(event)
        self.set_camera_preview_active(True)
        self.plan_refresh_requested.emit()

    def hideEvent(self, event) -> None:  # noqa: N802 (Qt 命名)
        self.set_camera_preview_active(False)
        super().hideEvent(event)

    def cleanup(self) -> None:
        self._preview_panel.cleanup()
        if self._event_bus is not None:
            self._event_bus.unsubscribe(
                EventType.SETTINGS_CHANGED, self._on_settings_changed
            )
        get_translator().remove_listener(self._on_language_changed)


def _toggle_style(enabled: bool) -> str:
    if enabled:
        return (
            f"QPushButton#CameraToggleButton {{ background-color: {tokens.BG_SURFACE};"
            f" color: {tokens.CORAL_DEEP}; border: 1px solid {tokens.CORAL};"
            f" border-radius: {tokens.RADIUS_BUTTON}px;"
            f" padding: {tokens.BUTTON_PAD_V}px {tokens.BUTTON_PAD_H}px;"
            f" font-size: {tokens.BODY}px; font-weight: {tokens.WEIGHT_BOLD}; }}"
            f"QPushButton#CameraToggleButton:hover {{ background-color: {tokens.CORAL_SOFT}; }}"
            f"QPushButton#CameraToggleButton:focus {{ border: 2px solid {tokens.CORAL_DEEP}; }}"
        )
    return (
        f"QPushButton#CameraToggleButton {{ background-color: {tokens.CORAL};"
        f" color: {tokens.TEXT_INVERTED}; border: none;"
        f" border-radius: {tokens.RADIUS_BUTTON}px;"
        f" padding: {tokens.BUTTON_PAD_V}px {tokens.BUTTON_PAD_H}px;"
        f" font-size: {tokens.BODY}px; font-weight: {tokens.WEIGHT_BOLD}; }}"
        f"QPushButton#CameraToggleButton:hover {{ background-color: {tokens.CORAL_DEEP}; }}"
        f"QPushButton#CameraToggleButton:focus {{ border: 2px solid {tokens.CORAL_DEEP}; }}"
    )


_GROUP_STYLE = (
    f"QGroupBox {{ color: {tokens.TEXT_PRIMARY}; background-color: {tokens.BG_SURFACE};"
    f" border: 1px solid {tokens.BORDER_SOFT}; border-radius: {tokens.RADIUS_LG}px;"
    f" margin-top: 10px; padding: 12px 14px 10px 14px; font-size: {tokens.BODY}px;"
    f" font-weight: {tokens.WEIGHT_BOLD}; }}"
    f"QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px;"
    f" color: {tokens.PRIMARY_TEXT}; }}"
)

_PAGE_STYLE = f"""
QScrollArea {{ border: none; background-color: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {tokens.BORDER}; border-radius: 5px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {tokens.TEXT_MUTED}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar:horizontal {{ height: 0; }}
QCheckBox {{ spacing: 10px; font-size: {tokens.BODY}px; color: {tokens.TEXT_PRIMARY}; padding: 4px 0; }}
QCheckBox::indicator {{ width: 18px; height: 18px; border-radius: 5px;
    border: 1.5px solid {tokens.BORDER}; background-color: {tokens.BG_SURFACE}; }}
QCheckBox::indicator:checked {{ background-color: {tokens.PRIMARY}; border-color: {tokens.PRIMARY};
    image: url(data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAxMiAxMj48cG9seWxpbmUgcG9pbnRzPSIyLDUgNSw5IDEwLDMiIHN0eWxlPSJmaWxsOm5vbmU7c3Ryb2tlOiNmZmZmZmY7c3Ryb2tlLXdpZHRoOjI7c3Ryb2tlLWxpbmVjYXA9cm91bmQ7c3Ryb2tlLWxpbmVqb2luPXJvdW5kIj48L3BvbHlsaW5lPjwvc3ZnPg==); }}
QCheckBox:disabled {{ color: {tokens.TEXT_DISABLED}; }}
QComboBox {{ padding: 6px 10px; border: 1px solid {tokens.BORDER}; border-radius: {tokens.RADIUS_MD}px;
    font-size: {tokens.BODY}px; background-color: {tokens.BG_SURFACE}; min-height: 20px; color: {tokens.TEXT_PRIMARY}; }}
QComboBox:disabled {{ background-color: {tokens.BG_SOFT}; color: {tokens.TEXT_DISABLED}; }}
QComboBox QAbstractItemView {{ background-color: {tokens.BG_SURFACE}; border: 1px solid {tokens.BORDER};
    selection-background-color: {tokens.PRIMARY_SOFT}; selection-color: {tokens.PRIMARY_TEXT}; }}
QComboBox:focus {{ border-color: {tokens.CORAL_DEEP}; }}
QLabel {{ background: transparent; }}
QPushButton#CameraRecalibrateButton {{ background-color: {tokens.BG_SOFT}; color: {tokens.TEXT_PRIMARY};
    border: 1px solid {tokens.BORDER}; border-radius: {tokens.RADIUS_BUTTON}px;
    padding: 8px 16px; font-size: {tokens.SECONDARY}px; }}
QPushButton#CameraRecalibrateButton:hover {{ background-color: {tokens.BORDER_SOFT}; border-color: {tokens.PRIMARY}; }}
QPushButton#CameraRecalibrateButton:disabled {{ color: {tokens.TEXT_DISABLED}; border-color: {tokens.BORDER_SOFT}; }}
"""
