from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from .. import schemas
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
    return _get_or_create(db)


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
