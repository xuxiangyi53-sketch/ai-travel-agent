"""WSGI entry point for gunicorn (production)."""
from app import app as application
from app import app  # noqa: F401

if __name__ == "__main__":
    import os
    application.run(host="0.0.0.0", port=int(os.getenv("PORT", "8080")))
