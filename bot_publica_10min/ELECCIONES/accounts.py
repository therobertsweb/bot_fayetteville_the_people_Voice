"""Private credentials with persistent, non-random editorial desk assignments."""
from dataclasses import dataclass, field
import json
from pathlib import Path

from .common import atomic_write

DESKS = ('noticias', 'oficial', 'boletin')


@dataclass(frozen=True)
class Account:
    email: str
    password: str = field(repr=False)


def read_accounts(path):
    accounts, seen = [], set()
    for number, line in enumerate(Path(path).read_text(encoding='utf-8-sig').splitlines(), 1):
        if not line.strip() or line.lstrip().startswith('#'):
            continue
        email, sep, password = line.strip().partition('|')
        email = email.strip().casefold()
        if not sep or '@' not in email or not password or email in seen:
            raise ValueError(f'Invalid or duplicate account on line {number}')
        seen.add(email)
        accounts.append(Account(email, password))
    if len(accounts) < 3:
        raise ValueError('At least three distinct election accounts are required')
    return accounts


def assignments(accounts, path):
    path = Path(path)
    saved = json.loads(path.read_text()) if path.exists() else {}
    if any(desk not in DESKS for desk in saved.values()):
        raise ValueError('Invalid election account assignment')
    current = {a.email for a in accounts}
    saved = {email: desk for email, desk in saved.items() if email in current}
    for account in accounts:
        if account.email not in saved:
            desk = min(DESKS, key=lambda d: list(saved.values()).count(d))
            saved[account.email] = desk
    if set(saved.values()) != set(DESKS):
        raise ValueError('Each election desk needs an assigned account')
    atomic_write(path, json.dumps(saved, indent=2) + '\n')
    path.chmod(0o600)
    return {desk: sorted((a for a in accounts if saved[a.email] == desk), key=lambda a: a.email)
            for desk in DESKS}
