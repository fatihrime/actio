"""Channels: conversations held on another service's chat, such as a private chat with
the installation's Telegram bot (ADR 0077).

- `models`: the tables, a chat on a channel and each message it sent;
- `inbox`: taking a message in, with the guest account its chat is;
- `replies`: answering a chat's waiting messages, one at a time, as questions put to
  the models, and what is sent back;
- `telegram`: Telegram's own: its Bot API's client, how its updates are fetched and
  read, and how a text is sent.

All but `telegram` know no channel's own form, so that another channel's messages are
taken in and answered by the same code. Nothing here knows of the API's own HTTP, nor
reads the clock: a clock is handed in.
"""
