"""Durable single-host creation reservations. No article content or credentials."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .auth import PrivateJsonStore
from .content import Resource, resource, valid_id
from .errors import safe_error


def digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


class CreationJournal:
    def __init__(
        self, token_path: Path, account: str, blog: str, request_id: str, body: Resource
    ) -> None:
        self.store = PrivateJsonStore(
            token_path.expanduser().with_name(".blogger-draft-requests.json")
        )
        self.key = digest([account, blog, request_id])
        self.payload = digest(body)

    def reserve(self) -> str | None:
        with self.store.locked(create=True):
            data = self.store.load() if self.store.path.exists() else {}
            if self.key in data:
                record = resource(data[self.key])
                if record.get("payload") != self.payload:
                    raise safe_error("CONFLICT")
                if not valid_id(record.get("id")):
                    raise safe_error("OUTCOME_UNKNOWN")
                return str(record["id"])
            if len(data) >= 10000 or "refresh_token" in data:
                raise safe_error("CONFIGURATION_ERROR")
            data[self.key] = {"payload": self.payload, "id": None}
            self.store.replace_locked(data)
            return None

    def complete(self, post_id: str) -> None:
        with self.store.locked():
            data = self.store.load()
            if data.get(self.key) != {"payload": self.payload, "id": None}:
                raise safe_error("OUTCOME_UNKNOWN")
            data[self.key] = {"payload": self.payload, "id": post_id}
            self.store.replace_locked(data)
