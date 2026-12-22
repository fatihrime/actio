"""Channels: conversations held on another service's chat, such as a private chat with
the installation's Telegram bot (ADR 0077), or with its WhatsApp number (ADR 0083).

- `models`: the tables, a chat on a channel, with who has taken it over, each message it
  sent, and its lines, what was written in it that no conversation holds;
- `inbox`: taking a message in, with the guest account its chat is, and what is kept of a
  request for a person, and of what a chat writes while a person has it;
- `handover`: the inbox, where a person of the installation finds the chats that asked for
  one and what was said in one (ADR 0086), and takes one over, answers in it and hands it
  back (ADR 0087);
- `arrivals`: a channel's messages as they arrive, each kept and its chat woken, a new
  chat counted against the new guests' limit, the same for every channel;
- `replies`: answering a chat's waiting messages, those sent in a burst as one question
  put to the models, once the chat has fallen quiet, and what is sent back; none of them
  while a person has the chat;
- `drawing`: an answer's Markdown read, and written as the rich HTML Telegram draws, of
  Actio's own tags alone, or in the marks WhatsApp draws of a text, and cut at its blocks
  into the parts a message takes;
- `calls`: how the channels' clients call their services over HTTP;
- `telegram`: Telegram's own: its Bot API's client, how its updates are fetched and
  read, and how a text is sent, as it is or drawn;
- `whatsapp`: WhatsApp's own: a delivery to the webhook checked and read, and the Cloud
  API's client, how a text and a read receipt are sent.

All but `telegram` and `whatsapp`, and `drawing`'s two forms, know no channel's own form,
so that every channel's messages are taken in and answered by the same code. Nothing here
knows of the API's own HTTP, nor reads the clock: a clock is handed in.
"""
