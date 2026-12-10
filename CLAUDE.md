# Kaleido

Follow the binding [working rules for agents](https://github.com/Levtos/control/blob/main/docs/workflow/working-rules.md),
the [collaboration rules](https://github.com/Levtos/control/blob/main/docs/workflow/collaboration-rules.md)
and the [Codex bootstrap](https://github.com/Levtos/control/blob/main/docs/workflow/codex-bootstrap.md).
The assignment is the GitHub Issue named by Benni; it states size and scope.

At the beginning of each new agent session, load the current canonical working rules and the active
Issue contract. For resumed work, verify and use the last checkpoint instead of rereading history.
If the central rules cannot be accessed, report the limitation before implementing.

Repository-specific:

- The binding plan is `docs/lastenheft.md`. Decisions are quoted in `docs/entscheidungsakte.md`; where the two differ, the Entscheidungsakte (and Issue #1) wins and the difference is reported.
- Kaleido contains no domain logic (no light, climate, blind or media rules). Domain logic lives in plugins with their own repositories, versions and releases (G6, G7).
- Home Assistant must never become unstable through Kaleido. Latency values are targets, gates check correctness and stability.
- No Shadow mode anywhere (V1). F1: the PC is never shut down or switched off automatically.
- Backend, code and identifiers in English; user interface in German (Du-Form).
- Never commit or print secrets, tokens, real media titles or private data. Never call tools that return app options with secrets.
- Prisma code is not changed from this repository. A needed Prisma extension is reported as a finding on the Issue with the concrete need (principle E+7).
