from flask import *
import sqlite3, hashlib, os
from werkzeug.utils import secure_filename
import requests
from datetime import datetime
import pytz

from database import get_db, init_db
import refund_repository as refund_repo
import refund_service
from refund_service import RefundError, ValidationError

app = Flask(__name__)
app.secret_key = 'your-secret-key-change-this-in-production'  # Change this in production
UPLOAD_FOLDER = 'static/uploads'
ALLOWED_EXTENSIONS = {'jpeg', 'jpg', 'png', 'gif'}
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER

# Ensure upload folder exists
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

# Initialize schema / run migrations at startup
init_db()

# Check if user is admin
def is_admin():
    return 'email' in session and session['email'] == 'admin@nielit.gov.in'

# Home page
@app.route("/")
def root():
    loggedIn, firstName, noOfItems = getLoginDetails()
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute('SELECT productId, name, price, description, image, stock FROM products')
        itemData = cur.fetchall()
        cur.execute('SELECT categoryId, name FROM categories')
        categoryData = cur.fetchall()
    itemData = parse(itemData)   
    return render_template('home.html', itemData=itemData, loggedIn=loggedIn, firstName=firstName, noOfItems=noOfItems, categoryData=categoryData)

# Fetch user details if logged in
def getLoginDetails():
    with get_db() as conn:
        cur = conn.cursor()
        if 'email' not in session:
            loggedIn = False
            firstName = ''
            noOfItems = 0
        else:
            loggedIn = True
            cur.execute("SELECT userId, firstName FROM users WHERE email = ?", (session['email'],))
            result = cur.fetchone()
            if result:
                userId, firstName = result
                cur.execute("SELECT count(productId) FROM kart WHERE userId = ?", (userId,))
                noOfItems = cur.fetchone()[0]
            else:
                loggedIn = False
                firstName = ''
                noOfItems = 0
    return (loggedIn, firstName, noOfItems)

@app.route("/admin")
def admin_dashboard():
    if not is_admin():
        return redirect(url_for('root'))
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute('SELECT * FROM products')
        products = cur.fetchall()
    return render_template("admin.html", products=products)

# Add new product (Admin only)
@app.route("/admin/add", methods=["GET", "POST"])
def add_product():
    if not is_admin():
        return redirect(url_for('root'))

    if request.method == "POST":
        name = request.form['name']
        price = float(request.form['price'])
        description = request.form['description']
        stock = int(request.form['stock'])
        categoryId = int(request.form['category'])

        # Upload image
        image = request.files['image']
        if image and allowed_file(image.filename):
            filename = secure_filename(image.filename)
            image.save(os.path.join(app.config['UPLOAD_FOLDER'], filename))
            imagename = filename
        else:
            imagename = "product-default.png"  # Fallback image

        with get_db() as conn:
            try:
                cur = conn.cursor()
                cur.execute('''INSERT INTO products (name, price, description, image, stock, categoryId) 
                               VALUES (?, ?, ?, ?, ?, ?)''', (name, price, description, imagename, stock, categoryId))
                conn.commit()
            except Exception as e:
                conn.rollback()
                print(f"Error adding product: {e}")

        return redirect(url_for('admin_dashboard'))

    # Fetch categories for dropdown
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute('SELECT categoryId, name FROM categories')
        categories = cur.fetchall()

    return render_template('add_product.html', categories=categories)

# Delete product (Admin only)
@app.route("/admin/delete/<int:productId>")
def delete_product(productId):
    if not is_admin():
        return redirect(url_for('root'))
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("DELETE FROM products WHERE productId = ?", (productId,))
        conn.commit()
    return redirect(url_for('admin_dashboard'))

@app.route("/admin/edit/<int:productId>", methods=["GET", "POST"])
def edit_product(productId):
    if not is_admin():
        return redirect(url_for('root'))

    with get_db() as conn:
        cur = conn.cursor()

        if request.method == "POST":
            name = request.form['name']
            price = float(request.form['price'])
            description = request.form['description']
            stock = int(request.form['stock'])
            categoryId = int(request.form['category'])

            # Handle image update
            image = request.files['image']
            if image and image.filename != "":  # If a new image is uploaded
                filename = secure_filename(image.filename)
                image_path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
                image.save(image_path)

                cur.execute('''UPDATE products 
                               SET name=?, price=?, description=?, image=?, stock=?, categoryId=? 
                               WHERE productId=?''',
                            (name, price, description, filename, stock, categoryId, productId))
            else:
                cur.execute('''UPDATE products 
                               SET name=?, price=?, description=?, stock=?, categoryId=? 
                               WHERE productId=?''',
                            (name, price, description, stock, categoryId, productId))

            conn.commit()
            return redirect(url_for('admin_dashboard'))

        # Fetch product details
        cur.execute("SELECT * FROM products WHERE productId = ?", (productId,))
        product = cur.fetchone()

        # Fetch categories for dropdown
        cur.execute('SELECT categoryId, name FROM categories')
        categories = cur.fetchall()

    return render_template("edit_product.html", product=product, categories=categories)

# Display all items of a category
@app.route("/displayCategory")
def displayCategory():
    loggedIn, firstName, noOfItems = getLoginDetails()
    categoryId = request.args.get("categoryId")
    
    if not categoryId or not categoryId.isdigit():
        return redirect(url_for('root'))
    
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("""SELECT products.productId, products.name, products.price, products.image, categories.name 
                       FROM products, categories 
                       WHERE products.categoryId = categories.categoryId 
                       AND categories.categoryId = ?""", (categoryId,))
        data = cur.fetchall()
    
    if not data:
        return redirect(url_for('root'))
    
    categoryName = data[0][4]
    data = parse(data)
    return render_template('displayCategory.html', data=data, loggedIn=loggedIn, firstName=firstName, noOfItems=noOfItems, categoryName=categoryName)

@app.route("/account/profile")
def profileHome():
    if 'email' not in session:
        return redirect(url_for('root'))
    loggedIn, firstName, noOfItems = getLoginDetails()
    return render_template("profileHome.html", loggedIn=loggedIn, firstName=firstName, noOfItems=noOfItems)

@app.route("/account/profile/edit")
def editProfile():
    if 'email' not in session:
        return redirect(url_for('root'))
    loggedIn, firstName, noOfItems = getLoginDetails()
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT userId, email, firstName, lastName, address1, address2, zipcode, city, state, country, phone FROM users WHERE email = ?", (session['email'],))
        profileData = cur.fetchone()
    return render_template("editProfile.html", profileData=profileData, loggedIn=loggedIn, firstName=firstName, noOfItems=noOfItems)

@app.route("/account/profile/changePassword", methods=["GET", "POST"])
def changePassword():
    if 'email' not in session:
        return redirect(url_for('loginForm'))
    if request.method == "POST":
        oldPassword = request.form['oldpassword']
        oldPassword = hashlib.md5(oldPassword.encode()).hexdigest()
        newPassword = request.form['newpassword']
        newPassword = hashlib.md5(newPassword.encode()).hexdigest()
        with get_db() as conn:
            cur = conn.cursor()
            cur.execute("SELECT userId, password FROM users WHERE email = ?", (session['email'],))
            result = cur.fetchone()
            if result:
                userId, password = result
                if password == oldPassword:
                    try:
                        cur.execute("UPDATE users SET password = ? WHERE userId = ?", (newPassword, userId))
                        conn.commit()
                        msg = "Changed successfully"
                    except:
                        conn.rollback()
                        msg = "Failed"
                else:
                    msg = "Wrong password"
            else:
                msg = "User not found"
        return render_template("changePassword.html", msg=msg)
    else:
        return render_template("changePassword.html")

@app.route("/updateProfile", methods=["GET", "POST"])
def updateProfile():
    if 'email' not in session:
        return redirect(url_for('root'))
    
    if request.method == 'POST':
        email = request.form['email']
        firstName = request.form['firstName']
        lastName = request.form['lastName']
        address1 = request.form['address1']
        address2 = request.form['address2']
        zipcode = request.form['zipcode']
        city = request.form['city']
        state = request.form['state']
        country = request.form['country']
        phone = request.form['phone']
        
        with get_db() as con:
            try:
                cur = con.cursor()
                cur.execute('UPDATE users SET firstName = ?, lastName = ?, address1 = ?, address2 = ?, zipcode = ?, city = ?, state = ?, country = ?, phone = ? WHERE email = ?', 
                           (firstName, lastName, address1, address2, zipcode, city, state, country, phone, session['email']))
                con.commit()
                msg = "Saved Successfully"
            except Exception as e:
                con.rollback()
                msg = "Error occurred"
                print(f"Error updating profile: {e}")
        
        return redirect(url_for('editProfile'))

@app.route("/loginForm")
def loginForm():
    if 'email' in session:
        return redirect(url_for('root'))
    else:
        return render_template('login.html', error='')

@app.route("/login", methods=['POST', 'GET'])
def login():
    if request.method == 'POST':
        email = request.form['email']
        password = request.form['password']
        if is_valid(email, password):
            session['email'] = email
            return redirect(url_for('root'))
        else:
            error = 'Invalid UserId / Password'
            return render_template('login.html', error=error)

@app.route("/productDescription")
def productDescription():
    loggedIn, firstName, noOfItems = getLoginDetails()
    productId = request.args.get('productId')
    
    if not productId or not productId.isdigit():
        return redirect(url_for('root'))
    
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute('SELECT productId, name, price, description, image, stock FROM products WHERE productId = ?', (productId,))
        productData = cur.fetchone()
    
    if not productData:
        return redirect(url_for('root'))
    
    return render_template("productDescription.html", data=productData, loggedIn=loggedIn, firstName=firstName, noOfItems=noOfItems)

@app.route("/addToCart")
def addToCart():
    if 'email' not in session:
        return redirect(url_for('loginForm'))
    else:
        productId = request.args.get('productId')
        if not productId or not productId.isdigit():
            return redirect(url_for('root'))
        
        productId = int(productId)
        with get_db() as conn:
            cur = conn.cursor()
            cur.execute("SELECT userId FROM users WHERE email = ?", (session['email'],))
            result = cur.fetchone()
            if result:
                userId = result[0]
                try:
                    cur.execute("INSERT INTO kart (userId, productId) VALUES (?, ?)", (userId, productId))
                    conn.commit()
                    msg = "Added successfully"
                except:
                    conn.rollback()
                    msg = "Error occurred"
        return redirect(url_for('root'))

@app.route("/cart")
def cart():
    if 'email' not in session:
        return redirect(url_for('loginForm'))
    loggedIn, firstName, noOfItems = getLoginDetails()
    email = session['email']
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT userId FROM users WHERE email = ?", (email,))
        result = cur.fetchone()
        if result:
            userId = result[0]
            cur.execute("SELECT products.productId, products.name, products.price, products.image FROM products, kart WHERE products.productId = kart.productId AND kart.userId = ?", (userId,))
            products = cur.fetchall()
        else:
            products = []
    
    totalPrice = 0
    for row in products:
        totalPrice += row[2]
    return render_template("cart.html", products=products, totalPrice=totalPrice, loggedIn=loggedIn, firstName=firstName, noOfItems=noOfItems)

@app.route("/addToWishlist", methods=["GET", "POST"])
def add_to_wishlist():
    if 'email' not in session:
        return redirect(url_for('loginForm'))

    product_id = request.args.get('productId')
    if not product_id:
        product_id = request.form.get('productId')

    if not product_id or not product_id.isdigit():
        return redirect(url_for('root'))

    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT userId FROM users WHERE email = ?", (session['email'],))
        result = cur.fetchone()
        if result:
            user_id = result[0]
            # Check if product is already in the wishlist
            cur.execute("SELECT * FROM wishlist WHERE userId = ? AND productId = ?", (user_id, product_id))
            if not cur.fetchone():
                cur.execute("INSERT INTO wishlist (userId, productId) VALUES (?, ?)", (user_id, product_id))
                conn.commit()
    
    return redirect(url_for('wishlist'))

@app.route('/removeFromWishlist', methods=['POST'])
def remove_from_wishlist():
    if 'email' not in session:
        return redirect(url_for('loginForm'))

    product_id = request.form.get('productId')
    if not product_id:
        return redirect(url_for('wishlist'))

    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT userId FROM users WHERE email = ?", (session['email'],))
        result = cur.fetchone()
        if result:
            user_id = result[0]
            cur.execute("DELETE FROM wishlist WHERE userId=? AND productId=?", (user_id, product_id))
            conn.commit()

    return redirect(url_for('wishlist'))

@app.route('/wishlist')
def wishlist():
    if 'email' not in session:
        return redirect(url_for('loginForm'))

    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT userId FROM users WHERE email = ?", (session['email'],))
        result = cur.fetchone()
        if result:
            user_id = result[0]
            cur.execute('''SELECT products.productId, products.name, products.price, products.image
                            FROM wishlist
                            JOIN products ON wishlist.productId = products.productId
                            WHERE wishlist.userId = ?''', (user_id,))
            wishlist_items = cur.fetchall()
        else:
            wishlist_items = []

    return render_template('wishlist.html', wishlist_items=wishlist_items)

@app.route("/checkout")
def checkout():
    if 'email' not in session:
        return redirect(url_for('loginForm'))
    loggedIn, firstName, noOfItems = getLoginDetails()
    email = session['email']
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT userId FROM users WHERE email = ?", (email,))
        result = cur.fetchone()
        if result:
            userId = result[0]
            cur.execute("SELECT products.productId, products.name, products.price, products.image FROM products, kart WHERE products.productId = kart.productId AND kart.userId = ?", (userId,))
            products = cur.fetchall()
        else:
            products = []
    
    totalPrice = 0
    for row in products:
        totalPrice += row[2]
    return render_template("checkout.html", products=products, totalPrice=totalPrice, loggedIn=loggedIn, firstName=firstName, noOfItems=noOfItems)

@app.route("/saveorder")
def saveorder():
    if 'email' not in session:
        return redirect(url_for('loginForm'))
    
    email = session['email']
    
    # Get current IST timestamp
    ist = pytz.timezone('Asia/Kolkata')
    order_date = datetime.now(ist).strftime('%Y-%m-%d %H:%M:%S')

    with get_db() as conn:
        cur = conn.cursor()

        # Get user ID
        cur.execute("SELECT userId FROM users WHERE email = ?", (email,))
        result = cur.fetchone()
        if not result:
            return redirect(url_for('root'))
        
        userId = result[0]

        # Fetch products from the user's cart grouped by product
        cart_items = refund_repo.fetch_cart_items(conn, userId)

        # Validate stock for every item before mutating anything
        for item in cart_items:
            quantity = int(item['quantity'])
            stock = item['product_stock']
            if stock is None or int(stock) < quantity:
                conn.rollback()
                return "Insufficient stock for %s" % item['product_name'], 400

        try:
            # Decrement stock atomically for each item
            for item in cart_items:
                quantity = int(item['quantity'])
                if not refund_repo.decrement_product_stock(conn, item['productId'], quantity):
                    conn.rollback()
                    return "Insufficient stock for %s" % item['product_name'], 400

            # Save each cart item as an order with payment and stock metadata
            for item in cart_items:
                refund_repo.insert_order(
                    conn,
                    user_id=userId,
                    product_id=item['productId'],
                    quantity=int(item['quantity']),
                    total_price=item['total_price'],
                    order_date=order_date,
                    order_status='placed',
                    payment_status='paid',
                    stock_deducted=1,
                )

            # Clear the cart
            refund_repo.clear_cart(conn, userId)
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    return render_template("order_confirmation.html", order_date=order_date)

@app.route("/vieworders")
def vieworders():
    if not is_admin():
        return "Access Denied! Only admin can view orders.", 403

    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT allorders.orderId, users.firstName, users.lastName, users.email, 
                   products.name, allorders.quantity, allorders.total_price, allorders.order_date,
                   allorders.order_status, allorders.payment_status,
                   COALESCE((SELECT GROUP_CONCAT(DISTINCT r.status) FROM refunds r
                             WHERE r.orderId = allorders.orderId), 'none') AS refund_status
            FROM allorders
            JOIN users ON allorders.userId = users.userId
            JOIN products ON allorders.productId = products.productId
            ORDER BY allorders.order_date DESC
        """)
        orders = cur.fetchall()

    return render_template("vieworders.html", orders=orders)

@app.route("/account/orders")
def user_orders():
    if 'email' not in session:
        return redirect(url_for('loginForm'))
    
    email = session['email']

    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT userId FROM users WHERE email = ?", (email,))
        result = cur.fetchone()

        if not result:
            return "User not found.", 404

        userId = result[0]

        # Fetch orders for the logged-in user
        cur.execute("""
            SELECT allorders.orderId, products.name, allorders.quantity, allorders.total_price,
                   allorders.order_date, allorders.order_status, allorders.payment_status,
                   COALESCE((SELECT GROUP_CONCAT(DISTINCT r.status) FROM refunds r
                             WHERE r.orderId = allorders.orderId), 'none') AS refund_status
            FROM allorders
            JOIN products ON allorders.productId = products.productId
            WHERE allorders.userId = ?
            ORDER BY allorders.order_date DESC
        """, (userId,))

        orders = cur.fetchall()

    return render_template("user_orders.html", orders=orders)

@app.route("/removeFromCart")
def removeFromCart():
    if 'email' not in session:
        return redirect(url_for('loginForm'))
    
    email = session['email']
    productId = request.args.get('productId')
    
    if not productId or not productId.isdigit():
        return redirect(url_for('root'))
    
    productId = int(productId)
    
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT userId FROM users WHERE email = ?", (email,))
        result = cur.fetchone()
        if result:
            userId = result[0]
            try:
                cur.execute("DELETE FROM kart WHERE userId = ? AND productId = ?", (userId, productId))
                conn.commit()
                msg = "removed successfully"
            except:
                conn.rollback()
                msg = "error occurred"
    
    return redirect(url_for('root'))

@app.route("/logout")
def logout():
    session.pop('email', None)
    return redirect(url_for('root'))


# ---------------------------------------------------------------------------
# Refund helpers and controllers
# ---------------------------------------------------------------------------

def _current_user(conn):
    if 'email' not in session:
        return None
    return refund_repo.fetch_user_by_email(conn, session['email'])


def _refund_payload():
    if request.is_json:
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            data = {}
        return data
    return request.form.to_dict()


def _parse_int_field(value, field_name):
    if value is None or isinstance(value, bool):
        raise ValidationError("%s is required" % field_name)
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            raise ValidationError("%s is required" % field_name)
        try:
            return int(text)
        except ValueError:
            raise ValidationError("%s must be an integer" % field_name)
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValidationError("%s must be an integer" % field_name)


def _api_error(message, status_code):
    return jsonify({'error': message}), status_code


def _form_redirect(endpoint, message=None, error=None):
    params = {}
    if message:
        params['message'] = message
    if error:
        params['error'] = error
    return redirect(url_for(endpoint, **params))


@app.route("/api/refunds", methods=["GET"])
def api_list_refunds():
    conn = get_db()
    try:
        user = _current_user(conn)
        if user is None:
            return _api_error("Authentication required", 401)
        if is_admin():
            refunds = refund_service.list_all_refunds(conn)
        else:
            refunds = refund_service.list_refunds_for_user(conn, user['userId'])
        return jsonify(refunds)
    finally:
        conn.close()


@app.route("/api/orders/<int:orderId>/refunds", methods=["POST"])
def api_request_refund(orderId):
    conn = get_db()
    try:
        user = _current_user(conn)
        if user is None:
            return _api_error("Authentication required", 401)
        payload = _refund_payload()
        try:
            quantity = payload.get('quantity')
            reason = payload.get('reason', '')
            if quantity is None:
                raise ValidationError("quantity is required")
            refund = refund_service.request_refund(
                conn, user['userId'], orderId, quantity, reason
            )
        except RefundError as exc:
            return _api_error(exc.message, exc.status_code)
        return jsonify(refund), 201
    finally:
        conn.close()


@app.route("/api/refunds/<int:refundId>/approve", methods=["POST"])
def api_approve_refund(refundId):
    conn = get_db()
    try:
        admin = _current_user(conn)
        if admin is None:
            return _api_error("Authentication required", 401)
        if not is_admin():
            return _api_error("Admin access required", 403)
        try:
            refund = refund_service.approve_refund(conn, refundId, admin['userId'])
        except RefundError as exc:
            return _api_error(exc.message, exc.status_code)
        return jsonify(refund)
    finally:
        conn.close()


@app.route("/api/refunds/<int:refundId>/cancel", methods=["POST"])
def api_cancel_refund(refundId):
    conn = get_db()
    try:
        user = _current_user(conn)
        if user is None:
            return _api_error("Authentication required", 401)
        try:
            refund = refund_service.cancel_refund(
                conn, refundId, user['userId'], is_admin=is_admin()
            )
        except RefundError as exc:
            return _api_error(exc.message, exc.status_code)
        return jsonify(refund)
    finally:
        conn.close()


@app.route("/account/refunds", methods=["GET"])
def user_refunds():
    if 'email' not in session:
        return redirect(url_for('loginForm'))
    conn = get_db()
    try:
        user = _current_user(conn)
        if user is None:
            return redirect(url_for('root'))
        orders = refund_service.get_refundable_orders(conn, user['userId'])
        refunds = refund_service.list_refunds_for_user(conn, user['userId'])
    finally:
        conn.close()
    return render_template(
        "user_refunds.html",
        orders=orders,
        refunds=refunds,
        message=request.args.get('message', ''),
        error=request.args.get('error', ''),
    )


@app.route("/account/refunds/request", methods=["POST"])
def user_request_refund():
    if 'email' not in session:
        return redirect(url_for('loginForm'))
    conn = get_db()
    try:
        user = _current_user(conn)
        if user is None:
            return redirect(url_for('root'))
        payload = _refund_payload()
        try:
            order_id = _parse_int_field(payload.get('orderId'), 'orderId')
            quantity = payload.get('quantity')
            if quantity is None:
                raise ValidationError("quantity is required")
            reason = payload.get('reason', '')
            refund_service.request_refund(
                conn, user['userId'], order_id, quantity, reason
            )
        except RefundError as exc:
            return _form_redirect('user_refunds', error=exc.message)
    finally:
        conn.close()
    return _form_redirect('user_refunds', message='Refund request submitted')


@app.route("/account/refunds/<int:refundId>/cancel", methods=["POST"])
def user_cancel_refund(refundId):
    if 'email' not in session:
        return redirect(url_for('loginForm'))
    conn = get_db()
    try:
        user = _current_user(conn)
        if user is None:
            return redirect(url_for('root'))
        try:
            refund_service.cancel_refund(
                conn, refundId, user['userId'], is_admin=False
            )
        except RefundError as exc:
            return _form_redirect('user_refunds', error=exc.message)
    finally:
        conn.close()
    return _form_redirect('user_refunds', message='Refund cancelled')


@app.route("/admin/refunds", methods=["GET"])
def admin_refunds():
    if not is_admin():
        return redirect(url_for('root'))
    conn = get_db()
    try:
        refunds = refund_service.list_all_refunds(conn)
    finally:
        conn.close()
    return render_template(
        "admin_refunds.html",
        refunds=refunds,
        message=request.args.get('message', ''),
        error=request.args.get('error', ''),
    )


@app.route("/admin/refunds/<int:refundId>/approve", methods=["POST"])
def admin_approve_refund(refundId):
    if not is_admin():
        return redirect(url_for('root'))
    conn = get_db()
    try:
        admin = _current_user(conn)
        if admin is None:
            return redirect(url_for('root'))
        try:
            refund_service.approve_refund(conn, refundId, admin['userId'])
        except RefundError as exc:
            return _form_redirect('admin_refunds', error=exc.message)
    finally:
        conn.close()
    return _form_redirect('admin_refunds', message='Refund approved')


@app.route("/admin/refunds/<int:refundId>/cancel", methods=["POST"])
def admin_cancel_refund(refundId):
    if not is_admin():
        return redirect(url_for('root'))
    conn = get_db()
    try:
        admin = _current_user(conn)
        if admin is None:
            return redirect(url_for('root'))
        try:
            refund_service.cancel_refund(
                conn, refundId, admin['userId'], is_admin=True
            )
        except RefundError as exc:
            return _form_redirect('admin_refunds', error=exc.message)
    finally:
        conn.close()
    return _form_redirect('admin_refunds', message='Refund cancelled')

def is_valid(email, password):
    with get_db() as con:
        cur = con.cursor()
        cur.execute('SELECT email, password FROM users WHERE email = ?', (email,))
        result = cur.fetchone()
        if result and result[1] == hashlib.md5(password.encode()).hexdigest():
            return True
    return False

@app.route("/register", methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        # Parse form data    
        password = request.form['password']
        email = request.form['email']
        firstName = request.form['firstName']
        lastName = request.form['lastName']
        address1 = request.form['address1']
        address2 = request.form['address2']
        zipcode = request.form['zipcode']
        city = request.form['city']
        state = request.form['state']
        country = request.form['country']
        phone = request.form['phone']

        with get_db() as con:
            try:
                cur = con.cursor()
                cur.execute('INSERT INTO users (password, email, firstName, lastName, address1, address2, zipcode, city, state, country, phone) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)', 
                           (hashlib.md5(password.encode()).hexdigest(), email, firstName, lastName, address1, address2, zipcode, city, state, country, phone))
                con.commit()
                msg = "Registered Successfully"
            except Exception as e:
                con.rollback()
                msg = "Error occurred"
                print(f"Registration error: {e}")
        
        return render_template("login.html", error=msg)

@app.route("/registerationForm")
def registrationForm():
    return render_template("register.html")

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def parse(data):
    ans = []
    i = 0
    while i < len(data):
        curr = []
        for j in range(7):
            if i >= len(data):
                break
            curr.append(data[i])
            i += 1
        ans.append(curr)
    return ans

if __name__ == '__main__':
    app.run(debug=True)
