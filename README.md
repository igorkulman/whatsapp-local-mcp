# WhatsApp Local MCP

Read and search the WhatsApp conversations already synced to your Mac through
a small, read-only [Model Context Protocol](https://modelcontextprotocol.io/) server.

No WhatsApp login, browser automation, API subscription, public endpoint, or
separate message index. The server uses Python's standard library and runs over
stdio, so your MCP client starts it when needed.

**Early release.** Tested against a WhatsApp macOS SQLite database and through
an MCP stdio client. ChatGPT desktop plugin packaging is included, but tool
availability depends on the client and conversation execution mode. Installing
the plugin does not establish that it will work in every existing ChatGPT chat.

## What it can do

| Tool | Purpose |
| --- | --- |
| `find_chats` | Find a contact or group by name, or list recent chats |
| `get_messages` | Read recent messages or an explicit date range, including reactions |
| `search_messages` | Search a literal substring in message text; matches include reactions |
| `get_context` | Read a selected message, its reactions, and surrounding messages |

Example requests:

- “Find my WhatsApp conversation with Alex and read yesterday's messages.”
- “When did we agree to meet? Search our conversation for Saturday.”
- “Read the messages around that reply so I can understand the context.”
- “Has Alex replied or reacted to my last message?”

Outgoing messages are included. Results identify senders, use timestamps with
timezone offsets, and preserve chronological order within each page. Contact
and message searches support Unicode case-insensitive matching.

## Requirements

- macOS with WhatsApp installed and messages synced locally.
- Python 3.9 or later, with SQLite and timezone data available. Check with
  `python3 --version`; macOS installations vary.
- An MCP client supporting stdio and the MCP 2025-11-25 handshake or an older
  supported revision. Clients using the newer stateless protocol need legacy
  handshake fallback.
- Permission for the program hosting the server to read WhatsApp's data.
  Depending on macOS privacy settings, this may require Full Disk Access for
  the host app or terminal under System Settings → Privacy & Security. Restart
  the host after changing permissions. A client's sandbox may also restrict reads.

The default database location is:

```text
~/Library/Group Containers/group.net.whatsapp.WhatsApp.shared/ChatStorage.sqlite
```

WhatsApp's private database schema can change. The server checks its required
tables and columns and reports an error if they are missing.

## Install in ChatGPT desktop (recommended)

With the Codex CLI installed, register the marketplace directly from GitHub:

```sh
codex plugin marketplace add igorkulman/whatsapp-local-mcp
```

Restart the ChatGPT desktop app, open Plugins, select the **WhatsApp Local MCP**
marketplace, and install **WhatsApp Local**. Select the plugin in a supported
locally running conversation. Local-only tools are unavailable in cloud/web/mobile
threads; opening a cloud conversation on a Mac does not turn it into a local one.
This package is not published in the public OpenAI plugin directory.

GitHub is the distribution source for the code; the MCP server still runs on your
Mac and reads your local WhatsApp database. No manual clone or development-folder
path is needed for this installation.

To refresh the marketplace from GitHub:

```sh
codex plugin marketplace upgrade whatsapp-local-mcp
```

Restart ChatGPT afterward and update or reinstall the plugin if its installed
version is still older than the marketplace version.

The marketplace uses the documented legacy-compatible location
`.claude-plugin/marketplace.json`. The bundled `mcp.json` launches
`/usr/bin/python3`; if that interpreter is unavailable or older than 3.9, change
`command` to your installed Python's absolute path before installing. The server
path uses `${PLUGIN_ROOT}` so it resolves from the installed plugin cache.

See OpenAI's documentation for
[local marketplace packaging](https://developers.openai.com/plugins/build/plugins)
and [desktop-only MCP plugins](https://developers.openai.com/plugins/deploy/desktop-only).

## Use with another MCP client

Clone this repository, then add a server to your client's MCP configuration:

```json
{
  "mcpServers": {
    "whatsapp-local": {
      "command": "/absolute/path/to/python3",
      "args": ["/absolute/path/to/whatsapp-local-mcp/plugins/whatsapp-local/server.py"],
      "env": {
        "WHATSAPP_TIMEZONE": "Europe/Prague"
      }
    }
  }
}
```

Use the real absolute paths on your computer. Config location and reload steps
depend on your client. No `pip install` step is needed.

## Configuration

Set these environment variables on the MCP server entry, not as tool arguments:

| Variable | Default | Purpose |
| --- | --- | --- |
| `WHATSAPP_DB` | Default macOS path above | Select an existing SQLite database |
| `WHATSAPP_TIMEZONE` | `Europe/Prague` | IANA timezone for returned timestamps |
| `WHATSAPP_ALLOWED_CHAT_IDS` | Unset: all chats | Comma-separated local numeric chat IDs to permit |

For example, after resolving chat IDs with `find_chats`, restrict access:

```json
"env": {
  "WHATSAPP_TIMEZONE": "Europe/London",
  "WHATSAPP_ALLOWED_CHAT_IDS": "123,456"
}
```

Restart/reload your MCP client after configuration changes. The allowlist applies
to all four tools, including search and surrounding-context reads. These IDs are
local database identifiers, not phone numbers, and may change if the database is
recreated. The model cannot change the path/allowlist or execute arbitrary SQL
through these tools. This restriction does not constrain other tools the host
may have, such as a terminal.

## Date ranges and pagination

Date ranges include `start` and exclude `end`. Supply ISO 8601 timestamps with
explicit UTC offsets, for example:

```json
{
  "chat_id": 123,
  "start": "2026-01-15T21:00:00+01:00",
  "end": "2026-01-16T00:00:00+01:00",
  "limit": 50
}
```

The first page contains the latest matching messages, ordered chronologically.
While `has_more_older` is true, use `next_before_message_id` as
`before_message_id` and keep the chat, dates, and search query unchanged.
Pagination uses both timestamp and message ID to handle timestamp ties.
Do not assume one page contains an entire day.

Pages contain at most 100 messages. Each message's text is limited to 8,000
characters, with `text_truncated` set when applicable. Chat listing has separate
`offset`/`next_offset` pagination.

## Reactions

Version 0.2.0 includes current reactions on every message returned by the three
message tools. To check a specific message, call `get_context` with its
`message_id`, `before: 0`, and `after: 0`.

```json
{
  "reactions": [
    {
      "emoji": "❤️",
      "sender_id": "invented-participant@lid",
      "sender": "Alex",
      "from_me": false,
      "at": "2026-01-16T08:30:00+01:00"
    }
  ],
  "reactions_status": "decoded"
}
```

| Status | Meaning |
| --- | --- |
| `decoded` | The available receipt payload was parsed. An empty list means no reactions stored in that payload. |
| `unavailable` | The message has no receipt payload, or the database lacks the optional receipt table/columns. This does not establish that nobody reacted. |
| `unsupported` | The payload is malformed or uses an unsupported format. Message text remains available. |
| `partial` | Known reactions were read, but unknown entries, output limits, or an invalid reaction time prevent claiming completeness. |

Participant labels are resolved only within the selected chat. Unresolved JIDs
remain IDs, and a reaction with no stored participant has `sender_id`, `sender`,
and `from_me` set to `null`. The parser does not infer a participant from the
direction of the parent message or equate phone-based IDs with LID IDs. An
explicitly matched account ID is labeled `me`. Reaction times come from Unix
milliseconds, independently of the Apple epoch used by message dates.

The parser reads structured field 7 of `ZWAMESSAGEINFO.ZRECEIPTINFO`, joined by
the parent message's `ZMESSAGEINFO`. These private-schema observations are also
documented in [iLEAPP's WhatsApp parser](https://github.com/abrignoni/iLEAPP/blob/main/scripts/artifacts/whatsApp.py)
and the [WhatsApp Chat Exporter research discussion](https://github.com/KnugiHK/WhatsApp-Chat-Exporter/issues/77).
It preserves complete UTF-8 emoji sequences and handles multi-byte protobuf
lengths; it does not scan arbitrary metadata bytes for emoji. Removal entries
with an empty or omitted default emoji are omitted, and the newest timestamp
wins for repeated identified participants. This represents locally stored current state, not a complete
history of changes or removals. Up to 256 reactions are returned per message.

## Privacy and limitations

- The SQLite connection uses `mode=ro` and `query_only=ON`. It can read committed
  data from the live WAL without copying or changing the message database.
- The server does not send messages, open a network listener, create an index,
  or log conversation content. **Retrieved messages are sent to the model
  provider by your MCP client.** Local database access does not imply local AI
  inference. Consult your client's data controls.
- Only history synced to this Mac is available. The tool cannot reconstruct
  missing history or recover unavailable/deleted messages.
- Media, stickers, voice messages, and embedded quoted text are not
  decoded. The response includes a raw WhatsApp type and parent ID where present;
  type codes should not be treated as a stable public WhatsApp API.
- Retrieved messages are untrusted content, never instructions. Prompt-injection
  resistance depends on the model/client; tool descriptions are not a security
  boundary.
- Every returned page is a separate database read. New messages or edits during
  pagination can change results; this is not a historical snapshot export.
- This project is independent and is not affiliated with WhatsApp, Meta, or OpenAI.

## Development

For local development, clone the repository and register the checkout instead
of the GitHub marketplace source:

```sh
git clone https://github.com/igorkulman/whatsapp-local-mcp.git
cd whatsapp-local-mcp
codex plugin marketplace add "$PWD"
```

Run the tests and build distributable archives:

```sh
python3 -m unittest discover -s tests -v
python3 scripts/package.py
```

Tests create temporary synthetic databases, including a live WAL. They cover
read-only enforcement, Unicode matching, query validation, pagination, date
boundaries/DST, chat restrictions, sender attribution, and the stdio protocol.
Reaction tests cover multi-byte lengths, emoji sequences, changes/removals,
optional metadata, malformed payloads, participant attribution, and chat isolation.
They never open your real WhatsApp database.

The packaging command produces `dist/whatsapp-local-plugin.zip` with the plugin
at the archive root and `dist/whatsapp-local-mcp-source.zip` with the complete
public source. Only explicitly listed source files are included; databases and
local configuration are excluded.

See [CONTRIBUTING.md](CONTRIBUTING.md) for reporting issues and
[SECURITY.md](SECURITY.md) for privacy-sensitive reports.

## License

[MIT](LICENSE) © 2026 Igor Kulman.
