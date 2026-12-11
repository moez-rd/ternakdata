-- New activity in the shop, to see what the next ingestion run picks up.
-- Each run: 10 new orders, 20 orders move one status further, one customer moves city.
-- Safe to run again and again. Run from the repo root:
--
--   docker compose exec source-postgres psql -U postgres -d shop -f /examples/changes.sql

BEGIN;

-- 10 new orders, numbered after the last one, with one or two lines each.
INSERT INTO orders
SELECT next.id, 1 + next.id * 7 % 50, 'placed', now(), now()
FROM (SELECT max(id) + g AS id FROM orders, generate_series(1, 10) g GROUP BY g) AS next;

INSERT INTO order_items
SELECT o.id, line.no, p.id, 1 + (o.id + line.no) % 3, p.price, now()
FROM orders o
CROSS JOIN LATERAL generate_series(1, 1 + o.id % 2) AS line(no)
JOIN products p ON p.id = 1 + (o.id * 5 + line.no * 7) % 12
WHERE NOT EXISTS (SELECT FROM order_items i WHERE i.order_id = o.id);

-- The 20 unfinished orders changed longest ago move one status further.
UPDATE orders
SET status = CASE status WHEN 'placed' THEN 'paid' WHEN 'paid' THEN 'shipped' ELSE 'delivered' END,
    updated_at = now()
WHERE id IN (
    SELECT id FROM orders
    WHERE status IN ('placed', 'paid', 'shipped')
    ORDER BY updated_at, id
    LIMIT 20
);

-- The customer changed longest ago moves to the next city.
UPDATE customers
SET city = CASE city
        WHEN 'Jakarta' THEN 'Bandung' WHEN 'Bandung' THEN 'Surabaya'
        WHEN 'Surabaya' THEN 'Medan' WHEN 'Medan' THEN 'Palembang'
        WHEN 'Palembang' THEN 'Makassar' WHEN 'Makassar' THEN 'Yogyakarta'
        WHEN 'Yogyakarta' THEN 'Denpasar' ELSE 'Jakarta'
    END,
    updated_at = now()
WHERE id = (SELECT id FROM customers ORDER BY updated_at, id LIMIT 1);

COMMIT;

SELECT status, count(*) AS orders FROM orders GROUP BY status ORDER BY status;
