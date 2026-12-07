"""
Macro Playback Engine for Point Clicker Desktop.
Replays recorded mouse moves, clicks, drags, wheels, and keystrokes with accurate
timing, pause/resume time tracking, speed scaling, loop repetition, and safety resets.
"""

import re
import time
import threading
from typing import Dict, Any, Optional, Tuple, List
from app.core.input_simulator import InputSimulator, MODIFIER_VKS
from app.core.vision import find_template_on_screen, wait_for_template_on_screen, capture_screen_win32_bgra
from app.core.key_catalog import get_vk_for_key


class MacroPlayer:
    """Executes a sequence of macro steps with precise timing control."""

    STATE_IDLE = "IDLE"
    STATE_PLAYING = "PLAYING"
    STATE_PAUSED = "PAUSED"
    STATE_STOPPED = "STOPPED"

    def __init__(self, simulator=None):
        self.simulator = simulator or InputSimulator()
        self.state = self.STATE_IDLE
        self.state_lock = threading.Lock()

        self._thread = None
        self._stop_requested = threading.Event()
        self._pause_requested = threading.Event()
        self._resume_event = threading.Event()
        self._resume_event.set()

        # Playback configuration
        self.steps = []
        self.speed = 1.0
        self.repeat = False
        self.repeat_count = 1
        self.variables = {}

        # Background auto-repeat state for held keys
        self._repeat_lock = threading.Lock()
        self._active_repeats = set()
        self._repeat_schedules = {}  # vk -> {"next_pulse": float, "interval": float}
        self._repeat_thread = None

        # Callbacks
        self.on_state_changed = None
        self.on_progress = None
        self.on_pass_progress = None  # (current_pass, total_passes) - 0 if infinite
        self.on_cursor_action = None  # (x, y, action_type) for visual indicator
        self.on_step_executing = None  # (step_id, step_index, step_dict) for live node highlight
        self.timers: Dict[str, float] = {}  # Non-blocking stopwatch / cooldown timers

    def is_playing(self):
        with self.state_lock:
            return self.state in (self.STATE_PLAYING, self.STATE_PAUSED)

    def is_paused(self):
        with self.state_lock:
            return self.state == self.STATE_PAUSED

    def play(self, steps, speed=1.0, repeat=False, repeat_count=1):
        """Start playing back the provided macro steps."""
        self.stop()  # Clean up any existing playback

        if not steps:
            return False

        with self.state_lock:
            self.steps = list(steps)
            self.speed = max(0.25, min(3.0, float(speed)))
            self.repeat = bool(repeat)
            self.repeat_count = max(1, int(repeat_count))
            self.state = self.STATE_PLAYING

        self._stop_requested.clear()
        self._pause_requested.clear()
        self._resume_event.set()

        with self._repeat_lock:
            self._active_repeats.clear()
            self._repeat_schedules.clear()

        self._repeat_thread = threading.Thread(target=self._auto_repeat_worker, daemon=True)
        self._repeat_thread.start()

        self._thread = threading.Thread(target=self._playback_worker, daemon=True)
        self._thread.start()

        if self.on_state_changed:
            self.on_state_changed(self.state)
        return True

    def pause(self):
        """Pause playback, preserving position and held buttons."""
        with self.state_lock:
            if self.state == self.STATE_PLAYING:
                self.state = self.STATE_PAUSED
                self._resume_event.clear()
                self._pause_requested.set()
                if self.on_state_changed:
                    self.on_state_changed(self.state)

    def resume(self):
        """Resume playback from paused state."""
        with self.state_lock:
            if self.state == self.STATE_PAUSED:
                self.state = self.STATE_PLAYING
                self._pause_requested.clear()
                self._resume_event.set()
                if self.on_state_changed:
                    self.on_state_changed(self.state)

    def stop(self):
        """Stop playback immediately and release any held buttons/keys."""
        with self.state_lock:
            if self.state in (self.STATE_IDLE, self.STATE_STOPPED):
                return
            self.state = self.STATE_STOPPED

        self._stop_requested.set()
        self._resume_event.set()  # Unblock thread if paused

        if self._thread and self._thread.is_alive() and threading.current_thread() != self._thread:
            self._thread.join(timeout=1.0)
            self._thread = None

        with self._repeat_lock:
            self._active_repeats.clear()
            self._repeat_schedules.clear()

        self.timers.clear()

        if self.on_step_executing:
            try:
                self.on_step_executing(None, -1, None)
            except Exception:
                pass

        self.simulator.release_all_held()

        with self.state_lock:
            self.state = self.STATE_IDLE

        if self.on_state_changed:
            self.on_state_changed(self.state)

    def _auto_repeat_worker(self):
        """Continuously pulses held keys registered with typematic auto-repeat according to schedule."""
        prev_t = time.perf_counter()
        while not self._stop_requested.is_set():
            if not self.is_playing():
                break
            now = time.perf_counter()
            if self._pause_requested.is_set():
                pause_dt = max(0.0, now - prev_t)
                if pause_dt > 0:
                    with self._repeat_lock:
                        for sched in self._repeat_schedules.values():
                            sched["next_pulse"] += pause_dt
                prev_t = now
                time.sleep(0.015)
                continue

            prev_t = now
            to_pulse = []
            with self._repeat_lock:
                for vk in list(self._active_repeats):
                    sched = self._repeat_schedules.get(vk)
                    if sched is None:
                        iv = 0.045 / max(0.25, self.speed)
                        self._repeat_schedules[vk] = {"next_pulse": now + iv, "interval": iv}
                        to_pulse.append(vk)
                    elif now >= sched["next_pulse"]:
                        to_pulse.append(vk)
                        nxt = sched["next_pulse"] + sched["interval"]
                        sched["next_pulse"] = nxt if nxt > now else (now + sched["interval"])

            for vk in to_pulse:
                if self._stop_requested.is_set() or not self.is_playing():
                    break
                try:
                    self.simulator.key_down(vk)
                except Exception:
                    pass
            time.sleep(0.010)

    def set_repeat(self, repeat):
        """Update repeat state while running. Turning off lets current pass finish."""
        self.repeat = bool(repeat)

    def _playback_worker(self):
        """Worker thread executing macro steps."""
        try:
            current_pass = 0
            while not self._stop_requested.is_set():
                current_pass += 1
                if self.on_pass_progress:
                    tot = 0 if self.repeat else self.repeat_count
                    self.on_pass_progress(current_pass, tot)

                self._execute_single_pass()

                with self._repeat_lock:
                    self._active_repeats.clear()
                    self._repeat_schedules.clear()

                if self._stop_requested.is_set():
                    break

                # If infinite repeat enabled, continue; otherwise check if reached repeat_count
                if self.repeat:
                    time.sleep(0.05)
                    continue
                elif current_pass < self.repeat_count:
                    time.sleep(0.05)
                    continue
                else:
                    break
        finally:
            with self._repeat_lock:
                self._active_repeats.clear()
                self._repeat_schedules.clear()
            self.timers.clear()
            if self.on_step_executing:
                try:
                    self.on_step_executing(None, -1, None)
                except Exception:
                    pass
            self.simulator.release_all_held()
            with self.state_lock:
                self.state = self.STATE_IDLE
            if self.on_state_changed:
                self.on_state_changed(self.state)

    def _execute_single_pass(self):
        steps = self.steps
        total_steps = len(steps)
        if total_steps == 0:
            return

        has_branching = any(
            "found_next" in s
            or "miss_next" in s
            or "body_next" in s
            or "next" in s
            or s.get("type") in ("loop_count", "if_condition", "compare", "timer")
            for s in steps
        )
        if has_branching:
            self._execute_graph_pass(steps)
        else:
            self._execute_linear_pass(steps)

    def _execute_linear_pass(self, steps):
        total_steps = len(steps)
        base_time = time.perf_counter()
        speed = self.speed

        for i, step in enumerate(steps):
            if self._stop_requested.is_set():
                break

            # If step is bypassed, skip execution without delay
            if step.get("bypassed", False):
                if self.on_progress:
                    self.on_progress(i + 1, total_steps)
                continue

            # Handle Pause / Resume timing
            if self._pause_requested.is_set():
                pause_start = time.perf_counter()
                self._resume_event.wait()
                if self._stop_requested.is_set():
                    break
                # Adjust base_time by the duration of the pause
                pause_duration = time.perf_counter() - pause_start
                base_time += pause_duration

            target_dt_ms = step.get("dt", 0)
            scaled_target_sec = (target_dt_ms / 1000.0) / speed
            now_sec = time.perf_counter() - base_time

            wait_sec = scaled_target_sec - now_sec
            if wait_sec > 0:
                # Sleep in small slices to remain responsive to stop/pause
                while wait_sec > 0:
                    if self._stop_requested.is_set():
                        return
                    if self._pause_requested.is_set():
                        break
                    slice_sec = min(wait_sec, 0.015)
                    time.sleep(slice_sec)
                    wait_sec = scaled_target_sec - (time.perf_counter() - base_time)

            if self._stop_requested.is_set():
                break

            step_id = step.get("id")
            if self.on_step_executing and step_id:
                try:
                    self.on_step_executing(step_id, i, step)
                except Exception:
                    pass

            # Execute the step (linear pass already waited target_dt_ms, so delay step does not double-sleep unless dt is 0)
            if step.get("type") == "delay" and not step.get("dt"):
                self._execute_step(step)
            elif step.get("type") != "delay":
                self._execute_step(step)

            if self.on_progress:
                self.on_progress(i + 1, total_steps)

    def _execute_graph_pass(self, steps):
        step_map = {s["id"]: s for s in steps if "id" in s}
        curr_step = steps[0]
        step_count = 0
        max_steps = 100000
        loop_counters = {}
        has_infinite = any(s.get("type") == "loop_count" and s.get("infinite", False) for s in steps)

        while curr_step and not self._stop_requested.is_set() and (has_infinite or step_count < max_steps):
            step_count += 1

            # Pause handling
            if self._pause_requested.is_set():
                self._resume_event.wait()
                if self._stop_requested.is_set():
                    break

            # If node is bypassed, skip execution and route to next connection
            if curr_step.get("bypassed", False):
                if self.on_progress:
                    self.on_progress(min(step_count, len(steps)), len(steps))
                if curr_step.get("type") == "loop_count":
                    next_id = curr_step.get("next")
                elif "found_next" in curr_step or "miss_next" in curr_step:
                    next_id = curr_step.get("found_next") or curr_step.get("miss_next")
                else:
                    next_id = curr_step.get("next")
                if not next_id:
                    break
                curr_step = step_map.get(next_id)
                continue

            # Special state handling for Loop (Repeat Zone) node
            if curr_step.get("type") == "loop_count":
                lid = curr_step.get("id")
                if self.on_step_executing and lid:
                    try:
                        self.on_step_executing(lid, step_count, curr_step)
                    except Exception:
                        pass
                is_infinite = bool(curr_step.get("infinite", False))
                target_count = self._resolve_coord(curr_step.get("count", 5), default=5)
                var_name = str(curr_step.get("var_name", "i")).lstrip("$")

                iter_count = loop_counters.get(lid, 0)
                if is_infinite or iter_count < target_count:
                    self.variables[var_name] = iter_count
                    self.variables[f"${var_name}"] = iter_count
                    loop_counters[lid] = iter_count + 1
                    next_id = curr_step.get("body_next") or curr_step.get("next")
                else:
                    loop_counters[lid] = 0
                    next_id = curr_step.get("next")

                if self.on_progress:
                    self.on_progress(min(step_count, len(steps)), len(steps))
                if not next_id:
                    break
                curr_step = step_map.get(next_id)
                continue

            # Execute the current step
            step_id = curr_step.get("id")
            if self.on_step_executing and step_id:
                try:
                    self.on_step_executing(step_id, step_count, curr_step)
                except Exception:
                    pass
            cond_res = self._execute_step(curr_step)

            if self.on_progress:
                self.on_progress(min(step_count, len(steps)), len(steps))

            if self._stop_requested.is_set():
                break

            # Determine next step
            if "found_next" in curr_step or "miss_next" in curr_step:
                next_id = curr_step.get("found_next") if cond_res else curr_step.get("miss_next")
                if curr_step.get("break_loop_on_found", False) and cond_res:
                    loop_counters.clear()
            else:
                next_id = curr_step.get("next")

            next_step = step_map.get(next_id) if next_id else None

            # Inter-step interval (skip when current OR next step is already an explicit delay node)
            if curr_step.get("type") != "delay" and (not next_step or next_step.get("type") != "delay"):
                time.sleep(max(0.005, 0.030 / self.speed))

            if not next_id:
                break

            curr_step = next_step

    def _resolve_coord(self, val, default=None):
        if val is None:
            return default
        if isinstance(val, (int, float)):
            return int(val)
        val_str = str(val).strip()
        if not val_str:
            return default

        # 1. Substitute variable tokens (both $var and bare identifiers matching defined variables)
        def _replace_var(m):
            token = m.group(0)
            clean_name = token.lstrip("$")
            if token in self.variables:
                res = self.variables[token]
            elif clean_name in self.variables:
                res = self.variables[clean_name]
            elif f"${clean_name}" in self.variables:
                res = self.variables[f"${clean_name}"]
            elif token.startswith("$"):
                res = 0
            else:
                return token  # Unrecognized word, leave intact
            try:
                return str(int(float(res)))
            except (ValueError, TypeError):
                return "0"

        substituted = re.sub(r"\$?[a-zA-Z_][a-zA-Z0-9_]*", _replace_var, val_str)

        # 2. Direct numeric parse
        try:
            return int(float(substituted))
        except (ValueError, TypeError):
            pass

        # 3. Safe arithmetic expression evaluation (e.g. "found_x + 50", "$found_y - 20", "200 + 10 * 2")
        if re.fullmatch(r"[\d\s\+\-\*\/\(\)\%]+", substituted):
            try:
                res_calc = eval(substituted, {"__builtins__": None}, {})
                return int(round(float(res_calc)))
            except Exception:
                return default

        return default

    def _resolve_val(self, val, default=0):
        if val is None:
            return default
        if isinstance(val, (int, float)):
            return val
        val_str = str(val).strip()
        if val_str.startswith("$"):
            k = val_str.lstrip("$")
            res = self.variables.get(k, self.variables.get(val_str, default))
            return self._resolve_val(res, default=default)
        try:
            return int(val_str) if "." not in val_str else float(val_str)
        except (ValueError, TypeError):
            return val_str

    def _resolve_vk(self, step):
        vk = step.get("vk")
        if vk is not None:
            try:
                vk_int = int(vk)
                if 1 <= vk_int <= 255:
                    return vk_int
            except (ValueError, TypeError):
                pass
        key_name = step.get("key")
        if key_name:
            return get_vk_for_key(key_name)
        return None

    def _execute_step(self, step):
        if step.get("_unplugged", False):
            return False
        if step.get("bypassed", False):
            return True

        st_type = step.get("type", "")
        raw_x = step.get("x")
        raw_y = step.get("y")
        x = self._resolve_coord(raw_x, None) if raw_x is not None else None
        y = self._resolve_coord(raw_y, None) if raw_y is not None else None
        btn = step.get("button", "left")

        # Notify visual indicator if coordinate action
        if x is not None and y is not None and self.on_cursor_action:
            self.on_cursor_action(int(x), int(y), st_type)

        if st_type == "move":
            if x is not None and y is not None:
                self.simulator.move_to(x, y)
            return True

        elif st_type == "down":
            self.simulator.mouse_down(btn, x, y)
            return True

        elif st_type == "up":
            self.simulator.mouse_up(btn, x, y)
            return True

        elif st_type == "click":
            modifier = str(step.get("modifier", "none")).lower()
            if modifier and modifier != "none":
                vk_mod = {"shift": 16, "ctrl": 17, "alt": 18, "win": 91}.get(modifier)
                if vk_mod:
                    if x is not None and y is not None:
                        self.simulator.move_to(x, y)
                        time.sleep(0.015)
                    self.simulator.key_down(vk_mod)
                    time.sleep(0.015)
                    self.simulator.click(x=None, y=None, button=btn)
                    time.sleep(0.015)
                    self.simulator.key_up(vk_mod)
                else:
                    self.simulator.click(x, y, btn)
            else:
                self.simulator.click(x, y, btn)
            return True

        elif st_type == "dblclick":
            modifier = str(step.get("modifier", "none")).lower()
            if modifier and modifier != "none":
                vk_mod = {"shift": 16, "ctrl": 17, "alt": 18, "win": 91}.get(modifier)
                if vk_mod:
                    if x is not None and y is not None:
                        self.simulator.move_to(x, y)
                        time.sleep(0.015)
                    self.simulator.key_down(vk_mod)
                    time.sleep(0.015)
                    self.simulator.double_click(x=None, y=None, button=btn)
                    time.sleep(0.015)
                    self.simulator.key_up(vk_mod)
                else:
                    self.simulator.double_click(x, y, btn)
            else:
                self.simulator.double_click(x, y, btn)
            return True

        elif st_type == "wheel":
            raw_dx = step.get("deltaX", 0)
            raw_dy = step.get("deltaY", 0)
            dx = self._resolve_coord(raw_dx, default=0)
            dy = self._resolve_coord(raw_dy, default=0)
            self.simulator.mouse_wheel(dy, dx, x, y)
            return True

        elif st_type == "type":
            val = step.get("value", "")
            if val:
                self.simulator.type_text(val)
            return True

        elif st_type in ("key_press", "key"):
            vk = self._resolve_vk(step)
            if vk is not None:
                self.simulator.key_press(vk)
            return True

        elif st_type == "key_down":
            vk = self._resolve_vk(step)
            if vk is not None:
                self.simulator.key_down(vk)
                hold_dur = self._resolve_coord(step.get("hold_duration", 0), default=0)
                auto_repeat = bool(step.get("auto_repeat", True))
                # Modifier keys (Shift, Ctrl, Alt, Win) must never typematically pulse!
                # Pulsing Shift triggers Windows Sticky Keys and floods the OS with repeated keydowns during clicks
                if vk in MODIFIER_VKS:
                    auto_repeat = False

                if hold_dur > 0:
                    wait_sec = (hold_dur / 1000.0) / self.speed
                    rep_delay_ms = max(0, int(step.get("repeat_delay", 0) or 0))
                    rep_iv_ms = max(15, int(step.get("repeat_interval", 45) or 45))
                    first_pulse_sec = ((rep_delay_ms if rep_delay_ms > 0 else rep_iv_ms) / 1000.0) / self.speed
                    iv_sec = (rep_iv_ms / 1000.0) / self.speed
                    start_t = time.perf_counter()
                    next_pulse = start_t + first_pulse_sec
                    while (time.perf_counter() - start_t) < wait_sec:
                        if self._stop_requested.is_set():
                            self.simulator.key_up(vk)
                            return False
                        if self._pause_requested.is_set():
                            self._resume_event.wait()
                            if self._stop_requested.is_set():
                                self.simulator.key_up(vk)
                                return False
                        now = time.perf_counter()
                        if auto_repeat and now >= next_pulse:
                            self.simulator.key_down(vk)
                            next_pulse = now + iv_sec
                        time.sleep(0.010)
                    self.simulator.key_up(vk)
                else:
                    # Indefinite hold ("Until Release"):
                    # If auto_repeat enabled, register with background repeat worker to pulse until key_up
                    if auto_repeat:
                        rep_delay_ms = max(0, int(step.get("repeat_delay", 0) or 0))
                        rep_iv_ms = max(15, int(step.get("repeat_interval", 45) or 45))
                        now = time.perf_counter()
                        first_wait_sec = ((rep_delay_ms if rep_delay_ms > 0 else rep_iv_ms) / 1000.0) / self.speed
                        iv_sec = (rep_iv_ms / 1000.0) / self.speed
                        with self._repeat_lock:
                            self._active_repeats.add(vk)
                            self._repeat_schedules[vk] = {
                                "next_pulse": now + first_wait_sec,
                                "interval": iv_sec,
                            }
            return True

        elif st_type == "key_up":
            vk = self._resolve_vk(step)
            if vk is not None:
                with self._repeat_lock:
                    self._active_repeats.discard(vk)
                    self._repeat_schedules.pop(vk, None)
                self.simulator.key_up(vk)
            return True

        elif st_type == "delay":
            dur_raw = step.get("duration", 0)
            dur_ms = self._resolve_coord(dur_raw, default=0)
            if dur_ms > 0:
                wait_sec = (dur_ms / 1000.0) / self.speed
                start_t = time.perf_counter()
                while (time.perf_counter() - start_t) < wait_sec:
                    if self._stop_requested.is_set():
                        return False
                    if self._pause_requested.is_set():
                        self._resume_event.wait()
                        if self._stop_requested.is_set():
                            return False
                    rem = wait_sec - (time.perf_counter() - start_t)
                    time.sleep(min(max(0.001, rem), 0.015))
            return True

        elif st_type in ("find_image", "wait_image", "wait", "waitforimage"):
            try:
                template_path = step.get("template", "")
                confidence = float(step.get("confidence", 0.85))
                action = str(step.get("action", "none")).lower().replace(" ", "")
                btn = step.get("button", "left")
                is_wait = st_type in ("wait_image", "wait", "waitforimage")
                speed_factor = max(0.01, self.speed)
                timeout_sec = (float(step.get("timeout", 5.0)) / speed_factor) if is_wait else 0.5
                region = step.get("region")

                res = wait_for_template_on_screen(
                    template_path,
                    confidence=confidence,
                    timeout_sec=timeout_sec,
                    poll_interval_sec=0.03,
                    region=region,
                    stop_check_fn=lambda: self._stop_requested.is_set(),
                )

                if res is not None:
                    cx, cy, _, _, _ = res

                    # Record found coordinates to variables for downstream nodes
                    if step.get("save_coords", True):
                        var_x = str(step.get("var_x", "found_x")).strip().lstrip("$") or "found_x"
                        var_y = str(step.get("var_y", "found_y")).strip().lstrip("$") or "found_y"

                        self.variables[var_x] = int(cx)
                        self.variables[f"${var_x}"] = int(cx)
                        self.variables[var_y] = int(cy)
                        self.variables[f"${var_y}"] = int(cy)

                        # Standard variables for convenience and downstream math
                        self.variables["found_x"] = int(cx)
                        self.variables["$found_x"] = int(cx)
                        self.variables["found_y"] = int(cy)
                        self.variables["$found_y"] = int(cy)
                        self.variables["image_found"] = 1
                        self.variables["$image_found"] = 1
                        self.variables["last_x"] = int(cx)
                        self.variables["$last_x"] = int(cx)
                        self.variables["last_y"] = int(cy)
                        self.variables["$last_y"] = int(cy)

                    if self.on_cursor_action:
                        self.on_cursor_action(cx, cy, "vision_found")
                    if action in ("click",):
                        self.simulator.click(cx, cy, btn)
                    elif action in ("move",):
                        self.simulator.move_to(cx, cy)
                    elif action in ("dblclick", "doubleclick"):
                        self.simulator.double_click(cx, cy, btn)
                    elif action in ("none",):
                        pass
                    return True
                else:
                    self.variables["image_found"] = 0
                    self.variables["$image_found"] = 0
                    return False
            except Exception:
                return False

        elif st_type == "math_op":
            var_name = str(step.get("var_name", "var")).lstrip("$")
            op = step.get("operation", "set")
            raw_val = step.get("value", "0")
            resolved_val = self._resolve_val(raw_val, default=0)
            if op == "set":
                self.variables[var_name] = resolved_val
                self.variables[f"${var_name}"] = resolved_val
            elif op == "increment":
                cur_v = self._resolve_val(self.variables.get(var_name, self.variables.get(f"${var_name}", 0)), default=0)
                new_v = cur_v + 1
                self.variables[var_name] = new_v
                self.variables[f"${var_name}"] = new_v
            elif op == "decrement":
                cur_v = self._resolve_val(self.variables.get(var_name, self.variables.get(f"${var_name}", 0)), default=0)
                new_v = cur_v - 1
                self.variables[var_name] = new_v
                self.variables[f"${var_name}"] = new_v
            elif op == "add":
                cur_v = self._resolve_val(self.variables.get(var_name, self.variables.get(f"${var_name}", 0)), default=0)
                add_v = self._resolve_val(raw_val, default=0)
                try:
                    new_v = cur_v + add_v
                except TypeError:
                    new_v = f"{cur_v}{add_v}"
                self.variables[var_name] = new_v
                self.variables[f"${var_name}"] = new_v
            elif op == "subtract":
                cur_v = self._resolve_val(self.variables.get(var_name, self.variables.get(f"${var_name}", 0)), default=0)
                sub_v = self._resolve_val(raw_val, default=0)
                try:
                    new_v = cur_v - sub_v
                except Exception:
                    new_v = cur_v
                self.variables[var_name] = new_v
                self.variables[f"${var_name}"] = new_v
            elif op == "multiply":
                cur_v = self._resolve_val(self.variables.get(var_name, self.variables.get(f"${var_name}", 0)), default=0)
                mul_v = self._resolve_val(raw_val, default=1)
                try:
                    new_v = cur_v * mul_v
                except Exception:
                    new_v = cur_v
                self.variables[var_name] = new_v
                self.variables[f"${var_name}"] = new_v
            elif op == "random":
                import random
                min_v = self._resolve_coord(step.get("min_val", 1), default=1)
                max_v = self._resolve_coord(step.get("max_val", 100), default=100)
                new_v = random.randint(min(min_v, max_v), max(min_v, max_v))
                self.variables[var_name] = new_v
                self.variables[f"${var_name}"] = new_v
            return True

        elif st_type == "pixel_color":
            from PyQt6.QtGui import QGuiApplication, QColor
            from PyQt6.QtCore import QPoint
            import numpy as np

            target_hex = step.get("color", "#FFFFFF")
            target_col = QColor(target_hex)
            tolerance = self._resolve_coord(step.get("tolerance", 15), default=15)
            use_region = bool(step.get("use_region", False))

            matches = False
            if use_region:
                rx = self._resolve_coord(step.get("region_x", step.get("x", 0)), default=0)
                ry = self._resolve_coord(step.get("region_y", step.get("y", 0)), default=0)
                rw = max(1, self._resolve_coord(step.get("region_w", 100), default=100))
                rh = max(1, self._resolve_coord(step.get("region_h", 100), default=100))

                bgra, sx, sy, sw, sh = capture_screen_win32_bgra(region=(rx, ry, rw, rh))
                if bgra is not None and sw > 0 and sh > 0:
                    b = bgra[:, :, 0].astype(int)
                    g = bgra[:, :, 1].astype(int)
                    r = bgra[:, :, 2].astype(int)
                    diff = (
                        np.abs(r - target_col.red())
                        + np.abs(g - target_col.green())
                        + np.abs(b - target_col.blue())
                    )
                    match_mask = diff <= (tolerance * 3)
                    if np.any(match_mask):
                        matches = True
                        matched_ys, matched_xs = np.where(match_mask)
                        found_x = int(sx + matched_xs[0])
                        found_y = int(sy + matched_ys[0])
                        self.variables["$pixel_x"] = found_x
                        self.variables["$pixel_y"] = found_y
                        self.variables["$pixel_match"] = True
                        if self.on_cursor_action:
                            self.on_cursor_action(found_x, found_y, "pixel_matched")
                    else:
                        matches = False
                        self.variables["$pixel_match"] = False
                else:
                    matches = False
                    self.variables["$pixel_match"] = False
            else:
                px = self._resolve_coord(step.get("x", 0), default=0)
                py = self._resolve_coord(step.get("y", 0), default=0)
                pt = QPoint(px, py)
                screen = QGuiApplication.screenAt(pt)
                if not screen:
                    screen = QGuiApplication.primaryScreen()
                if screen:
                    geo = screen.geometry()
                    lx = int(px - geo.x())
                    ly = int(py - geo.y())
                    cur_img = screen.grabWindow(0, lx, ly, 1, 1).toImage()
                    if not cur_img.isNull() and cur_img.width() > 0 and cur_img.height() > 0:
                        c = cur_img.pixelColor(0, 0)
                        diff = (
                            abs(c.red() - target_col.red())
                            + abs(c.green() - target_col.green())
                            + abs(c.blue() - target_col.blue())
                        )
                        matches = diff <= (tolerance * 3)
                        self.variables["$pixel_match"] = matches
                        self.variables["$pixel_x"] = px
                        self.variables["$pixel_y"] = py
                        if self.on_cursor_action and matches:
                            self.on_cursor_action(px, py, "pixel_matched")
            return matches

        elif st_type == "if_condition":
            var_a_raw = str(step.get("var_a", ""))
            val_b_raw = str(step.get("val_b", ""))
            op = step.get("operator", "==")

            if var_a_raw.startswith("$"):
                key = var_a_raw.lstrip("$")
                var_a = self.variables.get(key, self.variables.get(var_a_raw, ""))
            else:
                var_a = var_a_raw

            if val_b_raw.startswith("$"):
                key = val_b_raw.lstrip("$")
                val_b = self.variables.get(key, self.variables.get(val_b_raw, ""))
            else:
                val_b = val_b_raw

            res = False
            try:
                fa = float(var_a)
                fb = float(val_b)
                if op == "==": res = (fa == fb)
                elif op == "!=": res = (fa != fb)
                elif op == ">": res = (fa > fb)
                elif op == "<": res = (fa < fb)
                elif op == ">=": res = (fa >= fb)
                elif op == "<=": res = (fa <= fb)
            except (ValueError, TypeError):
                sa = str(var_a)
                sb = str(val_b)
                if op == "==": res = (sa == sb)
                elif op == "!=": res = (sa != sb)
                elif op == "contains": res = (sb in sa)
                elif op == "is empty": res = (len(sa.strip()) == 0)

            self.variables["$last_condition"] = res
            return res

        elif st_type == "compare":
            def eval_sub_cond(var_raw, op, val_raw):
                if str(var_raw).startswith("$"):
                    k = str(var_raw).lstrip("$")
                    va = self.variables.get(k, self.variables.get(str(var_raw), ""))
                else:
                    va = var_raw

                if str(val_raw).startswith("$"):
                    k = str(val_raw).lstrip("$")
                    vb = self.variables.get(k, self.variables.get(str(val_raw), ""))
                else:
                    vb = val_raw

                try:
                    fa = float(va)
                    fb = float(vb)
                    if op == "==": return (fa == fb)
                    elif op == "!=": return (fa != fb)
                    elif op == ">": return (fa > fb)
                    elif op == "<": return (fa < fb)
                    elif op == ">=": return (fa >= fb)
                    elif op == "<=": return (fa <= fb)
                except (ValueError, TypeError):
                    sa = str(va)
                    sb = str(vb)
                    if op == "==": return (sa == sb)
                    elif op == "!=": return (sa != sb)
                    elif op == "contains": return (sb in sa)
                    elif op == "is empty": return (len(sa.strip()) == 0)
                return False

            res_a = eval_sub_cond(step.get("var_a", "$val1"), step.get("op_a", "=="), step.get("val_a", "1"))
            logic = str(step.get("logic_gate", "OR")).upper()
            if step.get("enable_cond_b", True):
                res_b = eval_sub_cond(step.get("var_b", "$val2"), step.get("op_b", "=="), step.get("val_b", "1"))
                final_res = (res_a and res_b) if logic == "AND" else (res_a or res_b)
            else:
                final_res = res_a

            self.variables["$last_condition"] = final_res
            return final_res

        elif st_type == "timer":
            tname = str(step.get("timer_name", "timer_1")).lstrip("$")
            mode = str(step.get("mode", "check")).lower()

            if mode == "reset":
                self.timers[tname] = time.perf_counter()
                return True

            elif mode == "read":
                start_t = self.timers.get(tname, time.perf_counter())
                elapsed_ms = int((time.perf_counter() - start_t) * 1000.0)
                vn = str(step.get("var_name", "elapsed_ms")).lstrip("$")
                self.variables[vn] = elapsed_ms
                self.variables["$" + vn] = elapsed_ms
                return True

            else:  # "check" (non-blocking cooldown / threshold check)
                raw_thresh = self._resolve_coord(step.get("threshold_ms", 3000), default=3000)
                thresh_ms = max(0, int(raw_thresh))
                auto_reset = bool(step.get("auto_reset", True))

                start_t = self.timers.get(tname)
                if start_t is None:
                    # First evaluation starts the timer
                    start_t = time.perf_counter()
                    self.timers[tname] = start_t

                elapsed_ms = (time.perf_counter() - start_t) * 1000.0
                is_elapsed = elapsed_ms >= thresh_ms

                if is_elapsed and auto_reset:
                    self.timers[tname] = time.perf_counter()

                self.variables[f"${tname}_elapsed_ms"] = int(elapsed_ms)
                self.variables["$last_timer_elapsed"] = is_elapsed
                return is_elapsed

        elif st_type in ("ai_vision", "ai_action"):
            return self._execute_ai_vision_step(step)

        elif st_type == "hotkey":
            combo = step.get("combo", "")
            cad_action = step.get("cad_action", "taskmgr")
            if combo:
                self.simulator.hotkey(combo, cad_action=cad_action)
            return True

        elif st_type == "stop_playback":
            self.stop()
            return False

        return True

    def _execute_ai_vision_step(self, step: Dict[str, Any]) -> bool:
        """
        Executes a multimodal AI vision action using local Vision-Language-Action (VLA)
        models (UI-TARS, Qwen2-VL, ShowUI) or fallback heuristic simulation.
        Recreates multi-step recorded actions with visual reasoning and nuance handling.
        """
        import base64
        import io
        import json
        import re
        import urllib.request
        from app.core.key_catalog import get_vk_for_key

        prompt = str(step.get("prompt", "Find and click target element"))
        mode = str(step.get("mode", "multi_step")).lower()
        server_url = str(step.get("server_url", "http://localhost:11434/v1")).rstrip("/")
        model_name = str(step.get("model_name", "ui-tars-7b"))
        max_steps = max(1, min(20, int(step.get("max_steps", 5))))
        step_delay_s = max(0.05, int(step.get("step_delay_ms", 300)) / 1000.0)
        reg_mode = step.get("region_mode", "fullscreen")
        mock_fallback = bool(step.get("mock_fallback", True))

        bbox = None
        if reg_mode == "bounding_box":
            rx = int(step.get("region_x", 0))
            ry = int(step.get("region_y", 0))
            rw = int(step.get("region_w", 800))
            rh = int(step.get("region_h", 600))
            bbox = (rx, ry, rw, rh)

        # Helper: Capture screenshot and return base64 string
        def capture_frame():
            try:
                import cv2
                bgra, left, top, orig_w, orig_h = capture_screen_win32_bgra(bbox=bbox)
                if bgra is None:
                    return None, 1920, 1080
                # Scale down if 4K to speed up local inference
                if max(orig_w, orig_h) > 1920:
                    factor = 1920.0 / max(orig_w, orig_h)
                    bgra = cv2.resize(bgra, (int(orig_w * factor), int(orig_h * factor)), interpolation=cv2.INTER_AREA)
                ret, buf = cv2.imencode(".jpg", bgra, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
                if not ret:
                    return None, orig_w, orig_h
                return base64.b64encode(buf).decode("utf-8"), orig_w, orig_h
            except Exception:
                return None, 1920, 1080

        # Helper: Call local OpenAI/Ollama/vLLM vision API
        def call_vlm(b64_img, orig_w, orig_h, substep):
            system_prompt = (
                "You are an expert desktop GUI automation vision agent. Given a screenshot and task prompt, "
                "decide what action to take next to accomplish the goal with full nuance handling "
                "(e.g. dismissing unexpected popups, waiting for loaders, clicking dynamic buttons). "
                "Output ONLY a raw JSON object with this schema:\n"
                "{\n"
                '  "actions": [\n'
                '    {"type": "click"|"dblclick"|"rightclick"|"move", "x": int, "y": int},\n'
                '    {"type": "type", "text": str},\n'
                '    {"type": "press", "key": str},\n'
                '    {"type": "wait", "ms": int}\n'
                "  ],\n"
                '  "status": "continue" | "done",\n'
                '  "found": true | false,\n'
                '  "reason": "Brief note on observation or nuance"\n'
                "}"
            )
            req_data = {
                "model": model_name,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": f"Instruction: {prompt}\nScreen Size: {orig_w}x{orig_h}\nSubstep: {substep + 1}/{max_steps}"},
                            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64_img}"}}
                        ]
                    }
                ],
                "temperature": 0.1,
                "max_tokens": 512,
            }
            target_url = f"{server_url}/chat/completions"
            body = json.dumps(req_data).encode("utf-8")
            req = urllib.request.Request(
                target_url,
                data=body,
                headers={"Content-Type": "application/json", "User-Agent": "Macrow-Player"},
            )
            with urllib.request.urlopen(req, timeout=10.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                content = data["choices"][0]["message"]["content"]
                return _parse_vlm_content(content, orig_w, orig_h)

        def _parse_vlm_content(raw_text: str, sw: int, sh: int):
            raw_text = raw_text.strip()
            # 1. Try finding complete JSON structure with "actions"
            json_match = re.search(r'\{[\s\S]*"actions"[\s\S]*\}', raw_text)
            if json_match:
                try:
                    data = json.loads(json_match.group(0))
                    if "actions" in data and isinstance(data["actions"], list):
                        for act in data["actions"]:
                            if "point" in act and isinstance(act["point"], (list, tuple)) and len(act["point"]) >= 2:
                                act["x"] = act["point"][0]
                                act["y"] = act["point"][1]
                            if "x" in act and "y" in act:
                                ax = float(act["x"])
                                ay = float(act["y"])
                                if 0 <= ax <= 1000 and 0 <= ay <= 1000 and (sw > 1000 or sh > 1000):
                                    act["x"] = int(round((ax / 1000.0) * sw))
                                    act["y"] = int(round((ay / 1000.0) * sh))
                                else:
                                    act["x"] = int(round(ax))
                                    act["y"] = int(round(ay))
                        return data
                except Exception:
                    pass

            # 2. Try parsing UI-TARS action syntax: Action: click(...) or click(point=[...])
            actions = []
            for m in re.finditer(r'(click|dblclick|double_click|right_click|rightclick|move)\s*\(([^)]*)\)', raw_text, re.IGNORECASE):
                act_name = m.group(1).lower().replace("_", "")
                if act_name == "doubleclick":
                    act_name = "dblclick"
                args_str = m.group(2)

                pt_m = re.search(r'point\s*=\s*\[\s*(\d+)\s*,\s*(\d+)\s*\]', args_str)
                if pt_m:
                    x, y = int(pt_m.group(1)), int(pt_m.group(2))
                else:
                    xm = re.search(r'x\s*=\s*(\d+)', args_str)
                    ym = re.search(r'y\s*=\s*(\d+)', args_str)
                    if xm and ym:
                        x, y = int(xm.group(1)), int(ym.group(2))
                    else:
                        box_m = re.search(r'\[\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\]', args_str)
                        if box_m:
                            y1, x1, y2, x2 = map(int, box_m.groups())
                            x, y = (x1 + x2) // 2, (y1 + y2) // 2
                        else:
                            continue

                if 0 <= x <= 1000 and 0 <= y <= 1000 and (sw > 1000 or sh > 1000):
                    x = int(round((x / 1000.0) * sw))
                    y = int(round((y / 1000.0) * sh))
                actions.append({"type": act_name, "x": x, "y": y})

            for m in re.finditer(r'type\s*\(\s*(?:text\s*=\s*)?["\']([^"\']+)["\']\s*\)', raw_text, re.IGNORECASE):
                actions.append({"type": "type", "text": m.group(1)})

            for m in re.finditer(r'press\s*\(\s*(?:key\s*=\s*)?["\']?([a-zA-Z0-9_-]+)["\']?\s*\)', raw_text, re.IGNORECASE):
                actions.append({"type": "press", "key": m.group(1)})

            if actions:
                return {
                    "actions": actions,
                    "status": "done",
                    "found": True,
                    "reason": "Parsed from UI-TARS action syntax",
                }
            return None

        # Loop execution (multi-step or single step)
        total_substeps = max_steps if mode == "multi_step" else 1
        executed_actions_count = 0
        overall_success = False

        for substep in range(total_substeps):
            if self._stop_requested.is_set():
                return False
            while self._pause_requested.is_set():
                if self._stop_requested.is_set():
                    return False
                time.sleep(0.05)

            b64_img, sw, sh = capture_frame()
            parsed = None

            if b64_img:
                try:
                    parsed = call_vlm(b64_img, sw, sh, substep)
                except Exception as ex:
                    logger.info(f"[AI Vision] Local VLM server ({server_url}) not reachable: {ex}")
                    parsed = None

            # Offline Fallback / Heuristic Simulation
            if parsed is None:
                if not mock_fallback:
                    self.variables["$ai_found"] = 0
                    return False
                p_lower = prompt.lower()
                sim_actions = []
                cur_x = self.variables.get("$last_x", 960)
                cur_y = self.variables.get("$last_y", 540)

                if "dblclick" in p_lower or "double click" in p_lower:
                    sim_actions.append({"type": "dblclick", "x": cur_x, "y": cur_y})
                elif "right click" in p_lower:
                    sim_actions.append({"type": "rightclick", "x": cur_x, "y": cur_y})
                elif "click" in p_lower:
                    sim_actions.append({"type": "click", "x": cur_x, "y": cur_y})

                if "type" in p_lower:
                    m_type = re.search(r"type\s+['\"]?([^'\"]+)['\"]?", p_lower)
                    text_to_type = m_type.group(1) if m_type else "test"
                    sim_actions.append({"type": "type", "text": text_to_type})

                if "press" in p_lower or "enter" in p_lower or "space" in p_lower:
                    k = "enter" if "enter" in p_lower else ("space" if "space" in p_lower else "tab")
                    sim_actions.append({"type": "press", "key": k})

                if not sim_actions:
                    sim_actions.append({"type": "wait", "ms": 200})

                parsed = {
                    "actions": sim_actions,
                    "status": "done" if substep >= (total_substeps - 1) else "continue",
                    "found": True,
                    "reason": f"Fallback simulation executed for '{prompt}'",
                }

            # Execute parsed actions
            actions = parsed.get("actions", [])
            for act in actions:
                if self._stop_requested.is_set():
                    return False
                a_type = act.get("type", "wait").lower()
                if a_type in ("click", "dblclick", "rightclick", "move"):
                    ax = int(act.get("x", sw // 2))
                    ay = int(act.get("y", sh // 2))
                    if bbox:
                        ax += bbox[0]
                        ay += bbox[1]
                    self.variables["$ai_x"] = ax
                    self.variables["$ai_y"] = ay
                    self.variables["$last_x"] = ax
                    self.variables["$last_y"] = ay
                    if a_type == "click":
                        self.simulator.click(ax, ay, button="left")
                    elif a_type == "dblclick":
                        self.simulator.double_click(ax, ay, button="left")
                    elif a_type == "rightclick":
                        self.simulator.click(ax, ay, button="right")
                    elif a_type == "move":
                        self.simulator.move_to(ax, ay)
                    executed_actions_count += 1

                elif a_type == "type":
                    t_str = str(act.get("text", ""))
                    if t_str:
                        self.simulator.type_text(t_str)
                    executed_actions_count += 1

                elif a_type == "press":
                    k_str = str(act.get("key", "enter"))
                    vk = get_vk_for_key(k_str) or 13
                    self.simulator.key_press(vk)
                    executed_actions_count += 1

                elif a_type == "wait":
                    ms = max(10, int(act.get("ms", 200)))
                    time.sleep(ms / 1000.0)

            overall_success = bool(parsed.get("found", True))
            status = parsed.get("status", "done")
            if status == "done" or mode != "multi_step":
                break

            time.sleep(step_delay_s)

        self.variables["$ai_found"] = 1 if overall_success else 0
        self.variables["$ai_steps_taken"] = executed_actions_count
        return overall_success

