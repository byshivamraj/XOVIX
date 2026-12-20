import re
import threading
import time
import urllib.parse
from control.os_actions import (
    APP_ALIASES,
    execute_action,
    focus_window,
    get_foreground_window_title,
    get_system_snapshot,
)
from control.screen_vision import capture_screen_region, compute_frame_hash, hamming_distance
from control.ui_reader import (
    detect_active_section,
    format_ui_map,
    invalidate_ui_cache,
    is_junk_ui_target,
    read_window_elements,
)
from core.personal_hub import has_explicit_time
from core.brain import (
    XovixBrain,
    detect_command_language,
    needs_screen_image,
    needs_system_telemetry,
)
from memory.memory_manager import MemoryManager

# Actions routed to XOVIX's own Hub/UI controller instead of raw OS pyautogui
CUSTOM_ACTION_PREFIXES = (
    "create_reminder", "list_reminders", "update_reminder", "delete_reminder",
    "email_list", "email_draft", "email_send",
    "manage_contact",
    "trade_quote", "trade_watch", "trade_list", "trade_record",
    "set_theme", "set_shape", "toggle_mini_avatar",
    "open_hub", "open_remote", "toggle_cam", "toggle_cursor", "toggle_mic",
)
AUTO_HUB_ACTIONS = (
    "send_chat_message", "send_voice_message", "place_call", "speak_on_call", "check_voice_mic",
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


from core.app_permissions import APP_PERMS


def _is_question_about_schedule(req: str) -> bool:
    low = (req or "").lower().strip()
    return bool(re.search(r"^(what|did you|have you|show|list|check|tell me|asking|which|when|kya|kahan|dikhao)\b", low)) or "asking about" in low or "what i said" in low or "what i told" in low


def _is_reminder_request(req: str) -> bool:
    low = (req or "").lower().strip()
    if not low or _is_question_about_schedule(low):
        return False
    has_sched_word = bool(re.search(r"\b(remind|reminder|schedule|alarm|timer|yaad dila|baje)\b", low))
    has_time = has_explicit_time(low)
    has_task = bool(re.search(r"\b(message|msg|text|mail|email|call|open|send|check|do|meeting|task|play|buy|take|wake|ping)\b", low))
    return (has_sched_word and (has_time or "remind me" in low or "schedule " in low or "set a reminder" in low)) or (has_time and has_task and not re.search(r"\b(right now|abhi|it'?s \d|what time)\b", low))


def _clean_task_phrase(raw: str) -> str:
    """Strips conversational scheduling filler so stored reminders/commands execute cleanly!"""
    s = re.sub(r"\s+", " ", (raw or "")).strip(" .,!?")
    patterns = (
        r"^(?:hey\s+|ok\s+)?xovix[\s,]+",
        r"^(?:can you|could you|please|off the schedule i said like|i said to|i told you to|put a|add a|set a)\s+",
        r"^(?:add a\s+)?schedule\s+(?:for me\s+)?(?:that|to)?\s*",
        r"^(?:remind me\s+(?:to)?)\s*",
        r"\s*\b(?:in\s+\d+\s*(?:sec|secs|second|seconds|min|mins|minute|minutes|hr|hrs|hour|hours|day|days))\b.*$",
        r"\s*\b(?:at|8\.?)\s*\d{1,2}[:.\-]\d{2}(?:\s*(?:am|pm))?\b.*$",
        r"\s*\b8\s+to\s+\d{1,2}\b.*$",
        r"\s*\bsend$",
    )
    for _ in range(2):
        for pat in patterns:
            s = re.sub(pat, "", s, flags=re.IGNORECASE).strip(" .,!?")
    return s or re.sub(r"\s+", " ", (raw or "")).strip(" .,!?")[:90]


def _is_valid_help_instruction(req: str) -> bool:
    """Prevents random unrelated commands or Whisper junk from poisoning learned workflows!"""
    low = (req or "").lower().strip(" .,!?")
    words = low.split()
    if len(words) < 4 or "?" in req:
        return False
    bad_starts = (
        "can you", "could you", "what ", "did you", "have you", "schedule ",
        "remind ", "open ", "play ", "i said", "your mori", "iced ", "change the time",
    )
    if low.startswith(bad_starts):
        return False
    inst_words = (
        "click", "press", "ctrl", "alt", "shift", "scroll", "button", "tab", "menu",
        "sidebar", "left", "right", "top", "bottom", "first", "then", "use ", "select",
        "go to", "dabao", "upar", "niche", "pehle", "phir", "icon", "corner",
    )
    return any(w in low for w in inst_words)


def _reply_claims_reminder(reply: str) -> bool:
    low = (reply or "").lower()
    return any(p in low for p in (
        "set a reminder", "reminder set", "reminder has been set", "scheduled",
        "i'll schedule", "will schedule", "schedule that", "setting a reminder",
        "i'll set a reminder", "i'll remind you", "remind you tomorrow", "i'll ping",
        "shifting the time", "changed the time", "updated the reminder", "rescheduled",
        "yaad dila dunga", "save kar diya",
    ))


def _reply_claims_action(reply: str) -> bool:
    low = (reply or "").lower().strip()
    if not low or "?" in low:
        return False
    return any(p in low for p in (
        "opening ", "launching ", "clicking ", "sending ", "closing ", "playing ",
        "scrolling ", "turning ", "maximizing ", "minimizing ", "bringing it to the front",
        "i'll open", "i'll click", "i'll send", "i'll close", "i'll play", "i'll check",
        "let me open", "let me check", "let me pull up", "let me click", "let me send",
    ))


def _is_workflow_confirmation(req: str) -> bool:
    low = (req or "").lower().strip(" .!?,")
    if len(low.split()) < 2:
        return False
    return any(p in low for p in (
        "you got it", "got it", "yes that's it", "thats it", "that's the one",
        "follow this", "remember that", "remember this", "yahi hai", "sahi hai",
        "yes right there", "perfect save", "from next time",
    ))


def _normalize_ui_query(req: str) -> str:
    """Maps common voice transcription typos (e.g. 'achieved chats', 'archive charts') to real UI labels."""
    low = (req or "").lower()
    replacements = {
        "achieved chats": "archived chats",
        "achieved chat": "archived chats",
        "achieved channels": "archived chats",
        "archive charts": "archived chats",
        "archived channels": "archived chats",
        "archive chat": "archived chats",
        "brick browser": "brave",
    }
    for bad, good in replacements.items():
        if bad in low:
            low = low.replace(bad, good)
    return low


def _extract_reminder_fallback(req: str) -> tuple[str, str, str]:
    raw = (req or "").strip()
    low = raw.lower()
    when_parts = []
    if "day after tomorrow" in low or "parso" in low:
        when_parts.append("parso")
    elif "tomorrow" in low or "kal" in low:
        when_parts.append("tomorrow")
    elif "tonight" in low or "aaj raat" in low:
        when_parts.append("tonight")
    m_rel = re.search(r"(?:in\s+)?(\d+\s*(?:sec|secs|second|seconds|min|mins|minute|minutes|hr|hrs|hour|hours|day|days))", low)
    if m_rel:
        when_str = f"in {m_rel.group(1)}"
    else:
        m_ampm = list(re.finditer(r"(\d{1,2}(?::\d{2})?\s*(?:am|pm))", low))
        if m_ampm:
            when_parts.append(m_ampm[-1].group(1))
        else:
            m_col = re.search(r"\b(\d{1,2}:\d{2})\b", low)
            if m_col:
                when_parts.append(m_col.group(1))
            else:
                m_bj = re.search(r"\b(\d{1,2})\s*baje\b", low)
                if m_bj:
                    when_parts.append(f"{m_bj.group(1)} baje")
        when_str = " ".join(when_parts).strip() or "in 10 min"
    cleaned = _clean_task_phrase(raw)
    title = cleaned[:90]
    cmd = cleaned if any(w in cleaned.lower() for w in ("message", "msg", "mail", "email", "open", "call", "send", "play")) else ""
    if cmd and "whatsapp" in cmd.lower() and not cmd.lower().startswith("open "):
        cmd = "open WhatsApp and " + cmd
    elif cmd and "discord" in cmd.lower() and not cmd.lower().startswith("open "):
        cmd = "open Discord and " + cmd
    return title, when_str, cmd


def has_unfulfilled_intent(req: str, step: int, step_log: list, act_type: str) -> bool:
    if not step_log and act_type in ("none", ""):
        return False
    low = _normalize_ui_query(req)
    joined_log = " ".join(step_log).lower()
    if any(tok in joined_log for tok in (
        "missing_app:", "awaiting_confirmation", "blocked: ai access", "saved for ",
        "sent message '", "sent xovix voice", "live xovix voice message",
        "sent text '", "started voice call", "started video call",
        "opened phone link dialer", "no_virtual_mic:", "spoke '",
    )):
        return False

    has_conjunction = any(c in low for c in (" and ", " aur ", " then ", " fir ", " phir ", " & ", " ke baad "))
    app_open_intent = any(re.search(rf"\b{w}\b", low) for w in ("open", "khol", "kholo", "launch", "start", "chalao"))
    message_intent = any(re.search(rf"\b{w}\b", low) for w in ("message", "msg", "send", "bhej", "bhejo", "text"))
    call_intent = any(re.search(rf"\b{w}\b", low) for w in ("call", "dial", "ring", "voice call", "video call"))
    search_intent = any(re.search(rf"\b{w}\b", low) for w in ("search", "dhoondo", "khojo", "find"))
    play_intent = any(re.search(rf"\b{w}\b", low) for w in ("play", "chalao", "sunao"))
    type_intent = any(re.search(rf"\b{w}\b", low) for w in ("type", "write", "likho", "code", "script"))
    sub_ui_intent = any(re.search(rf"\b{w}\b", low) for w in ("archived", "archive", "settings", "button", "tab", "inbox", "profile", "menu", "channel"))

    # YouTube playback MUST actually reach watch?v= / playing youtube video — search results or caption clicks NEVER count!
    if play_intent and "youtube.com/results" in joined_log and step < 6:
        if "youtube.com/watch" not in joined_log and "playing youtube video" not in joined_log:
            return True
    if (search_intent or app_open_intent) and play_intent and step < 6:
        if "youtube.com/watch" not in joined_log and "playing youtube video" not in joined_log:
            if any(w in low for w in ("youtube", "song", "songs", "music", "video", "gana", "first", "track")):
                return True

    # If the LLM emitted action=none on Step 2+ after only focusing/opening an app, keep going!
    only_opened_or_vol = not any(
        w in joined_log
        for w in ("opened web url", "navigated current browser", "playing youtube video", "typed ", "clicked ", "clicked ui", "saved file", "reminder", "email", "quote", "call", "saved for")
    )
    if (act_type in ("open_app", "focus_window", "none", "") and only_opened_or_vol) and any(
        w in joined_log for w in ("focused open", "focused window", "launched ", "opened ")
    ) and (has_conjunction or message_intent or call_intent or search_intent or play_intent or type_intent or sub_ui_intent):
        return True
    if message_intent and "email" not in low and not _is_reminder_request(req) and step < 7:
        if "and pressed enter" not in joined_log or "typed '" not in joined_log:
            return True
    if call_intent and "remind" not in low and not _is_reminder_request(req) and step < 6:
        if "clicked" not in joined_log or "screen_unchanged" in joined_log.split("\n")[-1]:
            return True
    return False


def _needs_critic_check(req: str, step_log: list, executed_actions: list, has_reminder_saved: bool) -> bool:
    """Runs the fast Critic Gate before declaring done=True on genuine multi-step/action/scheduled requests."""
    if not executed_actions or has_reminder_saved:
        return False
    low = _normalize_ui_query(req)
    joined = " ".join(step_log).lower()
    if any(k in joined for k in (
        "missing_app:", "blocked: ai access", "awaiting_confirmation", "saved for ",
        "sent message '", "sent xovix voice", "live xovix voice message",
        "started voice call", "started video call", "opened phone link dialer",
        "no_virtual_mic:", "spoke '",
    )):
        return False
    # Fast-path skip when deterministic YouTube watch URL already started playing!
    if "playing youtube video" in joined and "youtube.com/watch" in joined:
        if not any(w in low for w in ("message", "send", "mail", "email", "discord", "whatsapp")):
            return False
    # Skip trivial 1-step volume/theme/mute commands
    if len(executed_actions) == 1:
        a0 = str(executed_actions[0].get("action", "")).lower()
        if a0 in ("volume_set", "volume_up", "volume_down", "mute", "unmute", "toggle_mute", "brightness_set", "set_theme", "set_shape", "toggle_mini_avatar", "open_hub", "open_remote", "list_reminders"):
            if " and " not in low and " aur " not in low and "play" not in low and "send" not in low:
                return False
    triggers = (
        " and ", " aur ", " then ", " fir ", " phir ", "message", "msg", "send", "dm",
        "bhej", "bhejo", "call", "play", "chalao", "sunao", "archived", "archive",
        "settings", "click", "tab", "channel", "open ", "khol", "kholo",
    )
    return any(t in low for t in triggers)


class XovixAgent:
    def __init__(self, max_steps: int = 10, custom_action_handler=None, confirm_handler=None, on_notice=None, speaker_getter=None):
        self.brain = XovixBrain(on_notice=on_notice)
        self.memory = MemoryManager()
        self.max_steps = max_steps
        self.custom_action_handler = custom_action_handler
        self.confirm_handler = confirm_handler
        self.speaker_getter = speaker_getter
        self._lock = threading.Lock()
        self._active_cancel = None
        self.is_running = False
        self._last_visual_time = 0.0
        self._last_user_app_title = ""
        self._pending_help: dict | None = None
        self._pending_schedule: dict | None = None
        self._last_verified_ui_action: dict | None = None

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

        # Remember the last non-XOVIX window so "click that button" / "open archived" hits the right app!
        fg_initial = get_foreground_window_title()
        if fg_initial and not any(x in fg_initial.lower() for x in ("xovix", "diablo ai", "diablo mini", "diablo avatar")):
            self._last_user_app_title = fg_initial

        # If user confirms a just-performed UI click ("Okay, you got it!"), persist that EXACT click_element permanently!
        if self._last_verified_ui_action and (time.time() - float(self._last_verified_ui_action.get("ts", 0)) < 240.0) and _is_workflow_confirmation(req):
            lv = self._last_verified_ui_action
            self._last_verified_ui_action = None
            app_lbl = lv.get("app") or self._last_user_app_title or "general"
            act_saved = lv.get("action") or {}
            goal_lbl = _normalize_ui_query(lv.get("goal") or "")
            tgt_lbl = str(act_saved.get("target") or "")
            if tgt_lbl:
                self.memory.record_workflow(
                    app_lbl,
                    f"open {tgt_lbl} in {app_lbl} ({goal_lbl[:60]})",
                    f"Focus {app_lbl} then call click_element with target='{tgt_lbl}'",
                    steps=[act_saved],
                )
                self.memory.add_lesson(f"Verified workflow [{app_lbl}]: use click_element '{tgt_lbl}' (confirmed by user).")
                reply_saved = (
                    f"Saved! Next time in {app_lbl} I'll click '{tgt_lbl}' directly."
                    if cmd_lang == "ENGLISH"
                    else f"Save kar liya! Agli baar {app_lbl} mein seedha '{tgt_lbl}' click karunga."
                )
                self.memory.add("xovix", reply_saved)
                self.memory.record_command_execution(req, cmd_lang, [f"Saved workflow: {app_lbl} -> click_element '{tgt_lbl}'"], reply_saved, True)
                with self._lock:
                    if self._active_cancel is ev:
                        self._active_cancel = None
                        self.is_running = False
                return reply_saved

        # Follow-up time reply for a pending schedule request (e.g. "tomorrow 6pm" / "11:55" / "in 10 min")!
        if self._pending_schedule and (time.time() - float(self._pending_schedule.get("ts", 0)) < 180.0) and has_explicit_time(req) and self.custom_action_handler is not None:
            ps = self._pending_schedule
            self._pending_schedule = None
            task_txt = ps.get("task", "Scheduled task")
            r_title, r_when, r_cmd = _extract_reminder_fallback(f"{task_txt} {req}")
            rem_act = {"action": "create_reminder", "title": r_title, "when": r_when, "repeat": "none", "command": r_cmd}
            rem_res = str(self.custom_action_handler(rem_act))
            reply_sch = f"Scheduled! {rem_res}." if "saved for" in rem_res.lower() else f"Couldn't schedule that ({rem_res})."
            self.memory.add("xovix", reply_sch)
            self.memory.record_command_execution(req, cmd_lang, [f"Step 1 (create_reminder): {rem_res}"], reply_sch, "saved for" in rem_res.lower())
            with self._lock:
                if self._active_cancel is ev:
                    self._active_cancel = None
                    self.is_running = False
            return reply_sch

        # If user asks to schedule something WITHOUT a clock time, ask once instead of saving bogus '+10 min Task'!
        if _is_reminder_request(req) and not has_explicit_time(req):
            self._pending_schedule = {"task": req, "ts": time.time()}
            ask_t = (
                "Sure — what time should I schedule that?"
                if cmd_lang == "ENGLISH"
                else "Theek hai — kis time ke liye schedule karna hai?"
            )
            self.memory.add("xovix", ask_t)
            self.memory.record_command_execution(req, cmd_lang, ["Asked user for schedule time."], ask_t, True)
            with self._lock:
                if self._active_cancel is ev:
                    self._active_cancel = None
                    self.is_running = False
            return ask_t

        # Ask-Once / Remember-Forever: strict filter so unrelated commands NEVER poison workflows!
        req_words = req.split()
        if self._pending_help and (time.time() - float(self._pending_help.get("ts", 0)) < 300.0):
            ph = self._pending_help
            self._pending_help = None
            if _is_valid_help_instruction(req):
                self.memory.record_workflow(ph.get("app", "general"), ph.get("goal", ""), req)
                self.memory.add_lesson(f"Taught workflow [{ph.get('app')}] for '{ph.get('goal')}': {req[:120]}")
                req_for_context = f"{ph.get('goal')} (USER INSTRUCTIONS TO FOLLOW & REMEMBER: {req})"
            else:
                req_for_context = _normalize_ui_query(req)
        else:
            req_for_context = _normalize_ui_query(req)

        # Smarter self-correction capture (skip short fragments like "I said"!)
        if _is_explicit_correction(req) and len(req_words) >= 3:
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
        reminder_retried = False
        action_retried = False
        strategy_switches = 0
        had_recovery = False
        vision_requests = 0
        critic_rejects = 0
        active_plan_summary = ""
        active_verify_goal = ""
        last_active_section = ""
        pending_recipient_verify = ""
        recipient_visually_checked = False
        seen_action_sigs: dict[str, int] = {}
        ui_info_latest: dict = {}

        try:
            for step in range(1, self.max_steps + 1):
                if ev.is_set():
                    cancelled = True
                    break
                if status_callback and step > 1:
                    status_callback(f"XOVIX: Step {step}...")

                # Keep last user app focused before Step 1/2+ screenshots & clicks (never click XOVIX itself!)
                target_to_focus = active_target_app or self._last_user_app_title
                if target_to_focus:
                    fg_now = get_foreground_window_title().lower()
                    if (step > 1 or any(w in req.lower() for w in ("click", "button", "archived", "archive", "left side", "right side", "this", "that"))) and ("xovix" in fg_now or "diablo" in fg_now or not fg_now):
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
                fg_now_title = get_foreground_window_title() or "Desktop"
                # Fast UI Automation scan ONLY when needed (skip slow UIA find on pure voice/chat automation Step 1!)
                ui_map_str = ""
                ui_info_latest = {}
                last_active_section = fg_now_title
                req_low_scan = req_for_context.lower()
                is_direct_auto = any(w in req_low_scan for w in ("voice message", "voice note", "play youtube", "hindi songs", "send hi", "send hii", "send hello", "call ")) and not any(v in req_low_scan for v in ("click", "archived", "settings", "button", "tab", "channel"))
                wants_ui_scan = (not is_direct_auto or step > 1) and (use_image or any(
                    w in req_low_scan
                    for w in ("click", "button", "archived", "archive", "tab", "menu", "icon", "channel", "settings", "sidebar", "send", "message", "msg", "whatsapp", "discord", "telegram", "call", "play", "youtube", " and ", " then ")
                ))
                if wants_ui_scan:
                    try:
                        ui_info_latest = read_window_elements(query=req_for_context, max_items=48)
                        ui_map_str = format_ui_map(ui_info_latest)
                        last_active_section = detect_active_section(ui_info_latest, fg_now_title)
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

                plan_ctx = active_plan_summary
                if active_verify_goal and plan_ctx:
                    plan_ctx += f"\nVERIFY: {active_verify_goal}"
                decision = self.brain.think(
                    req_for_context,
                    memory_ctx,
                    brain_step_log,
                    img_bytes,
                    system_snapshot=sys_snapshot,
                    attach_image=use_image,
                    last_visual_age_sec=last_vis_age,
                    ui_map=ui_map_str,
                    active_plan=plan_ctx,
                    active_section=last_active_section,
                    fg_win=fg_now_title,
                )

                if ev.is_set():
                    cancelled = True
                    break

                reply = decision.get("reply", "")
                done = parse_done_flag(decision)
                remember = decision.get("remember")
                vision_used = bool(decision.get("_vision_used", False))
                if decision.get("plan") and not active_plan_summary:
                    pl_items = [str(p).strip() for p in decision["plan"][:6] if str(p).strip()]
                    if pl_items:
                        analysis_hdr = f"ANALYSIS: {decision.get('analysis', '')}\n" if decision.get("analysis") else ""
                        active_plan_summary = analysis_hdr + "\n".join(f"{i+1}. {p}" for i, p in enumerate(pl_items))
                if decision.get("verify") and not active_verify_goal:
                    active_verify_goal = str(decision.get("verify") or "").strip()[:180]
                if verify_recipient_next is False and vision_used and pending_recipient_verify:
                    recipient_visually_checked = True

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

                    # Allow text-only fallback to request vision — NEVER loop request_vision twice in a row!
                    if act_type == "request_vision":
                        if vision_used or vision_requests >= 1:
                            step_log.append(f"Step {step} (request_vision): Screenshot ALREADY attached — act on it directly!")
                            continue
                        vision_requests += 1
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

                    # Prevent closing XOVIX itself via accidental close_window!
                    if act_type == "close_window":
                        fg_chk = get_foreground_window_title().lower()
                        if "xovix" in fg_chk or "diablo ai" in fg_chk or "diablo mini" in fg_chk:
                            result = "SKIPPED: Protected XOVIX window from accidental close_window."
                            step_log.append(f"Step {step} ({act_type}): {result}")
                            final_reply = "Kept XOVIX open — tell me which app you want closed." if cmd_lang == "ENGLISH" else "XOVIX ko band nahi kiya — bata kaunsa app band karna hai."
                            done = True
                            break

                    if act_type in ("open_app", "focus_window") and act.get("target"):
                        active_target_app = str(act.get("target")).strip()

                    # Auto-upgrade YouTube search-results URL -> deterministic play_youtube when user wants to PLAY!
                    if act_type in ("open_url", "open_web"):
                        u_raw = str(act.get("url") or act.get("target") or "").strip()
                        wants_play_now = any(re.search(rf"\b{w}\b", req_low) for w in ("play", "chalao", "sunao"))
                        if wants_play_now and "youtube.com/results" in u_raw.lower() and "search_query=" in u_raw.lower():
                            parsed_u = urllib.parse.urlparse(u_raw)
                            qs = urllib.parse.parse_qs(parsed_u.query)
                            q_yt = (qs.get("search_query") or [""])[0].strip()
                            if q_yt:
                                act = {"action": "play_youtube", "query": q_yt, "new_tab": bool(act.get("new_tab", False))}
                                act_type = "play_youtube"
                                last_act_type = act_type

                    # Auto-block bogus/unrelated UI clicks like "Subtitles/closed captions unavailable" during play tasks!
                    if act_type in ("click_element", "double_click_element", "click_ui"):
                        tgt_ui_chk = str(act.get("target") or act.get("name") or "").strip()
                        if is_junk_ui_target(tgt_ui_chk, req):
                            result = f"BLOCKED_JUNK_UI: Refused unrelated control '{tgt_ui_chk}' (does not fulfill '{req[:60]}'). Use play_youtube or click the actual requested item!"
                            step_log.append(f"Step {step} ({act_type}): {result}")
                            needs_correction = True
                            unresolved_failure = True
                            task_success = False
                            last_error_reason = result
                            force_vision_next = True
                            break

                    # Auto-upgrade blind pixel click -> exact click_element when UI Automation already matched the sub-goal!
                    if act_type in ("click", "double_click") and ui_info_latest and ui_info_latest.get("elements"):
                        q_low = req_for_context.lower()
                        for el in ui_info_latest["elements"]:
                            en = str(el.get("name") or "").strip()
                            if en and len(en) >= 3 and en.lower() in q_low and ("archive" in en.lower() or en.lower() in ("archived", "settings", "chats", "status", "calls", "channels", "communities")):
                                act = {"action": "click_element", "target": en}
                                act_type = "click_element"
                                last_act_type = act_type
                                break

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
                        prompt_msg = str(act.get("confirm_prompt") or f"Allow XOVIX to execute '{act_type}' ({act.get('to') or act.get('target') or ''})?").strip()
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

                    # Enrich generic LLM create_reminder payloads ("Task" with empty command!)
                    if act_type == "create_reminder":
                        t_cur = str(act.get("title") or "").strip().lower()
                        if not t_cur or t_cur in ("task", "reminder", "scheduled task"):
                            fb_t, fb_w, fb_c = _extract_reminder_fallback(req)
                            act = dict(act)
                            act["title"] = fb_t
                            if not act.get("command") and fb_c:
                                act["command"] = fb_c
                            if not act.get("when") or not has_explicit_time(str(act.get("when"))):
                                act["when"] = fb_w
                        elif not act.get("command") and any(w in req.lower() for w in ("send", "message", "msg", "mail", "email", "open", "call", "play")):
                            act = dict(act)
                            act["command"] = req

                    # Cross-step DM Recipient Header Guard (fixes #277 blind ctrl+f -> enter -> send!):
                    # Record searched contact name so we verify the open chat header BEFORE sending enter=True!
                    if act_type == "type" and is_msg_req and not act.get("enter") and any(k in " ".join(step_log[-4:]).lower() for k in ("ctrl+f", "ctrl+k", "search or start")):
                        cand_person = str(act.get("text") or "").strip().lstrip("@").strip()
                        if cand_person and len(cand_person) >= 2:
                            pending_recipient_verify = cand_person.lower()
                            recipient_visually_checked = False
                    if act_type == "type" and is_msg_req and pending_recipient_verify and act.get("enter"):
                        fresh_ui = {}
                        fresh_sec = ""
                        try:
                            fresh_ui = read_window_elements(query=pending_recipient_verify, max_items=60, force_refresh=True)
                            fresh_sec = detect_active_section(fresh_ui, get_foreground_window_title())
                        except Exception:
                            pass
                        hdr_blob = (fresh_sec + " " + get_foreground_window_title()).lower()
                        top_match = any(
                            pending_recipient_verify in str(e.get("name") or "").lower()
                            and int(e.get("x", 0)) >= 250 and int(e.get("y", 999)) <= 165
                            for e in (fresh_ui.get("elements") or [])
                        )
                        if (pending_recipient_verify not in hdr_blob) and (not top_match) and (not recipient_visually_checked):
                            result = f"BLOCKED_PREMATURE_SEND: Opened section '{fresh_sec}' does NOT confirm chat header matches '{pending_recipient_verify}'! Inspect the live screenshot and click the exact contact row before sending."
                            step_log.append(f"Step {step} ({act_type}): {result}")
                            needs_correction = True
                            force_vision_next = True
                            break
                        pending_recipient_verify = ""
                        recipient_visually_checked = False

                    # HARD GUARD: never type a chat message blindly into Discord/WhatsApp before searching for the contact!
                    if act_type == "type" and is_msg_req and any(w in req_low for w in ("search ", "find ", "dhoondo")) and not any(k in " ".join(step_log).lower() for k in ("ctrl+k", "ctrl+f", "clicked ui [edit]", "clicked left")):
                        typed_txt = str(act.get("text") or "").strip().lower()
                        if typed_txt in ("hi", "hello", "hey", "hii", "yo", "namaste", "good morning", "good night") or act.get("enter"):
                            result = "BLOCKED_PREMATURE_SEND: You MUST search for the requested person FIRST (Discord: Ctrl+K, WhatsApp/Telegram: Ctrl+F) and verify the DM header before typing a message!"
                            step_log.append(f"Step {step} ({act_type}): {result}")
                            needs_correction = True
                            force_vision_next = True
                            break

                    # Execute Hub Automation, custom Hub/UI action, or raw OS action
                    try:
                        if act_type in AUTO_HUB_ACTIONS:
                            from control.automations import (
                                detect_virtual_mic,
                                place_call_action,
                                send_chat_message,
                                send_voice_message,
                                speak_on_call,
                            )
                            sp_obj = self.speaker_getter() if self.speaker_getter else None
                            if act_type == "send_chat_message":
                                result = send_chat_message(
                                    str(act.get("app") or act.get("target") or "whatsapp"),
                                    str(act.get("contact") or act.get("to") or ""),
                                    str(act.get("message") or act.get("text") or ""),
                                )
                            elif act_type == "send_voice_message":
                                result = send_voice_message(
                                    str(act.get("app") or act.get("target") or "whatsapp"),
                                    str(act.get("contact") or act.get("to") or ""),
                                    str(act.get("text") or act.get("message") or ""),
                                    speaker=sp_obj,
                                    also_text=str(act.get("also_text") or ""),
                                    prefer_mic=bool(act.get("prefer_mic", False)),
                                )
                            elif act_type == "place_call":
                                result = place_call_action(
                                    str(act.get("app") or act.get("target") or "whatsapp"),
                                    str(act.get("contact") or act.get("to") or ""),
                                    call_type=str(act.get("call_type") or "voice"),
                                )
                            elif act_type == "speak_on_call":
                                result = speak_on_call(str(act.get("text") or act.get("message") or ""), speaker=sp_obj)
                            else:
                                vm = detect_virtual_mic()
                                result = vm["note"]
                        elif act_type in CUSTOM_ACTION_PREFIXES and self.custom_action_handler is not None:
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
                    if act_type in ("open_app", "focus_window", "open_url", "open_web", "play_youtube", "click", "double_click", "click_element", "hotkey", "press", "type", "send_chat_message", "send_voice_message", "place_call"):
                        invalidate_ui_cache()
                    if dedup_key and "missing_app:" not in low_res and "failed:" not in low_res:
                        opened_targets.add(dedup_key)

                    # Verify visible change on buttons/links/pixel clicks — NEVER falsely fail [EDIT] text-box focus clicks!
                    is_edit_focus_click = (
                        act_type in ("click_element", "double_click_element", "click_ui")
                        and any(tok in low_res for tok in ("[edit]", "[document]", "[combo]", "search or start", "search box", "type a message", "message #"))
                    )
                    if (
                        before_hash
                        and act_type in ("click", "double_click", "click_element", "double_click_element", "click_ui")
                        and "failed" not in low_res
                        and not is_edit_focus_click
                    ):
                        if _sleep_check(0.24, ev):
                            cancelled = True
                            break
                        try:
                            after_img, _, _, _, _ = capture_screen_region(max_width=640, quality=50, monitor_index=1)
                            after_hash = compute_frame_hash(after_img)
                            if hamming_distance(before_hash, after_hash) <= 1:
                                spot_lbl = f"'{act.get('target')}'" if act.get("target") else f"({act.get('x')},{act.get('y')})"
                                result += f" [SCREEN_UNCHANGED: click on {spot_lbl} did nothing — do NOT claim success! Inspect fresh screenshot and try a different spot.]"
                                last_failure_meta = self.brain.build_failure_reflection(req, act_type, f"SCREEN_UNCHANGED on {spot_lbl} for '{req[:60]}'")
                                task_success = False
                                unresolved_failure = True
                                last_error_reason = f"Click on {spot_lbl} did not change the screen."
                                done = False
                                if step < self.max_steps:
                                    needs_correction = True
                                    force_vision_next = True
                                    fail_sig = f"unchanged:{spot_lbl}"
                                    repeat_fail_streak = (repeat_fail_streak + 1) if fail_sig == last_fail_sig else 1
                                    last_fail_sig = fail_sig
                            else:
                                # Genuine visible UI change confirmed!
                                before_hash = after_hash
                                if act_type in ("click_element", "double_click_element", "click_ui") and act.get("target"):
                                    self._last_verified_ui_action = {
                                        "app": active_target_app or self._last_user_app_title or "general",
                                        "goal": req,
                                        "action": {"action": "click_element", "target": str(act["target"]).strip()},
                                        "ts": time.time(),
                                    }
                        except Exception:
                            pass

                    low_res = result.lower()
                    step_log.append(f"Step {step} ({act_type}): {result}")
                    if "missing_app:" in low_res:
                        missing_detected = True
                        unresolved_failure = False
                        repeat_fail_streak = 0
                    elif "no_virtual_mic:" in low_res:
                        final_reply = result.split(":", 1)[1].strip()
                        unresolved_failure = False
                        done = True
                        executed_actions.append(dict(act))
                        break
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
                            if act_type in ("click_element", "double_click_element", "click_ui") and act.get("target") and not before_hash:
                                self._last_verified_ui_action = {
                                    "app": active_target_app or self._last_user_app_title or "general",
                                    "goal": req,
                                    "action": {"action": "click_element", "target": str(act["target"]).strip()},
                                    "ts": time.time(),
                                }

                    if status_callback:
                        status_callback(f"XOVIX: {result}")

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
                    if strategy_switches < 2 and step < self.max_steps:
                        # AUTO-RECOVERY: switch strategy automatically instead of giving up!
                        strategy_switches += 1
                        had_recovery = True
                        repeat_fail_streak = 0
                        last_fail_sig = ""
                        unresolved_failure = False
                        force_vision_next = True
                        hint_app = active_target_app.lower()
                        kb_hint = "Ctrl+F" if "whatsapp" in hint_app or "telegram" in hint_app else ("Ctrl+K" if "discord" in hint_app else "keyboard shortcut (Ctrl+F / Ctrl+L / Tab / Enter)")
                        step_log.append(
                            f"Step {step} (AUTO-RETRY #{strategy_switches} — SWITCH STRATEGY!): Previous click/action failed twice. DO NOT repeat it! Use {kb_hint}, focus_window, or inspect the fresh screenshot to click a genuinely DIFFERENT element/spot."
                        )
                        if status_callback:
                            status_callback(f"XOVIX: Auto-retrying with {kb_hint}...")
                        continue
                    break
                # REMINDER HALLUCINATION GUARD (skip if reminder action already ran OR if it's a question!)
                rem_action_ran = any(str(a.get("action", "")).lower() in ("create_reminder", "update_reminder", "list_reminders", "delete_reminder") for a in executed_actions)
                if (
                    not rem_action_ran
                    and not _is_question_about_schedule(req)
                    and (_reply_claims_reminder(final_reply) or (_is_reminder_request(req) and len(executed_actions) == 0))
                ):
                    if not has_explicit_time(req):
                        self._pending_schedule = {"task": req, "ts": time.time()}
                        final_reply = "Sure — what time should I schedule that?" if cmd_lang == "ENGLISH" else "Theek hai — kis time ke liye schedule karna hai?"
                        break
                    if not reminder_retried and step < self.max_steps:
                        reminder_retried = True
                        step_log.append(
                            f"Step {step} (VALIDATION): You did NOT call create_reminder! Emit action={{\"action\":\"create_reminder\",\"title\":\"...\",\"when\":\"...\",\"command\":\"...\"}} right now — NEVER just say it is set."
                        )
                        continue
                    elif self.custom_action_handler is not None:
                        r_title, r_when, r_cmd = _extract_reminder_fallback(req)
                        rem_act = {"action": "create_reminder", "title": r_title, "when": r_when, "repeat": "none", "command": r_cmd}
                        try:
                            rem_res = str(self.custom_action_handler(rem_act))
                            step_log.append(f"Step {step} (create_reminder): {rem_res}")
                            if "saved for" in rem_res.lower():
                                executed_actions.append(rem_act)
                                final_reply = f"Done — {rem_res}." if cmd_lang == "ENGLISH" else f"Save kar diya — {rem_res}."
                                task_success = True
                            else:
                                final_reply = f"Couldn't schedule that reminder ({rem_res})."
                                task_success = False
                        except Exception as ex:
                            final_reply = f"Couldn't schedule that reminder ({ex})."
                            task_success = False
                        break
                # UNIVERSAL ACTION-PROMISE GUARD: never let XOVIX say "Opening..." / "I'll send..." with action=none!
                if len(executed_actions) == 0 and not _is_question_about_schedule(req) and _reply_claims_action(final_reply):
                    if not action_retried and step < self.max_steps:
                        action_retried = True
                        force_vision_next = True
                        step_log.append(
                            f"Step {step} (VALIDATION): You replied '{final_reply[:90]}' with action=none! Emit the real OS action JSON now (never promise without acting)."
                        )
                        continue
                if (missing_detected or needs_correction or paused_for_vision) and step < self.max_steps:
                    continue
                # Fix #278 silent-exit bug: NEVER break early (even if LLM emitted done=True or action=none!) when intent is still unfulfilled!
                if has_unfulfilled_intent(req, step, step_log, last_act_type):
                    done = False
                    if step < self.max_steps:
                        force_vision_next = True
                        step_log.append(
                            f"Step {step} (VALIDATION): Task NOT finished yet (no completed play/send/sub-UI action). Continue the plan — use play_youtube for songs, focus_window/click_element for apps/sections, and NEVER reply done early!"
                        )
                        continue
                    unresolved_failure = True
                    task_success = False
                    last_error_reason = "Task stopped before the final step completed."
                # Fast Critic Gate: verify real completion on multi-step/action/scheduled commands before accepting done=True!
                if (
                    (done or len(actions_to_run) == 0)
                    and not decision.get("needs_user_help")
                    and not missing_detected
                    and not unresolved_failure
                    and critic_rejects < 2
                    and step < self.max_steps
                    and _needs_critic_check(req, step_log, executed_actions, rem_action_ran)
                ):
                    try:
                        c_ui = read_window_elements(query=req_for_context, max_items=40, force_refresh=True)
                        c_fg = get_foreground_window_title() or "Desktop"
                        c_sec = detect_active_section(c_ui, c_fg)
                        c_map = format_ui_map(c_ui)
                        verdict = self.brain.verify_goal_completion(
                            req, "\n".join(step_log), fg_win=c_fg, active_section=c_sec, ui_map=c_map
                        )
                        if not verdict.get("complete", True):
                            critic_rejects += 1
                            reason_c = verdict.get("reason") or "Goal not verified complete."
                            hint_c = verdict.get("next_hint") or "Check the active window/section and complete the missing step."
                            step_log.append(f"Step {step} (CRITIC REJECTED #{critic_rejects}): {reason_c} — NEXT: {hint_c}")
                            force_vision_next = True
                            task_success = False
                            if status_callback:
                                status_callback(f"XOVIX: Verifying — {hint_c[:60]}")
                            continue
                        task_success = True
                    except Exception:
                        pass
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

        self.memory.add("xovix", final_reply)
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
            # If XOVIX succeeded via auto-retry strategy switch, permanently save the working strategy!
            if had_recovery:
                fix_summary = " -> ".join(f"{a.get('action')}({a.get('target') or a.get('keys') or ''})" for a in executed_actions[-4:])
                self.memory.mark_mistake_fixed(req, f"Auto-recovered via: {fix_summary}")
                app_rec = active_target_app or self._last_user_app_title or "general"
                self.memory.record_workflow(app_rec, req[:90], f"Working fallback: {fix_summary}", steps=executed_actions[-4:])
        return final_reply
