"""
Pagination schemas for API responses.

Provides generic pagination metadata and response wrapper classes
that can be used across all paginated API endpoints.
"""

from typing import TypeVar, Generic, List
from pydantic import BaseModel, Field

T = TypeVar("T")


class PaginationMeta(BaseModel):
    """Metadata for paginated responses."""

    page: int = Field(..., ge=1, description="Current page number (1-indexed)")
    page_size: int = Field(..., ge=1, description="Number of items per page")
    total_items: int = Field(..., ge=0, description="Total number of items across all pages")
    total_pages: int = Field(..., ge=0, description="Total number of pages")
    has_next: bool = Field(..., description="Whether there is a next page")
    has_previous: bool = Field(..., description="Whether there is a previous page")


class PaginatedResponse(BaseModel, Generic[T]):
    """
    Generic wrapper for paginated API responses.

    Usage:
        from modules.schemas.pagination import PaginatedResponse, PaginationMeta

        @router.get("/items", response_model=PaginatedResponse[ItemSchema])
        def list_items(page: int = 1, page_size: int = 50):
            items = get_items(page, page_size)
            total = get_total_count()
            return PaginatedResponse(
                items=items,
                meta=PaginationMeta(
                    page=page,
                    page_size=page_size,
                    total_items=total,
                    total_pages=(total + page_size - 1) // page_size,
                    has_next=page * page_size < total,
                    has_previous=page > 1,
                )
            )
    """

    items: List[T] = Field(default_factory=list, description="List of items for the current page")
    meta: PaginationMeta = Field(..., description="Pagination metadata")


def calculate_pagination_meta(
    page: int,
    page_size: int,
    total_items: int
) -> PaginationMeta:
    """
    Helper function to calculate pagination metadata.

    Args:
        page: Current page number (1-indexed)
        page_size: Number of items per page
        total_items: Total number of items

    Returns:
        PaginationMeta with calculated values
    """
    total_pages = (total_items + page_size - 1) // page_size if total_items > 0 else 0

    return PaginationMeta(
        page=page,
        page_size=page_size,
        total_items=total_items,
        total_pages=total_pages,
        has_next=page < total_pages,
        has_previous=page > 1,
    )
