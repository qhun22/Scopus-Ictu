"""Link login accounts to the lecturer profile with the same e-mail (dry run by default).

    python -m scripts.link_accounts_by_email            # only reports what would be linked
    python -m scripts.link_accounts_by_email --apply    # links them and writes an audit event

An account (any role) is linked only when it has no lecturer profile yet and its e-mail matches,
ignoring case, exactly ONE active lecturer profile that no other account is linked to. Anything
ambiguous (two profiles with that e-mail, a profile already linked elsewhere) is reported and
left alone. Roles, passwords and sessions are not changed.
"""

from __future__ import annotations

import argparse
import sys

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.models.governance import AuditEvent, User
from app.models.master_lecturer import Lecturer
from scripts import demo_launcher as dl

AUDIT_ACTION = "USER_LINKED_TO_LECTURER"


def plan_links(db: Session) -> tuple[list[tuple[User, Lecturer]], list[str]]:
    """(account, profile) pairs that can be linked safely, and the reasons others were skipped."""

    links: list[tuple[User, Lecturer]] = []
    skipped: list[str] = []
    unlinked = db.scalars(select(User).where(User.lecturer_id.is_(None))).all()
    for user in unlinked:
        email = (user.email or "").strip().lower()
        if not email:
            continue
        profiles = db.scalars(
            select(Lecturer).where(
                func.lower(Lecturer.email) == email, Lecturer.is_active.is_(True)
            )
        ).all()
        if not profiles:
            continue
        if len(profiles) > 1:
            skipped.append(f"{user.email}: {len(profiles)} ho so cung email, can xu ly tay")
            continue
        lecturer = profiles[0]
        taken = db.scalar(select(User.id).where(User.lecturer_id == lecturer.id))
        if taken is not None:
            skipped.append(f"{user.email}: ho so {lecturer.full_name} da gan tai khoan khac")
            continue
        links.append((user, lecturer))
    return links, skipped


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    values = dl.read_env_file(dl.ENV_FILE)
    problems = dl.validate_config(values)
    if problems:
        print("[LOI] Cau hinh khong hop le: " + "; ".join(problems))
        return 1
    url = (
        f"postgresql+psycopg2://{values['DB_USER']}:{values['DB_PASSWORD']}"
        f"@127.0.0.1:{dl.PG_PORT}/{values['DB_NAME']}"
    )
    with Session(create_engine(url)) as db:
        links, skipped = plan_links(db)
        for reason in skipped:
            print(f"[BO QUA] {reason}")
        for user, lecturer in links:
            tag = "NOI" if args.apply else "SE NOI"
            print(f"[{tag}] {user.email} ({user.role}) -> {lecturer.full_name}")
        if not args.apply:
            print(f"Chay thu: {len(links)} tai khoan se duoc noi. Them --apply de thuc hien.")
            return 0
        for user, lecturer in links:
            user.lecturer_id = lecturer.id
            db.add(
                AuditEvent(
                    entity_type="users",
                    entity_id=user.id,
                    action=AUDIT_ACTION,
                    actor_type="SYSTEM",
                    actor_user_id=None,
                    actor_service="scripts.link_accounts_by_email",
                    before_state={"lecturer_id": None},
                    after_state={"lecturer_id": str(lecturer.id)},
                    event_metadata={"reason": "Email tai khoan trung email ho so giang vien"},
                )
            )
        db.commit()
        print(f"Da noi {len(links)} tai khoan.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
