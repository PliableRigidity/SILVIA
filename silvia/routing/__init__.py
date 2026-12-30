"""Task routing — classify and direct requests to the right model."""
from .router import Router, RouteDecision, RouteCategory, get_router
__all__ = ["Router", "RouteDecision", "RouteCategory", "get_router"]
