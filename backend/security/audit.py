from backend.models.database import AuditLog, SessionLocal


def audit(action: str, project_id: str | None = None, **detail) -> None:
    with SessionLocal() as db:
        db.add(AuditLog(action=action, project_id=project_id, detail=detail))
        db.commit()
