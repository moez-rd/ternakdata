-- Orders and revenue per day, without cancelled orders.
select
    order_date,
    count(distinct order_id) as orders,
    sum(quantity) as items,
    sum(amount) as revenue
from {{ ref('fct_order_lines') }}
where status <> 'cancelled'
group by order_date
