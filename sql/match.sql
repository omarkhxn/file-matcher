-- The same comparison in SQL, on the same example.
-- Runs in DuckDB, from the main folder of this project.
CREATE OR REPLACE VIEW sales AS
SELECT upper(trim("Order ID")) AS ref, sum(CAST("Total" AS DECIMAL(10, 2))) AS amount
FROM read_csv('examples/shop_sales.csv', all_varchar = true) GROUP BY 1;

CREATE OR REPLACE VIEW bank AS
SELECT upper(trim("Reference")) AS ref, sum(CAST("Amount" AS DECIMAL(10, 2))) AS amount
FROM read_csv('examples/bank_payments.csv', all_varchar = true) GROUP BY 1;

-- A full join keeps every line from both files, even when the other file doesn't have it.
CREATE OR REPLACE VIEW matched AS
SELECT coalesce(s.ref, b.ref) AS ref, s.amount AS sales_amount, b.amount AS bank_amount,
       CASE WHEN b.ref IS NULL THEN 'Only in file 1'
            WHEN s.ref IS NULL THEN 'Only in file 2'
            WHEN s.amount = b.amount THEN 'Matches'
            ELSE 'Amount is different' END AS result
FROM sales s FULL OUTER JOIN bank b ON s.ref = b.ref;

-- 1. How many are in each group?
SELECT result, count(*) AS how_many FROM matched GROUP BY result ORDER BY result;

-- 2. Which sales never reached the bank?
SELECT ref, sales_amount FROM matched WHERE result = 'Only in file 1' ORDER BY ref;

-- 3. Which amounts are different, and by how much?
SELECT ref, sales_amount, bank_amount, sales_amount - bank_amount AS difference
FROM matched WHERE result = 'Amount is different' ORDER BY abs(sales_amount - bank_amount) DESC, ref;

-- 4. What explains the gap between the two totals?
SELECT result, sum(coalesce(sales_amount, 0) - coalesce(bank_amount, 0)) AS part_of_the_gap
FROM matched GROUP BY result ORDER BY result;
