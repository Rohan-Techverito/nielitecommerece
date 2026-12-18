import os
import sqlite3


def _database_path():
    """Resolve the SQLite database path.

    The Flask app config (when available) takes precedence, followed by the
    DATABASE_PATH environment variable and finally the default database.db.
    """
    try:
        from flask import current_app, has_app_context

        if has_app_context() and current_app.config.get('DATABASE_PATH'):
            return current_app.config['DATABASE_PATH']
    except Exception:
        pass
    return os.environ.get('DATABASE_PATH', 'database.db')


def get_db(path=None):
    """Return a new SQLite connection to the configured database."""
    conn = sqlite3.connect(path or _database_path())
    conn.row_factory = sqlite3.Row
    return conn


def _table_columns(conn, table):
    cur = conn.execute(f"PRAGMA table_info({table})")
    return {row[1] for row in cur.fetchall()}


def _add_column_if_missing(conn, table, column, definition):
    if column not in _table_columns(conn, table):
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


def init_db(path=None):
    """Create the schema and run idempotent migrations."""
    conn = get_db(path)
    try:
        # Core tables. These mirror the schema used by the existing deployment
        # so a fresh database can be initialized in one step.
        conn.execute('''CREATE TABLE IF NOT EXISTS users (
            userId INTEGER PRIMARY KEY,
            password TEXT,
            email TEXT,
            firstName TEXT,
            lastName TEXT,
            address1 TEXT,
            address2 TEXT,
            zipcode TEXT,
            city TEXT,
            state TEXT,
            country TEXT,
            phone TEXT
        )''')

        conn.execute('''CREATE TABLE IF NOT EXISTS categories (
            categoryId INTEGER PRIMARY KEY,
            name TEXT
        )''')

        conn.execute('''CREATE TABLE IF NOT EXISTS products (
            productId INTEGER PRIMARY KEY,
            name TEXT,
            price REAL,
            description TEXT,
            image TEXT,
            stock INTEGER,
            categoryId INTEGER,
            FOREIGN KEY(categoryId) REFERENCES categories(categoryId)
        )''')

        conn.execute('''CREATE TABLE IF NOT EXISTS kart (
            userId INTEGER,
            productId INTEGER,
            FOREIGN KEY(userId) REFERENCES users(userId),
            FOREIGN KEY(productId) REFERENCES products(productId)
        )''')

        conn.execute('''CREATE TABLE IF NOT EXISTS orders (
            orderId INTEGER PRIMARY KEY AUTOINCREMENT,
            userId INTEGER,
            productId INTEGER,
            order_date TEXT,
            FOREIGN KEY(userId) REFERENCES users(userId),
            FOREIGN KEY(productId) REFERENCES products(productId)
        )''')

        # Create allorders table only if it doesn't exist
        conn.execute('''CREATE TABLE IF NOT EXISTS allorders (
            orderId INTEGER PRIMARY KEY AUTOINCREMENT,
            userId INTEGER,
            productId INTEGER,
            quantity INTEGER,
            total_price REAL,
            order_date TEXT,
            FOREIGN KEY(userId) REFERENCES users(userId),
            FOREIGN KEY(productId) REFERENCES products(productId)
        )''')

        # Migrate existing allorders tables without losing rows.
        _add_column_if_missing(conn, 'allorders', 'order_status', "TEXT NOT NULL DEFAULT 'placed'")
        _add_column_if_missing(conn, 'allorders', 'payment_status', "TEXT NOT NULL DEFAULT 'paid'")
        _add_column_if_missing(conn, 'allorders', 'stock_deducted', "INTEGER NOT NULL DEFAULT 0")

        # Create wishlist table only if it doesn't exist
        conn.execute('''CREATE TABLE IF NOT EXISTS wishlist (
            wishlistId INTEGER PRIMARY KEY AUTOINCREMENT,
            userId INTEGER,
            productId INTEGER,
            FOREIGN KEY(userId) REFERENCES users(userId),
            FOREIGN KEY(productId) REFERENCES products(productId)
        )''')

        # Refunds and their audit history.
        conn.execute('''CREATE TABLE IF NOT EXISTS refunds (
            refundId INTEGER PRIMARY KEY AUTOINCREMENT,
            orderId INTEGER NOT NULL,
            userId INTEGER NOT NULL,
            quantity INTEGER NOT NULL,
            amount REAL NOT NULL,
            reason TEXT,
            status TEXT NOT NULL DEFAULT 'pending',
            requested_at TEXT,
            processed_at TEXT,
            processed_by INTEGER,
            FOREIGN KEY(orderId) REFERENCES allorders(orderId),
            FOREIGN KEY(userId) REFERENCES users(userId)
        )''')

        conn.execute('''CREATE TABLE IF NOT EXISTS refund_history (
            historyId INTEGER PRIMARY KEY AUTOINCREMENT,
            refundId INTEGER NOT NULL,
            from_status TEXT,
            to_status TEXT NOT NULL,
            changed_by INTEGER,
            note TEXT,
            changed_at TEXT,
            FOREIGN KEY(refundId) REFERENCES refunds(refundId)
        )''')

        conn.execute('CREATE INDEX IF NOT EXISTS idx_refunds_order ON refunds(orderId)')
        conn.execute('CREATE INDEX IF NOT EXISTS idx_refunds_user ON refunds(userId)')
        conn.execute('CREATE INDEX IF NOT EXISTS idx_refunds_status ON refunds(status)')
        conn.execute('CREATE INDEX IF NOT EXISTS idx_refund_history_refund ON refund_history(refundId)')

        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == '__main__':
    init_db()
    print("Tables created successfully!")
