"""Persistent Background Scheduler for MaaSaathi.

Monitors due scheduled_checkins, enforces pre-dial safety/compliance validation,
and executes real outbound dialing or assigns worker-visit tasks.
"""
from __future__ import annotations
import os
import asyncio
import datetime
from datetime import timezone
import logging
from typing import Any

from .core import db, rows, one, now
from .telephony import check_telephony_status, validate_pre_dial_compliance, dial_outbound_call

logger = logging.getLogger('maasaathi.scheduler')

_scheduler_task: asyncio.Task | None = None
_running: bool = False


async def check_and_execute_due_checkins() -> list[dict[str, Any]]:
    """Checks for due scheduled_checkins and executes them with full pre-dial compliance."""
    executed = []
    current_utc = datetime.datetime.now(timezone.utc).isoformat()

    with db() as con:
        # Find due check-ins
        due_records = rows(con, """SELECT id, mother_user_id, patient_id, channel, language, scheduled_for, status 
            FROM scheduled_checkins 
            WHERE status='SCHEDULED' AND scheduled_for <= ? 
            ORDER BY scheduled_for ASC LIMIT 10""", (current_utc,))

        for item in due_records:
            item_dict = dict(item)
            chk_id = item_dict['id']
            channel = item_dict.get('channel') or 'personal_phone'

            # 1. Non-telephony channels
            if channel == 'worker_visit':
                # Rural mother without phone or requested home visit -> leave as worker task
                executed.append({'checkin_id': chk_id, 'action': 'worker_visit_preserved', 'status': 'SCHEDULED'})
                continue

            if channel == 'browser_checkin':
                # Mother on web platform -> leave for active browser check-in notification
                executed.append({'checkin_id': chk_id, 'action': 'browser_checkin_preserved', 'status': 'SCHEDULED'})
                continue

            # 2. Automated PSTN calling is intentionally discontinued; route to browser-based check-ins
            status_diag = check_telephony_status()
            if status_diag.get('pstn_discontinued'):
                executed.append({'checkin_id': chk_id, 'action': 'browser_checkin_available', 'status': 'SCHEDULED'})
                continue

            valid, reason, call_data = validate_pre_dial_compliance(con, chk_id)
            if not valid:
                logger.warning(f"Pre-dial compliance failed for check-in {chk_id}: {reason}")
                executed.append({'checkin_id': chk_id, 'action': 'dial_blocked', 'reason': reason})
                continue

            if not status_diag['can_dial']:
                # Provider not configured / blocked
                logger.info(f"Telephony provider not configured for due check-in {chk_id}. Reason: {status_diag['blockers']}")
                executed.append({'checkin_id': chk_id, 'action': 'telephony_unconfigured', 'blockers': status_diag['blockers']})
                continue

            # Execute real outbound call
            try:
                dial_res = await dial_outbound_call(con, call_data)
                executed.append({'checkin_id': chk_id, 'action': 'dial_initiated', 'call': dial_res})
            except Exception as e:
                logger.error(f"Failed to dial check-in {chk_id}: {e}")
                executed.append({'checkin_id': chk_id, 'action': 'dial_failed', 'error': str(e)})

    return executed


async def scheduler_loop():
    """Continuous background loop executing every 30 seconds."""
    global _running
    _running = True
    logger.info("MaaSaathi persistent background scheduler started.")
    while _running:
        try:
            await check_and_execute_due_checkins()
        except Exception as e:
            logger.error(f"Error in scheduler loop: {e}")
        await asyncio.sleep(30)


def start_scheduler():
    global _scheduler_task
    if os.getenv('PYTEST_CURRENT_TEST') or os.getenv('MAASAATHI_DISABLE_SCHEDULER'):
        return
    if _scheduler_task is None or _scheduler_task.done():
        _scheduler_task = asyncio.create_task(scheduler_loop())


def stop_scheduler():
    global _running, _scheduler_task
    _running = False
    if _scheduler_task and not _scheduler_task.done():
        _scheduler_task.cancel()
