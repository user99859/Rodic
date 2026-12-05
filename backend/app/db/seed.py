"""Idempotent database seed for demo packages and starter users."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.db.models import Package, User
from app.db.session import SessionLocal

SEED_PACKAGES = [
    {"code": "PKG-1", "name": "Package 1 - Highway Stretch A"},
    {"code": "PKG-2", "name": "Package 2 - Highway Stretch B"},
]

SEED_USERS = [
    {
        "email": "admin@demo.test",
        "full_name": "System Administrator",
        "role": "admin",
        "packages": [],
    },
    {
        "email": "eng1@demo.test",
        "full_name": "Engineer PKG-1",
        "role": "engineer",
        "packages": ["PKG-1"],
    },
    {
        "email": "eng2@demo.test",
        "full_name": "Engineer PKG-2",
        "role": "engineer",
        "packages": ["PKG-2"],
    },
    {
        "email": "head@demo.test",
        "full_name": "Head Office Reviewer",
        "role": "head_office",
        "packages": [],
    },
]

DEFAULT_SEED_PASSWORD = "Demo@1234"


def seed_initial_data(db: Session) -> None:
    """Create demo packages and seed accounts if they do not already exist."""
    package_by_code: dict[str, Package] = {}
    for pkg_data in SEED_PACKAGES:
        pkg = db.scalar(select(Package).where(Package.code == pkg_data["code"]))
        if pkg is None:
            pkg = Package(code=pkg_data["code"], name=pkg_data["name"])
            db.add(pkg)
            db.flush()
        package_by_code[pkg.code] = pkg

    for user_data in SEED_USERS:
        user = db.scalar(select(User).where(User.email == user_data["email"]))
        if user is None:
            user = User(
                email=user_data["email"],
                full_name=user_data["full_name"],
                password_hash=hash_password(DEFAULT_SEED_PASSWORD),
                role=user_data["role"],
                status="active",
                must_change_password=False,
                packages=[package_by_code[code] for code in user_data["packages"]],
            )
            db.add(user)
        elif not user.full_name:
            user.full_name = user_data["full_name"]
    db.commit()


def main() -> None:
    """CLI entrypoint called during container startup."""
    with SessionLocal() as db:
        seed_initial_data(db)


if __name__ == "__main__":
    main()
