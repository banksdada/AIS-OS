#!/usr/bin/env python3
"""Manual property enlist CLI for Property Flip Hub.

    python3 add_property.py --title "..." --address "..." --price 450000

Appends the property to properties.json with the next p<n> id, then writes
content/posts/<id>.json for Instagram, Facebook and TikTok.
"""

from __future__ import annotations

import argparse
import sys

from server import (
    POSTS_DIR,
    PROPERTIES_PATH,
    StoreError,
    ValidationError,
    add_property,
    format_price,
    update_property_status,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Enlist a property and regenerate its Instagram, Facebook and TikTok drafts. "
            "Drafts are text only; nothing is posted."
        ),
        epilog=(
            "Example: python3 add_property.py --title \"2-bed terrace\" "
            "--address \"12 Oak Lane, Leeds\" --area \"North Leeds, LS6\" "
            "--price 450000 --notes \"Needs cosmetic work\""
        ),
    )
    parser.add_argument("--title", help="Property title.")
    parser.add_argument("--address", help="Full address (kept private, never published).")
    parser.add_argument(
        "--area",
        help="Public location label, e.g. 'North Leeds, LS6' (default: derived from address).",
    )
    parser.add_argument("--price", help="Sale price, e.g. 450000 or '450,000'.")
    parser.add_argument(
        "--status",
        choices=("active", "sold"),
        default=None,
        help="Listing status (default: active).",
    )
    parser.add_argument("--notes", help="Internal notes (optional).")
    parser.add_argument(
        "--update-status",
        nargs=2,
        metavar=("ID", "STATUS"),
        help="Change an existing property's status and regenerate its drafts.",
    )
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.update_status:
            extras = [
                name
                for name in ("title", "address", "area", "price", "status", "notes")
                if getattr(args, name) is not None
            ]
            if extras:
                parser.error(
                    "--update-status cannot be combined with: "
                    + ", ".join(f"--{name}" for name in extras)
                )
            property_id, status = args.update_status
            property_record = update_property_status(property_id, status)
            drafts_path = POSTS_DIR / f"{property_record['id']}.json"
            print(
                f"Updated {property_record['id']} to {property_record['status']}: "
                f"{property_record['title']} — {format_price(property_record['price'])}"
            )
            print(f"Drafts regenerated: {drafts_path}")
            return 0

        missing = [name for name in ("title", "address", "price") if getattr(args, name) is None]
        if missing:
            parser.error(
                "the following arguments are required: "
                + ", ".join(f"--{name}" for name in missing)
            )

        payload = {"title": args.title, "address": args.address, "price": args.price}
        if args.area is not None:
            payload["area"] = args.area
        if args.status is not None:
            payload["status"] = args.status
        if args.notes is not None:
            payload["notes"] = args.notes

        property_record = add_property(payload)
    except ValidationError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    except LookupError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except StoreError as exc:
        print(f"Store error: {exc}", file=sys.stderr)
        return 1

    drafts_path = POSTS_DIR / f"{property_record['id']}.json"
    print(
        f"Enlisted {property_record['id']}: {property_record['title']} — "
        f"{format_price(property_record['price'])} ({property_record['status']})"
    )
    print(f"Public area: {property_record['area']}")
    print(f"Property file: {PROPERTIES_PATH}")
    print(f"Drafts written: {drafts_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
