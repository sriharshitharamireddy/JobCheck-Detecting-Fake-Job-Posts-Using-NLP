import pdfkit
import pytesseract
import os
from flask import send_file
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, session
import pickle
import re
import sqlite3
from datetime import datetime
from sklearn.linear_model import LogisticRegression

# Windows configuration for wkhtmltopdf
pdfkit_config = pdfkit.configuration(wkhtmltopdf=r"C:\Program Files\wkhtmltopdf\bin\wkhtmltopdf.exe")

app = Flask(__name__)
app.secret_key = "your_secret_key"
UPLOAD_FOLDER = 'static/uploads'
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER


# -----------------------------
# Load model and vectorizer
# -----------------------------
model = pickle.load(open("model.pkl", "rb"))
vectorizer = pickle.load(open("vectorizer.pkl", "rb"))

# -----------------------------
# Helper functions
# -----------------------------
def clean_text(text):
    text = text.lower()
    text = re.sub(r"http\S+|www\S+|https\S+", '', text)
    text = re.sub(r"[^a-zA-Z\s₹$]", '', text)
    text = re.sub(r'\s+', ' ', text).strip()
    return text

def is_payment_request(text):
    text = text.lower()
    money_pattern = re.compile(r"(fee|charge|pay|payment|processing fee|registration fee|deposit|₹|\$|rs\.|rupees)")
    return bool(money_pattern.search(text))

# -----------------------------
# Database helpers
# -----------------------------
def get_db_connection():
    conn = sqlite3.connect('users.db')
    conn.row_factory = sqlite3.Row
    return conn

# -----------------------------
# Routes
# -----------------------------
@app.route('/')
def home():
    return render_template('login.html')

# -----------------------------
# Register
# -----------------------------
@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form['username']
        email = request.form['email']
        password = request.form['password']
        confirm_password = request.form['confirm_password']

        # Step 1: Check password match
        if password != confirm_password:
            return render_template('register.html', message="❌ Passwords do not match. Please try again.")

        # Step 2: Check if user already exists
        conn = get_db_connection()
        existing_user = conn.execute('SELECT * FROM users WHERE email = ? OR username = ?', 
                                     (email, username)).fetchone()

        if existing_user:
            conn.close()
            return render_template('register.html', message="⚠️ Username or email already registered.")

        # Step 3: Insert new user
        conn.execute('INSERT INTO users (username, email, password, role) VALUES (?, ?, ?, ?)',
                     (username, email, password, 'USER'))
        conn.commit()
        conn.close()

        return render_template('register.html', success="✅ Registration successful! You can now log in.")

    return render_template('register.html')


# -----------------------------
# Login
# -----------------------------
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        email = request.form['email']
        password = request.form['password']

        conn = get_db_connection()
        user = conn.execute(
            'SELECT * FROM users WHERE username = ? AND email = ? AND password = ?',
            (username, email, password)
        ).fetchone()
        conn.close()

        if user:
            session['username'] = user['username']
            session['email'] = user['email']
            session['role'] = user['role']

            if user['role'] == 'ADMIN':
                return redirect(url_for('admin_dashboard'))
            else:
                return redirect(url_for('predict'))
        else:
            return render_template('login.html', message="Invalid credentials — please check username, email, or password.")

    msg = request.args.get('message')
    return render_template('login.html', success=msg)

# -----------------------------
# Logout
# -----------------------------
@app.route('/logout')
def logout():
    session.clear()
    return redirect(url_for('login'))

# -----------------------------
# Prediction page (User)
# -----------------------------
@app.route("/predict", methods=["GET", "POST"])
def predict():
    output = None
    extracted_text = None
    text_to_predict = ""

    if request.method == "POST":
        jobdesc = request.form.get("jobdesc")
        uploaded_file = request.files.get("job_image")

        # Case 1: Image upload
        if uploaded_file and uploaded_file.filename != "":
            import uuid, os
            filename = str(uuid.uuid4()) + "_" + uploaded_file.filename
            img_path = os.path.join("static", filename)
            uploaded_file.save(img_path)

            extracted_text = pytesseract.image_to_string(Image.open(img_path))
            text_to_predict = extracted_text.lower() if extracted_text else ""

        # Case 2: Text input
        elif jobdesc:
            text_to_predict = jobdesc.lower()

        # Check if we have any text to predict
        if text_to_predict:
            # Rule-based filter
            if is_payment_request(text_to_predict):
                output = "❌ FAKE JOB (payment keyword detected)"
            else:
                text_tfidf = vectorizer.transform([text_to_predict])
                prediction = model.predict(text_tfidf)[0]
                prob = model.predict_proba(text_tfidf)[0].max() * 100

                # Adjust if your model outputs strings instead of 0/1
                output = f"{'❌ FAKE JOB' if prediction == 1 else '✅ REAL JOB'} ({prob:.2f}% confidence)"

    return render_template("predict.html", prediction=output, extracted_text=extracted_text)
@app.route('/forgot_password', methods=['GET', 'POST'])
def forgot_password():
    if request.method == 'POST':
        email = request.form['email']

        conn = get_db_connection()
        user = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
        conn.close()

        if user:
            # Email found, redirect to reset password page
            return render_template('reset_password.html', email=email)
        else:
            # Email not found
            return render_template('forgot_password.html', message="Email not found in database")

    return render_template('forgot_password.html')


@app.route('/reset_password', methods=['POST'])
def reset_password():
    email = request.form['email']
    new_password = request.form['new_password']

    conn = get_db_connection()
    conn.execute("UPDATE users SET password = ? WHERE email = ?", (new_password, email))
    conn.commit()
    conn.close()

    return render_template('login.html', message="Password updated successfully! Please log in.")



@app.route('/history')
def history():
    if 'username' not in session:
        return redirect(url_for('login'))

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM history WHERE username = ?", (session['username'],))
    data = cursor.fetchall()
    conn.close()

    return render_template('history.html', history=data)


@app.route('/feedback', methods=['POST'])
def feedback():
    if 'username' not in session:
        return redirect(url_for('login'))

    username = session['username']
    email = session.get('email', 'N/A')
    jobdesc = request.form['jobdesc']
    model_prediction = request.form['model_prediction']
    user_feedback = request.form['user_feedback']
    comment = request.form.get('comment', '')

    conn = get_db_connection()
    conn.execute("""
        INSERT INTO feedback (username, email, jobdesc, model_prediction, user_feedback)
        VALUES (?, ?, ?, ?, ?)
    """, (username, email, jobdesc, model_prediction, f"{user_feedback} - {comment}"))
    conn.commit()
    conn.close()

    return render_template('index.html', prediction=model_prediction, success_msg="Thank you for your feedback! 🙌")


@app.route('/download_pdf')
def download_pdf():
    if 'username' not in session:
        return redirect(url_for('login'))

    # Connect to the database
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM history WHERE username = ?", (session['username'],))
    data = cursor.fetchall()
    conn.close()

    # Render history data into HTML
    html = render_template('pdf_template.html', history=data, username=session['username'])

    # Create a unique filename for the PDF
    filename = f"history_{session['username']}_{datetime.now().strftime('%Y%m%d%H%M%S')}.pdf"
    pdf_path = f"./{filename}"

    # Generate the PDF using wkhtmltopdf
    pdfkit.from_string(html, pdf_path, configuration=pdfkit_config)

    # Send the PDF file to the user for download
    return send_file(pdf_path, as_attachment=True)

# -----------------------------
# Admin Dashboard
# -----------------------------
@app.route('/admin/dashboard')
def admin_dashboard():
    if 'username' not in session or session['role'] != 'ADMIN':
        return redirect(url_for('login'))

    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT COUNT(*) FROM users")
    total_users = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM users WHERE role='ADMIN'")
    total_admins = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM history")
    total_predictions = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM history WHERE prediction LIKE '%FAKE%'")
    fake_detected = cursor.fetchone()[0]
    cursor.execute("SELECT COUNT(*) FROM history WHERE prediction LIKE '%REAL%'")
    real_detected = cursor.fetchone()[0]

    fake_rate = round((fake_detected / total_predictions) * 100, 2) if total_predictions > 0 else 0
    real_rate = round((real_detected / total_predictions) * 100, 2) if total_predictions > 0 else 0

    cursor.execute("SELECT * FROM users")
    users = cursor.fetchall()

    cursor.execute("""
        SELECT username, email, user_feedback, timestamp 
        FROM feedback 
        ORDER BY timestamp DESC
    """)
    feedbacks = cursor.fetchall()

    conn.close()

    # Provide placeholder metrics for charts if you don't have real ones
    accuracy = 80
    precision = 78
    recall = 82
    f1 = 80

    return render_template(
        'admin_dashboard.html',
        total_users=total_users,
        total_admins=total_admins,
        total_predictions=total_predictions,
        fake_detected=fake_detected,
        real_detected=real_detected,
        fake_rate=fake_rate,
        real_rate=real_rate,
        users=users,
        feedbacks=feedbacks,
        accuracy=accuracy,
        precision=precision,
        recall=recall,
        f1=f1
    )

import os
import threading
import pickle
import numpy as np
from scipy import sparse
from sklearn.linear_model import LogisticRegression, SGDClassifier
from sklearn.utils import shuffle
from flask import render_template, redirect, url_for, session
# assume get_db_connection, vectorizer, and model are defined/imported elsewhere in your app

# Simple in-process lock to avoid concurrent retrain calls
RETRAIN_LOCK = threading.Lock()

# Paths
MODEL_PATH = "model.pkl"
VECTORIZER_PATH = "vectorizer.pkl"
# Optional: saved original training data (sparse X and y). If you don't have this file, incremental update will be used.
TRAIN_DATA_PATH = "train_data.npz"  # expected keys: X_data, X_indices, X_indptr, X_shape, y

def load_train_data_if_exists(path=TRAIN_DATA_PATH):
    """Try loading original training data saved as sparse npz. Return (X_old, y_old) or (None, None)."""
    if not os.path.exists(path):
        return None, None
    try:
        arr = np.load(path, allow_pickle=True)
        # Expect a saved csr_matrix components and y
        if 'X_data' in arr and 'X_indices' in arr and 'X_indptr' in arr and 'X_shape' in arr and 'y' in arr:
            X = sparse.csr_matrix((arr['X_data'], arr['X_indices'], arr['X_indptr']), shape=tuple(arr['X_shape']))
            y = arr['y']
            return X, y
    except Exception as e:
        print("⚠️ Could not load train data:", e)
    return None, None

@app.route('/retrain_model',methods=['GET', 'POST'])
def retrain_model():
    # Only admin allowed
    if 'username' not in session or session.get('role') != 'ADMIN':
        return redirect(url_for('login'))

    # Acquire lock to avoid concurrent retrains
    if not RETRAIN_LOCK.acquire(blocking=False):
        return render_template('admin_dashboard.html', message="⚠️ Another retraining is in progress. Try again later.")

    try:
        conn = None
        try:
            conn = get_db_connection()
            feedbacks = conn.execute("SELECT jobdesc, model_prediction, user_feedback FROM feedback").fetchall()
        finally:
            if conn:
                conn.close()

        if not feedbacks:
            return render_template('admin_dashboard.html', message="⚠️ No feedback data available for retraining.")

        jobdescs = []
        labels = []

        for fb in feedbacks:
            desc = fb.get('jobdesc') if isinstance(fb, dict) else fb['jobdesc']
            if not desc or not desc.strip():
                continue  # skip empty descriptions

            # Try to get numeric label if stored (recommended). Otherwise infer from strings.
            model_label = None
            if isinstance(fb, dict) and 'model_label' in fb and fb['model_label'] is not None:
                try:
                    model_label = int(fb['model_label'])
                except:
                    model_label = None

            if model_label is None:
                # fallback: infer from textual model_prediction
                model_pred = fb.get('model_prediction') if isinstance(fb, dict) else fb['model_prediction']
                model_pred = (model_pred or "").upper()
                model_label = 1 if "FAKE" in model_pred else 0

            user_fb = fb.get('user_feedback') if isinstance(fb, dict) else fb['user_feedback']
            user_fb = (user_fb or "").strip().lower()

            # If user marked "Incorrect" (or similar), flip the model-label
            if user_fb and ("incorrect" in user_fb or user_fb in ("no", "wrong", "not correct")):
                model_label = 1 - model_label

            jobdescs.append(desc)
            labels.append(int(model_label))

        if not jobdescs:
            return render_template('admin_dashboard.html', message="⚠️ No valid job descriptions found in feedback.")

        unique_labels = set(labels)
        print("🧩 DEBUG: labels in feedback:", unique_labels)

        if len(unique_labels) < 2:
            return render_template('admin_dashboard.html',
                                   message="⚠️ Retraining aborted: Feedback contains only one class. Please collect at least one REAL and one FAKE feedback sample.")

        # Ensure vectorizer is available
        global vectorizer
        if 'vectorizer' not in globals() or vectorizer is None:
            if os.path.exists(VECTORIZER_PATH):
                with open(VECTORIZER_PATH, "rb") as f:
                    vectorizer = pickle.load(f)
            else:
                return render_template('admin_dashboard.html', message="❌ Vectorizer not found. Retraining aborted.")

        # Transform feedback job descriptions
        try:
            X_feedback = vectorizer.transform(jobdescs)
        except Exception as e:
            print("🚨 Vectorizer transform failed:", e)
            return render_template('admin_dashboard.html', message=f"❌ Vectorizer transform failed: {e}")

        y_feedback = np.array(labels)

        # Try to load original training data (if available)
        X_old, y_old = load_train_data_if_exists()

        # Load current model if available
        global model
        if 'model' not in globals() or model is None:
            if os.path.exists(MODEL_PATH):
                with open(MODEL_PATH, "rb") as f:
                    model = pickle.load(f)
            else:
                model = None

        # If we have original training data, combine and retrain LogisticRegression from scratch
        if X_old is not None and y_old is not None:
            try:
                print("ℹ️ Combining original training data with feedback and retraining LogisticRegression from scratch.")
                X_combined = sparse.vstack([X_old, X_feedback])
                y_combined = np.concatenate([y_old, y_feedback])
                # Shuffle to avoid any ordering bias
                X_combined, y_combined = shuffle(X_combined, y_combined, random_state=42)

                model_new = LogisticRegression(max_iter=1000)
                model_new.fit(X_combined, y_combined)

                # Save
                with open(MODEL_PATH, "wb") as f:
                    pickle.dump(model_new, f)

                model = model_new
                return render_template('admin_dashboard.html', message=f"✅ Model retrained successfully using feedback + original data ({len(y_combined)} samples).")

            except Exception as e:
                print("🚨 Error retraining with combined data:", e)
                return render_template('admin_dashboard.html', message=f"❌ Retraining failed: {e}")

        # If no original data, perform incremental update using SGDClassifier (log loss)
        else:
            try:
                print("ℹ️ No original train data available — performing incremental update with SGDClassifier (log loss).")
                # If current model is LogisticRegression, we can't partial_fit it. We'll use SGDClassifier for incremental update.
                if model is None or not hasattr(model, "partial_fit"):
                    # Initialize a fresh SGDClassifier if needed
                    sgd = SGDClassifier(loss="log", max_iter=1000, tol=1e-3)
                    # partial_fit requires classes to be provided
                    classes = np.array([0, 1])
                    # Fit on feedback
                    sgd.partial_fit(X_feedback, y_feedback, classes=classes)
                else:
                    # If existing model supports partial_fit (unlikely for sklearn LogisticRegression),
                    # then call partial_fit to update it. Otherwise fallback above.
                    sgd = model
                    sgd.partial_fit(X_feedback, y_feedback)

                # Save the incremental model (we keep the model filename same)
                with open(MODEL_PATH, "wb") as f:
                    pickle.dump(sgd, f)
                model = sgd
                return render_template('admin_dashboard.html', message=f"✅ Model incrementally updated using {len(y_feedback)} feedback samples.")

            except Exception as e:
                print("🚨 Incremental retrain error:", e)
                return render_template('admin_dashboard.html', message=f"❌ Incremental retrain failed: {e}")

    finally:
        # release the lock always
        RETRAIN_LOCK.release()
# Promote/Demote Users
# -----------------------------
@app.route('/admin/promote/<username>')
def promote(username):
    if 'role' not in session or session['role'] != 'ADMIN':
        return redirect(url_for('login'))
    conn = get_db_connection()
    conn.execute("UPDATE users SET role='ADMIN' WHERE username=?", (username,))
    conn.commit()
    conn.close()
    return redirect(url_for('admin_dashboard'))

@app.route('/admin/demote/<username>')
def demote(username):
    if 'role' not in session or session['role'] != 'ADMIN':
        return redirect(url_for('login'))
    conn = get_db_connection()
    conn.execute("UPDATE users SET role='USER' WHERE username=?", (username,))
    conn.commit()
    conn.close()
    return redirect(url_for('admin_dashboard'))

@app.route('/image_predict', methods=['GET', 'POST'])
def image_predict():
    if 'username' not in session:
        return redirect(url_for('login'))

    if request.method == 'POST':
        if 'job_image' not in request.files:
            return render_template('image_predict.html', message="❌ No image file uploaded.")

        file = request.files['job_image']
        if file.filename == '':
            return render_template('image_predict.html', message="❌ Please select an image.")

        # Save image
        filepath = os.path.join(app.config['UPLOAD_FOLDER'], file.filename)
        file.save(filepath)

        # Extract text using OCR
        extracted_text = pytesseract.image_to_string(Image.open(filepath))
        cleaned_text = clean_text(extracted_text)

        if len(cleaned_text.strip()) < 5:
            return render_template('image_predict.html', message="⚠️ Could not extract readable text from image.")

        # Vectorize and predict
        jobdesc_tfidf = vectorizer.transform([cleaned_text])
        prediction = model.predict(jobdesc_tfidf)[0]
        probability = model.predict_proba(jobdesc_tfidf)[0]
        confidence = round(float(np.max(probability) * 100), 2)

        output = "✅ REAL JOB" if prediction == 0 else "❌ FAKE JOB"

        return render_template('image_predict.html',
                               prediction=output,
                               confidence=confidence,
                               extracted_text=extracted_text,
                               image_path=filepath)

    return render_template('image_predict.html')

# -----------------------------
# Run the app
# -----------------------------
if __name__ == "__main__":
    app.run(debug=True)