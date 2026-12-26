"""Imports every model module so metadata is complete for migrations."""

from app.modules.audit import models as audit_models  # noqa: F401
from app.modules.cart import models as cart_models  # noqa: F401
from app.modules.catalog import models as catalog_models  # noqa: F401
from app.modules.customers import models as customer_models  # noqa: F401
from app.modules.identity import models as identity_models  # noqa: F401
from app.modules.inventory import models as inventory_models  # noqa: F401
from app.modules.notifications import models as notification_models  # noqa: F401
from app.modules.orders import models as order_models  # noqa: F401
from app.modules.payments import models as payment_models  # noqa: F401
from app.modules.promotions import models as promotion_models  # noqa: F401
from app.modules.refunds import models as refund_models  # noqa: F401
from app.modules.reviews import models as review_models  # noqa: F401
from app.modules.shipping import models as shipping_models  # noqa: F401
