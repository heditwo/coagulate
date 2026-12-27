# Chat

Each player has one `chat.State`. Call `handle` for each input and `tick` once per connection tick. Supply the current time, service keys, limits and signable command arguments. Apply the action before the disconnect reason.

For each recipient, call `prepare` before delivery and `track` after delivery. The recipient can use only the signatures that were in its cache before the message.

The server adapter in `server/net/chat_adapter.blood` converts packets and chat events. This package uses only `core` and `crypto`.
