from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy import select

from app.importer.excel import WorkbookError
from app.importer.loader import ImportConflict, ImportFailed, run_import
from app.models import AuditLog, Role, User
from app.security import DbSession, require_roles
from app.i18n import t
from app.schemas import as_utc

router = APIRouter(prefix="/import", tags=["Перенос данных"])

MAX_UPLOAD_BYTES = 30 * 1024 * 1024


@router.post("/excel", summary="Загрузить книгу Excel (9 листов)")
async def import_excel(
    db: DbSession,
    file: Annotated[UploadFile, File(description="Файл .xlsx")],
    dry_run: Annotated[bool, Query(description="Только проверить и показать отчёт, ничего не записывать")] = True,
    replace: Annotated[bool, Query(description="Заменить животных и журналы, если база не пустая. При ошибке база остаётся прежней")] = False,
    user: User = Depends(require_roles()),
):
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, t("err.file_too_large", mb=30))
    try:
        report = run_import(db, content, user=user, dry_run=dry_run, replace=replace)
    except ImportFailed as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, {"message": str(exc), "errors": exc.report.errors}
        ) from exc
    except ImportConflict as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except WorkbookError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    return {"dry_run": dry_run, **report.as_dict()}


@router.get("/last", summary="Отчёт о последнем импорте (руководитель, администратор)")
def last_import(db: DbSession, _user: User = Depends(require_roles(Role.manager))):
    entry = db.scalars(
        select(AuditLog).where(AuditLog.entity == "import").order_by(AuditLog.id.desc()).limit(1)
    ).first()
    if entry is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, t("err.no_import_yet"))
    return {"imported_at": as_utc(entry.created_at), "user_name": entry.user_name, **entry.changes}
