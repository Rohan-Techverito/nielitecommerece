"""Tests for the refund data model, service rules, and HTTP endpoints."""

import atexit
import hashlib
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

_TMP_DIR = tempfile.mkdtemp(prefix='nielit-refund-tests-')
_DB_PATH = os.path.join(_TMP_DIR, 'test.db')
os.environ['DATABASE_PATH'] = _DB_PATH

atexit.register(lambda: shutil.rmtree(_TMP_DIR, ignore_errors=True))

import database  # noqa: E402
import refund_repository as repo  # noqa: E402
import refund_service  # noqa: E402
import app as app_module  # noqa: E402


def md5(text):
    return hashlib.md5(text.encode()).hexdigest()


class RefundTestCase(unittest.TestCase):
    def setUp(self):
        database.init_db(_DB_PATH)
        conn = database.get_db(_DB_PATH)
        try:
            conn.execute("DELETE FROM refund_history")
            conn.execute("DELETE FROM refunds")
            conn.execute("DELETE FROM allorders")
            conn.execute("DELETE FROM kart")
            conn.execute("DELETE FROM wishlist")
            conn.execute("DELETE FROM products")
            conn.execute("DELETE FROM categories")
            conn.execute("DELETE FROM users")
            conn.execute(
                "INSERT INTO users (userId, password, email, firstName, lastName) "
                "VALUES (?, ?, ?, ?, ?)",
                (1, md5('adminpass'), 'admin@nielit.gov.in', 'Admin', 'User'),
            )
            conn.execute(
                "INSERT INTO users (userId, password, email, firstName, lastName) "
                "VALUES (?, ?, ?, ?, ?)",
                (2, md5('pass1'), 'alice@example.com', 'Alice', 'One'),
            )
            conn.execute(
                "INSERT INTO users (userId, password, email, firstName, lastName) "
                "VALUES (?, ?, ?, ?, ?)",
                (3, md5('pass2'), 'bob@example.com', 'Bob', 'Two'),
            )
            conn.execute(
                "INSERT INTO categories (categoryId, name) VALUES (?, ?)",
                (1, 'General'),
            )
            conn.execute(
                "INSERT INTO products (productId, name, price, description, image, stock, categoryId) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (1, 'Widget', 25.0, 'A widget', 'widget.png', 10, 1),
            )
            conn.execute(
                "INSERT INTO products (productId, name, price, description, image, stock, categoryId) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (2, 'Gadget', 10.0, 'A gadget', 'gadget.png', 5, 1),
            )
            conn.commit()
        finally:
            conn.close()
        self.client = app_module.app.test_client()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def login(self, email):
        with self.client.session_transaction() as sess:
            sess['email'] = email

    def logout(self):
        with self.client.session_transaction() as sess:
            sess.clear()

    def insert_order(self, user_id=2, product_id=1, quantity=2, total_price=50.0,
                     order_status='placed', payment_status='paid', stock_deducted=1):
        conn = database.get_db(_DB_PATH)
        try:
            order_id = repo.insert_order(
                conn, user_id, product_id, quantity, total_price,
                '2026-01-01 10:00:00', order_status, payment_status, stock_deducted,
            )
            conn.commit()
            return order_id
        finally:
            conn.close()

    def get_order(self, order_id):
        conn = database.get_db(_DB_PATH)
        try:
            return repo.fetch_order(conn, order_id)
        finally:
            conn.close()

    def get_product(self, product_id=1):
        conn = database.get_db(_DB_PATH)
        try:
            return repo.fetch_product(conn, product_id)
        finally:
            conn.close()

    def get_refund_row(self, refund_id):
        conn = database.get_db(_DB_PATH)
        try:
            return repo.fetch_refund_for_update(conn, refund_id)
        finally:
            conn.close()

    def get_history(self, refund_id):
        conn = database.get_db(_DB_PATH)
        try:
            return repo.list_refund_history(conn, refund_id)
        finally:
            conn.close()

    def get_refund_row_any(self):
        conn = database.get_db(_DB_PATH)
        try:
            row = conn.execute("SELECT refundId FROM refunds ORDER BY refundId DESC LIMIT 1").fetchone()
            return row['refundId']
        finally:
            conn.close()

    def count_rows(self, table):
        conn = database.get_db(_DB_PATH)
        try:
            return conn.execute("SELECT COUNT(*) FROM %s" % table).fetchone()[0]
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Schema / migration
    # ------------------------------------------------------------------
    def test_init_db_creates_refund_tables_and_order_columns(self):
        path = os.path.join(_TMP_DIR, 'fresh.db')
        database.init_db(path)
        conn = sqlite3.connect(path)
        try:
            tables = {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )}
            self.assertIn('refunds', tables)
            self.assertIn('refund_history', tables)
            columns = {r[1] for r in conn.execute("PRAGMA table_info(allorders)")}
            self.assertIn('order_status', columns)
            self.assertIn('payment_status', columns)
            self.assertIn('stock_deducted', columns)
        finally:
            conn.close()

    def test_init_db_migrates_legacy_allorders_without_data_loss(self):
        path = os.path.join(_TMP_DIR, 'legacy.db')
        if os.path.exists(path):
            os.remove(path)
        conn = sqlite3.connect(path)
        conn.execute(
            """
            CREATE TABLE allorders (
                orderId INTEGER PRIMARY KEY AUTOINCREMENT,
                userId INTEGER,
                productId INTEGER,
                quantity INTEGER,
                total_price REAL,
                order_date TEXT
            )
            """
        )
        conn.execute(
            "INSERT INTO allorders (userId, productId, quantity, total_price, order_date) "
            "VALUES (2, 1, 3, 75.0, '2025-01-01 00:00:00')"
        )
        conn.commit()
        conn.close()

        database.init_db(path)
        database.init_db(path)

        conn = sqlite3.connect(path)
        conn.row_factory = sqlite3.Row
        try:
            row = conn.execute("SELECT * FROM allorders").fetchone()
            self.assertIsNotNone(row)
            self.assertEqual(row['quantity'], 3)
            self.assertEqual(row['order_status'], 'placed')
            self.assertEqual(row['payment_status'], 'paid')
            self.assertEqual(row['stock_deducted'], 0)
            tables = {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )}
            self.assertIn('refunds', tables)
            self.assertIn('refund_history', tables)
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Requesting refunds
    # ------------------------------------------------------------------
    def test_request_refund_success(self):
        order_id = self.insert_order(quantity=4, total_price=100.0)
        self.login('alice@example.com')
        response = self.client.post(
            '/api/orders/%d/refunds' % order_id,
            json={'quantity': 2, 'reason': 'Damaged item'},
        )
        self.assertEqual(response.status_code, 201)
        data = response.get_json()
        self.assertEqual(data['orderId'], order_id)
        self.assertEqual(data['userId'], 2)
        self.assertEqual(data['quantity'], 2)
        self.assertEqual(data['amount'], 50.0)
        self.assertEqual(data['reason'], 'Damaged item')
        self.assertEqual(data['status'], 'pending')
        self.assertTrue(data['requested_at'])
        self.assertEqual(len(data['history']), 1)
        self.assertEqual(data['history'][0]['from_status'], None)
        self.assertEqual(data['history'][0]['to_status'], 'pending')

    def test_request_refund_missing_and_invalid_quantities(self):
        order_id = self.insert_order(quantity=2, total_price=50.0)
        self.login('alice@example.com')
        for payload in ({}, {'quantity': 0}, {'quantity': -1},
                        {'quantity': 'abc'}, {'quantity': 3}):
            response = self.client.post(
                '/api/orders/%d/refunds' % order_id, json=payload
            )
            self.assertEqual(response.status_code, 400, payload)
        self.assertEqual(self.count_rows('refunds'), 0)

    def test_request_refund_non_owner_forbidden(self):
        order_id = self.insert_order(user_id=2, quantity=2, total_price=50.0)
        self.login('bob@example.com')
        response = self.client.post(
            '/api/orders/%d/refunds' % order_id, json={'quantity': 1, 'reason': 'x'}
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.count_rows('refunds'), 0)

    def test_request_refund_unknown_order(self):
        self.login('alice@example.com')
        response = self.client.post(
            '/api/orders/99999/refunds', json={'quantity': 1, 'reason': 'x'}
        )
        self.assertEqual(response.status_code, 404)

    def test_request_refund_unpaid_cancelled_and_refunded_orders_rejected(self):
        self.login('alice@example.com')
        unpaid = self.insert_order(payment_status='unpaid')
        cancelled = self.insert_order(order_status='cancelled', payment_status='paid')
        refunded = self.insert_order(order_status='refunded', payment_status='refunded')
        for order_id in (unpaid, cancelled, refunded):
            response = self.client.post(
                '/api/orders/%d/refunds' % order_id,
                json={'quantity': 1, 'reason': 'x'},
            )
            self.assertEqual(response.status_code, 409, order_id)
        self.assertEqual(self.count_rows('refunds'), 0)

    def test_request_refund_over_refund_including_pending(self):
        order_id = self.insert_order(quantity=3, total_price=75.0)
        self.login('alice@example.com')
        first = self.client.post(
            '/api/orders/%d/refunds' % order_id, json={'quantity': 2, 'reason': 'a'}
        )
        self.assertEqual(first.status_code, 201)
        second = self.client.post(
            '/api/orders/%d/refunds' % order_id, json={'quantity': 2, 'reason': 'b'}
        )
        self.assertEqual(second.status_code, 400)

        # Approve the first refund and verify approved quantity still blocks.
        refund_id = first.get_json()['refundId']
        self.login('admin@nielit.gov.in')
        approved = self.client.post('/api/refunds/%d/approve' % refund_id)
        self.assertEqual(approved.status_code, 200)
        self.login('alice@example.com')
        third = self.client.post(
            '/api/orders/%d/refunds' % order_id, json={'quantity': 2, 'reason': 'c'}
        )
        self.assertEqual(third.status_code, 400)
        fourth = self.client.post(
            '/api/orders/%d/refunds' % order_id, json={'quantity': 1, 'reason': 'c'}
        )
        self.assertEqual(fourth.status_code, 201)

    # ------------------------------------------------------------------
    # Approving refunds
    # ------------------------------------------------------------------
    def test_approve_requires_admin(self):
        order_id = self.insert_order(quantity=2, total_price=50.0)
        self.login('alice@example.com')
        created = self.client.post(
            '/api/orders/%d/refunds' % order_id, json={'quantity': 1, 'reason': 'x'}
        )
        refund_id = created.get_json()['refundId']
        self.login('bob@example.com')
        response = self.client.post('/api/refunds/%d/approve' % refund_id)
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.get_refund_row(refund_id)['status'], 'pending')

    def test_approval_partial_then_full_refund_restores_stock_once_per_approval(self):
        order_id = self.insert_order(quantity=4, total_price=100.0, stock_deducted=1)
        self.login('alice@example.com')
        first = self.client.post(
            '/api/orders/%d/refunds' % order_id, json={'quantity': 2, 'reason': 'part'}
        ).get_json()
        self.login('admin@nielit.gov.in')
        approve_first = self.client.post('/api/refunds/%d/approve' % first['refundId'])
        self.assertEqual(approve_first.status_code, 200)
        data = approve_first.get_json()
        self.assertEqual(data['status'], 'approved')
        self.assertEqual(data['processed_by'], 1)
        self.assertIsNotNone(data['processed_at'])
        self.assertEqual(len(data['history']), 2)
        self.assertEqual(data['history'][1]['from_status'], 'pending')
        self.assertEqual(data['history'][1]['to_status'], 'approved')

        order = self.get_order(order_id)
        self.assertEqual(order['order_status'], 'partially_refunded')
        self.assertEqual(order['payment_status'], 'partially_refunded')
        self.assertEqual(self.get_product(1)['stock'], 12)

        # A second approval on the same refund is rejected.
        again = self.client.post('/api/refunds/%d/approve' % first['refundId'])
        self.assertEqual(again.status_code, 409)

        self.login('alice@example.com')
        second = self.client.post(
            '/api/orders/%d/refunds' % order_id, json={'quantity': 2, 'reason': 'rest'}
        ).get_json()
        self.login('admin@nielit.gov.in')
        approve_second = self.client.post('/api/refunds/%d/approve' % second['refundId'])
        self.assertEqual(approve_second.status_code, 200)
        order = self.get_order(order_id)
        self.assertEqual(order['order_status'], 'refunded')
        self.assertEqual(order['payment_status'], 'refunded')
        self.assertEqual(self.get_product(1)['stock'], 14)

        # Fully refunded order rejects further requests.
        self.login('alice@example.com')
        blocked = self.client.post(
            '/api/orders/%d/refunds' % order_id, json={'quantity': 1, 'reason': 'more'}
        )
        self.assertEqual(blocked.status_code, 409)

    def test_approval_does_not_restore_stock_when_not_deducted(self):
        order_id = self.insert_order(quantity=2, total_price=50.0, stock_deducted=0)
        self.login('alice@example.com')
        refund = self.client.post(
            '/api/orders/%d/refunds' % order_id, json={'quantity': 1, 'reason': 'x'}
        ).get_json()
        self.login('admin@nielit.gov.in')
        response = self.client.post('/api/refunds/%d/approve' % refund['refundId'])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.get_product(1)['stock'], 10)
        order = self.get_order(order_id)
        self.assertEqual(order['order_status'], 'partially_refunded')
        self.assertEqual(order['payment_status'], 'partially_refunded')

    # ------------------------------------------------------------------
    # Cancelling refunds
    # ------------------------------------------------------------------
    def test_owner_can_cancel_pending_refund_without_touching_order_or_stock(self):
        order_id = self.insert_order(quantity=2, total_price=50.0)
        self.login('alice@example.com')
        refund = self.client.post(
            '/api/orders/%d/refunds' % order_id, json={'quantity': 1, 'reason': 'x'}
        ).get_json()
        response = self.client.post('/api/refunds/%d/cancel' % refund['refundId'])
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data['status'], 'cancelled')
        history = self.get_history(refund['refundId'])
        self.assertEqual(len(history), 2)
        self.assertEqual(history[1]['from_status'], 'pending')
        self.assertEqual(history[1]['to_status'], 'cancelled')
        order = self.get_order(order_id)
        self.assertEqual(order['order_status'], 'placed')
        self.assertEqual(order['payment_status'], 'paid')
        self.assertEqual(self.get_product(1)['stock'], 10)

    def test_non_owner_cannot_cancel_refund(self):
        order_id = self.insert_order(user_id=2, quantity=2, total_price=50.0)
        self.login('alice@example.com')
        refund = self.client.post(
            '/api/orders/%d/refunds' % order_id, json={'quantity': 1, 'reason': 'x'}
        ).get_json()
        self.login('bob@example.com')
        response = self.client.post('/api/refunds/%d/cancel' % refund['refundId'])
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.get_refund_row(refund['refundId'])['status'], 'pending')

    def test_admin_can_cancel_refund(self):
        order_id = self.insert_order(user_id=2, quantity=2, total_price=50.0)
        self.login('alice@example.com')
        refund = self.client.post(
            '/api/orders/%d/refunds' % order_id, json={'quantity': 1, 'reason': 'x'}
        ).get_json()
        self.login('admin@nielit.gov.in')
        response = self.client.post('/api/refunds/%d/cancel' % refund['refundId'])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()['status'], 'cancelled')

    def test_cancel_after_approval_or_cancellation_rejected(self):
        order_id = self.insert_order(quantity=2, total_price=50.0)
        self.login('alice@example.com')
        first = self.client.post(
            '/api/orders/%d/refunds' % order_id, json={'quantity': 1, 'reason': 'x'}
        ).get_json()
        second = self.client.post(
            '/api/orders/%d/refunds' % order_id, json={'quantity': 1, 'reason': 'y'}
        ).get_json()

        self.login('admin@nielit.gov.in')
        self.client.post('/api/refunds/%d/approve' % first['refundId'])
        rejected = self.client.post('/api/refunds/%d/cancel' % first['refundId'])
        self.assertEqual(rejected.status_code, 409)

        self.login('alice@example.com')
        self.client.post('/api/refunds/%d/cancel' % second['refundId'])
        rejected_again = self.client.post('/api/refunds/%d/cancel' % second['refundId'])
        self.assertEqual(rejected_again.status_code, 409)

    # ------------------------------------------------------------------
    # Listing / API auth / HTML pages
    # ------------------------------------------------------------------
    def test_listing_is_scoped_for_users_and_global_for_admin(self):
        alice_order = self.insert_order(user_id=2, quantity=2, total_price=50.0)
        bob_order = self.insert_order(user_id=3, quantity=2, total_price=50.0)
        self.login('alice@example.com')
        self.client.post('/api/orders/%d/refunds' % alice_order,
                         json={'quantity': 1, 'reason': 'a'})
        self.login('bob@example.com')
        self.client.post('/api/orders/%d/refunds' % bob_order,
                         json={'quantity': 1, 'reason': 'b'})

        self.login('alice@example.com')
        response = self.client.get('/api/refunds')
        self.assertEqual(response.status_code, 200)
        refunds = response.get_json()
        self.assertEqual(len(refunds), 1)
        self.assertEqual(refunds[0]['userId'], 2)
        self.assertTrue(refunds[0]['history'])

        self.login('admin@nielit.gov.in')
        response = self.client.get('/api/refunds')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.get_json()), 2)

    def test_unauthenticated_requests_return_401(self):
        self.assertEqual(self.client.get('/api/refunds').status_code, 401)
        self.assertEqual(
            self.client.post('/api/orders/1/refunds', json={'quantity': 1}).status_code, 401
        )
        self.assertEqual(self.client.post('/api/refunds/1/approve').status_code, 401)
        self.assertEqual(self.client.post('/api/refunds/1/cancel').status_code, 401)

    def test_unknown_refund_returns_404(self):
        self.login('admin@nielit.gov.in')
        self.assertEqual(self.client.post('/api/refunds/9999/approve').status_code, 404)
        self.assertEqual(self.client.post('/api/refunds/9999/cancel').status_code, 404)

    def test_html_refund_form_flows(self):
        order_id = self.insert_order(quantity=3, total_price=75.0)
        self.login('alice@example.com')
        response = self.client.post(
            '/account/refunds/request',
            data={'orderId': str(order_id), 'quantity': '1', 'reason': 'broken'},
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn('/account/refunds', response.headers['Location'])
        self.assertEqual(self.count_rows('refunds'), 1)

        page = self.client.get('/account/refunds')
        self.assertEqual(page.status_code, 200)
        self.assertIn(b'Refund Requests', page.data)

        refund_id = self.get_refund_row_any()
        self.login('admin@nielit.gov.in')
        approve = self.client.post('/admin/refunds/%d/approve' % refund_id)
        self.assertEqual(approve.status_code, 302)
        self.assertIn('/admin/refunds', approve.headers['Location'])
        self.assertEqual(self.get_refund_row(refund_id)['status'], 'approved')

        admin_page = self.client.get('/admin/refunds')
        self.assertEqual(admin_page.status_code, 200)
        self.assertIn(b'Admin Refunds', admin_page.data)

    def test_html_requires_login_and_redirects(self):
        response = self.client.get('/account/refunds')
        self.assertEqual(response.status_code, 302)
        self.assertIn('/loginForm', response.headers['Location'])

    def test_order_pages_render_status_columns(self):
        order_id = self.insert_order(user_id=2, quantity=2, total_price=50.0)
        self.login('alice@example.com')
        page = self.client.get('/account/orders')
        self.assertEqual(page.status_code, 200)
        self.assertIn(b'Order Status', page.data)
        self.assertIn(b'Payment Status', page.data)

        self.login('admin@nielit.gov.in')
        admin_page = self.client.get('/vieworders')
        self.assertEqual(admin_page.status_code, 200)
        self.assertIn(b'Refund Status', admin_page.data)

    # ------------------------------------------------------------------
    # Checkout integration
    # ------------------------------------------------------------------
    def _add_to_cart(self, user_id, product_id, times=1):
        conn = database.get_db(_DB_PATH)
        try:
            for _ in range(times):
                conn.execute(
                    "INSERT INTO kart (userId, productId) VALUES (?, ?)",
                    (user_id, product_id),
                )
            conn.commit()
        finally:
            conn.close()

    def test_checkout_deducts_stock_and_records_statuses(self):
        self._add_to_cart(2, 1, times=2)
        self.login('alice@example.com')
        response = self.client.get('/saveorder')
        self.assertEqual(response.status_code, 200)

        product = self.get_product(1)
        self.assertEqual(product['stock'], 8)

        conn = database.get_db(_DB_PATH)
        try:
            orders = conn.execute("SELECT * FROM allorders").fetchall()
            self.assertEqual(len(orders), 1)
            order = orders[0]
            self.assertEqual(order['userId'], 2)
            self.assertEqual(order['productId'], 1)
            self.assertEqual(order['quantity'], 2)
            self.assertEqual(order['total_price'], 50.0)
            self.assertEqual(order['order_status'], 'placed')
            self.assertEqual(order['payment_status'], 'paid')
            self.assertEqual(order['stock_deducted'], 1)
            kart_count = conn.execute("SELECT COUNT(*) FROM kart").fetchone()[0]
            self.assertEqual(kart_count, 0)
        finally:
            conn.close()

    def test_checkout_insufficient_stock_rolls_back_everything(self):
        # Product 1 has enough stock, product 2 does not.
        self._add_to_cart(2, 1, times=1)
        self._add_to_cart(2, 2, times=6)
        self.login('alice@example.com')
        response = self.client.get('/saveorder')
        self.assertEqual(response.status_code, 400)

        self.assertEqual(self.count_rows('allorders'), 0)
        self.assertEqual(self.get_product(1)['stock'], 10)
        self.assertEqual(self.get_product(2)['stock'], 5)
        conn = database.get_db(_DB_PATH)
        try:
            kart_count = conn.execute("SELECT COUNT(*) FROM kart").fetchone()[0]
            self.assertEqual(kart_count, 7)
        finally:
            conn.close()


if __name__ == '__main__':
    unittest.main()
