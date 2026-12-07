select
    id as order_id,
    customer_id,
    status,
    ordered_at,
    updated_at
from {{ source('shop_raw', 'orders') }}
