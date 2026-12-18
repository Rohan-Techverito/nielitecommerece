# Flask E-Commerce

A simple e-commerce website built using the Flask framework in Python. The application allows users to sign up, log in, and shop seamlessly. The platform is hosted on [Glitch](https://glitch.com), *Note: now it is hosted on render.com* making it accessible online.

## Features
- User authentication (Signup/Login)
- Browse and purchase products
- Admin panel for managing products and users
- SQLite database for storing user and product details
- Future improvement: Payment gateway integration using Instamojo

## Live Demo
Try out the application here: [NIELIT E-Commerce](https://nielitecommerece.onrender.com/)

## Admin Credentials
Use the following credentials to log in as an admin:

- **Admin Email**: `admin@nielit.gov.in`
- **Admin Password**: `admin@nielit.gov.in`

## Prerequisites
Ensure you have the following installed on your system before running the application:

- Python 3.6.4 or later
- pip 9.0.1 or later
- Flask `0.12.2`
- SQLite
- Other dependencies listed in `requirements.txt`

## Installation & Setup
Follow these steps to set up the project locally:

1. Clone the repository:
   ```sh
   git clone https://github.com/lovnishverma/nielitecommerece.git
   cd nielitecommerece
   ```
2. Create a virtual environment and activate it:
   ```sh
   python -m venv venv
   source venv/bin/activate  # On macOS/Linux
   venv\Scripts\activate  # On Windows
   ```
3. Install dependencies:
   ```sh
   pip install -r requirements.txt
   ```
4. Run the Flask application:
   ```sh
   python app.py
   ```
5. Open your browser and go to `http://127.0.0.1:5000/` to access the application.

## Database Initialization

Database access is centralized in `database.py`:

- `get_db()` opens a SQLite connection using Flask's `DATABASE_PATH` config, then the `DATABASE_PATH` environment variable, and finally `database.db`.
- `init_db()` creates all tables and runs idempotent migrations. It adds `order_status`, `payment_status`, and `stock_deducted` to `allorders` when missing, and creates the `refunds` and `refund_history` tables with their indexes. Existing rows are preserved.

`app.py` calls `init_db()` at startup. To initialize or migrate the database manually:

```sh
python database.py
```

To use a different database file:

```sh
DATABASE_PATH=/path/to/app.db python app.py
```

## Refund System

### Schema

`refunds` columns: `refundId`, `orderId`, `userId`, `quantity`, `amount`, `reason`, `status`, `requested_at`, `processed_at`, `processed_by`.

`refund_history` columns: `historyId`, `refundId`, `from_status`, `to_status`, `changed_by`, `note`, `changed_at`.

Order and payment states stored on `allorders`:

- `order_status`: `placed`, or `partially_refunded` / `refunded` after refund approval. Cancelled orders are rejected for refunds.
- `payment_status`: `paid`, `unpaid`, or `partially_refunded` / `refunded` after refund approval.
- `stock_deducted`: `1` when checkout decremented product stock, otherwise `0`. Stock is restored on approval only when this is `1`.

### Refund lifecycle

Refund statuses are `pending`, `approved`, and `cancelled`.

- New refunds start as `pending` and receive a history row from `new` to `pending`.
- Only admins can approve a `pending` refund. Approval records `processed_at` / `processed_by`, adds a `pending` to `approved` history row, updates the order to `partially_refunded` or `refunded` (both order and payment status), and restores product stock by the refunded quantity when `stock_deducted` is `1`.
- The owner of a refund or an admin can cancel a `pending` refund. Cancellation records a `pending` to `cancelled` history row and leaves order, payment, and stock unchanged.
- Non-pending refunds cannot be approved or cancelled (409 Conflict).

### Validation and authorization

- Only the order owner can request a refund (403 otherwise).
- The order must exist (404), belong to the requester, be paid, not be cancelled, and not be fully refunded (409 otherwise).
- Quantity must be a positive integer that does not exceed the order quantity minus pending and approved refund quantities (400 otherwise).
- Refund amount is calculated from the order line total: `round(total_price * refund_quantity / order_quantity, 2)`.
- Checkout (`/saveorder`) validates stock before inserting any order, decrements stock, inserts orders as `order_status='placed'`, `payment_status='paid'`, `stock_deducted=1`, and clears the cart only on success. Insufficient stock returns 400 with no order, stock, or cart changes.
- Sessions use the existing login flow. The admin account is configured by the existing admin email check (`admin@nielit.gov.in`).

### JSON API endpoints

| Method | Path | Auth | Request fields | Success |
| --- | --- | --- | --- | --- |
| GET | `/api/refunds` | Logged-in user (own refunds) or admin (all refunds) | none | `200` JSON array of refunds with `history` |
| POST | `/api/orders/<orderId>/refunds` | Logged-in owner of the order | JSON/form: `quantity` (required), `reason` | `201` refund object with `history` |
| POST | `/api/refunds/<refundId>/approve` | Admin only | none | `200` updated refund object with `history` |
| POST | `/api/refunds/<refundId>/cancel` | Refund owner or admin | none | `200` updated refund object with `history` |

Example request:

```sh
curl -X POST http://127.0.0.1:5000/api/orders/1/refunds \
  -H 'Content-Type: application/json' \
  -d '{"quantity": 1, "reason": "Damaged item"}'
```

Example response (abridged):

```json
{
  "refundId": 1,
  "orderId": 1,
  "userId": 2,
  "quantity": 1,
  "amount": 25.0,
  "reason": "Damaged item",
  "status": "pending",
  "requested_at": "2026-01-01 10:00:00",
  "processed_at": null,
  "processed_by": null,
  "history": [
    {
      "historyId": 1,
      "refundId": 1,
      "from_status": null,
      "to_status": "pending",
      "changed_by": 2,
      "note": "Damaged item",
      "changed_at": "2026-01-01 10:00:00"
    }
  ]
}
```

Error responses are JSON objects with an `error` message and status codes `400` (validation), `401` (unauthenticated), `403` (forbidden/authorization), `404` (unknown order/refund), and `409` (conflicting state such as unpaid, cancelled, fully refunded, or non-pending refund).

### HTML refund routes

| Method | Path | Auth | Purpose |
| --- | --- | --- | --- |
| GET | `/account/refunds` | Logged-in user | Shows refundable orders, refund requests, status, and history |
| POST | `/account/refunds/request` | Logged-in user | Form fields `orderId`, `quantity`, `reason`; redirects to `/account/refunds` |
| POST | `/account/refunds/<refundId>/cancel` | Refund owner | Cancels a pending refund; redirects to `/account/refunds` |
| GET | `/admin/refunds` | Admin | Lists all refunds with customer, order, status, and history |
| POST | `/admin/refunds/<refundId>/approve` | Admin | Approves a pending refund; redirects to `/admin/refunds` |
| POST | `/admin/refunds/<refundId>/cancel` | Admin | Cancels a pending refund; redirects to `/admin/refunds` |

Navigation links appear on the profile page (`/account/profile`) and admin dashboard (`/admin`). Order pages (`/account/orders` and `/vieworders`) show order, payment, and refund statuses.

## Tests and Build Checks

Run the same checks used by CI:

```sh
python -m compileall app.py database.py refund_repository.py refund_service.py
python -m unittest discover -s tests -v
```

The test suite uses an isolated temporary SQLite database via `DATABASE_PATH` and does not modify the repository database.

## Future Improvements
- **Payment Gateway Integration:** Implement Instamojo for secure online payments.
- **Enhanced Admin Dashboard:** More analytics and management features.
- **Better UI/UX:** Improve frontend design for a smoother shopping experience.

## Contributing
Contributions are welcome! Feel free to fork this repository, make enhancements, and submit a pull request.

## License
This project is licensed under the MIT License.

---
![E-Commerce Preview](https://github.com/user-attachments/assets/5b3fb933-6da3-4c42-bad5-53519dfbda18)

![image](https://github.com/user-attachments/assets/13338c94-ac23-4d09-bf4a-5b8a97b5888d)

![image](https://github.com/user-attachments/assets/a9792fea-adbb-4beb-9dc0-60f7544f21fb)



