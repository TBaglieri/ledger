# How to start the overnight run

Do these steps on the machine that will run all night (your home server).

## 1. One-time tools

```bash
docker --version          # Docker for Postgres
node --version            # needs 20+
curl -LsSf https://astral.sh/uv/install.sh | sh
gh auth login             # GitHub CLI, if not already logged in
which tmux                # keeps the session alive after you disconnect
```

Plugins (run inside Claude Code on this machine, then restart Claude Code):

```
/plugin install superpowers@claude-plugins-official
/plugin install code-review@claude-plugins-official
/plugin install frontend-design@claude-plugins-official
/plugin install context7@claude-plugins-official
/plugin install playwright@claude-plugins-official
/plugin install typescript-lsp@claude-plugins-official
```

## 2. Set up the repo

```bash
cd ~/ledger                       # this folder
git init && git add -A && git commit -m "Starter files"
gh repo create ledger --private --source=. --push
cp .env.example .env              # then add your ANTHROPIC_API_KEY (optional)
```

Edit `.claude/settings.json` and replace `CHANGE-ME-to-a-random-topic-name` with a random topic name. Subscribe to the same topic in the ntfy phone app.

## 3. Launch

```bash
unset CLAUDE_CODE_EFFORT_LEVEL     # make sure it isn't set, or teammates can't use medium
tmux new -s ledger
claude --effort high
```

- Trust the folder when asked.
- Make sure the mode is **auto** (Shift+Tab cycles modes).
- Paste the prompt from `KICKOFF.md`.

## 4. Watch for 15–20 minutes, then sleep

Check that:
- `feature_list.json`, `init.sh`, and `claude-progress.md` exist and were committed
- Postgres starts (`docker compose ps`)
- Five teammates appear in the panel under the prompt. Select one, press Enter, and check its effort is medium.

Then press `Ctrl-b d` to detach. To check in later: `ssh` in and run `tmux attach -t ledger`.

## 5. In the morning

Read `MORNING_REPORT.md`, then `LEARNING.md`. Check `reports/` for accuracy, eval, and bug reports.
