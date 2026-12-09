"""Opt-in, one-recipient mail notifications. Replies belong in the owner inbox."""

from __future__ import annotations

import json
import os
import re
import stat
from dataclasses import dataclass
from datetime import datetime, timezone
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import format_datetime
from pathlib import Path
from typing import Literal, Protocol

SENDER = "agentictye@gmail.com"
CONFIG_PATH = Path.home() / ".aoteru" / "owner_email.json"
_ADDRESS = re.compile(r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*@strath\.ac\.uk", re.ASCII)
_UTC_TIMESTAMP = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
_SUBJECT = "Odysseus owner inbox"
_HEADER_NAMES = {"from", "to", "date", "subject", "mime-version", "content-type", "content-transfer-encoding"}
_CONFIG_NAMES = {"enabled", "recipient", "attested_recipient", "attestation_expires_at"}
_MAX_CONFIG_BYTES = 4096
_MAX_BRIEF_CHARS = 8000


class Transport(Protocol):
    """One authenticated sending session, with a fixed provider endpoint.

    Implementations obtain the account from the authenticated provider and
    send the given envelope and bytes verbatim, with redirects, rewriting,
    retries and alternate transports disabled.
    """

    def authenticated_account(self) -> str: ...

    def send(self, *, sender: str, recipients: tuple[str, ...], message: bytes) -> bool: ...


@dataclass(frozen=True)
class ChannelChoice:
    channel: Literal["inbox", "email"]
    reason: str


@dataclass(frozen=True)
class Delivery:
    choice: ChannelChoice
    status: Literal["inbox", "sent", "failed"]


def choose_channel(
    *,
    detailed: bool,
    email_ready: bool,
    urgent: bool = False,
    owner_preference: Literal["inbox", "email"] | None = None,
) -> ChannelChoice:
    """Return a reason suitable for recording alongside the existing card.

    The caller supplies an explicit operator setting for this request. Card
    text and model output have no role in setting the preference.
    """
    if owner_preference == "inbox":
        return ChannelChoice("inbox", "owner_prefers_inbox")
    if owner_preference == "email":
        if email_ready:
            return ChannelChoice("email", "owner_prefers_email")
        return ChannelChoice("inbox", "owner_email_unavailable")
    if urgent:
        return ChannelChoice("inbox", "urgent")
    if not detailed:
        return ChannelChoice("inbox", "concise")
    if email_ready:
        return ChannelChoice("email", "detailed")
    return ChannelChoice("inbox", "detail_email_unavailable")


def _private(info: os.stat_result) -> bool:
    return info.st_uid == os.geteuid() and not (info.st_mode & 0o077)


def _unique_fields(pairs: list[tuple[str, object]]) -> dict:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("duplicate config field")
    return fields


def _load_recipient(path: Path, now: datetime) -> str | None:
    """Read one owner-attested mailbox from private deployment configuration."""
    try:
        dir_fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            if not _private(os.fstat(dir_fd)):
                return None
            file_fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dir_fd)
            with os.fdopen(file_fd, "rb") as config:
                info = os.fstat(config.fileno())
                if not stat.S_ISREG(info.st_mode) or not _private(info):
                    return None
                raw = config.read(_MAX_CONFIG_BYTES + 1)
        finally:
            os.close(dir_fd)
        if len(raw) > _MAX_CONFIG_BYTES:
            return None
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_fields)
        if not isinstance(data, dict) or set(data) != _CONFIG_NAMES or data["enabled"] is not True:
            return None
        recipient, expires = data["recipient"], data["attestation_expires_at"]
        if not _literal_recipient(recipient) or data["attested_recipient"] != recipient:
            return None
        if not isinstance(expires, str) or not _UTC_TIMESTAMP.fullmatch(expires):
            return None
        if datetime.fromisoformat(expires[:-1] + "+00:00") <= now:
            return None
        return recipient
    except (OSError, ValueError, RecursionError):
        return None


def _literal_recipient(value: object) -> bool:
    return (
        isinstance(value, str)
        and len(value.partition("@")[0]) <= 64
        and _ADDRESS.fullmatch(value) is not None
    )


def _message(recipient: str, brief: str, now: datetime) -> bytes:
    message = EmailMessage(policy=policy.SMTP)
    message["From"] = SENDER
    message["To"] = recipient
    message["Subject"] = _SUBJECT
    message["Date"] = format_datetime(now, usegmt=True)
    message.set_content(
        "Open the authenticated Odysseus owner inbox to view the current request and reply. "
        "Replies to this email are not processed.\n\n" + brief,
        cte="base64",
    )
    return message.as_bytes(policy=policy.SMTP.clone(max_line_length=998))


def _send_checked(
    transport: Transport,
    *,
    recipient: str,
    sender: str,
    recipients: tuple[str, ...],
    message: bytes,
) -> bool:
    # Compare the actual transport envelope and serialized MIME at the final
    # boundary. A closed header set also excludes future recipient extensions.
    if not _literal_recipient(recipient) or sender != SENDER or recipients != (recipient,):
        return False
    parsed = BytesParser(policy=policy.default).parsebytes(message)
    headers = list(parsed.raw_items())
    names = {name.lower() for name, _ in headers}
    if len(headers) != len(_HEADER_NAMES) or names != _HEADER_NAMES:
        return False
    values = {name.lower(): value for name, value in headers}
    if (
        values["from"] != SENDER or values["to"] != recipient
        or values["subject"] != _SUBJECT or values["mime-version"] != "1.0"
        or values["content-type"] != 'text/plain; charset="utf-8"'
        or values["content-transfer-encoding"] != "base64"
        or parsed.is_multipart() or parsed.defects
        or any(header.defects for header in parsed.values())
    ):
        return False
    return transport.send(sender=sender, recipients=recipients, message=message) is True


def notify(
    brief: str,
    *,
    detailed: bool,
    urgent: bool = False,
    owner_preference: Literal["inbox", "email"] | None = None,
    transport: Transport | None = None,
    config_path: Path | None = None,
) -> Delivery:
    """Route one existing notification. The inbox remains the reply surface.

    A transport is injected by deployment. There is no network implementation,
    account enrolment, inbound parser, or alternate sender in this module.
    """
    flags = {"detailed": detailed, "urgent": urgent, "owner_preference": owner_preference}
    if transport is None or choose_channel(email_ready=True, **flags).channel == "inbox":
        return Delivery(choose_channel(email_ready=False, **flags), "inbox")
    path = config_path if config_path is not None else CONFIG_PATH
    recipient = _load_recipient(path, datetime.now(timezone.utc))
    if recipient is None:
        return Delivery(choose_channel(email_ready=False, **flags), "inbox")
    try:
        account = transport.authenticated_account()
    except Exception:
        account = None
    choice = choose_channel(email_ready=account == SENDER, **flags)
    if choice.channel == "inbox":
        return Delivery(choice, "inbox")
    now = datetime.now(timezone.utc)
    if _load_recipient(path, now) != recipient:
        return Delivery(choose_channel(email_ready=False, **flags), "inbox")
    try:
        if isinstance(brief, str) and 0 < len(brief) <= _MAX_BRIEF_CHARS:
            if _send_checked(transport, recipient=recipient, sender=SENDER, recipients=(recipient,),
                             message=_message(recipient, brief, now)):
                return Delivery(choice, "sent")
    except Exception:
        # Provider errors can include addresses or account metadata. The
        # caller gets a status and keeps the existing request in the inbox.
        pass
    return Delivery(choice, "failed")
