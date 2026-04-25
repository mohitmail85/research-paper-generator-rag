"""Import all models so SQLAlchemy metadata is complete before init_db()."""
from app.models.document import Document  # noqa: F401
from app.models.job import Job  # noqa: F401
from app.models.project import Project  # noqa: F401
from app.models.report import Report  # noqa: F401
