"""Record human re-verification of directory records; never fabricate it.

A record's ``verified_at`` asserts a person checked the provider's own source on
that date. This module records an operator assertion, not proof of a provider check. It
moves that date forward only for explicitly named records.
It cannot move a date backward, touch sample records, or guess: an unchecked
record keeps its old date and goes stale on schedule.
"""
import argparse
import json
import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .data import MAX_SNAPSHOT_BYTES, load_resources
from .freshness import DEFAULT_MAX_AGE, Freshness, resource_freshness
from .models import Resource


def _aware(at: datetime) -> datetime:
    if at.tzinfo is None or at.utcoffset() is None:
        raise ValueError("re-verification time must include a timezone")
    return at


def _validated(resources):
    checked = [Resource.model_validate(item.model_dump()) for item in resources]
    if len({item.id for item in checked}) != len(checked):
        raise ValueError("duplicate resource IDs")
    return checked


def _horizon_hours(value):
    try:
        hours = int(value)
    except (ValueError, TypeError):
        raise argparse.ArgumentTypeError("hours must be an integer from 0 to 168") from None
    if not 0 <= hours <= 168:
        raise argparse.ArgumentTypeError("hours must be an integer from 0 to 168")
    return hours


def due_resources(resources: list[Resource], at: datetime,
                  within: timedelta | None = None) -> list[dict]:
    """IDs and source URLs of records needing a fresh human check.

    A record is due once stale, or when it expires within ``within`` (a
    timedelta) so an operator can re-check before the export gate closes.
    Reports provenance pointers only, matching the audit's disclosure rules.
    """
    at = _aware(at)
    if within is not None and (not isinstance(within, timedelta)
                               or not timedelta(0) <= within <= timedelta(days=7)):
        raise ValueError("due horizon must be a timedelta from zero to seven days")
    # A horizon means elapsed time, not local wall time across DST transitions.
    horizon = at.astimezone(timezone.utc) + (within or timedelta(0))
    checked = _validated(resources)
    due = []
    for item in checked:
        stale = resource_freshness(item, at) is not Freshness.CURRENT
        expiring = within is not None and not stale and (
            resource_freshness(item, horizon) is not Freshness.CURRENT)
        if stale or expiring:
            # reverify refuses sample records, so the queue must say which due
            # records need replacement instead - an operator feeding this list
            # into --checked otherwise hits a refusal the list already implied.
            instant = at.astimezone(timezone.utc)
            verified = item.verified_at.astimezone(timezone.utc)
            future = verified > instant
            reason = "future_dated" if future else "expired" if stale else "expiring"
            action = ("replace" if item.is_sample else
                      "correct_timestamp" if future else "reverify")
            deadline = verified + DEFAULT_MAX_AGE
            due.append({"id": item.id, "source_url": str(item.source_url),
                        "verified_at": item.verified_at.isoformat(),
                        "stale": stale, "sample": item.is_sample,
                        "reason": reason, "action": action,
                        # A future timestamp establishes no usable freshness window.
                        "freshness_deadline": None if future else deadline.isoformat(),
                        "seconds_remaining": None if future else (deadline - instant).total_seconds()})
    return due


def review_queue(resources, at: datetime, within: timedelta | None = None) -> dict:
    """Read-only operator worklist, not verification or publication approval.

    Invalid future dates come first, then the oldest expired records, then
    soonest-expiring records. IDs break ties for repeatable output. Counts
    and source pointers help plan checks without disclosing contact details.
    """
    due = due_resources(resources, at, within)
    priority = {"future_dated": 0, "expired": 1, "expiring": 2}
    due.sort(key=lambda item: (priority[item["reason"]],
                              item["freshness_deadline"] or "", item["id"]))
    return {
        "notice": "Review queue only. Not provider verification, live availability or publication approval.",
        "as_of": at.isoformat(),
        "within_seconds": (within or timedelta(0)).total_seconds(),
        "due_count": len(due),
        "reason_counts": {reason: sum(item["reason"] == reason for item in due)
                          for reason in priority},
        "action_counts": {action: sum(item["action"] == action for item in due)
                          for action in ("replace", "correct_timestamp", "reverify")},
        "records": due,
    }


def reverify(resources: list[Resource], checked_ids: set[str], at: datetime) -> list[Resource]:
    """Return copies with verified_at=at for exactly the re-checked records.

    Every checked id must exist; samples are never re-verifiable (replace them
    with real records instead); the new date must be aware, not in the future
    relative to nothing we can know, and never earlier than the record's
    current verified_at. Untouched records keep their own provenance.
    Naming an ID asserts a check; this function cannot authenticate that assertion.
    """
    at = _aware(at)
    if not checked_ids:
        raise ValueError("name each record that was re-checked; nothing is verified by default")
    checked = _validated(resources)
    known = {item.id for item in checked}
    unknown = checked_ids - known
    if unknown:
        raise ValueError(f"cannot re-check unknown records: {sorted(unknown)}")
    updated = []
    for item in checked:
        if item.id not in checked_ids:
            updated.append(item)
            continue
        if item.is_sample:
            raise ValueError(f"sample record {item.id} is not verifiable; replace it with a real record")
        # A repeated local hour has two instants. Same-zone datetime comparison
        # ignores fold, so use UTC to reject actual backwards moves and permit
        # a later check whose local clock reads earlier after fall-back.
        if at.astimezone(timezone.utc) < item.verified_at.astimezone(timezone.utc):
            raise ValueError(f"re-verification of {item.id} would move verified_at backwards")
        updated.append(item.model_copy(update={"verified_at": at}))
    return updated


def serialize_resources(resources) -> str:
    """Canonical snapshot text for validated resources, bounded like any input."""
    text = json.dumps([json.loads(item.model_dump_json()) for item in resources],
                      ensure_ascii=False, indent=2) + "\n"
    if len(text.encode("utf-8")) > MAX_SNAPSHOT_BYTES:
        raise ValueError("snapshot exceeds byte limit")
    return text


def write_snapshot_atomically(path: Path, text: str) -> None:
    """Replace a snapshot whole-file via a sibling temp, never through a symlink."""
    path = Path(path)
    if path.is_symlink():
        raise ValueError("refusing to rewrite a snapshot through a symlink")
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         delete=False) as file:
            temporary = Path(file.name)
            file.write(text)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def reverify_file(path: Path, checked_ids: set[str], at: datetime) -> int:
    """Rewrite a snapshot in place with re-verified dates; atomic, bounded writes."""
    path = Path(path)
    resources = load_resources(path)
    updated = reverify(resources, checked_ids, at)
    write_snapshot_atomically(path, serialize_resources(updated))
    return len(checked_ids)


def main():
    parser = argparse.ArgumentParser(
        description="Record re-verification only for records checked against their source today")
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("--checked", action="append", default=[], metavar="ID",
                        help="record ID re-checked against its source_url; repeat per record")
    parser.add_argument("--due", action="store_true",
                        help="list records due for re-verification and exit")
    parser.add_argument("--within-hours", type=_horizon_hours, metavar="HOURS",
                        help="with --due, include records expiring within 0 to 168 elapsed hours")
    parser.add_argument("--json", action="store_true",
                        help="with --due, print a prioritized review queue JSON report")
    args = parser.parse_args()
    if args.json and not args.due:
        parser.error("--json requires --due")
    if args.within_hours is not None and not args.due:
        parser.error("--within-hours requires --due")
    if args.due and args.checked:
        parser.error("--due cannot be combined with --checked")
    now = datetime.now(timezone.utc)
    resources = load_resources(args.snapshot)
    if args.due:
        within = timedelta(hours=args.within_hours) if args.within_hours is not None else None
        if args.json:
            print(json.dumps(review_queue(resources, now, within), ensure_ascii=False, indent=2))
            return
        for item in due_resources(resources, now, within):
            # Reason last: action alone cannot tell a record already blocking
            # export (expired) from advance notice (expiring) or a bad date.
            print(f"{item['id']}\t{item['verified_at']}\t{item['source_url']}\t{item['action']}\t{item['reason']}")
        return
    count = reverify_file(args.snapshot, set(args.checked), now)
    print(f"re-verified {count} record(s) at {now.isoformat()}")


if __name__ == "__main__":
    main()
