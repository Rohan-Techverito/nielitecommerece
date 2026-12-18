"""Refund business rules and state transitions.

The service owns commit/rollback control so each state-changing operation is
atomic. Repository helpers receive the same caller-owned connection.
"""

from datetime import datetime

try:
    import pytz
    _IST = pytz.timezone('Asia/Kolkata')
except Exception:  # pragma: no cover - fallback when pytz is unavailable
    _IST = None

import refund_repository as repo


PENDING = 'pending'
APPROVED = 'approved'
CANCELLED = 'cancelled'

ORDER_PLACED = 'placed'
ORDER_PARTIALLY_REFUNDED = 'partially_refunded'
ORDER_REFUNDED = 'refunded'


class RefundError(Exception):
    """Base error carrying an HTTP status code for controller mapping."""

    status_code = 400

    def __init__(self, message, status_code=None):
        super().__init__(message)
        self.message = message
        if status_code is not None:
            self.status_code = status_code


class ValidationError(RefundError):
    status_code = 400


class AuthenticationError(RefundError):
    status_code = 401


class AuthorizationError(RefundError):
    status_code = 403


class NotFoundError(RefundError):
    status_code = 404


class ConflictError(RefundError):
    status_code = 409


def now_string():
    if _IST is not None:
        return datetime.now(_IST).strftime('%Y-%m-%d %H:%M:%S')
    return datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')


def _parse_quantity(quantity):
    if quantity is None or isinstance(quantity, bool):
        raise ValidationError("quantity is required and must be a positive integer")
    if isinstance(quantity, int):
        value = quantity
    elif isinstance(quantity, float):
        if not quantity.is_integer():
            raise ValidationError("quantity must be a positive integer")
        value = int(quantity)
    elif isinstance(quantity, str):
        text = quantity.strip()
        if not text.lstrip('+-').isdigit():
            raise ValidationError("quantity must be a positive integer")
        value = int(text)
    else:
        raise ValidationError("quantity must be a positive integer")
    if value <= 0:
        raise ValidationError("quantity must be greater than zero")
    return value


def _compute_amount(total_price, order_quantity, refund_quantity):
    total_price = float(total_price or 0)
    order_quantity = int(order_quantity or 0)
    if order_quantity <= 0:
        return round(total_price, 2)
    return round(total_price * refund_quantity / order_quantity, 2)


def _get_order_or_404(conn, order_id):
    order = repo.fetch_order(conn, order_id)
    if order is None:
        raise NotFoundError("Order not found")
    return order


def _get_refund_or_404(conn, refund_id):
    refund = repo.fetch_refund_for_update(conn, refund_id)
    if refund is None:
        raise NotFoundError("Refund not found")
    return refund


# ---------------------------------------------------------------------------
# Queries
# ---------------------------------------------------------------------------

def get_refund(conn, refund_id):
    refund = repo.fetch_refund(conn, refund_id)
    if refund is None:
        raise NotFoundError("Refund not found")
    refund = dict(refund)
    refund['history'] = repo.list_refund_history(conn, refund_id)
    return refund


def list_refunds_for_user(conn, user_id):
    refunds = repo.list_refunds_for_user(conn, user_id)
    for refund in refunds:
        refund['history'] = repo.list_refund_history(conn, refund['refundId'])
    return refunds


def list_all_refunds(conn):
    refunds = repo.list_all_refunds(conn)
    for refund in refunds:
        refund['history'] = repo.list_refund_history(conn, refund['refundId'])
    return refunds


def list_refund_history(conn, refund_id):
    return repo.list_refund_history(conn, refund_id)


def get_refundable_orders(conn, user_id):
    """Return the user's orders decorated with refundable quantities."""
    orders = repo.fetch_orders_for_user(conn, user_id)
    result = []
    for order in orders:
        quantities = repo.get_refund_quantities(conn, order['orderId'])
        order = dict(order)
        order['pending_quantity'] = quantities['pending_quantity']
        order['approved_quantity'] = quantities['approved_quantity']
        remaining = int(order.get('quantity') or 0) - (
            quantities['pending_quantity'] + quantities['approved_quantity']
        )
        order['refundable_quantity'] = max(remaining, 0)
        order['refundable'] = (
            order['refundable_quantity'] > 0
            and (order.get('payment_status') in ('paid', 'partially_refunded'))
            and order.get('order_status') not in ('cancelled', 'refunded')
        )
        result.append(order)
    return result


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def request_refund(conn, user_id, order_id, quantity, reason=''):
    order = _get_order_or_404(conn, order_id)
    if order['userId'] != user_id:
        raise AuthorizationError("You can only request refunds for your own orders")

    order_status = order.get('order_status') or ORDER_PLACED
    payment_status = order.get('payment_status') or 'unpaid'
    if payment_status not in ('paid', 'partially_refunded'):
        raise ConflictError("Only paid orders can be refunded")
    if order_status == 'cancelled':
        raise ConflictError("Cancelled orders cannot be refunded")
    if order_status == ORDER_REFUNDED or payment_status == ORDER_REFUNDED:
        raise ConflictError("Order has already been fully refunded")

    requested_quantity = _parse_quantity(quantity)
    order_quantity = int(order.get('quantity') or 0)
    if order_quantity <= 0:
        raise ValidationError("Order has no refundable quantity")

    quantities = repo.get_refund_quantities(conn, order_id)
    already_committed = quantities['pending_quantity'] + quantities['approved_quantity']
    remaining = order_quantity - already_committed
    if requested_quantity > remaining:
        raise ValidationError(
            "Requested quantity exceeds refundable quantity (%s remaining)" % max(remaining, 0)
        )

    amount = _compute_amount(order.get('total_price'), order_quantity, requested_quantity)
    reason = '' if reason is None else str(reason).strip()
    timestamp = now_string()

    try:
        refund_id = repo.insert_refund(
            conn,
            order_id=order_id,
            user_id=user_id,
            quantity=requested_quantity,
            amount=amount,
            reason=reason,
            status=PENDING,
            requested_at=timestamp,
        )
        repo.insert_refund_history(
            conn,
            refund_id=refund_id,
            from_status=None,
            to_status=PENDING,
            changed_by=user_id,
            note=reason,
            changed_at=timestamp,
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise

    return get_refund(conn, refund_id)


def approve_refund(conn, refund_id, processed_by):
    refund = _get_refund_or_404(conn, refund_id)
    if refund['status'] != PENDING:
        raise ConflictError("Only pending refunds can be approved")

    order = _get_order_or_404(conn, refund['orderId'])
    timestamp = now_string()

    try:
        repo.update_refund_status(
            conn, refund_id, APPROVED,
            processed_at=timestamp, processed_by=processed_by,
        )
        repo.insert_refund_history(
            conn,
            refund_id=refund_id,
            from_status=PENDING,
            to_status=APPROVED,
            changed_by=processed_by,
            note="Refund approved",
            changed_at=timestamp,
        )

        quantities = repo.get_refund_quantities(conn, order['orderId'])
        order_quantity = int(order.get('quantity') or 0)
        if order_quantity > 0 and quantities['approved_quantity'] >= order_quantity:
            new_order_status = ORDER_REFUNDED
            new_payment_status = ORDER_REFUNDED
        else:
            new_order_status = ORDER_PARTIALLY_REFUNDED
            new_payment_status = ORDER_PARTIALLY_REFUNDED
        repo.update_order_status(
            conn, order['orderId'], new_order_status, new_payment_status
        )

        if int(order.get('stock_deducted') or 0) == 1:
            repo.increment_product_stock(conn, order['productId'], int(refund['quantity']))

        conn.commit()
    except Exception:
        conn.rollback()
        raise

    return get_refund(conn, refund_id)


def cancel_refund(conn, refund_id, actor_user_id, is_admin=False):
    refund = _get_refund_or_404(conn, refund_id)
    if refund['status'] != PENDING:
        raise ConflictError("Only pending refunds can be cancelled")
    if not is_admin and refund['userId'] != actor_user_id:
        raise AuthorizationError("You can only cancel your own refunds")

    timestamp = now_string()
    try:
        repo.update_refund_status(
            conn, refund_id, CANCELLED,
            processed_at=timestamp, processed_by=actor_user_id,
        )
        repo.insert_refund_history(
            conn,
            refund_id=refund_id,
            from_status=PENDING,
            to_status=CANCELLED,
            changed_by=actor_user_id,
            note="Refund cancelled",
            changed_at=timestamp,
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise

    return get_refund(conn, refund_id)
