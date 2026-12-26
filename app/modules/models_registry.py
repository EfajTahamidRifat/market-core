"""Imports every model module so metadata is complete for migrations."""

from app.modules.audit import models as audit_models  # noqa: F401
from app.modules.identity import models as identity_models  # noqa: F401
from app.modules.notifications import models as notification_models  # noqa: F401
