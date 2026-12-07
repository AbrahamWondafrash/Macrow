"""
Tests for MacroPlayer: speed scaling, pause/resume timing, loop repetition, and safety stop.
"""

import time
import unittest
from unittest.mock import MagicMock
from app.core.player import MacroPlayer


class TestMacroPlayer(unittest.TestCase):
    def setUp(self):
        self.mock_sim = MagicMock()
        self.mock_sim.buttons_held = set()
        self.mock_sim.keys_held = set()
        self.player = MacroPlayer(simulator=self.mock_sim)

    def test_single_pass_execution(self):
        steps = [
            {"type": "move", "x": 100, "y": 150, "dt": 0},
            {"type": "down", "x": 100, "y": 150, "button": "left", "dt": 20},
            {"type": "up", "x": 100, "y": 150, "button": "left", "dt": 40},
        ]
        self.player.play(steps, speed=2.0, repeat=False)

        # Wait for playback worker to finish
        for _ in range(50):
            if not self.player.is_playing():
                break
            time.sleep(0.02)

        self.assertFalse(self.player.is_playing())
        self.mock_sim.move_to.assert_called_with(100, 150)
        self.mock_sim.mouse_down.assert_called_with("left", 100, 150)
        self.mock_sim.mouse_up.assert_called_with("left", 100, 150)

    def test_pause_and_resume(self):
        steps = [
            {"type": "move", "x": 10, "y": 10, "dt": 0},
            {"type": "move", "x": 50, "y": 50, "dt": 150},
            {"type": "move", "x": 100, "y": 100, "dt": 300},
        ]
        self.player.play(steps, speed=1.0, repeat=False)
        time.sleep(0.05)
        self.player.pause()
        self.assertTrue(self.player.is_paused())

        time.sleep(0.1)
        self.player.resume()
        self.assertFalse(self.player.is_paused())

        # Wait for completion
        for _ in range(50):
            if not self.player.is_playing():
                break
            time.sleep(0.02)

        self.assertFalse(self.player.is_playing())

    def test_stop_releases_held(self):
        steps = [
            {"type": "down", "x": 200, "y": 200, "button": "left", "dt": 0},
            {"type": "move", "x": 400, "y": 400, "dt": 500},
        ]
        self.player.play(steps, speed=1.0, repeat=False)
        time.sleep(0.03)
        self.player.stop()

        self.assertFalse(self.player.is_playing())
        self.mock_sim.release_all_held.assert_called()

    def test_repeat_count_repetition(self):
        steps = [{"type": "move", "x": 50, "y": 50, "dt": 0}]
        passes = []
        self.player.on_pass_progress = lambda cur, tot: passes.append((cur, tot))

        self.player.play(steps, speed=2.0, repeat=False, repeat_count=3)

        for _ in range(50):
            if not self.player.is_playing():
                break
            time.sleep(0.02)

        self.assertFalse(self.player.is_playing())
        self.assertEqual(len(passes), 3)
        self.assertEqual(passes[-1], (3, 3))

    def test_wait_image_miss_branching(self):
        # When wait_image template is not found (e.g. non-existent file), it must route to miss_next
        steps = [
            {
                "id": "wait_step",
                "type": "wait_image",
                "template": "non_existent_file.png",
                "timeout": 0.05,
                "found_next": "found_action",
                "miss_next": "miss_action",
            },
            {
                "id": "found_action",
                "type": "click",
                "x": 100,
                "y": 100,
                "button": "left",
            },
            {
                "id": "miss_action",
                "type": "click",
                "x": 300,
                "y": 400,
                "button": "left",
            },
        ]
        self.player._execute_graph_pass(steps)
        # Verify that only miss_action was clicked, not found_action
        self.mock_sim.click.assert_called_once_with(300, 400, "left")

    def test_delay_responsive_stop(self):
        # 10 second delay step must abort immediately on stop()
        steps = [
            {"id": "step1", "type": "delay", "duration": 10000, "next": None},
        ]
        t0 = time.perf_counter()
        self.player.play(steps, speed=1.0, repeat=False)
        time.sleep(0.04)
        self.player.stop()
        elapsed = time.perf_counter() - t0
        self.assertLess(elapsed, 0.4)
        self.assertFalse(self.player.is_playing())

    def test_key_down_hold_and_auto_repeat(self):
        # key_down with 100ms hold and auto_repeat
        step = {
            "type": "key_down",
            "key": "Space",
            "vk": 32,
            "hold_duration": 100,
            "auto_repeat": True,
        }
        self.player._execute_step(step)
        # Should have called key_down multiple times (initial + pulses) and key_up once
        self.assertGreaterEqual(self.mock_sim.key_down.call_count, 2)
        self.mock_sim.key_up.assert_called_with(32)

    def test_key_down_until_release_background_repeat_and_key_up(self):
        # Indefinite key_down (hold_duration=0, auto_repeat=True) pulses in background until key_up
        steps = [
            {"id": "kd", "type": "key_down", "key": "Space", "vk": 32, "hold_duration": 0, "auto_repeat": True, "next": "d"},
            {"id": "d", "type": "delay", "duration": 120, "next": "ku"},
            {"id": "ku", "type": "key_up", "key": "Space", "vk": 32, "next": None},
        ]
        self.player.play(steps, speed=1.0, repeat=False)
        time.sleep(0.18)
        self.player.stop()

        # Initial press + at least 1 background repeat pulse
        self.assertGreaterEqual(self.mock_sim.key_down.call_count, 2)
        self.mock_sim.key_up.assert_called_with(32)

    def test_pixel_color_bounding_box_region_match(self):
        import numpy as np
        from unittest.mock import patch

        # 20x20 BGRA image with red pixel at local (x=5, y=8)
        arr = np.zeros((20, 20, 4), dtype=np.uint8)
        arr[8, 5] = [0, 0, 255, 255]  # BGRA -> Red is 255

        with patch("app.core.player.capture_screen_win32_bgra", return_value=(arr, 100, 200, 20, 20)):
            step = {
                "type": "pixel_color",
                "use_region": True,
                "region_x": 100,
                "region_y": 200,
                "region_w": 20,
                "region_h": 20,
                "color": "#FF0000",
                "tolerance": 10,
            }
            res = self.player._execute_step(step)
            self.assertTrue(res)
            self.assertEqual(self.player.variables.get("$pixel_x"), 105)
            self.assertEqual(self.player.variables.get("$pixel_y"), 208)
            self.assertTrue(self.player.variables.get("$pixel_match"))

    def test_pixel_color_bounding_box_region_miss(self):
        import numpy as np
        from unittest.mock import patch

        arr = np.zeros((20, 20, 4), dtype=np.uint8)  # All black

        with patch("app.core.player.capture_screen_win32_bgra", return_value=(arr, 50, 50, 20, 20)):
            step = {
                "type": "pixel_color",
                "use_region": True,
                "region_x": 50,
                "region_y": 50,
                "region_w": 20,
                "region_h": 20,
                "color": "#FF0000",  # Looking for red
                "tolerance": 10,
            }
            res = self.player._execute_step(step)
            self.assertFalse(res)
            self.assertFalse(self.player.variables.get("$pixel_match"))

    def test_unplugged_node_skipped(self):
        steps = [
            {"id": "step1", "type": "click", "x": 50, "y": 50, "button": "left", "next": "step2"},
            {"id": "step2", "type": "click", "x": 60, "y": 60, "button": "left", "_unplugged": True},
        ]
        self.player._execute_graph_pass(steps)
        self.mock_sim.click.assert_called_once_with(50, 50, "left")

    def test_recorded_key_tap_no_auto_repeat_and_exact_pause_graph_pass(self):
        # Recorded non-repeating tap (auto_repeat=False) + 80ms hold delay + 100ms pause + second tap
        # Must NOT emit extra repeat pulses, and delays must be honored without extra +30ms padding per step
        steps = [
            {"id": "kd1", "type": "key_down", "vk": 65, "key": "A", "auto_repeat": False, "next": "d1"},
            {"id": "d1", "type": "delay", "duration": 80, "next": "ku1"},
            {"id": "ku1", "type": "key_up", "vk": 65, "key": "A", "next": "d2"},
            {"id": "d2", "type": "delay", "duration": 100, "next": "kd2"},
            {"id": "kd2", "type": "key_down", "vk": 66, "key": "B", "auto_repeat": False, "next": "d3"},
            {"id": "d3", "type": "delay", "duration": 60, "next": "ku2"},
            {"id": "ku2", "type": "key_up", "vk": 66, "key": "B", "next": None},
        ]
        t0 = time.perf_counter()
        self.player.play(steps, speed=1.0, repeat=False)
        for _ in range(50):
            if not self.player.is_playing():
                break
            time.sleep(0.02)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        self.assertFalse(self.player.is_playing())
        # Exact call counts: 1 down & 1 up for A (65), 1 down & 1 up for B (66)
        self.assertEqual(
            [c.args[0] for c in self.mock_sim.key_down.call_args_list],
            [65, 66],
        )
        self.assertEqual(
            [c.args[0] for c in self.mock_sim.key_up.call_args_list],
            [65, 66],
        )
        self.assertGreaterEqual(elapsed_ms, 220.0)
        self.assertLess(elapsed_ms, 340.0)

    def test_recorded_long_hold_respects_repeat_delay_and_release(self):
        # Recorded long hold: waits repeat_delay (100ms) before typematic pulses start every 30ms, then stops on key_up
        steps = [
            {"id": "kd", "type": "key_down", "vk": 87, "key": "W", "hold_duration": 0, "auto_repeat": True, "repeat_delay": 100, "repeat_interval": 30, "next": "d"},
            {"id": "d", "type": "delay", "duration": 210, "next": "ku"},
            {"id": "ku", "type": "key_up", "vk": 87, "key": "W", "next": None},
        ]
        self.player.play(steps, speed=1.0, repeat=False)
        for _ in range(50):
            if not self.player.is_playing():
                break
            time.sleep(0.02)

        self.assertFalse(self.player.is_playing())
        # 1 initial key_down + repeats after 100ms delay during 210ms hold
        self.assertGreaterEqual(self.mock_sim.key_down.call_count, 3)
        self.assertLessEqual(self.mock_sim.key_down.call_count, 6)
        self.mock_sim.key_up.assert_called_with(87)

    def test_recorded_key_pauses_and_holds_exact_linear_pass(self):
        from app.core.recorder import MacroRecorder

        rec = MacroRecorder()
        rec.is_recording = True
        rec._record_key_event(vk=65, is_up=False, dt=20)
        rec._record_key_event(vk=65, is_up=True, dt=80)
        rec._record_key_event(vk=66, is_up=False, dt=180)
        rec._record_key_event(vk=66, is_up=True, dt=240)
        steps = rec.get_steps()

        t0 = time.perf_counter()
        self.player.play(steps, speed=1.0, repeat=False)
        for _ in range(50):
            if not self.player.is_playing():
                break
            time.sleep(0.02)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        self.assertFalse(self.player.is_playing())
        self.assertEqual([c.args[0] for c in self.mock_sim.key_down.call_args_list], [65, 66])
        self.assertEqual([c.args[0] for c in self.mock_sim.key_up.call_args_list], [65, 66])
        self.assertGreaterEqual(elapsed_ms, 210.0)


if __name__ == "__main__":
    unittest.main()
