"""GLPI simulado (solo para probar la app sin un GLPI real).

Imita los endpoints de apirest.php que usa la app. Guarda lo recibido en
MOCK_OUT (por defecto ./mock_out) para poder inspeccionarlo.
"""
import json
import os

from flask import Flask, jsonify, request

OUT = os.environ.get("MOCK_OUT", "mock_out")
os.makedirs(OUT, exist_ok=True)
app = Flask(__name__)
APP_TOKEN = "app-token-de-prueba"
LOG = []

TICKET = {"id": 4321, "name": "Impresora sin tinta en recepción",
          "content": "Reportado por María. Avisar a contacto@sucursal.com",
          "entities_id": 0, "status": 2, "locations_id": 5}
FOLLOWUPS = {}
TASKS = {}
DOCUMENTS = {}
DOCUMENT_ITEMS = {}
_id_seq = 100


def log(kind, payload):
    LOG.append({"kind": kind, "payload": payload})
    with open(os.path.join(OUT, "log.json"), "w") as fh:
        json.dump(LOG, fh, indent=2, ensure_ascii=False)


@app.before_request
def guard():
    if request.headers.get("App-Token") != APP_TOKEN:
        return jsonify(["ERROR_WRONG_APP_TOKEN_PARAMETER", ""]), 400
    if request.path.endswith("/initSession"):
        return None
    if request.headers.get("Session-Token") != "sess-123":
        return jsonify(["ERROR_SESSION_TOKEN_INVALID", ""]), 401
    return None


@app.get("/apirest.php/initSession")
def init():
    a = request.authorization
    if not a or (a.username, a.password) != ("tecnico", "clave123"):
        return jsonify(["ERROR_GLPI_LOGIN", "Usuario o contraseña incorrectos"]), 401
    return jsonify({"session_token": "sess-123",
                    "session": {"glpiID": 7, "glpifriendlyname": "Juan Técnico",
                                "glpiname": "tecnico"}})


@app.get("/apirest.php/killSession")
def kill():
    return "", 200


@app.get("/apirest.php/search/Ticket")
def search():
    return jsonify({"totalcount": 1, "count": 1,
                    "data": [{"2": 4321, "1": "Impresora sin tinta en recepción", "12": 2}]})


@app.get("/apirest.php/Ticket/<int:tid>")
def ticket(tid):
    if tid != 4321:
        return jsonify(["ERROR_ITEM_NOT_FOUND", "Item no encontrado"]), 404
    return jsonify(TICKET)


@app.put("/apirest.php/Ticket/<int:tid>")
def ticket_put(tid):
    if tid != 4321:
        return jsonify(["ERROR_ITEM_NOT_FOUND", "Item no encontrado"]), 404
    inp = request.get_json().get("input", {})
    TICKET.update(inp)
    log("Ticket_PUT", inp)
    return jsonify({"id": tid, "message": "Ticket actualizado"}), 200


@app.get("/apirest.php/Entity/<int:eid>")
def entity(eid):
    return jsonify({"id": eid, "completename": "Entidad raíz > Sucursal Centro"})


@app.get("/apirest.php/Location/<int:lid>")
def location(lid):
    return jsonify({"id": lid, "completename": "Av. Corrientes 1234, CABA"})


@app.get("/apirest.php/Ticket/<int:tid>/Ticket_User")
def ticket_user(tid):
    return jsonify([{"users_id": 11, "type": 1}, {"users_id": 7, "type": 2}])


@app.get("/apirest.php/User/<int:uid>")
def user(uid):
    return jsonify({"id": uid, "name": "mgomez", "firstname": "María", "realname": "Gómez",
                    "email": "mgomez@sucursal.com"})


@app.get("/apirest.php/Ticket/<int:tid>/ITILFollowup")
def get_followups(tid):
    return jsonify([f for f in FOLLOWUPS.values() if f.get("items_id") == tid])


@app.post("/apirest.php/ITILFollowup")
def post_followup():
    global _id_seq
    _id_seq += 1
    inp = request.get_json().get("input", {})
    item = {"id": _id_seq, **inp}
    FOLLOWUPS[_id_seq] = item
    log("ITILFollowup_POST", item)
    return jsonify({"id": _id_seq}), 201


@app.put("/apirest.php/ITILFollowup/<int:fid>")
def put_followup(fid):
    inp = request.get_json().get("input", {})
    if fid in FOLLOWUPS:
        FOLLOWUPS[fid].update(inp)
    else:
        FOLLOWUPS[fid] = {"id": fid, **inp}
    log("ITILFollowup_PUT", FOLLOWUPS[fid])
    return jsonify({"id": fid}), 200


@app.delete("/apirest.php/ITILFollowup/<int:fid>")
def delete_followup(fid):
    FOLLOWUPS.pop(fid, None)
    log("ITILFollowup_DELETE", {"id": fid})
    return jsonify({"id": fid, "message": "Eliminado"}), 200


@app.get("/apirest.php/Ticket/<int:tid>/TicketTask")
def get_tasks(tid):
    return jsonify([t for t in TASKS.values() if t.get("tickets_id") == tid])


@app.post("/apirest.php/TicketTask")
def post_task():
    global _id_seq
    _id_seq += 1
    inp = request.get_json().get("input", {})
    item = {"id": _id_seq, **inp}
    TASKS[_id_seq] = item
    log("TicketTask_POST", item)
    return jsonify({"id": _id_seq}), 201


@app.put("/apirest.php/TicketTask/<int:tkid>")
def put_task(tkid):
    inp = request.get_json().get("input", {})
    if tkid in TASKS:
        TASKS[tkid].update(inp)
    else:
        TASKS[tkid] = {"id": tkid, **inp}
    log("TicketTask_PUT", TASKS[tkid])
    return jsonify({"id": tkid}), 200


@app.delete("/apirest.php/TicketTask/<int:tkid>")
def delete_task(tkid):
    TASKS.pop(tkid, None)
    log("TicketTask_DELETE", {"id": tkid})
    return jsonify({"id": tkid, "message": "Eliminado"}), 200


@app.get("/apirest.php/Ticket/<int:tid>/Document_Item")
def get_doc_items(tid):
    return jsonify([di for di in DOCUMENT_ITEMS.values() if di.get("items_id") == tid])


@app.post("/apirest.php/Document_Item")
def post_doc_item():
    global _id_seq
    _id_seq += 1
    inp = request.get_json().get("input", {})
    item = {"id": _id_seq, **inp}
    DOCUMENT_ITEMS[_id_seq] = item
    log("Document_Item_POST", item)
    return jsonify({"id": _id_seq}), 201


@app.delete("/apirest.php/Document_Item/<int:diid>")
def delete_doc_item(diid):
    DOCUMENT_ITEMS.pop(diid, None)
    log("Document_Item_DELETE", {"id": diid})
    return jsonify({"id": diid, "message": "Eliminado"}), 200


@app.get("/apirest.php/Document/<int:did>")
def get_document(did):
    if did in DOCUMENTS:
        return jsonify(DOCUMENTS[did])
    return jsonify({"id": did, "name": f"Parte técnico ticket #4321", "filename": f"parte_tecnico_ticket4321.pdf"})


@app.delete("/apirest.php/Document/<int:did>")
def delete_document(did):
    DOCUMENTS.pop(did, None)
    log("Document_DELETE", {"id": did})
    return jsonify({"id": did, "message": "Documento purgado"}), 200


@app.post("/apirest.php/Document")
def document():
    global _id_seq
    _id_seq += 1
    # GLPI real lee uploadManifest como campo de formulario ($_POST), igual que con curl -F
    manifest = json.loads(request.form["uploadManifest"])
    f = request.files["filename[0]"]
    data = f.read()
    path = os.path.join(OUT, f.filename)
    with open(path, "wb") as fh:
        fh.write(data)
    DOCUMENTS[_id_seq] = {
        "id": _id_seq,
        "name": manifest.get("input", {}).get("name", f.filename),
        "filename": f.filename
    }
    log("Document", {"manifest": manifest, "filename": f.filename, "bytes": len(data)})
    return jsonify({"id": _id_seq, "message": "Item agregado"}), 201


@app.post("/apirest.php/<path:what>")
def generic_post(what):
    log(what, request.get_json())
    return jsonify({"id": 1}), 201


@app.put("/apirest.php/<path:what>")
def generic_put(what):
    log(what, request.get_json())
    return jsonify({"id": 1}), 200


@app.delete("/apirest.php/<path:what>")
def generic_delete(what):
    log(what, {})
    return jsonify({"id": 1}), 200


if __name__ == "__main__":
    app.run(port=int(os.environ.get("MOCK_PORT", "9001")))
