-- A small shop, as an example source: customers, products, orders and their lines.
-- The data is generated, not random, so every fresh start has exactly the same rows.
-- Runs once, in database "shop", while the server's data is still empty. Times are UTC.

SET SESSION cte_max_recursion_depth = 1000;

CREATE TABLE customers (
    id         int PRIMARY KEY,
    name       varchar(100) NOT NULL,
    email      varchar(100) NOT NULL UNIQUE,
    city       varchar(50) NOT NULL,
    created_at datetime NOT NULL,
    updated_at datetime NOT NULL
);

CREATE TABLE products (
    id         int PRIMARY KEY,
    name       varchar(100) NOT NULL,
    category   varchar(50) NOT NULL,
    price      decimal(12, 2) NOT NULL,
    updated_at datetime NOT NULL
);

CREATE TABLE orders (
    id          bigint PRIMARY KEY,
    customer_id int NOT NULL,
    status      varchar(20) NOT NULL
        CHECK (status IN ('placed', 'paid', 'shipped', 'delivered', 'cancelled')),
    ordered_at  datetime NOT NULL,
    updated_at  datetime NOT NULL,
    FOREIGN KEY (customer_id) REFERENCES customers (id)
);

-- A two-column primary key, to try merge loads on a compound key.
CREATE TABLE order_items (
    order_id   bigint NOT NULL,
    line_no    int NOT NULL,
    product_id int NOT NULL,
    quantity   int NOT NULL CHECK (quantity > 0),
    unit_price decimal(12, 2) NOT NULL,
    updated_at datetime NOT NULL,
    PRIMARY KEY (order_id, line_no),
    FOREIGN KEY (order_id) REFERENCES orders (id),
    FOREIGN KEY (product_id) REFERENCES products (id)
);

-- 50 customers in 8 cities.
INSERT INTO customers
WITH RECURSIVE n (g) AS (SELECT 1 UNION ALL SELECT g + 1 FROM n WHERE g < 50)
SELECT g,
       CONCAT(
           ELT(1 + g % 10, 'Ayu', 'Budi', 'Citra', 'Dewi', 'Eko', 'Fajar', 'Gita', 'Hadi', 'Indah', 'Joko'),
           ' ',
           ELT(1 + g DIV 10 % 5, 'Santoso', 'Wijaya', 'Lestari', 'Pratama', 'Siregar')
       ),
       CONCAT('customer', g, '@example.com'),
       ELT(1 + g % 8, 'Jakarta', 'Bandung', 'Surabaya', 'Medan', 'Palembang', 'Makassar', 'Yogyakarta', 'Denpasar'),
       TIMESTAMP('2026-10-01 01:00:00') + INTERVAL g * 7 HOUR,
       TIMESTAMP('2026-10-01 01:00:00') + INTERVAL g * 7 HOUR
FROM n;

INSERT INTO products (id, name, category, price, updated_at) VALUES
    (1, 'Arabica coffee 250 g', 'Groceries', 85000, '2026-10-01 01:00:00'),
    (2, 'Robusta coffee 250 g', 'Groceries', 60000, '2026-10-01 01:00:00'),
    (3, 'Palm sugar 500 g', 'Groceries', 32000, '2026-10-01 01:00:00'),
    (4, 'Jasmine tea, 25 bags', 'Groceries', 18000, '2026-10-01 01:00:00'),
    (5, 'Batik shirt', 'Clothing', 275000, '2026-10-01 01:00:00'),
    (6, 'Sarong', 'Clothing', 150000, '2026-10-01 01:00:00'),
    (7, 'Rattan basket', 'Home', 120000, '2026-10-01 01:00:00'),
    (8, 'Teak cutting board', 'Home', 95000, '2026-10-01 01:00:00'),
    (9, 'Clay water jug', 'Home', 70000, '2026-10-01 01:00:00'),
    (10, 'Wireless earbuds', 'Electronics', 450000, '2026-10-01 01:00:00'),
    (11, 'Power bank 10000 mAh', 'Electronics', 225000, '2026-10-01 01:00:00'),
    (12, 'USB-C cable', 'Electronics', 45000, '2026-10-01 01:00:00');

-- 500 orders, one an hour from 1 November. Older orders have moved further along.
INSERT INTO orders
WITH RECURSIVE n (g) AS (SELECT 1 UNION ALL SELECT g + 1 FROM n WHERE g < 500)
SELECT g,
       1 + g * 7 % 50,
       CASE
           WHEN g % 20 = 0 THEN 'cancelled'
           WHEN g <= 350 THEN 'delivered'
           WHEN g <= 430 THEN 'shipped'
           WHEN g <= 480 THEN 'paid'
           ELSE 'placed'
       END,
       TIMESTAMP('2026-10-31 17:00:00') + INTERVAL g HOUR,
       TIMESTAMP('2026-10-31 17:00:00') + INTERVAL g HOUR + INTERVAL g % 5 DAY
FROM n;

-- One to three lines an order, at the product's price.
INSERT INTO order_items
WITH RECURSIVE line (no) AS (SELECT 1 UNION ALL SELECT no + 1 FROM line WHERE no < 3)
SELECT o.id, line.no, p.id, 1 + (o.id + line.no) % 3, p.price, o.ordered_at
FROM orders o
JOIN line ON line.no <= 1 + o.id % 3
JOIN products p ON p.id = 1 + (o.id * 5 + line.no * 7) % 12;

-- The login Ternakdata uses: it can read every table, now and later, and change nothing.
CREATE USER 'shop_reader'@'%' IDENTIFIED BY 'shop-reader-example';
GRANT SELECT ON shop.* TO 'shop_reader'@'%';
