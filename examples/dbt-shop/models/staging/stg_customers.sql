select
    id as customer_id,
    name,
    email,
    city,
    created_at,
    updated_at
from {{ source('shop_raw', 'customers') }}
