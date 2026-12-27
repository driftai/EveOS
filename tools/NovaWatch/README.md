# NovaWatch

Loopback companion monitor (`http://127.0.0.1:9091/`) hosted inside **EveOS → Agent Nexus → Nexus Browser → External Tools**.

- Watches visible activity for an exact pinned conversation through [Nexus Browser](../Nexus-Browser/server.js).
- Keeps **Send Now** strictly manual and **Recurring continuation** separately Windows-owner-authorized and bounded.
- Runtime source lives in `tools/NovaWatch/`; all machine-local grants, owner digests, and audit logs live exclusively in gitignored `data/runtime/novawatch/` (overridable via `NOVAWATCH_DATA_DIR`).

## Entry Points
- Server: [server.cjs](server.cjs)
- **Start Mission** opens exact Windows-owner approval; an unavailable composer can delay the approved mission without consuming attempts or changing the final send guard. Return to the locked Nova tab for a fresh clear composer check. A real provider hold, lost binding or unresolved send remains fenced.
- **Resolve hold (Drift)** requests a separate Windows confirmation when no owner key is entered. It releases only an actual owner hold, never an unresolved delivery or completed mission, and leaves automatic sending off. With no owner hold, the dashboard reports that instead of pretending to clear a provider/composer wait.
- Launcher / health check: [launch.cjs](launch.cjs)
- Tests: [tests/settings.test.cjs](tests/settings.test.cjs), [tests/recurring-http.test.cjs](tests/recurring-http.test.cjs)
