import time
from typing import TypedDict
from uuid import uuid4

from app.accounts.security import DUMMY_PASSWORD_HASH, hash_password, new_token, password_matches, token_hash, valid_token
from app.catalog.schema import AccessTier
from app.database import Connection, Database


SESSION_SECONDS = 7 * 24 * 60 * 60
DEMO_SUBSCRIPTION_SECONDS = 30 * 24 * 60 * 60
TIER_RANK: dict[AccessTier, int] = {"free": 0, "basic": 1, "premium": 2}


class Account(TypedDict):
    id: str
    email: str
    tier: AccessTier
    subscription_expires_at: int | None


def permits_playback(account: Account | None, required: AccessTier) -> bool:
    current_tier = account["tier"] if account else "free"
    return TIER_RANK[current_tier] >= TIER_RANK[required]


def save_session(connection: Connection, account_id: str) -> str:
    now = int(time.time())
    token = new_token()
    connection.execute("DELETE FROM account_sessions WHERE expires_at <= $1", (now,))
    connection.execute(
        "INSERT INTO account_sessions (token_hash, account_id, expires_at) VALUES ($1, $2, $3)",
        (token_hash(token), account_id, now + SESSION_SECONDS),
    )
    return token


def register(database: Database, email: str, password: str) -> str | None:
    encoded_password = hash_password(password)
    account_id = uuid4().hex
    with database.session() as connection:
        account = connection.execute(
            """
            INSERT INTO accounts (id, email, password_hash) VALUES ($1, $2, $3)
            ON CONFLICT (email) DO NOTHING RETURNING id
            """,
            (account_id, email, encoded_password),
        ).fetchone()
        if account is None:
            return None
        return save_session(connection, account_id)


def authenticate(database: Database, email: str, password: str) -> str | None:
    with database.session() as connection:
        account = connection.execute(
            "SELECT id, password_hash FROM accounts WHERE email = $1", (email,)
        ).fetchone()
    encoded_password = account["password_hash"] if account else DUMMY_PASSWORD_HASH
    if not password_matches(password, encoded_password) or account is None:
        return None
    with database.session() as connection:
        return save_session(connection, account["id"])


def find_account(database: Database, token: str) -> Account | None:
    if not valid_token(token):
        return None
    with database.session() as connection:
        account = connection.execute(
            """
            SELECT a.id, a.email, COALESCE(s.tier, 'free') AS tier,
                   s.expires_at AS subscription_expires_at
            FROM account_sessions AS sessions
            JOIN accounts AS a ON a.id = sessions.account_id
            LEFT JOIN subscriptions AS s ON s.account_id = a.id AND s.expires_at > $2
            WHERE sessions.token_hash = $1 AND sessions.expires_at > $2
            """,
            (token_hash(token), int(time.time())),
        ).fetchone()
    if account is None:
        return None
    return {
        "id": account["id"],
        "email": account["email"],
        "tier": account["tier"],
        "subscription_expires_at": account["subscription_expires_at"],
    }


def revoke_session(database: Database, token: str) -> None:
    if valid_token(token):
        with database.session() as connection:
            connection.execute("DELETE FROM account_sessions WHERE token_hash = $1", (token_hash(token),))


def set_demo_subscription(database: Database, account_id: str, tier: AccessTier) -> None:
    with database.session() as connection:
        if tier == "free":
            connection.execute("DELETE FROM subscriptions WHERE account_id = $1", (account_id,))
        else:
            now = int(time.time())
            connection.execute(
                """
                INSERT INTO subscriptions (account_id, tier, expires_at) VALUES ($1, $2, $3)
                ON CONFLICT (account_id) DO UPDATE SET tier = excluded.tier, expires_at = excluded.expires_at
                WHERE subscriptions.tier <> excluded.tier OR subscriptions.expires_at <= $4
                """,
                (account_id, tier, now + DEMO_SUBSCRIPTION_SECONDS, now),
            )
