"""Project CRUD service."""
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.models.document import Document
from app.models.project import Project
from app.schemas.project import ProjectCreate, ProjectResponse, ProjectUpdate


async def create_project(db: AsyncSession, data: ProjectCreate) -> Project:
    project = Project(
        name=data.name,
        description=data.description,
        topic=data.topic,
    )
    db.add(project)
    await db.commit()
    await db.refresh(project)
    return project


async def get_project(db: AsyncSession, project_id: str) -> Project:
    result = await db.execute(select(Project).where(Project.id == project_id))
    project = result.scalar_one_or_none()
    if not project:
        raise NotFoundError("Project", project_id)
    return project


async def list_projects(db: AsyncSession, skip: int = 0, limit: int = 50) -> list[Project]:
    result = await db.execute(select(Project).offset(skip).limit(limit))
    return list(result.scalars().all())


async def update_project(db: AsyncSession, project_id: str, data: ProjectUpdate) -> Project:
    project = await get_project(db, project_id)
    if data.name is not None:
        project.name = data.name
    if data.description is not None:
        project.description = data.description
    if data.topic is not None:
        project.topic = data.topic
    await db.commit()
    await db.refresh(project)
    return project


async def delete_project(db: AsyncSession, project_id: str) -> None:
    project = await get_project(db, project_id)
    await db.delete(project)
    await db.commit()


async def get_project_response(db: AsyncSession, project: Project) -> ProjectResponse:
    result = await db.execute(
        select(func.count()).where(Document.project_id == project.id)
    )
    doc_count = result.scalar_one()
    return ProjectResponse(
        id=project.id,
        name=project.name,
        description=project.description,
        topic=project.topic,
        created_at=project.created_at,
        updated_at=project.updated_at,
        document_count=doc_count,
    )
