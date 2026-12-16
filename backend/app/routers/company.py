from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from .. import schemas
from ..config import settings
from ..db import get_db
from ..deps import get_current_user, require_roles
from ..models import CompanyProfile, User, utcnow

router = APIRouter(prefix="/company", tags=["company"])


def _get_or_create(db: Session) -> CompanyProfile:
    profile = db.get(CompanyProfile, 1)
    if profile is None:
        profile = CompanyProfile(id=1)
        db.add(profile)
        db.commit()
        db.refresh(profile)
    return profile


@router.get("", response_model=schemas.CompanyProfileOut)
def get_company(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    profile = _get_or_create(db)
    if user.role != "salesman":
        return profile
    # Salesmen get a print-safe subset: never the company's bank coordinates.
    data = {
        field: ("" if field.startswith("bank_") else getattr(profile, field))
        for field in schemas.CompanyProfileOut.model_fields
    }
    return schemas.CompanyProfileOut(**data)


@router.get("/setup-status")
def setup_status(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    profile = db.get(CompanyProfile, 1)
    required = profile is None or not (profile.name or "").strip()
    return {
        "setup_required": required,
        "tally_enabled": settings.tally_enabled,
        "tally_company": settings.tally_company,
    }


@router.put("", response_model=schemas.CompanyProfileOut)
def update_company(
    body: schemas.CompanyProfileUpdate,
    db: Session = Depends(get_db),
    # Bank details live here — admin only (prevents payment diversion).
    user: User = Depends(require_roles("admin")),
):
    profile = _get_or_create(db)
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(profile, key, value)
    profile.updated_at = utcnow()
    db.commit()
    db.refresh(profile)
    return profile
