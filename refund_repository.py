"""SQLite data access helpers for refunds and related order/stock data.

All functions accept a caller-owned sqlite3.Connection. They never commit or
roll back so the service layer can keep multi-step operations atomic.
"""


def _row_to_dict(row):
    if row is None:
        return None
    return dict(row)


def _rows_to_dicts(rows):
    return [dict(row) for row in rows]


# ---------------------------------------------------------------------------
# Users / cart / orders / products
# ---------------------------------------------------------------------------

def fetch_user_by_email(conn, email):
    cur = conn.execute(
        "SELECT userId, email, firstName, lastName FROM users WHERE email = ?",
        (email,),
    )
    return _row_to_dict(cur.fetchone())


def fetch_user_by_id(conn, user_id):
    cur = conn.execute(
        "SELECT userId, email, firstName, lastName FROM users WHERE userId = ?",
        (user_id,),
    )
    return _row_to_dict(cur.fetchone())


def fetch_order(conn, order_id):
    cur = conn.execute(
        """
        SELECT o.orderId, o.userId, o.productId, o.quantity, o.total_price,
               o.order_date, o.order_status, o.payment_status, o.stock_deducted,
               p.name AS product_name, p.price AS product_price, p.stock AS product_stock,
               u.email AS user_email, u.firstName AS user_first_name,
               u.lastName AS user_last_name
        FROM allorders o
        LEFT JOIN products p ON o.productId = p.productId
        LEFT JOIN users u ON o.userId = u.userId
        WHERE o.orderId = ?
        """,
        (order_id,),
    )
    return _row_to_dict(cur.fetchone())


def fetch_orders_for_user(conn, user_id):
    cur = conn.execute(
        """
        SELECT o.orderId, o.userId, o.productId, o.quantity, o.total_price,
               o.order_date, o.order_status, o.payment_status, o.stock_deducted,
               p.name AS product_name, p.price AS product_price, p.stock AS product_stock
        FROM allorders o
        LEFT JOIN products p ON o.productId = p.productId
        WHERE o.userId = ?
        ORDER BY o.order_date DESC, o.orderId DESC
        """,
        (user_id,),
    )
    return _rows_to_dicts(cur.fetchall())


def fetch_all_orders(conn):
    cur = conn.execute(
        """
        SELECT o.orderId, o.userId, o.productId, o.quantity, o.total_price,
               o.order_date, o.order_status, o.payment_status, o.stock_deducted,
               p.name AS product_name, p.price AS product_price, p.stock AS product_stock,
               u.email AS user_email, u.firstName AS user_first_name,
               u.lastName AS user_last_name
        FROM allorders o
        LEFT JOIN products p ON o.productId = p.productId
        LEFT JOIN users u ON o.userId = u.userId
        ORDER BY o.order_date DESC, o.orderId DESC
        """
    )
    return _rows_to_dicts(cur.fetchall())


def fetch_product(conn, product_id):
    cur = conn.execute(
        "SELECT productId, name, price, description, image, stock, categoryId "
        "FROM products WHERE productId = ?",
        (product_id,),
    )
    return _row_to_dict(cur.fetchone())


def fetch_cart_items(conn, user_id):
    cur = conn.execute(
        """
        SELECT kart.productId,
               COUNT(kart.productId) AS quantity,
               SUM(products.price) AS total_price,
               products.name AS product_name,
               products.price AS product_price,
               products.stock AS product_stock
        FROM kart
        JOIN products ON kart.productId = products.productId
        WHERE kart.userId = ?
        GROUP BY kart.productId
        """,
        (user_id,),
    )
    return _rows_to_dicts(cur.fetchall())


def clear_cart(conn, user_id):
    conn.execute("DELETE FROM kart WHERE userId = ?", (user_id,))


# ---------------------------------------------------------------------------
# Stock
# ---------------------------------------------------------------------------

def decrement_product_stock(conn, product_id, quantity):
    """Atomically decrement stock only if enough is available.

    Returns True when the stock was updated, False when stock was insufficient.
    """
    cur = conn.execute(
        "UPDATE products SET stock = stock - ? "
        "WHERE productId = ? AND stock >= ?",
        (quantity, product_id, quantity),
    )
    return cur.rowcount == 1


def increment_product_stock(conn, product_id, quantity):
    cur = conn.execute(
        "UPDATE products SET stock = stock + ? WHERE productId = ?",
        (quantity, product_id),
    )
    return cur.rowcount == 1


def update_product_stock(conn, product_id, stock):
    cur = conn.execute(
        "UPDATE products SET stock = ? WHERE productId = ?",
        (stock, product_id),
    )
    return cur.rowcount == 1


# ---------------------------------------------------------------------------
# Orders / payments
# ---------------------------------------------------------------------------

def update_order_status(conn, order_id, order_status, payment_status=None):
    if payment_status is None:
        cur = conn.execute(
            "UPDATE allorders SET order_status = ? WHERE orderId = ?",
            (order_status, order_id),
        )
    else:
        cur = conn.execute(
            "UPDATE allorders SET order_status = ?, payment_status = ? "
            "WHERE orderId = ?",
            (order_status, payment_status, order_id),
        )
    return cur.rowcount == 1


def insert_order(conn, user_id, product_id, quantity, total_price, order_date,
                 order_status='placed', payment_status='paid', stock_deducted=1):
    cur = conn.execute(
        """
        INSERT INTO allorders
            (userId, productId, quantity, total_price, order_date,
             order_status, payment_status, stock_deducted)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (user_id, product_id, quantity, total_price, order_date,
         order_status, payment_status, stock_deducted),
    )
    return cur.lastrowid


# ---------------------------------------------------------------------------
# Refunds
# ---------------------------------------------------------------------------

def insert_refund(conn, order_id, user_id, quantity, amount, reason,
                  status='pending', requested_at=None, processed_at=None,
                  processed_by=None):
    cur = conn.execute(
        """
        INSERT INTO refunds
            (orderId, userId, quantity, amount, reason, status,
             requested_at, processed_at, processed_by)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (order_id, user_id, quantity, amount, reason, status,
         requested_at, processed_at, processed_by),
    )
    return cur.lastrowid


def insert_refund_history(conn, refund_id, from_status, to_status, changed_by,
                          note, changed_at):
    cur = conn.execute(
        """
        INSERT INTO refund_history
            (refundId, from_status, to_status, changed_by, note, changed_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (refund_id, from_status, to_status, changed_by, note, changed_at),
    )
    return cur.lastrowid


def fetch_refund(conn, refund_id):
    cur = conn.execute(
        """
        SELECT r.refundId, r.orderId, r.userId, r.quantity, r.amount, r.reason,
               r.status, r.requested_at, r.processed_at, r.processed_by,
               o.productId, o.quantity AS order_quantity,
               o.total_price AS order_total_price, o.order_date,
               o.order_status, o.payment_status, o.stock_deducted,
               p.name AS product_name,
               u.email AS user_email, u.firstName AS user_first_name,
               u.lastName AS user_last_name
        FROM refunds r
        LEFT JOIN allorders o ON r.orderId = o.orderId
        LEFT JOIN products p ON o.productId = p.productId
        LEFT JOIN users u ON r.userId = u.userId
        WHERE r.refundId = ?
        """,
        (refund_id,),
    )
    return _row_to_dict(cur.fetchone())


def fetch_refund_for_update(conn, refund_id):
    cur = conn.execute(
        "SELECT refundId, orderId, userId, quantity, amount, reason, status, "
        "requested_at, processed_at, processed_by FROM refunds WHERE refundId = ?",
        (refund_id,),
    )
    return _row_to_dict(cur.fetchone())


def list_refunds_for_user(conn, user_id):
    cur = conn.execute(
        """
        SELECT r.refundId, r.orderId, r.userId, r.quantity, r.amount, r.reason,
               r.status, r.requested_at, r.processed_at, r.processed_by,
               o.productId, o.quantity AS order_quantity,
               o.total_price AS order_total_price, o.order_date,
               o.order_status, o.payment_status, o.stock_deducted,
               p.name AS product_name,
               u.email AS user_email, u.firstName AS user_first_name,
               u.lastName AS user_last_name
        FROM refunds r
        LEFT JOIN allorders o ON r.orderId = o.orderId
        LEFT JOIN products p ON o.productId = p.productId
        LEFT JOIN users u ON r.userId = u.userId
        WHERE r.userId = ?
        ORDER BY r.requested_at DESC, r.refundId DESC
        """,
        (user_id,),
    )
    return _rows_to_dicts(cur.fetchall())


def list_all_refunds(conn):
    cur = conn.execute(
        """
        SELECT r.refundId, r.orderId, r.userId, r.quantity, r.amount, r.reason,
               r.status, r.requested_at, r.processed_at, r.processed_by,
               o.productId, o.quantity AS order_quantity,
               o.total_price AS order_total_price, o.order_date,
               o.order_status, o.payment_status, o.stock_deducted,
               p.name AS product_name,
               u.email AS user_email, u.firstName AS user_first_name,
               u.lastName AS user_last_name
        FROM refunds r
        LEFT JOIN allorders o ON r.orderId = o.orderId
        LEFT JOIN products p ON o.productId = p.productId
        LEFT JOIN users u ON r.userId = u.userId
        ORDER BY r.requested_at DESC, r.refundId DESC
        """
    )
    return _rows_to_dicts(cur.fetchall())


def list_refund_history(conn, refund_id):
    cur = conn.execute(
        """
        SELECT historyId, refundId, from_status, to_status, changed_by, note, changed_at
        FROM refund_history
        WHERE refundId = ?
        ORDER BY historyId ASC
        """,
        (refund_id,),
    )
    return _rows_to_dicts(cur.fetchall())


def get_refund_quantities(conn, order_id):
    """Return pending and approved refunded quantities for an order."""
    cur = conn.execute(
        """
        SELECT
            COALESCE(SUM(CASE WHEN status = 'pending' THEN quantity ELSE 0 END), 0) AS pending_quantity,
            COALESCE(SUM(CASE WHEN status = 'approved' THEN quantity ELSE 0 END), 0) AS approved_quantity
        FROM refunds
        WHERE orderId = ?
        """,
        (order_id,),
    )
    row = cur.fetchone()
    if row is None:
        return {'pending_quantity': 0, 'approved_quantity': 0}
    return {
        'pending_quantity': int(row['pending_quantity'] or 0),
        'approved_quantity': int(row['approved_quantity'] or 0),
    }


def update_refund_status(conn, refund_id, status, processed_at=None, processed_by=None):
    cur = conn.execute(
        "UPDATE refunds SET status = ?, processed_at = ?, processed_by = ? "
        "WHERE refundId = ?",
        (status, processed_at, processed_by, refund_id),
    )
    return cur.rowcount == 1
