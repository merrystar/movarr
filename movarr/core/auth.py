"""WebUI authentication store backed by SQLite (scrypt password hashing + HMAC HttpOnly cookies)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import secrets
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .state import StateStore

log = logging.getLogger("movarr")

SESSION_COOKIE_NAME = "movarr_session"
ACTION_TOKEN_HEADER = "X-Movarr-Action-Token"
SESSION_TTL_SEC = 60 * 60 * 24 * 30  # 30 days


def _hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${dk.hex()}"


def _verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt_hex, hash_hex = stored.split("$", 2)
        if scheme != "scrypt":
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(hash_hex)
        actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=len(expected))
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


class AuthStore:
    """Persists WebUI admin credentials and session signing key in SQLite (movarr.db)."""

    def __init__(self, state: "StateStore") -> None:
        self.state = state
        self.username: str = ""
        self.password_hash: str = ""
        self.session_secret: str = ""
        self.load()

    def load(self) -> None:
        try:
            row = self.state.get_auth()
            if row:
                self.username = row["username"].strip()
                self.password_hash = row["password_hash"].strip()
                self.session_secret = row["session_secret"].strip()
        except Exception as exc:
            log.warning("Failed to load auth record from SQLite: %s", exc)
        if not self.session_secret:
            self.session_secret = secrets.token_hex(32)

    def save(self) -> None:
        self.state.save_auth(self.username, self.password_hash, self.session_secret)

    @property
    def setup_required(self) -> bool:
        return not (self.username and self.password_hash)

    def complete_setup(self, username: str, password: str) -> None:
        u = username.strip()
        if not u or len(u) < 2:
            raise ValueError("Username must be at least 2 characters")
        if not password or len(password) < 4:
            raise ValueError("Password must be at least 4 characters")
        self.username = u
        self.password_hash = _hash_password(password)
        if not self.session_secret:
            self.session_secret = secrets.token_hex(32)
        self.save()

    def verify_credentials(self, username: str, password: str) -> bool:
        if self.setup_required:
            return False
        if not hmac.compare_digest(username.strip(), self.username):
            return False
        return _verify_password(password, self.password_hash)

    def update_credentials(
        self, current_password: str, new_username: str = "", new_password: str = ""
    ) -> None:
        if self.setup_required:
            raise ValueError("Initial setup has not been completed")
        if not _verify_password(current_password, self.password_hash):
            raise ValueError("Current password is incorrect")
        target_user = new_username.strip() or self.username
        if len(target_user) < 2:
            raise ValueError("Username must be at least 2 characters")
        self.username = target_user
        if new_password:
            if len(new_password) < 4:
                raise ValueError("New password must be at least 4 characters")
            self.password_hash = _hash_password(new_password)
        self.save()

    def create_session_token(self) -> str:
        payload = {
            "u": self.username,
            "exp": int(time.time()) + SESSION_TTL_SEC,
            "v": self.password_hash[-16:],
        }
        raw = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")).decode("ascii")
        sig = hmac.new(self.session_secret.encode("utf-8"), raw.encode("ascii"), hashlib.sha256).hexdigest()
        return f"{raw}.{sig}"

    def verify_session_token(self, token: str | None) -> str | None:
        if not token or self.setup_required or "." not in token:
            return None
        try:
            raw, sig = token.rsplit(".", 1)
            expected = hmac.new(
                self.session_secret.encode("utf-8"), raw.encode("ascii"), hashlib.sha256
            ).hexdigest()
            if not hmac.compare_digest(sig, expected):
                return None
            payload = json.loads(base64.urlsafe_b64decode(raw.encode("ascii")).decode("utf-8"))
            if int(payload.get("exp", 0)) < int(time.time()):
                return None
            if payload.get("u") != self.username:
                return None
            if payload.get("v") != self.password_hash[-16:]:
                return None
            return self.username
        except Exception:
            return None

    def create_action_token(self, item_id: str, action: str, category_id: str = "") -> str:
        """Create a stateless HMAC-SHA256 token scoped to one (item_id, action, category_id) and current password hash."""
        if not self.session_secret or self.setup_required:
            return ""
        msg = f"ntfy-action:{item_id.strip()}:{action.strip().lower()}:{category_id.strip()}:{self.password_hash[-16:]}"
        return hmac.new(self.session_secret.encode("utf-8"), msg.encode("utf-8"), hashlib.sha256).hexdigest()

    def verify_action_token(
        self, token: str | None, item_id: str, action: str, category_id: str = ""
    ) -> bool:
        """Verify a scoped HMAC action token (automatically invalidated if the admin password changes)."""
        if not token or not self.session_secret or self.setup_required:
            return False
        expected = self.create_action_token(item_id, action, category_id)
        return bool(expected) and hmac.compare_digest(token.strip(), expected)
