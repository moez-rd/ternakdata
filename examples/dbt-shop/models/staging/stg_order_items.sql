select
    order_id,
    line_no,
    product_id,
    quantity,
    unit_price,
    quantity * unit_price as amount,
    updated_at
from {{ source('shop_raw', 'order_items') }}
