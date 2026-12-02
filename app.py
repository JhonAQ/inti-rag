"""Vercel entrypoint: re-export the FastAPI app."""

from backend.main import app  # noqa: F401
