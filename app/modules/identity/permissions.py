"""Permission names and default roles. Seeded with `flask seed-roles`."""

PERMISSIONS: dict[str, str] = {
    "catalog:write": "Create and edit products, variants, categories and images",
    "inventory:write": "Adjust stock levels",
    "orders:read": "View all orders",
    "orders:write": "Change order status and create shipments",
    "customers:read": "View customer accounts",
    "customers:write": "Disable or enable customer accounts",
    "promotions:write": "Manage coupons and campaigns",
    "payments:read": "View payments and payment events",
    "refunds:write": "Approve, reject and issue refunds",
    "shipping:write": "Manage shipping methods and tax rates",
    "reviews:moderate": "Approve or reject product reviews",
    "analytics:read": "View sales analytics and reports",
    "audit:read": "View the audit log",
    "users:manage": "Assign staff roles",
}

DEFAULT_ROLES: dict[str, list[str]] = {
    "admin": list(PERMISSIONS),
    "manager": [p for p in PERMISSIONS if p != "users:manage"],
    "catalog_manager": ["catalog:write", "inventory:write", "promotions:write"],
    "support": ["orders:read", "customers:read", "payments:read", "reviews:moderate"],
}
