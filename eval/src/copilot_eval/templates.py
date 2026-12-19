"""Question/SQL templates over the Olist schema (COP-6 design §3). No model writes any of this.

Each template has two or three phrasings and one SQLite query (the small model's dialect; COP
transpiles to DuckDB) with slots filled from real warehouse values. Labels are therefore exact by
construction; ``synth`` still runs every query and drops any instance close to an evaluation
question. Written without consulting the evaluation questions.
"""

# The SQL strings below are fixed training labels with slots filled from the constant SLOTS table,
# never from user input, and they only ever run in the read-only sandbox: S608 does not apply.
# ruff: noqa: S608

from __future__ import annotations

from dataclasses import dataclass

MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)

Slot = dict[str, str]

SLOTS: dict[str, list[Slot]] = {
    "year": [{"year": "2017"}, {"year": "2018"}],
    "month": [{"mm": f"{i:02d}", "month_name": m} for i, m in enumerate(MONTHS, 1)],
    "status": [
        {"status": s}
        for s in ("delivered", "shipped", "canceled", "unavailable", "invoiced", "processing")
    ],
    "state": [
        {"state": s} for s in ("SP", "RJ", "MG", "RS", "PR", "SC", "BA", "DF", "ES", "GO", "PE")
    ],
    "seller_state": [{"seller_state": s} for s in ("SP", "PR", "MG", "SC", "RJ", "RS")],
    "city": [
        {"city": c}
        for c in (
            "sao paulo",
            "rio de janeiro",
            "belo horizonte",
            "brasilia",
            "curitiba",
            "campinas",
            "porto alegre",
            "salvador",
        )
    ],
    "category": [
        {"category": c}
        for c in (
            "bed_bath_table",
            "health_beauty",
            "sports_leisure",
            "furniture_decor",
            "computers_accessories",
            "housewares",
            "watches_gifts",
            "telephony",
            "garden_tools",
            "auto",
            "toys",
            "cool_stuff",
            "perfumery",
            "baby",
            "electronics",
        )
    ],
    "payment": [{"payment": p} for p in ("credit_card", "boleto", "voucher", "debit_card")],
    "n": [{"n": n} for n in ("3", "5", "10")],
    "score": [{"score": str(s)} for s in range(1, 6)],
    "items": [{"items": k} for k in ("2", "3", "5")],
    "threshold": [{"threshold": t} for t in ("500", "1000", "2000", "5000")],
}

CAT = (
    "JOIN products p ON i.product_id = p.product_id "
    "JOIN product_category_translation t ON p.product_category_name = t.product_category_name"
)
YEAR = "strftime('%Y', o.order_purchase_timestamp) = '{year}'"


@dataclass(frozen=True)
class Template:
    name: str
    questions: tuple[str, ...]
    sql: str
    slots: tuple[str, ...] = ()


T = Template
TEMPLATES: tuple[Template, ...] = (
    # ---------------------------------------------------------------- orders and time
    T(
        "status_year",
        (
            "How many orders with status '{status}' were placed in {year}?",
            "Count the {status} orders purchased in {year}.",
        ),
        "SELECT COUNT(*) FROM orders o WHERE o.order_status = '{status}' AND " + YEAR,
        ("status", "year"),
    ),
    T(
        "orders_per_month",
        (
            "How many orders were placed in each month of {year}? Order by month.",
            "Give the monthly order count for {year}, month by month.",
        ),
        "SELECT strftime('%m', o.order_purchase_timestamp) AS month, COUNT(*) AS orders "
        "FROM orders o WHERE " + YEAR + " GROUP BY month ORDER BY month",
        ("year",),
    ),
    T(
        "orders_in_month",
        (
            "How many orders were purchased in {month_name} {year}?",
            "What was the number of orders placed during {month_name} {year}?",
        ),
        "SELECT COUNT(*) FROM orders o "
        "WHERE strftime('%Y-%m', o.order_purchase_timestamp) = '{year}-{mm}'",
        ("year", "month"),
    ),
    T(
        "busiest_month",
        (
            "Which month of {year} had the most orders? Return the month number and the count.",
            "In {year}, what month saw the highest number of purchases, and how many?",
        ),
        "SELECT strftime('%m', o.order_purchase_timestamp) AS month, COUNT(*) AS orders "
        "FROM orders o WHERE " + YEAR + " GROUP BY month ORDER BY orders DESC, month LIMIT 1",
        ("year",),
    ),
    T(
        "orders_by_weekday",
        (
            "How many orders were placed on each day of the week in {year} (0 = Sunday)?",
            "Break down the {year} orders by weekday number, Sunday being 0.",
        ),
        "SELECT strftime('%w', o.order_purchase_timestamp) AS weekday, COUNT(*) AS orders "
        "FROM orders o WHERE " + YEAR + " GROUP BY weekday ORDER BY weekday",
        ("year",),
    ),
    T(
        "top_hours",
        (
            "Which {n} hours of the day had the most orders in {year}?",
            "List the {n} busiest purchase hours in {year} with their order counts.",
        ),
        "SELECT strftime('%H', o.order_purchase_timestamp) AS hour, COUNT(*) AS orders "
        "FROM orders o WHERE " + YEAR + " GROUP BY hour ORDER BY orders DESC, hour LIMIT {n}",
        ("year", "n"),
    ),
    T(
        "orders_per_status",
        (
            "How many orders are there for each order status?",
            "Count the orders per status.",
            "Show every order status with its number of orders, most common first.",
        ),
        "SELECT order_status, COUNT(*) AS orders FROM orders GROUP BY order_status "
        "ORDER BY orders DESC, order_status",
    ),
    T(
        "year_difference",
        (
            "How many more orders were placed in 2018 than in 2017?",
            "What is the difference between the 2018 and 2017 order counts?",
        ),
        "SELECT SUM(CASE WHEN strftime('%Y', order_purchase_timestamp) = '2018' THEN 1 ELSE 0 END)"
        " - SUM(CASE WHEN strftime('%Y', order_purchase_timestamp) = '2017' THEN 1 ELSE 0 END) "
        "FROM orders",
    ),
    T(
        "first_last_purchase",
        (
            "What were the first and last purchase timestamps of customers in {state}?",
            "Give the earliest and latest order purchase times for customers from {state}.",
        ),
        "SELECT MIN(o.order_purchase_timestamp), MAX(o.order_purchase_timestamp) FROM orders o "
        "JOIN customers c ON o.customer_id = c.customer_id WHERE c.customer_state = '{state}'",
        ("state",),
    ),
    # ---------------------------------------------------------------- customers
    T(
        "customers_in_state",
        (
            "How many distinct customers (customer_unique_id) live in {state}?",
            "Count the unique customers from the state {state}.",
        ),
        "SELECT COUNT(DISTINCT customer_unique_id) FROM customers WHERE customer_state = '{state}'",
        ("state",),
    ),
    T(
        "orders_state_year",
        (
            "How many orders did customers from {state} place in {year}?",
            "Count the {year} orders whose customer is in {state}.",
        ),
        "SELECT COUNT(*) FROM orders o JOIN customers c ON o.customer_id = c.customer_id "
        "WHERE c.customer_state = '{state}' AND " + YEAR,
        ("state", "year"),
    ),
    T(
        "top_cities_in_state",
        (
            "Which {n} cities in {state} have the most unique customers?",
            "List the top {n} cities of {state} by number of distinct customers.",
        ),
        "SELECT customer_city, COUNT(DISTINCT customer_unique_id) AS customers FROM customers "
        "WHERE customer_state = '{state}' GROUP BY customer_city "
        "ORDER BY customers DESC, customer_city LIMIT {n}",
        ("state", "n"),
    ),
    T(
        "repeat_customers_state",
        (
            "How many customers from {state} (by customer_unique_id) placed more than one order?",
            "Count the repeat buyers in {state}, people with at least two orders.",
        ),
        "SELECT COUNT(*) FROM (SELECT c.customer_unique_id FROM orders o "
        "JOIN customers c ON o.customer_id = c.customer_id WHERE c.customer_state = '{state}' "
        "GROUP BY c.customer_unique_id HAVING COUNT(DISTINCT o.order_id) > 1)",
        ("state",),
    ),
    T(
        "top_states_orders",
        (
            "Which {n} customer states placed the most orders in {year}?",
            "Rank the top {n} states by number of orders in {year}.",
        ),
        "SELECT c.customer_state, COUNT(*) AS orders FROM orders o "
        "JOIN customers c ON o.customer_id = c.customer_id WHERE " + YEAR + " "
        "GROUP BY c.customer_state ORDER BY orders DESC, c.customer_state LIMIT {n}",
        ("year", "n"),
    ),
    T(
        "orders_in_city",
        (
            "How many orders came from customers in {city} in {year}?",
            "Count the orders placed in {year} by customers living in {city}.",
        ),
        "SELECT COUNT(*) FROM orders o JOIN customers c ON o.customer_id = c.customer_id "
        "WHERE c.customer_city = '{city}' AND " + YEAR,
        ("city", "year"),
    ),
    # ---------------------------------------------------------------- sellers
    T(
        "sellers_in_state",
        (
            "How many sellers are located in {seller_state}?",
            "Count the sellers whose state is {seller_state}.",
        ),
        "SELECT COUNT(*) FROM sellers WHERE seller_state = '{seller_state}'",
        ("seller_state",),
    ),
    T(
        "top_seller_cities",
        (
            "Which {n} cities in {seller_state} have the most sellers?",
            "List the {n} seller cities of {seller_state} with the largest number of sellers.",
        ),
        "SELECT seller_city, COUNT(*) AS sellers FROM sellers WHERE seller_state = "
        "'{seller_state}' "
        "GROUP BY seller_city ORDER BY sellers DESC, seller_city LIMIT {n}",
        ("seller_state", "n"),
    ),
    T(
        "sellers_in_category",
        (
            "How many different sellers sold items in the {category} category?",
            "Count the distinct sellers with at least one {category} item sold.",
        ),
        "SELECT COUNT(DISTINCT i.seller_id) FROM order_items i " + CAT + " "
        "WHERE t.product_category_name_english = '{category}'",
        ("category",),
    ),
    T(
        "items_by_seller_state",
        (
            "How many order items were sold by sellers from {seller_state} in {year}?",
            "Count the items shipped by {seller_state} sellers on orders placed in {year}.",
        ),
        "SELECT COUNT(*) FROM order_items i JOIN sellers s ON i.seller_id = s.seller_id "
        "JOIN orders o ON i.order_id = o.order_id "
        "WHERE s.seller_state = '{seller_state}' AND " + YEAR,
        ("seller_state", "year"),
    ),
    T(
        "seller_revenue_state",
        (
            "What was the total item price sold by sellers in {seller_state} in {year}, rounded "
            "to 2 decimals?",
            "Sum the item prices of {year} orders fulfilled by {seller_state} sellers (2 "
            "decimals).",
        ),
        "SELECT ROUND(SUM(i.price), 2) FROM order_items i JOIN sellers s ON i.seller_id = "
        "s.seller_id "
        "JOIN orders o ON i.order_id = o.order_id "
        "WHERE s.seller_state = '{seller_state}' AND " + YEAR,
        ("seller_state", "year"),
    ),
    # ---------------------------------------------------------------- products and categories
    T(
        "products_in_category",
        (
            "How many products belong to the {category} category?",
            "Count the products whose English category name is {category}.",
        ),
        "SELECT COUNT(*) FROM products p JOIN product_category_translation t "
        "ON p.product_category_name = t.product_category_name "
        "WHERE t.product_category_name_english = '{category}'",
        ("category",),
    ),
    T(
        "weight_in_category",
        (
            "What is the average product weight in grams for {category}, rounded to 2 decimals?",
            "Average weight (g) of {category} products, to 2 decimal places.",
        ),
        "SELECT ROUND(AVG(p.product_weight_g), 2) FROM products p "
        "JOIN product_category_translation t ON p.product_category_name = t.product_category_name "
        "WHERE t.product_category_name_english = '{category}'",
        ("category",),
    ),
    T(
        "top_categories_items",
        (
            "Which {n} product categories (English names) sold the most items in {year}?",
            "Top {n} categories by number of order items in {year}, with English names.",
        ),
        "SELECT t.product_category_name_english, COUNT(*) AS items FROM order_items i "
        "JOIN orders o ON i.order_id = o.order_id " + CAT + " WHERE " + YEAR + " "
        "GROUP BY t.product_category_name_english "
        "ORDER BY items DESC, t.product_category_name_english LIMIT {n}",
        ("year", "n"),
    ),
    T(
        "top_categories_revenue",
        (
            "Which {n} categories had the highest total item price in {year}? Round to 2 decimals.",
            "List the {n} categories (English) with the largest sum of item prices in {year}.",
        ),
        "SELECT t.product_category_name_english, ROUND(SUM(i.price), 2) AS revenue "
        "FROM order_items i JOIN orders o ON i.order_id = o.order_id "
        + CAT
        + " WHERE "
        + YEAR
        + " "
        "GROUP BY t.product_category_name_english "
        "ORDER BY revenue DESC, t.product_category_name_english LIMIT {n}",
        ("year", "n"),
    ),
    T(
        "avg_price_category_year",
        (
            "What was the average item price in {category} in {year}, rounded to 2 decimals?",
            "Average price per order item for {category} during {year} (2 decimals).",
        ),
        "SELECT ROUND(AVG(i.price), 2) FROM order_items i JOIN orders o ON i.order_id = o.order_id "
        + CAT
        + " WHERE t.product_category_name_english = '{category}' AND "
        + YEAR,
        ("category", "year"),
    ),
    T(
        "freight_category",
        (
            "What is the total freight value for {category} items, rounded to 2 decimals?",
            "Sum the freight charged on all {category} order items (2 decimals).",
        ),
        "SELECT ROUND(SUM(i.freight_value), 2) FROM order_items i " + CAT + " "
        "WHERE t.product_category_name_english = '{category}'",
        ("category",),
    ),
    T(
        "untranslated_categories",
        (
            "How many product categories have no English translation?",
            "Count the distinct product category names missing from the translation table.",
        ),
        "SELECT COUNT(DISTINCT p.product_category_name) FROM products p "
        "LEFT JOIN product_category_translation t ON p.product_category_name = "
        "t.product_category_name WHERE p.product_category_name IS NOT NULL "
        "AND t.product_category_name IS NULL",
    ),
    T(
        "photos_by_category",
        (
            "Which {n} categories have the highest average number of product photos (2 decimals)?",
            "Top {n} English categories by mean photo count per product, rounded to 2 decimals.",
        ),
        "SELECT t.product_category_name_english, ROUND(AVG(p.product_photos_qty), 2) AS photos "
        "FROM products p JOIN product_category_translation t "
        "ON p.product_category_name = t.product_category_name "
        "GROUP BY t.product_category_name_english "
        "ORDER BY photos DESC, t.product_category_name_english LIMIT {n}",
        ("n",),
    ),
    T(
        "categories_over_threshold",
        (
            "Which categories sold more than {threshold} items in {year}?",
            "List the English category names with over {threshold} order items in {year}.",
        ),
        "SELECT t.product_category_name_english, COUNT(*) AS items FROM order_items i "
        "JOIN orders o ON i.order_id = o.order_id " + CAT + " WHERE " + YEAR + " "
        "GROUP BY t.product_category_name_english HAVING COUNT(*) > {threshold} "
        "ORDER BY items DESC",
        ("year", "threshold"),
    ),
    T(
        "price_buckets",
        (
            "How many {category} items cost under 50, from 50 to 200, and over 200?",
            "Bucket the {category} order items by price: below 50, 50 to 200, above 200.",
        ),
        "SELECT CASE WHEN i.price < 50 THEN 'under 50' WHEN i.price <= 200 THEN '50-200' "
        "ELSE 'over 200' END AS bucket, COUNT(*) AS items FROM order_items i " + CAT + " "
        "WHERE t.product_category_name_english = '{category}' GROUP BY bucket ORDER BY bucket",
        ("category",),
    ),
    T(
        "freight_share",
        (
            "Which {n} categories have the highest freight-to-price ratio (total freight divided "
            "by total price, 2 decimals)?",
            "Top {n} categories by sum of freight over sum of item price, rounded to 2 decimals.",
        ),
        "SELECT t.product_category_name_english, ROUND(SUM(i.freight_value) / SUM(i.price), 2) "
        "AS ratio FROM order_items i " + CAT + " GROUP BY t.product_category_name_english "
        "ORDER BY ratio DESC, t.product_category_name_english LIMIT {n}",
        ("n",),
    ),
    # ---------------------------------------------------------------- payments
    T(
        "payment_total_year",
        (
            "What was the total payment value made by {payment} in {year}, rounded to 2 decimals?",
            "Sum the {payment} payment values on orders placed in {year} (2 decimals).",
        ),
        "SELECT ROUND(SUM(pay.payment_value), 2) FROM order_payments pay "
        "JOIN orders o ON pay.order_id = o.order_id "
        "WHERE pay.payment_type = '{payment}' AND " + YEAR,
        ("payment", "year"),
    ),
    T(
        "orders_by_payment",
        (
            "How many orders used {payment} at least once in {year}?",
            "Count the distinct {year} orders with a {payment} payment.",
        ),
        "SELECT COUNT(DISTINCT pay.order_id) FROM order_payments pay "
        "JOIN orders o ON pay.order_id = o.order_id "
        "WHERE pay.payment_type = '{payment}' AND " + YEAR,
        ("payment", "year"),
    ),
    T(
        "avg_installments",
        (
            "What is the average number of installments for {payment} payments (2 decimals)?",
            "Mean installment count of {payment} payment records, rounded to 2 decimals.",
        ),
        "SELECT ROUND(AVG(payment_installments), 2) FROM order_payments "
        "WHERE payment_type = '{payment}'",
        ("payment",),
    ),
    T(
        "payment_share",
        (
            "What percentage of {year} orders used {payment}? Round to 2 decimals.",
            "Share of orders placed in {year} with at least one {payment} payment, in percent "
            "(2 decimals).",
        ),
        "SELECT ROUND(100.0 * COUNT(DISTINCT CASE WHEN pay.payment_type = '{payment}' "
        "THEN o.order_id END) / COUNT(DISTINCT o.order_id), 2) FROM orders o "
        "JOIN order_payments pay ON o.order_id = pay.order_id WHERE " + YEAR,
        ("payment", "year"),
    ),
    T(
        "multi_payment_orders",
        (
            "How many orders placed in {year} had more than one payment record?",
            "Count the {year} orders paid with two or more payment rows.",
        ),
        "SELECT COUNT(*) FROM (SELECT pay.order_id FROM order_payments pay "
        "JOIN orders o ON pay.order_id = o.order_id WHERE " + YEAR + " "
        "GROUP BY pay.order_id HAVING COUNT(*) > 1)",
        ("year",),
    ),
    T(
        "installments_distribution",
        (
            "How many {payment} payments were made with each number of installments?",
            "Count {payment} payment records per installment count, from fewest installments up.",
        ),
        "SELECT payment_installments, COUNT(*) AS payments FROM order_payments "
        "WHERE payment_type = '{payment}' GROUP BY payment_installments "
        "ORDER BY payment_installments",
        ("payment",),
    ),
    T(
        "avg_item_price_by_payment",
        (
            "What is the average item price on orders that used {payment} (2 decimals)?",
            "Mean order-item price for orders with a {payment} payment, rounded to 2 decimals.",
        ),
        "SELECT ROUND(AVG(i.price), 2) FROM order_items i WHERE i.order_id IN "
        "(SELECT order_id FROM order_payments WHERE payment_type = '{payment}')",
        ("payment",),
    ),
    # ---------------------------------------------------------------- reviews
    T(
        "review_category",
        (
            "What is the average review score for orders containing {category} items (2 decimals)?",
            "Mean review score of orders with at least one {category} product, rounded to 2 "
            "decimals.",
        ),
        "SELECT ROUND(AVG(r.review_score), 2) FROM order_reviews r WHERE r.order_id IN "
        "(SELECT i.order_id FROM order_items i " + CAT + " "
        "WHERE t.product_category_name_english = '{category}')",
        ("category",),
    ),
    T(
        "reviews_score_year",
        (
            "How many reviews with a score of {score} were created in {year}?",
            "Count the {year} reviews that gave {score} stars.",
        ),
        "SELECT COUNT(*) FROM order_reviews WHERE review_score = {score} "
        "AND strftime('%Y', review_creation_date) = '{year}'",
        ("score", "year"),
    ),
    T(
        "review_score_share",
        (
            "What percentage of all reviews have a score of {score}? Round to 2 decimals.",
            "Share of reviews scoring {score}, in percent with 2 decimals.",
        ),
        "SELECT ROUND(100.0 * SUM(CASE WHEN review_score = {score} THEN 1 ELSE 0 END) / "
        "COUNT(*), 2)"
        " FROM order_reviews",
        ("score",),
    ),
    T(
        "review_state",
        (
            "What is the average review score of customers from {state} (2 decimals)?",
            "Mean review score on orders placed by {state} customers, rounded to 2 decimals.",
        ),
        "SELECT ROUND(AVG(r.review_score), 2) FROM order_reviews r "
        "JOIN orders o ON r.order_id = o.order_id JOIN customers c ON o.customer_id = "
        "c.customer_id "
        "WHERE c.customer_state = '{state}'",
        ("state",),
    ),
    T(
        "reviews_with_comment",
        (
            "How many reviews created in {year} include a comment message?",
            "Count the {year} reviews whose comment message is not empty.",
        ),
        "SELECT COUNT(*) FROM order_reviews WHERE review_comment_message IS NOT NULL "
        "AND TRIM(review_comment_message) <> '' AND strftime('%Y', review_creation_date) = "
        "'{year}'",
        ("year",),
    ),
    T(
        "review_by_seller_state",
        (
            "Average review score of orders with items sold by {seller_state} sellers (2 "
            "decimals)?",
            "What is the mean review score for orders fulfilled by sellers in {seller_state}, "
            "rounded to 2 decimals?",
        ),
        "SELECT ROUND(AVG(r.review_score), 2) FROM order_reviews r WHERE r.order_id IN "
        "(SELECT i.order_id FROM order_items i JOIN sellers s ON i.seller_id = s.seller_id "
        "WHERE s.seller_state = '{seller_state}')",
        ("seller_state",),
    ),
    # ---------------------------------------------------------------- delivery
    T(
        "late_deliveries_year",
        (
            "How many orders bought in {year} were delivered after their estimated delivery date?",
            "Count the late deliveries among {year} orders (delivered later than estimated).",
        ),
        "SELECT COUNT(*) FROM orders o WHERE o.order_delivered_customer_date > "
        "o.order_estimated_delivery_date AND " + YEAR,
        ("year",),
    ),
    T(
        "late_share_state",
        (
            "What percentage of delivered orders to {state} arrived after the estimated date "
            "(2 decimals)?",
            "Share of {state} deliveries that were late, in percent with 2 decimals.",
        ),
        "SELECT ROUND(100.0 * SUM(CASE WHEN o.order_delivered_customer_date > "
        "o.order_estimated_delivery_date THEN 1 ELSE 0 END) / COUNT(*), 2) FROM orders o "
        "JOIN customers c ON o.customer_id = c.customer_id WHERE c.customer_state = '{state}' "
        "AND o.order_status = 'delivered' AND o.order_delivered_customer_date IS NOT NULL",
        ("state",),
    ),
    T(
        "delivered_without_date",
        (
            "How many orders have status delivered but no customer delivery date?",
            "Count delivered orders missing order_delivered_customer_date.",
        ),
        "SELECT COUNT(*) FROM orders WHERE order_status = 'delivered' "
        "AND order_delivered_customer_date IS NULL",
    ),
    # ---------------------------------------------------------------- multi-table and windows
    T(
        "avg_order_value",
        (
            "What was the average order value in {year}, where an order's value is the sum of its "
            "item prices (2 decimals)?",
            "Mean of per-order total item price for orders placed in {year}, rounded to 2 "
            "decimals.",
        ),
        "SELECT ROUND(AVG(total), 2) FROM (SELECT i.order_id, SUM(i.price) AS total "
        "FROM order_items i JOIN orders o ON i.order_id = o.order_id WHERE " + YEAR + " "
        "GROUP BY i.order_id)",
        ("year",),
    ),
    T(
        "orders_with_many_items",
        (
            "How many orders contain at least {items} items?",
            "Count the orders with {items} or more order items.",
        ),
        "SELECT COUNT(*) FROM (SELECT order_id FROM order_items GROUP BY order_id "
        "HAVING COUNT(*) >= {items})",
        ("items",),
    ),
    T(
        "multi_seller_orders",
        (
            "How many orders placed in {year} included items from more than one seller?",
            "Count the {year} orders whose items came from at least two different sellers.",
        ),
        "SELECT COUNT(*) FROM (SELECT i.order_id FROM order_items i "
        "JOIN orders o ON i.order_id = o.order_id WHERE " + YEAR + " "
        "GROUP BY i.order_id HAVING COUNT(DISTINCT i.seller_id) > 1)",
        ("year",),
    ),
    T(
        "cross_state_orders",
        (
            "How many order items in {year} were shipped from a seller in a different state than "
            "the customer?",
            "Count {year} order items where the seller's state differs from the customer's state.",
        ),
        "SELECT COUNT(*) FROM order_items i JOIN orders o ON i.order_id = o.order_id "
        "JOIN customers c ON o.customer_id = c.customer_id "
        "JOIN sellers s ON i.seller_id = s.seller_id "
        "WHERE c.customer_state <> s.seller_state AND " + YEAR,
        ("year",),
    ),
    T(
        "running_revenue",
        (
            "Show the monthly total item price and its running total for {year} (2 decimals).",
            "For each month of {year}, give total item price and the cumulative sum so far, "
            "rounded "
            "to 2 decimals.",
        ),
        "SELECT month, ROUND(revenue, 2) AS revenue, ROUND(SUM(revenue) OVER (ORDER BY month), 2) "
        "AS running_total FROM (SELECT strftime('%m', o.order_purchase_timestamp) AS month, "
        "SUM(i.price) AS revenue FROM order_items i JOIN orders o ON i.order_id = o.order_id "
        "WHERE " + YEAR + " GROUP BY month) ORDER BY month",
        ("year",),
    ),
    T(
        "top_payment_month",
        (
            "Which month of {year} had the highest total payment value (2 decimals)?",
            "In {year}, in what month was the sum of payment values largest? Round to 2 decimals.",
        ),
        "SELECT strftime('%m', o.order_purchase_timestamp) AS month, "
        "ROUND(SUM(pay.payment_value), 2) AS total FROM order_payments pay "
        "JOIN orders o ON pay.order_id = o.order_id WHERE " + YEAR + " "
        "GROUP BY month ORDER BY total DESC, month LIMIT 1",
        ("year",),
    ),
    T(
        "category_item_share",
        (
            "Which {n} categories had the largest share of items sold in {year}, as a percentage "
            "with 2 decimals?",
            "Top {n} categories by percent of all {year} order items, rounded to 2 decimals.",
        ),
        "SELECT t.product_category_name_english, ROUND(100.0 * COUNT(*) / "
        "(SELECT COUNT(*) FROM order_items i2 JOIN orders o2 ON i2.order_id = o2.order_id "
        "WHERE strftime('%Y', o2.order_purchase_timestamp) = '{year}'), 2) AS share "
        "FROM order_items i JOIN orders o ON i.order_id = o.order_id " + CAT + " "
        "WHERE " + YEAR + " GROUP BY t.product_category_name_english "
        "ORDER BY share DESC, t.product_category_name_english LIMIT {n}",
        ("year", "n"),
    ),
    T(
        "top_city_in_state_year",
        (
            "Which city in {state} had the most orders in {year}?",
            "Name the {state} customer city with the highest order count in {year}.",
        ),
        "SELECT c.customer_city, COUNT(*) AS orders FROM orders o "
        "JOIN customers c ON o.customer_id = c.customer_id "
        "WHERE c.customer_state = '{state}' AND " + YEAR + " "
        "GROUP BY c.customer_city ORDER BY orders DESC, c.customer_city LIMIT 1",
        ("state", "year"),
    ),
    T(
        "same_city_orders",
        (
            "How many order items in {year} were sold by a seller in the same city as the "
            "customer?",
            "Count {year} order items where seller city equals customer city.",
        ),
        "SELECT COUNT(*) FROM order_items i JOIN orders o ON i.order_id = o.order_id "
        "JOIN customers c ON o.customer_id = c.customer_id "
        "JOIN sellers s ON i.seller_id = s.seller_id "
        "WHERE c.customer_city = s.seller_city AND " + YEAR,
        ("year",),
    ),
    T(
        "above_average_categories",
        (
            "Which categories have an average item price above the overall average item price? "
            "Show the average rounded to 2 decimals, highest first.",
            "List English categories whose mean item price exceeds the mean over all items "
            "(2 decimals), sorted descending.",
        ),
        "SELECT t.product_category_name_english, ROUND(AVG(i.price), 2) AS avg_price "
        "FROM order_items i " + CAT + " GROUP BY t.product_category_name_english "
        "HAVING AVG(i.price) > (SELECT AVG(price) FROM order_items) "
        "ORDER BY avg_price DESC, t.product_category_name_english",
    ),
    # ---------------------------------------------------------------- two-slot combinations
    T(
        "category_state_orders",
        (
            "How many orders with {category} items came from customers in {state}?",
            "Count the distinct orders by {state} customers that include a {category} product.",
        ),
        "SELECT COUNT(DISTINCT o.order_id) FROM orders o "
        "JOIN customers c ON o.customer_id = c.customer_id "
        "JOIN order_items i ON o.order_id = i.order_id " + CAT + " "
        "WHERE c.customer_state = '{state}' AND t.product_category_name_english = '{category}'",
        ("category", "state"),
    ),
    T(
        "category_month_items",
        (
            "How many {category} items were sold on orders placed in {month_name} {year}?",
            "Count the order items in {category} for purchases made in {month_name} {year}.",
        ),
        "SELECT COUNT(*) FROM order_items i JOIN orders o ON i.order_id = o.order_id " + CAT + " "
        "WHERE t.product_category_name_english = '{category}' "
        "AND strftime('%Y-%m', o.order_purchase_timestamp) = '{year}-{mm}'",
        ("category", "year", "month"),
    ),
    T(
        "payment_state",
        (
            "How many orders from customers in {state} used {payment}?",
            "Count the distinct orders placed by {state} customers with a {payment} payment.",
        ),
        "SELECT COUNT(DISTINCT o.order_id) FROM orders o "
        "JOIN customers c ON o.customer_id = c.customer_id "
        "JOIN order_payments pay ON o.order_id = pay.order_id "
        "WHERE c.customer_state = '{state}' AND pay.payment_type = '{payment}'",
        ("payment", "state"),
    ),
    T(
        "status_state",
        (
            "How many orders from {state} customers have the status '{status}'?",
            "Count the {status} orders whose customer lives in {state}.",
        ),
        "SELECT COUNT(*) FROM orders o JOIN customers c ON o.customer_id = c.customer_id "
        "WHERE c.customer_state = '{state}' AND o.order_status = '{status}'",
        ("status", "state"),
    ),
    T(
        "score_category",
        (
            "How many reviews with a score of {score} are on orders containing {category} items?",
            "Count the {score}-star reviews for orders that include a {category} product.",
        ),
        "SELECT COUNT(*) FROM order_reviews r WHERE r.review_score = {score} AND r.order_id IN "
        "(SELECT i.order_id FROM order_items i " + CAT + " "
        "WHERE t.product_category_name_english = '{category}')",
        ("score", "category"),
    ),
    T(
        "price_category_state",
        (
            "What is the average item price of {category} products bought by customers in {state} "
            "(2 decimals)?",
            "Mean price of {category} order items for {state} customers, rounded to 2 decimals.",
        ),
        "SELECT ROUND(AVG(i.price), 2) FROM order_items i JOIN orders o ON i.order_id = o.order_id "
        "JOIN customers c ON o.customer_id = c.customer_id " + CAT + " "
        "WHERE c.customer_state = '{state}' AND t.product_category_name_english = '{category}'",
        ("category", "state"),
    ),
    T(
        "seller_state_category",
        (
            "How many {category} items were sold by sellers based in {seller_state}?",
            "Count the {category} order items whose seller is in {seller_state}.",
        ),
        "SELECT COUNT(*) FROM order_items i JOIN sellers s ON i.seller_id = s.seller_id "
        + CAT
        + " "
        "WHERE s.seller_state = '{seller_state}' AND t.product_category_name_english = "
        "'{category}'",
        ("category", "seller_state"),
    ),
    T(
        "city_month_orders",
        (
            "How many orders did customers in {city} place in {month_name} {year}?",
            "Count the orders from {city} purchased during {month_name} {year}.",
        ),
        "SELECT COUNT(*) FROM orders o JOIN customers c ON o.customer_id = c.customer_id "
        "WHERE c.customer_city = '{city}' "
        "AND strftime('%Y-%m', o.order_purchase_timestamp) = '{year}-{mm}'",
        ("city", "year", "month"),
    ),
)
