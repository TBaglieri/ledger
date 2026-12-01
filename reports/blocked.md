# Blocked items

Append-only. Anything blocked for more than ~30 minutes: item id, owner, what was tried, what is needed.

## 2026-11-30 09:34–10:20 UTC · whole team · usage limit
- All teammates stopped on "You've hit your 5-hour limit" at once. Nothing to fix in the project: the team resumed after the reset. If it recurs, expect ~45–60 min pauses. The lead resumes each teammate by message after the reset.

## 2026-11-30 11:05–15:20 UTC · whole team · usage limit (second time)
- Same as the first stop: all teammates paused at once, then resumed by the lead after the reset. About 4h15m of wall-clock time lost.

## 2026-11-30 ~16:15–20:20 UTC · whole team · usage limit (third time)
- Same pattern. Lead resumed web and qa (open: W-03, W-04, W-05, Q-01..Q-04) and put analyst on light duty; ingest and fixtures on standby (all their items pass). Disk is at ~1.4 GiB free, which risks another ENOSPC.

## 2026-11-30 21:53–~01:25 UTC · ingest, analyst, web · usage limit (continuation run)
- All three CR teammates stopped mid-item on the 5-hour limit. Their uncommitted work was left in the tree. After the reset the lead resumed each one, told to check its own uncommitted diff first. qa had not been spawned yet (D-35).
