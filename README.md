# Ledger

*Work in progress: this README is completed at the end of the build with the architecture diagram, setup and the latest accuracy/eval numbers.*

Ledger parses messy brokerage and crypto statements (PDF and CSV) into a clean Postgres dataset where every number traces back to its source file, page and line. It flags anything that doesn't reconcile, and lets an AI answer portfolio questions through an MCP server, with an eval suite measuring how often it's right.

See `SPEC.md` for the full spec and `CLAUDE.md` for commands.
