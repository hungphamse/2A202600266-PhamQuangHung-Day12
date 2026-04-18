"""
Production AI Agent — Kết hợp tất cả Day 12 concepts

Checklist:
  ✅ Config từ environment (12-factor)
  ✅ Structured JSON logging
    ✅ Username/password authentication with JWT
  ✅ Rate limiting
  ✅ Cost guard
  ✅ Input validation (Pydantic)
  ✅ Health check + Readiness probe
  ✅ Graceful shutdown
  ✅ Security headers
  ✅ CORS
  ✅ Error handling
"""
import time
import signal
import logging
import json
import re
import sqlite3
import hashlib
import hmac
import secrets
from typing import Any
from datetime import datetime, timezone, timedelta
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Security, Depends, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import redis
import uvicorn
import jwt

try:
    from openai import AsyncOpenAI
    from openai import OpenAIError as OpenAIClientError
except ModuleNotFoundError:
    AsyncOpenAI = None
    OpenAIClientError = Exception

try:
    from app.config import settings
except ModuleNotFoundError:
    from src.app.config import settings

# Mock LLM (thay bằng OpenAI/Anthropic khi có API key)
try:
    from utils.mock_llm import ask as llm_ask
except ModuleNotFoundError:
    from src.utils.mock_llm import ask as llm_ask

# ─────────────────────────────────────────────────────────
# Logging — JSON structured
# ─────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.DEBUG if settings.debug else logging.INFO,
    format='{"ts":"%(asctime)s","lvl":"%(levelname)s","msg":"%(message)s"}',
)
logger = logging.getLogger(__name__)

START_TIME = time.time()
_is_ready = False
_request_count = 0
_error_count = 0
STATIC_DIR = Path(__file__).resolve().parent / "static"
AUTH_DB_PATH = Path(__file__).resolve().parent / "auth.db"
JWT_ALGORITHM = "HS256"
JWT_EXPIRE_HOURS = 24
USER_DAILY_TOKEN_LIMIT = 50_000
USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,32}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
bearer_scheme = HTTPBearer(auto_error=False)
_redis_client: redis.Redis | None = None
_openai_client: Any = None
_fallback_quota_by_user: dict[str, tuple[str, int]] = {}

# ─────────────────────────────────────────────────────────
# Simple In-memory Rate Limiter
# ─────────────────────────────────────────────────────────
_rate_windows: dict[str, deque] = defaultdict(deque)

def check_rate_limit(key: str):
    now = time.time()
    window = _rate_windows[key]
    while window and window[0] < now - 60:
        window.popleft()
    if len(window) >= settings.rate_limit_per_minute:
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit exceeded: {settings.rate_limit_per_minute} req/min",
            headers={"Retry-After": "60"},
        )
    window.append(now)

# ─────────────────────────────────────────────────────────
# Simple Cost Guard
# ─────────────────────────────────────────────────────────
_daily_cost = 0.0
_cost_reset_day = time.strftime("%Y-%m-%d")

def check_and_record_cost(input_tokens: int, output_tokens: int):
    global _daily_cost, _cost_reset_day
    today = time.strftime("%Y-%m-%d")
    if today != _cost_reset_day:
        _daily_cost = 0.0
        _cost_reset_day = today
    if _daily_cost >= settings.daily_budget_usd:
        raise HTTPException(503, "Daily budget exhausted. Try tomorrow.")
    cost = (input_tokens / 1000) * 0.00015 + (output_tokens / 1000) * 0.0006
    _daily_cost += cost

# ─────────────────────────────────────────────────────────
# Auth
# ─────────────────────────────────────────────────────────
def _db_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(AUTH_DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_auth_db() -> None:
    with _db_connection() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.commit()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 100_000)
    return f"{salt.hex()}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt_hex, digest_hex = stored_hash.split("$", 1)
        salt = bytes.fromhex(salt_hex)
    except ValueError:
        return False

    candidate = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 100_000)
    return hmac.compare_digest(candidate.hex(), digest_hex)


def create_access_token(username: str, email: str) -> tuple[str, datetime]:
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(hours=JWT_EXPIRE_HOURS)
    payload = {
        "sub": username,
        "email": email,
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    token = jwt.encode(payload, settings.jwt_secret, algorithm=JWT_ALGORITHM)
    return token, expires_at


def verify_jwt_token(
    credentials: HTTPAuthorizationCredentials | None = Security(bearer_scheme),
) -> dict:
    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=401,
            detail="Authentication required. Use: Authorization: Bearer <token>",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        payload = jwt.decode(
            credentials.credentials,
            settings.jwt_secret,
            algorithms=[JWT_ALGORITHM],
        )
        username = payload.get("sub")
        email = payload.get("email")
        if not username or not email:
            raise HTTPException(status_code=401, detail="Invalid token payload")
        return {"username": username, "email": email}
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(status_code=401, detail="Token expired") from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(status_code=401, detail="Invalid token") from exc


def validate_registration_fields(username: str, email: str, password: str) -> None:
    if not USERNAME_RE.fullmatch(username):
        raise HTTPException(
            status_code=422,
            detail="Username must be 3-32 chars: letters, numbers, underscore",
        )
    if not EMAIL_RE.fullmatch(email):
        raise HTTPException(status_code=422, detail="Invalid email format")
    if len(password) < 6:
        raise HTTPException(status_code=422, detail="Password must be at least 6 characters")


def init_redis_client() -> None:
    global _redis_client
    if not settings.redis_url:
        _redis_client = None
        return

    try:
        client = redis.from_url(settings.redis_url, decode_responses=True)
        client.ping()
        _redis_client = client
    except Exception as exc:
        logger.warning(json.dumps({"event": "redis_unavailable", "error": str(exc)}))
        _redis_client = None


def _seconds_until_next_utc_day() -> int:
    now = datetime.now(timezone.utc)
    next_day = datetime(
        year=now.year,
        month=now.month,
        day=now.day,
        tzinfo=timezone.utc,
    ) + timedelta(days=1)
    return max(1, int((next_day - now).total_seconds()))


def _quota_key(username: str) -> str:
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return f"quota:tokens:{username}:{day}"


def _quota_error() -> HTTPException:
    return HTTPException(
        status_code=429,
        detail=f"Daily token quota exceeded ({USER_DAILY_TOKEN_LIMIT} tokens/day). Reset at 00:00 UTC.",
        headers={"Retry-After": str(_seconds_until_next_utc_day())},
    )


def estimate_input_tokens(text: str) -> int:
    # Conservative approximation used for pre-checking quota before model call.
    return max(1, len(text) // 3 + 8)


def estimate_output_tokens(text: str) -> int:
    return max(1, len(text) // 3)


def _get_fallback_tokens(username: str) -> int:
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    day_and_total = _fallback_quota_by_user.get(username)
    if not day_and_total or day_and_total[0] != today:
        _fallback_quota_by_user[username] = (today, 0)
        return 0
    return day_and_total[1]


def get_daily_user_tokens(username: str) -> int:
    if _redis_client:
        raw = _redis_client.get(_quota_key(username))
        if raw is None:
            return 0
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        return int(str(raw))

    if settings.environment == "production":
        raise HTTPException(status_code=503, detail="Redis unavailable for daily token quota enforcement")
    return _get_fallback_tokens(username)


def add_daily_user_tokens(username: str, tokens: int) -> int:
    ttl = _seconds_until_next_utc_day()

    if _redis_client:
        with _redis_client.pipeline() as pipe:
            pipe.incrby(_quota_key(username), tokens)
            pipe.expire(_quota_key(username), ttl)
            result = pipe.execute()
        return int(str(result[0]))

    if settings.environment == "production":
        raise HTTPException(status_code=503, detail="Redis unavailable for daily token quota enforcement")

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    current = _get_fallback_tokens(username)
    new_total = current + tokens
    _fallback_quota_by_user[username] = (today, new_total)
    return new_total


def ensure_quota_before_call(username: str, estimated_input_tokens: int) -> int:
    current = get_daily_user_tokens(username)
    if current >= USER_DAILY_TOKEN_LIMIT:
        raise _quota_error()

    remaining = USER_DAILY_TOKEN_LIMIT - current
    if estimated_input_tokens >= remaining:
        raise _quota_error()

    return remaining


async def ask_openai_model(question: str, max_output_tokens: int) -> tuple[str, int, int]:
    global _openai_client

    if AsyncOpenAI is None:
        raise HTTPException(status_code=500, detail="openai package is not installed")
    if not settings.openai_api_key:
        raise HTTPException(status_code=503, detail="OPENAI_API_KEY is required in production mode")

    if _openai_client is None:
        _openai_client = AsyncOpenAI(api_key=settings.openai_api_key)

    try:
        response = await _openai_client.chat.completions.create(
            model=settings.llm_model,
            messages=[{"role": "user", "content": question}],
            max_tokens=max_output_tokens,
        )
    except OpenAIClientError as exc:
        logger.error(json.dumps({"event": "openai_error", "error": str(exc)}))
        raise HTTPException(status_code=502, detail="Failed to get response from OpenAI") from exc

    answer = ""
    if response.choices:
        answer = (response.choices[0].message.content or "").strip()
    if not answer:
        answer = "No response from model."

    usage = response.usage
    input_tokens = int(getattr(usage, "prompt_tokens", 0) or estimate_input_tokens(question))
    output_tokens = int(getattr(usage, "completion_tokens", 0) or estimate_output_tokens(answer))
    return answer, input_tokens, output_tokens

# ─────────────────────────────────────────────────────────
# Lifespan
# ─────────────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    global _is_ready
    init_auth_db()
    init_redis_client()

    if settings.environment == "production" and _redis_client is None:
        raise RuntimeError("REDIS_URL is required and must be reachable in production mode")

    logger.info(json.dumps({
        "event": "startup",
        "app": settings.app_name,
        "version": settings.app_version,
        "environment": settings.environment,
    }))
    time.sleep(0.1)  # simulate init
    _is_ready = True
    logger.info(json.dumps({"event": "ready"}))

    yield

    _is_ready = False
    logger.info(json.dumps({"event": "shutdown"}))

# ─────────────────────────────────────────────────────────
# App
# ─────────────────────────────────────────────────────────
app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    lifespan=lifespan,
    docs_url="/docs" if settings.environment != "production" else None,
    redoc_url=None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_methods=["GET", "POST"],
    allow_headers=["Authorization", "Content-Type", "X-API-Key"],
)

app.mount("/assets", StaticFiles(directory=STATIC_DIR), name="assets")

@app.middleware("http")
async def request_middleware(request: Request, call_next):
    global _request_count, _error_count
    start = time.time()
    _request_count += 1
    try:
        response: Response = await call_next(request)
        # Security headers
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        if "server" in response.headers:
            del response.headers["server"]
        duration = round((time.time() - start) * 1000, 1)
        logger.info(json.dumps({
            "event": "request",
            "method": request.method,
            "path": request.url.path,
            "status": response.status_code,
            "ms": duration,
        }))
        return response
    except Exception as e:
        _error_count += 1
        raise

# ─────────────────────────────────────────────────────────
# Models
# ─────────────────────────────────────────────────────────
class AskRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000,
                          description="Your question for the agent")

class AskResponse(BaseModel):
    question: str
    answer: str
    model: str
    timestamp: str


class RegisterRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=32)
    email: str = Field(..., min_length=5, max_length=254)
    password: str = Field(..., min_length=6, max_length=128)


class AuthRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=254)
    password: str = Field(..., min_length=1, max_length=128)


class AuthResponse(BaseModel):
    access_token: str
    token_type: str
    username: str
    email: str
    expires_at: str


class AuthUser(BaseModel):
    username: str
    email: str

# ─────────────────────────────────────────────────────────
# Endpoints
# ─────────────────────────────────────────────────────────

@app.get("/", tags=["Info"])
def root():
    return {
        "app": settings.app_name,
        "version": settings.app_version,
        "environment": settings.environment,
        "endpoints": {
            "auth": "POST /auth (username/email + password)",
            "register": "POST /auth/register (username + email + password)",
            "me": "GET /auth/me (requires Bearer token)",
            "ask": "POST /api/ask (requires Bearer token)",
            "chat_ui": "GET /chat",
            "health": "GET /api/health",
            "ready": "GET /api/ready",
        },
    }


@app.get("/chat", tags=["Frontend"])
def chat_ui():
    """Serve the simple frontend login + chat UI."""
    return FileResponse(STATIC_DIR / "index.html")


@app.post("/auth/register", response_model=AuthResponse, tags=["Auth"])
def register(body: RegisterRequest):
    """Create a new user account and return a JWT token."""
    username = body.username.strip()
    email = body.email.strip().lower()
    password = body.password

    validate_registration_fields(username, email, password)

    with _db_connection() as conn:
        existing = conn.execute(
            "SELECT id FROM users WHERE lower(username)=lower(?) OR lower(email)=lower(?)",
            (username, email),
        ).fetchone()
        if existing:
            raise HTTPException(status_code=409, detail="Username or email already exists")

        conn.execute(
            "INSERT INTO users (username, email, password_hash, created_at) VALUES (?, ?, ?, ?)",
            (
                username,
                email,
                hash_password(password),
                datetime.now(timezone.utc).isoformat(),
            ),
        )
        conn.commit()

    access_token, expires_at = create_access_token(username, email)
    return AuthResponse(
        access_token=access_token,
        token_type="bearer",
        username=username,
        email=email,
        expires_at=expires_at.isoformat(),
    )


@app.post("/auth", response_model=AuthResponse, tags=["Auth"])
def auth(body: AuthRequest):
    """Authenticate with username/email + password and return JWT."""
    identifier = body.username.strip()

    with _db_connection() as conn:
        user = conn.execute(
            "SELECT username, email, password_hash FROM users WHERE lower(username)=lower(?) OR lower(email)=lower(?)",
            (identifier, identifier),
        ).fetchone()

    if not user or not verify_password(body.password, user["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid username/email or password")

    access_token, expires_at = create_access_token(user["username"], user["email"])
    return AuthResponse(
        access_token=access_token,
        token_type="bearer",
        username=user["username"],
        email=user["email"],
        expires_at=expires_at.isoformat(),
    )


@app.get("/auth/me", response_model=AuthUser, tags=["Auth"])
def auth_me(user: dict = Depends(verify_jwt_token)):
    """Return the current authenticated user from JWT."""
    return AuthUser(username=user["username"], email=user["email"])


@app.post("/api/ask", response_model=AskResponse, tags=["Agent"])
async def ask_agent(
    body: AskRequest,
    request: Request,
    user: dict = Depends(verify_jwt_token),
):
    """
    Send a question to the AI agent.

    **Authentication:** Include header `Authorization: Bearer <token>`
    """
    username = user["username"]

    # Rate limit per authenticated user
    check_rate_limit(username)

    estimated_input = estimate_input_tokens(body.question)
    remaining_tokens = ensure_quota_before_call(username, estimated_input)

    logger.info(json.dumps({
        "event": "agent_call",
        "q_len": len(body.question),
        "client": str(request.client.host) if request.client else "unknown",
    }))

    if settings.environment == "production":
        max_output_tokens = max(16, min(1024, remaining_tokens - estimated_input))
        answer, input_tokens, output_tokens = await ask_openai_model(body.question, max_output_tokens)
    else:
        answer = llm_ask(body.question)
        input_tokens = estimated_input
        output_tokens = estimate_output_tokens(answer)

    new_quota_total = add_daily_user_tokens(username, input_tokens + output_tokens)
    if new_quota_total > USER_DAILY_TOKEN_LIMIT:
        raise _quota_error()

    check_and_record_cost(input_tokens, output_tokens)

    return AskResponse(
        question=body.question,
        answer=answer,
        model=settings.llm_model,
        timestamp=datetime.now(timezone.utc).isoformat(),
    )


@app.get("/api/health", tags=["Operations"])
def health():
    """Liveness probe. Platform restarts container if this fails."""
    redis_status = "ok"
    if _redis_client:
        try:
            _redis_client.ping()
        except Exception:
            redis_status = "error"
    elif settings.environment == "production":
        redis_status = "missing"
    else:
        redis_status = "fallback"

    status = "degraded" if settings.environment == "production" and redis_status != "ok" else "ok"
    checks = {
        "llm": "openai" if settings.environment == "production" else "mock",
        "redis": redis_status,
    }
    return {
        "status": status,
        "version": settings.app_version,
        "environment": settings.environment,
        "uptime_seconds": round(time.time() - START_TIME, 1),
        "total_requests": _request_count,
        "checks": checks,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@app.get("/api/ready", tags=["Operations"])
def ready():
    """Readiness probe. Load balancer stops routing here if not ready."""
    if not _is_ready:
        raise HTTPException(503, "Not ready")

    if settings.environment == "production":
        if _redis_client is None:
            raise HTTPException(503, "Redis not ready")
        try:
            _redis_client.ping()
        except Exception as exc:
            raise HTTPException(503, "Redis not ready") from exc

    return {"ready": True}


@app.get("/metrics", tags=["Operations"])
def metrics(_user: dict = Depends(verify_jwt_token)):
    """Basic metrics (protected)."""
    user_tokens_today = get_daily_user_tokens(_user["username"])
    return {
        "uptime_seconds": round(time.time() - START_TIME, 1),
        "total_requests": _request_count,
        "error_count": _error_count,
        "daily_cost_usd": round(_daily_cost, 4),
        "daily_budget_usd": settings.daily_budget_usd,
        "budget_used_pct": round(_daily_cost / settings.daily_budget_usd * 100, 1),
        "user_daily_tokens_used": user_tokens_today,
        "user_daily_tokens_limit": USER_DAILY_TOKEN_LIMIT,
    }


# ─────────────────────────────────────────────────────────
# Graceful Shutdown
# ─────────────────────────────────────────────────────────
def _handle_signal(signum, _frame):
    logger.info(json.dumps({"event": "signal", "signum": signum}))

signal.signal(signal.SIGTERM, _handle_signal)


if __name__ == "__main__":
    logger.info(f"Starting {settings.app_name} on {settings.host}:{settings.port}")
    logger.info("Auth mode: JWT (username/password)")
    uvicorn.run(
        "src.app.main:app",
        host=settings.host,
        port=settings.port,
        reload=settings.debug,
        timeout_graceful_shutdown=30,
    )
