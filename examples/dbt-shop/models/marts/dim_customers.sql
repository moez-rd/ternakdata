-- Customers with what they have bought so far, cancelled orders left out.
with bought as (
    select
        customer_id,
        count(distinct order_id) as orders,
        sum(amount) as revenue,
        min(order_date) as first_order_date,
        max(order_date) as last_order_date
    from {{ ref('fct_order_lines') }}
    where status <> 'cancelled'
    group by customer_id
)

select
    c.customer_id,
    c.name,
    c.city,
    coalesce(b.orders, 0) as orders,
    coalesce(b.revenue, 0) as revenue,
    b.first_order_date,
    b.last_order_date
from {{ ref('stg_customers') }} as c
left join bought as b on b.customer_id = c.customer_id
