import base64
import hashlib
import hmac
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.entities import UserAccount


def hash_password(password: str) -> str:
    # 当前演示使用 SHA-256；生产环境应替换为 bcrypt/argon2 等带盐哈希。
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def verify_password(password: str, hashed: str) -> bool:
    # compare_digest 避免简单字符串比较可能带来的时序侧信道。
    return hmac.compare_digest(hash_password(password), hashed)


def _decode_basic_token(raw_token: str) -> tuple[str, str]:
    token = (raw_token or "").strip()
    if token.lower().startswith("basic "):
        token = token.split(" ", 1)[1].strip()
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing Basic authorization")
    try:
        decoded = base64.b64decode(token).decode("utf-8")
        username, password = decoded.split(":", 1)
        return username, password
    except Exception as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid Basic authorization") from exc


def _credentials(request: Request) -> tuple[str, str]:
    # 前端使用 Basic Auth，后端在这里解析并统一抛出 401。
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("basic "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing Basic authorization")
    return _decode_basic_token(header)


def authenticate_basic_token(raw_token: str, db: Session) -> UserAccount:
    """供 WebSocket 全双工连接复用的 Basic Token 鉴权（支持 query token 或 Authorization 头）。"""
    username, password = _decode_basic_token(raw_token)
    user = db.query(UserAccount).filter(UserAccount.username == username).first()
    if user is None or not verify_password(password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Bad credentials")
    return user


def current_user(request: Request, db: Annotated[Session, Depends(get_db)]) -> UserAccount:
    # 所有需要登录的接口都依赖 current_user，返回 ORM 用户对象供后续权限判断。
    username, password = _credentials(request)
    user = db.query(UserAccount).filter(UserAccount.username == username).first()
    if user is None or not verify_password(password, user.password_hash):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Bad credentials")
    return user


def require_admin(user: Annotated[UserAccount, Depends(current_user)]) -> UserAccount:
    # 管理后台接口统一走这个依赖，避免每个路由重复写角色判断。
    if "ROLE_ADMIN" not in user.roles:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admin role required")
    return user
