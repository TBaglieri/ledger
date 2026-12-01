"""Linked sources: accounts Ledger fetches over an API instead of a file upload (Phase C).

A sync saves the provider's raw response as a JSON Lines file under the user's data dir and
then parses that file like any statement, so provenance stays file + line + raw text."""
