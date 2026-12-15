"""Retailer dashboard API (/api/v1/dashboard). Every route resolves the tenant from the signed-in user's token (dash_ctx).
Split by area; all modules register on the one router defined in _common, in this order (the original route order)."""
from tryon.saas.api.dashboard import (
    analytics,  # noqa: F401
    assets,  # noqa: F401
    integration,  # noqa: F401
    overview,  # noqa: F401 - importing registers the routes
    overlay,  # noqa: F401 - 3.2: image try-on
    products,  # noqa: F401
    store,  # noqa: F401
    widget_settings,  # noqa: F401
    workspace,  # noqa: F401 - 3.1: home, shoppers, team
)
from tryon.saas.api.dashboard._common import router

__all__ = ["router"]
