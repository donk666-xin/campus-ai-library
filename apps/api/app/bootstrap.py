import argparse
import getpass
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import record_audit
from app.db import get_engine
from app.dependencies import security_lock
from app.models import SystemIdentity, User
from app.schemas import RegisterInput
from app.security import hash_password


def create_owner(db: Session, data: RegisterInput) -> User:
    security_lock(db)
    if db.get(SystemIdentity, 1) is not None:
        raise ValueError("OWNER 已初始化，不能创建第二 OWNER 或替换现有 OWNER")
    email = str(data.email).lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise ValueError("OWNER 初始化必须使用未注册邮箱")
    user = User(
        email=email, display_name=data.display_name, password_hash=hash_password(data.password)
    )
    db.add(user)
    db.flush()
    db.add(SystemIdentity(id=1, owner_user_id=user.id))
    record_audit(db, user.id, "owner.bootstrap", str(user.id), str(uuid.uuid4()))
    db.flush()
    return user


def main() -> None:
    parser = argparse.ArgumentParser(description="一次性初始化唯一 OWNER")
    parser.add_argument("--email", required=True)
    parser.add_argument("--name", default="OWNER")
    args = parser.parse_args()
    password = getpass.getpass("OWNER 密码（至少 12 字符）: ")
    confirmation = getpass.getpass("再次输入密码: ")
    if password != confirmation:
        raise SystemExit("两次密码不一致")
    try:
        data = RegisterInput(email=args.email, password=password, display_name=args.name)
    except ValueError:
        raise SystemExit("邮箱、名称或密码格式不正确；密码必须为 12–128 字符") from None
    try:
        with Session(get_engine()) as db, db.begin():
            create_owner(db, data)
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    print("OWNER 初始化成功。请通过网站登录。")


if __name__ == "__main__":
    main()
