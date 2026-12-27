"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from typing import Any


def _bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    return int(raw) if raw else default


class ConfigError(RuntimeError):
    """Raised when required configuration is missing or unsafe."""


@dataclass
class Settings:
    """Settings object. Values come from the environment so no secret lives in code."""

    APP_ENV: str
    SECRET_KEY: str
    SQLALCHEMY_DATABASE_URI: str
    REDIS_URL: str
    RATELIMIT_STORAGE_URI: str
    CELERY_BROKER_URL: str
    STORE_CURRENCY: str
    STORE_NAME: str
    PUBLIC_BASE_URL: str
    PAYMENT_PROVIDER: str
    STRIPE_SECRET_KEY: str
    STRIPE_WEBHOOK_SECRET: str
    STRIPE_PUBLISHABLE_KEY: str
    MAIL_BACKEND: str
    MAIL_FROM: str
    SMTP_HOST: str
    SMTP_PORT: int
    SMTP_USERNAME: str
    SMTP_PASSWORD: str
    SMTP_USE_TLS: bool
    UPLOAD_DIR: str
    SENTRY_DSN: str
    TESTING: bool = False
    ACCESS_TOKEN_TTL_MINUTES: int = 720
    EMAIL_TOKEN_TTL_MINUTES: int = 60 * 24
    RESET_TOKEN_TTL_MINUTES: int = 30
    RESERVATION_TTL_MINUTES: int = 30
    MAX_FAILED_LOGINS: int = 5
    LOCKOUT_MINUTES: int = 15
    MAX_UPLOAD_BYTES: int = 5 * 1024 * 1024
    MAX_CONTENT_LENGTH: int = 6 * 1024 * 1024
    PAGE_CACHE_SECONDS: int = 30
    CATALOG_CACHE_SECONDS: int = 60
    RATELIMIT_ENABLED: bool = True
    RATELIMIT_DEFAULT: str = "300 per minute"
    TRUST_PROXY_HOPS: int = 0
    SQLALCHEMY_TRACK_MODIFICATIONS: bool = False
    SESSION_COOKIE_NAME: str = "mc_session"
    SESSION_COOKIE_HTTPONLY: bool = True
    SESSION_COOKIE_SAMESITE: str = "Lax"
    SESSION_COOKIE_SECURE: bool = False
    PERMANENT_SESSION_LIFETIME: int = 12 * 3600

    @classmethod
    def from_env(cls, overrides: dict | None = None) -> Settings:
        env = os.environ
        values: dict[str, Any] = dict(
            APP_ENV=env.get("APP_ENV", "development"),
            SECRET_KEY=env.get("SECRET_KEY", ""),
            SQLALCHEMY_DATABASE_URI=env.get(
                "DATABASE_URL", "postgresql+psycopg://market:market@localhost:5432/market"
            ),
            REDIS_URL=env.get("REDIS_URL", "redis://localhost:6379/0"),
            RATELIMIT_STORAGE_URI=env.get("RATELIMIT_STORAGE_URI", "memory://"),
            CELERY_BROKER_URL=env.get("CELERY_BROKER_URL", "redis://localhost:6379/2"),
            STORE_CURRENCY=env.get("STORE_CURRENCY", "usd").lower(),
            STORE_NAME=env.get("STORE_NAME", "Market Core"),
            PUBLIC_BASE_URL=env.get("PUBLIC_BASE_URL", "http://localhost:8000").rstrip("/"),
            PAYMENT_PROVIDER=env.get("PAYMENT_PROVIDER", "fake"),
            STRIPE_SECRET_KEY=env.get("STRIPE_SECRET_KEY", ""),
            STRIPE_WEBHOOK_SECRET=env.get("STRIPE_WEBHOOK_SECRET", ""),
            STRIPE_PUBLISHABLE_KEY=env.get("STRIPE_PUBLISHABLE_KEY", ""),
            MAIL_BACKEND=env.get("MAIL_BACKEND", "console"),
            MAIL_FROM=env.get("MAIL_FROM", "no-reply@example.com"),
            SMTP_HOST=env.get("SMTP_HOST", ""),
            SMTP_PORT=_int("SMTP_PORT", 587),
            SMTP_USERNAME=env.get("SMTP_USERNAME", ""),
            SMTP_PASSWORD=env.get("SMTP_PASSWORD", ""),
            SMTP_USE_TLS=_bool(env.get("SMTP_USE_TLS"), True),
            UPLOAD_DIR=env.get("UPLOAD_DIR", "./uploads"),
            SENTRY_DSN=env.get("SENTRY_DSN", ""),
            RESERVATION_TTL_MINUTES=_int("RESERVATION_TTL_MINUTES", 30),
            PAGE_CACHE_SECONDS=_int("PAGE_CACHE_SECONDS", 30),
            CATALOG_CACHE_SECONDS=_int("CATALOG_CACHE_SECONDS", 60),
            TRUST_PROXY_HOPS=_int("TRUST_PROXY_HOPS", 0),
            RATELIMIT_ENABLED=_bool(env.get("RATELIMIT_ENABLED"), True),
        )
        if overrides:
            values.update(overrides)
        settings = cls(**values)
        settings.validate()
        return settings

    @property
    def is_production(self) -> bool:
        return self.APP_ENV in {"production", "staging"}

    def validate(self) -> None:
        if self.is_production:
            if len(self.SECRET_KEY) < 32:
                raise ConfigError("SECRET_KEY must be at least 32 characters in production")
            if self.PAYMENT_PROVIDER != "stripe":
                raise ConfigError("PAYMENT_PROVIDER must be 'stripe' in production")
            if not (
                self.STRIPE_SECRET_KEY
                and self.STRIPE_WEBHOOK_SECRET
                and self.STRIPE_PUBLISHABLE_KEY
            ):
                raise ConfigError("Stripe keys are required in production")
            if not self.PUBLIC_BASE_URL.startswith("https://"):
                raise ConfigError("PUBLIC_BASE_URL must use https in production")
            if not self.RATELIMIT_ENABLED:
                raise ConfigError("Rate limiting cannot be disabled in production")
            if self.RATELIMIT_STORAGE_URI.startswith("memory://"):
                raise ConfigError("Use Redis for rate limit storage in production")
            self.SESSION_COOKIE_SECURE = True
        elif not self.SECRET_KEY:
            # Random per process: sessions do not survive restarts, which is fine for dev.
            self.SECRET_KEY = secrets.token_urlsafe(32)
        if self.PAYMENT_PROVIDER not in {"fake", "stripe"}:
            raise ConfigError("PAYMENT_PROVIDER must be 'fake' or 'stripe'")

    def as_flask_config(self) -> dict:
        return {k: getattr(self, k) for k in self.__dataclass_fields__}
