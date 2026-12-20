"""Collect private 48-hour Instagram observations or show evidence for the next idea."""

import argparse
import json
import os
import sys
import time

from lib.env_loader import load_env
from lib.instagram_performance import FIELDS, collect, fetch_recent, idea_evidence


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("ideas", help="Read verified observations in this brand's store")
    commands.add_parser("fields", help="Print the field list for the Windsor connector")
    for action, help_text in [
        ("import", "Read a Windsor JSON object from stdin"),
        ("pull", "Fetch recent posts from the Windsor HTTP API"),
    ]:
        command = commands.add_parser(action, help=help_text)
        command.add_argument("--account", help="Expected account ID (defaults to WINDSOR_INSTAGRAM_ACCOUNT_ID)")
        command.add_argument("--preview", action="store_true", help="Check eligibility without saving")
        if action == "pull":
            command.add_argument("--watch", action="store_true", help="Repeat every 15 minutes until stopped")
    args = parser.parse_args(argv)
    if args.action == "fields":
        print(json.dumps(FIELDS))
        return 0
    load_env()
    if args.action == "ideas":
        print(json.dumps(idea_evidence(), ensure_ascii=False, indent=2))
        return 0

    account = args.account or os.getenv("WINDSOR_INSTAGRAM_ACCOUNT_ID")
    if not account:
        parser.error("Set WINDSOR_INSTAGRAM_ACCOUNT_ID or pass --account")
    key = os.getenv("WINDSOR_API_KEY", "")
    if args.action == "pull" and not key.strip():
        parser.error("Missing WINDSOR_API_KEY for pull. Use import with a connector response instead.")

    while True:
        try:
            payload = json.load(sys.stdin) if args.action == "import" else fetch_recent(account, key)
            counts = collect(payload, account, preview=args.preview)
            print(json.dumps({"preview": args.preview, "counts": counts}), flush=True)
            if counts.get("outside_window"):
                print("Some posts have no verified 48-hour observation. Older totals were skipped.",
                      file=sys.stderr, flush=True)
            status = 1 if counts.get("invalid") or counts.get("stale") else 0
        except (OSError, ValueError) as exc:
            print(f"Instagram import failed: {exc}", file=sys.stderr, flush=True)
            status = 1
        if args.action != "pull" or not args.watch:
            return status
        time.sleep(900)


if __name__ == "__main__":
    raise SystemExit(main())
