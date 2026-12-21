import hashlib
import re
import secrets


TOKEN_FORMAT = re.compile(r"[A-Za-z0-9_-]{43}")
EMAIL_FORMAT = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
DUMMY_PASSWORD_HASH = f"scrypt-v1${'00' * 16}${'00' * 32}"


def valid_email(email: str) -> bool:
    return 3 <= len(email) <= 254 and EMAIL_FORMAT.fullmatch(email) is not None


def new_token() -> str:
    return secrets.token_urlsafe(32)


def valid_token(token: str) -> bool:
    return TOKEN_FORMAT.fullmatch(token) is not None


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def derive_key(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=2**15, r=8, p=3,
        dklen=32, maxmem=64 * 1024 * 1024,
    )


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    return f"scrypt-v1${salt.hex()}${derive_key(password, salt).hex()}"


def password_matches(password: str, stored_hash: str) -> bool:
    version, salt, expected = stored_hash.split("$")
    if version != "scrypt-v1":
        return False
    return secrets.compare_digest(derive_key(password, bytes.fromhex(salt)), bytes.fromhex(expected))
