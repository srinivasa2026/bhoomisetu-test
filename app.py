"""BhoomiSetu - Karnataka land & property marketplace (FastAPI + SQLite)."""
import hmac, io, os, re, secrets, time, uuid
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from PIL import Image
from sqlalchemy import DateTime, Integer, String, Text, create_engine, func, select
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
from starlette.middleware.sessions import SessionMiddleware

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")
UPLOADS = ROOT / "uploads"; UPLOADS.mkdir(exist_ok=True)          # public photos
PRIVATE = ROOT / "private_docs"; PRIVATE.mkdir(exist_ok=True)      # RTC/EC/deeds: never served publicly

PHONE = os.getenv("SITE_PHONE", "+91 98765 43210").strip()
DIGITS = "".join(c for c in PHONE if c.isdigit())
ADMIN_USER = os.getenv("ADMIN_USER", "admin")
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "") or secrets.token_urlsafe(12)
if not os.getenv("ADMIN_PASSWORD"):
    print(f"\n[BhoomiSetu] No ADMIN_PASSWORD in .env. Temporary admin password: {ADMIN_PASSWORD}\n")

KINDS = ["Agricultural land", "Residential plot", "Commercial land", "Farmhouse", "Independent house"]
DISTRICTS = ["Bagalkot", "Ballari", "Belagavi", "Bengaluru Rural", "Bengaluru Urban", "Bidar", "Chamarajanagar",
    "Chikkaballapur", "Chikkamagaluru", "Chitradurga", "Dakshina Kannada", "Davanagere", "Dharwad", "Gadag",
    "Hassan", "Haveri", "Kalaburagi", "Kodagu", "Kolar", "Koppal", "Mandya", "Mysuru", "Raichur", "Ramanagara",
    "Shivamogga", "Tumakuru", "Udupi", "Uttara Kannada", "Vijayanagara", "Vijayapura", "Yadgir"]
UNITS = ["acre", "guntha", "sq ft", "cent"]
MAX_PHOTO = 6 * 1024 * 1024
MAX_DOC = 8 * 1024 * 1024
DOC_LABELS = {"doc_rtc": "RTC / Pahani", "doc_ec": "Encumbrance Certificate (EC)", "doc_deed": "Sale deed / Khata", "doc_id": "Owner ID proof"}

# ---------- database ----------
engine = create_engine(os.getenv("DATABASE_URL", "sqlite:///./bhoomisetu.db"), connect_args={"check_same_thread": False})
Db = sessionmaker(engine, expire_on_commit=False)

class Base(DeclarativeBase): pass

class Property(Base):
    __tablename__ = "properties"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(140))
    district: Mapped[str] = mapped_column(String(60), index=True)
    place: Mapped[str] = mapped_column(String(100))
    kind: Mapped[str] = mapped_column(String(40), index=True)
    area: Mapped[float]
    unit: Mapped[str] = mapped_column(String(10))
    price: Mapped[int] = mapped_column(Integer, index=True)
    description: Mapped[str] = mapped_column(Text, default="")
    photo: Mapped[str] = mapped_column(String(60), default="")
    owner_name: Mapped[str] = mapped_column(String(80))
    owner_phone: Mapped[str] = mapped_column(String(15))
    owner_address: Mapped[str] = mapped_column(String(300), default="")
    status: Mapped[str] = mapped_column(String(10), default="pending", index=True)  # pending | live | rejected
    created: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

class Document(Base):
    __tablename__ = "documents"
    id: Mapped[int] = mapped_column(primary_key=True)
    property_id: Mapped[int] = mapped_column(Integer, index=True)
    label: Mapped[str] = mapped_column(String(60))
    filename: Mapped[str] = mapped_column(String(60))   # random name inside private_docs/
    original: Mapped[str] = mapped_column(String(120))
    created: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

class Enquiry(Base):
    __tablename__ = "enquiries"
    id: Mapped[int] = mapped_column(primary_key=True)
    property_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    name: Mapped[str] = mapped_column(String(80))
    phone: Mapped[str] = mapped_column(String(15))
    message: Mapped[str] = mapped_column(Text)
    created: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

def seed():
    with Db() as db:
        if db.scalar(select(func.count(Property.id))): return
        db.add_all([
            Property(title="Red-soil farmland near Hunsur", district="Mysuru", place="Hunsur", kind="Agricultural land", area=3.5, unit="acre", price=8750000, description="Sample listing - delete it from the admin panel. Level land with borewell and road access.", owner_name="Sample owner", owner_phone="9000000001", status="live"),
            Property(title="BMRDA-side residential plot, Devanahalli", district="Bengaluru Rural", place="Devanahalli", kind="Residential plot", area=2400, unit="sq ft", price=6200000, description="Sample listing - delete it from the admin panel. East-facing corner plot.", owner_name="Sample owner", owner_phone="9000000002", status="live"),
            Property(title="Coffee-belt land with stream frontage", district="Chikkamagaluru", place="Mudigere", kind="Agricultural land", area=6, unit="acre", price=21000000, description="Sample listing - delete it from the admin panel. Shade-grown estate land.", owner_name="Sample owner", owner_phone="9000000003", status="live"),
        ]); db.commit()

# ---------- app ----------
app = FastAPI(title="BhoomiSetu")
def session_key() -> str:
    """Created automatically on first run and stored in .session_key (nothing to configure)."""
    f = ROOT / ".session_key"
    if f.exists() and len(f.read_text().strip()) >= 32: return f.read_text().strip()
    key = secrets.token_urlsafe(48); f.write_text(key)
    try: f.chmod(0o600)
    except OSError: pass
    return key

app.add_middleware(SessionMiddleware, secret_key=session_key(), session_cookie="bs_session", same_site="lax", max_age=60 * 60 * 8)
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
app.mount("/uploads", StaticFiles(directory=UPLOADS), name="uploads")
templates = Jinja2Templates(directory=ROOT / "templates")
templates.env.filters["inr"] = lambda v: "₹" + format(int(v), ",") if v else "₹0"
templates.env.filters["lakh"] = lambda v: (f"₹{v/1e7:.2f} Cr".replace(".00", "") if v >= 1e7 else f"₹{v/1e5:.1f} L".replace(".0", ""))
templates.env.filters["num"] = lambda v: f"{v:,.2f}".rstrip("0").rstrip(".")

@app.on_event("startup")
def startup():
    Base.metadata.create_all(engine)
    if engine.dialect.name == "sqlite":  # upgrade an older database in place
        with engine.begin() as cx:
            cols = [r[1] for r in cx.exec_driver_sql("PRAGMA table_info(properties)")]
            if "owner_address" not in cols:
                cx.exec_driver_sql("ALTER TABLE properties ADD COLUMN owner_address VARCHAR(300) DEFAULT ''")
    seed()

def csrf(request: Request) -> str:
    return request.session.setdefault("t", secrets.token_urlsafe(24))

def check(request: Request, token: str):
    if not hmac.compare_digest(token or "", request.session.get("t", "")):
        raise HTTPException(403, "Your form expired. Go back, refresh and try again.")

def page(request: Request, name: str, status: int = 200, **ctx):
    ctx.update(token=csrf(request), phone=PHONE, tel="tel:+" + DIGITS.lstrip("+"), wa=f"https://wa.me/{DIGITS}",
               email=os.getenv("SITE_EMAIL", ""), kinds=KINDS, districts=DISTRICTS, units=UNITS,
               admin=bool(request.session.get("admin")), year=datetime.now().year)
    return templates.TemplateResponse(request, name, ctx, status_code=status)

def clean(s: str, n: int) -> str: return re.sub(r"\s+", " ", (s or "")).strip()[:n]
def valid_phone(p: str) -> str | None:
    d = re.sub(r"\D", "", p or ""); d = d[-10:] if len(d) >= 10 else d
    return d if re.fullmatch(r"[6-9]\d{9}", d) else None

def save_photo(f: UploadFile | None) -> str:
    if not f or not f.filename: return ""
    data = f.file.read(MAX_PHOTO + 1)
    if len(data) > MAX_PHOTO: raise ValueError("Photo must be smaller than 6 MB.")
    try:
        im = Image.open(io.BytesIO(data)); im.load()
    except Exception: raise ValueError("That file is not a valid image.")
    im = im.convert("RGB"); im.thumbnail((1600, 1600))
    name = uuid.uuid4().hex + ".jpg"; im.save(UPLOADS / name, "JPEG", quality=85)
    return name

def save_doc(f):
    """Store a seller document privately. Accepts only real PDF/JPG/PNG files (checked by content, not name)."""
    if not f or not getattr(f, "filename", ""): return None
    data = f.file.read(MAX_DOC + 1)
    if len(data) > MAX_DOC: raise ValueError("Each document must be smaller than 8 MB.")
    if data[:4] == b"%PDF": ext = ".pdf"
    elif data[:3] == b"\xff\xd8\xff": ext = ".jpg"
    elif data[:8] == b"\x89PNG\r\n\x1a\n": ext = ".png"
    else: raise ValueError("Documents must be PDF, JPG or PNG files.")
    name = uuid.uuid4().hex + ext
    (PRIVATE / name).write_bytes(data)
    return name, clean(f.filename, 120)

# ---------- public pages ----------
@app.get("/")
def home(request: Request):
    with Db() as db:
        latest = db.scalars(select(Property).where(Property.status == "live").order_by(Property.created.desc()).limit(6)).all()
        total = db.scalar(select(func.count(Property.id)).where(Property.status == "live"))
        places = db.scalar(select(func.count(func.distinct(Property.district))).where(Property.status == "live"))
    return page(request, "home.html", latest=latest, total=total, places=places)

@app.get("/properties")
def listings(request: Request, q: str = "", district: str = "", kind: str = "", max_price: int = 0):
    stmt = select(Property).where(Property.status == "live")
    if q: stmt = stmt.where(Property.title.ilike(f"%{q[:60]}%") | Property.place.ilike(f"%{q[:60]}%"))
    if district: stmt = stmt.where(Property.district == district)
    if kind: stmt = stmt.where(Property.kind == kind)
    if max_price > 0: stmt = stmt.where(Property.price <= max_price)
    with Db() as db: items = db.scalars(stmt.order_by(Property.created.desc())).all()
    return page(request, "listings.html", items=items, f=dict(q=q, district=district, kind=kind, max_price=max_price or ""))

@app.get("/properties/{pid}")
def detail(request: Request, pid: int, sent: int = 0):
    with Db() as db: p = db.get(Property, pid)
    if not p or (p.status != "live" and not request.session.get("admin")): raise HTTPException(404, "This property is not available.")
    return page(request, "detail.html", p=p, sent=bool(sent), errors=[], v={})

@app.post("/properties/{pid}/enquire")
def enquire(request: Request, pid: int, token: str = Form(""), website: str = Form(""),
            name: str = Form(""), phone: str = Form(""), message: str = Form("")):
    check(request, token)
    with Db() as db:
        p = db.get(Property, pid)
        if not p or p.status != "live": raise HTTPException(404, "This property is not available.")
        if website: return RedirectResponse(f"/properties/{pid}?sent=1", 303)  # honeypot: bots only
        v = dict(name=clean(name, 80), phone=phone, message=clean(message, 1000)); errors = []
        ph = valid_phone(phone)
        if len(v["name"]) < 2: errors.append("Please enter your name.")
        if not ph: errors.append("Enter a valid 10-digit Indian mobile number.")
        if errors: return page(request, "detail.html", 422, p=p, sent=False, errors=errors, v=v)
        db.add(Enquiry(property_id=pid, name=v["name"], phone=ph, message=v["message"] or "Interested in this property.")); db.commit()
    return RedirectResponse(f"/properties/{pid}?sent=1", 303)

@app.api_route("/post", methods=["GET", "POST"])
async def post_property(request: Request):
    if request.method == "GET": return page(request, "post.html", errors=[], v={}, done=False)
    form = await request.form(); check(request, form.get("token", ""))
    if form.get("website"): return page(request, "post.html", errors=[], v={}, done=True)
    v = {k: clean(str(form.get(k, "")), 2000) for k in ["title", "district", "place", "kind", "area", "unit", "price", "description", "owner_name", "owner_phone", "owner_address"]}
    errors = []
    if len(v["title"]) < 8: errors.append("Give the listing a clear title (at least 8 characters).")
    if v["district"] not in DISTRICTS: errors.append("Choose a district.")
    if len(v["place"]) < 2: errors.append("Enter the village or area.")
    if v["kind"] not in KINDS: errors.append("Choose a property type.")
    if v["unit"] not in UNITS: errors.append("Choose an area unit.")
    try: area = float(v["area"]); assert 0 < area < 1e7
    except Exception: errors.append("Enter a valid area."); area = 0
    try: price = int(re.sub(r"[,\s₹]", "", v["price"])); assert 0 < price < 10**11
    except Exception: errors.append("Enter the asking price in rupees."); price = 0
    ph = valid_phone(v["owner_phone"])
    if not ph: errors.append("Enter a valid 10-digit mobile number.")
    if len(v["owner_name"]) < 2: errors.append("Enter your name.")
    if len(v["owner_address"]) < 8: errors.append("Enter your full address (village, taluk, district, PIN).")
    photo = ""; docs = []
    if not errors:
        try:
            photo = save_photo(form.get("photo"))
            for key in DOC_LABELS:
                d = save_doc(form.get(key))
                if d: docs.append((key, *d))
        except ValueError as e:
            errors.append(str(e))
            if photo: (UPLOADS / photo).unlink(missing_ok=True)
            for _, n, _o in docs: (PRIVATE / n).unlink(missing_ok=True)
    if errors: return page(request, "post.html", 422, errors=errors, v=v, done=False)
    with Db() as db:
        p = Property(title=v["title"], district=v["district"], place=v["place"], kind=v["kind"], area=area, unit=v["unit"],
                     price=price, description=v["description"], photo=photo, owner_name=v["owner_name"], owner_phone=ph,
                     owner_address=v["owner_address"])
        db.add(p); db.flush()
        for key, n, o in docs: db.add(Document(property_id=p.id, label=DOC_LABELS[key], filename=n, original=o))
        db.commit()
    return page(request, "post.html", errors=[], v={}, done=True)

@app.api_route("/contact", methods=["GET", "POST"])
async def contact(request: Request):
    if request.method == "GET": return page(request, "contact.html", errors=[], v={}, done=False)
    form = await request.form(); check(request, form.get("token", ""))
    if form.get("website"): return page(request, "contact.html", errors=[], v={}, done=True)
    v = dict(name=clean(str(form.get("name", "")), 80), phone=str(form.get("phone", "")), message=clean(str(form.get("message", "")), 1500)); errors = []
    ph = valid_phone(v["phone"])
    if len(v["name"]) < 2: errors.append("Please enter your name.")
    if not ph: errors.append("Enter a valid 10-digit mobile number.")
    if len(v["message"]) < 5: errors.append("Tell us a little about what you need.")
    if errors: return page(request, "contact.html", 422, errors=errors, v=v, done=False)
    with Db() as db: db.add(Enquiry(property_id=None, name=v["name"], phone=ph, message=v["message"])); db.commit()
    return page(request, "contact.html", errors=[], v={}, done=True)

# ---------- admin ----------
_tries: dict[str, list[float]] = {}

@app.api_route("/admin/login", methods=["GET", "POST"])
async def login(request: Request):
    if request.method == "GET": return page(request, "login.html", error="")
    form = await request.form(); check(request, form.get("token", ""))
    ip = request.client.host if request.client else "?"
    recent = [t for t in _tries.get(ip, []) if time.time() - t < 600]
    if len(recent) >= 5: return page(request, "login.html", 429, error="Too many attempts. Wait 10 minutes.")
    ok = hmac.compare_digest(str(form.get("username", "")), ADMIN_USER) & hmac.compare_digest(str(form.get("password", "")), ADMIN_PASSWORD)
    if not ok:
        _tries[ip] = recent + [time.time()]; return page(request, "login.html", 401, error="Wrong username or password.")
    request.session.clear(); request.session["admin"] = True
    return RedirectResponse("/admin", 303)

def need_admin(request: Request):
    if not request.session.get("admin"): raise HTTPException(401, "Please sign in as admin.")

@app.get("/admin")
def dashboard(request: Request):
    if not request.session.get("admin"): return RedirectResponse("/admin/login", 303)
    with Db() as db:
        props = db.scalars(select(Property).order_by(Property.status.desc(), Property.created.desc())).all()
        enq = db.scalars(select(Enquiry).order_by(Enquiry.created.desc()).limit(100)).all()
    docs_by = {}
    with Db() as db:
        for d in db.scalars(select(Document)).all(): docs_by.setdefault(d.property_id, []).append(d)
    counts = {s: sum(1 for p in props if p.status == s) for s in ("pending", "live", "rejected")}
    titles = {p.id: p.title for p in props}
    return page(request, "admin.html", props=props, enq=enq, counts=counts, titles=titles, docs_by=docs_by)

@app.post("/admin/property/{pid}/{action}")
def act(request: Request, pid: int, action: str, token: str = Form("")):
    need_admin(request); check(request, token)
    with Db() as db:
        p = db.get(Property, pid)
        if not p: raise HTTPException(404, "Not found")
        if action == "approve": p.status = "live"
        elif action == "reject": p.status = "rejected"
        elif action == "delete":
            if p.photo: (UPLOADS / p.photo).unlink(missing_ok=True)
            for d in db.scalars(select(Document).where(Document.property_id == pid)).all():
                (PRIVATE / d.filename).unlink(missing_ok=True); db.delete(d)
            db.delete(p)
        else: raise HTTPException(400, "Unknown action")
        db.commit()
    return RedirectResponse("/admin", 303)

@app.get("/admin/doc/{did}")
def download_doc(request: Request, did: int):
    need_admin(request)  # documents are private: admin session required
    with Db() as db: d = db.get(Document, did)
    if not d or not (PRIVATE / d.filename).exists(): raise HTTPException(404, "Document not found")
    return FileResponse(PRIVATE / d.filename, filename=d.original)

@app.post("/admin/enquiry/{eid}/delete")
def del_enquiry(request: Request, eid: int, token: str = Form("")):
    need_admin(request); check(request, token)
    with Db() as db:
        e = db.get(Enquiry, eid)
        if e: db.delete(e); db.commit()
    return RedirectResponse("/admin#enquiries", 303)

@app.post("/admin/logout")
def logout(request: Request, token: str = Form("")):
    check(request, token); request.session.clear(); return RedirectResponse("/", 303)

@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    return page(request, "error.html", exc.status_code, code=exc.status_code, msg=exc.detail)
