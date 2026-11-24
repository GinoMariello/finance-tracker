# finance-tracker

Personal finance app (resume project): bank CSV import → LLM categorization → API, Postgres, Docker/AWS, BI dashboard. Built one feature at a time.

## Rules
- **Grill before push.** Before any `git push`, run `/grill-me:grill-me` on everything since the last push, including why each new dependency exists. Only after the user passes, record it: `git rev-parse HEAD >> .git/grilled`. The `.git/hooks/pre-push` hook blocks un-grilled commits.
- Money is `Decimal`, never `float`.
- Fake data only in tests and fixtures. Never commit a real bank statement.
- No Claude attribution lines in commits or PRs.

## Commands
- Setup: `python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt`
- Tests: `.venv/bin/python -m pytest -q`
