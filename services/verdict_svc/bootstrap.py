"""Contest bootstrap and organizer creation for ANY database endpoint (local emulator or AWS). Used by scripts/bootstrap_contest.py.
Idempotent: the contest is created only if absent; an existing organizer or account is never overwritten."""
import time

from .auth import check_password, check_username, hash_password
from .contest_config import COLLEGE_CONTEST


def seed_contest(store, *, contest_id: str, bundle: str, name: str = "Verdict demo contest", hours: float = 3.0, now=None,
                 start_in_s: int = 0, config=None) -> bool:
    """-> True if created, False if it already existed. Problem A is the public A+B sample."""
    now = time.time() if now is None else now
    return store.create_contest({"id": contest_id, "name": name, "start": int(now + start_in_s), "end": int(now + start_in_s + hours * 3600),
                                 "problems": [{"label": "A", "problem": "aplusb", "title": "A + B"}], "bundle": bundle,
                                 **{**COLLEGE_CONTEST, **(config or {})}})


def create_organizer(store, contest_id: str, user: str, password: str, now=None) -> str:
    """-> "" on success, else the reason. The password is only ever stored as an argon2id hash."""
    user = user.strip().lower()
    bad = check_username(user) or check_password(password, user)
    if bad:
        return bad
    if store.get_participant(contest_id, user) or store.get_organizer(contest_id, user) or not store.create_account(user, hash_password(password), "organizer", time.time() if now is None else now):
        return f"The username '{user}' is already taken."
    store.add_organizer(contest_id, user, user)
    return ""
