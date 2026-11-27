from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

# argon2-cffi's defaults follow the RFC 9106 low-memory recommendation, a reasonable
# balance between brute-force resistance and login latency on small containers.
_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """Return whether `password` matches. A malformed stored hash counts as a mismatch
    rather than an error, so a corrupted row can't be used to probe the login endpoint."""
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    """True when the hash was made with weaker parameters than the current ones, so the
    login flow can transparently upgrade it."""
    return _hasher.check_needs_rehash(password_hash)
