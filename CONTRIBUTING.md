# Contributing

Small fixes and reproducible bug reports are welcome. Run the synthetic test suite
with `python3 -m unittest discover -s tests -v` before submitting changes.

Please describe your macOS, WhatsApp, Python, and MCP client versions, the tool
that failed, and the error message. Use invented contact names and message text.
Never attach your WhatsApp database, database journals, chat exports, personal
screenshots, access tokens, or real conversations to a public issue or pull request.

For schema changes, share table/column names and types rather than database rows.
Add synthetic fixtures that reproduce the problem. Keep the server read-only and
avoid introducing message-content logging or unnecessary runtime dependencies.

Use the repository's private vulnerability reporting feature for security issues
when it is available; see SECURITY.md.
