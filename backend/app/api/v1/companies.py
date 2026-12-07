"""Company management endpoints."""
from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select, update

from app.core.exceptions import ConflictError, NotFoundError
from app.deps import CurrentUser, DBSession
from app.models.company import Company
from app.models.candidate_pool_member import CandidatePoolMember
from app.models.resume import Resume
from app.models.user import User, UserRole
from app.schemas.companies import (
    CompanyCreateRequest,
    CompanyResponse,
    OutreachSwitchUpdate,
    SeedCandidatesRequest,
    SeedCandidatesResponse,
    SeedCandidateResponse,
)

router = APIRouter()
logger = logging.getLogger("truematch.companies")


async def _create_company_impl(
    payload: CompanyCreateRequest,
    user: CurrentUser,
    db: DBSession,
) -> CompanyResponse:
    """Internal implementation of create_company shared by both / and "" routes."""
    if user.company_id is not None:
        raise ConflictError(
            "User already belongs to a company",
            instance="/api/v1/companies",
        )

    company = Company(
        name=payload.name,
        domain=payload.domain,
        plan=payload.plan,
        governance_config=payload.governance_config,
    )
    db.add(company)
    await db.flush()

    user.company_id = company.id
    await db.commit()

    return CompanyResponse(
        id=company.id,
        name=company.name,
        domain=company.domain,
        plan=company.plan,
        governance_config=company.governance_config,
        outreach_enabled=company.outreach_enabled,
        created_at=company.created_at,
        updated_at=company.updated_at,
    )


@router.post("", response_model=CompanyResponse, status_code=status.HTTP_201_CREATED)
async def create_company_no_slash(
    payload: CompanyCreateRequest,
    user: CurrentUser,
    db: DBSession,
) -> CompanyResponse:
    """Create a new company for the authenticated user (no trailing slash).

    Args:
        payload: Company creation request with name and optional fields
        user: Current authenticated user
        db: Database session

    Returns:
        Created company with id, name, and timestamps

    Raises:
        409 Conflict: If user already has a company_id
    """
    return await _create_company_impl(payload, user, db)


@router.post("/", response_model=CompanyResponse, status_code=status.HTTP_201_CREATED)
async def create_company(
    payload: CompanyCreateRequest,
    user: CurrentUser,
    db: DBSession,
) -> CompanyResponse:
    """Create a new company for the authenticated user (trailing slash).

    Args:
        payload: Company creation request with name and optional fields
        user: Current authenticated user
        db: Database session

    Returns:
        Created company with id, name, and timestamps

    Raises:
        409 Conflict: If user already has a company_id
    """
    return await _create_company_impl(payload, user, db)


@router.get("/me", response_model=CompanyResponse)
async def get_current_company(
    user: CurrentUser,
    db: DBSession,
) -> CompanyResponse:
    """Get the current user's company.

    Args:
        user: Current authenticated user
        db: Database session

    Returns:
        User's company with all fields

    Raises:
        404 Not Found: If user has no company_id
    """
    if user.company_id is None:
        raise NotFoundError(
            "User does not belong to any company",
            instance="/api/v1/companies/me",
        )

    company = await db.get(Company, user.company_id)
    if company is None:
        raise NotFoundError(
            "Company not found",
            instance="/api/v1/companies/me",
        )

    return CompanyResponse(
        id=company.id,
        name=company.name,
        domain=company.domain,
        plan=company.plan,
        governance_config=company.governance_config,
        outreach_enabled=company.outreach_enabled,
        created_at=company.created_at,
        updated_at=company.updated_at,
    )


@router.patch("/me/outreach-switch", response_model=CompanyResponse)
async def set_outreach_switch(
    payload: OutreachSwitchUpdate,
    user: CurrentUser,
    db: DBSession,
) -> CompanyResponse:
    """Engage or release the tenant outreach kill switch.

    When outreach_enabled is false, the outreach action handler blocks
    every send for the caller's company (binding rule #4). Any member of
    the company may flip the switch: stopping outreach is always safe,
    and the change is logged.
    """
    if user.company_id is None:
        raise NotFoundError(
            "User does not belong to any company",
            instance="/api/v1/companies/me/outreach-switch",
        )

    company = await db.get(Company, user.company_id)
    if company is None:
        raise NotFoundError(
            "Company not found",
            instance="/api/v1/companies/me/outreach-switch",
        )

    company.outreach_enabled = payload.outreach_enabled
    await db.commit()
    await db.refresh(company)
    logger.warning(
        "Outreach kill switch %s for company %s by user %s",
        "ENGAGED" if not payload.outreach_enabled else "RELEASED",
        company.id,
        user.id,
    )

    return CompanyResponse(
        id=company.id,
        name=company.name,
        domain=company.domain,
        plan=company.plan,
        governance_config=company.governance_config,
        outreach_enabled=company.outreach_enabled,
        created_at=company.created_at,
        updated_at=company.updated_at,
    )


@router.post("/seed-candidates", response_model=SeedCandidatesResponse, status_code=status.HTTP_201_CREATED)
async def seed_candidates(
    payload: SeedCandidatesRequest,
    user: CurrentUser,
    db: DBSession,
) -> SeedCandidatesResponse:
    """Seed golden panel candidates for recruiter's company (dogfood data).

    Creates candidate users and resumes without sign-in capability. Idempotent:
    skips candidates with existing email addresses.

    Args:
        payload: List of candidates to seed (1-20)
        user: Current authenticated user (must be recruiter)
        db: Database session

    Returns:
        Created and skipped candidate lists

    Raises:
        400 Bad Request: If user has no company_id
        403 Forbidden: If user is not a recruiter
    """
    if user.role != UserRole.recruiter:
        raise HTTPException(
            status_code=403, detail="Only recruiters can seed candidates"
        )

    if user.company_id is None:
        raise HTTPException(
            status_code=400, detail="User does not belong to any company"
        )

    created: list[SeedCandidateResponse] = []
    skipped: list[dict] = []

    for candidate in payload.candidates:
        existing_user = await db.scalar(
            select(User).where(User.email == candidate.email)
        )

        if existing_user is not None:
            # The candidate user already exists (seeded earlier, possibly by
            # another company). Still link them into THIS company's pool -
            # membership is per-company even though users are global.
            existing_member = await db.scalar(
                select(CandidatePoolMember).where(
                    CandidatePoolMember.company_id == user.company_id,
                    CandidatePoolMember.candidate_user_id == existing_user.id,
                )
            )
            if existing_member is None:
                latest_resume_id = await db.scalar(
                    select(Resume.id)
                    .where(Resume.user_id == existing_user.id)
                    .order_by(Resume.created_at.desc())
                    .limit(1)
                )
                db.add(CandidatePoolMember(
                    company_id=user.company_id,
                    candidate_user_id=existing_user.id,
                    resume_id=latest_resume_id,
                    added_by=user.id,
                    source="dogfood_seed",
                ))
                await db.flush()
            skipped.append({
                "email": candidate.email,
                "name": candidate.name,
                "reason": "User with this email already exists",
            })
            continue

        candidate_user = User(
            email=candidate.email,
            role=UserRole.candidate,
            company_id=user.company_id,
            display_name=candidate.name,
            password_hash=None,
        )
        db.add(candidate_user)
        await db.flush()

        supplementary = {
            "extracted_text": candidate.resume_text,
            "source": "dogfood_seed",
        }

        resume = Resume(
            user_id=candidate_user.id,
            parsed_data=candidate.parsed_data,
            supplementary=supplementary,
        )
        db.add(resume)
        await db.flush()

        pool_member = CandidatePoolMember(
            company_id=user.company_id,
            candidate_user_id=candidate_user.id,
            resume_id=resume.id,
            added_by=user.id,
            source="dogfood_seed",
        )
        db.add(pool_member)
        await db.flush()

        created.append(
            SeedCandidateResponse(
                candidate_id=candidate_user.id,
                resume_id=resume.id,
                name=candidate.name,
                email=candidate.email,
            )
        )

    await db.commit()

    return SeedCandidatesResponse(created=created, skipped=skipped)
