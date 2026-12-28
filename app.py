"""Parte técnico digital con firma para GLPI (API REST).

El PDF replica una planilla de servicio técnico en papel (ver build_pdf).

Flujo:
  1. El técnico entra con su usuario/contraseña de GLPI (cada acción queda a su nombre).
  2. Elige el ticket, completa el parte; firman el técnico y el cliente en pantalla.
  3. La app genera el PDF, lo sube a GLPI como Documento, lo vincula al ticket
     y agrega un seguimiento (y una tarea con el tiempo trabajado, si hay horarios).
"""
import base64
import html
import io
import json
import os
import re
import secrets
import smtplib
import unicodedata
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from functools import wraps
from zoneinfo import ZoneInfo

import requests
from flask import (Flask, abort, flash, redirect, render_template, request,
                   session, url_for)
from PIL import Image
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas as rl_canvas


# --------------------------------------------------------------------------
# Configuración (todo por variables de entorno, ver .env.example)
# --------------------------------------------------------------------------
def env(name, default=None, required=False):
    value = os.environ.get(name, default)
    if isinstance(value, str):
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1].strip()
    if required and not value:
        raise RuntimeError(f"Falta la variable de entorno {name} (revisá tu archivo .env)")
    return value


GLPI_URL = env("GLPI_URL", required=True).rstrip("/")          # .../apirest.php
if not GLPI_URL.endswith("apirest.php"):
    if GLPI_URL.endswith("/api.php"):
        GLPI_URL = GLPI_URL[:-len("/api.php")] + "/apirest.php"
    else:
        GLPI_URL = f"{GLPI_URL}/apirest.php"
APP_TOKEN = env("GLPI_APP_TOKEN", required=True)
SECRET_KEY = env("SECRET_KEY", required=True)
GLPI_PUBLIC_URL = (env("GLPI_PUBLIC_URL", "") or "").rstrip("/")  # solo para links
VERIFY_TLS = env("GLPI_VERIFY_TLS", "1") != "0"
COMPANY_NAME = env("COMPANY_NAME", "Mi Empresa")
# Encabezado del PDF (líneas separadas por |). Configuralo en .env.
COMPANY_ADDRESS = [x.strip() for x in env(
    "COMPANY_ADDRESS",
    "Departamento Técnico|Calle Principal 123|Ciudad|País").split("|") if x.strip()]
COMPANY_EMAIL = env("COMPANY_EMAIL", "soporte@tuempresa.com")
DOC_CATEGORY_ID = env("GLPI_DOC_CATEGORY_ID", "")
GLPI_UPLOAD_USER_TOKEN = env("GLPI_UPLOAD_USER_TOKEN", "")
GLPI_FIELDS_CONTAINER = env("GLPI_FIELDS_CONTAINER", "")
GLPI_FIELDS_CONTAINER_ID = env("GLPI_FIELDS_CONTAINER_ID", "")
GLPI_FIELD_COMIENZO = env("GLPI_FIELD_COMIENZO", "")
GLPI_FIELD_REINICIO = env("GLPI_FIELD_REINICIO", "")
GLPI_FIELD_FINALIZACION = env("GLPI_FIELD_FINALIZACION", "")
FOLLOWUP_HTML = env("FOLLOWUP_HTML", "1") != "0"
COOKIE_SECURE = env("COOKIE_SECURE", "0") == "1"

# Configuración de correo para notificación al cliente (SMTP)
SMTP_HOST = env("SMTP_HOST", "")
SMTP_PORT = int(env("SMTP_PORT", "587"))
SMTP_USER = env("SMTP_USER", "")
SMTP_PASSWORD = env("SMTP_PASSWORD", "")
SMTP_FROM = env("SMTP_FROM", COMPANY_EMAIL or "soporte@tuempresa.com")
SMTP_TLS = env("SMTP_TLS", "1") != "0"
SMTP_SSL = env("SMTP_SSL", "0") == "1"


def send_parte_email(to_emails, tid, pdf_bytes, filename, ticket_title, tech_name):
    """Envía el PDF del parte por correo a los destinatarios especificados."""
    if not SMTP_HOST:
        return False, "SMTP no está configurado (definí SMTP_HOST en el archivo .env)."
    valid_emails = [e.strip() for e in to_emails if e and "@" in e]
    if not valid_emails:
        return False, "No se indicaron destinatarios válidos."

    msg = EmailMessage()
    msg["Subject"] = f"Parte técnico digital - Ticket #{tid} - {COMPANY_NAME}"
    msg["From"] = SMTP_FROM
    msg["To"] = ", ".join(valid_emails)

    body = (
        f"Estimado cliente,\n\n"
        f"Adjuntamos el parte de servicio técnico digital correspondiente al Ticket #{tid} ({ticket_title}).\n"
        f"Atendido por el técnico: {tech_name}.\n\n"
        f"Saludos cordiales,\n"
        f"{COMPANY_NAME}\n"
        f"{COMPANY_EMAIL}\n"
    )
    msg.set_content(body)

    msg.add_attachment(
        pdf_bytes,
        maintype="application",
        subtype="pdf",
        filename=filename
    )

    try:
        pwd = SMTP_PASSWORD.strip()
        if "gmail.com" in SMTP_HOST.lower():
            pwd = pwd.replace(" ", "")

        if SMTP_SSL:
            with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=20) as server:
                if SMTP_USER and pwd:
                    server.login(SMTP_USER, pwd)
                server.send_message(msg)
        else:
            with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=20) as server:
                if SMTP_TLS:
                    server.starttls()
                if SMTP_USER and pwd:
                    server.login(SMTP_USER, pwd)
                server.send_message(msg)
        return True, None
    except Exception as exc:
        return False, str(exc)

try:
    TZ = ZoneInfo(env("TZ_NAME", "America/Argentina/Buenos_Aires"))
except Exception:  # sin base de zonas horarias: Argentina no usa horario de verano
    TZ = timezone(timedelta(hours=-3))

STATUS = {1: "Nuevo", 2: "En curso (asignado)", 3: "En curso (planificado)",
          4: "Pendiente", 5: "Resuelto", 6: "Cerrado"}

# Filas de la tabla de tiempos de la planilla: (clave, rótulo, inicia/corta el reloj)
ROWS = [("comienzo", "Comienzo", "start"), ("pend1", "Pendiente", "stop"),
        ("reinicio1", "Reinicio", "start"), ("pend2", "Pendiente", "stop"),
        ("reinicio2", "Reinicio", "start"), ("final", "Finalizado", "stop")]

app = Flask(__name__)
app.config.update(
    SECRET_KEY=SECRET_KEY,
    MAX_CONTENT_LENGTH=8 * 1024 * 1024,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=COOKIE_SECURE,
    PERMANENT_SESSION_LIFETIME=timedelta(hours=10),
)
LOGO_PATH = os.path.join(app.root_path, "static", "logo.png")
PARTNERS_PATH = os.path.join(app.root_path, "static", "partners.png")
LOGO_NAV_PATH = os.path.join(app.root_path, "static", "logo_nav.png")
LOGO_NAV_B64 = ""
if os.path.exists(LOGO_NAV_PATH):
    try:
        with open(LOGO_NAV_PATH, "rb") as _f_img:
            LOGO_NAV_B64 = base64.b64encode(_f_img.read()).decode("ascii")
    except Exception:
        pass


# --------------------------------------------------------------------------
# Cliente mínimo de la API REST de GLPI
# --------------------------------------------------------------------------
class GlpiError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


class Glpi:
    def __init__(self, session_token=None):
        self.s = requests.Session()
        self.s.verify = VERIFY_TLS
        self.s.headers["App-Token"] = APP_TOKEN
        if session_token:
            self.s.headers["Session-Token"] = session_token

    def request(self, method, path, **kw):
        kw.setdefault("timeout", 30)
        try:
            r = self.s.request(method, f"{GLPI_URL}/{path.lstrip('/')}", **kw)
        except requests.RequestException as exc:
            raise GlpiError(f"No se pudo conectar con GLPI: {exc}") from exc
        if r.status_code >= 400:
            body_preview = (r.text or "").lstrip()
            if body_preview.startswith("<!DOCTYPE") or body_preview.startswith("<html"):
                raise GlpiError(
                    f"GLPI respondió {r.status_code} con una página web en vez de la API REST "
                    f"(URL consultada: {r.url}). Verificá GLPI_URL en tu archivo .env "
                    f"(debe apuntar al /apirest.php de tu GLPI) y que la API REST esté habilitada.",
                    r.status_code
                )
            try:
                detail = r.json()
            except ValueError:
                detail = r.text[:300]
            raise GlpiError(f"GLPI respondió {r.status_code}: {detail}", r.status_code)
        try:
            return r.json() if r.content else None
        except ValueError:
            raise GlpiError("GLPI devolvió una respuesta que no es JSON. "
                            "¿La URL termina en /apirest.php?", r.status_code)

    def get(self, path, **kw):
        return self.request("GET", path, **kw)

    def post_json(self, path, payload):
        return self.request("POST", path, json={"input": payload})


def glpi_login(user, password):
    g = Glpi()
    data = g.request("GET", "initSession", auth=(user, password),
                     params={"get_full_session": "true"})
    g.s.headers["Session-Token"] = data["session_token"]
    sess = data.get("session")
    if not sess:
        sess = (g.get("getFullSession") or {}).get("session", {})
    return g, sess


def glpi():
    return Glpi(session.get("glpi_token"))


def user_display(u):
    full = " ".join(x for x in (u.get("firstname"), u.get("realname")) if x).strip()
    return full or u.get("name") or f"Usuario {u.get('id')}"


# --------------------------------------------------------------------------
# Seguridad básica: login requerido + CSRF
# --------------------------------------------------------------------------
def login_required(view):
    @wraps(view)
    def wrapper(*a, **kw):
        if not session.get("glpi_token"):
            return redirect(url_for("login", next=request.full_path.rstrip("?")))
        return view(*a, **kw)
    return wrapper


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return session["csrf"]


app.jinja_env.globals.update(csrf_token=csrf_token, company=COMPANY_NAME,
                             glpi_public_url=GLPI_PUBLIC_URL, ROWS=ROWS,
                             logo_nav_b64=LOGO_NAV_B64)


@app.before_request
def check_csrf():
    if request.method == "POST":
        sent = request.form.get("csrf", "")
        if not sent or not secrets.compare_digest(sent, session.get("csrf", "")):
            abort(400, "Formulario vencido o inválido. Recargá la página.")


@app.errorhandler(GlpiError)
def on_glpi_error(e):
    if e.status == 401:
        session.clear()
        flash("Tu sesión de GLPI venció. Volvé a ingresar.", "error")
        return redirect(url_for("login"))
    return render_template("error.html", message=str(e)), 502


@app.errorhandler(400)
@app.errorhandler(413)
def on_bad_request(e):
    return render_template("error.html", message=getattr(e, "description", str(e))), e.code


@app.errorhandler(404)
def on_404(e):
    return render_template("error.html", message=getattr(e, "description", "No encontrado")), 404


# --------------------------------------------------------------------------
# Firmas
# --------------------------------------------------------------------------
def parse_signature(data_url, quien):
    """Valida una firma (PNG en data-URL) y devuelve (png_bytes, (ancho, alto))."""
    m = re.match(r"^data:image/png;base64,([A-Za-z0-9+/=]+)$", data_url or "")
    if not m:
        raise ValueError(f"Falta la firma {quien}.")
    raw = base64.b64decode(m.group(1))
    if len(raw) > 3_000_000:
        raise ValueError(f"La firma {quien} es demasiado grande.")
    try:
        img = Image.open(io.BytesIO(raw))
        img.load()
    except Exception:
        raise ValueError(f"La firma {quien} no es una imagen válida.")
    img = img.convert("RGBA")
    alpha = img.getchannel("A")
    bbox = alpha.getbbox()
    if bbox is None or (bbox[2] - bbox[0]) + (bbox[3] - bbox[1]) < 30:
        raise ValueError(f"Falta la firma {quien} (el trazo es muy corto).")
    pad = 12
    box = (max(bbox[0] - pad, 0), max(bbox[1] - pad, 0),
           min(bbox[2] + pad, img.width), min(bbox[3] + pad, img.height))
    img = img.crop(box)
    flat = Image.new("RGB", img.size, "white")
    flat.paste(img, mask=img.getchannel("A"))
    if flat.width > 900:
        flat = flat.resize((900, max(1, round(flat.height * 900 / flat.width))))
    out = io.BytesIO()
    flat.save(out, "PNG")
    return out.getvalue(), flat.size


# --------------------------------------------------------------------------
# Tiempos
# --------------------------------------------------------------------------
def parse_dt(fecha, hora):
    try:
        return datetime.strptime(f"{fecha} {hora}", "%Y-%m-%d %H:%M")
    except ValueError:
        return None


def fmt_fecha(iso):
    try:
        return datetime.strptime(iso, "%Y-%m-%d").strftime("%d/%m/%Y")
    except ValueError:
        return ""


def worked_minutes(rows):
    """Suma los tramos Comienzo→Pendiente, Reinicio→Pendiente, Reinicio→Finalizado."""
    total, start = timedelta(), None
    for r in rows:
        dt = r["dt"]
        if dt is None:
            continue
        if r["kind"] == "start":
            start = dt
        elif start is not None:
            if dt >= start:
                total += dt - start
            start = None
    return int(total.total_seconds() // 60)


def fmt_minutes(mins):
    h, m = divmod(int(mins), 60)
    return f"{h} h {m:02d} min" if h else f"{m} min"


# --------------------------------------------------------------------------
# PDF: réplica de la planilla en papel (A4, medidas en mm desde el borde superior)
# --------------------------------------------------------------------------
PAGE_W, PAGE_H = A4
INK = colors.HexColor("#14307a")      # tinta azul de lapicera para lo completado
GREY = colors.HexColor("#444444")
RULE = colors.HexColor("#8c8c8c")
ACCENT = colors.HexColor("#df962e")   # naranja dorado oficial de la planilla a color
X1, X2 = 12, 198                      # márgenes izquierdo y derecho (simétricos en A4 = 210 mm)


def Y(top_mm):
    return PAGE_H - top_mm * mm


def wrap_words(text, font, size, first_w, other_w):
    """Parte el texto en renglones (ancho en puntos); el primero puede ser más corto."""
    out, width = [], first_w
    for para in (text or "").replace("\r", "").split("\n"):
        cur = ""
        for w in para.split(" "):
            trial = f"{cur} {w}" if cur else w
            if stringWidth(trial, font, size) <= width:
                cur = trial
                continue
            if cur:
                out.append(cur)
                width = other_w
            while stringWidth(w, font, size) > width:       # palabra más larga que el renglón
                k = len(w)
                while k > 1 and stringWidth(w[:k], font, size) > width:
                    k -= 1
                out.append(w[:k])
                w = w[k:]
                width = other_w
            cur = w
        out.append(cur)
        width = other_w
    return out


class Sheet:
    def __init__(self, c):
        self.c = c
        self.overflow = []            # (título, texto completo) de lo que no entró

    # -- primitivas ----------------------------------------------------
    def text(self, x, y, s, size=8, bold=False, color=GREY, align="l"):
        c = self.c
        c.setFillColor(color)
        c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        {"l": c.drawString, "r": c.drawRightString, "c": c.drawCentredString}[align](x * mm, Y(y), s)

    def rule(self, x1, x2, y, w=0.4, color=RULE):
        self.c.setStrokeColor(color)
        self.c.setLineWidth(w)
        self.c.line(x1 * mm, Y(y), x2 * mm, Y(y))

    def fit(self, s, max_mm, size=10, font="Helvetica"):
        """Achica la letra (hasta 6 pt) y, si aun no entra, recorta con …"""
        s = s or ""
        while size > 6 and stringWidth(s, font, size) > max_mm * mm:
            size -= 0.5
        while len(s) > 1 and stringWidth(s, font, size) > max_mm * mm:
            s = s[:-2] + "…"
        return s, size

    def field(self, label, x, x_end, y, value, size=10):
        """Rótulo + línea + valor, como en la planilla."""
        self.text(x, y, label, 8)
        lx = x + stringWidth(label, "Helvetica", 8) / mm + 1.2
        self.rule(lx, x_end, y + 0.9)
        s, sz = self.fit(value, x_end - lx - 2, size)
        self.text(lx + 1.2, y, s, sz, color=INK)

    def ruled(self, title, label, x1, x2, ys, value, size=9.5, label_color=GREY):
        """Renglones rayados con texto. Si no entra todo, marca 'continúa' y lo anexa."""
        for y in ys:
            self.rule(x1, x2, y + 0.9)
        if label:
            self.text(x1 + 1, ys[0], label, 8, color=label_color)
        lw = (stringWidth(label, "Helvetica", 8) + 4 * mm / 1.0) if label else 0
        first_w = (x2 - x1) * mm - lw - 2 * mm
        other_w = (x2 - x1) * mm - 2 * mm
        lines = wrap_words(value, "Helvetica", size, first_w, other_w)
        if len(lines) > len(ys):
            self.overflow.append((title, value))
            lines = lines[:len(ys)]
            more = " … (sigue en hoja 2)"
            last = lines[-1]
            width = first_w if len(ys) == 1 else other_w
            while last and stringWidth(last + more, "Helvetica", size) > width:
                last = last[:-1]
            lines[-1] = last + more
        for i, (y, s) in enumerate(zip(ys, lines)):
            self.text(x1 + 1 + (lw / mm if i == 0 else 0), y, s, size, color=INK)

    def image_fit(self, png, x, y_top, w, h, align="c"):
        """Dibuja una imagen dentro de la caja (mm), conservando proporción."""
        img = ImageReader(io.BytesIO(png) if isinstance(png, (bytes, bytearray)) else png)
        iw, ih = img.getSize()
        s = min(w * mm / iw, h * mm / ih)
        dw, dh = iw * s, ih * s
        px = x * mm if align == "l" else x * mm + (w * mm - dw) / 2
        self.c.drawImage(img, px, Y(y_top + h) + (h * mm - dh) / 2, dw, dh, mask="auto")


def build_pdf(d):
    buf = io.BytesIO()
    c = rl_canvas.Canvas(buf, pagesize=A4)
    c.setTitle(f"Parte técnico Nº {d['ticket_id']}")
    c.setAuthor(d["tech"])
    sh = Sheet(c)

    # ---- Encabezado ------------------------------------------------
    if os.path.exists(LOGO_PATH):
        sh.image_fit(LOGO_PATH, X1, 5, 62, 21, align="l")
    else:
        sh.text(X1, 18, COMPANY_NAME, 18, True, colors.HexColor("#333333"))
    # recuadro "X – documento no válido como factura" (centrado exacto en 105 mm)
    c.setStrokeColor(GREY)
    c.setLineWidth(0.6)
    c.rect(101.75 * mm, Y(20.5), 6.5 * mm, 6.5 * mm)
    sh.text(105.0, 18.4, "X", 9, False, colors.black, "c")
    for i, t in enumerate(("Documento", "no válido", "como factura")):
        sh.text(105.0, 24 + i * 2.7, t, 5.2, False, GREY, "c")
    # dirección a la derecha
    for i, t in enumerate(COMPANY_ADDRESS):
        sh.text(X2, 9 + i * 4.6, t, 7.2, False, GREY, "r")
    sh.text(X2, 9 + len(COMPANY_ADDRESS) * 4.6 + 2.4, COMPANY_EMAIL, 7.2, True, colors.HexColor("#222222"), "r")

    # ---- Datos del pedido ------------------------------------------
    sh.field("Fecha:", X1, 41, 43, d["fecha"])
    sh.field("Hora:", 44, 72, 43, d["hora"])
    sh.field("Nº pedido/presupuesto:", 78, X2, 43, d["pedido"])
    sh.field("Cliente:", X1, 124, 50.5, d["cliente"])
    sh.field("Dirección:", X1, 124, 58, d["direccion"])
    tid_raw = str(d["ticket_id"])
    tid_fmt = f"{int(tid_raw):05d}" if tid_raw.isdigit() else tid_raw
    sh.text(162, 57, f"Nº: {tid_fmt}", 16, True, colors.HexColor("#2f2f2f"), "c")
    sh.rule(X1, X2, 63, 1.0, ACCENT)

    # Equipos (soporte para uno o múltiples equipos)
    equipos = d.get("equipos") or []
    if not equipos and (d.get("equipo") or d.get("modelo") or d.get("serie")):
        equipos = [{"equipo": d.get("equipo", ""), "modelo": d.get("modelo", ""), "serie": d.get("serie", "")}]

    if len(equipos) <= 1:
        eq = equipos[0] if equipos else {}
        sh.field("Equipo:", X1, 70, 70, eq.get("equipo", ""))
        sh.field("Modelo:", 74, 132, 70, eq.get("modelo", ""))
        sh.field("Nº serie:", 136, X2, 70, eq.get("serie", ""))
    elif len(equipos) == 2:
        eq1, eq2 = equipos[0], equipos[1]
        sh.field("Equipo:", X1, 70, 67, eq1.get("equipo", ""), size=9)
        sh.field("Modelo:", 74, 132, 67, eq1.get("modelo", ""), size=9)
        sh.field("Nº serie:", 136, X2, 67, eq1.get("serie", ""), size=9)
        sh.field("Equipo:", X1, 70, 72.5, eq2.get("equipo", ""), size=9)
        sh.field("Modelo:", 74, 132, 72.5, eq2.get("modelo", ""), size=9)
        sh.field("Nº serie:", 136, X2, 72.5, eq2.get("serie", ""), size=9)
    else:
        eq1, eq2 = equipos[0], equipos[1]
        sh.field("Equipo:", X1, 70, 67, eq1.get("equipo", ""), size=9)
        sh.field("Modelo:", 74, 132, 67, eq1.get("modelo", ""), size=9)
        sh.field("Nº serie:", 136, X2, 67, eq1.get("serie", ""), size=9)
        extra_count = len(equipos) - 2
        sh.field("Equipo:", X1, 70, 72.5, eq2.get("equipo", ""), size=9)
        sh.field("Modelo:", 74, 132, 72.5, eq2.get("modelo", ""), size=9)
        sh.field("Nº serie:", 136, X2, 72.5, f"{eq2.get('serie', '')} (+{extra_count} en hoja 2)", size=8.5)

        eq_lines = []
        for i, e in enumerate(equipos, 1):
            eq_lines.append(f"{i}. {e.get('equipo','-')} | Modelo: {e.get('modelo','-')} | Nº serie: {e.get('serie','-')}")
        sh.overflow.append(("Equipos involucrados", "\n".join(eq_lines)))

    sh.ruled("Tipo de falla", "Tipo de falla:", X1, X2, [77.5, 84, 90.5], d["falla"])

    # ---- Cajas NOTAS y Tarea realizada (bordes y rótulos en color naranja dorado oficial) ---
    def box(top, bottom):
        c.setStrokeColor(ACCENT)
        c.setLineWidth(0.9)
        c.rect((X1 - 1) * mm, Y(bottom), (X2 - X1 + 2) * mm, (bottom - top) * mm)

    box(94, 120)
    sh.ruled("Notas", "NOTAS:", X1 + 1, X2 - 1, [99.5, 105, 110.5, 116], d["notas"], label_color=ACCENT)
    box(123, 155)
    sh.ruled("Tarea realizada", "Tarea realizada:", X1 + 1, X2 - 1,
             [128.5, 134, 139.5, 145, 150.5], d["tarea"], label_color=ACCENT)

    sh.ruled("Repuestos utilizados", "Repuestos utilizados:", X1, X2, [162, 168.5], d["repuestos"])

    # ---- Tabla de tiempos (centrada simétricamente: 32..178 mm, centro = 105 mm) -----------
    y = 178
    for r in d["rows"]:
        sh.text(32, y, r["label"], 8.5, True, colors.HexColor("#333333"))
        sh.text(55, y, "Fecha:", 8.5)
        sh.rule(66, 103, y + 0.9, 0.3)
        sh.text(67.5, y, r["fecha"], 9.5, color=INK)
        sh.text(108, y, "Hora:", 8.5)
        sh.rule(118, 146, y + 0.9, 0.3)
        sh.text(119.5, y, r["hora"], 9.5, color=INK)
        sh.text(152, y, "T.V.:", 8.5)
        sh.rule(160, 178, y + 0.9, 0.3)
        sh.text(161.5, y, r["tv"], 9.5, color=INK)
        y += 8.6

    # ---- Logos de partners (centrados simétricamente: 30..180 mm, centro = 105 mm) ---------
    if os.path.exists(PARTNERS_PATH):
        sh.image_fit(PARTNERS_PATH, 30, 227, 150, 33.5, align="c")

    # ---- Firmas (simétricas: 12..100 mm izquierda / 110..198 mm derecha) -------------------
    ys = 277
    sh.image_fit(d["tech_sig"][0], 12, 262, 44, 14.5)
    sh.rule(12, 56, ys)
    sh.text(34, ys + 3.4, "Firma del técnico", 7.5, align="c")
    sh.rule(60, 100, ys)
    s, sz = sh.fit(d["tech"], 39, 8.5)
    sh.text(80, ys - 1, s, sz, color=INK, align="c")
    sh.text(80, ys + 3.4, "Aclaración", 7.5, align="c")

    sh.image_fit(d["client_sig"][0], 110, 262, 44, 14.5)
    sh.rule(110, 154, ys)
    sh.text(132, ys + 3.4, "Firma del cliente", 7.5, align="c")
    sh.rule(158, X2, ys)
    s, sz = sh.fit(d["client_name"], 39, 8.5)
    sh.text(178, ys - 1, s, sz, color=INK, align="c")
    sh.text(178, ys + 3.4, "Aclaración", 7.5, align="c")

    def footer(page):
        extra = f" · Tiempo trabajado: {fmt_minutes(d['minutes'])}" if d["minutes"] else ""
        sh.text(105, 291, f"Parte técnico digital · Ticket #{d['ticket_id']} · "
                          f"generado {d['when']} · hoja {page}{extra}", 6.5, False,
                colors.HexColor("#888888"), "c")

    footer(1)
    c.showPage()

    # ---- Hoja 2: continuación, solo si algún campo no entró ------------
    if sh.overflow:
        page = 2
        y = 25
        def head():
            sh.text(X1, 16, f"Parte técnico Nº {d['ticket_id']} - continuación", 13, True,
                    colors.HexColor("#222222"))
            sh.rule(X1, X2, 19, 1.0, ACCENT)
        head()
        for title, value in sh.overflow:
            if y > 275:
                footer(page); c.showPage(); page += 1; y = 25; head()
            sh.text(X1, y, title.upper(), 8.5, True, colors.HexColor("#1f3a5f"))
            y += 5.5
            for line in wrap_words(value, "Helvetica", 10, (X2 - X1) * mm, (X2 - X1) * mm):
                if y > 280:
                    footer(page); c.showPage(); page += 1; y = 25; head()
                sh.text(X1, y, line, 10, False, INK)
                y += 5
            y += 5
        footer(page)
        c.showPage()

    c.save()
    return buf.getvalue()


# --------------------------------------------------------------------------
# Rutas
# --------------------------------------------------------------------------
def safe_next(url):
    return url if url and url.startswith("/") and not url.startswith("//") else url_for("home")


@app.route("/login", methods=["GET", "POST"])
def login():
    nxt = request.values.get("next", "")
    if request.method == "POST":
        user = request.form.get("usuario", "").strip()
        pwd = request.form.get("clave", "")
        try:
            g, sess = glpi_login(user, pwd)
        except GlpiError as e:
            if e.status == 401:
                flash("Usuario o contraseña incorrectos.", "error")
            else:
                flash(str(e), "error")
            return render_template("login.html", next=nxt), 401
        session.clear()
        session.permanent = True
        session.update(glpi_token=g.s.headers["Session-Token"],
                       uid=int(sess.get("glpiID", 0)),
                       user_name=sess.get("glpifriendlyname") or sess.get("glpiname") or user)
        csrf_token()
        return redirect(safe_next(nxt))
    return render_template("login.html", next=nxt)


@app.post("/logout")
def logout():
    if session.get("glpi_token"):
        try:
            glpi().get("killSession")
        except GlpiError:
            pass
    session.clear()
    return redirect(url_for("login"))


@app.get("/")
@login_required
def home():
    tickets, note = [], None
    try:
        params = {
            "criteria[0][field]": 5, "criteria[0][searchtype]": "equals",
            "criteria[0][value]": session["uid"],
            "criteria[1][link]": "AND", "criteria[1][field]": 12,
            "criteria[1][searchtype]": "equals", "criteria[1][value]": "notold",
            "forcedisplay[0]": 2, "forcedisplay[1]": 1, "forcedisplay[2]": 12,
            "sort": 2, "order": "DESC", "range": "0-29",
        }
        res = glpi().get("search/Ticket", params=params) or {}
        for row in res.get("data", []) or []:
            st_raw = row.get("12")
            try:
                st_id = int(st_raw)
            except (ValueError, TypeError):
                st_id = st_raw
            tickets.append({
                "id": row.get("2"),
                "title": row.get("1"),
                "status": st_id,
                "status_name": STATUS.get(st_id, str(st_raw or ""))
            })
    except GlpiError as e:
        if e.status == 401:
            raise
        note = "No pude listar tus tickets; podés abrirlos por número."
    return render_template("tickets.html", tickets=tickets, note=note,
                           status_names=STATUS)


@app.get("/abrir")
@login_required
def abrir():
    m = re.sub(r"\D", "", request.args.get("ticket", ""))
    if not m:
        flash("Ingresá un número de ticket.", "error")
        return redirect(url_for("home"))
    return redirect(url_for("ticket", tid=int(m)))


def load_ticket(g, tid):
    try:
        t = g.get(f"Ticket/{tid}")
    except GlpiError as e:
        if e.status in (403, 404):
            abort(404, f"No encontré el ticket #{tid} o no tenés permiso para verlo.")
        raise
    entity = location = ""
    try:
        entity = g.get(f"Entity/{t.get('entities_id', 0)}").get("completename", "")
    except GlpiError:
        pass
    if t.get("locations_id"):
        try:
            location = g.get(f"Location/{t['locations_id']}").get("completename", "")
        except GlpiError:
            pass

    requesters = []
    client_emails = []

    # Extraer correos de la descripción y del asunto del ticket
    client_emails.extend(re.findall(r'[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+', t.get("content", "") or ""))
    client_emails.extend(re.findall(r'[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+', t.get("name", "") or ""))

    try:
        for link in g.get(f"Ticket/{tid}/Ticket_User") or []:
            if link.get("type") == 1 and link.get("users_id"):
                uid = link["users_id"]
                try:
                    u = g.get(f"User/{uid}")
                    if u:
                        requesters.append(user_display(u))
                        for k in ("email", "email1", "email2", "email3", "user_email"):
                            val = u.get(k)
                            if val and "@" in str(val):
                                client_emails.append(str(val).strip())
                        for ue in u.get("_useremails", []):
                            if isinstance(ue, dict) and ue.get("email"):
                                client_emails.append(ue["email"].strip())
                            elif isinstance(ue, str) and "@" in ue:
                                client_emails.append(ue.strip())
                except GlpiError:
                    pass
                try:
                    for item in g.get(f"User/{uid}/UserEmail") or []:
                        if item.get("email"):
                            client_emails.append(item["email"].strip())
                except GlpiError:
                    pass
    except GlpiError:
        pass

    unique_emails = []
    for em in client_emails:
        em_clean = em.strip().rstrip(".,;:")
        if em_clean and em_clean not in unique_emails:
            unique_emails.append(em_clean)

    return t, entity, requesters, location, unique_emails


# --------------------------------------------------------------------------
# Gestión de datos del parte, permisos de técnico, plugin Fields y reemplazo
# --------------------------------------------------------------------------
def _norm_label(text):
    s = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", s).strip().lower()


def ensure_ticket_entity(g, t):
    """Intenta alinear la entidad activa de la sesión con la del ticket."""
    eid = t.get("entities_id")
    if eid is None:
        return
    try:
        g.request("POST", "changeActiveEntities",
                  json={"entities_id": int(eid), "is_recursive": True})
    except GlpiError:
        pass


def _try_glpi_upload_with_client(client, tid, t, pdf, filename, when, link_ticket_in_manifest=False):
    eid = int(t.get("entities_id", 0) or 0)
    manifest_input = {
        "name": f"Parte técnico ticket #{tid} - {when}",
        "_filename": [filename],
        "entities_id": eid,
        "is_recursive": 0,
    }
    if DOC_CATEGORY_ID:
        manifest_input["documentcategories_id"] = int(DOC_CATEGORY_ID)
    if link_ticket_in_manifest:
        manifest_input["itemtype"] = "Ticket"
        manifest_input["items_id"] = tid
        manifest_input["tickets_id"] = tid

    doc = client.request("POST", "Document", files={
        "uploadManifest": (None, json.dumps({"input": manifest_input}), "application/json"),
        "filename[0]": (filename, pdf, "application/pdf"),
    })
    new_doc_id = doc["id"]

    # Verificar si ya quedó vinculado (al subir con itemtype/items_id en manifest)
    already_linked = False
    if link_ticket_in_manifest:
        try:
            links = client.get(f"Ticket/{tid}/Document_Item") or []
            already_linked = any(int(l.get("documents_id", 0) or 0) == int(new_doc_id) for l in links)
        except GlpiError:
            already_linked = False

    if not already_linked:
        try:
            link_payload = {"documents_id": new_doc_id, "itemtype": "Ticket", "items_id": tid}
            if link_ticket_in_manifest:
                link_payload["entities_id"] = eid
            client.post_json("Document_Item", link_payload)
        except GlpiError:
            # Limpiar documento huérfano si falló el vínculo
            try:
                client.request("DELETE", f"Document/{new_doc_id}", params={"force_purge": "true"})
            except GlpiError:
                pass
            raise
    return new_doc_id


def upload_ticket_pdf(g, tid, t, pdf, filename, when, followup_placeholder=""):
    """Sube el PDF al ticket contemplando perfiles Técnico sin derecho global a Document."""
    # 1) Método estándar: POST Document -> POST Document_Item
    try:
        return _try_glpi_upload_with_client(g, tid, t, pdf, filename, when, False), None
    except GlpiError as first_err:
        if first_err.status not in (400, 403):
            raise

    # 2) Reintento alineando entidad activa y pasando Ticket en el uploadManifest
    ensure_ticket_entity(g, t)
    try:
        return _try_glpi_upload_with_client(g, tid, t, pdf, filename, when, True), None
    except GlpiError as second_err:
        if second_err.status not in (400, 403):
            raise

    # 3) Alternativa nativa para perfil Técnico: adjuntar el PDF vía ITILFollowup (add_followups)
    fup_manifest = {
        "input": {
            "itemtype": "Ticket",
            "items_id": tid,
            "content": followup_placeholder or f"Parte técnico ticket #{tid} - {when}",
            "is_private": 0,
            "_filename": [filename],
        }
    }
    try:
        fup_res = g.request("POST", "ITILFollowup", files={
            "uploadManifest": (None, json.dumps(fup_manifest), "application/json"),
            "filename[0]": (filename, pdf, "application/pdf"),
        })
        created_fup_id = fup_res.get("id") if isinstance(fup_res, dict) else None
        # Verificar si efectivamente se asoció el documento al ticket
        docs_after = get_ticket_parte_documents(g, tid)
        doc_id = docs_after[-1][1] if docs_after else None
        return doc_id, created_fup_id
    except GlpiError as fup_err:
        last_err = fup_err

    # 4) Fallback opcional con token de servicio dedicado (GLPI_UPLOAD_USER_TOKEN)
    if GLPI_UPLOAD_USER_TOKEN:
        svc = Glpi()
        svc.s.headers["Authorization"] = f"user_token {GLPI_UPLOAD_USER_TOKEN}"
        try:
            sess_data = svc.request("GET", "initSession")
            svc.s.headers["Session-Token"] = sess_data["session_token"]
            svc.s.headers.pop("Authorization", None)
            ensure_ticket_entity(svc, t)
            return _try_glpi_upload_with_client(svc, tid, t, pdf, filename, when, True), None
        except GlpiError as svc_err:
            last_err = svc_err
        finally:
            if svc.s.headers.get("Session-Token"):
                try:
                    svc.get("killSession")
                except GlpiError:
                    pass

    raise GlpiError(
        f"{last_err} — Verificá en GLPI (Administración > Perfiles > Técnico) el permiso "
        f"'Crear' en Gestión > Documentos (o Asistencia > Seguimientos con adjuntos), "
        f"o configurá GLPI_UPLOAD_USER_TOKEN en .env.",
        getattr(last_err, "status", 400),
    )


def _discover_plugin_fields_ticket(g):
    """Descubre la clase PluginFieldsTicket* y las columnas de Comienzo/Reinicio/Finalizacion."""
    container_cls = GLPI_FIELDS_CONTAINER.strip()
    container_id = GLPI_FIELDS_CONTAINER_ID.strip() or None
    if container_id and container_id.isdigit():
        container_id = int(container_id)

    field_map = {}
    if GLPI_FIELD_COMIENZO:
        field_map["comienzo"] = GLPI_FIELD_COMIENZO.strip()
    if GLPI_FIELD_REINICIO:
        field_map["reinicio"] = GLPI_FIELD_REINICIO.strip()
    if GLPI_FIELD_FINALIZACION:
        field_map["finalizacion"] = GLPI_FIELD_FINALIZACION.strip()

    wanted = ("comienzo", "reinicio", "finalizacion")
    if container_cls and all(k in field_map for k in wanted):
        return container_cls, container_id, field_map

    # 1) Consultar listSearchOptions/Ticket (accesible también para perfiles Técnico)
    try:
        opts = g.get("listSearchOptions/Ticket") or {}
        if isinstance(opts, dict):
            for opt in opts.values():
                if not isinstance(opt, dict):
                    continue
                table = str(opt.get("table") or "")
                uid = str(opt.get("uid") or "")
                field = str(opt.get("field") or "")
                if not field:
                    continue
                is_plugin = "glpi_plugin_fields_ticket" in table or "PluginFieldsTicket" in uid
                if not is_plugin:
                    continue
                if not container_cls:
                    parts = uid.split(".")
                    if len(parts) >= 2 and parts[1].startswith("PluginFieldsTicket"):
                        container_cls = parts[1]
                    elif table.startswith("glpi_plugin_fields_ticket") and table.endswith("s"):
                        slug = table[len("glpi_plugin_fields_ticket"):-1]
                        if slug:
                            container_cls = f"PluginFieldsTicket{slug.capitalize()}"
                lbl = _norm_label(opt.get("name") or "")
                if lbl in wanted and lbl not in field_map:
                    field_map[lbl] = field
    except GlpiError:
        pass

    # 2) Fallback: consultar metadatos directos del plugin Fields si faltan datos
    if not container_cls or not all(k in field_map for k in wanted):
        try:
            containers = g.get("PluginFieldsContainer", params={"range": "0-100"}) or []
            for c in containers:
                if not isinstance(c, dict):
                    continue
                itemtypes = str(c.get("itemtypes") or "")
                if "Ticket" not in itemtypes or str(c.get("is_active", "1")) == "0":
                    continue
                cname = str(c.get("name") or "").strip()
                if cname and not container_cls:
                    container_cls = f"PluginFieldsTicket{cname.lower().capitalize()}"
                if not container_id and c.get("id"):
                    container_id = int(c["id"])
                fields_list = g.get("PluginFieldsField", params={"range": "0-200"}) or []
                for fl in fields_list:
                    if not isinstance(fl, dict):
                        continue
                    if c.get("id") and str(fl.get("plugin_fields_containers_id")) != str(c["id"]):
                        continue
                    lbl = _norm_label(fl.get("label") or fl.get("name") or "")
                    fname = str(fl.get("name") or "").strip()
                    if lbl in wanted and fname and lbl not in field_map:
                        field_map[lbl] = fname
                if container_cls and any(k in field_map for k in wanted):
                    break
        except GlpiError:
            pass

    return container_cls, container_id, field_map


def sync_glpi_plugin_fields(g, tid, rows, warnings):
    """Sincroniza Comienzo, Reinicio y Finalizacion con los campos adicionales del plugin Fields."""
    by_key = {r.get("key"): r.get("dt") for r in rows if r.get("key") and r.get("dt")}
    dt_comienzo = by_key.get("comienzo")
    dt_reinicio = by_key.get("reinicio2") or by_key.get("reinicio1")
    dt_final = by_key.get("final")

    values = {}
    if dt_comienzo:
        values["comienzo"] = dt_comienzo.strftime("%Y-%m-%d %H:%M:00")
    if dt_reinicio:
        values["reinicio"] = dt_reinicio.strftime("%Y-%m-%d %H:%M:00")
    if dt_final:
        values["finalizacion"] = dt_final.strftime("%Y-%m-%d %H:%M:00")

    if not values:
        return

    container_cls, container_id, field_map = _discover_plugin_fields_ticket(g)
    if not container_cls or not field_map:
        return

    payload_fields = {
        field_map[k]: v for k, v in values.items() if k in field_map and field_map[k]
    }
    if not payload_fields:
        return

    try:
        existing_row = None
        sample_container_id = container_id
        for getter in (
            lambda: g.get(container_cls, params={"searchText[items_id]": tid, "range": "0-100"}),
            lambda: g.get(f"Ticket/{tid}/{container_cls}"),
        ):
            try:
                res = getter() or []
            except GlpiError:
                res = []
            if isinstance(res, dict):
                res = [res]
            for item in res:
                if not isinstance(item, dict):
                    continue
                if not sample_container_id and item.get("plugin_fields_containers_id"):
                    sample_container_id = int(item["plugin_fields_containers_id"])
                if str(item.get("items_id")) == str(tid):
                    existing_row = item
                    break
            if existing_row:
                break

        if existing_row and existing_row.get("id"):
            row_id = int(existing_row["id"])
            upd = {"id": row_id, "items_id": tid, **payload_fields}
            if existing_row.get("plugin_fields_containers_id"):
                upd["plugin_fields_containers_id"] = existing_row["plugin_fields_containers_id"]
            elif sample_container_id:
                upd["plugin_fields_containers_id"] = sample_container_id
            g.request("PUT", f"{container_cls}/{row_id}", json={"input": upd})
        else:
            if not sample_container_id:
                try:
                    sample = g.get(container_cls, params={"range": "0-0"}) or []
                    if isinstance(sample, list) and sample and isinstance(sample[0], dict):
                        cid = sample[0].get("plugin_fields_containers_id")
                        if cid:
                            sample_container_id = int(cid)
                except GlpiError:
                    pass
            cre = {"items_id": tid, **payload_fields}
            if sample_container_id:
                cre["plugin_fields_containers_id"] = sample_container_id
            g.post_json(container_cls, cre)
    except GlpiError as e:
        warnings.append(f"No pude actualizar los campos adicionales del plugin en GLPI: {e}")


PARTE_TAG_START = "[PARTE_DATA:"
PARTE_TAG_END = ":END_PARTE_DATA]"


def encode_parte_data(data):
    raw = json.dumps(data, ensure_ascii=False)
    return base64.b64encode(raw.encode("utf-8")).decode("ascii")


def decode_parte_data(text):
    if not text:
        return None
    m = re.search(r"\[PARTE_DATA:([A-Za-z0-9+/=]+):END_PARTE_DATA\]", text)
    if not m:
        return None
    try:
        raw = base64.b64decode(m.group(1)).decode("utf-8")
        return json.loads(raw)
    except Exception:
        return None


def get_ticket_parte_documents(g, tid):
    """Devuelve [(doc_item_id, doc_id)] de documentos asociados al parte de este ticket."""
    docs = []
    try:
        links = g.get(f"Ticket/{tid}/Document_Item") or []
        for link in links:
            doc_id = link.get("documents_id")
            if not doc_id:
                continue
            try:
                d = g.get(f"Document/{doc_id}")
                if not d:
                    continue
                name = d.get("name", "")
                fname = d.get("filename", "")
                if "Parte técnico" in name or fname.startswith(f"parte_tecnico_ticket{tid}"):
                    docs.append((link.get("id"), doc_id))
            except GlpiError:
                pass
    except GlpiError:
        pass
    return docs


def find_parte_followups(g, tid):
    """Devuelve [(followup_id, content, parsed_data)] de seguimientos del parte técnico."""
    items = []
    try:
        followups = g.get(f"Ticket/{tid}/ITILFollowup") or []
        for fup in followups:
            content = fup.get("content", "")
            data = decode_parte_data(content)
            if data is not None or "Parte técnico" in content or "PARTE_DATA:" in content:
                items.append((fup.get("id"), content, data))
    except GlpiError:
        pass
    return items


def find_parte_tasks(g, tid):
    """Devuelve [(task_id, content)] de tareas vinculadas al parte técnico."""
    items = []
    try:
        tasks = g.get(f"Ticket/{tid}/TicketTask") or []
        for tsk in tasks:
            content = tsk.get("content", "")
            if "[Parte técnico]" in content:
                items.append((tsk.get("id"), content))
    except GlpiError:
        pass
    return items


def load_ticket_saved_parte(g, tid):
    """Carga los datos del parte previamente guardado (en pendiente o firmado) si existe."""
    fups = find_parte_followups(g, tid)
    for _fid, _content, data in fups:
        if data:
            return data
    return None


PRIORITIES = {1: "Muy baja", 2: "Baja", 3: "Mediana", 4: "Alta", 5: "Muy alta", 6: "Mayor"}
TICKET_TYPES = {1: "Incidencia", 2: "Solicitud"}


def html_to_clean_text(raw, max_len=650):
    """Convierte la descripción HTML de GLPI en texto limpio resumido."""
    if not raw:
        return ""
    s = html.unescape(html.unescape(str(raw)))
    s = re.sub(r"(?is)<(script|style).*?>.*?</\1>", "", s)
    s = re.sub(r"(?i)<br\s*/?>", "\n", s)
    s = re.sub(r"(?i)</(p|div|li|tr|h[1-6])>", "\n", s)
    s = re.sub(r"(?i)<li[^>]*>", "• ", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = s.replace("\xa0", " ").replace("\r", "")
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in s.split("\n")]
    clean = "\n".join(ln for ln in lines if ln)
    if len(clean) > max_len:
        cut = clean[:max_len].rsplit(" ", 1)[0]
        clean = (cut or clean[:max_len]) + "…"
    return clean


def extract_ticket_context(t, location=""):
    """Construye un resumen estructurado del contexto original del ticket en GLPI."""
    opened = ""
    raw_date = t.get("date") or t.get("date_creation") or ""
    if raw_date:
        try:
            opened = datetime.strptime(str(raw_date)[:19], "%Y-%m-%d %H:%M:%S").strftime("%d/%m/%Y %H:%M")
        except ValueError:
            opened = str(raw_date)[:16]
    prio_id = t.get("priority")
    type_id = t.get("type")
    return {
        "opened": opened,
        "priority": PRIORITIES.get(prio_id, ""),
        "priority_id": prio_id,
        "type": TICKET_TYPES.get(type_id, ""),
        "location": location or "",
        "summary": html_to_clean_text(t.get("content", ""), max_len=650),
    }


def render_ticket(t, entity, requesters, f, code=200, detected_emails=None, location=""):
    st_id = t.get("status")
    return render_template("ticket.html", t=t, entity=entity, requesters=requesters,
                           status=STATUS.get(st_id, f"Estado {st_id}"),
                           status_id=st_id, f=f,
                           ticket_ctx=extract_ticket_context(t, location),
                           detected_emails=detected_emails or [],
                           tech=session.get("user_name", ""), uid=session.get("uid", 0)), code


@app.get("/ticket/<int:tid>")
@login_required
def ticket(tid):
    g = glpi()
    t, entity, requesters, location, detected_emails = load_ticket(g, tid)
    now = datetime.now(TZ)
    f = {"fecha": now.strftime("%Y-%m-%d"), "hora": now.strftime("%H:%M"),
         "cliente": entity.split(" > ")[-1] if entity else "",
         "direccion": location, "firmante_nombre": requesters[0] if requesters else "",
         "cliente_email": detected_emails[0] if detected_emails else ""}
    saved = load_ticket_saved_parte(g, tid)
    if saved:
        f.update(saved)
        if saved.get("equipos"):
            f["equipo"] = saved["equipos"][0].get("equipo", "")
            f["modelo"] = saved["equipos"][0].get("modelo", "")
            f["serie"] = saved["equipos"][0].get("serie", "")
            f["equipos_extra"] = saved["equipos"][1:] if len(saved["equipos"]) > 1 else []
        f["_is_saved_draft"] = True
    return render_ticket(t, entity, requesters, f, detected_emails=detected_emails, location=location)


@app.post("/ticket/<int:tid>/firmar")
@login_required
def firmar(tid):
    g = glpi()
    t, entity, requesters, _loc, detected_emails = load_ticket(g, tid)
    form = request.form
    accion = form.get("accion", "firmar")

    def fld(name, limit=5000):
        return (form.get(name, "") or "").strip()[:limit]

    # Equipos: carga natural (equipo primario + adicionales)
    equipos = []
    eq_primario = fld("equipo", 80)
    mo_primario = fld("modelo", 80)
    se_primario = fld("serie", 80)
    if eq_primario or mo_primario or se_primario:
        equipos.append({"equipo": eq_primario, "modelo": mo_primario, "serie": se_primario})

    eqs_extra = form.getlist("equipo_extra[]")
    mos_extra = form.getlist("modelo_extra[]")
    ses_extra = form.getlist("serie_extra[]")
    for i in range(len(eqs_extra)):
        e = (eqs_extra[i] or "").strip()[:80]
        m = (mos_extra[i] if i < len(mos_extra) else "").strip()[:80]
        s = (ses_extra[i] if i < len(ses_extra) else "").strip()[:80]
        if e or m or s:
            equipos.append({"equipo": e, "modelo": m, "serie": s})

    # Soporte retrocompatible por si vino como JSON
    if not equipos and form.get("equipos_json"):
        try:
            parsed = json.loads(form.get("equipos_json"))
            if isinstance(parsed, list):
                for item in parsed:
                    if isinstance(item, dict):
                        e = str(item.get("equipo", "")).strip()[:80]
                        m = str(item.get("modelo", "")).strip()[:80]
                        s = str(item.get("serie", "")).strip()[:80]
                        if e or m or s:
                            equipos.append({"equipo": e, "modelo": m, "serie": s})
        except Exception:
            pass

    # Correos para notificación
    cliente_email = fld("cliente_email", 120)
    emails_extra = [e.strip()[:120] for e in form.getlist("emails_extra[]") if e.strip() and "@" in e]

    f = {k: v for k, v in form.items() if k not in ("csrf", "firma_tec", "firma_cli")}
    f["equipos"] = equipos
    f["equipos_json"] = json.dumps(equipos, ensure_ascii=False)
    f["cliente_email"] = cliente_email
    f["emails_extra"] = emails_extra

    rows = []
    for key, label, kind in ROWS:
        fecha, hora = fld(f"t_{key}_f", 10), fld(f"t_{key}_h", 5)
        if not re.fullmatch(r"\d{2}:\d{2}", hora):
            hora = ""
        rows.append({"key": key, "label": label, "kind": kind, "dt": parse_dt(fecha, hora),
                     "fecha": fmt_fecha(fecha), "hora": hora,
                     "tv": fld(f"t_{key}_tv", 20)})

    now = datetime.now(TZ)
    when = now.strftime("%d/%m/%Y %H:%M")
    minutes = worked_minutes(rows)
    tech = session.get("user_name", "")
    warnings = []
    esc = lambda s: s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    # Lista consolidada de destinatarios de correo
    target_emails = []
    if cliente_email and "@" in cliente_email:
        target_emails.append(cliente_email)
    for ex in emails_extra:
        if ex not in target_emails:
            target_emails.append(ex)

    # Diccionario completo para persistir y restaurar el parte
    data_to_save = {
        "fecha": fld("fecha", 10), "hora": fld("hora", 5), "pedido": fld("pedido", 80),
        "cliente": fld("cliente", 120), "direccion": fld("direccion", 200),
        "equipos": equipos, "equipos_json": json.dumps(equipos, ensure_ascii=False),
        "equipo": equipos[0]["equipo"] if equipos else "",
        "modelo": equipos[0]["modelo"] if equipos else "",
        "serie": equipos[0]["serie"] if equipos else "",
        "equipos_extra": equipos[1:] if len(equipos) > 1 else [],
        "falla": fld("falla"), "notas": fld("notas"), "tarea": fld("tarea"),
        "repuestos": fld("repuestos"), "firmante_nombre": fld("firmante_nombre", 120),
        "cliente_email": cliente_email, "emails_extra": emails_extra,
        "_saved_when": when, "_saved_by": tech, "_status": accion,
    }
    for key, _, _ in ROWS:
        data_to_save[f"t_{key}_f"] = fld(f"t_{key}_f", 10)
        data_to_save[f"t_{key}_h"] = fld(f"t_{key}_h", 5)
        data_to_save[f"t_{key}_tv"] = fld(f"t_{key}_tv", 20)

    # ------------------------------------------------------------------
    # CASO 1: Guardar en Pendiente
    # ------------------------------------------------------------------
    if accion == "pendiente":
        # 1. Cambiar estado del ticket a 4 (Pendiente) en GLPI
        try:
            g.request("PUT", f"Ticket/{tid}", json={"input": {"id": tid, "status": 4}})
        except GlpiError as e:
            warnings.append(f"No pude cambiar el estado del ticket a Pendiente: {e}")

        # 2. Seguimiento: actualizar si ya existe o crear nuevo (sin duplicar)
        lines = [f"Parte técnico guardado en estado Pendiente por {tech} ({when})."]
        if equipos:
            eq_txt = ", ".join(f"{e.get('equipo','')} {e.get('modelo','')} (S/N: {e.get('serie','')})".strip() for e in equipos)
            lines.append(f"Equipos: {eq_txt}")
        if fld("tarea"):
            lines.append(f"Tarea hasta el momento: {fld('tarea')}")
        if fld("notas"):
            lines.append(f"Notas: {fld('notas')}")
        if minutes:
            lines.append(f"Tiempo trabajado registrado: {fmt_minutes(minutes)}")

        content_html = ("".join(f"<p>{esc(x).replace(chr(10), '<br>')}</p>" for x in lines)
                        if FOLLOWUP_HTML else "\n".join(lines))
        encoded = encode_parte_data(data_to_save)
        full_content = f"{content_html}\n<span style=\"display:none;\">{PARTE_TAG_START}{encoded}{PARTE_TAG_END}</span>"

        existing_fups = find_parte_followups(g, tid)
        if existing_fups:
            main_fup_id = existing_fups[0][0]
            try:
                g.request("PUT", f"ITILFollowup/{main_fup_id}",
                          json={"input": {"id": main_fup_id, "content": full_content}})
            except GlpiError as e:
                warnings.append(f"No pude actualizar el seguimiento: {e}")
            for extra_id, _, _ in existing_fups[1:]:
                try:
                    g.request("DELETE", f"ITILFollowup/{extra_id}")
                except GlpiError:
                    pass
        else:
            try:
                g.post_json("ITILFollowup", {"itemtype": "Ticket", "items_id": tid,
                                             "content": full_content, "is_private": 0})
            except GlpiError as e:
                warnings.append(f"No pude agregar el seguimiento: {e}")

        # 3. Tarea con tiempo trabajado hasta ahora (sin duplicar)
        if minutes:
            task_text = f"[Parte técnico] {fld('tarea') or 'Trabajo en curso / puesto en pausa'}"
            existing_tasks = find_parte_tasks(g, tid)
            if existing_tasks:
                main_task_id = existing_tasks[0][0]
                try:
                    g.request("PUT", f"TicketTask/{main_task_id}", json={"input": {
                        "id": main_task_id, "content": task_text, "actiontime": minutes * 60,
                        "state": 2, "users_id_tech": session.get("uid", 0)}})
                except GlpiError as e:
                    warnings.append(f"No pude actualizar el tiempo: {e}")
                for extra_task_id, _ in existing_tasks[1:]:
                    try:
                        g.request("DELETE", f"TicketTask/{extra_task_id}")
                    except GlpiError:
                        pass
            else:
                try:
                    g.post_json("TicketTask", {"tickets_id": tid, "content": task_text,
                                               "actiontime": minutes * 60, "state": 2,
                                               "is_private": 0,
                                               "users_id_tech": session.get("uid", 0)})
                except GlpiError as e:
                    warnings.append(f"No pude registrar el tiempo: {e}")

        # 4. Actualizar campos adicionales del plugin Fields (Comienzo, Reinicio, Finalizacion)
        sync_glpi_plugin_fields(g, tid, rows, warnings)

        flash(f"Datos del parte guardados y ticket #{tid} puesto en Pendiente.", "ok")
        for w in warnings:
            flash(w, "error")
        return redirect(url_for("home"))

    # ------------------------------------------------------------------
    # CASO 2: Firmar y adjuntar (final)
    # ------------------------------------------------------------------
    errors = []
    tarea = fld("tarea")
    nombre = fld("firmante_nombre", 120)
    if not tarea:
        errors.append("Completá la tarea realizada.")
    if not nombre:
        errors.append("Completá el nombre de quien firma por el cliente.")

    sigs = {}
    for key, quien in (("firma_tec", "del técnico"), ("firma_cli", "del cliente")):
        try:
            sigs[key] = parse_signature(form.get(key, ""), quien)
        except ValueError as e:
            errors.append(str(e))

    if errors:
        for e in errors:
            flash(e, "error")
        return render_ticket(t, entity, requesters, f, 422, detected_emails=detected_emails, location=_loc)

    pdf = build_pdf(dict(
        ticket_id=tid, tech=tech, when=when, minutes=minutes,
        fecha=fmt_fecha(fld("fecha", 10)), hora=fld("hora", 5), pedido=fld("pedido", 80),
        cliente=fld("cliente", 120), direccion=fld("direccion", 200),
        equipos=equipos,
        equipo=equipos[0]["equipo"] if equipos else "",
        modelo=equipos[0]["modelo"] if equipos else "",
        serie=equipos[0]["serie"] if equipos else "",
        falla=fld("falla"), notas=fld("notas"), tarea=tarea, repuestos=fld("repuestos"),
        rows=rows, tech_sig=sigs["firma_tec"], client_sig=sigs["firma_cli"],
        client_name=nombre))

    # 1) Obtener documentos anteriores del parte técnico en este ticket para reemplazarlos
    old_docs = get_ticket_parte_documents(g, tid)

    # 2) Subir el nuevo PDF al ticket (compatible con perfiles Técnico y Super-Admin)
    filename = f"parte_tecnico_ticket{tid}_{now.strftime('%Y%m%d_%H%M')}.pdf"
    encoded = encode_parte_data(data_to_save)
    base_lines = [f"Parte técnico firmado por {nombre} ({when}).",
                  f"Tarea realizada: {tarea}"]
    if equipos:
        eq_txt = ", ".join(f"{e.get('equipo','')} {e.get('modelo','')} (S/N: {e.get('serie','')})".strip() for e in equipos)
        base_lines.append(f"Equipos: {eq_txt}")
    if fld("repuestos"):
        base_lines.append(f"Repuestos utilizados: {fld('repuestos')}")
    if minutes:
        base_lines.append(f"Tiempo trabajado: {fmt_minutes(minutes)}")
    base_html = ("".join(f"<p>{esc(x).replace(chr(10), '<br>')}</p>" for x in base_lines)
                 if FOLLOWUP_HTML else "\n".join(base_lines))
    base_full_content = f"{base_html}\n<span style=\"display:none;\">{PARTE_TAG_START}{encoded}{PARTE_TAG_END}</span>"

    new_doc_id, fup_from_upload = upload_ticket_pdf(
        g, tid, t, pdf, filename, when, followup_placeholder=base_full_content
    )

    # 3) Purgar documentos anteriores para mantener un solo parte por ticket
    for doc_item_id, old_doc_id in old_docs:
        if new_doc_id and old_doc_id == new_doc_id:
            continue
        try:
            g.request("DELETE", f"Document/{old_doc_id}", params={"force_purge": "true"})
        except GlpiError:
            try:
                g.request("DELETE", f"Document/{old_doc_id}")
            except GlpiError:
                try:
                    g.request("DELETE", f"Document_Item/{doc_item_id}")
                except GlpiError:
                    pass

    # 4) Si el ticket estaba en Pendiente (4), pasarlo a En curso (2)
    if t.get("status") == 4:
        try:
            g.request("PUT", f"Ticket/{tid}", json={"input": {"id": tid, "status": 2}})
        except GlpiError:
            pass

    # 5) Actualizar campos adicionales del plugin Fields (Comienzo, Reinicio, Finalizacion)
    sync_glpi_plugin_fields(g, tid, rows, warnings)

    # 6) Enviar copia por correo electrónico si se ingresaron destinatarios
    if target_emails:
        ok_mail, mail_err = send_parte_email(
            target_emails, tid, pdf, filename, t.get("name", ""), tech
        )
        if ok_mail:
            flash(f"Copia del parte enviada por correo a: {', '.join(target_emails)}.", "ok")
        else:
            warnings.append(f"Aviso de correo: {mail_err}")

    # 7) Seguimiento: reemplazar existente o crear nuevo (sin duplicar)
    lines = [f"Parte técnico firmado por {nombre} ({when}).",
             f"Tarea realizada: {tarea}"]
    if equipos:
        eq_txt = ", ".join(f"{e.get('equipo','')} {e.get('modelo','')} (S/N: {e.get('serie','')})".strip() for e in equipos)
        lines.append(f"Equipos: {eq_txt}")
    if fld("repuestos"):
        lines.append(f"Repuestos utilizados: {fld('repuestos')}")
    if target_emails:
        lines.append(f"Notificación enviada por correo a: {', '.join(target_emails)}")
    if minutes:
        lines.append(f"Tiempo trabajado: {fmt_minutes(minutes)}")

    content_html = ("".join(f"<p>{esc(x).replace(chr(10), '<br>')}</p>" for x in lines)
                    if FOLLOWUP_HTML else "\n".join(lines))
    full_content = f"{content_html}\n<span style=\"display:none;\">{PARTE_TAG_START}{encoded}{PARTE_TAG_END}</span>"

    existing_fups = find_parte_followups(g, tid)
    if fup_from_upload:
        main_fup_id = fup_from_upload
        if target_emails:
            try:
                g.request("PUT", f"ITILFollowup/{main_fup_id}",
                          json={"input": {"id": main_fup_id, "content": full_content}})
            except GlpiError as e:
                warnings.append(f"No pude actualizar el seguimiento: {e}")
        for extra_id, _, _ in existing_fups:
            if str(extra_id) != str(main_fup_id):
                try:
                    g.request("DELETE", f"ITILFollowup/{extra_id}")
                except GlpiError:
                    pass
    elif existing_fups:
        main_fup_id = existing_fups[0][0]
        try:
            g.request("PUT", f"ITILFollowup/{main_fup_id}",
                      json={"input": {"id": main_fup_id, "content": full_content}})
        except GlpiError as e:
            warnings.append(f"No pude actualizar el seguimiento: {e}")
        for extra_id, _, _ in existing_fups[1:]:
            try:
                g.request("DELETE", f"ITILFollowup/{extra_id}")
            except GlpiError:
                pass
    else:
        try:
            g.post_json("ITILFollowup", {"itemtype": "Ticket", "items_id": tid,
                                         "content": full_content, "is_private": 0})
        except GlpiError as e:
            warnings.append(f"No pude agregar el seguimiento: {e}")

    # 8) Tarea: reemplazar existente o crear nueva (sin duplicar)
    if minutes:
        task_text = f"[Parte técnico] {tarea}"
        existing_tasks = find_parte_tasks(g, tid)
        if existing_tasks:
            main_task_id = existing_tasks[0][0]
            try:
                g.request("PUT", f"TicketTask/{main_task_id}", json={"input": {
                    "id": main_task_id, "content": task_text, "actiontime": minutes * 60,
                    "state": 2, "users_id_tech": session.get("uid", 0)}})
            except GlpiError as e:
                warnings.append(f"No pude actualizar el tiempo: {e}")
            for extra_task_id, _ in existing_tasks[1:]:
                try:
                    g.request("DELETE", f"TicketTask/{extra_task_id}")
                except GlpiError:
                    pass
        else:
            try:
                g.post_json("TicketTask", {"tickets_id": tid, "content": task_text,
                                           "actiontime": minutes * 60, "state": 2,
                                           "is_private": 0,
                                           "users_id_tech": session.get("uid", 0)})
            except GlpiError as e:
                warnings.append(f"No pude registrar el tiempo: {e}")

    flash(f"Parte firmado y adjuntado al ticket #{tid}.", "ok")
    for w in warnings:
        flash(w, "error")
    return redirect(url_for("home"))


@app.get("/healthz")
def healthz():
    return "ok"
