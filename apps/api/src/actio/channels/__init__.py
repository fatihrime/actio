"""Channels: conversations held on another service's chat, such as a private chat with
the installation's Telegram bot (ADR 0077).

- `models`: the tables, a chat on a channel and each message it sent;
- `inbox`: taking a message in, with the guest account its chat is;
- `replies`: answering a chat's waiting messages, one at a time, as questions put to
  the models, and what is sent back;
- `drawing`: an answer's Markdown read, and written as the rich HTML Telegram draws, of
  Actio's own tags alone, and cut at its blocks into the parts a message takes;
- `telegram`: Telegram's own: its Bot API's client, how its updates are fetched and
  read, and how a text is sent, as it is or drawn.

All but `telegram`, and `drawing`'s HTML, know no channel's own form, so that another
channel's messages are taken in and answered by the same code. Nothing here knows of the
API's own HTTP, nor reads the clock: a clock is handed in.
"""
