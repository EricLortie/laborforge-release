"""
LaborForge Schemas Module

This module provides Pydantic schemas for configuration validation in the MVP implementation.
"""

from .user import UserProfileUpdate, UserProfileResponse
from .pagination import PaginationMeta, PaginatedResponse, calculate_pagination_meta

__version__ = "1.0.0" 