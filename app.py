from flask import Flask, render_template, request, jsonify, redirect, url_for, flash, session
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime
import json
import os
import math

app = Flask(__name__)
app.config['SECRET_KEY'] = 'lawyer-recommendation-secret-key-2024'
app.config['SQLALCHEMY_DATABASE_URI'] = 'postgresql://postgres:123456789@localhost:5432/lawyer_db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'
login_manager.login_message_category = 'info'




class User(UserMixin, db.Model):
    id            = db.Column(db.Integer, primary_key=True)
    username      = db.Column(db.String(80), unique=True, nullable=False)
    email         = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at    = db.Column(db.DateTime, default=datetime.utcnow)
    cases         = db.relationship('CaseRequest', backref='client', lazy=True)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class Lawyer(db.Model):
    id             = db.Column(db.Integer, primary_key=True)
    name           = db.Column(db.String(100), nullable=False)
    specialization = db.Column(db.String(100), nullable=False)
    experience     = db.Column(db.Integer, nullable=False)   # years
    win_rate       = db.Column(db.Float, nullable=False)     # 0-100
    rating         = db.Column(db.Float, nullable=False)     # 0-5
    fees           = db.Column(db.Integer, nullable=False)   # per hour INR
    location       = db.Column(db.String(100), nullable=False)
    cases_handled  = db.Column(db.Integer, default=0)
    education      = db.Column(db.String(200))
    bio            = db.Column(db.Text)
    phone          = db.Column(db.String(20))
    email          = db.Column(db.String(120))
    image_index    = db.Column(db.Integer, default=1)       
    available      = db.Column(db.Boolean, default=True)


class CaseRequest(db.Model):
    id             = db.Column(db.Integer, primary_key=True)
    user_id        = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    case_type      = db.Column(db.String(100), nullable=False)
    description    = db.Column(db.Text, nullable=False)
    budget         = db.Column(db.Integer, nullable=False)
    location_pref  = db.Column(db.String(100), nullable=False)
    urgency        = db.Column(db.String(20), default='normal')
    status         = db.Column(db.String(30), default='pending')
    created_at     = db.Column(db.DateTime, default=datetime.utcnow)
    result_data    = db.Column(db.Text)  # JSON of recommended lawyers


class Feedback(db.Model):
    id         = db.Column(db.Integer, primary_key=True)
    user_id    = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    lawyer_id  = db.Column(db.Integer, db.ForeignKey('lawyer.id'), nullable=False)
    rating     = db.Column(db.Integer, nullable=False)  # 1-5
    comment    = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


class LawyerRecommendationEngine:
    """
    Weighted multi-criteria scoring:
      - Specialization match   : 30%
      - Client rating          : 25%
      - Win rate               : 20%
      - Experience             : 15%
      - Fee affordability      : 10%
    """

    SPECIALIZATION_GROUPS = {
        'Criminal Law'      : ['criminal', 'fraud', 'theft', 'assault', 'murder', 'drug'],
        'Family Law'        : ['divorce', 'custody', 'marriage', 'adoption', 'alimony', 'family'],
        'Corporate Law'     : ['business', 'corporate', 'merger', 'contract', 'startup', 'company'],
        'Property Law'      : ['property', 'real estate', 'land', 'housing', 'rent', 'lease'],
        'Intellectual Property': ['patent', 'trademark', 'copyright', 'ip', 'innovation'],
        'Labour Law'        : ['employment', 'labour', 'worker', 'salary', 'harassment', 'termination'],
        'Tax Law'           : ['tax', 'gst', 'income tax', 'finance', 'audit'],
        'Civil Law'         : ['civil', 'dispute', 'compensation', 'negligence', 'defamation'],
    }

    @classmethod
    def _specialization_score(cls, lawyer_spec: str, case_description: str, case_type: str) -> float:
        text = (case_description + ' ' + case_type).lower()
        keywords = cls.SPECIALIZATION_GROUPS.get(lawyer_spec, [])
        matches = sum(1 for kw in keywords if kw in text)
        if lawyer_spec.lower() == case_type.lower():
            return 1.0
        if matches >= 2:
            return 0.85
        if matches == 1:
            return 0.60
        return 0.15

    @classmethod
    def _fee_score(cls, fee: int, budget: int) -> float:
        if fee <= budget:
            ratio = fee / budget
            return 1.0 - (ratio * 0.3)   
        over = fee - budget
        penalty = over / budget
        return max(0.0, 0.5 - penalty)

    @classmethod
    def score(cls, lawyer: 'Lawyer', case_type: str, description: str, budget: int) -> float:
        spec   = cls._specialization_score(lawyer.specialization, description, case_type)
        rating = lawyer.rating / 5.0
        win    = lawyer.win_rate / 100.0
        exp    = min(lawyer.experience / 30.0, 1.0)  
        fee    = cls._fee_score(lawyer.fees, budget)

        score = (spec * 0.30 + rating * 0.25 + win * 0.20 + exp * 0.15 + fee * 0.10)
        return round(score * 100, 2)

    @classmethod
    def recommend(cls, case_type: str, description: str, budget: int,
                  location_pref: str, top_n: int = 5) -> list:
        lawyers = Lawyer.query.filter_by(available=True).all()
        scored  = []
        for l in lawyers:
            s = cls.score(l, case_type, description, budget)
            scored.append({'lawyer': l, 'score': s})
        scored.sort(key=lambda x: x['score'], reverse=True)
        return scored[:top_n]


@app.route('/')
def index():
    total_lawyers  = Lawyer.query.count()
    total_cases    = CaseRequest.query.count()
    top_lawyers    = Lawyer.query.order_by(Lawyer.rating.desc()).limit(3).all()
    specializations = db.session.query(Lawyer.specialization).distinct().all()
    return render_template('index.html',
                           total_lawyers=total_lawyers,
                           total_cases=total_cases,
                           top_lawyers=top_lawyers,
                           specializations=[s[0] for s in specializations])


@app.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    if request.method == 'POST':
        username = request.form['username'].strip()
        email    = request.form['email'].strip()
        password = request.form['password']
        confirm  = request.form['confirm_password']
        if password != confirm:
            flash('Passwords do not match.', 'error')
            return render_template('register.html')
        if User.query.filter_by(username=username).first():
            flash('Username already exists.', 'error')
            return render_template('register.html')
        if User.query.filter_by(email=email).first():
            flash('Email already registered.', 'error')
            return render_template('register.html')
        try:
            user = User(username=username, email=email)
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
            flash('Registration successful! Please login.', 'success')
            return redirect(url_for('login'))
        except Exception:
            db.session.rollback()
            flash('Registration failed. Please try again.', 'error')
    return render_template('register.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('dashboard'))
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        remember = bool(request.form.get('remember'))
        user     = User.query.filter_by(username=username).first()
        if user and user.check_password(password):
            login_user(user, remember=remember)
            flash(f'Welcome back, {username}!', 'success')
            next_page = request.args.get('next')
            return redirect(next_page or url_for('dashboard'))
        flash('Invalid username or password.', 'error')
    return render_template('login.html')


@app.route('/logout')
@login_required
def logout():
    logout_user()
    flash('You have been logged out.', 'info')
    return redirect(url_for('index'))


@app.route('/dashboard')
@login_required
def dashboard():
    cases   = CaseRequest.query.filter_by(user_id=current_user.id)\
                               .order_by(CaseRequest.created_at.desc()).all()
    stats = {
        'total_cases'   : len(cases),
        'pending_cases' : sum(1 for c in cases if c.status == 'pending'),
        'resolved_cases': sum(1 for c in cases if c.status == 'resolved'),
        'recent_cases'  : cases[:5],
    }
    return render_template('dashboard.html', **stats)


@app.route('/lawyers')
def lawyers():
    spec_filter = request.args.get('specialization', '')
    search      = request.args.get('search', '')
    query       = Lawyer.query
    if spec_filter:
        query = query.filter(Lawyer.specialization == spec_filter)
    if search:
        query = query.filter(Lawyer.name.ilike(f'%{search}%'))
    all_lawyers      = query.order_by(Lawyer.rating.desc()).all()
    specializations  = db.session.query(Lawyer.specialization).distinct().all()
    return render_template('lawyers.html',
                           lawyers=all_lawyers,
                           specializations=[s[0] for s in specializations],
                           current_spec=spec_filter,
                           search=search)


@app.route('/lawyer/<int:lawyer_id>')
def lawyer_detail(lawyer_id):
    lawyer   = db.session.get(Lawyer, lawyer_id)
    if not lawyer:
        flash('Lawyer not found.', 'error')
        return redirect(url_for('lawyers'))
    feedbacks = Feedback.query.filter_by(lawyer_id=lawyer_id)\
                              .order_by(Feedback.created_at.desc()).limit(10).all()
    return render_template('lawyer_detail.html', lawyer=lawyer, feedbacks=feedbacks)


@app.route('/recommend', methods=['GET', 'POST'])
@login_required
def recommend():
    specializations = db.session.query(Lawyer.specialization).distinct().all()
    if request.method == 'POST':
        case_type    = request.form['case_type']
        description  = request.form['description']
        budget       = int(request.form['budget'])
        location     = request.form['location_pref']
        urgency      = request.form.get('urgency', 'normal')

        results = LawyerRecommendationEngine.recommend(
            case_type, description, budget, location, top_n=5
        )

        # Save case request
        result_ids = [r['lawyer'].id for r in results]
        case = CaseRequest(
            user_id      = current_user.id,
            case_type    = case_type,
            description  = description,
            budget       = budget,
            location_pref= location,
            urgency      = urgency,
            status       = 'pending',
            result_data  = json.dumps(result_ids),
        )
        db.session.add(case)
        db.session.commit()

        return render_template('results.html',
                               results=results,
                               case=case,
                               case_type=case_type,
                               budget=budget)

    return render_template('recommend.html',
                           specializations=[s[0] for s in specializations])


@app.route('/feedback', methods=['POST'])
@login_required
def submit_feedback():
    lawyer_id = int(request.form['lawyer_id'])
    rating    = int(request.form['rating'])
    comment   = request.form.get('comment', '')
    try:
        fb = Feedback(user_id=current_user.id, lawyer_id=lawyer_id,
                      rating=rating, comment=comment)
        db.session.add(fb)
        # Update lawyer's average rating
        lawyer = db.session.get(Lawyer, lawyer_id)
        all_fb = Feedback.query.filter_by(lawyer_id=lawyer_id).all()
        avg = sum(f.rating for f in all_fb) / len(all_fb)
        lawyer.rating = round(avg, 1)
        db.session.commit()
        flash('Thank you for your feedback!', 'success')
    except Exception:
        db.session.rollback()
        flash('Could not submit feedback.', 'error')
    return redirect(url_for('lawyer_detail', lawyer_id=lawyer_id))


@app.route('/api/stats')
def api_stats():
    return jsonify({
        'total_lawyers' : Lawyer.query.count(),
        'total_cases'   : CaseRequest.query.count(),
        'total_users'   : User.query.count(),
        'avg_rating'    : round(db.session.query(db.func.avg(Lawyer.rating)).scalar() or 0, 2),
    })

LAWYERS_SEED = [
   
    dict(name="Adv. Priya Sharma",        specialization="Criminal Law",        experience=15, win_rate=82, rating=4.8, fees=3500, location="Delhi",   cases_handled=320, education="LLB – Delhi University, LLM – NLU Delhi",  bio="Senior criminal defense attorney with 15 years of trial experience across the Delhi High Court and Supreme Court.", phone="+91-98100-00001", email="priya.sharma@legalmail.in", image_index=1),
    dict(name="Adv. Rajesh Mehta",         specialization="Corporate Law",       experience=20, win_rate=89, rating=4.9, fees=8000, location="Mumbai",  cases_handled=410, education="LLB – Bombay University, MBA – IIM-A",       bio="Top-ranked corporate lawyer specialising in M&A, joint ventures and SEBI compliance.",                           phone="+91-98200-00002", email="rajesh.mehta@corplaw.in",  image_index=2),
    dict(name="Adv. Sunita Rao",           specialization="Family Law",          experience=12, win_rate=77, rating=4.6, fees=2500, location="Bangalore",cases_handled=280, education="LLB – Karnataka Law College",                bio="Compassionate family law specialist helping clients navigate divorce, custody and adoption matters.",                phone="+91-98300-00003", email="sunita.rao@familylaw.in",  image_index=3),
    dict(name="Adv. Arjun Verma",          specialization="Property Law",        experience=18, win_rate=85, rating=4.7, fees=4000, location="Delhi",   cases_handled=370, education="LLB – Symbiosis Law School",                 bio="Expert in property disputes, RERA compliance and real-estate transactions across NCR.",                           phone="+91-98400-00004", email="arjun.verma@proplaw.in",   image_index=4),
    dict(name="Adv. Kavitha Nair",         specialization="Intellectual Property",experience=10,win_rate=80, rating=4.5, fees=5000, location="Chennai", cases_handled=190, education="LLB – Madras Law College, LLM – IP Specialisation", bio="Renowned IP attorney protecting patents, trademarks and copyrights for tech startups and enterprises.",      phone="+91-98500-00005", email="kavitha.nair@iplaw.in",    image_index=5),
    dict(name="Adv. Mohammed Hussain",     specialization="Labour Law",          experience=14, win_rate=78, rating=4.4, fees=2000, location="Hyderabad",cases_handled=260, education="LLB – Osmania University",                   bio="Dedicated labour-law advocate with expertise in workplace harassment, wrongful termination and PF disputes.",      phone="+91-98600-00006", email="mo.hussain@labourlaw.in",  image_index=6),
    dict(name="Adv. Deepika Joshi",        specialization="Tax Law",             experience=16, win_rate=87, rating=4.7, fees=6000, location="Pune",    cases_handled=300, education="LLB – Pune University, CA",                   bio="CA-qualified tax attorney handling GST disputes, income tax appeals and international tax planning.",                phone="+91-98700-00007", email="deepika.joshi@taxlaw.in",  image_index=7),
    dict(name="Adv. Vikram Singh",         specialization="Criminal Law",        experience=22, win_rate=91, rating=4.9, fees=7000, location="Delhi",   cases_handled=500, education="LLB – NLU Delhi, LLM – Harvard Law (Hons)", bio="Celebrated criminal litigator with landmark verdicts in the Supreme Court of India.",                              phone="+91-98800-00008", email="vikram.singh@crimelaw.in", image_index=8),
    dict(name="Adv. Ananya Reddy",         specialization="Civil Law",           experience=8,  win_rate=73, rating=4.3, fees=1800, location="Hyderabad",cases_handled=150, education="LLB – NALSAR University",                    bio="Rising civil-law attorney specialising in negligence, defamation and consumer disputes.",                           phone="+91-98900-00009", email="ananya.reddy@civillaw.in", image_index=9),
    dict(name="Adv. Sanjay Gupta",         specialization="Corporate Law",       experience=25, win_rate=93, rating=5.0, fees=12000,location="Mumbai",  cases_handled=600, education="LLB – Government Law College Mumbai, LLM – Oxford", bio="Founding partner of Gupta & Associates; renowned for high-stakes corporate restructuring and IPO advisory.", phone="+91-99000-00010", email="sanjay.gupta@sg-law.in",  image_index=10),
    dict(name="Adv. Meera Pillai",         specialization="Family Law",          experience=9,  win_rate=76, rating=4.4, fees=2200, location="Chennai", cases_handled=200, education="LLB – School of Excellence in Law",           bio="Empathetic family lawyer assisting NRI clients and cross-jurisdictional custody matters.",                          phone="+91-99100-00011", email="meera.pillai@family.in",  image_index=1),
    dict(name="Adv. Kunal Bhatia",         specialization="Property Law",        experience=11, win_rate=79, rating=4.5, fees=3000, location="Gurgaon", cases_handled=230, education="LLB – Amity Law School",                      bio="Specialist in NCR residential and commercial property, builder disputes and RERA filings.",                        phone="+91-99200-00012", email="kunal.bhatia@proplaw.in", image_index=2),
    dict(name="Adv. Pooja Thakur",         specialization="Labour Law",          experience=7,  win_rate=70, rating=4.2, fees=1500, location="Noida",   cases_handled=130, education="LLB – Chaudhary Charan Singh University",     bio="Affordable labour lawyer representing employees in EPFO disputes and HR compliance matters.",                      phone="+91-99300-00013", email="pooja.thakur@lablaw.in",  image_index=3),
    dict(name="Adv. Raghav Iyer",          specialization="Intellectual Property",experience=13,win_rate=83, rating=4.6, fees=4500, location="Bangalore",cases_handled=220, education="LLB – Christ University, LLM – IP",           bio="Technology IP specialist protecting software patents and startup innovations in the Indian market.",               phone="+91-99400-00014", email="raghav.iyer@iplaw.in",    image_index=4),
    dict(name="Adv. Swati Kulkarni",       specialization="Tax Law",             experience=19, win_rate=88, rating=4.8, fees=7500, location="Pune",    cases_handled=350, education="LLB – Pune University, LLM Tax – Mumbai University", bio="Senior tax counsel advising MNCs on transfer pricing, customs and GST refund litigation.",                  phone="+91-99500-00015", email="swati.kulkarni@tax.in",   image_index=5),

 
    # Criminal Law
    dict(name="Adv. Ramesh Tiwari",       specialization="Criminal Law", experience=12, win_rate=79, rating=4.5, fees=2800, location="Lucknow", cases_handled=210, education="LLB – Lucknow University", bio="Known for bail applications and trial strategy in lower courts.", phone="+91-99600-0016", email="ramesh.tiwari@crimelaw.in", image_index=6),
    dict(name="Adv. Sonali Deshmukh",     specialization="Criminal Law", experience=9, win_rate=74, rating=4.3, fees=2200, location="Nagpur", cases_handled=170, education="LLB – Nagpur University", bio="Fierce advocate for women's rights in criminal proceedings.", phone="+91-99700-0017", email="sonali.d@crimelaw.in", image_index=7),
    dict(name="Adv. Harish Jha",          specialization="Criminal Law", experience=18, win_rate=88, rating=4.8, fees=5500, location="Patna", cases_handled=390, education="LLB – Patna University, LLM – Delhi", bio="Handles high-profile criminal cases in Bihar.", phone="+91-99800-0018", email="harish.jha@crimelaw.in", image_index=8),
    dict(name="Adv. Nandita Goyal",       specialization="Criminal Law", experience=6, win_rate=68, rating=4.0, fees=1800, location="Jaipur", cases_handled=95, education="LLB – Rajasthan University", bio="Rising star in juvenile justice and cybercrime.", phone="+91-99900-0019", email="nandita.g@crimelaw.in", image_index=9),
    dict(name="Adv. Vinod Khatri",        specialization="Criminal Law", experience=21, win_rate=92, rating=4.9, fees=8000, location="Indore", cases_handled=520, education="LLB – Holkar College", bio="Former public prosecutor now in private practice.", phone="+91-98111-0020", email="vinod.khatri@crimelaw.in", image_index=10),
    dict(name="Adv. Usha Patil",          specialization="Criminal Law", experience=14, win_rate=81, rating=4.6, fees=3200, location="Kolhapur", cases_handled=240, education="LLB – Shivaji University", bio="Expert in NDPS and Arms Act cases.", phone="+91-98222-0021", email="usha.patil@crimelaw.in", image_index=1),
    dict(name="Adv. Dinesh Yadav",        specialization="Criminal Law", experience=10, win_rate=76, rating=4.4, fees=2600, location="Gwalior", cases_handled=185, education="LLB – Jiwaji University", bio="Prompt and affordable criminal defense.", phone="+91-98333-0022", email="dinesh.yadav@crimelaw.in", image_index=2),
    dict(name="Adv. Shobha Menon",        specialization="Criminal Law", experience=17, win_rate=85, rating=4.7, fees=4800, location="Kochi", cases_handled=310, education="LLB – Kerala Law Academy", bio="Specialist in white-collar crime and forgery.", phone="+91-98444-0023", email="shobha.menon@crimelaw.in", image_index=3),
    dict(name="Adv. Anil Chaudhary",      specialization="Criminal Law", experience=23, win_rate=94, rating=5.0, fees=9500, location="Chandigarh", cases_handled=610, education="LLB – Panjab University", bio="Retired sessions judge turned defense counsel.", phone="+91-98555-0024", email="anil.ch@crimelaw.in", image_index=4),
    dict(name="Adv. Ritu Singh",          specialization="Criminal Law", experience=8, win_rate=72, rating=4.2, fees=2000, location="Bhopal", cases_handled=140, education="LLB – Barkatullah University", bio="Dedicated to undertrial and prison reform.", phone="+91-98666-0025", email="ritu.singh@crimelaw.in", image_index=5),

    # Family Law
    dict(name="Adv. Alka Verma",          specialization="Family Law", experience=14, win_rate=80, rating=4.6, fees=3000, location="Agra", cases_handled=260, education="LLB – Dr. Bhimrao Ambedkar University", bio="Handles mediation and collaborative divorce.", phone="+91-98777-0026", email="alka.verma@familylaw.in", image_index=6),
    dict(name="Adv. Suresh Nair",         specialization="Family Law", experience=19, win_rate=86, rating=4.8, fees=4500, location="Thiruvananthapuram", cases_handled=370, education="LLB – Government Law College, Thiruvananthapuram", bio="Expert in guardianship and child custody.", phone="+91-98888-0027", email="suresh.nair@familylaw.in", image_index=7),
    dict(name="Adv. Mamta Bansal",        specialization="Family Law", experience=7, win_rate=71, rating=4.1, fees=1900, location="Ludhiana", cases_handled=120, education="LLB – Punjabi University", bio="Empathetic counsel for domestic violence survivors.", phone="+91-98999-0028", email="mamta.bansal@familylaw.in", image_index=8),
    dict(name="Adv. Gautam Mukherjee",    specialization="Family Law", experience=16, win_rate=83, rating=4.7, fees=4200, location="Kolkata", cases_handled=305, education="LLB – Calcutta University", bio="Specialises in NRI matrimonial disputes.", phone="+91-99000-0029", email="gautam.m@familylaw.in", image_index=9),
    dict(name="Adv. Neha Agrawal",        specialization="Family Law", experience=5, win_rate=66, rating=3.9, fees=1600, location="Kanpur", cases_handled=85, education="LLB – CSJM University", bio="Young and energetic family lawyer.", phone="+91-99111-0030", email="neha.agrawal@familylaw.in", image_index=10),
    dict(name="Adv. Prakash Reddy",       specialization="Family Law", experience=22, win_rate=90, rating=4.9, fees=7000, location="Visakhapatnam", cases_handled=540, education="LLB – Andhra University, LLM", bio="Senior counsel for inheritance and will disputes.", phone="+91-99222-0031", email="prakash.reddy@familylaw.in", image_index=1),
    dict(name="Adv. Shalini Chopra",      specialization="Family Law", experience=11, win_rate=78, rating=4.5, fees=2800, location="Faridabad", cases_handled=210, education="LLB – MDU Rohtak", bio="Focuses on LGBTQ+ family law and adoption.", phone="+91-99333-0032", email="shalini.c@familylaw.in", image_index=2),
    dict(name="Adv. Karan Singh Rathore", specialization="Family Law", experience=13, win_rate=79, rating=4.4, fees=3500, location="Jodhpur", cases_handled=235, education="LLB – JNVU Jodhpur", bio="Handles complex maintenance and alimony cases.", phone="+91-99444-0033", email="karan.rathore@familylaw.in", image_index=3),

    # Corporate Law
    dict(name="Adv. Leena Khaitan",       specialization="Corporate Law", experience=17, win_rate=87, rating=4.8, fees=9000, location="Gurgaon", cases_handled=345, education="LLB – NLU Jodhpur, CS", bio="Company secretary and corporate compliance expert.", phone="+91-99555-0034", email="leena.k@corporatelaw.in", image_index=4),
    dict(name="Adv. Ankit Modi",          specialization="Corporate Law", experience=9, win_rate=81, rating=4.5, fees=5000, location="Noida", cases_handled=170, education="LLB – Amity Law School", bio="Specialises in startup funding and ESOPs.", phone="+91-99666-0035", email="ankit.modi@corporatelaw.in", image_index=5),
    dict(name="Adv. Reena Kapoor",        specialization="Corporate Law", experience=14, win_rate=84, rating=4.6, fees=6500, location="Ahmedabad", cases_handled=280, education="LLB – Gujarat University", bio="Expert in competition law and antitrust.", phone="+91-99777-0036", email="reena.kapoor@corporatelaw.in", image_index=6),
    dict(name="Adv. Manish Goyal",        specialization="Corporate Law", experience=24, win_rate=95, rating=5.0, fees=15000, location="Mumbai", cases_handled=720, education="LLB – Government Law College, Mumbai, LLM – LSE", bio="Leading M&A lawyer with cross-border experience.", phone="+91-99888-0037", email="manish.goyal@corporatelaw.in", image_index=7),
    dict(name="Adv. Sneha Bansode",       specialization="Corporate Law", experience=6, win_rate=75, rating=4.2, fees=3800, location="Pune", cases_handled=110, education="LLB – ILS Pune", bio="Rising corporate lawyer focusing on data privacy law.", phone="+91-99999-0038", email="sneha.b@corporatelaw.in", image_index=8),
    dict(name="Adv. Vikas Sethi",         specialization="Corporate Law", experience=11, win_rate=82, rating=4.5, fees=5500, location="Chandigarh", cases_handled=210, education="LLB – Panjab University", bio="Handles insolvency and bankruptcy matters.", phone="+91-98000-0039", email="vikas.sethi@corporatelaw.in", image_index=9),
    dict(name="Adv. Nidhi Sharma",        specialization="Corporate Law", experience=8, win_rate=78, rating=4.3, fees=4200, location="Jaipur", cases_handled=150, education="LLB – Rajasthan University", bio="Corporate governance and board advisory.", phone="+91-98111-0040", email="nidhi.sharma@corporatelaw.in", image_index=10),
    dict(name="Adv. Ajay Dubey",          specialization="Corporate Law", experience=19, win_rate=90, rating=4.9, fees=11000, location="Bangalore", cases_handled=470, education="LLB – NLU Bangalore", bio="Tech M&A and venture capital specialist.", phone="+91-98222-0041", email="ajay.dubey@corporatelaw.in", image_index=1),

    # Property Law
    dict(name="Adv. Girish Soni",         specialization="Property Law", experience=15, win_rate=83, rating=4.7, fees=3800, location="Jaipur", cases_handled=320, education="LLB – Rajasthan University", bio="Expert in land acquisition and compensation cases.", phone="+91-98333-0042", email="girish.soni@proplaw.in", image_index=2),
    dict(name="Adv. Priyanka Gupta",      specialization="Property Law", experience=10, win_rate=76, rating=4.4, fees=2800, location="Lucknow", cases_handled=190, education="LLB – Lucknow University", bio="Handles property partition and succession.", phone="+91-98444-0043", email="priyanka.g@proplaw.in", image_index=3),
    dict(name="Adv. Ravi Shankar",        specialization="Property Law", experience=21, win_rate=88, rating=4.8, fees=6000, location="Chennai", cases_handled=510, education="LLB – Dr. Ambedkar Law College", bio="Specialist in real estate due diligence.", phone="+91-98555-0044", email="ravi.shankar@proplaw.in", image_index=4),
    dict(name="Adv. Ayesha Khan",         specialization="Property Law", experience=8, win_rate=72, rating=4.2, fees=2100, location="Bhopal", cases_handled=135, education="LLB – Barkatullah University", bio="Young advocate for affordable property registration.", phone="+91-98666-0045", email="ayesha.khan@proplaw.in", image_index=5),
    dict(name="Adv. Tarun Mehta",         specialization="Property Law", experience=17, win_rate=86, rating=4.7, fees=5200, location="Ahmedabad", cases_handled=360, education="LLB – Gujarat National Law University", bio="Expert in RERA and builder-buyer disputes.", phone="+91-98777-0046", email="tarun.mehta@proplaw.in", image_index=6),
    dict(name="Adv. Simran Kaur",         specialization="Property Law", experience=6, win_rate=69, rating=4.0, fees=1700, location="Chandigarh", cases_handled=98, education="LLB – Punjabi University", bio="Specialises in women's property rights.", phone="+91-98888-0047", email="simran.kaur@proplaw.in", image_index=7),
    dict(name="Adv. Mohit Agarwal",       specialization="Property Law", experience=13, win_rate=80, rating=4.5, fees=3500, location="Indore", cases_handled=245, education="LLB – Devi Ahilya University", bio="Handles lease and rent control matters.", phone="+91-98999-0048", email="mohit.agarwal@proplaw.in", image_index=8),

    # Intellectual Property
    dict(name="Adv. Bhavna Shah",         specialization="Intellectual Property", experience=12, win_rate=79, rating=4.5, fees=5500, location="Ahmedabad", cases_handled=210, education="LLB – GNLU, LLM – IP", bio="Registered patent agent and trademark attorney.", phone="+91-99000-0049", email="bhavna.shah@iplaw.in", image_index=9),
    dict(name="Adv. Harsh Vardhan",       specialization="Intellectual Property", experience=9, win_rate=75, rating=4.3, fees=4200, location="Hyderabad", cases_handled=165, education="LLB – NALSAR", bio="Specialist in copyright and entertainment law.", phone="+91-99111-0050", email="harsh.v@iplaw.in", image_index=10),
    dict(name="Adv. Namita Thakur",       specialization="Intellectual Property", experience=16, win_rate=84, rating=4.7, fees=7000, location="Mumbai", cases_handled=310, education="LLB – Mumbai University, LLM – IP", bio="Handles high-value IP litigation and licensing.", phone="+91-99222-0051", email="namita.thakur@iplaw.in", image_index=1),
    dict(name="Adv. Prashant Singh",      specialization="Intellectual Property", experience=7, win_rate=71, rating=4.2, fees=3500, location="Lucknow", cases_handled=125, education="LLB – Lucknow University", bio="IP filing and opposition proceedings.", phone="+91-99333-0052", email="prashant.s@iplaw.in", image_index=2),
    dict(name="Adv. Divya Lakshmi",       specialization="Intellectual Property", experience=11, win_rate=80, rating=4.6, fees=4800, location="Chennai", cases_handled=200, education="LLB – Dr. Ambedkar Law College", bio="Focus on plant varieties and geographical indications.", phone="+91-99444-0053", email="divya.l@iplaw.in", image_index=3),
    dict(name="Adv. Karthik Raj",         specialization="Intellectual Property", experience=18, win_rate=87, rating=4.8, fees=8000, location="Bangalore", cases_handled=390, education="LLB – NLU Bangalore, LLM – Stanford", bio="Tech IP and open source licensing guru.", phone="+91-99555-0054", email="karthik.raj@iplaw.in", image_index=4),

    # Labour Law
    dict(name="Adv. Shamim Ahmed",        specialization="Labour Law", experience=15, win_rate=82, rating=4.6, fees=2500, location="Lucknow", cases_handled=290, education="LLB – Lucknow University", bio="Union side labour lawyer for industrial disputes.", phone="+91-99666-0055", email="shamim.ahmed@labourlaw.in", image_index=5),
    dict(name="Adv. Geeta Bhardwaj",      specialization="Labour Law", experience=10, win_rate=77, rating=4.4, fees=2200, location="Jaipur", cases_handled=180, education="LLB – Rajasthan University", bio="Handles sexual harassment at workplace (POSH).", phone="+91-99777-0056", email="geeta.b@labourlaw.in", image_index=6),
    dict(name="Adv. Laxmi Kant",          specialization="Labour Law", experience=19, win_rate=88, rating=4.8, fees=4000, location="Delhi", cases_handled=430, education="LLB – Campus Law Centre, Delhi", bio="Expert in ESI and EPFO compliance.", phone="+91-99888-0057", email="laxmi.kant@labourlaw.in", image_index=7),
    dict(name="Adv. Nisha Rao",           specialization="Labour Law", experience=7, win_rate=70, rating=4.1, fees=1600, location="Nagpur", cases_handled=115, education="LLB – Nagpur University", bio="Affordable legal aid for unorganised workers.", phone="+91-99999-0058", email="nisha.rao@labourlaw.in", image_index=8),
    dict(name="Adv. Pramod Kumar",        specialization="Labour Law", experience=12, win_rate=79, rating=4.5, fees=2700, location="Patna", cases_handled=230, education="LLB – Patna University", bio="Contract labour and apprentice act specialist.", phone="+91-98000-0059", email="pramod.k@labourlaw.in", image_index=9),
    dict(name="Adv. Swarna Latha",        specialization="Labour Law", experience=14, win_rate=81, rating=4.6, fees=3000, location="Visakhapatnam", cases_handled=260, education="LLB – Andhra University", bio="Handles retrenchment and closure compensation.", phone="+91-98111-0060", email="swarna.l@labourlaw.in", image_index=10),

    # Tax Law
    dict(name="Adv. Subramanian Iyer",    specialization="Tax Law", experience=20, win_rate=89, rating=4.9, fees=8500, location="Chennai", cases_handled=460, education="LLB – Madras Law College, CA", bio="Senior tax counsel for corporate tax disputes.", phone="+91-98222-0061", email="subbu.iyer@taxlaw.in", image_index=1),
    dict(name="Adv. Radhika Shenoy",      specialization="Tax Law", experience=11, win_rate=80, rating=4.5, fees=5000, location="Mumbai", cases_handled=210, education="LLB – Mumbai University, CPA", bio="International tax and transfer pricing expert.", phone="+91-98333-0062", email="radhika.s@taxlaw.in", image_index=2),
    dict(name="Adv. Dinesh Gupta",        specialization="Tax Law", experience=16, win_rate=84, rating=4.7, fees=6200, location="Kolkata", cases_handled=330, education="LLB – Calcutta University", bio="Handles GST appellate and advance ruling.", phone="+91-98444-0063", email="dinesh.gupta@taxlaw.in", image_index=3),
    dict(name="Adv. Pooja Mishra",        specialization="Tax Law", experience=8, win_rate=73, rating=4.3, fees=3200, location="Lucknow", cases_handled=145, education="LLB – Lucknow University", bio="Expert in income tax settlement and appeals.", phone="+91-98555-0064", email="pooja.mishra@taxlaw.in", image_index=4),
    dict(name="Adv. Sridhar Rao",         specialization="Tax Law", experience=13, win_rate=82, rating=4.6, fees=5800, location="Hyderabad", cases_handled=245, education="LLB – Osmania University", bio="Specialist in customs and excise litigation.", phone="+91-98666-0065", email="sridhar.rao@taxlaw.in", image_index=5),
    dict(name="Adv. Monika Gupta",        specialization="Tax Law", experience=6, win_rate=68, rating=4.0, fees=2100, location="Agra", cases_handled=90, education="LLB – Dr. Bhimrao Ambedkar University", bio="Direct tax and GST compliance for small businesses.", phone="+91-98777-0066", email="monika.g@taxlaw.in", image_index=6),

    # Civil Law
    dict(name="Adv. Uday Singh",          specialization="Civil Law", experience=17, win_rate=85, rating=4.7, fees=4000, location="Bhopal", cases_handled=340, education="LLB – Barkatullah University", bio="Handles breach of contract and specific performance.", phone="+91-98888-0067", email="uday.singh@civillaw.in", image_index=7),
    dict(name="Adv. Seema Trivedi",       specialization="Civil Law", experience=9, win_rate=74, rating=4.3, fees=2300, location="Indore", cases_handled=165, education="LLB – Devi Ahilya University", bio="Expert in consumer court litigation.", phone="+91-98999-0068", email="seema.t@civillaw.in", image_index=8),
    dict(name="Adv. Ashwin Patil",        specialization="Civil Law", experience=14, win_rate=80, rating=4.5, fees=3500, location="Pune", cases_handled=275, education="LLB – Symbiosis Law School", bio="Specialist in defamation and media law.", phone="+91-99000-0069", email="ashwin.patil@civillaw.in", image_index=9),
    dict(name="Adv. Jyoti Basu",          specialization="Civil Law", experience=22, win_rate=91, rating=4.9, fees=6500, location="Kolkata", cases_handled=560, education="LLB – Calcutta University, LLM", bio="Eminent civil litigator for property and succession.", phone="+91-99111-0070", email="jyoti.basu@civillaw.in", image_index=10),
    dict(name="Adv. Rakesh Sharma",       specialization="Civil Law", experience=11, win_rate=77, rating=4.4, fees=2900, location="Jaipur", cases_handled=210, education="LLB – Rajasthan University", bio="Handles injunction and declaratory suits.", phone="+91-99222-0071", email="rakesh.sharma@civillaw.in", image_index=1),
    dict(name="Adv. Mamata Dash",         specialization="Civil Law", experience=8, win_rate=72, rating=4.2, fees=2100, location="Bhubaneswar", cases_handled=140, education="LLB – KIIT School of Law", bio="Expert in execution of decrees.", phone="+91-99333-0072", email="mamata.dash@civillaw.in", image_index=2),
    dict(name="Adv. Ranjit Singh",        specialization="Civil Law", experience=19, win_rate=87, rating=4.8, fees=5400, location="Amritsar", cases_handled=410, education="LLB – Guru Nanak Dev University", bio="Handles MACT and accident claim cases.", phone="+91-99444-0073", email="ranjit.singh@civillaw.in", image_index=3),

    # Additional mixed specializations to reach 100 new total
    dict(name="Adv. Neeraj Chopra",       specialization="Criminal Law", experience=10, win_rate=77, rating=4.4, fees=3000, location="Rohtak", cases_handled=190, education="LLB – MDU Rohtak", bio="Trial specialist for NDPS cases.", phone="+91-99555-0074", email="neeraj.c@crimelaw.in", image_index=4),
    dict(name="Adv. Shruti Sinha",        specialization="Family Law", experience=13, win_rate=79, rating=4.5, fees=3200, location="Ranchi", cases_handled=240, education="LLB – Ranchi University", bio="Handles maintenance and domestic violence.", phone="+91-99666-0075", email="shruti.sinha@familylaw.in", image_index=5),
    dict(name="Adv. Chirag Shah",         specialization="Corporate Law", experience=8, win_rate=76, rating=4.3, fees=4800, location="Vadodara", cases_handled=155, education="LLB – MSU Baroda", bio="Startup legal clinic and founder advisory.", phone="+91-99777-0076", email="chirag.shah@corporatelaw.in", image_index=6),
    dict(name="Adv. Deepa Nair",          specialization="Property Law", experience=12, win_rate=78, rating=4.4, fees=3200, location="Kochi", cases_handled=225, education="LLB – Government Law College, Ernakulam", bio="Specialist in coastal regulation and land title.", phone="+91-99888-0077", email="deepa.nair@proplaw.in", image_index=7),
    dict(name="Adv. Jatin Bansal",        specialization="Intellectual Property", experience=10, win_rate=77, rating=4.4, fees=4600, location="Chandigarh", cases_handled=185, education="LLB – Panjab University, LLM – IP", bio="IP portfolio management for pharma.", phone="+91-99999-0078", email="jatin.bansal@iplaw.in", image_index=8),
    dict(name="Adv. Kavita Choudhury",    specialization="Labour Law", experience=9, win_rate=73, rating=4.2, fees=2100, location="Guwahati", cases_handled=160, education="LLB – Gauhati University", bio="Tea garden labour and plantation act specialist.", phone="+91-98000-0079", email="kavita.c@labourlaw.in", image_index=9),
    dict(name="Adv. Ashish Khanna",       specialization="Tax Law", experience=12, win_rate=80, rating=4.5, fees=5400, location="Noida", cases_handled=230, education="LLB – Amity, LLM Tax", bio="GST litigation and refund matters.", phone="+91-98111-0080", email="ashish.khanna@taxlaw.in", image_index=10),
    dict(name="Adv. Madhuri Dixit",       specialization="Civil Law", experience=15, win_rate=82, rating=4.6, fees=3700, location="Nagpur", cases_handled=295, education="LLB – Nagpur University", bio="Consumer disputes and medical negligence.", phone="+91-98222-0081", email="madhuri.d@civillaw.in", image_index=1),
    dict(name="Adv. Tushar Mehendale",    specialization="Corporate Law", experience=18, win_rate=88, rating=4.8, fees=9500, location="Pune", cases_handled=380, education="LLB – ILS Pune, LLM – Chicago", bio="Private equity and venture capital transactions.", phone="+91-98333-0082", email="tushar.m@corporatelaw.in", image_index=2),
    dict(name="Adv. Rupali Das",          specialization="Family Law", experience=11, win_rate=76, rating=4.4, fees=2700, location="Bhubaneswar", cases_handled=205, education="LLB – SOA University", bio="Expert in surrogacy and reproductive rights.", phone="+91-98444-0083", email="rupali.das@familylaw.in", image_index=3),
    dict(name="Adv. Sajid Khan",          specialization="Criminal Law", experience=10, win_rate=75, rating=4.3, fees=2500, location="Aligarh", cases_handled=185, education="LLB – AMU", bio="Young criminal lawyer with bail expertise.", phone="+91-98555-0084", email="sajid.khan@crimelaw.in", image_index=4),
    dict(name="Adv. Hema Malini",         specialization="Property Law", experience=14, win_rate=81, rating=4.5, fees=4200, location="Mysore", cases_handled=265, education="LLB – Karnataka State Law University", bio="Specialist in inheritance and co-ownership.", phone="+91-98666-0085", email="hema.m@proplaw.in", image_index=5),
    dict(name="Adv. Ganesh Iyer",         specialization="Intellectual Property", experience=13, win_rate=80, rating=4.5, fees=5000, location="Coimbatore", cases_handled=235, education="LLB – Dr. Ambedkar Law College, Chennai", bio="IP enforcement and anti-counterfeiting.", phone="+91-98777-0086", email="ganesh.iyer@iplaw.in", image_index=6),
    dict(name="Adv. Lata Rajan",          specialization="Labour Law", experience=17, win_rate=84, rating=4.7, fees=3800, location="Chennai", cases_handled=330, education="LLB – Dr. Ambedkar Law College", bio="Trade union representation and collective bargaining.", phone="+91-98888-0087", email="lata.rajan@labourlaw.in", image_index=7),
    dict(name="Adv. Abhijit Sen",         specialization="Tax Law", experience=18, win_rate=86, rating=4.8, fees=7000, location="Kolkata", cases_handled=370, education="LLB – Calcutta University, LLM Tax", bio="Expert in income tax search and seizure matters.", phone="+91-98999-0088", email="abhijit.sen@taxlaw.in", image_index=8),
    dict(name="Adv. Preeti Sinha",        specialization="Civil Law", experience=7, win_rate=70, rating=4.1, fees=1800, location="Patna", cases_handled=125, education="LLB – Patna University", bio="Civil dispute resolution through mediation.", phone="+91-99000-0089", email="preeti.sinha@civillaw.in", image_index=9),
    dict(name="Adv. Rajiv Khosla",        specialization="Corporate Law", experience=21, win_rate=92, rating=4.9, fees=13000, location="Delhi", cases_handled=580, education="LLB – Faculty of Law, Delhi University", bio="M&A and joint venture specialist with international exposure.", phone="+91-99111-0090", email="rajiv.khosla@corporatelaw.in", image_index=10),
    dict(name="Adv. Meenakshi S",         specialization="Family Law", experience=16, win_rate=83, rating=4.7, fees=4000, location="Coimbatore", cases_handled=310, education="LLB – Dr. Ambedkar Law College", bio="Handles high-net-worth divorce settlements.", phone="+91-99222-0091", email="meenakshi.s@familylaw.in", image_index=1),
    dict(name="Adv. Sunil Dutt",          specialization="Criminal Law", experience=20, win_rate=89, rating=4.8, fees=6500, location="Dehradun", cases_handled=490, education="LLB – Uttarakhand University", bio="Former public prosecutor with high acquittal rate.", phone="+91-99333-0092", email="sunil.dutt@crimelaw.in", image_index=2),
    dict(name="Adv. Anita Desai",         specialization="Property Law", experience=9, win_rate=74, rating=4.3, fees=2400, location="Surat", cases_handled=170, education="LLB – South Gujarat University", bio="Expert in property mutation and conversion.", phone="+91-99444-0093", email="anita.desai@proplaw.in", image_index=3),
    dict(name="Adv. Kaushik Basu",        specialization="Intellectual Property", experience=15, win_rate=83, rating=4.6, fees=5800, location="Kolkata", cases_handled=295, education="LLB – Calcutta University, LLM IP", bio="IPR enforcement for film and music industry.", phone="+91-99555-0094", email="kaushik.basu@iplaw.in", image_index=4),
    dict(name="Adv. Rasika More",         specialization="Labour Law", experience=8, win_rate=71, rating=4.2, fees=1900, location="Nashik", cases_handled=145, education="LLB – Pune University", bio="Handles gratuity and bonus act claims.", phone="+91-99666-0095", email="rasika.more@labourlaw.in", image_index=5),
    dict(name="Adv. Yashwant Singh",      specialization="Tax Law", experience=14, win_rate=82, rating=4.6, fees=5500, location="Jaipur", cases_handled=270, education="LLB – Rajasthan University, CA", bio="Expert in tax planning for high-net-worth individuals.", phone="+91-99777-0096", email="yashwant.s@taxlaw.in", image_index=6),
    dict(name="Adv. Neelam Juneja",       specialization="Civil Law", experience=12, win_rate=78, rating=4.4, fees=3000, location="Ludhiana", cases_handled=225, education="LLB – Panjab University", bio="Expert in recovery suits and debt disputes.", phone="+91-99888-0097", email="neelam.j@civillaw.in", image_index=7),
    dict(name="Adv. Bhaskar Reddy",       specialization="Corporate Law", experience=10, win_rate=79, rating=4.5, fees=5800, location="Hyderabad", cases_handled=200, education="LLB – Osmania University, LLM", bio="Merger control and CCI compliance.", phone="+91-99999-0098", email="bhaskar.reddy@corporatelaw.in", image_index=8),
    dict(name="Adv. Anjali Rathi",        specialization="Family Law", experience=18, win_rate=85, rating=4.7, fees=4800, location="Indore", cases_handled=350, education="LLB – Devi Ahilya University", bio="Handles international child abduction matters.", phone="+91-98000-0099", email="anjali.rathi@familylaw.in", image_index=9),
    dict(name="Adv. Chandan Biswas",      specialization="Criminal Law", experience=16, win_rate=84, rating=4.6, fees=4500, location="Siliguri", cases_handled=315, education="LLB – North Bengal University", bio="Cybercrime and digital evidence specialist.", phone="+91-98111-0100", email="chandan.b@crimelaw.in", image_index=10),
    
    dict(name="Adv. Zoya Khan",           specialization="Intellectual Property", experience=6, win_rate=70, rating=4.1, fees=3000, location="Nagpur", cases_handled=105, education="LLB – Nagpur University, Diploma IP", bio="Affordable IP registration and renewal.", phone="+91-98222-0101", email="zoya.khan@iplaw.in", image_index=1),
]


def seed_lawyers():
    if Lawyer.query.count() == 0:
        for data in LAWYERS_SEED:
            db.session.add(Lawyer(**data))
        db.session.commit()
        print(f"✅ Seeded {len(LAWYERS_SEED)} lawyers.")


def seed_demo_user():
    if not User.query.filter_by(username='demo').first():
        u = User(username='demo', email='demo@legalai.in')
        u.set_password('demo123')
        db.session.add(u)
        db.session.commit()
        print("✅ Demo user created: username='demo' password='demo123'")


def init_db():
    with app.app_context():
        db.create_all()
        seed_lawyers()
        seed_demo_user()
        print("✅ Database ready.")


if __name__ == '__main__':
    init_db()
    print("=" * 55)
    print("⚖️  SMART LAWYER RECOMMENDATION SYSTEM")
    print("=" * 55)
    print("🌐  http://localhost:5000")
    print("👤  demo / demo123")
    print("📊  Total lawyers available:", len(LAWYERS_SEED))
    print("=" * 55)
    app.run(debug=True, host='0.0.0.0', port=5000)