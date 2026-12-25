"""
Alerting integration with Slack and Email.

Configurable via environment variables:
- SLACK_WEBHOOK_URL: Slack incoming webhook URL
- SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD: SMTP settings
- ALERT_EMAIL_FROM, ALERT_EMAIL_TO: Email alert addresses

Alert rules:
- Build failure rate > 20% in 5 minutes
- Model inference timeout > 3 consecutive
- Queue depth > 50
- Error rate > 5 per minute
"""

import os
import json
import time
import smtplib
import threading
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from typing import Optional, Dict, Any
from collections import defaultdict, deque

import structlog

logger = structlog.get_logger("alerting")


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

SLACK_WEBHOOK_URL = os.getenv("SLACK_WEBHOOK_URL", "")
SMTP_HOST = os.getenv("SMTP_HOST", "localhost")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
ALERT_EMAIL_FROM = os.getenv("ALERT_EMAIL_FROM", "alerts@localhost")
ALERT_EMAIL_TO = os.getenv("ALERT_EMAIL_TO", "admin@localhost")
SERVICE_NAME = os.getenv("SERVICE_NAME", "ai-production-os")


# ---------------------------------------------------------------------------
# Alert rate window tracking (for rule-based alerting)
# ---------------------------------------------------------------------------

class _AlertRateTracker:
    """
    Thread-safe rate tracker for alert rules.
    Maintains sliding windows for build failures, model timeouts, and error rates.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._build_events: deque = deque()        # (timestamp, "success" | "failure")
        self._model_timeouts: deque = deque()       # consecutive timeout timestamps
        self._error_events: deque = deque()         # error timestamps
        self._last_alert: Dict[str, float] = {}     # alert_key -> last_alert_time

    def record_build(self, success: bool):
        with self._lock:
            now = time.time()
            self._build_events.append((now, "success" if success else "failure"))
            # Prune old events (> 5 minutes)
            cutoff = now - 300
            while self._build_events and self._build_events[0][0] < cutoff:
                self._build_events.popleft()

    def record_model_timeout(self):
        with self._lock:
            now = time.time()
            # Check consecutive: if last event was not a timeout, reset
            if self._model_timeouts and (now - self._model_timeouts[-1]) > 300:
                self._model_timeouts.clear()
            self._model_timeouts.append(now)

    def record_error(self):
        with self._lock:
            self._error_events.append(time.time())
            # Prune old events (> 1 minute)
            cutoff = time.time() - 60
            while self._error_events and self._error_events[0] < cutoff:
                self._error_events.popleft()

    def check_build_failure_rate(self) -> Optional[float]:
        """Return failure rate if > 20% in the last 5 minutes."""
        with self._lock:
            if len(self._build_events) < 5:
                return None
            failures = sum(1 for _, s in self._build_events if s == "failure")
            total = len(self._build_events)
            rate = failures / total
            if rate > 0.20:
                return rate
        return None

    def check_model_consecutive_timeouts(self) -> int:
        """Return consecutive timeout count if > 3."""
        with self._lock:
            count = len(self._model_timeouts)
            if count > 3:
                return count
        return 0

    def check_error_rate(self) -> Optional[int]:
        """Return error count if > 5 per minute."""
        with self._lock:
            count = len(self._error_events)
            if count > 5:
                return count
        return None


_tracker = _AlertRateTracker()


# ---------------------------------------------------------------------------
# Transport: Slack
# ---------------------------------------------------------------------------

def _send_slack(level: str, message: str, details: Optional[Dict] = None):
    """Send alert to Slack via webhook."""
    if not SLACK_WEBHOOK_URL:
        logger.debug("slack_alert_skipped", reason="SLACK_WEBHOOK_URL not configured")
        return

    try:
        import urllib.request

        color_map = {
            "critical": "#ff0000",
            "error": "#ff4500",
            "warning": "#ffaa00",
            "info": "#36a64f",
        }

        payload = {
            "attachments": [
                {
                    "color": color_map.get(level, "#36a64f"),
                    "title": f"[{level.upper()}] {message}",
                    "fields": [
                        {"title": "Service", "value": SERVICE_NAME, "short": True},
                        {"title": "Level", "value": level.upper(), "short": True},
                    ],
                    "ts": int(time.time()),
                }
            ]
        }

        if details:
            payload["attachments"][0]["text"] = json.dumps(details, indent=2)

        req = urllib.request.Request(
            SLACK_WEBHOOK_URL,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        urllib.request.urlopen(req, timeout=5)
        logger.info("slack_alert_sent", level=level, message=message)
    except Exception as e:
        logger.error("slack_alert_failed", error=str(e))


# ---------------------------------------------------------------------------
# Transport: Email
# ---------------------------------------------------------------------------

def _send_email(level: str, message: str, details: Optional[Dict] = None):
    """Send alert via SMTP email."""
    try:
        msg = MIMEMultipart()
        msg["From"] = ALERT_EMAIL_FROM
        msg["To"] = ALERT_EMAIL_TO
        msg["Subject"] = f"[{level.upper()}] [{SERVICE_NAME}] {message}"

        body_parts = [
            f"Level: {level.upper()}",
            f"Service: {SERVICE_NAME}",
            f"Message: {message}",
        ]
        if details:
            body_parts.append(f"Details: {json.dumps(details, indent=2)}")
        msg.attach(MIMEText("\n".join(body_parts), "plain"))

        server = smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=10)
        server.starttls()
        if SMTP_USER and SMTP_PASSWORD:
            server.login(SMTP_USER, SMTP_PASSWORD)
        server.send_message(msg)
        server.quit()
        logger.info("email_alert_sent", level=level, message=message)
    except Exception as e:
        logger.error("email_alert_failed", error=str(e))


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def send_alert(
    level: str,
    message: str,
    details: Optional[Dict[str, Any]] = None,
):
    """
    Send an alert through all configured channels.

    Args:
        level: "critical", "error", "warning", or "info"
        message: Short alert message
        details: Optional dict of additional context
    """
    # Deduplicate: don't send the same alert more than once per 60 seconds
    alert_key = f"{level}:{message}"
    now = time.time()
    cooldown = int(os.getenv("ALERT_COOLDOWN_SECONDS", "60"))

    with _tracker._lock:
        last = _tracker._last_alert.get(alert_key, 0)
        if now - last < cooldown:
            logger.debug("alert_deduplicated", key=alert_key)
            return
        _tracker._last_alert[alert_key] = now

    logger.info(
        "alert_sent",
        level=level,
        message=message,
        service=SERVICE_NAME,
        details=details,
    )

    # Send asynchronously to avoid blocking
    def _dispatch():
        _send_slack(level, message, details)
        _send_email(level, message, details)

    thread = threading.Thread(target=_dispatch, daemon=True)
    thread.start()


# ---------------------------------------------------------------------------
# Rule-based alerting functions
# ---------------------------------------------------------------------------

def check_alert_rules():
    """
    Evaluate all alert rules. Call periodically (e.g., every 30 seconds).
    """
    # Rule 1: Build failure rate > 20% in 5 minutes
    failure_rate = _tracker.check_build_failure_rate()
    if failure_rate is not None:
        send_alert(
            "critical",
            "Build failure rate exceeds 20%",
            {"failure_rate": round(failure_rate * 100, 1), "window": "5 minutes"},
        )

    # Rule 2: Model inference timeout > 3 consecutive
    timeout_count = _tracker.check_model_consecutive_timeouts()
    if timeout_count > 0:
        send_alert(
            "error",
            "Model inference timeout threshold exceeded",
            {"consecutive_timeouts": timeout_count},
        )

    # Rule 3: Queue depth > 50
    queue_val = int(os.getenv("CURRENT_QUEUE_DEPTH", "0"))
    if queue_val > 50:
        send_alert(
            "warning",
            "Queue depth exceeds threshold",
            {"queue_depth": queue_val, "threshold": 50},
        )

    # Rule 4: Error rate > 5 per minute
    error_count = _tracker.check_error_rate()
    if error_count is not None:
        send_alert(
            "error",
            "Error rate exceeds threshold",
            {"error_count": error_count, "window": "1 minute"},
        )


def record_build_event(success: bool):
    """Record a build event for failure rate tracking."""
    _tracker.record_build(success)


def record_model_timeout():
    """Record a model timeout for consecutive timeout tracking."""
    _tracker.record_model_timeout()


def record_error_event():
    """Record an error event for error rate tracking."""
    _tracker.record_error()
