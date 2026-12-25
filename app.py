import csv, os, sqlite3, datetime as dt
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify

app = Flask(__name__)
app.secret_key = "bloodconnect"
BASE = os.path.dirname(os.path.abspath(__file__))
# Vercel ka filesystem read-only hota hai, sirf /tmp likhne ke liye hai
DB = "/tmp/database.db" if os.environ.get("VERCEL") else os.path.join(BASE, "database.db")
GROUPS = ["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"]
CRITICAL_BELOW, LIMITED_BELOW = 8, 20  # units per city


def db():
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    return c


def init_db():
    if os.path.exists(DB):
        return
    c = db()
    for t in ["donors", "hospitals", "blood_stock", "blood_requests", "monthly_statistics"]:
        with open(os.path.join(BASE, "data", t + ".csv"), newline="", encoding="utf-8") as f:
            r = csv.DictReader(f)
            cols = r.fieldnames
            c.execute(f"CREATE TABLE {t} ({', '.join(x + ' NUMERIC' for x in cols)})")
            c.executemany(f"INSERT INTO {t} VALUES ({','.join('?' * len(cols))})",
                          [[row[k] for k in cols] for row in r])
    c.commit(); c.close()


def status(units, n=1):
    if units < CRITICAL_BELOW * n: return "Critical"
    if units < LIMITED_BELOW * n: return "Limited"
    return "Available"


def stock_data(city=None):
    c = db()
    q = "SELECT blood_group, SUM(units_available) u FROM blood_stock "
    if city:
        rows = c.execute(q + "WHERE city=? GROUP BY blood_group", (city,)).fetchall(); n = 1
    else:
        rows = c.execute(q + "GROUP BY blood_group").fetchall()
        n = c.execute("SELECT COUNT(DISTINCT city) FROM blood_stock").fetchone()[0]
    c.close()
    d = {r["blood_group"]: r["u"] for r in rows}
    return [{"blood_group": g, "units": d.get(g, 0), "status": status(d.get(g, 0), n)} for g in GROUPS]


def cities():
    c = db()
    r = [x[0] for x in c.execute("SELECT DISTINCT city FROM blood_stock ORDER BY city")]
    c.close(); return r


@app.route("/")
def home():
    c = db()
    s = {"donors": c.execute("SELECT COUNT(*) FROM donors").fetchone()[0],
         "hospitals": c.execute("SELECT COUNT(*) FROM hospitals").fetchone()[0],
         "units": c.execute("SELECT SUM(units_collected) FROM monthly_statistics").fetchone()[0],
         "requests": c.execute("SELECT COUNT(*) FROM blood_requests").fetchone()[0]}
    c.close()
    return render_template("index.html", s=s, stock=stock_data()[:4])


@app.route("/donors")
def donors():
    g, city = request.args.get("group", ""), request.args.get("city", "")
    q, a = "SELECT * FROM donors WHERE available='Yes'", []
    if g: q += " AND blood_group=?"; a.append(g)
    if city: q += " AND city=?"; a.append(city)
    c = db()
    rows = c.execute(q + " ORDER BY total_donations DESC LIMIT 60", a).fetchall()
    c.close()
    return render_template("donors.html", rows=rows, groups=GROUPS, cities=cities(), g=g, city=city)


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        f = request.form
        c = db()
        n = c.execute("SELECT COUNT(*) FROM donors").fetchone()[0] + 1
        prov = c.execute("SELECT province FROM donors WHERE city=? LIMIT 1", (f["city"],)).fetchone()
        c.execute("INSERT INTO donors VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (f"D{n:04d}", f["name"], f["age"], f["gender"], f["blood_group"], f["city"],
                   prov[0] if prov else "", f["area"], f["phone"], f["weight"], "", 0, "Yes",
                   dt.date.today().isoformat()))
        c.commit(); c.close()
        flash("Thank you! You are now registered as a donor.")
        return redirect(url_for("register"))
    return render_template("register.html", groups=GROUPS, cities=cities())


@app.route("/request", methods=["GET", "POST"])
def request_blood():
    c = db()
    if request.method == "POST":
        f = request.form
        h = c.execute("SELECT name, city FROM hospitals WHERE hospital_id=?", (f["hospital_id"],)).fetchone()
        n = c.execute("SELECT COUNT(*) FROM blood_requests").fetchone()[0] + 1
        c.execute("INSERT INTO blood_requests VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                  (f"R{n:04d}", f["patient"], f["blood_group"], f["units"], f["hospital_id"], h["name"],
                   h["city"], f["urgency"], f["reason"], f["phone"], dt.date.today().isoformat(), "Pending"))
        c.commit(); c.close()
        flash(f"Request R{n:04d} submitted. Hospital and donors will be notified.")
        return redirect(url_for("request_blood"))
    hospitals = c.execute("SELECT hospital_id, name, city FROM hospitals ORDER BY city, name").fetchall()
    recent = c.execute("SELECT * FROM blood_requests ORDER BY request_id DESC LIMIT 8").fetchall()
    c.close()
    crit = [x["blood_group"] for x in stock_data() if x["status"] == "Critical"]
    return render_template("request.html", groups=GROUPS, hospitals=hospitals, recent=recent, crit=crit)


@app.route("/stock")
def stock_page():
    return render_template("stock.html", cities=cities())


@app.route("/api/stock")
def api_stock():
    return jsonify(stock_data(request.args.get("city")))


@app.route("/stats")
def stats():
    c = db()
    monthly = c.execute("SELECT * FROM monthly_statistics ORDER BY month").fetchall()
    dist = c.execute("SELECT blood_group, COUNT(*) n FROM donors GROUP BY blood_group ORDER BY n DESC").fetchall()
    reqs = c.execute("SELECT status, COUNT(*) n FROM blood_requests GROUP BY status").fetchall()
    bycity = c.execute("SELECT city, COUNT(*) n FROM donors GROUP BY city ORDER BY n DESC LIMIT 6").fetchall()
    c.close()
    return render_template("stats.html", monthly=monthly, dist=dist, reqs=reqs, bycity=bycity)


@app.route("/about")
def about():
    return render_template("about.html")


init_db()
if __name__ == "__main__":
    app.run(debug=True)
