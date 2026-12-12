# AGENTS.md — Poker Pipeline V2

## Database Rule (read first)
**Never write to the database except through the pipeline.** Only
`generate_dashboard.py` / `main.py` (ingest + mappings) may create or change
`poker.db`. For analysis, open it read-only or use the read-only copy:

```python
sqlite3.connect("file:poker.db?mode=ro", uri=True)   # any write raises an error
```
```bash
python tools/db_safety.py ro-copy    # makes poker_readonly.db (read-only file)
```

Never touch the backup vault (`%OneDrive%\PokerDBVault`). Don't commit any
`.db` file; they are gitignored.

## Everything else
See `CLAUDE.md` for project overview, commands, architecture and workflows.
Adding a new poker session: follow `.agents/skills/add-poker-session/SKILL.md`.
