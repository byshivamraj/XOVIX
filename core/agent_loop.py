import re
import time
from control.os_actions import execute_action
from control.screen_vision import capture_screen_bytes
from core.brain import DiabloBrain, needs_screen_vision
from memory.memory_manager import MemoryManager


def parse_done_flag(decision: dict) -> bool:
    val = decision.get("done")
    if val is None:
        act = decision.get("action", {})
        act_type = str(act.get("action", "none")).lower().strip()
        return act_type in ("none", "", "stop")
    if isinstance(val, bool):
        return val
    if isinstance(val, str):
        clean = val.strip().lower()
        return clean in ("true", "1", "yes", "done", "finished")
    return bool(val)


def has_unfulfilled_intent(req: str, step: int, step_log: list) -> bool:
    """Intelligently detects whether a multi-intent request still has pending actions."""
    low = req.lower()

    # Multi-action connectors or command chains
    has_conjunction = any(c in low for c in (" and ", " aur ", " then ", " fir ", " phir ", " & ", "+", " ke baad "))
    
    # Check if app open was requested alongside other actions
    app_open_intent = any(w in low for w in ("open", "khol", "launch", "start", "chalao"))
    
    # Specific secondary actions
    message_intent = any(w in low for w in ("message", "msg", "send", "bhej", "text", "bhejo"))
    search_intent = any(w in low for w in ("search", "dhoondo", "khojo", "find"))
    play_intent = any(w in low for w in ("play", "chalao", "sunao"))
    type_intent = any(w in low for w in ("type", "write", "likho", "code", "script"))

    joined_log = " ".join(step_log).lower()

    # Rule 1: Step 1 after open_app can never finish if user wanted more
    if step == 1 and (has_conjunction or message_intent or search_intent or play_intent or type_intent):
        return True

    # Rule 2: If message/send intent was asked, ensure a typing step actually happened
    if message_intent:
        has_sent_msg = ("typed '" in joined_log and "searched" in joined_log) or (joined_log.count("typed '") >= 2) or ("typed '" in joined_log and "enter" in joined_log)
        if not has_sent_msg and step < 4:
            return True

    # Rule 3: If search + play intent was asked, ensure play or selection action occurred
    if (search_intent or app_open_intent) and play_intent:
        has_played = any(w in joined_log for w in ("clicked", "pressed enter", "typed"))
        if not has_played and step < 3:
            return True

    # Rule 4: If code creation or write intent was asked
    if type_intent and "code" in low:
        has_saved_or_typed = ("saved file" in joined_log) or ("typed" in joined_log)
        if not has_saved_or_typed and step < 3:
            return True

    return False


class DiabloAgent:
    def __init__(self, max_steps: int = 10):
        self.brain = DiabloBrain()
        self.memory = MemoryManager()
        self.max_steps = max_steps

    def run(self, user_request: str, status_callback=None) -> str:
        req = (user_request or "").strip()
        if not req:
            return "Awaiting your command."

        # Record user input in persistent memory
        self.memory.add("user", req)
        memory_ctx = self.memory.get_full_memory_context()
        step_log = []
        final_reply = "Task completed."

        for step in range(1, self.max_steps + 1):
            if status_callback and step > 1:
                status_callback(f"DIABLO: Executing step {step}...")

            # Only capture live screen view if this step actually requires visual inspection
            if needs_screen_vision(req, "\n".join(step_log)):
                try:
                    img_bytes, sw, sh = capture_screen_bytes()
                except Exception as e:
                    print(f"[AGENT] Screen capture note: {e}")
                    img_bytes, sw, sh = b"", 1920, 1080
            else:
                img_bytes, sw, sh = b"", 1920, 1080

            # Consult brain
            decision = self.brain.think(req, memory_ctx, "\n".join(step_log), img_bytes)

            reply = decision.get("reply", "")
            action = decision.get("action", {"action": "none"})
            done = parse_done_flag(decision)
            remember = decision.get("remember")

            # Store any learned facts
            if isinstance(remember, dict) and remember.get("key") and remember.get("value"):
                self.memory.set_fact(remember["key"], remember["value"])
                print(f"[MEMORY] Learned fact: {remember['key']} -> {remember['value']}")

            if reply:
                final_reply = reply

            act_type = str(action.get("action", "none")).lower().strip()
            if act_type and act_type != "none":
                try:
                    result = execute_action(action, sw, sh)
                except Exception as ex:
                    result = f"Action {act_type} error: {ex}"
                    print(f"[ACTION WARN] {result}")

                step_log.append(f"Step {step}: {act_type} -> {result}")
                if status_callback:
                    status_callback(f"DIABLO: {result}")

                # Wait for target application / window to fully open and render on screen
                if act_type == "open_app":
                    time.sleep(2.5)
                elif act_type in ("search_app", "search"):
                    time.sleep(1.2)
                else:
                    time.sleep(0.3)

            # Prevent premature termination if user requested compound multi-step action
            if has_unfulfilled_intent(req, step, step_log):
                done = False

            # If task is marked finished or no further action needed
            if done or act_type == "none":
                break

        # Save AI's final answer to persistent history
        self.memory.add("diablo", final_reply)
        return final_reply
