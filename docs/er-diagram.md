# Entity relationship diagram

Main tables and relationships. Columns are trimmed to keys and the most important
fields; see the models for everything.

```mermaid
erDiagram
  users ||--o{ access_tokens : has
  users ||--o{ one_time_tokens : has
  users }o--o{ roles : user_roles
  roles }o--o{ permissions : role_permissions
  users ||--o| customer_profiles : has
  users ||--o{ addresses : has
  users ||--o| carts : owns
  carts ||--o{ cart_items : contains
  categories ||--o{ categories : parent_of
  categories ||--o{ products : groups
  products ||--o{ product_variants : has
  products ||--o{ product_images : has
  product_variants ||--|| inventory_items : stock
  product_variants ||--o{ inventory_movements : ledger
  product_variants ||--o{ cart_items : in
  users ||--o{ orders : places
  orders ||--o{ order_items : contains
  orders ||--o{ order_status_changes : history
  orders ||--o{ inventory_reservations : reserves
  orders ||--o{ payments : paid_by
  payments ||--o{ payment_events : events
  orders ||--o{ refunds : refunded_by
  orders ||--o{ shipments : shipped_as
  coupons ||--o{ coupon_redemptions : used_in
  campaigns ||--o{ coupons : groups
  orders ||--o| coupon_redemptions : uses
  products ||--o{ reviews : reviewed
  users ||--o{ reviews : writes
  users ||--o{ wishlist_items : saves
  users ||--o{ notifications : receives
  users ||--o{ audit_logs : acts

  orders {
    bigint id PK
    string number UK
    string status
    bigint subtotal
    bigint discount_total
    bigint shipping_total
    bigint tax_total
    bigint grand_total
    bigint refunded_total
    jsonb shipping_address
  }
  order_items {
    bigint id PK
    bigint order_id FK
    bigint variant_id FK
    string product_name
    string sku
    bigint unit_price
    int quantity
    bigint line_total
  }
  inventory_items {
    bigint variant_id PK
    int on_hand
    int reserved
    int low_stock_threshold
  }
  payments {
    bigint id PK
    bigint order_id FK
    string provider_payment_id UK
    bigint amount
    string status
  }
  payment_events {
    bigint id PK
    string provider_event_id UK
    string event_type
    string outcome
  }
```

Other tables: `shipping_methods`, `tax_rates`, `idempotency_records`.
