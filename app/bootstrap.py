from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import hash_password
from app.models.base import Base
from app.models.entities import AdminUser


def init_database(engine) -> None:
    Base.metadata.create_all(bind=engine)


def ensure_admin_user(db: Session) -> None:
    settings = get_settings()
    user = db.scalar(select(AdminUser).where(AdminUser.username == settings.admin_username))
    if user:
        return
    db.add(
        AdminUser(
            username=settings.admin_username,
            password_hash=hash_password(settings.admin_password),
            is_active=True,
        )
    )
    db.commit()
