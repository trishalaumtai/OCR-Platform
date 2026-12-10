"""Manage platform accounts (there is no public sign-up). Run from backend/:

    .venv/bin/python -m scripts.users create alice           # asks for the password twice
    .venv/bin/python -m scripts.users set-password alice
    .venv/bin/python -m scripts.users disable alice           # also signs alice out everywhere
    .venv/bin/python -m scripts.users enable alice
    .venv/bin/python -m scripts.users list

The database is the one in backend/.env (DATA_DIR / DATABASE_PATH); pass --data-dir to use another.
For scripts and tests, --password-stdin reads the password from standard input instead of asking.
Passwords are hashed with Argon2id and never printed or logged.
"""

from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path

from app.config import Settings
from app.services.identity import USERNAME_PATTERN, hash_password
from app.storage.accounts import AccountStore
from app.storage.documents import DocumentStore

MIN_PASSWORD_LENGTH = 10


def _store(data_dir: str | None) -> AccountStore:
    settings = Settings(data_dir=Path(data_dir)) if data_dir else Settings()
    path = settings.resolved_database_path
    DocumentStore(path, retention_seconds=settings.retention_hours * 3600).prepare()
    store = AccountStore(path)
    store.prepare()
    return store


def _read_password(from_stdin: bool) -> str:
    if from_stdin:
        password = sys.stdin.readline().rstrip("\n")
    else:
        password = getpass.getpass("Password: ")
        if getpass.getpass("Repeat password: ") != password:
            sys.exit("The passwords do not match.")
    if len(password) < MIN_PASSWORD_LENGTH:
        sys.exit(f"Use at least {MIN_PASSWORD_LENGTH} characters.")
    return password


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m scripts.users", description="Manage OCR platform accounts.")
    parser.add_argument("--data-dir", help="use this DATA_DIR instead of the one in backend/.env")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("create", "set-password"):
        command = sub.add_parser(name)
        command.add_argument("username")
        command.add_argument("--password-stdin", action="store_true")
    for name in ("disable", "enable"):
        sub.add_parser(name).add_argument("username")
    sub.add_parser("list")
    args = parser.parse_args(argv)
    store = _store(args.data_dir)

    if args.command == "list":
        for user in store.list_users():
            print(f"{user['username']:30} {'active' if user['active'] else 'DISABLED':9} created {user['created_at']}")
        return
    if not USERNAME_PATTERN.fullmatch(args.username):
        sys.exit("Usernames are 3-64 characters: letters, digits, . _ @ -")
    if args.command == "create":
        if store.find_user(args.username):
            sys.exit(f"{args.username} already exists.")
        store.create_user(args.username, hash_password(_read_password(args.password_stdin)))
        print(f"Created {args.username}.")
    elif args.command == "set-password":
        ok = store.set_password(args.username, hash_password(_read_password(args.password_stdin)))
        print(f"Password changed for {args.username}; their sessions were ended." if ok else "No such user.")
    else:
        ok = store.set_active(args.username, args.command == "enable")
        print(f"{args.username} {args.command}d." if ok else "No such user.")


if __name__ == "__main__":
    main()
