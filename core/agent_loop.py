import re
import threading
import time
from control.os_actions import (
    APP_ALIASES,
    execute_action,
    focus_window,
    get_foreground_window_title,
    get_system_snapshot,
)
from control.screen_vision import capture_screen_region, compute_frame_hash, hamming_distance
from control.ui_reader import format_ui_map, read_window_elements
from core.app_permissions import APP_PERMS
from core.brain import (
    DiabloBrain,
    detect_command_language,
    needs_screen_image,
    needs_system_telemetry,
)
from memory.memory_manager import MemoryManager

# Actions routed to Diablo's own Hub/UI controller instead of raw OS pyautogui
CUSTOM_ACTION_PREFIXES = (
    "create_reminder", "list_reminders", "delete_reminder",
    "email_list", "email_draft", "email_send",
    "place_call", "manage_contact",
    "trade_quote", "trade_watch", "trade_list", "trade_record",
    "set_theme", "set_shape", "toggle_mini_avatar",
    "open_hub", "open_remote", "toggle_cam", "toggle_cursor", "toggle_mic",
)

HIGH_IMPACT_ACTIONS = {"email_send", "place_call"}


def _sleep_check(seconds: float, cancel_event: threading.Event | None) -> bool:
    if cancel_event is not None:
        return cancel_event.wait(timeout=max(0.0, seconds))
    time.sleep(max(0.0, seconds))
    return False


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


def _is_explicit_correction(req: str) -> bool:
    """Detects real user corrections / 'do this next time' instructions without spamming casual words."""
    low = (req or "").lower().strip()
    patterns = (
        r"\b(no|nahi|nope)\s*,?\s*(i said|not that|wrong|galat|instead|maine kaha|wo nahi|woh nahi)\b",
        r"\b(you got it wrong|that'?s wrong|wrong app|wrong person|wrong tab|galat kiya|galat hai)\b",
        r"\b(don'?t do that|never do that|stop doing that|spelling is|naam hai)\b",
        r"\bnot \w+,?\s*(?:open|click|send|use|it'?s|i meant)\b",
        r"\binstead (?:of|open|click|use|send)\b",
        r"\b(i said|maine kaha|from next time|next time|remember that|remember this|yaad rakh)\b",
    )
    return any(re.search(p, low) for p in patterns)


def has_unfulfilled_intent(req: str, step: int, step_log: list, act_type: str) -> bool:
    if act_type in ("none", ""):
        return False
    low = req.lower()
    joined_log = " ".join(step_log).lower()
    if "missing_app:" in joined_log or "awaiting_confirmation" in joined_log:
        return False

    has_conjunction = any(c in low for c in (" and ", " aur ", " then ", " fir ", " phir ", " & ", " ke baad "))
    app_open_intent = any(re.search(rf"\b{w}\b", low) for w in ("open", "khol", "kholo", "launch", "start", "chalao"))
    message_intent = any(re.search(rf"\b{w}\b", low) for w in ("message", "msg", "send", "bhej", "bhejo", "text"))
    call_intent = any(re.search(rf"\b{w}\b", low) for w in ("call", "dial", "ring", "voice call", "video call"))
    search_intent = any(re.search(rf"\b{w}\b", low) for w in ("search", "dhoondo", "khojo", "find"))
    play_intent = any(re.search(rf"\b{w}\b", low) for w in ("play", "chalao", "sunao"))
    type_intent = any(re.search(rf"\b{w}\b", low) for w in ("type", "write", "likho", "code", "script"))

    already_acted_inside = any(
        w in joined_log
        for w in ("opened web url", "typed ", "pressed ", "clicked ", "saved file", "system volume", "system audio", "reminder", "email", "quote", "call")
    )

    if act_type == "open_app" and not already_acted_inside and (has_conjunction or message_intent or call_intent or search_intent or play_intent or type_intent):
        return True
    if message_intent and "email" not in low and step < 6:
        if "pressed enter" not in joined_log:
            return True
    if call_intent and "remind" not in low and step < 5:
        if "clicked" not in joined_log or "screen_unchanged" in joined_log.split("\n")[-1]:
            return True
    if (search_intent or app_open_intent) and play_intent and step < 5:
        if not any(w in joined_log for w in ("clicked", "pressed enter", "youtube.com/watch")) and ("first" in low or "video" in low or "song" in low):
            return True
    return False


class DiabloAgent:
    def __init__(self, max_steps: int = 12, custom_action_handler=None, confirm_handler=None):
        self.brain = DiabloBrain()
        self.memory = MemoryManager()
        self.max_steps = max_steps
        self.custom_action_handler = custom_action_handler
        self.confirm_handler = confirm_handler
        self._lock = threading.Lock()
        self._active_cancel = None
        self.is_running = False
        self._last_visual_time = 0.0
        self._last_user_app_title = ""
        self._pending_help: dict | None = None

    def cancel_current(self):
        with self._lock:
            if self._active_cancel is not None:
                self._active_cancel.set()

    def run(
        self,
        user_request: str,
        status_callback=None,
        cancel_event: threading.Event | None = None,
    ) -> str:
        req = (user_request or "").strip()
        if not req:
            return "Awaiting your command."

        ev = cancel_event or threading.Event()
        with self._lock:
            self._active_cancel = ev
            self.is_running = True

        cmd_lang = detect_command_language(req)
        self.memory.add("user", req)

        # Remember the last non-Diablo window so "click that button" / "open archived" hits the right app!
        fg_initial = get_foreground_window_title()
        if fg_initial and not any(x in fg_initial.lower() for x in ("diablo ai", "diablo mini", "diablo avatar")):
            self._last_user_app_title = fg_initial

        # Ask-Once / Remember-Forever: if Diablo asked how to do something and user is now explaining, save it permanently!
        if self._pending_help and (time.time() - float(self._pending_help.get("ts", 0)) < 300.0):
            ph = self._pending_help
            self._pending_help = None
            if len(req.split()) >= 2 and not req.lower().strip() in ("cancel", "stop", "skip", "leave it", "never mind"):
                self.memory.record_workflow(ph.get("app", "general"), ph.get("goal", ""), req)
                self.memory.add_lesson(f"Taught workflow [{ph.get('app')}] for '{ph.get('goal')}': {req[:120]}")
                # Re-frame so the AI executes using the user's answer right away!
                req_for_context = f"{ph.get('goal')} (USER INSTRUCTIONS TO FOLLOW & REMEMBER: {req})"
            else:
                req_for_context = req
        else:
            req_for_context = req

        # Smarter self-correction capture when user explicitly corrects Diablo or teaches a workflow
        if _is_explicit_correction(req):
            recent_ctx = self.memory.get_recent_context(limit=4)
            lines = [ln for ln in recent_ctx.splitlines() if ln.strip()]
            prev = lines[-2] if len(lines) >= 2 else ""
            # Also save as a persistent lesson so it surfaces in memory even on future unrelated phrasing
            self.memory.add_lesson(f"User correction ({self._last_user_app_title or 'PC'}): '{req[:140]}' (after: '{prev[:90]}').")
            self.memory.record_mistake(
                command=prev,
                failed_action="operator_correction",
                error=req,
                avoid_rule=f"Follow operator correction: '{req[:140]}' (after '{prev[:80]}').",
            )

        memory_ctx = self.memory.get_full_memory_context(query=req, limit=6)
        step_log: list[str] = []
        executed_actions: list[dict] = []
        opened_targets: set[str] = set()
        final_reply = "Done."
        active_target_app = ""
        task_success = True
        unresolved_failure = False
        last_error_reason = ""
        last_fail_sig = ""
        repeat_fail_streak = 0
        last_failure_meta: dict | None = None
        cancelled = False
        force_vision_next = False
        verify_recipient_next = False
        seen_action_sigs: dict[str, int] = {}

        try:
            for step in range(1, self.max_steps + 1):
                if ev.is_set():
                    cancelled = True
                    break
                if status_callback and step > 1:
                    status_callback(f"DIABLO: Step {step}...")

                # Keep last user app focused before Step 1/2+ screenshots & clicks (never click Diablo itself!)
                target_to_focus = active_target_app or self._last_user_app_title
                if target_to_focus:
                    fg_now = get_foreground_window_title().lower()
                    if (step > 1 or any(w in req.lower() for w in ("click", "button", "archived", "archive", "left side", "right side", "this", "that"))) and ("diablo" in fg_now or not fg_now):
                        focus_window(target_to_focus)

                joined_prev = "\n".join(step_log)
                brain_step_log = joined_prev
                if verify_recipient_next:
                    brain_step_log += (
                        "\n[VERIFY RECIPIENT]: Check the live screenshot carefully before clicking or typing a message. "
                        "Select ONLY the exact requested person's DM row (NEVER a public #channel or server chat). "
                        "Only send the message after the open chat header matches that person."
                    )
                    verify_recipient_next = False
                last_vis_age = time.time() - self._last_visual_time
                use_telemetry = needs_system_telemetry(req, joined_prev)
                use_image = force_vision_next or needs_screen_image(req, joined_prev, last_vis_age)
                force_vision_next = False

                sys_snapshot = get_system_snapshot(req_for_context) if use_telemetry else ""
                # Fast millisecond UI Automation map of the active window (cached <1ms warm!)
                ui_map_str = ""
                if use_image or any(w in req_for_context.lower() for w in ("click", "button", "archived", "archive", "tab", "menu", "icon", "channel", "settings", "sidebar")):
                    try:
                        ui_info = read_window_elements(query=req_for_context, max_items=44)
                        ui_map_str = format_ui_map(ui_info)
                    except Exception:
                        pass
                img_bytes, ox, oy, sw, sh = b"", 0, 0, 1920, 1080
                before_hash = ""
                if use_image:
                    try:
                        # 960px @ q58 uploads faster while keeping icons/labels crisp
                        img_bytes, ox, oy, sw, sh = capture_screen_region(max_width=960, quality=58, monitor_index=1)
                        before_hash = compute_frame_hash(img_bytes)
                        self._last_visual_time = time.time()
                    except Exception as e:
                        print(f"[AGENT] Screen capture note: {e}")

                if ev.is_set():
                    cancelled = True
                    break

                decision = self.brain.think(
                    req_for_context,
                    memory_ctx,
                    brain_step_log,
                    img_bytes,
                    system_snapshot=sys_snapshot,
                    attach_image=use_image,
                    last_visual_age_sec=last_vis_age,
                    ui_map=ui_map_str,
                )

                if ev.is_set():
                    cancelled = True
                    break

                reply = decision.get("reply", "")
                done = parse_done_flag(decision)
                remember = decision.get("remember")
                vision_used = bool(decision.get("_vision_used", False))

                if isinstance(remember, dict) and remember.get("key") and remember.get("value"):
                    self.memory.set_fact(remember["key"], remember["value"])

                if reply:
                    final_reply = reply
                if decision.get("needs_user_help"):
                    self._pending_help = {
                        "app": active_target_app or self._last_user_app_title or "general",
                        "goal": req,
                        "ts": time.time(),
                    }
                    done = True

                actions_to_run = []
                raw_steps = decision.get("steps")
                single_act = decision.get("action", {"action": "none"})
                single_valid = (
                    isinstance(single_act, dict)
                    and str(single_act.get("action", "none")).lower().strip() not in ("", "none")
                )

                if isinstance(raw_steps, list) and len(raw_steps) > 0:
                    cleaned_steps = [
                        sub for sub in raw_steps[:6]
                        if isinstance(sub, dict) and str(sub.get("action", "none")).lower().strip() not in ("", "none")
                    ]
                    if single_valid and cleaned_steps:
                        s0 = str(single_act.get("action", "")).lower().strip()
                        r0 = str(cleaned_steps[0].get("action", "")).lower().strip()
                        if s0 != r0 or single_act.get("target") != cleaned_steps[0].get("target"):
                            cleaned_steps.insert(0, single_act)
                    elif single_valid and not cleaned_steps:
                        cleaned_steps.append(single_act)
                    actions_to_run = cleaned_steps[:6]
                elif single_valid:
                    actions_to_run.append(single_act)

                last_act_type = "none"
                missing_detected = False
                needs_correction = False
                paused_for_vision = False

                # HARD RECIPIENT-VERIFICATION GUARD (applied UPFRONT before executing the batch!):
                # Never allow a blind search -> Enter -> message sequence (prevents #vip-chat DM mis-sends!)
                req_low = req.lower()
                is_msg_req = any(
                    re.search(rf"\b{w}\b", req_low)
                    for w in ("dm", "message", "msg", "text", "send", "call", "dial", "ring", "bhej", "bhejo", "discord", "whatsapp", "telegram", "slack", "instagram")
                )
                guard_cut_idx = None
                for gi, gact in enumerate(actions_to_run):
                    gt = str(gact.get("action", "")).lower().strip()
                    if gt == "hotkey":
                        ghk = [str(k).lower().strip() for k in (gact.get("keys") or [])]
                        if ("ctrl" in ghk or "control" in ghk) and ("k" in ghk or "f" in ghk):
                            later_types = [
                                ti for ti in range(gi + 1, len(actions_to_run))
                                if str(actions_to_run[ti].get("action", "")).lower().strip() == "type"
                            ]
                            if len(later_types) >= 2 or (later_types and is_msg_req):
                                first_ti = later_types[0]
                                actions_to_run[first_ti] = dict(actions_to_run[first_ti])
                                actions_to_run[first_ti]["enter"] = False
                                guard_cut_idx = first_ti
                                break
                if guard_cut_idx is None:
                    type_indices = [
                        ti for ti, gact in enumerate(actions_to_run)
                        if str(gact.get("action", "")).lower().strip() == "type"
                    ]
                    if len(type_indices) >= 2 and is_msg_req:
                        first_ti = type_indices[0]
                        actions_to_run[first_ti] = dict(actions_to_run[first_ti])
                        actions_to_run[first_ti]["enter"] = False
                        guard_cut_idx = first_ti
                if guard_cut_idx is not None:
                    actions_to_run = actions_to_run[: guard_cut_idx + 1]
                    paused_for_vision = True
                    force_vision_next = True
                    verify_recipient_next = True

                for idx, act in enumerate(actions_to_run):
                    if ev.is_set():
                        cancelled = True
                        break

                    act_type = str(act.get("action", "none")).lower().strip()
                    last_act_type = act_type

                    # Allow text-only fallback to explicitly request live screenshot on next step!
                    if act_type == "request_vision":
                        force_vision_next = True
                        paused_for_vision = True
                        step_log.append(f"Step {step} (request_vision): Capturing live screenshot.")
                        break

                    # Respect per-app ON/OFF permissions before interacting with active window or target app
                    tgt_check = str(act.get("target") or "").strip()
                    if act_type in ("open_app", "focus_window", "open_official_app", "maximize_window", "minimize_window", "restore_window") and tgt_check:
                        if not APP_PERMS.is_allowed(tgt_check):
                            result = f"BLOCKED: AI access to '{tgt_check}' is turned OFF in Official Apps."
                            step_log.append(f"Step {step} ({act_type}): {result}")
                            final_reply = (
                                f"I won't touch {tgt_check} because you turned it OFF in Official Apps."
                                if cmd_lang == "ENGLISH"
                                else f"{tgt_check} ka access tune Official Apps mein OFF rakha hai, isliye nahi chhua."
                            )
                            done = True
                            break

                    # Prevent closing Diablo AI itself via accidental close_window!
                    if act_type == "close_window":
                        fg_chk = get_foreground_window_title().lower()
                        if "diablo ai" in fg_chk or "diablo mini" in fg_chk:
                            result = "SKIPPED: Protected Diablo AI window from accidental close_window."
                            step_log.append(f"Step {step} ({act_type}): {result}")
                            final_reply = "Kept Diablo open — tell me which app you want closed." if cmd_lang == "ENGLISH" else "Diablo ko band nahi kiya — bata kaunsa app band karna hai."
                            done = True
                            break

                    if act_type in ("open_app", "focus_window") and act.get("target"):
                        active_target_app = str(act.get("target")).strip()

                    # Prevent blind guessed coordinates when vision wasn't actually seen
                    if act_type in ("click", "double_click", "right_click", "drag") and not vision_used:
                        force_vision_next = True
                        result = "FAILED: Skipped blind screen click (vision image unavailable for this step)."
                        step_log.append(f"Step {step} ({act_type}): {result}")
                        last_failure_meta = self.brain.build_failure_reflection(req, act_type, result)
                        needs_correction = True
                        break

                    # Prevent stuck loop repeating identical action + target
                    tgt_sig = str(act.get("target") or act.get("app") or act.get("name") or "")
                    act_sig = f"{act_type}:{act.get('x','')}:{act.get('y','')}:{tgt_sig}:{act.get('text','')}:{act.get('url','')}"
                    seen_action_sigs[act_sig] = seen_action_sigs.get(act_sig, 0) + 1
                    if seen_action_sigs[act_sig] >= 3 and act_type not in ("scroll", "press", "wait"):
                        result = f"FAILED: Aborted repeated identical action '{act_type}' to avoid loop."
                        step_log.append(f"Step {step} ({act_type}): {result}")
                        unresolved_failure = True
                        task_success = False
                        last_error_reason = result
                        last_failure_meta = self.brain.build_failure_reflection(req, act_type, result)
                        repeat_fail_streak = 2
                        break

                    # Confirmation gate for high-impact real-world actions
                    needs_confirm = bool(act.get("confirm_required", False)) or act_type in HIGH_IMPACT_ACTIONS
                    if needs_confirm and self.confirm_handler is not None:
                        prompt_msg = str(act.get("confirm_prompt") or f"Allow Diablo to execute '{act_type}' ({act.get('to') or act.get('target') or ''})?").strip()
                        approved = self.confirm_handler(prompt_msg, act)
                        if not approved:
                            result = "AWAITING_CONFIRMATION: Operator did not approve this action (cancelled)."
                            step_log.append(f"Step {step} ({act_type}): {result}")
                            final_reply = "Action cancelled — waiting for your go-ahead." if cmd_lang == "ENGLISH" else "Cancel kar diya — jab confirm karoge tab kar dunga."
                            done = True
                            break

                    # Prevent duplicate app/URL relaunches within the same task
                    dedup_key = ""
                    if act_type == "open_app" and act.get("target"):
                        dedup_key = f"app:{str(act['target']).strip().lower()}"
                    elif act_type in ("open_url", "open_web") and (act.get("url") or act.get("target")):
                        dedup_key = f"url:{str(act.get('url') or act.get('target')).strip().lower()}"

                    if dedup_key and dedup_key in opened_targets:
                        if act_type == "open_app":
                            tgt = str(act["target"]).strip()
                            focus_window(tgt)
                            result = f"Already opened '{tgt}' — focused window instead of relaunching."
                        else:
                            for bname in ("chrome", "edge", "brave"):
                                if focus_window(bname):
                                    break
                            result = "Already opened target URL — focused browser window."
                        step_log.append(f"Step {step} ({act_type}): {result}")
                        continue

                    # Auto-refocus drifted window before keystrokes
                    if act_type in ("type", "hotkey", "press") and active_target_app:
                        fg = get_foreground_window_title().lower()
                        target_terms = APP_ALIASES.get(active_target_app.lower(), [active_target_app.lower()])
                        if not any(term in fg for term in target_terms):
                            focused = focus_window(active_target_app)
                            if focused:
                                self.memory.add_lesson(
                                    f"Refocused '{active_target_app}' when focus drifted to '{fg or 'Desktop'}'."
                                )
                            elif f"launched {active_target_app.lower()}" in " ".join(step_log).lower():
                                result = f"FAILED: Target window '{active_target_app}' closed or crashed before '{act_type}'."
                                step_log.append(f"Step {step} ({act_type}): {result}")
                                needs_correction = True
                                unresolved_failure = True
                                task_success = False
                                last_error_reason = result
                                last_failure_meta = self.brain.build_failure_reflection(req, act_type, result)
                                break

                    # Execute custom Hub/UI action or raw OS action
                    try:
                        if act_type in CUSTOM_ACTION_PREFIXES and self.custom_action_handler is not None:
                            result = str(self.custom_action_handler(act))
                        else:
                            result = execute_action(act, sw, sh, origin_x=ox, origin_y=oy)
                    except Exception as ex:
                        result = f"FAILED: Action {act_type} error: {ex}"
                        task_success = False
                        needs_correction = True
                        unresolved_failure = True
                        last_error_reason = result
                        last_failure_meta = self.brain.build_failure_reflection(req, act_type, result)
                        print(f"[ACTION WARN] {result}")

                    low_res = result.lower()
                    if dedup_key and "missing_app:" not in low_res and "failed:" not in low_res:
                        opened_targets.add(dedup_key)

                    # ALWAYS verify screen-change after click/click_element — even when LLM optimistically set done=True!
                    if (
                        before_hash
                        and act_type in ("click", "double_click", "click_element", "double_click_element", "click_ui")
                        and "failed" not in low_res
                    ):
                        if _sleep_check(0.24, ev):
                            cancelled = True
                            break
                        try:
                            after_img, _, _, _, _ = capture_screen_region(max_width=640, quality=50, monitor_index=1)
                            after_hash = compute_frame_hash(after_img)
                            if hamming_distance(before_hash, after_hash) <= 1:
                                result += " [SCREEN_UNCHANGED: click did nothing — do NOT claim success! Inspect fresh screenshot and try a different spot.]"
                                last_failure_meta = self.brain.build_failure_reflection(req, act_type, f"SCREEN_UNCHANGED at ({act.get('x')},{act.get('y')}) for '{req[:60]}'")
                                task_success = False
                                unresolved_failure = True
                                last_error_reason = f"Click at ({act.get('x')},{act.get('y')}) did not change the screen."
                                done = False
                                if step < self.max_steps:
                                    needs_correction = True
                                    force_vision_next = True
                                    fail_sig = f"unchanged:{act.get('x')}:{act.get('y')}"
                                    repeat_fail_streak = (repeat_fail_streak + 1) if fail_sig == last_fail_sig else 1
                                    last_fail_sig = fail_sig
                            else:
                                # Genuine visible UI change confirmed!
                                before_hash = after_hash
                        except Exception:
                            pass

                    low_res = result.lower()
                    step_log.append(f"Step {step} ({act_type}): {result}")
                    if "missing_app:" in low_res:
                        missing_detected = True
                        unresolved_failure = False
                        repeat_fail_streak = 0
                    elif "not found" in low_res or "failed:" in low_res or "error:" in low_res:
                        needs_correction = True
                        unresolved_failure = True
                        task_success = False
                        last_error_reason = result
                        last_failure_meta = self.brain.build_failure_reflection(req, act_type, result)
                        fail_sig = f"{act_type}:{act.get('target', '')}:{result[:80]}"
                        repeat_fail_streak = (repeat_fail_streak + 1) if fail_sig == last_fail_sig else 1
                        last_fail_sig = fail_sig
                    elif "screen_unchanged" in low_res:
                        # Keep unresolved_failure/task_success=False set by the verifier above!
                        pass
                    else:
                        unresolved_failure = False
                        repeat_fail_streak = 0
                        last_fail_sig = ""
                        if "skipped:" not in low_res and "blocked:" not in low_res and "already opened" not in low_res:
                            executed_actions.append(dict(act))

                    if status_callback:
                        status_callback(f"DIABLO: {result}")

                    if missing_detected or needs_correction:
                        break

                    # Pause batch after launching app/URL if remaining actions click OR type messages visually
                    if act_type in ("open_app", "open_url", "open_web", "open_official_app") and idx + 1 < len(actions_to_run):
                        rem_vis = any(
                            str(nx.get("action", "")).lower().strip() in ("click", "double_click", "right_click", "drag", "type")
                            for nx in actions_to_run[idx + 1 :]
                        )
                        if rem_vis:
                            paused_for_vision = True
                            force_vision_next = True
                            break

                    wait_sec = 0.5 if act_type in ("open_app", "open_official_app") else (
                        0.35 if act_type in ("open_url", "open_web") else (0.0 if act_type == "wait" else 0.10)
                    )
                    if wait_sec > 0 and _sleep_check(wait_sec, ev):
                        cancelled = True
                        break

                if cancelled:
                    break
                if repeat_fail_streak >= 2:
                    break
                if (missing_detected or needs_correction or paused_for_vision) and step < self.max_steps:
                    continue
                if has_unfulfilled_intent(req, step, step_log, last_act_type):
                    done = False
                # If we forced pause to verify a search/app window visually, NEVER quit early!
                if paused_for_vision and step < self.max_steps:
                    continue
                if done or len(actions_to_run) == 0:
                    break
        finally:
            with self._lock:
                if self._active_cancel is ev:
                    self._active_cancel = None
                    self.is_running = False

        if cancelled:
            self.memory.record_command_execution(req, cmd_lang, step_log, "Interrupted by new command.", False)
            return "Interrupted."

        if unresolved_failure and last_error_reason:
            app_lbl = active_target_app or self._last_user_app_title or "this app"
            self._pending_help = {"app": app_lbl, "goal": req, "ts": time.time()}
            if cmd_lang == "HINDI":
                final_reply = f"Yeh step complete nahi hua ({last_error_reason}). Bata do is app mein kaise karna hai — agli baar bina puche kar dunga."
            else:
                final_reply = f"That step failed: {last_error_reason} Tell me once how to do it here and I'll remember it next time."

        self.memory.add("diablo", final_reply)
        self.memory.record_command_execution(
            req, cmd_lang, step_log, final_reply, task_success, failure_meta=last_failure_meta if not task_success else None
        )
        req_l_chk = req.lower().strip()
        if (
            task_success
            and not unresolved_failure
            and not cancelled
            and executed_actions
            and not _is_explicit_correction(req)
            and not req_l_chk.startswith(("why ", "how ", "i said ", "no ", "nahi "))
        ):
            self.memory.record_recipe(req, executed_actions)
        return final_reply
