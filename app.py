from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify, Response
from pymongo import MongoClient
from pymongo.errors import PyMongoError
from bson import ObjectId
from datetime import datetime, timedelta
from werkzeug.security import generate_password_hash, check_password_hash
import logging
import os
from dotenv import load_dotenv
import firebase_admin
from firebase_admin import credentials, auth
import pytz
import io

# Load environment variables
load_dotenv()

app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'your_secure_secret_key')
app.permanent_session_lifetime = timedelta(minutes=30)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('admin.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# Initialize Firebase Admin SDK
try:
    firebase_cred = credentials.Certificate('rentigoooo-firebase-adminsdk-fbsvc-6b853eda62.json')
    firebase_admin.initialize_app(firebase_cred)
    logger.info("Firebase Admin SDK initialized successfully")
except Exception as e:
    logger.error(f"Failed to initialize Firebase Admin SDK: {str(e)}")
    raise

# Connect to MongoDB
MONGO_URI = "mongodb+srv://rentigoUser:rentigo115@rentigocluster.pl9ppid.mongodb.net/?retryWrites=true&w=majority&appName=RentigoCluster"
try:
    client = MongoClient(MONGO_URI)
    db = client['rentigo']
    cars_collection = db['cars']
    users_collection = db['users']
    bookings_collection = db['Bookings']
    notifications_collection = db['notifications']
    logger.info("Connected to MongoDB successfully")
except Exception as e:
    logger.error(f"Failed to connect to MongoDB: {str(e)}")
    raise

# IST timezone
IST = pytz.timezone('Asia/Kolkata')

# Allowed vehicle types and fuel types
ALLOWED_VEHICLE_TYPES = ['car', 'bike', 'scooty']
ALLOWED_FUEL_TYPES = ['petrol', 'diesel', 'electric']

# Create admin user if not exists
def create_admin_user():
    if not users_collection.find_one({'username': 'admin'}):
        users_collection.insert_one({
            'username': 'admin',
            'password': generate_password_hash('admin123'),
            'role': 'admin',
            'email': 'admin@rentigo.com',
            'created_at': datetime.now(pytz.UTC)
        })
        logger.info("Admin user created")
create_admin_user()

# Session timeout middleware
@app.before_request
def make_session_permanent():
    session.permanent = True
    if 'username' in session:
        last_activity = session.get('last_activity')
        current_time = datetime.now(pytz.UTC).replace(tzinfo=None)
        
        if last_activity:
            if isinstance(last_activity, str):
                last_activity = datetime.fromisoformat(last_activity).replace(tzinfo=None)
            elif isinstance(last_activity, datetime):
                last_activity = last_activity.replace(tzinfo=None)
            else:
                last_activity = current_time
        
            if (current_time - last_activity) > app.permanent_session_lifetime:
                session.clear()
                flash('Your session has expired. Please login again.', 'warning')
                return redirect(url_for('login'))
        
        session['last_activity'] = current_time.isoformat()
    else:
        session['last_activity'] = datetime.now(pytz.UTC).replace(tzinfo=None).isoformat()

# Pass current year and notifications to templates
@app.context_processor
def utility_processor():
    notifications = []
    if 'user_id' in session:
        query = {'read': False, 'user_id': ObjectId(session['user_id'])}
        notifications = list(notifications_collection.find(query).sort('created_at', -1).limit(5))
        logger.info(f"Fetched {len(notifications)} unread notifications for user_id: {session.get('user_id', 'N/A')}")
    else:
        logger.debug("No user_id in session, skipping notification fetch")
    
    return dict(
        current_year=datetime.now(pytz.UTC).year,
        notifications=notifications,
        notification_count=len(notifications)
    )

# Login route
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        user = users_collection.find_one({'username': username})

        if user and check_password_hash(user['password'], password):
            session['user_id'] = str(user['_id'])
            session['username'] = user['username']
            session['role'] = user.get('role', 'user')
            session['firebase_uid'] = user.get('firebase_uid', None)
            session['last_activity'] = datetime.now(pytz.UTC).replace(tzinfo=None).isoformat()
            flash('Login successful!', 'success')
            logger.info(f"User {username} logged in with user_id: {session['user_id']}, firebase_uid: {session.get('firebase_uid', 'N/A')}")
            if session['role'] == 'admin':
                return redirect(url_for('admin_dashboard'))
            return redirect(url_for('view_cars'))
        else:
            flash('Invalid username or password', 'danger')
            logger.warning(f"Failed login attempt for {username}")

    return render_template('login.html')

# Logout route
@app.route('/logout')
def logout():
    session.clear()
    flash('You have been logged out', 'info')
    logger.info("User logged out")
    return redirect(url_for('view_cars'))

# Index route
@app.route('/')
def index():
    return redirect(url_for('view_cars'))

# Admin dashboard
@app.route('/admin')
def admin_dashboard():
    if 'username' not in session or session.get('role') != 'admin':
        flash('You need admin privileges to access this page', 'danger')
        logger.warning("Unauthorized access to admin_dashboard")
        return redirect(url_for('login'))
    
    cars = list(cars_collection.find().sort('created_at', -1))
    cars = [car for car in cars if car.get('car_name') != 'Default Vehicle']
    users = list(users_collection.find().sort('created_at', -1))
    
    bookings = list(bookings_collection.find().sort('created_at', -1))
    booking_details = []
    
    for booking in bookings:
        vehicle = cars_collection.find_one({'_id': booking['vehicle_id']})
        firebase_uid = booking.get('firebase_uid')
        user_info = {
            'display_name': 'Unknown',
            'email': 'N/A',
            'phone_number': booking.get('mobile', 'N/A')
        }
        if firebase_uid:
            try:
                firebase_user = auth.get_user(firebase_uid)
                user_info = {
                    'display_name': firebase_user.display_name or 'N/A',
                    'email': firebase_user.email or 'N/A',
                    'phone_number': firebase_user.phone_number or booking.get('mobile', 'N/A')
                }
            except auth.UserNotFoundError:
                logger.warning(f"Firebase user not found for UID: {firebase_uid}")
        
        booking_detail = {
            'booking_id': str(booking['_id']),
            'vehicle_name': vehicle['car_name'] if vehicle else 'N/A',
            'vehicle_type': vehicle['car_type'] if vehicle else 'N/A',
            'vehicle_brand': vehicle['brand'] if vehicle else 'N/A',
            'vehicle_model': vehicle['model'] if vehicle else 'N/A',
            'vehicle_id': str(booking['vehicle_id']),
            'user_name': user_info['display_name'],
            'user_email': user_info['email'],
            'user_phone': user_info['phone_number'],
            'user_id': str(booking['user_id']) if 'user_id' in booking else 'N/A',
            'start_date': booking['start_date'].strftime('%d-%m-%Y %H:%M:%S') if booking.get('start_date') else 'N/A',
            'end_date': booking['end_date'].strftime('%d-%m-%Y %H:%M:%S') if booking.get('end_date') else 'N/A',
            'location': booking.get('location', 'N/A'),
            'location_address': booking.get('location_address', 'N/A'),
            'showroom': booking.get('showroom', 'N/A'),
            'total_price': booking.get('total_price', 0),
            'status': booking.get('status', 'N/A'),
            'payment_status': booking.get('payment_status', 'N/A'),
            'booking_notes': booking.get('booking_notes', 'N/A'),
            'razorpay_order_id': booking.get('razorpay_order_id', 'N/A'),
            'razorpay_payment_id': booking.get('razorpay_payment_id', 'N/A'),
            'created_at': booking['created_at'].strftime('%d-%m-%Y %H:%M:%S') if booking.get('created_at') else 'N/A'
        }
        booking_details.append(booking_detail)
    
    total_bookings = len(bookings)
    active_bookings = len([b for b in bookings if b.get('status') == 'confirmed'])
    cancelled_bookings = len([b for b in bookings if b.get('status') == 'cancelled'])
    total_vehicles = len(cars)
    total_users = users_collection.count_documents({})

    logger.info(f"Admin dashboard loaded with {len(booking_details)} bookings")
    return render_template('admin_dashboard.html',
                         cars=cars,
                         users=users,
                         bookings=booking_details,
                         total_bookings=total_bookings,
                         active_bookings=active_bookings,
                         cancelled_bookings=cancelled_bookings,
                         total_vehicles=total_vehicles,
                         total_users=total_users)

# Add vehicle (admin only)
@app.route('/add_car', methods=['GET', 'POST'])
def add_car():
    if 'username' not in session or session.get('role') != 'admin':
        flash('You need admin privileges to add vehicles', 'danger')
        logger.warning("Unauthorized access to add_car")
        return redirect(url_for('login'))

    if request.method == 'POST':
        try:
            car_type = request.form.get('car_type', '').lower()
            fuel_type = request.form.get('fuel_type', '').lower()
            if car_type not in ALLOWED_VEHICLE_TYPES:
                flash(f'Invalid vehicle type. Must be one of {", ".join(ALLOWED_VEHICLE_TYPES)}.', 'danger')
                logger.warning(f"Invalid vehicle type: {car_type}")
                return redirect(url_for('add_car'))
            if fuel_type not in ALLOWED_FUEL_TYPES:
                flash(f'Invalid fuel type. Must be one of {", ".join(ALLOWED_FUEL_TYPES)}.', 'danger')
                logger.warning(f"Invalid fuel type: {fuel_type}")
                return redirect(url_for('add_car'))

            car_data = {
                'car_name': request.form.get('car_name', '').strip(),
                'brand': request.form.get('brand', '').strip(),
                'model': request.form.get('model', '').strip(),
                'car_type': car_type,
                'fuel_type': fuel_type,
                'description': request.form.get('description', '').strip(),
                'location': request.form.get('location', '').strip(),
                'features': request.form.getlist('features'),
                'available': request.form.get('available', 'off') == 'on',
                'created_at': datetime.now(pytz.UTC),
                'created_by': session['username']
            }

            required_fields = ['car_name', 'brand', 'model', 'location']
            for field in required_fields:
                if not car_data[field]:
                    flash(f'{field.replace("_", " ").title()} is required.', 'danger')
                    logger.warning(f"Missing required field: {field}")
                    return redirect(url_for('add_car'))

            try:
                car_data['year'] = int(request.form.get('year', 0))
                car_data['mileage'] = float(request.form.get('mileage', 0))
                car_data['seating_capacity'] = int(request.form.get('seating_capacity', 0))
                car_data['price_per_day'] = float(request.form.get('price_per_day', 0))
            except ValueError as e:
                flash('Invalid numeric input (year, mileage, seating capacity, or price per day must be numbers).', 'danger')
                logger.error(f"ValueError in numeric fields: {str(e)}")
                return redirect(url_for('add_car'))

            current_year = datetime.now(pytz.UTC).year
            if not (1900 <= car_data['year'] <= current_year):
                flash(f'Year must be between 1900 and {current_year}.', 'danger')
                logger.warning(f"Invalid year: {car_data['year']}")
                return redirect(url_for('add_car'))

            image_data = None
            if 'image' in request.files and request.files['image'].filename:
                image_file = request.files['image']
                try:
                    image_data = image_file.read()
                    car_data['image_mime_type'] = image_file.mimetype
                    logger.info(f"Image read: {image_file.filename}, size: {len(image_data)} bytes")
                except Exception as e:
                    flash('Failed to process image.', 'danger')
                    logger.error(f"Image processing error: {str(e)}")
                    return redirect(url_for('add_car'))
            car_data['image_data'] = image_data

            try:
                car_id = cars_collection.insert_one(car_data).inserted_id
                logger.info(f"Vehicle {car_data['car_name']} added with ID: {car_id}")
            except PyMongoError as e:
                flash('Failed to add vehicle due to database error.', 'danger')
                logger.error(f"MongoDB error during insertion: {str(e)}")
                return redirect(url_for('add_car'))

            try:
                # Notify all non-admin MongoDB users
                mongo_users = users_collection.find({'role': {'$ne': 'admin'}})
                for user in mongo_users:
                    notification = {
                        'user_id': user['_id'],
                        'firebase_uid': user.get('firebase_uid', None),
                        'action': 'add_vehicle',
                        'message': f"A new vehicle, {car_data['car_name']}, has been added to our fleet in {car_data['location']} on {datetime.now(IST).strftime('%d-%m-%Y at %H:%M:%S')}.",
                        'timestamp': datetime.now(IST),
                        'read': False,
                        'additional_data': {
                            'car_name': car_data['car_name'],
                            'car_id': str(car_id),
                            'location': car_data['location']
                        },
                        'created_at': datetime.now(pytz.UTC)
                    }
                    notifications_collection.insert_one(notification)
                    logger.info(f"Notification created for user_id: {user['_id']}, firebase_uid: {user.get('firebase_uid', 'N/A')}: add_vehicle")

                # Notify the admin
                admin = users_collection.find_one({'username': 'admin'})
                if admin:
                    admin_notification = {
                        'user_id': admin['_id'],
                        'firebase_uid': admin.get('firebase_uid', None),
                        'action': 'vehicle_added',
                        'message': f"You added a new vehicle, {car_data['car_name']}, to the fleet on {datetime.now(IST).strftime('%d-%m-%Y at %H:%M:%S')}.",
                        'timestamp': datetime.now(IST),
                        'read': False,
                        'additional_data': {
                            'car_id': str(car_id),
                            'car_name': car_data['car_name']
                        },
                        'created_at': datetime.now(pytz.UTC)
                    }
                    notifications_collection.insert_one(admin_notification)
                    logger.info(f"Notification created for admin user_id: {admin['_id']}: vehicle_added")
            except Exception as e:
                logger.error(f"Error creating notifications: {str(e)}")
                flash('Vehicle added, but failed to notify users.', 'warning')

            flash('Vehicle added successfully!', 'success')
            return redirect(url_for('admin_dashboard'))

        except Exception as e:
            flash('An unexpected error occurred while adding the vehicle.', 'danger')
            logger.error(f"Unexpected error in add_car: {str(e)}")
            return redirect(url_for('add_car'))

    return render_template('add_car.html')

# Edit vehicle
@app.route('/edit_car/<car_id>', methods=['GET', 'POST'])
def edit_car(car_id):
    if 'username' not in session or session.get('role') != 'admin':
        flash('You need admin privileges to edit vehicles', 'danger')
        logger.warning("Unauthorized access to edit_car")
        return redirect(url_for('login'))

    car = cars_collection.find_one({'_id': ObjectId(car_id)})
    if not car:
        flash('Vehicle not found', 'danger')
        logger.warning(f"Vehicle not found: {car_id}")
        return redirect(url_for('admin_dashboard'))

    if request.method == 'POST':
        try:
            car_type = request.form.get('car_type', '').lower()
            fuel_type = request.form.get('fuel_type', '').lower()
            if car_type not in ALLOWED_VEHICLE_TYPES:
                flash(f'Invalid vehicle type. Must be one of {", ".join(ALLOWED_VEHICLE_TYPES)}.', 'danger')
                logger.warning(f"Invalid vehicle type: {car_type}")
                return redirect(url_for('edit_car', car_id=car_id))
            if fuel_type not in ALLOWED_FUEL_TYPES:
                flash(f'Invalid fuel type. Must be one of {", ".join(ALLOWED_FUEL_TYPES)}.', 'danger')
                logger.warning(f"Invalid fuel type: {fuel_type}")
                return redirect(url_for('edit_car', car_id=car_id))

            updated_data = {
                'car_name': request.form.get('car_name', '').strip(),
                'brand': request.form.get('brand', '').strip(),
                'model': request.form.get('model', '').strip(),
                'car_type': car_type,
                'fuel_type': fuel_type,
                'description': request.form.get('description', '').strip(),
                'location': request.form.get('location', '').strip(),
                'features': request.form.getlist('features'),
                'available': request.form.get('available', 'off') == 'on',
                'updated_at': datetime.now(pytz.UTC)
            }

            required_fields = ['car_name', 'brand', 'model', 'location']
            for field in required_fields:
                if not updated_data[field]:
                    flash(f'{field.replace("_", " ").title()} is required.', 'danger')
                    logger.warning(f"Missing required field: {field}")
                    return redirect(url_for('edit_car', car_id=car_id))

            try:
                updated_data['year'] = int(request.form.get('year', 0))
                updated_data['mileage'] = float(request.form.get('mileage', 0))
                updated_data['seating_capacity'] = int(request.form.get('seating_capacity', 0))
                updated_data['price_per_day'] = float(request.form.get('price_per_day', 0))
            except ValueError as e:
                flash('Invalid numeric input (year, mileage, seating capacity, or price per day must be numbers).', 'danger')
                logger.error(f"ValueError in numeric fields: {str(e)}")
                return redirect(url_for('edit_car', car_id=car_id))

            current_year = datetime.now(pytz.UTC).year
            if not (1900 <= updated_data['year'] <= current_year):
                flash(f'Year must be between 1900 and {current_year}.', 'danger')
                logger.warning(f"Invalid year: {updated_data['year']}")
                return redirect(url_for('edit_car', car_id=car_id))

            if 'image' in request.files and request.files['image'].filename:
                image_file = request.files['image']
                try:
                    updated_data['image_data'] = image_file.read()
                    updated_data['image_mime_type'] = image_file.mimetype
                    logger.info(f"Image updated: {image_file.filename}, size: {len(updated_data['image_data'])} bytes")
                except Exception as e:
                    flash('Failed to process image.', 'danger')
                    logger.error(f"Image processing error: {str(e)}")
                    return redirect(url_for('edit_car', car_id=car_id))
            else:
                if 'image_data' in car:
                    updated_data['image_data'] = car['image_data']
                    updated_data['image_mime_type'] = car.get('image_mime_type')

            try:
                cars_collection.update_one(
                    {'_id': ObjectId(car_id)},
                    {'$set': updated_data}
                )
                logger.info(f"Vehicle {car_id} updated")
                flash('Vehicle updated successfully!', 'success')
                return redirect(url_for('admin_dashboard'))
            except PyMongoError as e:
                flash('Failed to update vehicle due to database error.', 'danger')
                logger.error(f"MongoDB error during update: {str(e)}")
                return redirect(url_for('edit_car', car_id=car_id))

        except Exception as e:
            flash('An unexpected error occurred while editing the vehicle.', 'danger')
            logger.error(f"Unexpected error in edit_car: {str(e)}")
            return redirect(url_for('edit_car', car_id=car_id))

    return render_template('edit_car.html', car=car)

# Delete vehicle
@app.route('/delete_car/<car_id>')
def delete_car(car_id):
    if 'username' not in session or session.get('role') != 'admin':
        flash('You need admin privileges to delete vehicles', 'danger')
        logger.warning("Unauthorized access to delete_car")
        return redirect(url_for('login'))

    try:
        active_bookings = bookings_collection.find_one({
            'vehicle_id': ObjectId(car_id),
            'status': 'confirmed'
        })
        if active_bookings:
            flash('Cannot delete vehicle with active bookings', 'danger')
            logger.warning(f"Attempted to delete vehicle {car_id} with active bookings")
            return redirect(url_for('admin_dashboard'))

        cars_collection.delete_one({'_id': ObjectId(car_id)})
        flash('Vehicle deleted successfully', 'success')
        logger.info(f"Vehicle {car_id} deleted")
    except PyMongoError as e:
        logger.error(f"MongoDB error during deletion: {str(e)}")
        flash('Failed to delete vehicle due to database error.', 'danger')
    except Exception as e:
        logger.error(f"Error deleting vehicle: {str(e)}")
        flash('An error occurred while deleting the vehicle', 'danger')
    return redirect(url_for('admin_dashboard'))

# Cancel booking (admin only)
@app.route('/cancel_booking/<booking_id>', methods=['POST'])
def cancel_booking(booking_id):
    if 'username' not in session or session.get('role') != 'admin':
        flash('You need admin privileges to cancel bookings', 'danger')
        logger.warning("Unauthorized access to cancel_booking")
        return redirect(url_for('login'))

    try:
        booking = bookings_collection.find_one({'_id': ObjectId(booking_id)})
        if not booking:
            flash('Booking not found', 'danger')
            logger.warning(f"Booking not found: {booking_id}")
            return redirect(url_for('admin_dashboard'))

        if booking['status'] == 'cancelled':
            flash('Booking is already cancelled', 'warning')
            logger.warning(f"Attempted to cancel already cancelled booking: {booking_id}")
            return redirect(url_for('admin_dashboard'))

        bookings_collection.update_one(
            {'_id': ObjectId(booking_id)},
            {'$set': {
                'status': 'cancelled',
                'updated_at': datetime.now(pytz.UTC)
            }}
        )

        cars_collection.update_one(
            {'_id': booking['vehicle_id']},
            {'$set': {'available': True}}
        )

        user_id = booking.get('user_id')
        vehicle = cars_collection.find_one({'_id': booking['vehicle_id']})
        vehicle_name = vehicle['car_name'] if vehicle else 'Unknown Vehicle'

        # Notify the booking user
        if user_id:
            user = users_collection.find_one({'_id': ObjectId(user_id)})
            if user:
                user_notification = {
                    'user_id': ObjectId(user_id),
                    'firebase_uid': booking.get('firebase_uid'),
                    'action': 'booking_cancelled',
                    'message': f"Your booking for {vehicle_name} has been cancelled by the admin on {datetime.now(IST).strftime('%d-%m-%Y at %H:%M:%S')}.",
                    'timestamp': datetime.now(IST),
                    'read': False,
                    'additional_data': {
                        'booking_id': str(booking_id),
                        'vehicle_name': vehicle_name
                    },
                    'created_at': datetime.now(pytz.UTC)
                }
                notifications_collection.insert_one(user_notification)
                logger.info(f"Notification created for user_id: {user_id}, firebase_uid: {booking.get('firebase_uid', 'N/A')}: booking_cancelled")

        # Notify the admin
        admin = users_collection.find_one({'username': 'admin'})
        if admin:
            admin_notification = {
                'user_id': admin['_id'],
                'firebase_uid': admin.get('firebase_uid', None),
                'action': 'booking_cancelled',
                'message': f"You cancelled a booking for {vehicle_name} (Booking ID: {booking_id}) on {datetime.now(IST).strftime('%d-%m-%Y at %H:%M:%S')}.",
                'timestamp': datetime.now(IST),
                'read': False,
                'additional_data': {
                    'booking_id': str(booking_id),
                    'vehicle_name': vehicle_name
                },
                'created_at': datetime.now(pytz.UTC)
            }
            notifications_collection.insert_one(admin_notification)
            logger.info(f"Notification created for admin user_id: {admin['_id']}: booking_cancelled")

        flash('Booking cancelled successfully', 'success')
        logger.info(f"Booking {booking_id} cancelled by admin")
        return redirect(url_for('admin_dashboard'))
    except PyMongoError as e:
        logger.error(f"MongoDB error during booking cancellation: {str(e)}")
        flash('Failed to cancel booking due to database error.', 'danger')
    except Exception as e:
        logger.error(f"Error cancelling booking: {str(e)}")
        flash('An error occurred while cancelling the booking', 'danger')
    return redirect(url_for('admin_dashboard'))

# Cancel booking (user)
@app.route('/user_cancel_booking/<booking_id>', methods=['POST'])
def user_cancel_booking(booking_id):
    if 'username' not in session or session.get('role') == 'admin':
        flash('You need to be logged in as a user to cancel bookings', 'danger')
        logger.warning("Unauthorized access to user_cancel_booking")
        return redirect(url_for('login'))

    try:
        booking = bookings_collection.find_one({
            '_id': ObjectId(booking_id),
            'user_id': ObjectId(session['user_id'])
        })
        if not booking:
            flash('Booking not found or you are not authorized to cancel it', 'danger')
            logger.warning(f"Booking not found or unauthorized: {booking_id} for user_id: {session['user_id']}")
            return redirect(url_for('user_bookings'))

        if booking['status'] == 'cancelled':
            flash('Booking is already cancelled', 'warning')
            logger.warning(f"Attempted to cancel already cancelled booking: {booking_id}")
            return redirect(url_for('user_bookings'))

        if booking['status'] not in ['pending', 'confirmed']:
            flash('Only pending or confirmed bookings can be cancelled', 'danger')
            logger.warning(f"Attempted to cancel booking with invalid status: {booking_id}, status: {booking['status']}")
            return redirect(url_for('user_bookings'))

        bookings_collection.update_one(
            {'_id': ObjectId(booking_id)},
            {'$set': {
                'status': 'cancelled',
                'updated_at': datetime.now(pytz.UTC)
            }}
        )

        cars_collection.update_one(
            {'_id': booking['vehicle_id']},
            {'$set': {'available': True}}
        )

        vehicle = cars_collection.find_one({'_id': booking['vehicle_id']})
        vehicle_name = vehicle['car_name'] if vehicle else 'Unknown Vehicle'

        # Notify the user
        user_notification = {
            'user_id': ObjectId(session['user_id']),
            'firebase_uid': booking.get('firebase_uid'),
            'action': 'booking_cancelled',
            'message': f"You cancelled your booking for {vehicle_name} on {datetime.now(IST).strftime('%d-%m-%Y at %H:%M:%S')}.",
            'timestamp': datetime.now(IST),
            'read': False,
            'additional_data': {
                'booking_id': str(booking_id),
                'vehicle_name': vehicle_name
            },
            'created_at': datetime.now(pytz.UTC)
        }
        notifications_collection.insert_one(user_notification)
        logger.info(f"Notification created for user_id: {session['user_id']}, firebase_uid: {booking.get('firebase_uid', 'N/A')}: booking_cancelled")

        # Notify the admin
        admin = users_collection.find_one({'username': 'admin'})
        if admin:
            user = users_collection.find_one({'_id': ObjectId(session['user_id'])})
            admin_notification = {
                'user_id': admin['_id'],
                'firebase_uid': admin.get('firebase_uid', None),
                'action': 'booking_cancelled_by_user',
                'message': f"User {user['username']} cancelled their booking for {vehicle_name} (Booking ID: {booking_id}) on {datetime.now(IST).strftime('%d-%m-%Y at %H:%M:%S')}.",
                'timestamp': datetime.now(IST),
                'read': False,
                'additional_data': {
                    'booking_id': str(booking_id),
                    'vehicle_name': vehicle_name,
                    'user_id': str(user['_id']),
                    'username': user['username']
                },
                'created_at': datetime.now(pytz.UTC)
            }
            notifications_collection.insert_one(admin_notification)
            logger.info(f"Notification created for admin user_id: {admin['_id']}: booking_cancelled_by_user")

        flash('Booking cancelled successfully', 'success')
        logger.info(f"Booking {booking_id} cancelled by user {session['user_id']}")
        return redirect(url_for('user_bookings'))
    except PyMongoError as e:
        logger.error(f"MongoDB error during user booking cancellation: {str(e)}")
        flash('Failed to cancel booking due to database error.', 'danger')
    except Exception as e:
        logger.error(f"Error cancelling booking: {str(e)}")
        flash('An error occurred while cancelling the booking', 'danger')
    return redirect(url_for('user_bookings'))

# Mark notification as read
@app.route('/mark_notification_read/<notification_id>', methods=['POST'])
def mark_notification_read(notification_id):
    if 'user_id' not in session:
        return jsonify({'error': 'Unauthorized'}), 401

    try:
        query = {'_id': ObjectId(notification_id), 'user_id': ObjectId(session['user_id'])}
        result = notifications_collection.update_one(
            query,
            {'$set': {'read': True, 'updated_at': datetime.now(pytz.UTC)}}
        )
        if result.modified_count > 0:
            logger.info(f"Notification {notification_id} marked as read for user_id: {session.get('user_id', 'N/A')}")
            return jsonify({'success': True})
        else:
            logger.warning(f"Notification {notification_id} not found or not authorized for user_id: {session.get('user_id', 'N/A')}")
            return jsonify({'error': 'Notification not found or unauthorized'}), 404
    except PyMongoError as e:
        logger.error(f"MongoDB error marking notification read: {str(e)}")
        return jsonify({'error': 'Database error'}), 500
    except Exception as e:
        logger.error(f"Error marking notification read: {str(e)}")
        return jsonify({'error': 'Unexpected error'}), 500

# Clear all notifications
@app.route('/clear_notifications', methods=['POST'])
def clear_notifications():
    if 'user_id' not in session:
        flash('Please login to clear notifications', 'warning')
        logger.warning("Unauthorized access to clear_notifications")
        return redirect(url_for('login'))

    try:
        query = {'user_id': ObjectId(session['user_id'])}
        result = notifications_collection.update_many(
            query,
            {'$set': {'read': True, 'updated_at': datetime.now(pytz.UTC)}}
        )
        logger.info(f"Cleared {result.modified_count} notifications for user_id: {session['user_id']}")
        flash(f'Cleared {result.modified_count} notifications', 'success')
        return redirect(url_for('notifications'))
    except PyMongoError as e:
        logger.error(f"MongoDB error clearing notifications: {str(e)}")
        flash('Failed to clear notifications due to database error', 'danger')
        return redirect(url_for('notifications'))
    except Exception as e:
        logger.error(f"Error clearing notifications: {str(e)}")
        flash('An error occurred while clearing notifications', 'danger')
        return redirect(url_for('notifications'))

# Get all notifications
@app.route('/notifications')
def notifications():
    if 'user_id' not in session:
        flash('Please login to view notifications', 'warning')
        logger.warning("Unauthorized access to notifications")
        return redirect(url_for('login'))

    query = {'user_id': ObjectId(session['user_id'])}
    notifications = list(notifications_collection.find(query).sort('created_at', -1))
    logger.info(f"Loaded {len(notifications)} notifications for user_id: {session.get('user_id', 'N/A')}")
    return render_template('notifications.html', notifications=notifications)

# Booking history
@app.route('/booking_history')
def booking_history():
    if 'username' not in session or session.get('role') != 'admin':
        flash('You need admin privileges to view booking history', 'danger')
        logger.warning("Unauthorized access to booking_history")
        return redirect(url_for('login'))

    bookings = list(bookings_collection.find().sort('created_at', -1))
    booking_details = []
    
    for booking in bookings:
        vehicle = cars_collection.find_one({'_id': booking['vehicle_id']})
        firebase_uid = booking.get('firebase_uid')
        user_info = {
            'display_name': 'Unknown',
            'email': 'N/A',
            'phone_number': booking.get('mobile', 'N/A')
        }
        if firebase_uid:
            try:
                firebase_user = auth.get_user(firebase_uid)
                user_info = {
                    'display_name': firebase_user.display_name or 'N/A',
                    'email': firebase_user.email or 'N/A',
                    'phone_number': firebase_user.phone_number or booking.get('mobile', 'N/A')
                }
            except auth.UserNotFoundError:
                logger.warning(f"Firebase user not found for UID: {firebase_uid}")
        
        booking_detail = {
            'booking_id': str(booking['_id']),
            'vehicle_name': vehicle['car_name'] if vehicle else 'N/A',
            'vehicle_type': vehicle['car_type'] if vehicle else 'N/A',
            'vehicle_brand': vehicle['brand'] if vehicle else 'N/A',
            'vehicle_model': vehicle['model'] if vehicle else 'N/A',
            'vehicle_id': str(booking['vehicle_id']),
            'user_name': user_info['display_name'],
            'user_email': user_info['email'],
            'user_phone': user_info['phone_number'],
            'user_id': str(booking['user_id']) if 'user_id' in booking else 'N/A',
            'start_date': booking['start_date'].strftime('%d-%m-%Y %H:%M:%S') if booking.get('start_date') else 'N/A',
            'end_date': booking['end_date'].strftime('%d-%m-%Y %H:%M:%S') if booking.get('end_date') else 'N/A',
            'location': booking.get('location', 'N/A'),
            'location_address': booking.get('location_address', 'N/A'),
            'showroom': booking.get('showroom', 'N/A'),
            'total_price': booking.get('total_price', 0),
            'status': booking.get('status', 'N/A'),
            'payment_status': booking.get('payment_status', 'N/A'),
            'booking_notes': booking.get('booking_notes', 'N/A'),
            'razorpay_order_id': booking.get('razorpay_order_id', 'N/A'),
            'razorpay_payment_id': booking.get('razorpay_payment_id', 'N/A'),
            'created_at': booking['created_at'].strftime('%d-%m-%Y %H:%M:%S') if booking.get('created_at') else 'N/A'
        }
        booking_details.append(booking_detail)
    
    logger.info(f"Booking history loaded for admin")
    return render_template('admin_dashboard.html', bookings=booking_details)

# User booking history
@app.route('/user_bookings')
def user_bookings():
    if 'username' not in session:
        flash('Please login to view your bookings', 'warning')
        logger.warning("Unauthorized access to user_bookings")
        return redirect(url_for('login'))

    bookings = list(bookings_collection.find({'user_id': ObjectId(session['user_id'])}).sort('created_at', -1))
    booking_details = []
    
    for booking in bookings:
        vehicle = cars_collection.find_one({'_id': booking['vehicle_id']})
        booking_detail = {
            'booking_id': str(booking['_id']),
            'vehicle_name': vehicle['car_name'] if vehicle else 'N/A',
            'vehicle_type': vehicle['car_type'] if vehicle else 'N/A',
            'vehicle_brand': vehicle['brand'] if vehicle else 'N/A',
            'vehicle_model': vehicle['model'] if vehicle else 'N/A',
            'vehicle_id': str(booking['vehicle_id']),
            'start_date': booking['start_date'].strftime('%d-%m-%Y %H:%M:%S') if booking.get('start_date') else 'N/A',
            'end_date': booking['end_date'].strftime('%d-%m-%Y %H:%M:%S') if booking.get('start_date') else 'N/A',
            'location': booking.get('location', 'N/A'),
            'location_address': booking.get('location_address', 'N/A'),
            'showroom': booking.get('showroom', 'N/A'),
            'total_price': booking.get('total_price', 0),
            'status': booking.get('status', 'N/A'),
            'payment_status': booking.get('payment_status', 'N/A'),
            'booking_notes': booking.get('booking_notes', 'N/A'),
            'razorpay_payment_id': booking.get('razorpay_payment_id', 'N/A'),
            'created_at': booking['created_at'].strftime('%d-%m-%Y %H:%M:%S') if booking.get('created_at') else 'N/A'
        }
        booking_details.append(booking_detail)
    
    logger.info(f"User booking history loaded for user {session['username']}")
    return render_template('user_bookings.html', bookings=booking_details)

# User view: Search vehicles
@app.route('/search', methods=['POST'])
def search():
    if 'username' not in session:
        flash('Please login to search for vehicles', 'warning')
        logger.warning("Unauthorized access to search")
        return redirect(url_for('view_cars'))

    try:
        location = request.form.get('location', '').strip()
        vehicle_type = request.form.get('car_type', 'car').lower()

        if not location:
            flash('Please provide a location', 'danger')
            logger.warning("Empty location in search")
            return redirect(url_for('view_cars'))

        if vehicle_type not in ALLOWED_VEHICLE_TYPES:
            flash('Invalid vehicle type. Must be car, bike, or scooty.', 'danger')
            logger.warning(f"Invalid vehicle type: {vehicle_type}")
            return redirect(url_for('view_cars'))

        query = {
            'car_type': vehicle_type,
            'location': {'$regex': f'^{location}$', '$options': 'i'},
            'available': True
        }
        vehicles = list(cars_collection.find(query).sort('created_at', -1))

        if not vehicles:
            flash(f"No {vehicle_type}s available in {location}", 'info')
            logger.info(f"No vehicles found in {location}")

        return render_template('view_cars.html',
                              cars=vehicles,
                              search_params={
                                  'location': location,
                                  'vehicle_type': vehicle_type
                              })
    except Exception as e:
        logger.error(f"Search error: {str(e)}")
        flash('An error occurred during search', 'danger')
        return redirect(url_for('view_cars'))

# User view: View all vehicles
@app.route('/view_cars')
def view_cars():
    cars = list(cars_collection.find().sort('created_at', -1))
    cars = [car for car in cars if car.get('car_name') != 'Default Vehicle']
    logger.info("Loaded view_cars")
    return render_template('view_cars.html', cars=cars)

# Car details
@app.route('/car_details/<car_id>')
def car_details(car_id):
    try:
        car = cars_collection.find_one({'_id': ObjectId(car_id)})
        if not car:
            flash('Vehicle not found', 'danger')
            logger.warning(f"Vehicle not found: {car_id}")
            return redirect(url_for('view_cars'))
        logger.info(f"Loaded car details for {car_id}")
        return render_template('car_details.html', car=car)
    except Exception as e:
        logger.error(f"Error fetching car details: {str(e)}")
        flash('An error occurred while fetching vehicle details', 'danger')
        return redirect(url_for('view_cars'))

# Book a vehicle
@app.route('/book_vehicle/<car_id>', methods=['POST'])
def book_vehicle(car_id):
    if 'username' not in session:
        flash('Please login to book a vehicle', 'warning')
        logger.warning("Unauthorized access to book_vehicle")
        return redirect(url_for('login'))

    car = cars_collection.find_one({'_id': ObjectId(car_id)})
    if not car:
        flash('Vehicle not found', 'danger')
        logger.warning(f"Vehicle not found: {car_id}")
        return redirect(url_for('view_cars'))

    if not car['available']:
        flash('This vehicle is not available for booking', 'danger')
        logger.warning(f"Vehicle {car_id} not available for booking")
        return redirect(url_for('car_details', car_id=car_id))

    try:
        start_date = datetime.strptime(request.form['start_date'], '%Y-%m-%dT%H:%M')
        end_date = datetime.strptime(request.form['end_date'], '%Y-%m-%dT%H:%M')
        location_address = request.form['location_address']
        showroom = request.form['showroom']
        mobile = request.form['mobile']
        booking_notes = request.form['booking_notes']

        if start_date >= end_date:
            flash('End date must be after start date', 'danger')
            logger.warning("Invalid date range for booking")
            return redirect(url_for('car_details', car_id=car_id))

        days = (end_date - start_date).days
        if days <= 0:
            days = 1
        total_price = days * car['price_per_day']

        user = users_collection.find_one({'_id': ObjectId(session['user_id'])})
        firebase_uid = user.get('firebase_uid', None)

        booking_data = {
            'user_id': ObjectId(session['user_id']),
            'firebase_uid': firebase_uid,
            'vehicle_id': ObjectId(car_id),
            'start_date': start_date,
            'end_date': end_date,
            'location': car['location'],
            'location_address': location_address,
            'showroom': showroom,
            'mobile': mobile,
            'total_price': total_price,
            'status': 'pending',
            'payment_status': 'pending',
            'booking_notes': booking_notes,
            'created_at': datetime.now(pytz.UTC)
        }

        booking_id = bookings_collection.insert_one(booking_data).inserted_id
        cars_collection.update_one(
            {'_id': ObjectId(car_id)},
            {'$set': {'available': False}}
        )

        # Notify the booking user
        user_notification = {
            'user_id': ObjectId(session['user_id']),
            'firebase_uid': firebase_uid,
            'action': 'booking_created',
            'message': f"Your booking for {car['car_name']} has been created on {datetime.now(IST).strftime('%d-%m-%Y at %H:%M:%S')}. Awaiting payment.",
            'timestamp': datetime.now(IST),
            'read': False,
            'additional_data': {
                'booking_id': str(booking_id),
                'vehicle_name': car['car_name']
            },
            'created_at': datetime.now(pytz.UTC)
        }
        notifications_collection.insert_one(user_notification)
        logger.info(f"Notification created for user_id: {session['user_id']}, firebase_uid: {firebase_uid or 'N/A'}: booking_created")

        # Notify the admin
        admin = users_collection.find_one({'username': 'admin'})
        if admin and session['user_id'] != str(admin['_id']):
            admin_notification = {
                'user_id': admin['_id'],
                'firebase_uid': admin.get('firebase_uid', None),
                'action': 'new_booking',
                'message': f"A new booking for {car['car_name']} by {user['username']} has been created on {datetime.now(IST).strftime('%d-%m-%Y at %H:%M:%S')}.",
                'timestamp': datetime.now(IST),
                'read': False,
                'additional_data': {
                    'booking_id': str(booking_id),
                    'vehicle_name': car['car_name'],
                    'user_id': str(user['_id']),
                    'username': user['username']
                },
                'created_at': datetime.now(pytz.UTC)
            }
            notifications_collection.insert_one(admin_notification)
            logger.info(f"Notification created for admin user_id: {admin['_id']}: new_booking")

        flash('Vehicle booked successfully! Awaiting payment.', 'success')
        logger.info(f"Booking {booking_id} created for vehicle {car_id}")
        return redirect(url_for('user_bookings'))
    except ValueError as e:
        flash('Invalid date format or input data', 'danger')
        logger.error(f"ValueError in book_vehicle: {str(e)}")
        return redirect(url_for('car_details', car_id=car_id))
    except Exception as e:
        logger.error(f"Error booking vehicle: {str(e)}")
        flash('An error occurred while booking the vehicle', 'danger')
        return redirect(url_for('car_details', car_id=car_id))

# Get vehicle image
@app.route('/get_image/<car_id>')
def get_image(car_id):
    try:
        car = cars_collection.find_one({'_id': ObjectId(car_id)})
        if car and 'image_data' in car and car['image_data']:
            return Response(car['image_data'], mimetype=car.get('image_mime_type', 'image/jpeg'))
        logger.warning(f"No image data for vehicle {car_id}")
        return 'No image found', 404
    except Exception as e:
        logger.error(f"Error fetching image: {str(e)}")
        return 'Error fetching image', 500

if __name__ == '__main__':
    app.run(debug=True)