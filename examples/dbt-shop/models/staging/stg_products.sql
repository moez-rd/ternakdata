select
    id as product_id,
    name,
    category,
    price,
    updated_at
from {{ source('shop_raw', 'products') }}
