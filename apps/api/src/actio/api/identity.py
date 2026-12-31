"""Routes for sessions and accounts.

- A guest: `POST /api/session/guest`.
- A lasting account: `POST /api/account` to sign up, `POST /api/session` to log in,
  `PUT /api/account/password` to change the password.
- Either: `GET /api/me`, `DELETE /api/session` to log out here, `DELETE /api/sessions`
  to log out everywhere, and `GET` and `PUT /api/instructions`, what the account wrote
  for every answer in its conversations to go by (ADR 0098), and the style it chose
  (ADR 0099).

The routes that create something or try a password count the attempt first, against
the limits in `actio.api.rate_limits`, and answer 429 when there is no room. The two of
the instructions count nothing: they make nothing new, and write one row over.
"""

import logging
import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Response
from pydantic import EmailStr, Field, field_validator
from sqlalchemy.exc import SQLAlchemyError

from actio.api.body import Body
from actio.api.dependencies import (
    NEEDS_A_SESSION,
    NO_SESSION,
    AppResources,
    AppSettings,
    CurrentPrincipal,
    Database,
    Now,
    PasswordHashing,
    PrincipalIfAny,
    clear_session_cookie,
    set_session_cookie,
)
from actio.api.described import Described
from actio.api.problems import Problem
from actio.api.rate_limits import Limits
from actio.chat import conversations
from actio.core.resources import Resources
from actio.core.text import MARK
from actio.identity import accounts, sessions
from actio.identity.passwords import MAX_LENGTH, MIN_LENGTH, TooManyWaitingError
from actio.identity.sessions import Principal
from actio.knowledge import documents

logger = logging.getLogger(__name__)
router = APIRouter(tags=["identity"])

TOO_MANY: dict[int | str, dict[str, Any]] = {
    429: {"description": "Too many attempts. `Retry-After` says how long to wait."},
    503: {"description": "Attempts can't be counted right now, so this one is refused."},
}

TOO_MANY_PASSWORDS: dict[int | str, dict[str, Any]] = {
    **TOO_MANY,
    503: {
        "description": "Attempts can't be counted right now, or too many passwords wait to be"
        " checked, and `Retry-After` says when to try again. This one is refused."
    },
}
"""`TOO_MANY`, for a route that checks a password or hashes a new one."""


def too_many_waiting() -> Problem:
    """Why a password isn't checked or hashed for now (`TooManyWaitingError`): so many
    wait already. The attempt was counted, as any other."""
    return Problem(
        503,
        "Too many people are logging in right now. Try again in a moment.",
        headers={"Retry-After": "1"},
    )


class Me(Described):
    """Who the session belongs to."""

    id: uuid.UUID
    is_guest: bool
    email: str | None
    session_expires_at: datetime

    @classmethod
    def of(cls, principal: Principal) -> "Me":
        return cls(
            id=principal.user_id,
            is_guest=principal.is_guest,
            email=principal.email,
            session_expires_at=principal.session_expires_at,
        )


class SignUp(Body):
    email: EmailStr = Field(max_length=254)
    password: str = Field(min_length=MIN_LENGTH, max_length=MAX_LENGTH)

    @field_validator("email")
    @classmethod
    def _is_somebodys(cls, email: str) -> str:
        """An address with U+FFFD in it is nobody's mailbox. That mark stands where a
        body held a character that can't be stored (`Body`), and the rules for an
        address take it for a letter of some script."""
        if MARK in email:
            raise ValueError("an email address can't hold a character that can't be shown")
        return email


class LogIn(Body):
    # No rules about their form here: a malformed address is simply a wrong login.
    email: str = Field(max_length=254)
    password: str = Field(max_length=MAX_LENGTH)


class PasswordChange(Body):
    current_password: str = Field(max_length=MAX_LENGTH)
    new_password: str = Field(min_length=MIN_LENGTH, max_length=MAX_LENGTH)


class Instructions(Described):
    """What every answer in your conversations is to go by: what you wrote for them, and
    the style you chose."""

    text: str
    """What you wrote, as it is kept, without the white space at its ends. Empty: you
    wrote nothing, whatever `style` says."""
    style: accounts.Style | None
    """The style you chose, a ready-made way of answering: `concise`, short answers, to
    the point; `explanatory`, step by step, with terms explained and examples; `formal`, a
    professional tone. `null`: none, whatever `text` says."""

    @classmethod
    def of(cls, kept: accounts.Instructions) -> "Instructions":
        return cls(text=kept.text or "", style=kept.style)


class InstructionsChange(Body):
    text: str = Field(max_length=accounts.INSTRUCTIONS_AT_MOST)
    """What every answer is to go by, in your own words, such as "Always answer in
    Turkish". It is kept without the white space at its ends. An empty text, or one of
    white space alone, takes what you wrote away, and leaves the style to `style`."""
    style: accounts.Style | None = None
    """A ready-made way of answering: `concise`, short answers, to the point;
    `explanatory`, step by step, with terms explained and examples; `formal`, a
    professional tone. It is told to the model of every question you ask in the chat,
    before your own instructions, and counts as part of every question's prompt. It holds
    in the chat alone. `null`, or left out: no style, and the one you had is taken
    away."""


@router.post("/api/session/guest", status_code=201, responses={200: {"model": Me}, **TOO_MANY})
async def start_guest_session(
    response: Response,
    background: BackgroundTasks,
    current: PrincipalIfAny,
    db: Database,
    limits: Limits,
    resources: AppResources,
    now: Now,
    settings: AppSettings,
) -> Me:
    """Start a session as a new guest, and set its cookie.

    A browser that already has a live session keeps it and gets 200: opening the page
    twice doesn't create two guests. 429 when too many guests were created from the
    client's address.
    """
    if current is not None:
        response.status_code = 200
        return Me.of(current)
    await limits.new_guest()
    token, principal = await sessions.start_guest_session(db, now=now)
    await db.commit()
    set_session_cookie(response, settings, token, principal, now=now)
    # Each new guest makes room by clearing out some expired ones, so their rows can't
    # pile up. After the response: the newcomer doesn't wait for it.
    background.add_task(_delete_expired, resources, now)
    return Me.of(principal)


async def _delete_expired(resources: Resources, now: datetime) -> None:
    """Delete a batch of expired guests and sessions, as its own unit of work."""
    try:
        async with resources.database() as db:
            await sessions.delete_expired(db, now=now)
            await db.commit()
    except (SQLAlchemyError, OSError) as error:
        # Nothing is lost: what wasn't deleted now is still expired at the next sweep.
        logger.warning("deleting expired guests failed (%s)", type(error).__name__)


@router.post(
    "/api/account",
    status_code=201,
    responses={
        409: {"description": "The email address has an account, or you are logged in to one."},
        **TOO_MANY_PASSWORDS,
    },
)
async def sign_up(
    body: SignUp,
    response: Response,
    current: PrincipalIfAny,
    db: Database,
    passwords: PasswordHashing,
    limits: Limits,
    now: Now,
    settings: AppSettings,
) -> Me:
    """Create a lasting account, and log in to it.

    A guest who signs up keeps the same account id and everything it owns. 409 when the
    address is already registered, or when this session already has an account. 429
    when too many sign-ups were tried from the client's address.
    """
    await limits.sign_up()
    try:
        token, principal = await accounts.sign_up(
            db, passwords, email=body.email, password=body.password, current=current, now=now
        )
    except accounts.EmailTakenError:
        raise Problem(409, "An account with this email address already exists.") from None
    except accounts.NotAGuestError:
        raise Problem(409, "You already have an account. Log out to create another.") from None
    except TooManyWaitingError:
        raise too_many_waiting() from None
    await db.commit()
    set_session_cookie(response, settings, token, principal, now=now)
    return Me.of(principal)


@router.post(
    "/api/session",
    responses={401: {"description": "Wrong email address or password."}, **TOO_MANY_PASSWORDS},
)
async def log_in(
    body: LogIn,
    response: Response,
    current: PrincipalIfAny,
    db: Database,
    passwords: PasswordHashing,
    limits: Limits,
    now: Now,
    settings: AppSettings,
) -> Me:
    """Log in with an email address and a password, and set a new session's cookie.

    401 for an unknown address and for a wrong password alike. The session this browser
    had before, if any, ends. A guest's is deleted with the guest, whose conversations
    and documents move to the account. Its instructions and its style don't: the account's
    own stay as they were.

    429 after too many attempts from the client's address, or for this email address
    from anywhere. Every attempt counts, right or wrong, and a refused one isn't checked
    at all: the right password gets a 429 too.
    """
    await limits.log_in(body.email)
    try:
        started = await accounts.log_in(
            db, passwords, email=body.email, password=body.password, now=now
        )
    except TooManyWaitingError:
        raise too_many_waiting() from None
    if started is None:
        raise Problem(401, "Wrong email address or password.")
    token, principal = started
    if current is not None:
        if current.is_guest:
            # The guest turned out to have an account: what they started as a guest
            # goes with them, before the guest is deleted. Its documents count against
            # the account's plan from then on, and nothing is refused for them here.
            await conversations.move_all(db, from_user=current.user_id, to_user=principal.user_id)
            await documents.move_all(db, from_user=current.user_id, to_user=principal.user_id)
        await sessions.end_session(db, current.session_id)
    await db.commit()
    set_session_cookie(response, settings, token, principal, now=now)
    return Me.of(principal)


@router.put(
    "/api/account/password",
    status_code=204,
    responses={
        **NO_SESSION,
        403: {"description": "The current password is wrong."},
        409: {"description": "A guest has no password to change."},
        **TOO_MANY_PASSWORDS,
    },
)
async def change_password(
    body: PasswordChange,
    response: Response,
    current: CurrentPrincipal,
    db: Database,
    passwords: PasswordHashing,
    limits: Limits,
    now: Now,
    settings: AppSettings,
) -> None:
    """Change the password. Every other browser is logged out; this one gets a new cookie.

    403 when the current password is wrong; 409 for a guest, who has none. 429 after
    too many password attempts for this account, logins included.
    """
    if current.email is None:
        raise Problem(409, "A guest has no password. Sign up with POST /api/account.")
    await limits.change_password(current.email)
    try:
        token, principal = await accounts.change_password(
            db,
            passwords,
            user_id=current.user_id,
            current_password=body.current_password,
            new_password=body.new_password,
            now=now,
        )
    except accounts.WrongPasswordError:
        raise Problem(403, "The current password is wrong.") from None
    except TooManyWaitingError:
        raise too_many_waiting() from None
    await db.commit()
    set_session_cookie(response, settings, token, principal, now=now)


@router.get("/api/me", responses=NO_SESSION)
async def me(principal: CurrentPrincipal) -> Me:
    """Who you are, according to your session cookie. 401 without a live session."""
    return Me.of(principal)


@router.get("/api/instructions", responses=NO_SESSION)
async def get_instructions(current: CurrentPrincipal, db: Database) -> Instructions:
    """Your instructions: what you wrote for every answer in your conversations to go by,
    and the style you chose for them.

    A guest has its own too, and keeps them when it signs up. A guest that logs in to an
    account leaves them behind, and the account's stay as they were."""
    return Instructions.of(await accounts.instructions_of(db, current.user_id))


@router.put("/api/instructions", responses=NO_SESSION)
async def replace_instructions(
    body: InstructionsChange, current: CurrentPrincipal, db: Database
) -> Instructions:
    """Replace your instructions, the text and the style both, and answer with them as they
    were kept.

    From then on they are told to the model of every question you ask in the chat, in an
    earlier conversation too, and for an answer asked again. They count as part of every
    question's prompt, in what it costs and in the model's context window. They are never
    told to a chat of the installation's channels, nor to a request of the developer
    gateway. 422 for a text that is too long, or a style there is none of, and nothing
    changes. 401 too when your account went while the text came, as a guest's does when it
    logs in from another tab: nothing was kept."""
    try:
        kept = await accounts.keep_instructions(db, current.user_id, body.text, body.style)
    except accounts.AccountGoneError:
        # Its session was there when it came, and went with its account meanwhile.
        raise Problem(401, NEEDS_A_SESSION) from None
    await db.commit()
    return Instructions.of(kept)


@router.delete("/api/session", status_code=204)
async def end_session(
    response: Response, current: PrincipalIfAny, db: Database, settings: AppSettings
) -> None:
    """Log out of this browser, and clear its cookie. A guest's account is deleted.

    Always 204: ending a session that is already gone is not an error.
    """
    if current is not None:
        await sessions.end_session(db, current.session_id)
        await db.commit()
    clear_session_cookie(response, settings)


@router.delete("/api/sessions", status_code=204, responses=NO_SESSION)
async def end_all_sessions(
    response: Response, current: CurrentPrincipal, db: Database, settings: AppSettings
) -> None:
    """Log out of every browser at once, this one included."""
    await sessions.end_all_sessions(db, current.user_id)
    await db.commit()
    clear_session_cookie(response, settings)
