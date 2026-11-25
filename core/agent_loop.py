import re
import time
from control.os_actions import (
    execute_action,
    focus_window,
    get_foreground_window_title,
    get_system_snapshot,
)
from control.screen_vision import capture_screen_bytes
from core.brain import (
    DiabloBrain,
    detect_command_language,
    needs_screen_image,
    needs_system_telemetry,
)
from memory.memory_manager import MemoryManager


def parse_done_flag(decision: dict) -> bool:
    val = decision.get("done")
    if val is None:
        act = decision.get("action", {})
        act_type = str(act.get("action", "none")).lower().strip()
        steps = decision.get("steps", [])
        return (act_type in ("none", "", "stop")) and len(steps) == 0
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        return val.strip().lower() in ("true", "1", "yes", "done", "finished")
    return bool(val)


def has_unfulfilled_intent(req: str, step: int, step_log: list, act_type: str) -> bool:
    if act_type in ("none", "") and step == 1:
        return False

    low = req.lower()
    joined_log = " ".join(step_log).lower()

    if "missing_app:" in joined_log:
        return False

    has_conjunction = any(c in low for c in (" and ", " aur ", " then ", " fir ", " phir ", " & ", " ke baad "))
    app_open_intent = any(re.search(rf"\b{w}\b", low) for w in ("open", "khol", "kholo", "launch", "start", "chalao"))
    message_intent = any(re.search(rf"\b{w}\b", low) for w in ("message", "msg", "send", "bhej", "bhejo", "text"))
    search_intent = any(re.search(rf"\b{w}\b", low) for w in ("search", "dhoondo", "khojo", "find"))
    play_intent = any(re.search(rf"\b{w}\b", low) for w in ("play", "chalao", "sunao"))
    type_intent = any(re.search(rf"\b{w}\b", low) for w in ("type", "write", "likho", "code", "script"))

    if act_type == "open_app" and (has_conjunction or message_intent or search_intent or play_intent or type_intent):
        return True

    if message_intent and step < 5:
        has_sent = ("pressed enter" in joined_log) or ("and pressed enter" in joined_log)
        if not has_sent:
            return True

    if (search_intent or app_open_intent) and play_intent and step < 4:
        has_played = any(w in joined_log for w in ("clicked", "pressed enter", "typed"))
        if not has_played:
            return True

    return False


class DiabloAgent:
    def __init__(self, max_steps: int = 8):
        self.brain = DiabloBrain()
        self.memory = MemoryManager()
        self.max_steps = max_steps

    def run(self, user_request: str, status_callback=None) -> str:
        req = (user_request or "").strip()
        if not req:
            return "Awaiting your command."

        cmd_lang = detect_command_language(req)
        self.memory.add("user", req)

        # Auto-detect explicit user corrections so Diablo self-corrects and remembers
        if any(w in req.lower() for w in ("wrong", "galat", "not that", "nahi", "actually ", "instead", "spelling is")):
            recent_ctx = self.memory.get_recent_context(limit=3)
            self.memory.add_lesson(f"Correction from operator: '{req}' (after: {recent_ctx.splitlines()[-2] if len(recent_ctx.splitlines()) >= 2 else ''})")

        memory_ctx = self.memory.get_full_memory_context(query=req, limit=6)
        step_log = []
        final_reply = "Done."
        active_target_app = ""
        task_success = True

        for step in range(1, self.max_steps + 1):
            if status_callback and step > 1:
                status_callback(f"DIABLO: Step {step}...")

            joined_prev = "\n".join(step_log)
            use_telemetry = needs_system_telemetry(req, joined_prev)
            use_image = needs_screen_image(req, joined_prev)

            sys_snapshot = get_system_snapshot(req) if use_telemetry else ""

            if use_image:
                try:
                    img_bytes, sw, sh = capture_screen_bytes()
                except Exception as e:
                    print(f"[AGENT] Screen capture note: {e}")
                    img_bytes, sw, sh = b"", 1920, 1080
            else:
                img_bytes, sw, sh = b"", 1920, 1080

            decision = self.brain.think(
                req,
                memory_ctx,
                joined_prev,
                img_bytes,
                system_snapshot=sys_snapshot,
            )

            reply = decision.get("reply", "")
            done = parse_done_flag(decision)
            remember = decision.get("remember")

            if isinstance(remember, dict) and remember.get("key") and remember.get("value"):
                self.memory.set_fact(remember["key"], remember["value"])

            if reply:
                final_reply = reply

            actions_to_run = []
            raw_steps = decision.get("steps")
            if isinstance(raw_steps, list) and len(raw_steps) > 0:
                for sub in raw_steps[:5]:
                    if isinstance(sub, dict) and str(sub.get("action", "none")).lower().strip() not in ("", "none"):
                        actions_to_run.append(sub)
            else:
                single_act = decision.get("action", {"action": "none"})
                if isinstance(single_act, dict) and str(single_act.get("action", "none")).lower().strip() not in ("", "none"):
                    actions_to_run.append(single_act)

            last_act_type = "none"
            missing_detected = False
            needs_correction = False

            for act in actions_to_run:
                act_type = str(act.get("action", "none")).lower().strip()
                last_act_type = act_type

                if act_type in ("open_app", "focus_window") and act.get("target"):
                    active_target_app = str(act.get("target")).strip()

                # Auto-correct window focus before sending keystrokes/clicks to an app
                if act_type in ("type", "hotkey", "press") and active_target_app:
                    fg = get_foreground_window_title().lower()
                    if "diablo" in fg or not fg:
                        focused = focus_window(active_target_app)
                        if focused:
                            self.memory.add_lesson(f"Auto-refocused '{active_target_app}' when focus drifted to '{fg or 'Desktop'}'.")

                try:
                    result = execute_action(act, sw, sh)
                except Exception as ex:
                    result = f"Action {act_type} error: {ex}"
                    task_success = False
                    needs_correction = True
                    print(f"[ACTION WARN] {result}")

                step_log.append(f"Step {step} ({act_type}): {result}")
                if "missing_app:" in result.lower():
                    missing_detected = True
                if "not found" in result.lower() or "failed" in result.lower():
                    needs_correction = True
                if status_callback:
                    status_callback(f"DIABLO: {result}")

                if act_type in ("open_app", "open_url"):
                    time.sleep(0.35)
                elif act_type != "wait":
                    time.sleep(0.15)

            if (missing_detected or needs_correction) and step < self.max_steps:
                continue

            if has_unfulfilled_intent(req, step, step_log, last_act_type):
                done = False

            if done or len(actions_to_run) == 0:
                break

        self.memory.add("diablo", final_reply)
        self.memory.record_command_execution(req, cmd_lang, step_log, final_reply, task_success)
        return final_reply
