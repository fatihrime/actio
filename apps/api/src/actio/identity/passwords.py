"""Passwords: hashed with Argon2id, which is slow and memory-hungry on purpose.

Someone who steals the table has to spend that time and memory on every guess. The
default parameters are the library's, RFC 9106's second recommended profile: 64 MiB of
memory and three passes, about 50 ms on a laptop.

Hashing blocks, so it runs in a worker thread, and at most a few hashes run at once:
each one takes 64 MiB, and a burst of logins must not exhaust the process's memory. The
others wait, and only so many of them. So whoever asks holds nothing meanwhile that
others need, a database connection above all.
"""

import asyncio
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

MIN_LENGTH = 10
MAX_LENGTH = 256
"""A password's length in characters. The upper bound keeps one request from making
the server hash megabytes."""

WAITING_AT_MOST = 32
"""How many hashes and checks wait for their turn at once: a few seconds' work, and room
for the 30 logins that one network address may send at once by default."""


class TooManyWaitingError(Exception):
    """`WAITING_AT_MOST` wait for their turn already. Nothing was hashed."""


class Passwords:
    """Hashes and checks passwords. One per process. Either raises `TooManyWaitingError`
    when too many wait already."""

    def __init__(self, hasher: PasswordHasher | None = None, *, at_once: int = 2) -> None:
        self._hasher = hasher or PasswordHasher()
        self._slots = asyncio.Semaphore(at_once)
        self._waiting = 0
        # Checked when there is no account to check against, so that "no such email"
        # takes as long as "wrong password", and the two can't be told apart by timing.
        self._decoy = self._hasher.hash(secrets.token_urlsafe(16))

    async def hash(self, password: str) -> str:
        async with self._in_turn():
            return await asyncio.to_thread(self._hasher.hash, password)

    async def verify(self, password_hash: str | None, password: str) -> bool:
        """Whether `password` matches. With no hash, does the same work and says no."""
        async with self._in_turn():
            matches = await asyncio.to_thread(self._matches, password_hash or self._decoy, password)
        return matches and password_hash is not None

    def needs_rehash(self, password_hash: str) -> bool:
        """True when the hash was made with weaker parameters than today's, so it can
        be replaced the next time its owner logs in."""
        return self._hasher.check_needs_rehash(password_hash)

    @asynccontextmanager
    async def _in_turn(self) -> AsyncIterator[None]:
        """One of the places, waited for in the order they came."""
        if self._waiting >= WAITING_AT_MOST:
            raise TooManyWaitingError
        self._waiting += 1
        try:
            await self._slots.acquire()
        finally:
            self._waiting -= 1  # whether its turn came or it was cut off
        try:
            yield
        finally:
            self._slots.release()

    def _matches(self, password_hash: str, password: str) -> bool:
        try:
            return self._hasher.verify(password_hash, password)
        except (VerificationError, InvalidHashError):
            return False
