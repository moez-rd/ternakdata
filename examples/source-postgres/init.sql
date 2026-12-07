-- A small shop, as an example source: customers, products, orders and their lines.
-- The data is generated, not random, so every fresh start has exactly the same rows.
-- Runs once, in database "shop", while the server's data is still empty.

CREATE TABLE customers (
    id         int PRIMARY KEY,
    name       text NOT NULL,
    email      text NOT NULL UNIQUE,
    city       text NOT NULL,
    created_at timestamptz NOT NULL,
    updated_at timestamptz NOT NULL
);

CREATE TABLE products (
    id         int PRIMARY KEY,
    name       text NOT NULL,
    category   text NOT NULL,
    price      numeric(12, 2) NOT NULL,
    updated_at timestamptz NOT NULL
);

CREATE TABLE orders (
    id          bigint PRIMARY KEY,
    customer_id int NOT NULL REFERENCES customers,
    status      text NOT NULL
        CHECK (status IN ('placed', 'paid', 'shipped', 'delivered', 'cancelled')),
    ordered_at  timestamptz NOT NULL,
    updated_at  timestamptz NOT NULL
);

-- A two-column primary key, to try merge loads on a compound key.
CREATE TABLE order_items (
    order_id   bigint NOT NULL REFERENCES orders,
    line_no    int NOT NULL,
    product_id int NOT NULL REFERENCES products,
    quantity   int NOT NULL CHECK (quantity > 0),
    unit_price numeric(12, 2) NOT NULL,
    updated_at timestamptz NOT NULL,
    PRIMARY KEY (order_id, line_no)
);

-- 50 customers in 8 cities.
INSERT INTO customers
SELECT g,
       (ARRAY['Ayu', 'Budi', 'Citra', 'Dewi', 'Eko', 'Fajar', 'Gita', 'Hadi', 'Indah', 'Joko'])[1 + g % 10]
           || ' ' || (ARRAY['Santoso', 'Wijaya', 'Lestari', 'Pratama', 'Siregar'])[1 + g / 10 % 5],
       'customer' || g || '@example.com',
       (ARRAY['Jakarta', 'Bandung', 'Surabaya', 'Medan', 'Palembang', 'Makassar', 'Yogyakarta', 'Denpasar'])[1 + g % 8],
       timestamptz '2026-10-01 08:00+07' + g * interval '7 hours',
       timestamptz '2026-10-01 08:00+07' + g * interval '7 hours'
FROM generate_series(1, 50) g;

INSERT INTO products (id, name, category, price, updated_at) VALUES
    (1, 'Arabica coffee 250 g', 'Groceries', 85000, '2026-10-01 08:00+07'),
    (2, 'Robusta coffee 250 g', 'Groceries', 60000, '2026-10-01 08:00+07'),
    (3, 'Palm sugar 500 g', 'Groceries', 32000, '2026-10-01 08:00+07'),
    (4, 'Jasmine tea, 25 bags', 'Groceries', 18000, '2026-10-01 08:00+07'),
    (5, 'Batik shirt', 'Clothing', 275000, '2026-10-01 08:00+07'),
    (6, 'Sarong', 'Clothing', 150000, '2026-10-01 08:00+07'),
    (7, 'Rattan basket', 'Home', 120000, '2026-10-01 08:00+07'),
    (8, 'Teak cutting board', 'Home', 95000, '2026-10-01 08:00+07'),
    (9, 'Clay water jug', 'Home', 70000, '2026-10-01 08:00+07'),
    (10, 'Wireless earbuds', 'Electronics', 450000, '2026-10-01 08:00+07'),
    (11, 'Power bank 10000 mAh', 'Electronics', 225000, '2026-10-01 08:00+07'),
    (12, 'USB-C cable', 'Electronics', 45000, '2026-10-01 08:00+07');

-- 500 orders, one an hour from 1 November. Older orders have moved further along.
INSERT INTO orders
SELECT g,
       1 + g * 7 % 50,
       CASE
           WHEN g % 20 = 0 THEN 'cancelled'
           WHEN g <= 350 THEN 'delivered'
           WHEN g <= 430 THEN 'shipped'
           WHEN g <= 480 THEN 'paid'
           ELSE 'placed'
       END,
       timestamptz '2026-11-01 00:00+07' + g * interval '1 hour',
       timestamptz '2026-11-01 00:00+07' + g * interval '1 hour' + (g % 5) * interval '1 day'
FROM generate_series(1, 500) g;

-- One to three lines an order, at the product's price.
INSERT INTO order_items
SELECT o.id, line.no, p.id, 1 + (o.id + line.no) % 3, p.price, o.ordered_at
FROM orders o
CROSS JOIN LATERAL generate_series(1, 1 + o.id % 3) AS line(no)
JOIN products p ON p.id = 1 + (o.id * 5 + line.no * 7) % 12;

-- The login Ternak Data uses: it can read every table, now and later, and change nothing.
CREATE ROLE shop_reader LOGIN PASSWORD 'shop-reader-example';
GRANT CONNECT ON DATABASE shop TO shop_reader;
GRANT USAGE ON SCHEMA public TO shop_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO shop_reader;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO shop_reader;
