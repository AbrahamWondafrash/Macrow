"""Property inspector side panel for the node editor."""

from __future__ import annotations

import os
import sys
import time
import ctypes
import threading
from ctypes import wintypes
from typing import Optional, TYPE_CHECKING, List, Tuple, Any, Callable
from PyQt6.QtCore import Qt, pyqtSignal, QPoint, QEvent, QTimer
from PyQt6.QtGui import QPixmap, QFont, QColor, QKeyEvent
from PyQt6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QSpinBox,
    QDoubleSpinBox,
    QComboBox,
    QSlider,
    QCheckBox,
    QPushButton,
    QFileDialog,
    QColorDialog,
    QFrame,
    QScrollArea,
    QInputDialog,
    QMenu,
    QMessageBox,
)

from app.ui.node_editor.node_items import (
    BaseNodeItem,
    ActionNodeItem,
    VisionNodeItem,
    IfConditionNodeItem,
    CompareNodeItem,
    TimerNodeItem,
    MathNodeItem,
    PixelColorNodeItem,
    HotkeyNodeItem,
    LoopNodeItem,
    StopNodeItem,
    AIVisionNodeItem,
    StickyNoteNodeItem,
)
from app.ui.node_editor.node_group import NodeGroupItem
from app.core.key_catalog import KEY_CATALOG_GROUPS, get_name_for_vk, get_vk_for_key
from app.ui.snippet_tool import ScreenSnipper
from app.ui.eye_dropper import CoordinateEyeDropper
from app.ui.indicator import RegionHighlightOverlay

if TYPE_CHECKING:
    from app.ui.node_editor.node_scene import NodeScene


_QT_KEY_TO_VK_MAP = {
    Qt.Key.Key_Backspace: 0x08,
    Qt.Key.Key_Tab: 0x09,
    Qt.Key.Key_Backtab: 0x09,
    Qt.Key.Key_Pause: 0x13,
    Qt.Key.Key_CapsLock: 0x14,
    Qt.Key.Key_Escape: 0x1B,
    Qt.Key.Key_Space: 0x20,
    Qt.Key.Key_PageUp: 0x21,
    Qt.Key.Key_PageDown: 0x22,
    Qt.Key.Key_End: 0x23,
    Qt.Key.Key_Home: 0x24,
    Qt.Key.Key_Left: 0x25,
    Qt.Key.Key_Up: 0x26,
    Qt.Key.Key_Right: 0x27,
    Qt.Key.Key_Down: 0x28,
    Qt.Key.Key_Print: 0x2C,
    Qt.Key.Key_SysReq: 0x2C,
    Qt.Key.Key_Insert: 0x2D,
    Qt.Key.Key_Delete: 0x2E,
    Qt.Key.Key_Shift: 0x10,
    Qt.Key.Key_Control: 0x11,
    Qt.Key.Key_Alt: 0x12,
    Qt.Key.Key_AltGr: 0xA5,
    Qt.Key.Key_Meta: 0x5B,
    Qt.Key.Key_Super_L: 0x5B,
    Qt.Key.Key_Super_R: 0x5C,
    Qt.Key.Key_Menu: 0x5D,
    Qt.Key.Key_NumLock: 0x90,
    Qt.Key.Key_ScrollLock: 0x91,
    # Punctuation & Symbols (US layout VK codes)
    Qt.Key.Key_Semicolon: 0xBA,
    Qt.Key.Key_Colon: 0xBA,
    Qt.Key.Key_Equal: 0xBB,
    Qt.Key.Key_Plus: 0xBB,
    Qt.Key.Key_Comma: 0xBC,
    Qt.Key.Key_Less: 0xBC,
    Qt.Key.Key_Minus: 0xBD,
    Qt.Key.Key_Underscore: 0xBD,
    Qt.Key.Key_Period: 0xBE,
    Qt.Key.Key_Greater: 0xBE,
    Qt.Key.Key_Slash: 0xBF,
    Qt.Key.Key_Question: 0xBF,
    Qt.Key.Key_QuoteLeft: 0xC0,
    Qt.Key.Key_AsciiTilde: 0xC0,
    Qt.Key.Key_BracketLeft: 0xDB,
    Qt.Key.Key_BraceLeft: 0xDB,
    Qt.Key.Key_Backslash: 0xDC,
    Qt.Key.Key_Bar: 0xDC,
    Qt.Key.Key_BracketRight: 0xDD,
    Qt.Key.Key_BraceRight: 0xDD,
    Qt.Key.Key_Apostrophe: 0xDE,
    Qt.Key.Key_QuoteDbl: 0xDE,
    # Media & Volume Controls
    Qt.Key.Key_VolumeMute: 0xAD,
    Qt.Key.Key_VolumeDown: 0xAE,
    Qt.Key.Key_VolumeUp: 0xAF,
    Qt.Key.Key_MediaNext: 0xB0,
    Qt.Key.Key_MediaPrevious: 0xB1,
    Qt.Key.Key_MediaStop: 0xB2,
    Qt.Key.Key_MediaPlay: 0xB3,
    Qt.Key.Key_MediaTogglePlayPause: 0xB3,
}


def qt_key_to_vk(
    qt_key: int,
    modifiers: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier,
    native_vk: int = 0,
    native_sc: int = 0,
) -> Tuple[Optional[int], Optional[bool]]:
    """Resolve a Qt key event into (win32_vk, is_extended)."""
    is_keypad = bool(modifiers & Qt.KeyboardModifier.KeypadModifier)

    if 1 <= int(native_vk or 0) <= 255:
        n_vk = int(native_vk)
        if n_vk == 0x0D:
            return 0x0D, True if (qt_key == Qt.Key.Key_Enter or is_keypad) else False
        return n_vk, (True if is_keypad else None)

    if qt_key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
        return 0x0D, True if (qt_key == Qt.Key.Key_Enter or is_keypad) else False

    if is_keypad:
        if Qt.Key.Key_0 <= qt_key <= Qt.Key.Key_9:
            return 0x60 + (int(qt_key) - int(Qt.Key.Key_0)), False
        keypad_ops = {
            Qt.Key.Key_Asterisk: (0x6A, False),
            Qt.Key.Key_Plus: (0x6B, False),
            Qt.Key.Key_Minus: (0x6D, False),
            Qt.Key.Key_Period: (0x6E, False),
            Qt.Key.Key_Comma: (0x6E, False),
            Qt.Key.Key_Slash: (0x6F, True),
        }
        if qt_key in keypad_ops:
            return keypad_ops[qt_key]

    if Qt.Key.Key_A <= qt_key <= Qt.Key.Key_Z:
        return int(qt_key), False
    if Qt.Key.Key_0 <= qt_key <= Qt.Key.Key_9:
        return int(qt_key), False
    if Qt.Key.Key_F1 <= qt_key <= Qt.Key.Key_F24:
        return 0x70 + (int(qt_key) - int(Qt.Key.Key_F1)), False

    if qt_key in _QT_KEY_TO_VK_MAP:
        return _QT_KEY_TO_VK_MAP[qt_key], None

    return None, None


class _PopupKeyCaptureHook:
    """Temporary Win32 WH_KEYBOARD_LL hook active only while the Key Catalog dropdown is open.
    Intercepts OS/system keys (including Windows Key VK 91/92, modifiers, PrintScreen, Tab, Esc, Enter)
    and suppresses OS activation (such as Windows Start Menu) on both press and matching release.
    """

    def __init__(self, on_key_callback: Callable[[int, bool], None]):
        self._on_key_callback = on_key_callback
        self._lock = threading.Lock()
        self._capture_active = False
        self._suppressed_vks = set()
        self._thread = None
        self._thread_id = None
        self._hook = None
        self._proc = None
        self._ready_event = threading.Event()
        self._safety_timer = None

    def start(self):
        if sys.platform != "win32":
            return
        with self._lock:
            self._cancel_safety_timer()
            self._capture_active = True
            self._suppressed_vks.clear()
            if self._thread and self._thread.is_alive():
                return
            self._ready_event.clear()
            self._thread = threading.Thread(target=self._loop, daemon=True)
            self._thread.start()
        self._ready_event.wait(timeout=0.5)

    def stop(self, wait_for_suppressed: bool = False):
        with self._lock:
            self._capture_active = False
            if wait_for_suppressed and self._suppressed_vks and self._thread and self._thread.is_alive():
                self._cancel_safety_timer()
                self._safety_timer = threading.Timer(1.2, self.force_stop)
                self._safety_timer.daemon = True
                self._safety_timer.start()
                return
        self.force_stop()

    def force_stop(self):
        from app.core.win32_api import user32, WM_QUIT
        with self._lock:
            self._capture_active = False
            self._suppressed_vks.clear()
            self._cancel_safety_timer()
            tid = self._thread_id
            thr = self._thread
        if tid:
            try:
                user32.PostThreadMessageW(tid, WM_QUIT, 0, 0)
            except Exception:
                pass
        if thr and thr.is_alive() and threading.current_thread() != thr:
            thr.join(timeout=0.4)

    def _cancel_safety_timer(self):
        if self._safety_timer is not None:
            try:
                self._safety_timer.cancel()
            except Exception:
                pass
            self._safety_timer = None

    def _loop(self):
        from app.core.win32_api import (
            user32,
            kernel32,
            HOOKPROC,
            KBDLLHOOKSTRUCT,
            WH_KEYBOARD_LL,
            WM_KEYDOWN,
            WM_KEYUP,
            WM_SYSKEYDOWN,
            WM_SYSKEYUP,
            SYNTHETIC_EXTRA_INFO,
        )

        self._thread_id = kernel32.GetCurrentThreadId()

        def _proc(nCode, wParam, lParam):
            try:
                if nCode >= 0:
                    kb = KBDLLHOOKSTRUCT.from_address(lParam)
                    if kb.dwExtraInfo == SYNTHETIC_EXTRA_INFO:
                        return user32.CallNextHookEx(self._hook, nCode, wParam, lParam)
                    vk = int(kb.vkCode)
                    if vk == 0xE7:  # VK_PACKET
                        return user32.CallNextHookEx(self._hook, nCode, wParam, lParam)
                    is_up = wParam in (WM_KEYUP, WM_SYSKEYUP)
                    is_ext = bool(kb.flags & 0x01)

                    if is_up:
                        should_quit = False
                        suppressed = False
                        with self._lock:
                            if vk in self._suppressed_vks:
                                self._suppressed_vks.discard(vk)
                                suppressed = True
                                if not self._capture_active and not self._suppressed_vks:
                                    should_quit = True
                        if should_quit and self._thread_id:
                            user32.PostThreadMessageW(self._thread_id, 0x0012, 0, 0)
                        if suppressed:
                            return 1
                        return user32.CallNextHookEx(self._hook, nCode, wParam, lParam)

                    if wParam in (WM_KEYDOWN, WM_SYSKEYDOWN):
                        suppress_repeat = False
                        trigger_cb = None
                        with self._lock:
                            if vk in self._suppressed_vks and not self._capture_active:
                                suppress_repeat = True
                            elif self._capture_active and 1 <= vk <= 255:
                                ctrl = bool(user32.GetAsyncKeyState(0x11) & 0x8000)
                                alt = bool(user32.GetAsyncKeyState(0x12) & 0x8000)
                                if not (ctrl and alt and vk in (0x1B, 0x2E)):
                                    self._capture_active = False
                                    self._suppressed_vks.add(vk)
                                    trigger_cb = self._on_key_callback
                        if suppress_repeat:
                            return 1
                        if trigger_cb is not None:
                            try:
                                trigger_cb(vk, is_ext)
                            except Exception:
                                pass
                            return 1
            except Exception:
                pass
            return user32.CallNextHookEx(self._hook, nCode, wParam, lParam)

        self._proc = HOOKPROC(_proc)
        self._hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._proc, None, 0)
        self._ready_event.set()

        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        if self._hook:
            user32.UnhookWindowsHookEx(self._hook)
            self._hook = None
        self._thread_id = None


class KeyCatalogComboBox(QComboBox):
    """Dropdown that captures any physical keyboard key press while open and selects the matching VK."""

    _hw_key_captured = pyqtSignal(int, bool)
    unlisted_vk_captured = pyqtSignal(int)

    def __init__(self, parent=None, enable_native_hook: bool = True):
        super().__init__(parent)
        self.enable_native_hook = enable_native_hook
        self._popup_open = False
        self._installed_filters = set()
        self._last_capture_key = None
        self._last_capture_ts = 0.0

        hook = _PopupKeyCaptureHook(lambda vk, is_ext: self._hw_key_captured.emit(vk, is_ext))
        self._hook = hook
        self._hw_key_captured.connect(self._on_captured_vk)
        self.destroyed.connect(lambda _=None, h=hook: h.force_stop())

    def _ensure_event_filters(self):
        targets = [self, self.view()]
        popup_win = self.view().window() if self.view() else None
        if popup_win is not None and popup_win is not self.window():
            targets.append(popup_win)
        for target in targets:
            if target is not None and id(target) not in self._installed_filters:
                target.installEventFilter(self)
                self._installed_filters.add(id(target))

    def showPopup(self):
        self._popup_open = True
        self._last_capture_key = None
        self._last_capture_ts = 0.0
        super().showPopup()
        self._ensure_event_filters()
        if self.enable_native_hook and sys.platform == "win32" and self.isVisible():
            self._hook.start()

    def hidePopup(self):
        self._popup_open = False
        self._hook.stop(wait_for_suppressed=True)
        super().hidePopup()

    def hideEvent(self, event):
        self._popup_open = False
        self._hook.stop(wait_for_suppressed=True)
        super().hideEvent(event)

    def find_index_for_vk(
        self, vk: int, is_extended: Optional[bool] = None, preferred_name: str = ""
    ) -> int:
        matches = [i for i in range(self.count()) if self.itemData(i) == vk]
        if not matches:
            return -1
        if len(matches) == 1:
            return matches[0]
        if is_extended is not None:
            for idx in matches:
                is_num_entry = "num " in self.itemText(idx).strip().lower()
                if is_extended == is_num_entry:
                    return idx
        if preferred_name:
            want_num = "num" in preferred_name.lower()
            for idx in matches:
                is_num_entry = "num " in self.itemText(idx).strip().lower()
                if want_num == is_num_entry:
                    return idx
        return matches[0]

    def _on_captured_vk(self, vk: int, is_extended: Optional[bool] = None):
        now = time.monotonic()
        cap_key = (vk, is_extended)
        if getattr(self, "_last_capture_key", None) == cap_key and (now - self._last_capture_ts) < 0.08:
            return
        self._last_capture_key = cap_key
        self._last_capture_ts = now
        self._popup_open = False

        idx = self.find_index_for_vk(vk, is_extended=is_extended)
        if idx >= 0:
            self.setCurrentIndex(idx)
        elif 1 <= vk <= 255:
            self.unlisted_vk_captured.emit(vk)

        if self.view() and self.view().isVisible():
            self.hidePopup()
        else:
            self._hook.stop(wait_for_suppressed=True)

    def _handle_qt_key_event(self, event: QKeyEvent) -> bool:
        if not self._popup_open:
            return False
        vk, is_ext = qt_key_to_vk(
            event.key(),
            event.modifiers(),
            native_vk=event.nativeVirtualKey(),
            native_sc=event.nativeScanCode(),
        )
        if vk is not None:
            event.accept()
            self._on_captured_vk(vk, is_ext)
            return True
        return False

    def keyPressEvent(self, event: QKeyEvent):
        if self._popup_open and self._handle_qt_key_event(event):
            return
        super().keyPressEvent(event)

    def eventFilter(self, obj, event):
        if self._popup_open:
            etype = event.type()
            if etype == QEvent.Type.ShortcutOverride:
                vk, _ = qt_key_to_vk(
                    event.key(),
                    event.modifiers(),
                    native_vk=event.nativeVirtualKey(),
                    native_sc=event.nativeScanCode(),
                )
                if vk is not None:
                    event.accept()
                    return True
            elif etype == QEvent.Type.KeyPress:
                if self._handle_qt_key_event(event):
                    return True
        return super().eventFilter(obj, event)


class PropertyInspector(QWidget):
    """Right-side dock panel allowing live editing of selected node properties."""

    property_changed = pyqtSignal()

    def __init__(self, scene: NodeScene, parent=None):
        super().__init__(parent)
        self.node_scene = scene
        self.scene = scene
        self.current_node: Optional[BaseNodeItem] = None

        # Allow flexible resizing from right to left via QSplitter
        self.setMinimumWidth(260)
        self.setMaximumWidth(800)

        # Bounding box highlight overlay for screen visualization
        self.region_overlay = RegionHighlightOverlay()
        self._updating_from_overlay = False
        self.edit_rx = None
        self.edit_ry = None
        self.edit_rw = None
        self.edit_rh = None
        self.region_overlay.region_changed.connect(self._on_overlay_region_changed)
        self.region_overlay.region_committed.connect(self._on_overlay_region_changed)

        self._init_ui()

        # Connect scene selection change
        self.node_scene.node_selected.connect(self.set_node)

    def _on_overlay_region_changed(self, x: int, y: int, w: int, h: int):
        """Syncs on-screen interactive overlay edge dragging/resizing with Property Inspector."""
        target = self.current_node
        if isinstance(target, PixelColorNodeItem) and target.properties.get("use_region", False):
            self._updating_from_overlay = True
            try:
                target.properties["region_x"] = x
                target.properties["region_y"] = y
                target.properties["region_w"] = w
                target.properties["region_h"] = h
                if getattr(self, "edit_rx", None):
                    self.edit_rx.setText(str(x))
                if getattr(self, "edit_ry", None):
                    self.edit_ry.setText(str(y))
                if getattr(self, "edit_rw", None):
                    self.edit_rw.setText(str(w))
                if getattr(self, "edit_rh", None):
                    self.edit_rh.setText(str(h))
                target.update()
                self.property_changed.emit()
            finally:
                self._updating_from_overlay = False

    def _update_region_overlay(self, node: Optional[BaseNodeItem] = None):
        """Highlights the node's search bounding box on screen if use_region is enabled."""
        if getattr(self, "_updating_from_overlay", False):
            return
        target = node if node is not None else self.current_node
        if isinstance(target, PixelColorNodeItem):
            if target.properties.get("use_region", False):
                rx = target.properties.get("region_x", target.properties.get("x", 500))
                ry = target.properties.get("region_y", target.properties.get("y", 300))
                rw = target.properties.get("region_w", 100)
                rh = target.properties.get("region_h", 100)
                col = target.properties.get("color", "#D946EF")
                self.region_overlay.show_region(
                    rx, ry, rw, rh, label="Pixel Search Region", color_hex=col
                )
                return
        if hasattr(self, "region_overlay"):
            self.region_overlay.hide_overlay()

    def _init_ui(self):
        self.setStyleSheet("""
            QSpinBox, QDoubleSpinBox {
                background-color: #1e293b;
                color: #ffffff;
                border: 1px solid #475569;
                border-radius: 4px;
                padding-left: 8px;
                padding-right: 28px;
                padding-top: 3px;
                padding-bottom: 3px;
                min-height: 24px;
                font-size: 12px;
                font-weight: 600;
            }
            QSpinBox:focus, QDoubleSpinBox:focus {
                border: 1px solid #38bdf8;
            }
            QSpinBox::up-button, QDoubleSpinBox::up-button {
                subcontrol-origin: border;
                subcontrol-position: top right;
                width: 22px;
                height: 12px;
                border-left: 1px solid #475569;
                border-bottom: 1px solid #334155;
                background-color: #334155;
                border-top-right-radius: 3px;
            }
            QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover {
                background-color: #0284c7;
            }
            QSpinBox::down-button, QDoubleSpinBox::down-button {
                subcontrol-origin: border;
                subcontrol-position: bottom right;
                width: 22px;
                height: 12px;
                border-left: 1px solid #475569;
                background-color: #334155;
                border-bottom-right-radius: 3px;
            }
            QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover {
                background-color: #0284c7;
            }
            QLineEdit {
                background-color: #1e293b;
                color: #f8fafc;
                border: 1px solid #475569;
                border-radius: 4px;
                padding: 4px 8px;
                min-height: 22px;
            }
            QLineEdit:focus {
                border: 1px solid #38bdf8;
            }
            QComboBox {
                background-color: #1e293b;
                color: #f8fafc;
                border: 1px solid #475569;
                border-radius: 4px;
                padding: 4px 28px 4px 8px;
                min-height: 22px;
            }
            QComboBox:focus {
                border: 1px solid #38bdf8;
            }
            QComboBox::drop-down {
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 24px;
                border-left: 1px solid #475569;
                border-top-right-radius: 4px;
                border-bottom-right-radius: 4px;
                background-color: #334155;
            }
            QComboBox::drop-down:hover {
                background-color: #0284c7;
            }
            QComboBox::down-arrow {
                image: none;
                border-left: 4px solid transparent;
                border-right: 4px solid transparent;
                border-top: 5px solid #f8fafc;
                width: 0;
                height: 0;
            }
            QComboBox QAbstractItemView {
                background-color: #0f172a;
                color: #f8fafc;
                border: 1px solid #38bdf8;
                border-radius: 4px;
                selection-background-color: #6366f1;
                selection-color: #ffffff;
                outline: none;
                padding: 4px;
                min-width: 150px;
            }
            QComboBox QAbstractItemView::item {
                min-height: 22px;
                padding: 4px 8px;
                border-radius: 3px;
            }
            QComboBox QAbstractItemView::item:selected {
                background-color: #6366f1;
                color: #ffffff;
            }
        """)

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(10, 10, 10, 10)
        main_layout.setSpacing(12)

        # Title Header
        header = QLabel("⚙ Property Inspector")
        header.setFont(QFont("Segoe UI", 11, QFont.Weight.Bold))
        header.setStyleSheet("color: #38bdf8;")
        main_layout.addWidget(header)

        # Scrollable container for dynamic controls
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setStyleSheet("background: transparent; border: none;")

        self.content_widget = QWidget()
        self.content_layout = QVBoxLayout(self.content_widget)
        self.content_layout.setContentsMargins(0, 0, 0, 0)
        self.content_layout.setSpacing(10)
        self.scroll.setWidget(self.content_widget)

        main_layout.addWidget(self.scroll, 1)

        self._show_empty_state()

    def _clear_content(self):
        self.edit_rx = None
        self.edit_ry = None
        self.edit_rw = None
        self.edit_rh = None
        while self.content_layout.count():
            item = self.content_layout.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()

    def _show_empty_state(self):
        self._clear_content()
        lbl = QLabel("Select a node on the canvas\nto view and edit its settings.")
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl.setStyleSheet("color: #64748b; font-size: 11px; padding: 30px 10px;")
        lbl.setWordWrap(True)
        self.content_layout.addWidget(lbl)
        self.content_layout.addStretch()

    def set_node(self, node: Optional[Union[BaseNodeItem, NodeGroupItem]], force: bool = False):
        if getattr(self, "_updating_from_overlay", False):
            return
        if node is self.current_node and not force and self.content_layout.count() > 1:
            if isinstance(node, BaseNodeItem):
                self._update_region_overlay(node)
            return
        self.current_node = node
        if not node:
            self._show_empty_state()
            self._update_region_overlay(None)
            return

        if isinstance(node, NodeGroupItem):
            self._update_region_overlay(None)
            self._build_group_controls(node)
            return

        self._update_region_overlay(node)
        self._clear_content()

        # Node Title Badge
        badge_text = f"Node: {node.title}" + (" [BYPASSED]" if getattr(node, "bypassed", False) else "")
        badge = QLabel(badge_text)
        badge.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        badge.setStyleSheet("color: #f1f5f9; background: #1e293b; padding: 6px; border-radius: 4px;")
        self.content_layout.addWidget(badge)

        # Bypass Checkbox (for executable nodes other than Start / Sticky Note)
        from app.ui.node_editor.node_items import StartNodeItem
        if not isinstance(node, (StartNodeItem, StickyNoteNodeItem)):
            chk_bypass = QCheckBox("🚫 Bypass Node (Skip during playback) [B]")
            chk_bypass.setObjectName("BypassCheckbox")
            chk_bypass.setChecked(getattr(node, "bypassed", False))
            chk_bypass.setStyleSheet("""
                QCheckBox {
                    color: #f59e0b;
                    font-weight: 600;
                    font-size: 11px;
                    padding: 3px 2px;
                }
            """)

            def on_bypass_toggle(checked):
                node.set_bypassed(checked)
                badge.setText(f"Node: {node.title}" + (" [BYPASSED]" if checked else ""))
                self.property_changed.emit()

            chk_bypass.toggled.connect(on_bypass_toggle)
            self.content_layout.addWidget(chk_bypass)

        # Build controls based on node type
        if isinstance(node, VisionNodeItem):
            self._build_vision_controls(node)
        elif isinstance(node, IfConditionNodeItem):
            self._build_if_controls(node)
        elif isinstance(node, CompareNodeItem):
            self._build_compare_controls(node)
        elif isinstance(node, TimerNodeItem):
            self._build_timer_controls(node)
        elif isinstance(node, MathNodeItem):
            self._build_math_controls(node)
        elif isinstance(node, PixelColorNodeItem):
            self._build_pixel_color_controls(node)
        elif isinstance(node, HotkeyNodeItem):
            self._build_hotkey_controls(node)
        elif isinstance(node, LoopNodeItem):
            self._build_loop_controls(node)
        elif isinstance(node, StopNodeItem):
            self._build_stop_controls(node)
        elif isinstance(node, AIVisionNodeItem):
            self._build_ai_vision_controls(node)
        elif isinstance(node, StickyNoteNodeItem):
            self._build_sticky_note_controls(node)
        elif isinstance(node, ActionNodeItem):
            self._build_action_controls(node)
        else:
            info = QLabel(node.get_summary_text() or "No editable settings")
            info.setStyleSheet("color: #94a3b8; font-size: 11px;")
            self.content_layout.addWidget(info)

        self.content_layout.addStretch()

    def _get_known_variables(self) -> List[str]:
        vars_set = {"$i", "$x", "$y", "$found_x", "$found_y", "$image_found", "$pixel_match", "$last_condition"}
        sc = getattr(self, "node_scene", None) or getattr(self, "scene", None)
        if sc:
            if hasattr(sc, "custom_variables") and sc.custom_variables:
                for cv in sc.custom_variables:
                    if cv:
                        vars_set.add(f"${cv.lstrip('$')}")
            if hasattr(sc, "nodes"):
                for n in sc.nodes:
                    if isinstance(n, LoopNodeItem):
                        vn = str(n.properties.get("var_name", "i")).strip()
                        if vn:
                            vars_set.add(f"${vn.lstrip('$')}")
                    elif isinstance(n, MathNodeItem):
                        vn = str(n.properties.get("var_name", "")).strip()
                        if vn:
                            vars_set.add(f"${vn.lstrip('$')}")
                    elif isinstance(n, VisionNodeItem):
                        vx = str(n.properties.get("var_x", "found_x")).strip()
                        vy = str(n.properties.get("var_y", "found_y")).strip()
                        if vx:
                            vars_set.add(f"${vx.lstrip('$')}")
                        if vy:
                            vars_set.add(f"${vy.lstrip('$')}")
                    # Also scan every property value in any node for variables ($var)
                    if hasattr(n, "properties") and isinstance(n.properties, dict):
                        for val in n.properties.values():
                            if isinstance(val, str) and val.strip().startswith("$"):
                                clean_v = val.strip().split(" ")[0].split("+")[0].split("-")[0].strip()
                                if clean_v.startswith("$"):
                                    vars_set.add(clean_v)
        return sorted(list(vars_set))

    def _create_param_input(
        self,
        current_val: Any,
        on_change_callback: Callable[[Any], None],
        placeholder: str = "0 or $var",
        tooltip: str = "Enter a number or variable (e.g. $y, $i)",
        default_type: str = "int",
    ) -> Tuple[QWidget, QLineEdit]:
        """Creates a hybrid parameter input that defaults to 'int' data type,
        with quick mouse-wheel scrolling, dynamic syntax badge, and a comprehensive
        Data Type & Variable selection dropdown.
        """
        container = QWidget()
        layout = QHBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        init_str = str(current_val if current_val is not None else "")
        edit = QLineEdit(init_str)
        edit.setPlaceholderText(placeholder)
        edit.setToolTip(tooltip)

        btn_type = QPushButton()
        btn_type.setCursor(Qt.CursorShape.PointingHandCursor)

        def get_current_type() -> str:
            txt = edit.text().strip()
            if txt.startswith("$"):
                return "var"
            if not txt:
                return default_type
            try:
                int(txt)
                return "int"
            except ValueError:
                try:
                    float(txt)
                    return "float"
                except ValueError:
                    return "str"

        def update_style():
            curr_t = get_current_type()
            if curr_t == "var":
                edit.setStyleSheet("""
                    QLineEdit {
                        background-color: #2e1065;
                        color: #d8b4fe;
                        border: 1.5px solid #a855f7;
                        border-radius: 4px;
                        padding: 3px 6px;
                        font-family: 'Consolas', 'Segoe UI', monospace;
                        font-weight: bold;
                        font-size: 11px;
                    }
                """)
                btn_type.setText("$ Var ▾")
                btn_type.setToolTip("Data Type: Variable ($var). Click to change type or select variable.")
                btn_type.setStyleSheet("""
                    QPushButton {
                        background-color: #3b0764;
                        color: #e9d5ff;
                        font-weight: bold;
                        font-size: 10px;
                        border: 1px solid #9333ea;
                        border-radius: 4px;
                        padding: 3px 7px;
                    }
                    QPushButton:hover {
                        background-color: #581c87;
                        border-color: #c084fc;
                    }
                """)
            else:
                edit.setStyleSheet("""
                    QLineEdit {
                        background-color: #0f172a;
                        color: #f8fafc;
                        border: 1px solid #334155;
                        border-radius: 4px;
                        padding: 3px 6px;
                        font-family: 'Consolas', 'Segoe UI', monospace;
                        font-size: 11px;
                    }
                    QLineEdit:focus {
                        border-color: #38bdf8;
                    }
                """)
                type_label = "123 Int ▾" if curr_t == "int" else ("0.0 Float ▾" if curr_t == "float" else "abc Str ▾")
                btn_type.setText(type_label)
                btn_type.setToolTip(f"Data Type: {curr_t.capitalize()} (Default: {default_type}). Click to switch type or pick variable.")
                btn_type.setStyleSheet("""
                    QPushButton {
                        background-color: #1e293b;
                        color: #94a3b8;
                        font-weight: 600;
                        font-size: 10px;
                        border: 1px solid #475569;
                        border-radius: 4px;
                        padding: 3px 7px;
                    }
                    QPushButton:hover {
                        background-color: #334155;
                        color: #f1f5f9;
                        border-color: #64748b;
                    }
                """)

        update_style()

        # Handle mouse wheel scrolling for quick integer/number adjustment (spinbox feel)
        def handle_wheel(event: QWheelEvent):
            txt = edit.text().strip()
            if not txt.startswith("$"):
                try:
                    val = int(txt) if "." not in txt else float(txt)
                    step = 10 if (event.modifiers() & Qt.KeyboardModifier.ShiftModifier) else 1
                    delta = 1 if event.angleDelta().y() > 0 else -1
                    new_val = val + (delta * step)
                    edit.setText(str(int(new_val) if isinstance(val, int) else round(new_val, 2)))
                    event.accept()
                    return
                except ValueError:
                    pass
            QLineEdit.wheelEvent(edit, event)

        edit.wheelEvent = handle_wheel

        def on_text(txt):
            update_style()
            val_str = txt.strip()
            if val_str.startswith("$"):
                sc = getattr(self, "node_scene", None) or getattr(self, "scene", None)
                if sc and hasattr(sc, "register_custom_variable"):
                    sc.register_custom_variable(val_str)
                on_change_callback(val_str)
            else:
                try:
                    num = int(val_str)
                    on_change_callback(num)
                except ValueError:
                    try:
                        f_num = float(val_str)
                        on_change_callback(f_num)
                    except ValueError:
                        on_change_callback(val_str)

        edit.textChanged.connect(on_text)
        layout.addWidget(edit, 1)

        def show_type_menu():
            menu = QMenu(container)
            menu.setStyleSheet("""
                QMenu {
                    background-color: #1e293b;
                    color: #f1f5f9;
                    border: 1px solid #475569;
                    padding: 4px;
                }
                QMenu::item {
                    padding: 4px 16px;
                    border-radius: 3px;
                }
                QMenu::item:selected {
                    background-color: #6366f1;
                    color: white;
                }
                QMenu::separator {
                    height: 1px;
                    background-color: #334155;
                    margin: 4px 0px;
                }
            """)

            curr_t = get_current_type()

            # Data Type Section Header
            act_header_dt = menu.addAction("── DATA TYPE (Default: Integer) ──")
            act_header_dt.setEnabled(False)

            # Option 1: Integer (Default)
            is_int = (curr_t == "int")
            act_int = menu.addAction(f"{'✔ ' if is_int else '   '}123 Integer (int)  [Default]")
            def set_int(_=False):
                txt = edit.text().strip()
                if txt.startswith("$") or not txt:
                    edit.setText("0")
                else:
                    try:
                        edit.setText(str(int(float(txt))))
                    except ValueError:
                        edit.setText("0")
            act_int.triggered.connect(set_int)

            # Option 2: Decimal (Float)
            is_float = (curr_t == "float")
            act_float = menu.addAction(f"{'✔ ' if is_float else '   '}0.0 Decimal (float)")
            def set_float(_=False):
                txt = edit.text().strip()
                try:
                    edit.setText(str(float(txt.lstrip("$") or 0.0)))
                except ValueError:
                    edit.setText("0.0")
            act_float.triggered.connect(set_float)

            # Option 3: Text (String)
            is_str = (curr_t == "str")
            act_str = menu.addAction(f"{'✔ ' if is_str else '   '}abc Text (str)")
            def set_str(_=False):
                txt = edit.text().strip().lstrip("$")
                edit.setText(txt or "text")
            act_str.triggered.connect(set_str)

            menu.addSeparator()

            # Variable Section Header
            act_header_var = menu.addAction("── INSERT VARIABLE ($) ──")
            act_header_var.setEnabled(False)

            known = self._get_known_variables()
            for v in known:
                is_active = (edit.text().strip() == v)
                act_v = menu.addAction(f"{'✔ ' if is_active else '   '}$ {v}")
                act_v.triggered.connect(lambda checked=False, var_name=v: edit.setText(var_name))

            menu.addSeparator()

            def add_custom_var(_=False):
                name, ok = QInputDialog.getText(container, "Insert Variable", "Variable name (e.g. count or $y):")
                if ok and name.strip():
                    vn = name.strip()
                    if not vn.startswith("$"):
                        vn = f"${vn}"
                    sc = getattr(self, "node_scene", None) or getattr(self, "scene", None)
                    if sc and hasattr(sc, "register_custom_variable"):
                        sc.register_custom_variable(vn)
                    edit.setText(vn)

            act_cust = menu.addAction("➕ Custom Variable...")
            act_cust.triggered.connect(add_custom_var)

            menu.exec(btn_type.mapToGlobal(QPoint(0, btn_type.height())))

        btn_type.clicked.connect(lambda checked=False: show_type_menu())
        layout.addWidget(btn_type)

        return container, edit

    def _build_group_controls(self, group: NodeGroupItem):
        self._clear_content()

        badge = QLabel(f"🗂 Visual Group: {group.title}")
        badge.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        badge.setStyleSheet("color: #f1f5f9; background: #1e293b; padding: 6px; border-radius: 4px;")
        self.content_layout.addWidget(badge)

        frame = QFrame()
        frame.setStyleSheet("background: #1e293b; border: 1px solid #334155; border-radius: 6px; padding: 10px;")
        layout = QVBoxLayout(frame)
        layout.setSpacing(10)

        # Title / Name
        layout.addWidget(QLabel("Group Title:"))
        txt_title = QLineEdit(group.title)
        txt_title.setStyleSheet("background: #0f172a; color: white; border: 1px solid #475569; padding: 5px; border-radius: 4px;")

        def on_title_changed(text):
            group.set_title(text.strip() or "Group")
            badge.setText(f"🗂 Visual Group: {group.title}")
            self.property_changed.emit()

        txt_title.textChanged.connect(on_title_changed)
        layout.addWidget(txt_title)

        # Color
        btn_color = QPushButton("🎨 Change Frame Color...")
        col_hex = group.color.name()
        btn_color.setStyleSheet(f"background: {col_hex}; color: white; font-weight: bold; padding: 6px; border-radius: 4px;")

        def on_color_click():
            col = QColorDialog.getColor(group.color, self.window() if self.window() else None, "Select Group Color")
            if col.isValid():
                group.set_color(col)
                btn_color.setStyleSheet(f"background: {col.name()}; color: white; font-weight: bold; padding: 6px; border-radius: 4px;")
                self.property_changed.emit()

        btn_color.clicked.connect(on_color_click)
        layout.addWidget(btn_color)

        # Size Controls
        r = group.rect()
        layout.addWidget(QLabel("Dimensions (Width × Height):"))
        row_size = QHBoxLayout()
        spin_w = QSpinBox()
        spin_w.setRange(80, 20000)
        spin_w.setValue(int(r.width()))
        spin_w.setPrefix("W: ")
        spin_w.setStyleSheet("background: #0f172a; color: white; border: 1px solid #475569; padding: 4px; border-radius: 4px;")

        spin_h = QSpinBox()
        spin_h.setRange(60, 20000)
        spin_h.setValue(int(r.height()))
        spin_h.setPrefix("H: ")
        spin_h.setStyleSheet("background: #0f172a; color: white; border: 1px solid #475569; padding: 4px; border-radius: 4px;")

        def on_size_change():
            old_w = max(1.0, group.rect().width())
            old_h = max(1.0, group.rect().height())
            new_w = spin_w.value()
            new_h = spin_h.value()
            s_x = new_w / old_w
            s_y = new_h / old_h
            for node in group.nodes:
                rx = node.pos().x() - group.pos().x()
                ry = node.pos().y() - group.pos().y()
                nx = group.pos().x() + max(8.0, rx * s_x)
                ny = group.pos().y() + group.header_height + max(8.0, (ry - group.header_height) * s_y)
                node.setPos(nx, ny)
                node.update_connected_wires()

            group.prepareGeometryChange()
            group.setRect(0, 0, new_w, new_h)
            group.update()
            if group.scene() and hasattr(group.scene(), "scene_modified"):
                group.scene().scene_modified.emit()
            if group.scene() and hasattr(group.scene(), "update_loop_bounds"):
                group.scene().update_loop_bounds()
            self.property_changed.emit()

        spin_w.valueChanged.connect(lambda _: on_size_change())
        spin_h.valueChanged.connect(lambda _: on_size_change())
        row_size.addWidget(spin_w)
        row_size.addWidget(spin_h)
        layout.addLayout(row_size)

        # Actions
        btn_fit = QPushButton("📐 Fit to Enclosed Nodes")
        btn_fit.setStyleSheet("background: #334155; color: #f8fafc; padding: 6px; border-radius: 4px;")

        def on_fit():
            group.fit_to_nodes()
            spin_w.setValue(int(group.rect().width()))
            spin_h.setValue(int(group.rect().height()))
            if group.scene() and hasattr(group.scene(), "update_loop_bounds"):
                group.scene().update_loop_bounds()
            self.property_changed.emit()

        btn_fit.clicked.connect(on_fit)
        layout.addWidget(btn_fit)

        btn_del = QPushButton("🗑 Delete Group Frame")
        btn_del.setStyleSheet("background: #7f1d1d; color: white; padding: 6px; border-radius: 4px; font-weight: bold;")

        def on_del():
            if group.scene() and hasattr(group.scene(), "remove_group"):
                group.scene().remove_group(group)
            self._show_empty_state()
            self.property_changed.emit()

        btn_del.clicked.connect(on_del)
        layout.addWidget(btn_del)

        self.content_layout.addWidget(frame)
        self.content_layout.addStretch()

    def _build_action_controls(self, node: ActionNodeItem):
        at = node.properties.get("action_type", node.node_type)

        # 1. Action Type Selector at top of inspector
        type_box = QFrame()
        type_box.setStyleSheet("background: #1e293b; border-radius: 6px; padding: 8px;")
        tb_layout = QVBoxLayout(type_box)
        tb_layout.setSpacing(6)

        lbl_type = QLabel("Action Category / Type")
        lbl_type.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        lbl_type.setStyleSheet("color: #38bdf8;")
        tb_layout.addWidget(lbl_type)

        combo_type = QComboBox()
        actions_list = [
            ("click", "🖱 Mouse Click"),
            ("dblclick", "🖱 Double Click"),
            ("down", "🖱 Mouse Down (Hold)"),
            ("up", "🖱 Mouse Up (Release)"),
            ("move", "🏹 Mouse Move"),
            ("delay", "⏳ Delay Wait"),
            ("type", "🔤 Type Text"),
            ("key_press", "⌨ Key Press (Tap)"),
            ("key_down", "⌨ Key Down (Hold)"),
            ("key_up", "⌨ Key Up (Release)"),
            ("wheel", "📜 Mouse Wheel"),
        ]
        curr_idx = 0
        for idx, (k, label) in enumerate(actions_list):
            combo_type.addItem(label, k)
            if k == at:
                curr_idx = idx

        combo_type.setCurrentIndex(curr_idx)

        def on_type_changed(idx):
            new_key = combo_type.itemData(idx)
            if new_key and new_key != at:
                node.set_action_type(new_key)
                self.set_node(node)
                self.property_changed.emit()

        combo_type.currentIndexChanged.connect(on_type_changed)
        tb_layout.addWidget(combo_type)
        self.content_layout.addWidget(type_box)

        # 2. Specific controls based on action type
        if at in ("click", "dblclick", "down", "up", "move") or at not in ("delay", "type", "key_press", "key_down", "key_up", "wheel"):
            coord_box = QFrame()
            coord_box.setStyleSheet("background: #1e293b; border-radius: 6px; padding: 8px;")
            cb_layout = QVBoxLayout(coord_box)
            cb_layout.setSpacing(8)

            lbl_xy = QLabel("Target Screen Position")
            lbl_xy.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
            lbl_xy.setStyleSheet("color: #e2e8f0;")
            cb_layout.addWidget(lbl_xy)

            row_xy = QHBoxLayout()
            row_xy.addWidget(QLabel("X:"))
            widget_x, edit_x = self._create_param_input(
                node.properties.get("x", 0),
                lambda val: (node.properties.__setitem__("x", val), node.update(), self.property_changed.emit()),
                placeholder="0 or $x",
                tooltip="Target X coordinate or variable (e.g. 500 or $x)",
            )
            row_xy.addWidget(widget_x)

            row_xy.addWidget(QLabel("Y:"))
            widget_y, edit_y = self._create_param_input(
                node.properties.get("y", 0),
                lambda val: (node.properties.__setitem__("y", val), node.update(), self.property_changed.emit()),
                placeholder="0 or $y",
                tooltip="Target Y coordinate or variable (e.g. 300 or $y)",
            )
            row_xy.addWidget(widget_y)
            cb_layout.addLayout(row_xy)

            # Eye dropper button for sampling coordinate on screen!
            btn_dropper = QPushButton("🎯 Sample Coord (Eye Dropper)")
            btn_dropper.setStyleSheet("""
                QPushButton {
                    background-color: #0284c7;
                    color: white;
                    font-weight: 600;
                    padding: 5px;
                    border-radius: 4px;
                }
                QPushButton:hover {
                    background-color: #0369a1;
                }
            """)

            def on_pick_coord():
                parent_win = self.window()
                if parent_win:
                    parent_win.showMinimized()

                dropper = CoordinateEyeDropper(parent=None)

                def on_picked(x, y, hex_col, rgb):
                    edit_x.setText(str(x))
                    edit_y.setText(str(y))
                    node.properties["x"] = x
                    node.properties["y"] = y
                    node.update()
                    self.property_changed.emit()
                    if parent_win:
                        parent_win.showNormal()
                        parent_win.activateWindow()

                dropper.coord_picked.connect(on_picked)
                dropper.rejected.connect(lambda: parent_win.showNormal() if parent_win else None)
                dropper.exec()

            btn_dropper.clicked.connect(on_pick_coord)
            cb_layout.addWidget(btn_dropper)

            # Button selector for click/press actions
            if at in ("click", "dblclick", "down", "up"):
                row_btn = QHBoxLayout()
                row_btn.addWidget(QLabel("Button:"))
                combo_btn = QComboBox()
                combo_btn.addItems(["Left", "Right", "Middle"])
                curr_btn = str(node.properties.get("button", "left")).capitalize()
                idx = combo_btn.findText(curr_btn)
                if idx >= 0:
                    combo_btn.setCurrentIndex(idx)

                def on_btn_changed(txt):
                    node.properties["button"] = txt.lower()
                    node.update()
                    self.property_changed.emit()

                combo_btn.currentTextChanged.connect(on_btn_changed)
                row_btn.addWidget(combo_btn)
                cb_layout.addLayout(row_btn)

                # Click Modifier (None, Shift, Ctrl, Alt, Win)
                row_mod = QHBoxLayout()
                row_mod.addWidget(QLabel("Modifier:"))
                combo_mod = QComboBox()
                combo_mod.addItems(["None", "Shift", "Ctrl", "Alt", "Win"])
                curr_mod = str(node.properties.get("modifier", "None")).capitalize()
                idx_mod = combo_mod.findText(curr_mod)
                if idx_mod >= 0:
                    combo_mod.setCurrentIndex(idx_mod)

                def on_mod_changed(txt):
                    node.properties["modifier"] = txt.lower()
                    node.update()
                    self.property_changed.emit()

                combo_mod.currentTextChanged.connect(on_mod_changed)
                row_mod.addWidget(combo_mod)
                cb_layout.addLayout(row_mod)

            # Move node options: Direct Jump vs. in-between trajectory
            elif at == "move":
                move_opts_box = QFrame()
                move_opts_box.setStyleSheet(
                    "background: #0f172a; border: 1px solid #334155; border-radius: 6px; padding: 8px;"
                )
                mob_layout = QVBoxLayout(move_opts_box)
                mob_layout.setSpacing(6)

                chk_direct = QCheckBox("Direct Jump (Skip in-between movements)")
                chk_direct.setObjectName("DirectJumpCheckbox")
                chk_direct.setStyleSheet("color: #f1f5f9; font-weight: 600; font-size: 11px;")
                chk_direct.setChecked(bool(node.properties.get("direct_jump", True)))

                path_pts = node.properties.get("path_points", [])
                pts_count = len(path_pts)
                if pts_count > 1:
                    lbl_pts = QLabel(f"📍 Recorded Path: {pts_count} trajectory points stored")
                    lbl_pts.setStyleSheet("color: #38bdf8; font-size: 11px;")
                else:
                    lbl_pts = QLabel("📍 Single target destination (no path recorded)")
                    lbl_pts.setStyleSheet("color: #64748b; font-size: 11px;")

                def on_direct_toggled(checked):
                    node.properties["direct_jump"] = bool(checked)
                    node.update()
                    self.property_changed.emit()

                chk_direct.toggled.connect(on_direct_toggled)
                mob_layout.addWidget(chk_direct)
                mob_layout.addWidget(lbl_pts)
                cb_layout.addWidget(move_opts_box)

            self.content_layout.addWidget(coord_box)

        elif at == "delay":
            delay_box = QFrame()
            delay_box.setStyleSheet("background: #1e293b; border-radius: 6px; padding: 8px;")
            db_layout = QVBoxLayout(delay_box)

            lbl_d = QLabel("Wait Duration")
            lbl_d.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
            lbl_d.setStyleSheet("color: #e2e8f0;")
            db_layout.addWidget(lbl_d)

            row_d = QHBoxLayout()
            row_d.addWidget(QLabel("Milliseconds:"))
            widget_dur, edit_dur = self._create_param_input(
                node.properties.get("duration", 500),
                lambda val: (node.properties.__setitem__("duration", val), node.update(), self.property_changed.emit()),
                placeholder="500 or $delay",
                tooltip="Delay in ms or variable (e.g. 500 or $wait)",
            )
            row_d.addWidget(widget_dur)
            db_layout.addLayout(row_d)

            # Quick presets
            preset_row = QHBoxLayout()
            for ms in (100, 250, 500, 1000, 2000):
                p_btn = QPushButton(f"{ms}ms" if ms < 1000 else f"{ms//1000}s")
                p_btn.setStyleSheet("padding: 2px 4px; font-size: 10px; background: #334155; color: #f1f5f9;")
                p_btn.clicked.connect(lambda _, m=ms: edit_dur.setText(str(m)))
                preset_row.addWidget(p_btn)
            db_layout.addLayout(preset_row)

            self.content_layout.addWidget(delay_box)

        elif at == "type":
            type_box = QFrame()
            type_box.setStyleSheet("background: #1e293b; border-radius: 6px; padding: 8px;")
            tb_layout = QVBoxLayout(type_box)

            lbl_t = QLabel("Text to Type")
            lbl_t.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
            lbl_t.setStyleSheet("color: #e2e8f0;")
            tb_layout.addWidget(lbl_t)

            # Spacious multi-line typing field
            txt_edit = QPlainTextEdit(node.properties.get("value", ""))
            txt_edit.setFixedHeight(110)
            txt_edit.setPlaceholderText("Enter the exact text string or phrase to type...")
            txt_edit.setStyleSheet("""
                QPlainTextEdit {
                    background-color: #0f172a;
                    color: #f8fafc;
                    border: 1px solid #475569;
                    border-radius: 4px;
                    padding: 6px;
                    font-family: 'Consolas', monospace;
                    font-size: 12px;
                }
                QPlainTextEdit:focus {
                    border-color: #38bdf8;
                }
            """)

            lbl_len = QLabel(f"Characters: {len(txt_edit.toPlainText())}")
            lbl_len.setStyleSheet("color: #94a3b8; font-size: 10px;")

            def on_txt_changed():
                val = txt_edit.toPlainText()
                node.properties["value"] = val
                lbl_len.setText(f"Characters: {len(val)}")
                node.update()
                self.property_changed.emit()

            txt_edit.textChanged.connect(on_txt_changed)
            tb_layout.addWidget(txt_edit)
            tb_layout.addWidget(lbl_len)

            btn_clear = QPushButton("Clear Text")
            btn_clear.setStyleSheet("background: #334155; color: #f87171; font-size: 10px; padding: 3px;")
            btn_clear.clicked.connect(lambda: txt_edit.clear())
            tb_layout.addWidget(btn_clear)

            self.content_layout.addWidget(type_box)

        elif at in ("key_press", "key_down", "key_up"):
            k_box = QFrame()
            k_box.setStyleSheet("background: #1e293b; border-radius: 6px; padding: 8px;")
            kb_layout = QVBoxLayout(k_box)
            kb_layout.setSpacing(8)

            title_desc = "Key Press (Tap)" if at == "key_press" else ("Key Down (Hold)" if at == "key_down" else "Key Up (Release)")
            lbl_k = QLabel(f"⌨ {title_desc}")
            lbl_k.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
            lbl_k.setStyleSheet("color: #f472b6;")
            kb_layout.addWidget(lbl_k)

            # Common quick-select key pills
            kb_layout.addWidget(QLabel("Quick Pick:"))
            pills_flow = QHBoxLayout()
            pills_flow.setSpacing(4)
            pills_row1 = QHBoxLayout()
            pills_row1.setSpacing(4)
            quick_keys = [
                ("Enter", 0x0D),
                ("Space", 0x20),
                ("Tab", 0x09),
                ("Esc", 0x1B),
                ("Backspace", 0x08),
                ("Delete", 0x2E),
            ]
            quick_keys_row2 = [
                ("Shift", 0x10),
                ("Ctrl", 0x11),
                ("Alt", 0x12),
                ("A", 0x41),
                ("Num 0", 0x60),
                ("F5", 0x74),
            ]

            # Virtual Key spinbox
            row_vk = QHBoxLayout()
            row_vk.addWidget(QLabel("Virtual Key (VK):"))
            spin_vk = QSpinBox()
            spin_vk.setRange(1, 255)
            try:
                vk_val = int(node.properties.get("vk", 13))
            except (ValueError, TypeError):
                vk_val = 13
            spin_vk.setValue(vk_val)
            row_vk.addWidget(spin_vk)

            # Categorized complete keys dropdown (with live physical keyboard capture while open)
            combo_keys = KeyCatalogComboBox()
            combo_keys.setMaxVisibleItems(25)
            combo_keys.setToolTip(
                "Click to show the dropdown, then press any keyboard key (including Windows key, Numpad, Shift/Ctrl/Alt, F1-F24) to select it instantly."
            )
            
            # Populate from complete KEY_CATALOG_GROUPS
            model = combo_keys.model()
            item_row = 0
            for group_name, keys in KEY_CATALOG_GROUPS:
                combo_keys.addItem(f"── {group_name} ──", None)
                if model:
                    item = model.index(item_row, 0)
                    if hasattr(model, "itemFromIndex"):
                        std_item = model.itemFromIndex(item)
                        if std_item:
                            std_item.setEnabled(False)
                            std_item.setForeground(QColor("#38bdf8"))
                item_row += 1
                for kname, vk_code in keys:
                    combo_keys.addItem(f"   {kname} (VK {vk_code})", vk_code)
                    item_row += 1

            # Select matching item
            def _sync_combo_to_vk(code, preferred_name: str = ""):
                idx = combo_keys.find_index_for_vk(code, preferred_name=preferred_name)
                if idx >= 0:
                    combo_keys.blockSignals(True)
                    combo_keys.setCurrentIndex(idx)
                    combo_keys.blockSignals(False)

            _sync_combo_to_vk(vk_val, preferred_name=str(node.properties.get("key", "")))

            def _apply_key(name: str, code: int):
                node.properties["key"] = name
                node.properties["vk"] = code
                spin_vk.blockSignals(True)
                spin_vk.setValue(code)
                spin_vk.blockSignals(False)
                _sync_combo_to_vk(code, preferred_name=name)
                node.update()
                self.property_changed.emit()

            # Build pill buttons
            for kname, vk_code in quick_keys:
                btn = QPushButton(kname)
                btn.setStyleSheet("background: #334155; color: #f1f5f9; font-size: 10px; padding: 2px 5px; border-radius: 3px;")
                btn.clicked.connect(lambda _, n=kname, c=vk_code: _apply_key(n, c))
                pills_row1.addWidget(btn)
            kb_layout.addLayout(pills_row1)

            pills_row2 = QHBoxLayout()
            pills_row2.setSpacing(4)
            for kname, vk_code in quick_keys_row2:
                btn = QPushButton(kname)
                btn.setStyleSheet("background: #334155; color: #f1f5f9; font-size: 10px; padding: 2px 5px; border-radius: 3px;")
                btn.clicked.connect(lambda _, n=kname, c=vk_code: _apply_key(n, c))
                pills_row2.addWidget(btn)
            kb_layout.addLayout(pills_row2)

            def on_key_preset(idx):
                code = combo_keys.itemData(idx)
                if code is not None:
                    raw_text = combo_keys.itemText(idx).strip()
                    clean_name = raw_text.split(" (")[0].strip()
                    _apply_key(clean_name, code)

            combo_keys.currentIndexChanged.connect(on_key_preset)
            combo_keys.unlisted_vk_captured.connect(lambda code: _apply_key(get_name_for_vk(code), code))
            kb_layout.addWidget(QLabel("Full Key Catalog (All Keys & Numpad):"))
            kb_layout.addWidget(combo_keys)
            lbl_capture_hint = QLabel("Tip: Open dropdown and press any key (e.g. Win key → VK 91) to auto-select.")
            lbl_capture_hint.setWordWrap(True)
            lbl_capture_hint.setStyleSheet("color: #94a3b8; font-size: 10px;")
            kb_layout.addWidget(lbl_capture_hint)

            def on_vk_change(v):
                c_name = get_name_for_vk(v)
                _apply_key(c_name, v)

            spin_vk.valueChanged.connect(on_vk_change)
            kb_layout.addLayout(row_vk)

            if at == "key_down":
                hold_sep = QFrame()
                hold_sep.setFrameShape(QFrame.Shape.HLine)
                hold_sep.setStyleSheet("color: #334155; margin-top: 4px; margin-bottom: 4px;")
                kb_layout.addWidget(hold_sep)

                row_dur = QHBoxLayout()
                row_dur.addWidget(QLabel("Hold Duration (ms):"))
                spin_dur = QSpinBox()
                spin_dur.setRange(0, 3600000)
                spin_dur.setSingleStep(250)
                spin_dur.setSpecialValueText("0 (Until Release)")
                try:
                    dur_val = int(node.properties.get("hold_duration", 0))
                except (ValueError, TypeError):
                    dur_val = 0
                spin_dur.setValue(dur_val)
                spin_dur.setToolTip("Duration to hold the key in milliseconds. 0 keeps key held until a Key Up node or macro stop.")

                def on_dur_changed(v):
                    node.properties["hold_duration"] = v
                    node.update()
                    self.property_changed.emit()

                spin_dur.valueChanged.connect(on_dur_changed)
                row_dur.addWidget(spin_dur)
                kb_layout.addLayout(row_dur)

                chk_repeat = QCheckBox("Auto-repeat (typematic pulses every 45ms)")
                chk_repeat.setChecked(bool(node.properties.get("auto_repeat", True)))
                chk_repeat.setToolTip("Continuously sends key down pulses every 45ms while held, simulating physical keyboard typematic repeating (useful for games like Chrome Dino or continuous movement).\n\nWhen Hold Duration is 0 (Until Release), pulses continue in the background until a Key Up (Release) node is reached or playback stops.")

                def on_rep_toggled(chk):
                    node.properties["auto_repeat"] = chk
                    node.update()
                    self.property_changed.emit()

                chk_repeat.toggled.connect(on_rep_toggled)
                kb_layout.addWidget(chk_repeat)

            self.content_layout.addWidget(k_box)

        elif at == "wheel":
            w_box = QFrame()
            w_box.setStyleSheet("background: #1e293b; border-radius: 6px; padding: 10px;")
            wb_layout = QVBoxLayout(w_box)
            wb_layout.setSpacing(8)

            lbl_w = QLabel("Mouse Wheel Scroll")
            lbl_w.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
            lbl_w.setStyleSheet("color: #6366f1;")
            wb_layout.addWidget(lbl_w)

            # Target Position Option
            has_pos = ("x" in node.properties and "y" in node.properties)
            chk_pos = QCheckBox("Target Specific Screen Position")
            chk_pos.setChecked(has_pos)
            chk_pos.setStyleSheet("color: #cbd5e1; font-size: 11px; font-weight: 600;")
            wb_layout.addWidget(chk_pos)

            pos_container = QWidget()
            pos_layout = QVBoxLayout(pos_container)
            pos_layout.setContentsMargins(0, 0, 0, 0)
            pos_layout.setSpacing(6)

            row_xy = QHBoxLayout()
            row_xy.addWidget(QLabel("X:"))
            widget_x, edit_x = self._create_param_input(
                node.properties.get("x", 500),
                lambda val: (node.properties.__setitem__("x", val) if chk_pos.isChecked() else None, node.update(), self.property_changed.emit()),
                placeholder="500 or $x",
                tooltip="Target X coordinate or variable",
            )
            row_xy.addWidget(widget_x)

            row_xy.addWidget(QLabel("Y:"))
            widget_y, edit_y = self._create_param_input(
                node.properties.get("y", 500),
                lambda val: (node.properties.__setitem__("y", val) if chk_pos.isChecked() else None, node.update(), self.property_changed.emit()),
                placeholder="500 or $y",
                tooltip="Target Y coordinate or variable",
            )
            row_xy.addWidget(widget_y)
            pos_layout.addLayout(row_xy)

            btn_dropper = QPushButton("🎯 Sample Coord (Eye Dropper)")
            btn_dropper.setStyleSheet("""
                QPushButton {
                    background-color: #0284c7;
                    color: white;
                    font-weight: 600;
                    padding: 4px;
                    border-radius: 4px;
                }
                QPushButton:hover {
                    background-color: #0369a1;
                }
            """)

            def on_pick_coord():
                parent_win = self.window()
                if parent_win:
                    parent_win.showMinimized()
                dropper = CoordinateEyeDropper(parent=None)

                def on_picked(x, y, hex_col, rgb):
                    edit_x.setText(str(x))
                    edit_y.setText(str(y))
                    node.properties["x"] = x
                    node.properties["y"] = y
                    node.update()
                    self.property_changed.emit()
                    if parent_win:
                        parent_win.showNormal()
                        parent_win.activateWindow()

                dropper.coord_picked.connect(on_picked)
                dropper.rejected.connect(lambda: parent_win.showNormal() if parent_win else None)
                dropper.exec()

            btn_dropper.clicked.connect(on_pick_coord)
            pos_layout.addWidget(btn_dropper)
            wb_layout.addWidget(pos_container)

            pos_container.setVisible(has_pos)

            def on_toggle_pos(checked):
                pos_container.setVisible(checked)
                if checked:
                    val_x = edit_x.text().strip()
                    try:
                        node.properties["x"] = int(val_x)
                    except (ValueError, TypeError):
                        node.properties["x"] = val_x
                    val_y = edit_y.text().strip()
                    try:
                        node.properties["y"] = int(val_y)
                    except (ValueError, TypeError):
                        node.properties["y"] = val_y
                else:
                    node.properties.pop("x", None)
                    node.properties.pop("y", None)
                node.update()
                self.property_changed.emit()

            chk_pos.toggled.connect(on_toggle_pos)

            # Scroll Direction & Notches
            raw_dy = node.properties.get("deltaY", -120)
            try:
                cur_dy = int(raw_dy)
            except (ValueError, TypeError):
                cur_dy = -120
            is_up = cur_dy >= 0
            cur_notches = max(1, abs(cur_dy) // 120)

            row_dir = QHBoxLayout()
            row_dir.addWidget(QLabel("Scroll Direction:"))
            combo_dir = QComboBox()
            combo_dir.addItems(["▼ Scroll Down", "▲ Scroll Up"])
            combo_dir.setCurrentIndex(1 if is_up else 0)
            row_dir.addWidget(combo_dir)
            wb_layout.addLayout(row_dir)

            row_notches = QHBoxLayout()
            row_notches.addWidget(QLabel("Clicks / Notches:"))
            spin_notches = QSpinBox()
            spin_notches.setRange(1, 100)
            spin_notches.setValue(cur_notches)
            row_notches.addWidget(spin_notches)
            wb_layout.addLayout(row_notches)

            # Quick presets
            btn_row = QHBoxLayout()
            b_down1 = QPushButton("▼ Down 1")
            b_down3 = QPushButton("▼ Down 3")
            b_down5 = QPushButton("▼ Down 5")
            b_up1 = QPushButton("▲ Up 1")
            b_up3 = QPushButton("▲ Up 3")
            btn_row.addWidget(b_down1)
            btn_row.addWidget(b_down3)
            btn_row.addWidget(b_down5)
            btn_row.addWidget(b_up1)
            btn_row.addWidget(b_up3)
            wb_layout.addLayout(btn_row)

            def update_delta_from_ui():
                direction = 1 if combo_dir.currentIndex() == 1 else -1
                notches = spin_notches.value()
                dy = direction * notches * 120
                node.properties["deltaY"] = dy
                node.update()
                self.property_changed.emit()

            combo_dir.currentIndexChanged.connect(lambda _: update_delta_from_ui())
            spin_notches.valueChanged.connect(lambda _: update_delta_from_ui())

            def apply_preset(direction_idx, notches_val):
                combo_dir.setCurrentIndex(direction_idx)
                spin_notches.setValue(notches_val)
                update_delta_from_ui()

            b_down1.clicked.connect(lambda: apply_preset(0, 1))
            b_down3.clicked.connect(lambda: apply_preset(0, 3))
            b_down5.clicked.connect(lambda: apply_preset(0, 5))
            b_up1.clicked.connect(lambda: apply_preset(1, 1))
            b_up3.clicked.connect(lambda: apply_preset(1, 3))

            self.content_layout.addWidget(w_box)

    def _build_if_controls(self, node: IfConditionNodeItem):
        box = QFrame()
        box.setStyleSheet("background: #1e293b; border-radius: 6px; padding: 10px;")
        layout = QVBoxLayout(box)
        layout.setSpacing(8)

        lbl = QLabel("If / Condition Evaluation")
        lbl.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        lbl.setStyleSheet("color: #f59e0b;")
        layout.addWidget(lbl)

        # Variable A
        layout.addWidget(QLabel("Variable A (e.g. $count):"))
        widget_a, edit_a = self._create_param_input(
            node.properties.get("var_a", "$count"),
            lambda val: (node.properties.__setitem__("var_a", str(val)), node.update(), self.property_changed.emit()),
            placeholder="$variable or value",
            tooltip="First variable or operand to compare (e.g. $count, $i, $y)",
        )
        layout.addWidget(widget_a)

        # Operator
        layout.addWidget(QLabel("Comparison Operator:"))
        combo_op = QComboBox()
        ops = [
            "== (Equal)",
            "!= (Not Equal)",
            "> (Greater Than)",
            "< (Less Than)",
            ">= (Greater or Equal)",
            "<= (Less or Equal)",
            "contains (Text Contains)",
            "is empty",
        ]
        combo_op.addItems(ops)
        curr_op = node.properties.get("operator", "==")
        for i, o in enumerate(ops):
            if o.startswith(curr_op + " ") or o == curr_op:
                combo_op.setCurrentIndex(i)
                break

        def on_op_change(txt):
            raw_op = txt.split(" ")[0]
            node.properties["operator"] = raw_op
            node.update()
            self.property_changed.emit()

        combo_op.currentTextChanged.connect(on_op_change)
        layout.addWidget(combo_op)

        # Value B
        layout.addWidget(QLabel("Value B:"))
        widget_b, edit_b = self._create_param_input(
            node.properties.get("val_b", "5"),
            lambda val: (node.properties.__setitem__("val_b", str(val)), node.update(), self.property_changed.emit()),
            placeholder="5 or $target",
            tooltip="Second value or variable to compare against",
        )
        layout.addWidget(widget_b)

        info = QLabel("Routes flow to 'True' if condition matches, else 'False'.")
        info.setStyleSheet("color: #94a3b8; font-size: 10px;")
        info.setWordWrap(True)
        layout.addWidget(info)

        self.content_layout.addWidget(box)

    def _build_compare_controls(self, node: CompareNodeItem):
        box = QFrame()
        box.setStyleSheet("background: #1e293b; border-radius: 6px; padding: 10px;")
        layout = QVBoxLayout(box)
        layout.setSpacing(8)

        lbl = QLabel("⚖ Multi-Condition Logic Gate (AND / OR)")
        lbl.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        lbl.setStyleSheet("color: #a78bfa;")
        layout.addWidget(lbl)

        # Condition A Frame
        box_a = QFrame()
        box_a.setStyleSheet("background: #0f172a; border-radius: 4px; padding: 6px;")
        lay_a = QVBoxLayout(box_a)
        lay_a.setSpacing(6)

        lbl_a = QLabel("Condition 1:")
        lbl_a.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        lbl_a.setStyleSheet("color: #38bdf8;")
        lay_a.addWidget(lbl_a)

        lay_a.addWidget(QLabel("Variable A (e.g. $val1):"))
        widget_a, _ = self._create_param_input(
            node.properties.get("var_a", "$val1"),
            lambda val: (node.properties.__setitem__("var_a", str(val)), node.update(), self.property_changed.emit()),
            placeholder="$variable or value",
            tooltip="First variable or operand of Condition 1",
        )
        lay_a.addWidget(widget_a)

        lay_a.addWidget(QLabel("Operator:"))
        combo_op_a = QComboBox()
        ops = ["== (Equal)", "!= (Not Equal)", "> (Greater Than)", "< (Less Than)", ">= (Greater or Equal)", "<= (Less or Equal)", "contains", "is empty"]
        combo_op_a.addItems(ops)
        curr_op_a = node.properties.get("op_a", "==")
        for i, o in enumerate(ops):
            if o.startswith(curr_op_a + " ") or o == curr_op_a:
                combo_op_a.setCurrentIndex(i)
                break
        combo_op_a.currentTextChanged.connect(lambda txt: (
            node.properties.__setitem__("op_a", txt.split(" ")[0]),
            node.update(),
            self.property_changed.emit()
        ))
        lay_a.addWidget(combo_op_a)

        lay_a.addWidget(QLabel("Value A:"))
        widget_val_a, _ = self._create_param_input(
            node.properties.get("val_a", "1"),
            lambda val: (node.properties.__setitem__("val_a", str(val)), node.update(), self.property_changed.emit()),
            placeholder="1 or $target",
            tooltip="Second operand of Condition 1",
        )
        lay_a.addWidget(widget_val_a)
        layout.addWidget(box_a)

        # Logic Gate Selector (AND / OR)
        layout.addWidget(QLabel("Logic Relationship:"))
        combo_gate = QComboBox()
        combo_gate.addItems(["OR (At least one condition matches)", "AND (Both conditions must match)"])
        if node.properties.get("logic_gate", "OR") == "AND":
            combo_gate.setCurrentIndex(1)
        else:
            combo_gate.setCurrentIndex(0)

        def on_gate_change(idx):
            node.properties["logic_gate"] = "AND" if idx == 1 else "OR"
            node.update()
            self.property_changed.emit()

        combo_gate.currentIndexChanged.connect(on_gate_change)
        layout.addWidget(combo_gate)

        # Condition B Frame
        box_b = QFrame()
        box_b.setStyleSheet("background: #0f172a; border-radius: 4px; padding: 6px;")
        lay_b = QVBoxLayout(box_b)
        lay_b.setSpacing(6)

        chk_enable_b = QCheckBox("Enable Condition 2")
        chk_enable_b.setChecked(bool(node.properties.get("enable_cond_b", True)))
        chk_enable_b.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        chk_enable_b.setStyleSheet("color: #38bdf8;")
        lay_b.addWidget(chk_enable_b)

        widget_b_container = QWidget()
        lay_b_sub = QVBoxLayout(widget_b_container)
        lay_b_sub.setContentsMargins(0, 0, 0, 0)
        lay_b_sub.setSpacing(6)

        lay_b_sub.addWidget(QLabel("Variable B (e.g. $val2):"))
        widget_b, _ = self._create_param_input(
            node.properties.get("var_b", "$val2"),
            lambda val: (node.properties.__setitem__("var_b", str(val)), node.update(), self.property_changed.emit()),
            placeholder="$variable or value",
            tooltip="First operand of Condition 2",
        )
        lay_b_sub.addWidget(widget_b)

        lay_b_sub.addWidget(QLabel("Operator B:"))
        combo_op_b = QComboBox()
        combo_op_b.addItems(ops)
        curr_op_b = node.properties.get("op_b", "==")
        for i, o in enumerate(ops):
            if o.startswith(curr_op_b + " ") or o == curr_op_b:
                combo_op_b.setCurrentIndex(i)
                break
        combo_op_b.currentTextChanged.connect(lambda txt: (
            node.properties.__setitem__("op_b", txt.split(" ")[0]),
            node.update(),
            self.property_changed.emit()
        ))
        lay_b_sub.addWidget(combo_op_b)

        lay_b_sub.addWidget(QLabel("Value B:"))
        widget_val_b, _ = self._create_param_input(
            node.properties.get("val_b", "1"),
            lambda val: (node.properties.__setitem__("val_b", str(val)), node.update(), self.property_changed.emit()),
            placeholder="1 or $target2",
            tooltip="Second operand of Condition 2",
        )
        lay_b_sub.addWidget(widget_val_b)
        lay_b.addWidget(widget_b_container)

        widget_b_container.setVisible(chk_enable_b.isChecked())

        def on_toggle_b(checked):
            node.properties["enable_cond_b"] = checked
            widget_b_container.setVisible(checked)
            node.update()
            self.property_changed.emit()

        chk_enable_b.toggled.connect(on_toggle_b)
        layout.addWidget(box_b)

        info = QLabel("Evaluates Condition 1 and/or Condition 2. Routes to '✓ True →' if condition matches, else '✗ False →'.")
        info.setStyleSheet("color: #94a3b8; font-size: 10px;")
        info.setWordWrap(True)
        layout.addWidget(info)

        self.content_layout.addWidget(box)

    def _build_timer_controls(self, node: TimerNodeItem):
        box = QFrame()
        box.setStyleSheet("background: #1e293b; border-radius: 6px; padding: 10px;")
        layout = QVBoxLayout(box)
        layout.setSpacing(8)

        lbl = QLabel("⏱️ Non-Blocking Timer & Cooldown")
        lbl.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        lbl.setStyleSheet("color: #14b8a6;")
        layout.addWidget(lbl)

        # Timer Name
        layout.addWidget(QLabel("Timer Identifier Name:"))
        edit_tname = QLineEdit(node.properties.get("timer_name", "timer_1"))
        edit_tname.setPlaceholderText("e.g. cooldown_ability, timer_boss")
        edit_tname.textChanged.connect(lambda txt: (
            node.properties.__setitem__("timer_name", txt.strip()),
            node.update(),
            self.property_changed.emit()
        ))
        layout.addWidget(edit_tname)

        # Timer Mode
        layout.addWidget(QLabel("Operating Mode:"))
        combo_mode = QComboBox()
        modes = [
            ("Check Cooldown / Elapsed Threshold", "check"),
            ("Reset Timer (Restart at 0s)", "reset"),
            ("Read Elapsed Time into Variable", "read"),
        ]
        for title, key in modes:
            combo_mode.addItem(title, key)

        curr_mode = node.properties.get("mode", "check")
        for i, (_, key) in enumerate(modes):
            if key == curr_mode:
                combo_mode.setCurrentIndex(i)
                break
        layout.addWidget(combo_mode)

        # Dynamic containers for mode-specific options
        check_container = QWidget()
        lay_check = QVBoxLayout(check_container)
        lay_check.setContentsMargins(0, 0, 0, 0)
        lay_check.setSpacing(6)

        lay_check.addWidget(QLabel("Threshold Duration (ms):"))
        widget_thresh, _ = self._create_param_input(
            node.properties.get("threshold_ms", 3000),
            lambda val: (node.properties.__setitem__("threshold_ms", val), node.update(), self.property_changed.emit()),
            placeholder="3000 or $cooldown",
            tooltip="Cooldown duration in milliseconds to test against (e.g. 1000 = 1 sec, 5000 = 5 sec)",
        )
        lay_check.addWidget(widget_thresh)

        chk_reset = QCheckBox("Auto-Reset timer on elapsed")
        chk_reset.setChecked(bool(node.properties.get("auto_reset", True)))
        chk_reset.setToolTip("Automatically restarts the timer at 0 when the elapsed threshold is met so the next cycle can begin.")
        chk_reset.toggled.connect(lambda chk: (
            node.properties.__setitem__("auto_reset", chk),
            node.update(),
            self.property_changed.emit()
        ))
        lay_check.addWidget(chk_reset)

        lbl_check_hint = QLabel("⚡ Non-blocking: If elapsed time >= threshold, routes to '⏱ Elapsed →' (and resets if enabled). Otherwise immediately continues down '⏳ Waiting →' without pausing or stalling playback!")
        lbl_check_hint.setStyleSheet("color: #38bdf8; font-size: 10px;")
        lbl_check_hint.setWordWrap(True)
        lay_check.addWidget(lbl_check_hint)
        layout.addWidget(check_container)

        read_container = QWidget()
        lay_read = QVBoxLayout(read_container)
        lay_read.setContentsMargins(0, 0, 0, 0)
        lay_read.setSpacing(6)

        lay_read.addWidget(QLabel("Store Elapsed Milliseconds Into Variable:"))
        edit_var = QLineEdit(node.properties.get("var_name", "elapsed_ms"))
        edit_var.setPlaceholderText("e.g. elapsed_ms, boss_dt")
        edit_var.textChanged.connect(lambda txt: (
            node.properties.__setitem__("var_name", txt.strip()),
            node.update(),
            self.property_changed.emit()
        ))
        lay_read.addWidget(edit_var)

        lbl_read_hint = QLabel("Reads current elapsed milliseconds into variable (e.g. $elapsed_ms) and continues flow down 'Out →'.")
        lbl_read_hint.setStyleSheet("color: #94a3b8; font-size: 10px;")
        lbl_read_hint.setWordWrap(True)
        lay_read.addWidget(lbl_read_hint)
        layout.addWidget(read_container)

        reset_container = QWidget()
        lay_rst = QVBoxLayout(reset_container)
        lay_rst.setContentsMargins(0, 0, 0, 0)
        lbl_rst_hint = QLabel("Restarts this timer at current timestamp (0s) and continues down 'Out →'.")
        lbl_rst_hint.setStyleSheet("color: #94a3b8; font-size: 10px;")
        lbl_rst_hint.setWordWrap(True)
        lay_rst.addWidget(lbl_rst_hint)
        layout.addWidget(reset_container)

        def update_mode_visibility(m):
            check_container.setVisible(m == "check")
            read_container.setVisible(m == "read")
            reset_container.setVisible(m == "reset")

        update_mode_visibility(curr_mode)

        def on_mode_changed(idx):
            selected_mode = combo_mode.itemData(idx)
            node.properties["mode"] = selected_mode
            update_mode_visibility(selected_mode)
            node.update()
            self.property_changed.emit()

        combo_mode.currentIndexChanged.connect(on_mode_changed)

        self.content_layout.addWidget(box)

    def _build_math_controls(self, node: MathNodeItem):
        box = QFrame()
        box.setStyleSheet("background: #1e293b; border-radius: 6px; padding: 10px;")
        layout = QVBoxLayout(box)
        layout.setSpacing(8)

        lbl = QLabel("Math & Variable Assignment")
        lbl.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        lbl.setStyleSheet("color: #14b8a6;")
        layout.addWidget(lbl)

        # Variable Name
        layout.addWidget(QLabel("Variable Name:"))
        edit_var = QLineEdit(node.properties.get("var_name", "count"))

        def on_var_change(txt):
            clean_name = txt.lstrip("$").strip()
            node.properties["var_name"] = clean_name
            if clean_name:
                sc = getattr(self, "node_scene", None) or getattr(self, "scene", None)
                if sc and hasattr(sc, "register_custom_variable"):
                    sc.register_custom_variable(f"${clean_name}")
            node.update()
            self.property_changed.emit()

        edit_var.textChanged.connect(on_var_change)
        layout.addWidget(edit_var)

        # Operation
        layout.addWidget(QLabel("Operation:"))
        combo_op = QComboBox()
        combo_op.addItems([
            "Increment (+1)",
            "Decrement (-1)",
            "Set Value (=)",
            "Add (+ Value)",
            "Subtract (- Value)",
            "Multiply (* Value)",
            "Random Number (Min..Max)",
        ])
        curr_op = node.properties.get("operation", "increment")
        op_map = {
            "increment": 0, "decrement": 1, "set": 2, "add": 3,
            "subtract": 4, "multiply": 5, "random": 6,
        }
        combo_op.setCurrentIndex(op_map.get(curr_op, 0))

        # Value container
        val_box = QWidget()
        val_layout = QVBoxLayout(val_box)
        val_layout.setContentsMargins(0, 0, 0, 0)
        lbl_v = QLabel("Value:")
        widget_val, edit_val = self._create_param_input(
            node.properties.get("value", "1"),
            lambda val: (node.properties.__setitem__("value", str(val)), node.update(), self.property_changed.emit()),
            placeholder="1 or $step",
            tooltip="Numeric value or variable to assign/calculate",
        )
        val_layout.addWidget(lbl_v)
        val_layout.addWidget(widget_val)

        # Random container
        rand_box = QWidget()
        rand_layout = QHBoxLayout(rand_box)
        rand_layout.setContentsMargins(0, 0, 0, 0)
        spin_min = QSpinBox()
        spin_min.setRange(-100000, 100000)
        try:
            min_v = int(node.properties.get("min_val", 100))
        except (ValueError, TypeError):
            min_v = 100
        spin_min.setValue(min_v)
        spin_max = QSpinBox()
        spin_max.setRange(-100000, 100000)
        try:
            max_v = int(node.properties.get("max_val", 1000))
        except (ValueError, TypeError):
            max_v = 1000
        spin_max.setValue(max_v)
        rand_layout.addWidget(QLabel("Min:"))
        rand_layout.addWidget(spin_min)
        rand_layout.addWidget(QLabel("Max:"))
        rand_layout.addWidget(spin_max)

        def update_visibility(idx):
            val_box.setVisible(idx in (2, 3, 4, 5))
            rand_box.setVisible(idx == 6)

        update_visibility(combo_op.currentIndex())

        def on_op_selected(idx):
            keys = ["increment", "decrement", "set", "add", "subtract", "multiply", "random"]
            node.properties["operation"] = keys[idx]
            update_visibility(idx)
            node.update()
            self.property_changed.emit()

        combo_op.currentIndexChanged.connect(on_op_selected)
        layout.addWidget(combo_op)
        layout.addWidget(val_box)
        layout.addWidget(rand_box)

        spin_min.valueChanged.connect(lambda v: (node.properties.update({"min_val": v}), node.update(), self.property_changed.emit()))
        spin_max.valueChanged.connect(lambda v: (node.properties.update({"max_val": v}), node.update(), self.property_changed.emit()))

        self.content_layout.addWidget(box)

    def _build_pixel_color_controls(self, node: PixelColorNodeItem):
        box = QFrame()
        box.setStyleSheet("background: #1e293b; border-radius: 6px; padding: 10px;")
        layout = QVBoxLayout(box)
        layout.setSpacing(8)

        lbl = QLabel("Pixel Color Verification")
        lbl.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        lbl.setStyleSheet("color: #d946ef;")
        layout.addWidget(lbl)

        # Region vs Single Coord Toggle
        is_region = bool(node.properties.get("use_region", False))
        chk_region = QCheckBox("Search in Bounding Box (Wider Region)")
        chk_region.setChecked(is_region)
        chk_region.setStyleSheet("color: #f472b6; font-weight: bold; font-size: 11px;")
        layout.addWidget(chk_region)

        # 1. Single Coordinate Container
        coord_container = QWidget()
        coord_layout = QVBoxLayout(coord_container)
        coord_layout.setContentsMargins(0, 0, 0, 0)
        coord_layout.setSpacing(6)

        row_xy = QHBoxLayout()
        row_xy.addWidget(QLabel("X:"))
        widget_x, edit_x = self._create_param_input(
            node.properties.get("x", 0),
            lambda val: (node.properties.__setitem__("x", val), node.update(), self.property_changed.emit()),
            placeholder="0 or $x",
            tooltip="Target screen pixel X coordinate or variable (e.g. 500 or $x)",
        )
        row_xy.addWidget(widget_x)

        row_xy.addWidget(QLabel("Y:"))
        widget_y, edit_y = self._create_param_input(
            node.properties.get("y", 0),
            lambda val: (node.properties.__setitem__("y", val), node.update(), self.property_changed.emit()),
            placeholder="0 or $y",
            tooltip="Target screen pixel Y coordinate or variable (e.g. 300 or $y)",
        )
        row_xy.addWidget(widget_y)
        coord_layout.addLayout(row_xy)

        btn_sample = QPushButton("🎯 Pick Color & Coord (Eye Dropper)")
        btn_sample.setStyleSheet("""
            QPushButton {
                background-color: #d946ef;
                color: white;
                font-weight: bold;
                padding: 6px;
                border-radius: 4px;
            }
            QPushButton:hover {
                background-color: #c026d3;
            }
        """)
        coord_layout.addWidget(btn_sample)
        layout.addWidget(coord_container)

        # 2. Bounding Box Region Container
        region_container = QWidget()
        reg_layout = QVBoxLayout(region_container)
        reg_layout.setContentsMargins(0, 0, 0, 0)
        reg_layout.setSpacing(6)

        row_reg_xy = QHBoxLayout()
        row_reg_xy.addWidget(QLabel("Top-Left X:"))
        widget_rx, edit_rx = self._create_param_input(
            node.properties.get("region_x", node.properties.get("x", 500)),
            lambda val: (
                node.properties.__setitem__("region_x", val),
                node.update(),
                self._update_region_overlay(node),
                self.property_changed.emit(),
            ),
            placeholder="500 or $rx",
            tooltip="Bounding box top-left X coordinate or variable",
        )
        row_reg_xy.addWidget(widget_rx)

        row_reg_xy.addWidget(QLabel("Y:"))
        widget_ry, edit_ry = self._create_param_input(
            node.properties.get("region_y", node.properties.get("y", 300)),
            lambda val: (
                node.properties.__setitem__("region_y", val),
                node.update(),
                self._update_region_overlay(node),
                self.property_changed.emit(),
            ),
            placeholder="300 or $ry",
            tooltip="Bounding box top-left Y coordinate or variable",
        )
        row_reg_xy.addWidget(widget_ry)
        reg_layout.addLayout(row_reg_xy)

        row_reg_wh = QHBoxLayout()
        row_reg_wh.addWidget(QLabel("Width (W):"))
        widget_rw, edit_rw = self._create_param_input(
            node.properties.get("region_w", 100),
            lambda val: (
                node.properties.__setitem__("region_w", val),
                node.update(),
                self._update_region_overlay(node),
                self.property_changed.emit(),
            ),
            placeholder="100 or $rw",
            tooltip="Bounding box search width in pixels",
        )
        row_reg_wh.addWidget(widget_rw)

        row_reg_wh.addWidget(QLabel("Height (H):"))
        widget_rh, edit_rh = self._create_param_input(
            node.properties.get("region_h", 100),
            lambda val: (
                node.properties.__setitem__("region_h", val),
                node.update(),
                self._update_region_overlay(node),
                self.property_changed.emit(),
            ),
            placeholder="100 or $rh",
            tooltip="Bounding box search height in pixels",
        )
        row_reg_wh.addWidget(widget_rh)
        reg_layout.addLayout(row_reg_wh)

        # Cache editors so on-screen drag resizing updates inspector inputs live
        self.edit_rx = edit_rx
        self.edit_ry = edit_ry
        self.edit_rw = edit_rw
        self.edit_rh = edit_rh

        row_reg_btns = QHBoxLayout()
        btn_drag_box = QPushButton("📐 Drag Bounding Box on Screen")
        btn_drag_box.setStyleSheet("""
            QPushButton {
                background-color: #8b5cf6;
                color: white;
                font-weight: bold;
                padding: 6px;
                border-radius: 4px;
            }
            QPushButton:hover {
                background-color: #7c3aed;
            }
        """)
        row_reg_btns.addWidget(btn_drag_box, 1)

        btn_pick_col_only = QPushButton("🎯 Pick Color")
        btn_pick_col_only.setStyleSheet("background-color: #334155; color: white; padding: 6px; border-radius: 4px;")
        btn_pick_col_only.setToolTip("Sample target color from anywhere on screen")
        row_reg_btns.addWidget(btn_pick_col_only)
        reg_layout.addLayout(row_reg_btns)

        lbl_reg_tip = QLabel("💡 Searches the entire bounding box. If color is found, routes to Match → and saves found pixel coordinates to $pixel_x and $pixel_y.")
        lbl_reg_tip.setStyleSheet("color: #94a3b8; font-size: 10px;")
        lbl_reg_tip.setWordWrap(True)
        reg_layout.addWidget(lbl_reg_tip)

        layout.addWidget(region_container)

        # Toggle visibility between single coordinate and region
        coord_container.setVisible(not is_region)
        region_container.setVisible(is_region)

        def on_region_toggle(checked):
            node.properties["use_region"] = checked
            coord_container.setVisible(not checked)
            region_container.setVisible(checked)
            node.update()
            self._update_region_overlay(node)
            self.property_changed.emit()

        chk_region.toggled.connect(on_region_toggle)

        # Color row: swatch + hex edit
        row_col = QHBoxLayout()
        swatch_lbl = QLabel()
        swatch_lbl.setFixedSize(28, 24)
        curr_hex = node.properties.get("color", "#38BDF8")
        swatch_lbl.setStyleSheet(f"background-color: {curr_hex}; border: 1px solid #ffffff; border-radius: 4px;")
        row_col.addWidget(swatch_lbl)

        edit_hex = QLineEdit(curr_hex)
        row_col.addWidget(edit_hex)

        def update_color(h_str):
            node.properties["color"] = h_str
            swatch_lbl.setStyleSheet(f"background-color: {h_str}; border: 1px solid #ffffff; border-radius: 4px;")
            node.update()
            self._update_region_overlay(node)
            self.property_changed.emit()

        edit_hex.textChanged.connect(update_color)

        btn_pick_dlg = QPushButton("Palette...")
        btn_pick_dlg.setStyleSheet("padding: 3px 6px; font-size: 11px;")

        def on_open_palette():
            col = QColorDialog.getColor(QColor(node.properties.get("color", "#FFFFFF")), self)
            if col.isValid():
                edit_hex.setText(col.name().upper())

        btn_pick_dlg.clicked.connect(on_open_palette)
        row_col.addWidget(btn_pick_dlg)
        layout.addLayout(row_col)

        def on_sample():
            parent_win = self.window()
            if parent_win:
                parent_win.showMinimized()

            dropper = CoordinateEyeDropper(parent=None)

            def on_picked(x, y, hex_col, rgb):
                edit_x.setText(str(x))
                edit_y.setText(str(y))
                edit_hex.setText(hex_col)
                node.properties["x"] = x
                node.properties["y"] = y
                node.properties["color"] = hex_col
                swatch_lbl.setStyleSheet(f"background-color: {hex_col}; border: 1px solid #ffffff; border-radius: 4px;")
                node.update()
                self._update_region_overlay(node)
                self.property_changed.emit()
                if parent_win:
                    parent_win.showNormal()
                    parent_win.activateWindow()

            dropper.coord_picked.connect(on_picked)
            dropper.rejected.connect(lambda: (parent_win.showNormal(), parent_win.activateWindow()) if parent_win else None)
            dropper.exec()

        btn_sample.clicked.connect(on_sample)

        def on_pick_only_color():
            parent_win = self.window()
            if parent_win:
                parent_win.showMinimized()

            dropper = CoordinateEyeDropper(parent=None)

            def on_col_picked(x, y, hex_col, rgb):
                edit_hex.setText(hex_col)
                node.properties["color"] = hex_col
                swatch_lbl.setStyleSheet(f"background-color: {hex_col}; border: 1px solid #ffffff; border-radius: 4px;")
                node.update()
                self._update_region_overlay(node)
                self.property_changed.emit()
                if parent_win:
                    parent_win.showNormal()
                    parent_win.activateWindow()

            dropper.coord_picked.connect(on_col_picked)
            dropper.rejected.connect(lambda: (parent_win.showNormal(), parent_win.activateWindow()) if parent_win else None)
            dropper.exec()

        btn_pick_col_only.clicked.connect(on_pick_only_color)

        def on_drag_box():
            parent_win = self.window()
            if parent_win:
                parent_win.hide()

            self.region_overlay.hide_overlay()
            snipper = ScreenSnipper(parent=None)

            def on_box_captured(x, y, w, h):
                edit_rx.setText(str(x))
                edit_ry.setText(str(y))
                edit_rw.setText(str(w))
                edit_rh.setText(str(h))
                node.properties["region_x"] = x
                node.properties["region_y"] = y
                node.properties["region_w"] = w
                node.properties["region_h"] = h
                c_hex = getattr(snipper, "last_sampled_color", None)
                if not c_hex and hasattr(snipper, "full_screenshot") and not snipper.full_screenshot.isNull():
                    lx = x - getattr(snipper, "vx", 0) + w // 2
                    ly = y - getattr(snipper, "vy", 0) + h // 2
                    if 0 <= lx < snipper.full_screenshot.width() and 0 <= ly < snipper.full_screenshot.height():
                        c_hex = snipper.full_screenshot.pixelColor(lx, ly).name().upper()
                if c_hex:
                    edit_hex.setText(c_hex)
                    node.properties["color"] = c_hex
                    swatch_lbl.setStyleSheet(f"background-color: {c_hex}; border: 1px solid #ffffff; border-radius: 4px;")
                node.update()
                self._update_region_overlay(node)
                self.property_changed.emit()
                if parent_win:
                    parent_win.show()
                    parent_win.activateWindow()
                    parent_win.raise_()

            def on_snipper_rejected():
                self._update_region_overlay(node)
                if parent_win:
                    parent_win.show()
                    parent_win.activateWindow()
                    parent_win.raise_()

            snipper.region_captured.connect(on_box_captured)
            snipper.rejected.connect(on_snipper_rejected)
            snipper.exec()

        btn_drag_box.clicked.connect(on_drag_box)

        # Tolerance
        try:
            tol_val = int(node.properties.get("tolerance", 15))
        except (ValueError, TypeError):
            tol_val = 15
        lbl_tol = QLabel(f"Color Tolerance: ±{tol_val}")
        layout.addWidget(lbl_tol)

        slider_tol = QSlider(Qt.Orientation.Horizontal)
        slider_tol.setRange(0, 60)
        slider_tol.setValue(tol_val)

        def on_tol_change(v):
            node.properties["tolerance"] = v
            lbl_tol.setText(f"Color Tolerance: ±{v}")
            node.update()
            self.property_changed.emit()

        slider_tol.valueChanged.connect(on_tol_change)
        layout.addWidget(slider_tol)

        self.content_layout.addWidget(box)

    def _build_hotkey_controls(self, node: HotkeyNodeItem):
        box = QFrame()
        box.setStyleSheet("background: #1e293b; border-radius: 6px; padding: 10px;")
        layout = QVBoxLayout(box)
        layout.setSpacing(8)

        lbl = QLabel("Key Combination (Hotkey)")
        lbl.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        lbl.setStyleSheet("color: #8b5cf6;")
        layout.addWidget(lbl)

        combo_preset = QComboBox()
        presets = [
            "Ctrl+C (Copy)",
            "Ctrl+V (Paste)",
            "Ctrl+A (Select All)",
            "Ctrl+Z (Undo)",
            "Ctrl+S (Save)",
            "Ctrl+Shift+Esc (Task Manager)",
            "Ctrl+Alt+Delete (SAS / Security)",
            "Delete",
            "Shift+Delete",
            "Enter",
            "Escape",
            "Tab",
            "Alt+Tab",
            "Win+D (Show Desktop)",
            "Backspace",
            "Custom...",
        ]
        combo_preset.addItems(presets)

        curr_combo = str(node.properties.get("combo", "Ctrl+C")).strip()
        matched_idx = -1
        for i, p in enumerate(presets):
            if p.split(" ")[0].lower() == curr_combo.lower():
                matched_idx = i
                break
        combo_preset.blockSignals(True)
        if matched_idx >= 0:
            combo_preset.setCurrentIndex(matched_idx)
        else:
            combo_preset.setCurrentIndex(len(presets) - 1)
        combo_preset.blockSignals(False)

        edit_combo = QLineEdit(curr_combo)

        cad_frame = QFrame()
        cad_frame.setStyleSheet("background: #0f172a; border: 1px solid #475569; border-radius: 6px; padding: 6px;")
        cad_layout = QVBoxLayout(cad_frame)
        cad_layout.setSpacing(6)

        lbl_cad_note = QLabel(
            "ℹ️ <b>Windows OS Security Restriction:</b><br/>"
            "Windows protects <i>Ctrl+Alt+Delete</i> (SAS). Standard applications are blocked from sending synthetic raw keystrokes. "
            "Choose your intended action below:"
        )
        lbl_cad_note.setWordWrap(True)
        lbl_cad_note.setStyleSheet("color: #cbd5e1; font-size: 11px;")
        cad_layout.addWidget(lbl_cad_note)

        cad_layout.addWidget(QLabel("Action to Execute:"))
        combo_cad_action = QComboBox()
        combo_cad_action.addItem("🚀 Open Task Manager (Recommended)", "taskmgr")
        combo_cad_action.addItem("🔒 Lock Computer / Workstation", "lock")
        combo_cad_action.addItem("🛡️ Security Attention Sequence (SendSAS)", "sas")

        curr_cad_act = node.properties.get("cad_action", "taskmgr")
        idx_act = combo_cad_action.findData(curr_cad_act)
        if idx_act >= 0:
            combo_cad_action.setCurrentIndex(idx_act)

        def on_cad_action_changed(idx):
            act_val = combo_cad_action.itemData(idx)
            node.properties["cad_action"] = act_val
            node.update()
            self.property_changed.emit()

        combo_cad_action.currentIndexChanged.connect(on_cad_action_changed)
        cad_layout.addWidget(combo_cad_action)

        init_norm = str(node.properties.get("combo", "")).lower().replace(" ", "")
        is_cad_init = "ctrl" in init_norm and "alt" in init_norm and ("del" in init_norm or "delete" in init_norm)
        cad_frame.setVisible(is_cad_init)

        def on_preset_selected(idx):
            if idx < len(presets) - 1:
                key = presets[idx].split(" ")[0]
                edit_combo.setText(key)
            elif idx == len(presets) - 1:
                edit_combo.setFocus()
                edit_combo.selectAll()

        combo_preset.currentIndexChanged.connect(on_preset_selected)
        layout.addWidget(QLabel("Preset:"))
        layout.addWidget(combo_preset)

        layout.addWidget(QLabel("Key Combination:"))
        layout.addWidget(edit_combo)
        layout.addWidget(cad_frame)

        def on_combo_changed(txt):
            node.properties["combo"] = txt
            norm = txt.lower().replace(" ", "")
            is_cad = "ctrl" in norm and "alt" in norm and ("del" in norm or "delete" in norm)
            cad_frame.setVisible(is_cad)

            # Sync preset combo box
            combo_preset.blockSignals(True)
            m_idx = -1
            for i, p in enumerate(presets):
                if p.split(" ")[0].lower() == txt.strip().lower():
                    m_idx = i
                    break
            if m_idx >= 0:
                combo_preset.setCurrentIndex(m_idx)
            else:
                combo_preset.setCurrentIndex(len(presets) - 1)
            combo_preset.blockSignals(False)

            node.update()
            self.property_changed.emit()

        edit_combo.textChanged.connect(on_combo_changed)

        self.content_layout.addWidget(box)

    def _build_loop_controls(self, node: LoopNodeItem):
        box = QFrame()
        box.setStyleSheet("background: #1e293b; border-radius: 6px; padding: 10px;")
        layout = QVBoxLayout(box)
        layout.setSpacing(8)

        lbl = QLabel("🔁 Loop & Repeat Controls")
        lbl.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        lbl.setStyleSheet("color: #6366f1;")
        layout.addWidget(lbl)

        # Infinite loop checkbox (default True)
        is_inf = bool(node.properties.get("infinite", True))
        chk_inf = QCheckBox("Infinite Loop (∞)")
        chk_inf.setObjectName("InfiniteLoopCheckbox")
        chk_inf.setChecked(is_inf)
        chk_inf.setStyleSheet("color: #a5b4fc; font-weight: bold; font-size: 11px;")
        layout.addWidget(chk_inf)

        row_cnt = QHBoxLayout()
        lbl_cnt = QLabel("Repeat Count:")
        row_cnt.addWidget(lbl_cnt)
        widget_cnt, edit_cnt = self._create_param_input(
            node.properties.get("count", 5),
            lambda val: (node.properties.__setitem__("count", val), node.update(), self.property_changed.emit()),
            placeholder="5 or $count",
            tooltip="Loop iteration count or variable (e.g. 5 or $total)",
        )
        widget_cnt.setEnabled(not is_inf)
        row_cnt.addWidget(widget_cnt)
        layout.addLayout(row_cnt)

        def on_inf_toggle(state):
            checked = (state == Qt.CheckState.Checked.value or state == True)
            node.properties["infinite"] = checked
            widget_cnt.setEnabled(not checked)
            node.update()
            self.property_changed.emit()

        chk_inf.stateChanged.connect(on_inf_toggle)

        row_var = QHBoxLayout()
        row_var.addWidget(QLabel("Index Variable:"))
        edit_v = QLineEdit(node.properties.get("var_name", "i"))

        def on_var_change(txt):
            clean_name = txt.lstrip("$").strip()
            node.properties["var_name"] = clean_name
            if clean_name:
                sc = getattr(self, "node_scene", None) or getattr(self, "scene", None)
                if sc and hasattr(sc, "register_custom_variable"):
                    sc.register_custom_variable(f"${clean_name}")
            node.update()
            self.property_changed.emit()

        edit_v.textChanged.connect(on_var_change)
        row_var.addWidget(edit_v)
        layout.addLayout(row_var)

        info = QLabel("Body wire runs each iteration; Done wire continues when complete. End of body sequence auto-cycles back into the loop without needing a long backward wire.")
        info.setStyleSheet("color: #94a3b8; font-size: 10px;")
        info.setWordWrap(True)
        layout.addWidget(info)

        self.content_layout.addWidget(box)

    def _build_stop_controls(self, node: StopNodeItem):
        box = QFrame()
        box.setStyleSheet("background: #1e293b; border-radius: 6px; padding: 10px;")
        layout = QVBoxLayout(box)
        lbl = QLabel("Stop Playback Node")
        lbl.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        lbl.setStyleSheet("color: #ef4444;")
        layout.addWidget(lbl)
        desc = QLabel("When reached in execution, playback immediately stops.")
        desc.setStyleSheet("color: #cbd5e1; font-size: 11px;")
        desc.setWordWrap(True)
        layout.addWidget(desc)
        self.content_layout.addWidget(box)

    def _build_ai_vision_controls(self, node: AIVisionNodeItem):
        box = QFrame()
        box.setStyleSheet("background: #1e293b; border-radius: 6px; padding: 10px;")
        layout = QVBoxLayout(box)
        layout.setSpacing(8)

        lbl = QLabel("🤖 Multimodal AI Vision & Action Agent")
        lbl.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        lbl.setStyleSheet("color: #c084fc;")
        layout.addWidget(lbl)

        info = QLabel(
            "Uses local Vision-Language-Action models (UI-TARS, Qwen2-VL, ShowUI) "
            "running on your RTX 5080 to visually inspect the screen and execute multi-step actions."
        )
        info.setStyleSheet("color: #cbd5e1; font-size: 11px;")
        info.setWordWrap(True)
        layout.addWidget(info)

        # 1. Natural Language Instruction / Prompt
        layout.addWidget(QLabel("Instruction Prompt:"))
        txt_prompt = QPlainTextEdit(node.properties.get("prompt", "Find and click target element"))
        txt_prompt.setPlaceholderText("e.g. Find search bar, type 'downloads', wait for results, and click top entry...")
        txt_prompt.setMaximumHeight(75)
        txt_prompt.setStyleSheet("""
            QPlainTextEdit {
                background-color: #0f172a;
                color: #e2e8f0;
                border: 1px solid #475569;
                border-radius: 4px;
                padding: 4px;
                font-size: 11px;
            }
            QPlainTextEdit:focus {
                border-color: #c084fc;
            }
        """)
        txt_prompt.textChanged.connect(lambda: (
            node.properties.__setitem__("prompt", txt_prompt.toPlainText().strip()),
            node.update(),
            self.property_changed.emit()
        ))
        layout.addWidget(txt_prompt)

        # 2. Operating Mode
        layout.addWidget(QLabel("Action Mode:"))
        combo_mode = QComboBox()
        modes = [
            ("Multi-Step Nuanced Action (Iterative Loop)", "multi_step"),
            ("Locate & Left Click Element", "point_click"),
            ("Locate Only (Store coords in $ai_x, $ai_y)", "locate_only"),
            ("Visual Question / Condition Check (Sets $ai_found)", "vqa_check"),
        ]
        for title, key in modes:
            combo_mode.addItem(title, key)

        curr_mode = node.properties.get("mode", "multi_step")
        for i, (_, key) in enumerate(modes):
            if key == curr_mode:
                combo_mode.setCurrentIndex(i)
                break

        layout.addWidget(combo_mode)

        # 3. Server URL with Ping Check & Quick Presets
        layout.addWidget(QLabel("Local Server Endpoint (OpenAI / Ollama / LM Studio):"))
        h_presets = QHBoxLayout()
        btn_ollama = QPushButton("🦙 Ollama (11434)")
        btn_ollama.setStyleSheet("background: #0284c7; color: white; padding: 3px 8px; border-radius: 4px; font-size: 10px; font-weight: bold;")
        btn_lmstudio = QPushButton("🔮 LM Studio (1234)")
        btn_lmstudio.setStyleSheet("background: #6366f1; color: white; padding: 3px 8px; border-radius: 4px; font-size: 10px; font-weight: bold;")
        h_presets.addWidget(btn_ollama)
        h_presets.addWidget(btn_lmstudio)
        layout.addLayout(h_presets)

        h_srv = QHBoxLayout()
        edit_url = QLineEdit(node.properties.get("server_url", "http://localhost:11434/v1"))
        edit_url.setPlaceholderText("http://localhost:11434/v1 or http://localhost:1234/v1")
        edit_url.textChanged.connect(lambda txt: (
            node.properties.__setitem__("server_url", txt.strip()),
            node.update(),
            self.property_changed.emit()
        ))
        btn_ping = QPushButton("Ping & Fetch Models")
        btn_ping.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_ping.setStyleSheet("background: #334155; color: #f8fafc; font-weight: bold; padding: 4px 10px; border-radius: 4px;")

        lbl_ping_res = QLabel("")
        lbl_ping_res.setStyleSheet("font-size: 10px; font-weight: bold;")

        btn_ollama.clicked.connect(lambda: (edit_url.setText("http://localhost:11434/v1"), on_ping()))
        btn_lmstudio.clicked.connect(lambda: (edit_url.setText("http://localhost:1234/v1"), on_ping()))

        # 4. Model Name
        layout.addWidget(QLabel("Target Vision Model:"))
        combo_model = QComboBox()
        combo_model.setEditable(True)
        common_models = [
            "qwen2.5vl:7b",
            "qwen2.5vl",
            "qwen2.5-vl-7b",
            "ui-tars-7b",
            "llama3.2-vision",
            "minicpm-v",
            "showui-2b",
            "qwen2-vl-7b",
        ]
        for m in common_models:
            combo_model.addItem(m)
        curr_m = node.properties.get("model_name", "qwen2.5vl:7b")
        if curr_m in common_models:
            combo_model.setCurrentIndex(common_models.index(curr_m))
        else:
            combo_model.setEditText(curr_m)
        combo_model.currentTextChanged.connect(lambda txt: (
            node.properties.__setitem__("model_name", txt.strip()),
            self.property_changed.emit()
        ))

        def on_ping():
            import urllib.request
            import json
            url = edit_url.text().strip()
            if not url:
                url = "http://localhost:11434/v1"
            base_url = url.rstrip("/")
            test_target = f"{base_url}/models"
            try:
                req = urllib.request.Request(test_target, headers={"User-Agent": "Macrow-Agent"})
                with urllib.request.urlopen(req, timeout=2.0) as resp:
                    if resp.status == 200:
                        raw = resp.read().decode("utf-8")
                        model_count = 0
                        try:
                            parsed = json.loads(raw)
                            data = parsed.get("data")
                            if isinstance(data, list) and len(data) > 0:
                                current_text = combo_model.currentText()
                                fetched_ids = [str(item.get("id")) for item in data if item.get("id")]
                                model_count = len(fetched_ids)
                                for mid in fetched_ids:
                                    if combo_model.findText(mid) < 0:
                                        combo_model.insertItem(0, mid)
                                if current_text:
                                    combo_model.setEditText(current_text)
                                elif fetched_ids:
                                    combo_model.setEditText(fetched_ids[0])
                        except Exception:
                            pass
                        count_info = f" ({model_count} models loaded)" if model_count > 0 else ""
                        lbl_ping_res.setText(f"🟢 Server Online{count_info}")
                        lbl_ping_res.setStyleSheet("color: #10b981; font-size: 10px; font-weight: bold;")
                        return
            except Exception:
                pass
            lbl_ping_res.setText("⚪ Offline / Unreachable")
            lbl_ping_res.setStyleSheet("color: #f43f5e; font-size: 10px; font-weight: bold;")

        btn_ping.clicked.connect(on_ping)
        h_srv.addWidget(edit_url)
        h_srv.addWidget(btn_ping)
        layout.addLayout(h_srv)

        # Quick Sync LM Studio Models Button
        btn_sync = QPushButton("🔄 Sync LM Studio Models to Ollama (Zero-Copy)")
        btn_sync.setToolTip("Automatically hardlinks all GGUF models from LM Studio into Ollama with 0 duplicate SSD space")
        btn_sync.setStyleSheet("""
            QPushButton {
                background: #0f766e;
                color: #f0fdfa;
                border-radius: 4px;
                padding: 4px 8px;
                font-size: 10px;
                font-weight: bold;
            }
            QPushButton:hover {
                background: #0d9488;
            }
        """)

        def on_sync_models():
            btn_sync.setEnabled(False)
            btn_sync.setText("⏳ Syncing models...")

            def _worker():
                import subprocess
                ps_script = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "scripts", "sync_lmstudio_to_ollama.ps1"))
                if os.path.exists(ps_script):
                    try:
                        subprocess.run(["powershell", "-ExecutionPolicy", "Bypass", "-File", ps_script], capture_output=True, timeout=60)
                    except Exception:
                        pass
                btn_sync.setEnabled(True)
                btn_sync.setText("🔄 Sync LM Studio Models to Ollama (Zero-Copy)")
                on_ping()

            threading.Thread(target=_worker, daemon=True).start()

        btn_sync.clicked.connect(on_sync_models)
        layout.addWidget(btn_sync)
        layout.addWidget(lbl_ping_res)
        layout.addWidget(combo_model)

        # 5. Multi-Step Options Container
        multi_box = QWidget()
        lay_multi = QVBoxLayout(multi_box)
        lay_multi.setContentsMargins(0, 0, 0, 0)
        lay_multi.setSpacing(6)

        h_step_opts = QHBoxLayout()
        h_step_opts.addWidget(QLabel("Max Steps:"))
        spin_steps = QSpinBox()
        spin_steps.setRange(1, 20)
        spin_steps.setValue(int(node.properties.get("max_steps", 5)))
        spin_steps.valueChanged.connect(lambda v: (
            node.properties.__setitem__("max_steps", v),
            node.update(),
            self.property_changed.emit()
        ))
        h_step_opts.addWidget(spin_steps)

        h_step_opts.addWidget(QLabel("Step Delay (ms):"))
        spin_delay = QSpinBox()
        spin_delay.setRange(50, 5000)
        spin_delay.setSingleStep(50)
        spin_delay.setValue(int(node.properties.get("step_delay_ms", 300)))
        spin_delay.valueChanged.connect(lambda v: (
            node.properties.__setitem__("step_delay_ms", v),
            self.property_changed.emit()
        ))
        h_step_opts.addWidget(spin_delay)
        lay_multi.addLayout(h_step_opts)
        layout.addWidget(multi_box)

        def on_mode_changed(idx):
            selected_key = combo_mode.itemData(idx)
            node.properties["mode"] = selected_key
            multi_box.setVisible(selected_key == "multi_step")
            node.update()
            self.property_changed.emit()

        combo_mode.currentIndexChanged.connect(on_mode_changed)
        multi_box.setVisible(curr_mode == "multi_step")

        # 6. Fallback Simulation Checkbox
        chk_mock = QCheckBox("Fallback to simulated action if local server is offline")
        chk_mock.setChecked(bool(node.properties.get("mock_fallback", True)))
        chk_mock.setStyleSheet("color: #94a3b8; font-size: 11px;")
        chk_mock.toggled.connect(lambda chk: (
            node.properties.__setitem__("mock_fallback", chk),
            self.property_changed.emit()
        ))
        layout.addWidget(chk_mock)

        # 7. Output Routing Summary Card
        out_card = QFrame()
        out_card.setStyleSheet("background: #0f172a; border: 1px solid #334155; border-radius: 4px; padding: 6px;")
        lay_out = QVBoxLayout(out_card)
        lay_out.setSpacing(2)
        l_suc = QLabel("✓ Success → Goal achieved / element located")
        l_suc.setStyleSheet("color: #10b981; font-size: 10px; font-weight: bold;")
        lay_out.addWidget(l_suc)
        l_fal = QLabel("✗ Fail → Target not found / server error / timeout")
        l_fal.setStyleSheet("color: #f43f5e; font-size: 10px; font-weight: bold;")
        lay_out.addWidget(l_fal)
        l_var = QLabel("Sets variables: $ai_x, $ai_y, $ai_found (1/0), $ai_steps_taken")
        l_var.setStyleSheet("color: #94a3b8; font-size: 10px; font-style: italic;")
        lay_out.addWidget(l_var)
        layout.addWidget(out_card)

        self.content_layout.addWidget(box)

    def _build_sticky_note_controls(self, node: StickyNoteNodeItem):
        box = QFrame()
        box.setStyleSheet("background: #1e293b; border-radius: 6px; padding: 10px;")
        layout = QVBoxLayout(box)
        layout.setSpacing(10)

        lbl = QLabel("📝 Sticky Note (Canvas Annotation)")
        lbl.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        lbl.setStyleSheet("color: #facc15;")
        layout.addWidget(lbl)

        # 1. Note Text Editor
        layout.addWidget(QLabel("Note Content (supports multi-line with word wrap):"))
        txt_edit = QPlainTextEdit()
        txt_edit.setStyleSheet("""
            QPlainTextEdit {
                background: #0f172a;
                color: #f1f5f9;
                border: 1px solid #334155;
                border-radius: 4px;
                padding: 6px;
                font-family: 'Segoe UI', sans-serif;
                font-size: 11px;
            }
        """)
        txt_edit.setPlainText(str(node.properties.get("text", "")))
        txt_edit.setPlaceholderText("Type your notes, reminders, or documentation...")
        txt_edit.setFixedHeight(120)

        def on_text_changed():
            node.set_text(txt_edit.toPlainText())
            self.property_changed.emit()

        txt_edit.textChanged.connect(on_text_changed)
        layout.addWidget(txt_edit)

        # 2. Collapsed State Toggle Checkbox
        chk_col = QCheckBox("⊟ Collapsed into compact pill strip")
        chk_col.setChecked(bool(node.collapsed))
        chk_col.setStyleSheet("color: #f1f5f9; font-weight: bold; font-size: 11px;")

        def on_collapse_toggle(checked):
            node.prepareGeometryChange()
            node.collapsed = bool(checked)
            node.properties["collapsed"] = bool(checked)
            node.update()
            if self.node_scene:
                self.node_scene.scene_modified.emit()
            self.property_changed.emit()

        chk_col.toggled.connect(on_collapse_toggle)
        layout.addWidget(chk_col)

        # 3. Pastel Color Presets & Custom Picker
        layout.addWidget(QLabel("Note Background Color:"))
        h_colors = QHBoxLayout()
        h_colors.setSpacing(6)

        color_presets = [
            ("Yellow", "#E5D875"),
            ("Cyan", "#7DD3FC"),
            ("Mint", "#86EFAC"),
            ("Rose", "#FDA4AF"),
            ("Purple", "#D8B4FE"),
            ("Amber", "#FDBA74"),
            ("Slate", "#475569"),
        ]

        def make_col_cb(hex_c):
            def apply_col():
                node.set_note_color(hex_c)
                self.property_changed.emit()
            return apply_col

        for c_name, c_hex in color_presets:
            btn_c = QPushButton()
            btn_c.setFixedSize(24, 24)
            btn_c.setToolTip(f"{c_name} ({c_hex})")
            btn_c.setStyleSheet(f"""
                QPushButton {{
                    background: {c_hex};
                    border: 1px solid rgba(255, 255, 255, 0.4);
                    border-radius: 4px;
                }}
                QPushButton:hover {{
                    border: 2px solid white;
                }}
            """)
            btn_c.clicked.connect(make_col_cb(c_hex))
            h_colors.addWidget(btn_c)

        btn_cust_col = QPushButton("🎨 Custom...")
        btn_cust_col.setStyleSheet("""
            QPushButton {
                background: #334155;
                color: #e2e8f0;
                border-radius: 4px;
                padding: 4px 8px;
                font-size: 10px;
                font-weight: bold;
            }
            QPushButton:hover {
                background: #475569;
            }
        """)

        def on_pick_custom_color():
            initial = QColor(node.properties.get("color", "#E5D875"))
            picked = QColorDialog.getColor(initial, self, "Pick Sticky Note Color")
            if picked.isValid():
                node.set_note_color(picked.name().upper())
                self.property_changed.emit()

        btn_cust_col.clicked.connect(on_pick_custom_color)
        h_colors.addWidget(btn_cust_col)
        h_colors.addStretch()
        layout.addLayout(h_colors)

        # 4. Dimensions (Width & Height)
        h_dims = QHBoxLayout()
        h_dims.addWidget(QLabel("Width:"))
        spn_w = QSpinBox()
        spn_w.setRange(140, 1600)
        spn_w.setSingleStep(10)
        spn_w.setValue(int(node.width))
        spn_w.setStyleSheet("background: #0f172a; color: #f1f5f9; padding: 3px;")

        h_dims.addWidget(spn_w)
        h_dims.addWidget(QLabel("Height:"))
        spn_h = QSpinBox()
        spn_h.setRange(70, 1200)
        spn_h.setSingleStep(10)
        spn_h.setValue(int(node.height))
        spn_h.setStyleSheet("background: #0f172a; color: #f1f5f9; padding: 3px;")
        h_dims.addWidget(spn_h)

        def on_dim_changed():
            node.set_size(float(spn_w.value()), float(spn_h.value()))
            if self.node_scene:
                self.node_scene.scene_modified.emit()
            self.property_changed.emit()

        spn_w.valueChanged.connect(lambda _: on_dim_changed())
        spn_h.valueChanged.connect(lambda _: on_dim_changed())
        layout.addLayout(h_dims)

        hint = QLabel("💡 Tip: Double-click the note on canvas to quickly edit text, click '−' to collapse to a sleek pill strip, or drag the bottom-right corner to resize!")
        hint.setStyleSheet("color: #94a3b8; font-size: 10px; font-style: italic;")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        self.content_layout.addWidget(box)

    def _build_vision_controls(self, node: VisionNodeItem):
        vbox = QFrame()
        vbox.setStyleSheet("background: #1e293b; border-radius: 6px; padding: 10px;")
        layout = QVBoxLayout(vbox)
        layout.setSpacing(10)

        # Section header
        lbl = QLabel("Wait For Image (Visual Recognition)")
        lbl.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        lbl.setStyleSheet("color: #10b981;")
        layout.addWidget(lbl)

        # Image preview & variants container
        gallery_box = QVBoxLayout()
        gallery_box.setSpacing(6)
        layout.addLayout(gallery_box)

        def refresh_gallery():
            while gallery_box.count() > 0:
                item = gallery_box.takeAt(0)
                w = item.widget()
                if w is not None:
                    w.setParent(None)
                    w.deleteLater()
                elif item.layout():
                    sub = item.layout()
                    while sub.count() > 0:
                        si = sub.takeAt(0)
                        sw = si.widget()
                        if sw is not None:
                            sw.setParent(None)
                            sw.deleteLater()

            raw_tmpl = node.properties.get("template", "")
            tmpls = [p.strip() for p in str(raw_tmpl).split(";") if p.strip()]
            valid_tmpls = [p for p in tmpls if os.path.exists(p)]

            if not valid_tmpls:
                lbl_empty = QLabel("No Image Snippet\n(Click '📸 Snip Image' below)")
                lbl_empty.setFixedHeight(60)
                lbl_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
                lbl_empty.setStyleSheet(
                    "background: #0f172a; border: 1px dashed #475569; border-radius: 4px; color: #64748b; font-size: 10px;"
                )
                gallery_box.addWidget(lbl_empty)
                return

            if len(valid_tmpls) > 1:
                badge = QLabel(f"⚡ {len(valid_tmpls)} Image Variants (OR Logic)")
                badge.setStyleSheet("color: #38bdf8; font-size: 11px; font-weight: bold;")
                gallery_box.addWidget(badge)

            for idx, p_path in enumerate(valid_tmpls):
                item_frame = QFrame()
                item_frame.setStyleSheet("background: #0f172a; border: 1px solid #334155; border-radius: 4px; padding: 3px;")
                row_item = QHBoxLayout(item_frame)
                row_item.setContentsMargins(4, 2, 4, 2)
                row_item.setSpacing(6)

                thumb_lbl = QLabel()
                thumb_lbl.setFixedSize(50, 36)
                thumb_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                pix = QPixmap(p_path)
                if not pix.isNull():
                    scaled = pix.scaled(48, 34, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
                    thumb_lbl.setPixmap(scaled)
                row_item.addWidget(thumb_lbl)

                fname = os.path.basename(p_path)
                info_lbl = QLabel(f"Variant #{idx + 1}\n{fname[:14]}..")
                info_lbl.setStyleSheet("color: #cbd5e1; font-size: 10px;")
                row_item.addWidget(info_lbl, 1)

                btn_del = QPushButton("✖")
                btn_del.setFixedSize(22, 22)
                btn_del.setStyleSheet("background: #7f1d1d; color: white; border-radius: 3px; font-weight: bold; font-size: 10px;")
                btn_del.setToolTip(f"Remove variant #{idx + 1}")

                def _make_del_fn(target_p):
                    return lambda: (node.remove_template_variant(target_p), refresh_gallery(), self.property_changed.emit())

                btn_del.clicked.connect(_make_del_fn(p_path))
                row_item.addWidget(btn_del)
                gallery_box.addWidget(item_frame)

        refresh_gallery()

        # Snippet buttons
        btn_snip = QPushButton("📸 Snip Image")
        btn_snip.setStyleSheet("background: #0284c7; color: white; font-weight: bold; padding: 6px; border-radius: 4px;")
        btn_snip.setToolTip("Capture a template image from your screen")

        btn_snip_or = QPushButton("➕ Snip Variant (OR)")
        btn_snip_or.setStyleSheet("background: #059669; color: white; font-weight: bold; padding: 6px; border-radius: 4px;")
        btn_snip_or.setToolTip("Add another image variant (e.g. 2nd cactus, 3rd cactus) to match simultaneously using fast parallel OR detection!")

        def on_snip_click(append=False):
            parent_win = self.window()
            if parent_win:
                parent_win.hide()

            snipper = ScreenSnipper(parent=None)

            def on_captured(qimg, filepath):
                node.update_template(filepath, append=append)
                refresh_gallery()
                self.property_changed.emit()
                if parent_win:
                    parent_win.show()
                    parent_win.activateWindow()
                    parent_win.raise_()

            def on_cancel():
                if parent_win:
                    parent_win.show()
                    parent_win.activateWindow()
                    parent_win.raise_()

            snipper.snippet_captured.connect(on_captured)
            snipper.rejected.connect(on_cancel)
            snipper.exec()

        btn_snip.clicked.connect(lambda: on_snip_click(append=False))
        btn_snip_or.clicked.connect(lambda: on_snip_click(append=True))

        snip_btn_row = QHBoxLayout()
        snip_btn_row.addWidget(btn_snip, 1)
        snip_btn_row.addWidget(btn_snip_or, 1)
        layout.addLayout(snip_btn_row)

        btn_browse = QPushButton("📂 Browse File...")
        btn_browse.setStyleSheet("background: #334155; color: #e2e8f0; padding: 5px; border-radius: 4px;")

        def on_browse():
            parent_win = self.window() if self.window() else None
            try:
                import shutil
                from datetime import datetime

                init_dir = os.path.abspath("snippets")
                os.makedirs(init_dir, exist_ok=True)
                try:
                    # Native dialog displays image thumbnail previews in Windows File Explorer
                    path, _ = QFileDialog.getOpenFileName(
                        parent_win,
                        "Select Template Image",
                        init_dir,
                        "Images (*.png *.jpg *.jpeg *.bmp *.webp);;All Files (*.*)",
                    )
                except Exception:
                    path, _ = QFileDialog.getOpenFileName(
                        parent_win,
                        "Select Template Image",
                        init_dir,
                        "Images (*.png *.jpg *.jpeg *.bmp *.webp);;All Files (*.*)",
                        options=QFileDialog.Option.DontUseNativeDialog,
                    )
            except Exception as e:
                import logging
                logging.warning(f"Error opening file dialog: {e}")
                return

            if not path or not os.path.exists(path):
                return

            try:
                # Copy external image to snippets folder so macro remains self-contained and durable
                save_dir = os.path.abspath("snippets")
                os.makedirs(save_dir, exist_ok=True)
                dest_name = f"snippet_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{os.path.basename(path)}"
                dest_path = os.path.join(save_dir, dest_name)
                try:
                    shutil.copy2(path, dest_path)
                    saved_path = dest_path
                except Exception:
                    saved_path = path

                cur = str(node.properties.get("template", "")).strip()
                if cur:
                    msg = QMessageBox(parent_win)
                    msg.setWindowTitle("Template Image Option")
                    msg.setText("How would you like to update the template image?")
                    btn_replace = msg.addButton("🔄 Replace Existing", QMessageBox.ButtonRole.AcceptRole)
                    btn_add_or = msg.addButton("➕ Add as Variant (OR)", QMessageBox.ButtonRole.ActionRole)
                    btn_cancel = msg.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
                    msg.setDefaultButton(btn_replace)
                    msg.exec()

                    clicked_btn = msg.clickedButton()
                    if clicked_btn == btn_replace:
                        node.update_template(saved_path, append=False)
                    elif clicked_btn == btn_add_or:
                        node.update_template(saved_path, append=True)
                    else:
                        return
                else:
                    node.update_template(saved_path, append=False)

                refresh_gallery()
                self.property_changed.emit()
            except Exception as ex:
                import logging
                logging.error(f"Error replacing template image: {ex}")
                if parent_win:
                    QMessageBox.warning(parent_win, "Image Error", f"Could not update image template: {ex}")

        btn_browse.clicked.connect(on_browse)
        layout.addWidget(btn_browse)

        # Confidence Slider
        try:
            curr_conf = int(float(node.properties.get("confidence", 0.85)) * 100)
        except (ValueError, TypeError):
            curr_conf = 85
        lbl_conf = QLabel(f"Match Confidence: {curr_conf}%")
        lbl_conf.setStyleSheet("color: #cbd5e1; font-size: 11px;")
        layout.addWidget(lbl_conf)

        slider_conf = QSlider(Qt.Orientation.Horizontal)
        slider_conf.setRange(50, 99)
        slider_conf.setValue(curr_conf)

        def on_conf_change(val):
            node.properties["confidence"] = val / 100.0
            lbl_conf.setText(f"Match Confidence: {val}%")
            node.update()
            self.property_changed.emit()

        slider_conf.valueChanged.connect(on_conf_change)
        layout.addWidget(slider_conf)

        # Action on Found
        row_act = QHBoxLayout()
        row_act.addWidget(QLabel("On Found:"))
        combo_act = QComboBox()
        combo_act.addItems(["None", "Click", "Double Click", "Move"])
        act_map = {
            "click": "Click",
            "doubleclick": "Double Click",
            "dblclick": "Double Click",
            "move": "Move",
            "none": "None",
        }
        raw_act = str(node.properties.get("action", "none")).lower().replace(" ", "")
        disp_act = act_map.get(raw_act, "None")
        idx = combo_act.findText(disp_act)
        if idx >= 0:
            combo_act.setCurrentIndex(idx)

        def on_act_change(txt):
            rev_map = {
                "Click": "click",
                "Double Click": "doubleclick",
                "Move": "move",
                "None": "none",
            }
            node.properties["action"] = rev_map.get(txt, "none")
            node.update()
            self.property_changed.emit()

        combo_act.currentTextChanged.connect(on_act_change)
        row_act.addWidget(combo_act)
        layout.addLayout(row_act)

        # Timeout (sec)
        row_tout = QHBoxLayout()
        row_tout.addWidget(QLabel("Timeout (sec):"))
        spin_tout = QDoubleSpinBox()
        spin_tout.setRange(0.1, 300.0)
        spin_tout.setDecimals(1)
        spin_tout.setSingleStep(0.5)
        try:
            tout_val = float(node.properties.get("timeout", 5.0))
        except (ValueError, TypeError):
            tout_val = 5.0
        spin_tout.setValue(tout_val)
        spin_tout.setCursor(Qt.CursorShape.ArrowCursor)

        def on_tout_change(val):
            node.properties["timeout"] = val
            node.update()
            self.property_changed.emit()

        spin_tout.valueChanged.connect(on_tout_change)
        row_tout.addWidget(spin_tout)
        layout.addLayout(row_tout)

        # Loop Until Found / Break out toggle
        row_break = QHBoxLayout()
        chk_break = QCheckBox("🎯 Loop Until Found (Break on Detection)")
        chk_break.setObjectName("BreakLoopCheckbox")
        chk_break.setChecked(bool(node.properties.get("break_loop_on_found", False)))
        chk_break.setStyleSheet("color: #34d399; font-weight: bold; font-size: 11px;")

        def on_break_change(state):
            checked = (state == Qt.CheckState.Checked.value or state == True)
            node.properties["break_loop_on_found"] = checked
            node.update()
            self.property_changed.emit()

        chk_break.stateChanged.connect(on_break_change)
        row_break.addWidget(chk_break)
        layout.addLayout(row_break)

        desc_break = QLabel("When enabled: detecting the image immediately breaks out of the enclosing loop to the exit/Done step.")
        desc_break.setStyleSheet("color: #94a3b8; font-size: 10px;")
        desc_break.setWordWrap(True)
        layout.addWidget(desc_break)

        # Variable Coordinate Recording section
        var_box = QFrame()
        var_box.setStyleSheet("background: #0f172a; border: 1px solid #334155; border-radius: 6px; padding: 8px;")
        vb_layout = QVBoxLayout(var_box)
        vb_layout.setSpacing(6)

        chk_save_vars = QCheckBox("💾 Record Coordinates to Variables")
        chk_save_vars.setChecked(bool(node.properties.get("save_coords", True)))
        chk_save_vars.setStyleSheet("color: #38bdf8; font-weight: bold; font-size: 11px;")

        def on_save_vars_toggle(state):
            checked = (state == Qt.CheckState.Checked.value or state is True)
            node.properties["save_coords"] = checked
            node.update()
            self.property_changed.emit()

        chk_save_vars.stateChanged.connect(on_save_vars_toggle)
        vb_layout.addWidget(chk_save_vars)

        row_vars = QHBoxLayout()
        row_vars.addWidget(QLabel("Var X:"))
        edit_vx = QLineEdit(str(node.properties.get("var_x", "found_x")))
        edit_vx.setPlaceholderText("found_x")
        edit_vx.setToolTip("Variable name to store center X coordinate upon detection")

        def on_vx_change(txt):
            clean_name = txt.strip().lstrip("$")
            node.properties["var_x"] = clean_name
            self.property_changed.emit()

        edit_vx.textChanged.connect(on_vx_change)
        row_vars.addWidget(edit_vx)

        row_vars.addWidget(QLabel("Var Y:"))
        edit_vy = QLineEdit(str(node.properties.get("var_y", "found_y")))
        edit_vy.setPlaceholderText("found_y")
        edit_vy.setToolTip("Variable name to store center Y coordinate upon detection")

        def on_vy_change(txt):
            clean_name = txt.strip().lstrip("$")
            node.properties["var_y"] = clean_name
            self.property_changed.emit()

        edit_vy.textChanged.connect(on_vy_change)
        row_vars.addWidget(edit_vy)
        vb_layout.addLayout(row_vars)

        desc_vars = QLabel("💡 Downstream nodes can use $found_x and $found_y, or arithmetic offsets like $found_x + 50 to click near the detected image.")
        desc_vars.setStyleSheet("color: #94a3b8; font-size: 10px;")
        desc_vars.setWordWrap(True)
        vb_layout.addWidget(desc_vars)

        layout.addWidget(var_box)

        self.content_layout.addWidget(vbox)
