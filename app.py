from flask import Flask, render_template, request, jsonify, redirect, url_for, flash
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
import pandas as pd
import sqlite3
import os

app = Flask(__name__)

# Use environment variable for SECRET_KEY in production
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'dev-secret-key-change-in-production')

# Configure Flask-Login
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'

# Handle unauthorized requests for API endpoints
@login_manager.unauthorized_handler
def unauthorized():
    if request.path.startswith('/api/'):
        return jsonify({"error": "Authentication required"}), 401
    return redirect(url_for('login'))

# --- User Management ---
class User(UserMixin):
    def __init__(self, id, username, password):
        self.id = id
        self.username = username
        self.password = password

    @staticmethod
    def get(user_id):
        conn = get_db_connection()
        user_data = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        conn.close()
        if user_data:
            return User(user_data['id'], user_data['username'], user_data['password'])
        return None

    @staticmethod
    def find_by_username(username):
        conn = get_db_connection()
        user_data = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        conn.close()
        if user_data:
            return User(user_data['id'], user_data['username'], user_data['password'])
        return None

@login_manager.user_loader
def load_user(user_id):
    return User.get(user_id)

def get_db_connection():
    conn = sqlite3.connect('users.db')
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db_connection()
    conn.execute('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL
        )
    ''')
    conn.commit()
    conn.close()

# Initialize the database when the app starts
init_db()

# --- Job Data Loading ---
try:
    # Read CSV with different parameters to handle formatting issues
    jobs_df = pd.read_csv('jobs.csv', skipinitialspace=True, encoding='utf-8')
    
    # Strip ALL whitespace from column names
    jobs_df.columns = jobs_df.columns.str.strip()
    
    # Also strip whitespace from all string values
    for col in jobs_df.columns:
        if jobs_df[col].dtype == 'object':
            jobs_df[col] = jobs_df[col].str.strip()
    
    print(f"✓ Loaded {len(jobs_df)} jobs from jobs.csv")
    print("✓ Cleaned column names:", jobs_df.columns.tolist())
    if len(jobs_df) > 0:
        print("✓ First row sample:")
        print(jobs_df.head(1).to_dict('records'))
    else:
        print("⚠ WARNING: CSV file is empty!")
except FileNotFoundError:
    print("❌ Error: jobs.csv not found. Please make sure it's in the same directory as app.py")
    jobs_df = pd.DataFrame()
except Exception as e:
    print(f"❌ Error loading CSV: {e}")
    jobs_df = pd.DataFrame()

# --- Routes ---

@app.route('/')
@login_required  # Requires user to be logged in to view the dashboard
def index():
    return render_template('index.html', username=current_user.username)

@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('index'))

    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        user = User.find_by_username(username)

        if user and user.password == password:  # In a real app, use hashed passwords!
            login_user(user)
            flash('Logged in successfully.', 'success')
            next_page = request.args.get('next')
            return redirect(next_page or url_for('index'))
        else:
            flash('Invalid username or password.', 'danger')
    return render_template('login.html')

@app.route('/signup', methods=['GET', 'POST'])
def signup():
    if current_user.is_authenticated:
        return redirect(url_for('index'))

    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']

        conn = get_db_connection()
        existing_user = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()

        if existing_user:
            flash('Username already exists. Please choose a different one.', 'danger')
        else:
            try:
                # In a real app, hash the password before storing!
                conn.execute("INSERT INTO users (username, password) VALUES (?, ?)", (username, password))
                conn.commit()
                flash('Account created successfully! Please log in.', 'success')
                conn.close()
                return redirect(url_for('login'))
            except sqlite3.Error as e:
                flash(f'An error occurred during signup: {e}', 'danger')
        conn.close()
    return render_template('signup.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    flash('You have been logged out.', 'info')
    return redirect(url_for('login'))

# Debug route to check CSV columns
@app.route('/api/debug/columns')
@login_required
def debug_columns():
    if jobs_df.empty:
        return jsonify({
            "error": "CSV is empty or not loaded",
            "columns": [],
            "row_count": 0
        })
    return jsonify({
        "columns": jobs_df.columns.tolist(),
        "row_count": len(jobs_df),
        "sample_row": jobs_df.head(1).to_dict('records')[0] if len(jobs_df) > 0 else {}
    })

# Route to fix and save corrected CSV
@app.route('/api/debug/fix-csv')
@login_required
def fix_csv():
    try:
        # Read the original CSV
        df = pd.read_csv('jobs.csv', skipinitialspace=True, encoding='utf-8')
        
        # Strip whitespace from columns and values
        df.columns = df.columns.str.strip()
        for col in df.columns:
            if df[col].dtype == 'object':
                df[col] = df[col].str.strip()
        
        # Save corrected CSV
        df.to_csv('jobs_fixed.csv', index=False)
        
        return jsonify({
            "success": True,
            "message": "Fixed CSV saved as jobs_fixed.csv",
            "columns": df.columns.tolist()
        })
    except Exception as e:
        return jsonify({
            "success": False,
            "error": str(e)
        })

@app.route('/api/jobs', methods=['GET'])
@login_required  # Protect API endpoint
def get_jobs():
    if jobs_df.empty:
        return jsonify({"error": "Job data not loaded. Check if jobs.csv exists."}), 500
    
    # Get filter parameters from the request
    job_title_filter = request.args.get('job_title', '').lower()
    location_filter = request.args.get('location', '').lower()
    experience_filter = request.args.get('experience', '').lower()
    salary_min_filter = request.args.get('salary_min', type=int)
    salary_max_filter = request.args.get('salary_max', type=int)
    employment_type_filter = request.args.get('employment_type', '').lower()
    company_name_filter = request.args.get('company', '').lower()
    
    filtered_jobs = jobs_df.copy()
    
    # Apply filters based on actual column names from your CSV
    if job_title_filter:
        filtered_jobs = filtered_jobs[filtered_jobs['job_title'].str.lower().str.contains(job_title_filter, na=False)]
    
    if location_filter:
        filtered_jobs = filtered_jobs[filtered_jobs['company_location'].str.lower().str.contains(location_filter, na=False)]
    
    if experience_filter:
        filtered_jobs = filtered_jobs[filtered_jobs['experience_level'].str.lower().str.contains(experience_filter, na=False)]
    
    if company_name_filter:
        filtered_jobs = filtered_jobs[filtered_jobs['company_name'].str.lower().str.contains(company_name_filter, na=False)]
    
    if employment_type_filter:
        filtered_jobs = filtered_jobs[filtered_jobs['employment_type'].str.lower() == employment_type_filter]
    
    # Salary filtering - convert salary to USD equivalent for comparison
    if salary_min_filter is not None or salary_max_filter is not None:
        # For now, just filter on salary_usd column
        filtered_jobs['salary_numeric'] = pd.to_numeric(filtered_jobs['salary_usd'], errors='coerce')
        
        if salary_min_filter is not None:
            filtered_jobs = filtered_jobs[filtered_jobs['salary_numeric'] >= salary_min_filter]
        
        if salary_max_filter is not None:
            filtered_jobs = filtered_jobs[filtered_jobs['salary_numeric'] <= salary_max_filter]
        
        filtered_jobs = filtered_jobs.drop(columns=['salary_numeric'])
    
    # Replace NaN and empty values
    filtered_jobs = filtered_jobs.fillna('')
    
    # Convert DataFrame to a list of dictionaries for JSON response
    return jsonify(filtered_jobs.to_dict(orient='records'))

if __name__ == '__main__':
    app.run(debug=True)

# Export the app for Vercel
# Vercel will use this
def handler(request):
    return app(request)