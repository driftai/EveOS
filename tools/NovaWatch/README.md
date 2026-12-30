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

### Waiting for an affected qualification

Use only with an already authorized mission. In the qualification terminal, set
`EVEOS_NOVAWATCH_WORKTREE` to the absolute path of the current registered Git worktree.
Run `npm run qualify:affected:timed -- --base <commit>` there. Remove the variable when
the task ends. Plan previews never register. The runner uses the main checkout's
private NovaWatch directory, or the monitor's explicit `NOVAWATCH_DATA_DIR`.
This does not start a monitor or authorize delivery, publication or retries.

Keep the approved objective and next tasks in Current-Mission.txt. The local
`qualification-wait.json` supplies the current run ID, HEAD, tree, PID, report,
deadline and next reconciliation step. A second scoped launch refuses an unsettled
run. The runner updates its heartbeat every 15 seconds and binds the final report
bytes on exit. A missing heartbeat for 90 seconds, a lost executor, an invalid
result or the two-hour bound calls for reconciliation, never automatic relaunch.
A confirmed delivery writes `qualification-wait.receipt.json`. The same run cannot
wake again. On interruption inspect that pair and the actual process and report
before starting new work. A leftover claim file must be reconciled with the
registration owner. Keep all private state outside Git.

Affected execution checks npm's child Python, UTF-8, and the selected DEX parser
and control inputs before launch. Use a qualified CPython 3.12 interpreter and
installed Playwright Chromium for DEX. Explicit parser bindings take precedence
over the checkout's local Git setting. Reuse remains limited to the existing owners.
