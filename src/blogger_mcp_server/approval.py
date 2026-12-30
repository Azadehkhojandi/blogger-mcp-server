"""Private tunnel approval through the local controlling terminal only."""

import json
import os
import secrets
import select
from collections.abc import Mapping
from enum import Enum
from threading import Lock
from time import monotonic

_prompt = Lock()


class Approval(Enum):
    APPROVED = "Local approval accepted."
    BUSY = "Another draft request is awaiting approval."
    UNAVAILABLE = "The foreground terminal is unavailable."
    EXPIRED = "The approval window expired."
    DECLINED = "The terminal received a blank response."
    INCOMPLETE = "The terminal did not receive a complete line."
    MISMATCH = "The entered code did not match this request."


def approve_draft(tool: str, arguments: Mapping[str, object]) -> Approval:
    if not _prompt.acquire(blocking=False):
        return Approval.BUSY
    try:
        fields = {k: v for k, v in arguments.items() if k != "page_token"}
        # Escape control sequences and keep all content off MCP pipes and logs.
        details = json.dumps(fields, ensure_ascii=True)
        code = secrets.token_hex(3)
        with (
            open("/dev/tty", "r", encoding="utf-8") as reader,
            open("/dev/tty", "w", encoding="utf-8") as writer,
        ):
            if os.tcgetpgrp(reader.fileno()) != os.getpgrp():
                return Approval.UNAVAILABLE
            writer.write(
                f"\nUntrusted request data: {details}\n"
                f"Allow {tool} and share its result with ChatGPT? "
                f"Type {code} within 45 seconds or press Return to deny: "
            )
            writer.flush()
            deadline = monotonic() + 45
            if not select.select([reader], [], [], 45)[0]:
                result = Approval.EXPIRED
            else:
                line = reader.readline(64)
                answer = line.strip(" \t\u00a0\r\n")
                if monotonic() > deadline:
                    result = Approval.EXPIRED
                elif not line.endswith("\n"):
                    result = Approval.INCOMPLETE
                elif not answer:
                    result = Approval.DECLINED
                elif answer == code:
                    result = Approval.APPROVED
                else:
                    result = Approval.MISMATCH
            writer.write(f"\n{tool}: {result.value}\n")
            writer.flush()
            return result
    except (OSError, ValueError, RecursionError):
        return Approval.UNAVAILABLE
    finally:
        _prompt.release()
