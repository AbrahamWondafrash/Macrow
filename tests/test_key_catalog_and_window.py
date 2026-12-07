"""
Unit and integration tests for the Comprehensive Key Catalog,
Discrete Key Nodes (key_press, key_down, key_up), InputSimulator,
and MacroPlayer key execution.
"""

import unittest
from unittest.mock import MagicMock
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import QPointF

from app.core.key_catalog import (
    KEY_CATALOG_GROUPS,
    KEY_NAME_TO_VK,
    VK_TO_KEY_NAME,
    get_vk_for_key,
    get_name_for_vk,
)
from app.core.input_simulator import InputSimulator, EXTENDED_KEYS
from app.core.player import MacroPlayer
from app.ui.node_editor.node_items import ActionNodeItem, StartNodeItem
from app.ui.node_editor.node_scene import NodeScene
from app.ui.node_editor.graph_compiler import macro_to_graph, graph_to_macro

app = QApplication.instance() or QApplication([])


class TestKeyCatalog(unittest.TestCase):
    def test_letters_coverage(self):
        for c in range(ord("A"), ord("Z") + 1):
            letter = chr(c)
            self.assertEqual(get_vk_for_key(letter), c)
            self.assertEqual(get_vk_for_key(letter.lower()), c)
            self.assertEqual(get_name_for_vk(c), letter)

    def test_numbers_top_row_coverage(self):
        for i in range(10):
            s = str(i)
            vk = ord("0") + i
            self.assertEqual(get_vk_for_key(s), vk)
            self.assertEqual(get_name_for_vk(vk), s)

    def test_numpad_keys_coverage(self):
        # Digits 0-9
        for i in range(10):
            vk = 0x60 + i
            self.assertEqual(get_vk_for_key(f"Num {i}"), vk)
            self.assertEqual(get_vk_for_key(f"numpad{i}"), vk)
        # Operators
        self.assertEqual(get_vk_for_key("Num +"), 0x6B)
        self.assertEqual(get_vk_for_key("Num -"), 0x6D)
        self.assertEqual(get_vk_for_key("Num *"), 0x6A)
        self.assertEqual(get_vk_for_key("Num /"), 0x6F)
        self.assertEqual(get_vk_for_key("Num ."), 0x6E)
        self.assertEqual(get_vk_for_key("Num Lock"), 0x90)
        self.assertIn(0x6F, EXTENDED_KEYS)

    def test_function_keys_coverage(self):
        for i in range(1, 13):
            self.assertEqual(get_vk_for_key(f"F{i}"), 0x70 + (i - 1))
            self.assertEqual(get_vk_for_key(f"f{i}"), 0x70 + (i - 1))
        # F13-F24
        for i in range(13, 25):
            self.assertEqual(get_vk_for_key(f"F{i}"), 0x7C + (i - 13))

    def test_navigation_and_modifiers(self):
        self.assertEqual(get_vk_for_key("Enter"), 0x0D)
        self.assertEqual(get_vk_for_key("Return"), 0x0D)
        self.assertEqual(get_vk_for_key("Escape"), 0x1B)
        self.assertEqual(get_vk_for_key("Esc"), 0x1B)
        self.assertEqual(get_vk_for_key("Tab"), 0x09)
        self.assertEqual(get_vk_for_key("Space"), 0x20)
        self.assertEqual(get_vk_for_key("Backspace"), 0x08)
        self.assertEqual(get_vk_for_key("Delete"), 0x2E)
        self.assertEqual(get_vk_for_key("Insert"), 0x2D)
        self.assertEqual(get_vk_for_key("Shift"), 0x10)
        self.assertEqual(get_vk_for_key("Ctrl"), 0x11)
        self.assertEqual(get_vk_for_key("Alt"), 0x12)
        self.assertEqual(get_vk_for_key("Windows"), 0x5B)

    def test_symbols_coverage(self):
        self.assertEqual(get_vk_for_key(";"), 0xBA)
        self.assertEqual(get_vk_for_key("="), 0xBB)
        self.assertEqual(get_vk_for_key(","), 0xBC)
        self.assertEqual(get_vk_for_key("-"), 0xBD)
        self.assertEqual(get_vk_for_key("."), 0xBE)
        self.assertEqual(get_vk_for_key("/"), 0xBF)
        self.assertEqual(get_vk_for_key("`"), 0xC0)
        self.assertEqual(get_vk_for_key("["), 0xDB)
        self.assertEqual(get_vk_for_key("\\"), 0xDC)
        self.assertEqual(get_vk_for_key("]"), 0xDD)
        self.assertEqual(get_vk_for_key("'"), 0xDE)


class TestKeyNodesAndCompilation(unittest.TestCase):
    def test_action_node_item_key_versions(self):
        node_tap = ActionNodeItem("key_press", {"key": "A", "vk": 65})
        self.assertIn("Tap Key: A", node_tap.get_summary_text())
        self.assertEqual(node_tap.title, "⌨ Key Press (Tap)")

        node_down = ActionNodeItem("key_down", {"key": "Shift", "vk": 16})
        self.assertIn("Hold Key: Shift", node_down.get_summary_text())
        self.assertEqual(node_down.title, "⌨ Key Down (Hold)")

        node_up = ActionNodeItem("key_up", {"key": "Shift", "vk": 16})
        self.assertIn("Release Key: Shift", node_up.get_summary_text())
        self.assertEqual(node_up.title, "⌨ Key Up (Release)")

    def test_graph_compilation_and_roundtrip(self):
        scene = NodeScene()
        start_node = StartNodeItem()
        node_tap = ActionNodeItem("key_press", {"key": "Enter", "vk": 13})
        node_down = ActionNodeItem("key_down", {"key": "Ctrl", "vk": 17})
        node_up = ActionNodeItem("key_up", {"key": "Ctrl", "vk": 17})

        scene.add_node(start_node, QPointF(0, 100))
        scene.add_node(node_tap, QPointF(200, 100))
        scene.add_node(node_down, QPointF(400, 100))
        scene.add_node(node_up, QPointF(600, 100))

        scene.add_connection(start_node.output_sockets[0], node_tap.input_sockets[0])
        scene.add_connection(node_tap.output_sockets[0], node_down.input_sockets[0])
        scene.add_connection(node_down.output_sockets[0], node_up.input_sockets[0])

        steps = graph_to_macro(scene)
        self.assertEqual(len(steps), 3)

        self.assertEqual(steps[0]["type"], "key_press")
        self.assertEqual(steps[0]["key"], "Enter")
        self.assertEqual(steps[0]["vk"], 13)

        self.assertEqual(steps[1]["type"], "key_down")
        self.assertEqual(steps[1]["key"], "Ctrl")
        self.assertEqual(steps[1]["vk"], 17)

        self.assertEqual(steps[2]["type"], "key_up")
        self.assertEqual(steps[2]["key"], "Ctrl")
        self.assertEqual(steps[2]["vk"], 17)

        # Decompile back to graph
        new_scene = NodeScene()
        macro_to_graph(steps, new_scene)
        self.assertEqual(len(new_scene.nodes), 4)  # 1 Start node + 3 Action nodes
        types = [n.node_type for n in new_scene.nodes[1:]]
        self.assertEqual(types, ["key_press", "key_down", "key_up"])


class TestSimulatorAndPlayerKeyExecution(unittest.TestCase):
    def test_simulator_key_press_call(self):
        sim = InputSimulator()
        sim.key_down = MagicMock()
        sim.key_up = MagicMock()

        sim.key_press(65, delay=0.001)
        sim.key_down.assert_called_once_with(65)
        sim.key_up.assert_called_once_with(65)

    def test_player_key_steps_execution(self):
        mock_sim = MagicMock()
        player = MacroPlayer(simulator=mock_sim)

        # 1. key_press step with key name
        step_tap = {"type": "key_press", "key": "A"}
        player._execute_step(step_tap)
        mock_sim.key_press.assert_called_with(65)

        # 2. key_down step with vk
        step_down = {"type": "key_down", "vk": 16}
        player._execute_step(step_down)
        mock_sim.key_down.assert_called_with(16)

        # 3. key_up step with key name
        step_up = {"type": "key_up", "key": "Shift"}
        player._execute_step(step_up)
        mock_sim.key_up.assert_called_with(16)

        # 4. legacy "key" step alias
        step_legacy = {"type": "key", "key": "Enter"}
        player._execute_step(step_legacy)
        mock_sim.key_press.assert_called_with(13)


class TestMacroRecorderKeyTiming(unittest.TestCase):
    def test_recorder_records_hold_waits_and_pauses_between_key_presses(self):
        from app.core.recorder import MacroRecorder

        rec = MacroRecorder()
        rec.is_recording = True

        # Tap 'A' for 75ms
        rec._record_key_event(vk=65, is_up=False, dt=200)
        rec._record_key_event(vk=65, is_up=True, dt=275)

        # Pause 900ms, then press & hold 'W' for 1400ms (with OS typematic auto-repeats)
        rec._record_key_event(vk=87, is_up=False, dt=1175)
        rec._record_key_event(vk=87, is_up=False, dt=1675)  # OS repeat starts at +500ms
        rec._record_key_event(vk=87, is_up=False, dt=1708)  # OS repeat +33ms
        rec._record_key_event(vk=87, is_up=False, dt=1741)  # OS repeat +33ms
        rec._record_key_event(vk=87, is_up=True, dt=2575)

        steps = rec.get_steps()
        types = [s["type"] for s in steps]
        self.assertEqual(
            types,
            ["key_down", "delay", "key_up", "delay", "key_down", "delay", "key_up"],
        )

        # A tap: auto_repeat=False, exact 75ms hold wait
        self.assertEqual(steps[0]["vk"], 65)
        self.assertFalse(steps[0]["auto_repeat"])
        self.assertEqual(steps[1]["duration"], 75)
        self.assertEqual(steps[2]["vk"], 65)

        # Pause between A up and W down: exact 900ms
        self.assertEqual(steps[3]["duration"], 900)

        # W hold: deduplicated single key_down with typematic metadata + exact 1400ms hold wait
        self.assertEqual(steps[4]["vk"], 87)
        self.assertTrue(steps[4]["auto_repeat"])
        self.assertEqual(steps[4]["repeat_delay"], 500)
        self.assertEqual(steps[4]["repeat_interval"], 33)
        self.assertEqual(steps[5]["duration"], 1400)
        self.assertEqual(steps[6]["vk"], 87)

    def test_recorder_overlapping_chord_and_modifier_no_repeat(self):
        from app.core.recorder import MacroRecorder

        rec = MacroRecorder()
        rec.is_recording = True

        # Hold Left Shift (160) with OS repeats -> wait 250ms -> press C -> wait 60ms -> release C -> wait 300ms -> release Shift
        rec._record_key_event(vk=160, is_up=False, dt=100)
        rec._record_key_event(vk=160, is_up=False, dt=300)  # Modifier repeat must not enable auto_repeat
        rec._record_key_event(vk=67, is_up=False, dt=350)
        rec._record_key_event(vk=67, is_up=True, dt=410)
        rec._record_key_event(vk=160, is_up=True, dt=710)

        steps = rec.get_steps()
        self.assertEqual(
            [s["type"] for s in steps],
            ["key_down", "delay", "key_down", "delay", "key_up", "delay", "key_up"],
        )
        self.assertFalse(steps[0]["auto_repeat"])  # Modifier never repeats
        self.assertEqual(steps[1]["duration"], 250)
        self.assertEqual(steps[3]["duration"], 60)
        self.assertEqual(steps[5]["duration"], 300)

        # Convert to node graph and ensure all 7 steps appear as connected nodes
        scene = NodeScene()
        macro_to_graph(steps, scene)
        self.assertEqual(len(scene.nodes), 8)  # Start + 7 action/delay nodes
        compiled = graph_to_macro(scene)
        self.assertEqual([s["type"] for s in compiled], [s["type"] for s in steps])
        self.assertEqual(compiled[1]["duration"], 250)
        self.assertEqual(compiled[3]["duration"], 60)
        self.assertEqual(compiled[5]["duration"], 300)


class TestKeyCatalogDropdownKeyboardCapture(unittest.TestCase):
    def test_open_dropdown_pressing_windows_key_selects_vk_91(self):
        from PyQt6.QtCore import Qt, QEvent
        from PyQt6.QtGui import QKeyEvent
        from PyQt6.QtWidgets import QSpinBox
        from app.ui.node_editor.inspector import PropertyInspector, KeyCatalogComboBox

        scene = NodeScene()
        node = ActionNodeItem("key_press", {"key": "A", "vk": 65})
        scene.add_node(node)

        inspector = PropertyInspector(scene)
        inspector.set_node(node)

        combo = inspector.findChild(KeyCatalogComboBox)
        self.assertIsNotNone(combo)
        spin_vk = inspector.findChild(QSpinBox)
        self.assertIsNotNone(spin_vk)
        self.assertEqual(spin_vk.value(), 65)

        # Open dropdown and press Windows key (Qt.Key_Meta / VK 91)
        combo.showPopup()
        self.assertTrue(combo._popup_open)
        ev_win = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Meta, Qt.KeyboardModifier.NoModifier)
        combo.eventFilter(combo.view(), ev_win)

        self.assertEqual(node.properties["vk"], 91)
        self.assertEqual(spin_vk.value(), 91)
        self.assertIn("Windows Key", combo.currentText())
        self.assertIn("VK 91", combo.currentText())
        self.assertFalse(combo._popup_open)

    def test_open_dropdown_selects_numpad_tab_escape_and_enter_variants(self):
        from PyQt6.QtCore import Qt, QEvent
        from PyQt6.QtGui import QKeyEvent
        from PyQt6.QtWidgets import QSpinBox
        from app.ui.node_editor.inspector import PropertyInspector, KeyCatalogComboBox

        scene = NodeScene()
        node = ActionNodeItem("key_down", {"key": "Shift", "vk": 16})
        scene.add_node(node)

        inspector = PropertyInspector(scene)
        inspector.set_node(node)
        combo = inspector.findChild(KeyCatalogComboBox)
        spin_vk = next(s for s in inspector.findChildren(QSpinBox) if s.maximum() == 255)

        # 1. Numpad 5 -> VK 101
        combo.showPopup()
        combo.eventFilter(combo.view(), QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_5, Qt.KeyboardModifier.KeypadModifier))
        self.assertEqual(node.properties["vk"], 101)
        self.assertEqual(spin_vk.value(), 101)
        self.assertIn("Num 5", combo.currentText())

        # 2. Tab -> VK 9
        combo.showPopup()
        combo.eventFilter(combo.view(), QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Tab, Qt.KeyboardModifier.NoModifier))
        self.assertEqual(node.properties["vk"], 9)
        self.assertIn("Tab", combo.currentText())

        # 3. Escape -> VK 27 (chooses Escape instead of just cancelling)
        combo.showPopup()
        combo.eventFilter(combo.view(), QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
        self.assertEqual(node.properties["vk"], 27)
        self.assertIn("Escape", combo.currentText())

        # 4. Main Return -> Enter (Return) (VK 13) vs Numpad Enter -> Num Enter (VK 13)
        combo.showPopup()
        combo.eventFilter(combo.view(), QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Return, Qt.KeyboardModifier.NoModifier))
        self.assertEqual(node.properties["vk"], 13)
        self.assertIn("Enter (Return)", combo.currentText())

        combo.showPopup()
        combo.eventFilter(combo.view(), QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Enter, Qt.KeyboardModifier.KeypadModifier))
        self.assertEqual(node.properties["vk"], 13)
        self.assertIn("Num Enter", combo.currentText())

        # 5. Low-level hook direct VK capture (e.g. VK 91 LWin, VK 161 RShift)
        combo.showPopup()
        combo._on_captured_vk(161, False)
        self.assertEqual(node.properties["vk"], 161)
        self.assertIn("Right Shift", combo.currentText())

    def test_recorder_stop_closes_held_keys_with_wait_delay(self):
        from app.core.recorder import MacroRecorder

        rec = MacroRecorder()
        rec.is_recording = True
        rec.start_time = 0.0  # ensure _get_dt returns small or mocked value
        rec._record_key_event(vk=87, is_up=False, dt=100)
        # Simulate user releasing stop after 500ms while W still held
        rec._get_dt = lambda: 600
        steps, total_dur = rec.stop()
        self.assertEqual([s["type"] for s in steps], ["key_down", "delay", "key_up"])
        self.assertEqual(steps[1]["duration"], 500)
        self.assertEqual(steps[2]["vk"], 87)
        self.assertEqual(total_dur, 600)

    def test_visible_combo_popup_hook_starts_and_stops_cleanly(self):
        from app.ui.node_editor.inspector import PropertyInspector, KeyCatalogComboBox

        scene = NodeScene()
        node = ActionNodeItem("key_press", {"key": "A", "vk": 65})
        scene.add_node(node)
        inspector = PropertyInspector(scene)
        inspector.set_node(node)
        inspector.show()
        app.processEvents()

        combo = inspector.findChild(KeyCatalogComboBox)
        combo.showPopup()
        app.processEvents()
        self.assertTrue(combo._popup_open)
        combo._on_captured_vk(91, True)
        app.processEvents()
        self.assertFalse(combo._popup_open)
        self.assertEqual(node.properties["vk"], 91)
        combo._hook.force_stop()
        inspector.close()


if __name__ == "__main__":
    unittest.main()
