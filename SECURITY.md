# Security and privacy

This is an early release with no independent security audit. It exposes the
messages accessible to its process to the configured MCP client. Unless an
allowlist is configured, that means every chat synced to the selected database.

The server is read-only and has no network transport. Its host process and MCP
client remain responsible for OS permissions, tool approval, and handling the
messages returned to a model provider. Other host tools are outside this server's
access controls.

Do not publish databases, chat exports, phone numbers, private message text, or
credentials in issues. If GitHub's private vulnerability reporting is enabled,
use the repository's Security → Advisories → Report a vulnerability option.
If that option is unavailable, open an issue asking for a private reporting
channel without disclosing the vulnerability or private data. No private
reporting channel or response-time commitment is currently guaranteed.
