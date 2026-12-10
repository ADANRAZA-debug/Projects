"""Authentication utilities and FastAPI router."""
from datetime import datetime, timedelta, timezone
import hmac
from typing import Optional
import jwt
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from passlib.context import CryptContext
from pydantic import BaseModel, EmailStr

from backend.config import settings
from backend.database import db_session
from backend.integrity import receipt_key

router = APIRouter(prefix="/api/auth", tags=["auth"])
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")


class UserRegister(BaseModel):
    username: str
    email: EmailStr
    password: str


class UserOut(BaseModel):
    id: int
    username: str
    email: str
    created_at: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain: str, hashed: str) -> bool:
    return len(plain.encode()) <= 72 and pwd_context.verify(plain, hashed)


def signing_key() -> str | bytes:
    return settings.SECRET_KEY or hmac.digest(receipt_key(), b"SecureDigitalWallet login signing v1", "sha256")


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, signing_key(), algorithm=settings.ALGORITHM)


def get_current_user(token: str = Depends(oauth2_scheme)) -> dict:
    credentials_exc = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, signing_key(), algorithms=[settings.ALGORITHM], options={"require": ["exp", "sub"]})
        user_id: Optional[str] = payload.get("sub")
        if user_id is None:
            raise credentials_exc
    except jwt.PyJWTError:
        raise credentials_exc

    with db_session() as conn:
        row = conn.execute(
            "SELECT id, username, email, created_at FROM users WHERE id = ?",
            (int(user_id),),
        ).fetchone()
    if row is None:
        raise credentials_exc
    return dict(row)


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(user: UserRegister):
    if len(user.password) < 6 or len(user.password.encode()) > 72:
        raise HTTPException(status_code=400, detail="Use at least 6 characters and at most 72 UTF-8 bytes.")
    now = datetime.now(timezone.utc).isoformat()
    pw_hash = hash_password(user.password)
    with db_session() as conn:
        existing = conn.execute(
            "SELECT id FROM users WHERE username = ? OR email = ?",
            (user.username, user.email),
        ).fetchone()
        if existing:
            raise HTTPException(status_code=409, detail="Username or email already exists")
        cur = conn.execute(
            "INSERT INTO users (username, email, password_hash, created_at) VALUES (?, ?, ?, ?)",
            (user.username, user.email, pw_hash, now),
        )
        user_id = cur.lastrowid
    return UserOut(id=user_id, username=user.username, email=user.email, created_at=now)


@router.post("/login", response_model=TokenOut)
def login(form_data: OAuth2PasswordRequestForm = Depends()):
    with db_session() as conn:
        row = conn.execute(
            "SELECT id, username, password_hash FROM users WHERE username = ?",
            (form_data.username,),
        ).fetchone()
    if not row or not verify_password(form_data.password, row["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid username or password")
    token = create_access_token({"sub": str(row["id"]), "username": row["username"]})
    return TokenOut(access_token=token)


@router.post("/logout")
def logout(current_user: dict = Depends(get_current_user)):
    return {"message": "Logged out successfully", "username": current_user["username"]}


@router.get("/me", response_model=UserOut)
def me(current_user: dict = Depends(get_current_user)):
    return UserOut(**current_user)
