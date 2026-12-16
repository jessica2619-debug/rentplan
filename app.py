from flask import Flask, render_template, request, redirect, url_for, flash
import os
import mysql.connector
from mysql.connector import Error
from math import erf, sqrt

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "rentplan-local-demo")

DB_CONFIG = {
    "host": os.getenv("DB_HOST", "localhost"),
    "user": os.getenv("DB_USER", "root"),
    "password": os.getenv("DB_PASSWORD", ""),
    "database": os.getenv("DB_NAME", "penyewaan_kendaraan"),
    "port": int(os.getenv("DB_PORT", "3306")),
    "autocommit": False
}

def connect():
    config = DB_CONFIG.copy()

    # Jika menggunakan database cloud, aktifkan verifikasi SSL.
    if config["host"] not in ("localhost", "127.0.0.1"):
        ca_file = os.getenv(
            "DB_SSL_CA",
            os.path.join(
                os.path.dirname(os.path.abspath(__file__)),
                "isrgrootx1.pem"
            )
        )

        if not os.path.isfile(ca_file):
            raise FileNotFoundError(
                f"Sertifikat SSL tidak ditemukan: {ca_file}"
            )

        config.update({
            "ssl_ca": ca_file,
            "ssl_verify_cert": True,
            "ssl_verify_identity": True
        })

    return mysql.connector.connect(**config)

def load_data():
    conn = connect()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT * FROM projects ORDER BY id LIMIT 1")
    project = cur.fetchone()
    if not project:
        cur.close(); conn.close()
        raise ValueError("Tabel projects belum memiliki data proyek.")
    cur.execute("""
        SELECT a.*,
          COALESCE(GROUP_CONCAT(p.activity_code ORDER BY p.activity_code SEPARATOR ', '), '-') predecessors
        FROM activities a
        LEFT JOIN activity_dependencies d ON d.activity_id=a.id
        LEFT JOIN activities p ON p.id=d.predecessor_id
        WHERE a.project_id=%s
        GROUP BY a.id ORDER BY a.activity_code
    """, (project["id"],))
    activities = cur.fetchall()
    cur.close(); conn.close()
    if not activities:
        raise ValueError("Belum ada aktivitas pada tabel activities.")
    return project, activities

def schedule(activities, duration_field="duration_cpm"):
    items = {a["activity_code"]: dict(a) for a in activities}
    preds = {c: ([] if a["predecessors"] == "-" else a["predecessors"].split(", "))
             for c, a in items.items()}
    succ = {c: [] for c in items}
    indegree = {c: len(preds[c]) for c in items}
    for c, ps in preds.items():
        for p in ps:
            if p not in items:
                raise ValueError(f"Predecessor {p} pada aktivitas {c} tidak ditemukan.")
            succ[p].append(c)
    ready = sorted(c for c in items if indegree[c] == 0)
    order = []
    while ready:
        c = ready.pop(0)
        order.append(c)
        for nxt in sorted(succ[c]):
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                ready.append(nxt)
                ready.sort()
    if len(order) != len(items):
        raise ValueError("Hubungan aktivitas membentuk siklus. Periksa activity_dependencies.")
    for c in order:
        d = float(items[c].get(duration_field) or 0)
        items[c]["ES"] = max((items[p]["EF"] for p in preds[c]), default=0)
        items[c]["EF"] = items[c]["ES"] + d
    total = max(x["EF"] for x in items.values())
    for c in reversed(order):
        d = float(items[c].get(duration_field) or 0)
        items[c]["LF"] = min((items[s]["LS"] for s in succ[c]), default=total)
        items[c]["LS"] = items[c]["LF"] - d
        items[c]["slack"] = items[c]["LS"] - items[c]["ES"]
        items[c]["critical"] = abs(items[c]["slack"]) < 1e-8
    result = [items[c] for c in order]
    return result, total, [x["activity_code"] for x in result if x["critical"]]

def pert(activities):
    rows = []
    for a in activities:
        x = dict(a)
        aa, mm, bb = float(x["optimistic"]), float(x["most_likely"]), float(x["pessimistic"])
        x["te"] = (aa + 4*mm + bb) / 6
        x["variance"] = ((bb-aa)/6)**2
        rows.append(x)
    result, total, critical = schedule(rows, "te")
    by_code = {x["activity_code"]: x for x in result}
    variance = sum(by_code[c]["variance"] for c in critical)
    return result, total, critical, variance, sqrt(variance)

def chance(target, mean, sd):
    if sd == 0:
        return (1.0 if target >= mean else 0.0), None
    z = (target-mean)/sd
    return 0.5*(1+erf(z/sqrt(2))), z



def critical_paths(schedule_rows):
    """Mengembalikan jalur kritis berurutan; menangani lebih dari satu jalur."""
    by_code = {x["activity_code"]: x for x in schedule_rows}
    preds = {c: ([] if x.get("predecessors", "-") == "-" else
                 [v.strip() for v in x["predecessors"].split(",") if v.strip()])
             for c, x in by_code.items()}
    succ = {c: [] for c in by_code}
    for c, ps in preds.items():
        for p in ps:
            if p in succ:
                succ[p].append(c)
    critical = {c for c, x in by_code.items() if x.get("critical")}
    starts = [c for c in by_code if c in critical and
              not any(p in critical and abs(by_code[p]["EF"]-by_code[c]["ES"]) < 1e-7
                      for p in preds[c])]
    paths = []
    def walk(code, path):
        next_nodes = [n for n in succ[code] if n in critical and
                      abs(by_code[code]["EF"]-by_code[n]["ES"]) < 1e-7]
        if not next_nodes:
            paths.append(path)
            return
        for nxt in next_nodes:
            walk(nxt, path+[nxt])
    for start_code in starts:
        walk(start_code,[start_code])
    return [" â†’ ".join(p) for p in paths]

def aon_svg(schedule_rows, critical_codes, duration_field="duration_cpm", time_field="ES"):
    """Membuat diagram AON SVG berdasarkan predecessor dan urutan hasil penjadwalan."""
    from html import escape
    items = {x["activity_code"]: x for x in schedule_rows}
    preds = {c: ([] if x.get("predecessors", "-") == "-" else
                 [v.strip() for v in x["predecessors"].split(",") if v.strip()])
             for c, x in items.items()}
    levels = {}
    for x in schedule_rows:
        code = x["activity_code"]
        levels[code] = max((levels.get(p, 0) + 1 for p in preds[code]), default=0)
    columns = {}
    for code, level in levels.items():
        columns.setdefault(level, []).append(code)
    max_level = max(columns) if columns else 0
    max_rows = max((len(v) for v in columns.values()), default=1)
    node_w, node_h, gap_x, gap_y = 150, 150, 65, 45
    width = 48 + (max_level + 1) * (node_w + gap_x)
    height = max(190, 48 + max_rows * (node_h + gap_y))
    positions = {}
    for level, codes in columns.items():
        total_h = len(codes) * node_h + max(0, len(codes)-1) * gap_y
        start_y = (height-total_h)/2
        for i, code in enumerate(sorted(codes)):
            positions[code] = (24 + level*(node_w+gap_x), start_y+i*(node_h+gap_y))
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}px" height="{height}px" viewBox="0 0 {width} {height}" role="img" aria-label="Diagram AON simulasi">']
    parts.append('<defs><marker id="arrowRent" markerWidth="8" markerHeight="8" refX="7" refY="3" orient="auto"><path d="M0,0 L0,6 L7,3 z" fill="#91a0b3"/></marker></defs>')
    # Garis ketergantungan digambar lebih dahulu agar berada di belakang node.
    for code, ps in preds.items():
        x2, y2 = positions[code]
        for p in ps:
            if p not in positions: 
                continue
            x1, y1 = positions[p]
            sx, sy = x1+node_w, y1+node_h/2
            ex, ey = x2, y2+node_h/2
            mid = (sx+ex)/2
            parts.append(f'<path d="M{sx:.1f},{sy:.1f} C{mid:.1f},{sy:.1f} {mid:.1f},{ey:.1f} {ex-5:.1f},{ey:.1f}" fill="none" stroke="#91a0b3" stroke-width="1.8" marker-end="url(#arrowRent)"/>')
    for code, x in items.items():
        px, py = positions[code]
        critical = code in critical_codes
        fill = "#fff1f1" if critical else "#edf4ff"
        stroke = "#c84d55" if critical else "#6e91c0"
        dur = float(x.get(duration_field, x.get("duration_cpm", 0)) or 0)
        es = float(x.get("ES", 0) or 0)
        ef = float(x.get("EF", 0) or 0)
        name = escape(str(x.get("activity_name", "")))
        parts.append(f'<circle cx="{px+node_w/2}" cy="{py+node_h/2}" r="70" fill="{fill}" stroke="{stroke}" stroke-width="2"/>')
        parts.append(f'<text x="{px+node_w/2}" y="{py+55}" text-anchor="middle" font-family="Arial,sans-serif" font-size="13" font-weight="700" fill="#20324b">{escape(code)} Â· {dur:g} hari</text>')
        # Potong nama agar node tetap rapi.
        short = name if len(name) <= 23 else name[:21] + "â€¦"
        parts.append(f'<text x="{px+node_w/2}" y="{py+77}" text-anchor="middle" font-family="Arial,sans-serif" font-size="10" fill="#40536c">{short}</text>')
        parts.append(f'<text x="{px+node_w/2}" y="{py+99}" text-anchor="middle" font-family="Arial,sans-serif" font-size="10" fill="#65758a">ES {es:.1f} | EF {ef:.1f}</text>')
    parts.append("</svg>")
    return "".join(parts)


def page(template, **extra):
    project, activities = load_data()
    return render_template(template, project=project, activities=activities, **extra)

@app.route("/")
def dashboard():
    try:
        project, activities = load_data()
        cpm, cd, cp = schedule(activities)
        _, pd, pp, var, sd = pert(activities)
        return render_template("dashboard.html", project=project, activities=activities,
            cpm_duration=cd, pert_duration=pd, cpm_critical=cp, pert_critical=pp, sigma=sd)
    except (Error, ValueError) as e:
        return render_template("error.html", message=str(e)), 500

@app.route("/project")
def project_page():
    try:
        project, activities = load_data()
        return render_template("project.html", project=project, activities=activities)
    except (Error, ValueError) as e:
        return render_template("error.html", message=str(e)), 500

@app.route("/activities", methods=["GET", "POST"])
def activities_page():
    try:
        project, activities = load_data()
        if request.method == "POST":
            code = request.form["activity_code"].strip().upper()
            name = request.form["activity_name"].strip()
            d, a, m, b = [float(request.form[k]) for k in
                          ("duration_cpm", "optimistic", "most_likely", "pessimistic")]
            if not code or not name or min(d,a,m,b) < 0 or not a <= m <= b:
                flash("Periksa data aktivitas. Nilai PERT harus a â‰¤ m â‰¤ b.", "danger")
            else:
                conn=connect(); cur=conn.cursor()
                cur.execute("""INSERT INTO activities
                  (project_id,activity_code,activity_name,duration_cpm,optimistic,most_likely,pessimistic,notes)
                  VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
                  (project["id"],code,name,d,a,m,b,"Ditambahkan dari aplikasi"))
                conn.commit(); cur.close(); conn.close()
                flash("Aktivitas berhasil ditambahkan. Hubungan predecessor perlu diatur di database.", "success")
                return redirect(url_for("activities_page"))
        return render_template("activities.html", project=project, activities=activities)
    except (Error, ValueError, KeyError) as e:
        return render_template("error.html", message=str(e)), 500

@app.route("/cpm")
def cpm_page():
    try:
        p,a=load_data(); rows,total,critical=schedule(a)
        return render_template("cpm.html",project=p,activities=a,schedule=rows,duration=total,critical=critical)
    except (Error,ValueError) as e:
        return render_template("error.html",message=str(e)),500

@app.route("/pert")
def pert_page():
    try:
        p,a=load_data(); rows,total,critical,var,sd=pert(a)
        target=float(request.args.get("target",p["target_days"]))
        prob,z=chance(target,total,sd)
        return render_template("pert.html",project=p,activities=a,schedule=rows,duration=total,
            critical=critical,variance=var,sigma=sd,target=target,probability=prob,z=z)
    except (Error,ValueError) as e:
        return render_template("error.html",message=str(e)),500

@app.route("/network")
def network_page():
    try:
        p,a=load_data(); rows,total,critical=schedule(a)
        return render_template("network.html",project=p,activities=a,schedule=rows,duration=total,critical=critical,aon_diagram=aon_svg(rows,critical))
    except (Error,ValueError) as e:
        return render_template("error.html",message=str(e)),500

@app.route("/gantt")
def gantt_page():
    try:
        p,a=load_data(); rows,total,critical=schedule(a)
        return render_template("gantt.html",project=p,activities=a,schedule=rows,duration=total,critical=critical)
    except (Error,ValueError) as e:
        return render_template("error.html",message=str(e)),500

@app.route("/simulation",methods=["GET","POST"])
def simulation_page():
    try:
        p,a=load_data()
        simulation_result = None
        if request.method=="POST":
            code=request.form["activity_code"]
            delay=float(request.form["delay_days"])
            original=next((x for x in a if x["activity_code"]==code),None)
            if original is None or delay <= 0:
                flash("Pilih aktivitas yang benar dan isi keterlambatan lebih dari 0 hari.","danger")
            else:
                # Asumsi simulasi: keterlambatan bersifat tambahan dan menaikkan
                # durasi CPM serta ketiga estimasi PERT (a, m, b) aktivitas terpilih.
                changed=[dict(x) for x in a]
                for x in changed:
                    if x["activity_code"]==code:
                        x["duration_cpm"]=float(x["duration_cpm"] or 0)+delay
                        x["optimistic"]=float(x["optimistic"] or 0)+delay
                        x["most_likely"]=float(x["most_likely"] or 0)+delay
                        x["pessimistic"]=float(x["pessimistic"] or 0)+delay

                old_cpm,old_cd,old_cp=schedule(a)
                new_cpm,new_cd,new_cp=schedule(changed)
                old_paths=critical_paths(old_cpm)
                new_paths=critical_paths(new_cpm)
                old_pert,old_pd,old_pp,old_var,old_sd=pert(a)
                new_pert,new_pd,new_pp,new_var,new_sd=pert(changed)
                target=float(p["target_days"])
                old_prob,old_z=chance(target,old_pd,old_sd)
                new_prob,new_z=chance(target,new_pd,new_sd)

                desc=request.form.get("description","").strip()
                if not desc:
                    desc=f"Keterlambatan {delay:g} hari pada aktivitas {code}."
                conn=connect(); cur=conn.cursor()
                cur.execute("""INSERT INTO simulation_scenarios
                  (project_id,scenario_name,description,activity_code,original_duration,new_duration)
                  VALUES (%s,%s,%s,%s,%s,%s)""",
                  (p["id"],"Simulasi keterlambatan "+code,desc,code,
                   float(original["duration_cpm"]),float(original["duration_cpm"])+delay))
                sid=cur.lastrowid
                cur.execute("""INSERT INTO simulation_results
                  (scenario_id,project_duration,critical_path,result_analysis)
                  VALUES (%s,%s,%s,%s)""",
                  (sid,new_cd,"; ".join(new_paths),
                   f"Keterlambatan {delay:g} hari pada aktivitas {code}. Durasi CPM proyek berubah dari {old_cd:g} menjadi {new_cd:g} hari."))
                conn.commit(); cur.close(); conn.close()

                simulation_result = {
                    "code": code, "delay": delay, "description": desc,
                    "old_cpm": old_cpm, "new_cpm": new_cpm,
                    "old_cd": old_cd, "new_cd": new_cd,
                    "old_cp": old_cp, "new_cp": new_cp,
                    "old_paths": old_paths, "new_paths": new_paths,
                    "old_pert": old_pert, "new_pert": new_pert,
                    "old_pd": old_pd, "new_pd": new_pd,
                    "old_pp": old_pp, "new_pp": new_pp,
                    "old_var": old_var, "new_var": new_var,
                    "old_sd": old_sd, "new_sd": new_sd,
                    "old_prob": old_prob, "new_prob": new_prob,
                    "target": target,
                    "aon_before": aon_svg(old_cpm, old_cp),
                    "aon_after": aon_svg(new_cpm, new_cp),
                }
                flash("Simulasi keterlambatan berhasil dihitung. Data aktivitas asli tidak diubah.","success")

        conn=connect(); cur=conn.cursor(dictionary=True)
        cur.execute("""SELECT s.*,r.project_duration,r.critical_path,r.result_analysis
          FROM simulation_scenarios s LEFT JOIN simulation_results r ON r.scenario_id=s.id
          WHERE s.project_id=%s ORDER BY s.id DESC""",(p["id"],))
        scenarios=cur.fetchall(); cur.close(); conn.close()
        return render_template("simulation.html",project=p,activities=a,
            scenarios=scenarios,simulation_result=simulation_result)
    except (Error,ValueError,KeyError) as e:
        return render_template("error.html",message=str(e)),500

@app.route("/report")
def report_page():
    try:
        p,a=load_data(); _,cd,cp=schedule(a); _,pd,pp,var,sd=pert(a)
        prob,z=chance(float(p["target_days"]),pd,sd)
        return render_template("report.html",project=p,activities=a,cpm_duration=cd,cpm_critical=cp,
          pert_duration=pd,pert_critical=pp,variance=var,sigma=sd,probability=prob,z=z)
    except (Error,ValueError) as e:
        return render_template("error.html",message=str(e)),500

@app.route("/test-db")
def test_db():
    try:
        conn=connect(); cur=conn.cursor(); cur.execute("SHOW TABLES")
        names=[r[0] for r in cur.fetchall()]; cur.close(); conn.close()
        return "<h2>Koneksi database berhasil</h2><ul>"+"".join(f"<li>{n}</li>" for n in names)+"</ul><a href='/'>Dashboard</a>"
    except Error as e:
        return f"<h2>Koneksi gagal</h2><pre>{e}</pre>",500

if __name__=="__main__":
    app.run(host="0.0.0.0",port=int(os.getenv("PORT",5001)),debug=False)

