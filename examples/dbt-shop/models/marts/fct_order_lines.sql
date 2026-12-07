{#
  One row per order line, with its order's status. Incremental: each run merges only
  the lines whose line or order changed since the last run, by (order_id, line_no).
#}
{{
    config(
        materialized='incremental',
        incremental_strategy='merge',
        unique_key=['order_id', 'line_no'],
    )
}}

select
    i.order_id,
    i.line_no,
    o.customer_id,
    o.status,
    to_date(o.ordered_at) as order_date,
    i.product_id,
    i.quantity,
    i.amount,
    greatest(i.updated_at, o.updated_at) as updated_at
from {{ ref('stg_order_items') }} as i
join {{ ref('stg_orders') }} as o on o.order_id = i.order_id
{% if is_incremental() %}
where greatest(i.updated_at, o.updated_at) > (select max(updated_at) from {{ this }})
{% endif %}
