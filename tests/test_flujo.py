"""Prueba de punta a punta contra el GLPI simulado.

Uso (desde la carpeta del proyecto):
    MOCK_OUT=./mock_out python tests/mock_glpi.py &     # GLPI simulado en :9001
    MOCK_OUT=./mock_out python tests/test_flujo.py
"""
import base64
import io
import json
import os
import re
import subprocess
import sys

os.environ.update(GLPI_URL="http://127.0.0.1:9001/apirest.php",
                  GLPI_APP_TOKEN="app-token-de-prueba", SECRET_KEY="test")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PIL import Image, ImageDraw  # noqa: E402

from app import app  # noqa: E402

OUT = os.environ.get("MOCK_OUT", "mock_out")


def csrf_from(html):
    return re.search(r'name="csrf" value="([^"]+)"', html).group(1)


def firma_png(blank=False, flip=False):
    img = Image.new("RGBA", (600, 440), (0, 0, 0, 0))
    if not blank:
        d = ImageDraw.Draw(img)
        pts = [(60, 300), (150, 120), (230, 330), (320, 140), (420, 310), (540, 200)]
        if flip:
            pts = [(x, 440 - y) for x, y in pts]
        d.line(pts, fill=(17, 17, 17, 255), width=6)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def check(cond, msg):
    print(("OK   " if cond else "FALLA"), msg)
    if not cond:
        sys.exit(1)


def pdf_text(path):
    try:
        return subprocess.run(["pdftotext", "-layout", path, "-"], capture_output=True,
                              text=True).stdout
    except FileNotFoundError:
        return None


c = app.test_client()

r = c.get("/")
check(r.status_code == 302 and "/login" in r.headers["Location"], "sin sesión redirige a /login")

tok = csrf_from(c.get("/login").get_data(as_text=True))
r = c.post("/login", data={"csrf": tok, "usuario": "tecnico", "clave": "mala"})
check(r.status_code == 401 and "incorrectos" in r.get_data(as_text=True), "clave incorrecta rechazada")
r = c.post("/login", data={"csrf": tok, "usuario": "tecnico", "clave": "clave123"})
check(r.status_code == 302, "login correcto")

html = c.get("/").get_data(as_text=True)
check("#4321" in html and "Impresora sin tinta" in html, "lista mis tickets")

html = c.get("/ticket/4321").get_data(as_text=True)
check("Gómez" in html and "Av. Corrientes 1234" in html and "Sucursal Centro" in html,
      "formulario precargado (solicitante, dirección, cliente)")
check("sucursal.com" in html, "correo del cliente detectado y sugerido desde GLPI")
check("AGREGAR EQUIPO" in html and "tabla_equipos" in html,
      "apartado de agregar múltiples equipos presente")
check(html.count('data-now=') == 6 and 'id="firma_tec_data"' in html and 'id="firma_cli_data"' in html
      and 'id="padModal"' in html and "Guardar firma" in html,
      "formulario con 6 filas de tiempos, dos firmas y panel de pantalla completa")
check("DNI" not in html, "sin campo de DNI")
check("Recordar mi firma" not in html, "no recordar firma: sin opción para recordar firma")
check("Guardar y poner en Pendiente" in html, "botón de guardar en pendiente presente")
tok = csrf_from(html)
check(c.get("/ticket/9999").status_code == 404, "ticket inexistente -> 404")

equipos_prueba = [
    {"equipo": "NOTEBOOK", "modelo": "HP PROBOOK", "serie": "3217381JD32"},
    {"equipo": "NOTEBOOK", "modelo": "LENOVO E16", "serie": "3434555HHH45"}
]

base = {
    "csrf": tok, "fecha": "2026-10-29", "hora": "15:10", "pedido": "PRES-0231",
    "cliente": "Sucursal Centro", "direccion": "Av. Corrientes 1234, CABA",
    "equipos_json": json.dumps(equipos_prueba),
    "cliente_email": "mgomez@sucursal.com",
    "emails_extra[]": ["gerencia@sucursal.com"],
    "falla": "No imprime, luz de tóner parpadeando.",
    "notas": "El cliente pide revisar la otra impresora en la próxima visita.",
    "tarea": "Se reemplazó el cartucho y se probó impresión.\nSe limpió el cabezal.",
    "repuestos": "Cartucho negro HP 664",
    "t_comienzo_f": "2026-10-29", "t_comienzo_h": "14:00", "t_comienzo_tv": "0:30",
    "t_pend1_f": "2026-10-29", "t_pend1_h": "14:30",
    "t_reinicio1_f": "2026-10-29", "t_reinicio1_h": "15:00",
    "t_final_f": "2026-10-29", "t_final_h": "15:45", "t_final_tv": "0:30",
    "firmante_nombre": "María Gómez",
}
ok = {**base, "firma_tec": firma_png(), "firma_cli": firma_png(flip=True)}

r = c.post("/ticket/4321/firmar", data={**ok, "firma_cli": firma_png(blank=True)})
check(r.status_code == 422 and "Falta la firma del cliente" in r.get_data(as_text=True),
      "firma del cliente vacía rechazada")
r = c.post("/ticket/4321/firmar", data={**ok, "firma_tec": ""})
check(r.status_code == 422 and "Falta la firma del técnico" in r.get_data(as_text=True),
      "firma del técnico faltante rechazada")
r = c.post("/ticket/4321/firmar", data={**ok, "csrf": "x"})
check(r.status_code == 400, "CSRF inválido rechazado")
r = c.post("/ticket/4321/firmar", data={**ok, "tarea": ""})
check(r.status_code == 422, "tarea realizada obligatoria")

# 1) Prueba de guardar en pendiente: no requiere firmas, guarda datos y actualiza ticket
pend_data = {**base, "accion": "pendiente", "tarea": "En espera de repuesto"}
r = c.post("/ticket/4321/firmar", data=pend_data)
check(r.status_code == 302, "guardar en pendiente exitoso sin firmas")

# Verificar que al reabrir el ticket se precargan los datos guardados en pendiente
html_recuperado = c.get("/ticket/4321").get_data(as_text=True)
check("Parte recuperado" in html_recuperado and "PRES-0231" in html_recuperado and "En espera de repuesto" in html_recuperado,
      "al reabrir el ticket se precargan los datos guardados en pendiente")

r = c.post("/ticket/4321/firmar", data={**ok, "accion": "firmar"})
check(r.status_code == 302, "parte firmado y enviado")

with open(os.path.join(OUT, "log.json")) as fh:
    log = json.load(fh)
kinds = [e["kind"] for e in log]
check(kinds == ["Document", "Document_Item", "ITILFollowup", "TicketTask"],
      f"llamadas a GLPI en orden correcto: {kinds}")
check(log[1]["payload"]["input"] == {"documents_id": 99, "itemtype": "Ticket", "items_id": 4321},
      "documento vinculado al ticket")
task = log[3]["payload"]["input"]
# 14:00-14:30 + 15:00-15:45 = 30 + 45 = 75 min
check(task["actiontime"] == 75 * 60 and task["users_id_tech"] == 7,
      "tiempo calculado de la tabla (75 min, descontando la pausa)")
pdf = os.path.join(OUT, log[0]["payload"]["filename"])
check(open(pdf, "rb").read(5) == b"%PDF-", f"PDF generado: {pdf}")
txt = pdf_text(pdf)
if txt is not None:
    for needle in ("04321", "PRES-0231", "HP PROBOOK", "Tarea realizada", "Firma del cliente",
                   "Firma del técnico", "Comienzo", "Finalizado", "29/10/2026", "María Gómez",
                   "hoja 1"):
        check(needle in txt, f"el PDF contiene «{needle}»")
    check("continuación" not in txt, "texto corto: una sola hoja")

# --- texto largo: lo que no entra en la planilla pasa a una hoja 2 ---
largo = " ".join(["Se realizó el relevamiento completo del cableado y de los equipos."] * 14)
r = c.post("/ticket/4321/firmar", data={**ok, "tarea": largo})
check(r.status_code == 302, "parte con texto largo enviado")
with open(os.path.join(OUT, "log.json")) as fh:
    log = json.load(fh)
pdf2 = os.path.join(OUT, [e for e in log if e["kind"] == "Document"][-1]["payload"]["filename"])
txt2 = pdf_text(pdf2)
if txt2 is not None:
    check("sigue en hoja 2" in txt2 and "continuación" in txt2.lower(),
          "texto largo: marca «sigue en hoja 2» y agrega la hoja de continuación")
print("\nTodo OK. PDFs de ejemplo:\n ", pdf, "\n ", pdf2)
