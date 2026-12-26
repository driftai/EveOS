# NovaWatch

Loopback companion monitor (`http://127.0.0.1:9091/`) hosted inside **EveOS → Agent Nexus → Nexus Browser → External Tools**.

- Watches visible activity for an exact pinned conversation through [Nexus Browser](../Nexus-Browser/server.js).
- Keeps **Send Now** strictly manual and **Recurring continuation** separately Windows-owner-authorized and bounded.
- Runtime source lives in `tools/NovaWatch/`; all machine-local grants, owner digests, and audit logs live exclusively in gitignored `data/runtime/novawatch/` (overridable via `NOVAWATCH_DATA_DIR`).

## Entry Points
- Server: [server.cjs](server.cjs)
- Launcher / health check: [launch.cjs](launch.cjs)
- Tests: [tests/settings.test.cjs](tests/settings.test.cjs), [tests/recurring-http.test.cjs](tests/recurring-http.test.cjs)
