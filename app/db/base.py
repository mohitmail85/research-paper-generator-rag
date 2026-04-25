"""
SQLAlchemy declarative base and metadata.
All models import from here to share the same metadata.
"""
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass
