"""Declarative base shared by models and migrations.

Kept free of engine and settings construction so Alembic can import the
metadata with only a migration database URL configured.
"""

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass
