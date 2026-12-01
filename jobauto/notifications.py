"""Optional Telegram Bot notifications for high-score fresh jobs."""
from __future__ import annotations

import html
import json
import urllib.request
from typing import Any


def send_telegram_message(bot_token: str, chat_id: str, text: str, *, parse_mode: str = "HTML") -> tuple[bool, str]:
    token = bot_token.strip()
    cid = str(chat_id).strip()
    if not token or not cid:
        return False, "Telegram bot token and chat ID are required."

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": cid,
        "text": text,
        "parse_mode": parse_mode,
        "disable_web_page_preview": True,
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if data.get("ok"):
            return True, "Telegram message sent!"
        return False, str(data.get("description") or "Telegram API error")
    except Exception as exc:
        return False, f"Telegram send failed: {exc}"


def notify_new_jobs_telegram(
    tg_cfg: dict[str, Any],
    new_jobs: list[dict[str, Any]],
    *,
    profile_name: str = "",
) -> tuple[bool, str]:
    """Send a compact Telegram alert for newly discovered high-score jobs."""
    if not tg_cfg or not tg_cfg.get("enabled"):
        return False, "Telegram disabled"
    token = str(tg_cfg.get("bot_token") or "").strip()
    chat_id = str(tg_cfg.get("chat_id") or "").strip()
    min_score = int(tg_cfg.get("min_score") or 5)
    if not token or not chat_id:
        return False, "Telegram credentials missing"

    qualified = [j for j in new_jobs if int(j.get("score") or 0) >= min_score]
    if not qualified:
        return False, "No jobs met Telegram min_score"

    qualified.sort(key=lambda j: -int(j.get("score") or 0))
    header = f"<b>Job-Auto Alert</b>" + (f" ({html.escape(profile_name)})" if profile_name else "")
    lines = [f"{header} — <b>{len(qualified)}</b> fresh match(es):"]
    for j in qualified[:6]:
        title = html.escape(str(j.get("title") or ""))
        comp = html.escape(str(j.get("company") or ""))
        plat = html.escape(str(j.get("platform") or "").upper())
        score = int(j.get("score") or 0)
        sal = str(j.get("salary") or "").strip()
        sal_part = f" · {html.escape(sal)}" if sal else ""
        url = str(j.get("url") or "").strip()
        link = f'<a href="{html.escape(url)}">{title}</a>' if url else title
        lines.append(f"• [{score}] {link} — <i>{comp}</i> ({plat}{sal_part})")
    if len(qualified) > 6:
        lines.append(f"<i>+{len(qualified) - 6} more in Job-Auto Studio</i>")
    return send_telegram_message(token, chat_id, "\n".join(lines))


def notify_status_updates_telegram(
    tg_cfg: dict[str, Any],
    promoted: list[dict[str, Any]],
    *,
    profile_name: str = "",
) -> tuple[bool, str]:
    """Send a Telegram alert when Portal/Gmail Sync detects Interview, Offer, or Rejection updates."""
    if not tg_cfg or not tg_cfg.get("enabled") or not promoted:
        return False, "No updates or Telegram disabled"
    token = str(tg_cfg.get("bot_token") or "").strip()
    chat_id = str(tg_cfg.get("chat_id") or "").strip()
    if not token or not chat_id:
        return False, "Telegram credentials missing"

    important = [p for p in promoted if p.get("new_status") in ("interview", "offer", "rejected")]
    if not important:
        return False, "No stage changes to notify"

    header = "<b>Job-Auto Status Sync</b>" + (f" ({html.escape(profile_name)})" if profile_name else "")
    lines = [f"{header} — <b>{len(important)}</b> update(s):"]
    for p in important[:8]:
        st = str(p.get("new_status") or "").upper()
        title = html.escape(str(p.get("title") or ""))
        comp = html.escape(str(p.get("company") or ""))
        stage = html.escape(str(p.get("portal_stage") or st))
        lines.append(f"• <b>[{st}]</b> {title} — <i>{comp}</i> ({stage})")
    return send_telegram_message(token, chat_id, "\n".join(lines))
