"""Company management endpoints."""
from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, status
from sqlalchemy import select, update

from app.core.exceptions import ConflictError, NotFoundError
from app.deps import CurrentUser, DBSession
from app.models.company import Company
from app.models.user import User
from app.schemas.companies import CompanyCreateRequest, CompanyResponse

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
        created_at=company.created_at,
        updated_at=company.updated_at,
    )
