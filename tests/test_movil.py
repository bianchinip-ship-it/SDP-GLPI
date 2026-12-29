"""Prueba del formulario en un celular emulado (Chromium con pantalla táctil).

Verifica que la firma a pantalla completa funcione con gestos táctiles reales y
que la página NO se desplace mientras se firma.

Uso (con el GLPI simulado y la app corriendo):
    MOCK_OUT=./mock_out python tests/mock_glpi.py &
    GLPI_URL=http://127.0.0.1:9001/apirest.php GLPI_APP_TOKEN=app-token-de-prueba SECRET_KEY=x \
        python -m flask --app app run -p 8099 &
    python tests/test_movil.py
"""
import os
import sys

from playwright.sync_api import sync_playwright

BASE = os.environ.get("APP_URL", "http://127.0.0.1:8099")
SHOTS = os.environ.get("SHOTS", ".")


def check(cond, msg):
    print(("OK   " if cond else "FALLA"), msg)
    if not cond:
        sys.exit(1)


def trazo(page, cdp, puntos):
    """Dedo real: touchStart, varios touchMove, touchEnd (vía protocolo de Chrome)."""
    cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [puntos[0]]})
    for p in puntos[1:]:
        cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [p]})
    cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})


def onda(box, n=40, x0=0.12, x1=0.88, y0=0.5, amp=0.18):
    import math
    return [{"x": box["x"] + box["width"] * (x0 + (x1 - x0) * i / n),
             "y": box["y"] + box["height"] * (y0 + amp * math.sin(i / 3.0))} for i in range(n + 1)]


with sync_playwright() as pw:
    browser = pw.chromium.launch()
    ctx = browser.new_context(viewport={"width": 390, "height": 760}, device_scale_factor=2,
                              has_touch=True, is_mobile=True,
                              user_agent="Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 "
                                         "(KHTML, like Gecko) Chrome/120 Mobile Safari/537.36")
    page = ctx.new_page()
    errores = []
    page.on("pageerror", lambda e: errores.append(str(e)))
    page.on("dialog", lambda d: (errores.append("alert: " + d.message), d.dismiss()))

    page.goto(BASE + "/login")
    page.fill("input[name=usuario]", "tecnico")
    page.fill("input[name=clave]", "clave123")
    page.click("button.primary")
    page.goto(BASE + "/ticket/4321")
    check(page.locator("#padModal").is_hidden(), "el panel de firma arranca oculto")
    check(page.locator("text=DNI").count() == 0, "no hay campo de DNI")

    # Texto del parte (obligatorio)
    page.fill("textarea[name=tarea]", "Se reemplazó el cartucho.")
    cdp = ctx.new_cdp_session(page)

    # ---- Firma del cliente: abrir panel, firmar, guardar ----------------
    page.locator("#box_cli .sigopen").scroll_into_view_if_needed()
    scroll_antes = page.evaluate("window.pageYOffset")
    check(scroll_antes > 300, f"la página está scrolleada abajo (y={scroll_antes:.0f})")
    page.tap("#box_cli .sigopen")
    page.wait_for_selector("#padModal", state="visible")
    check(page.locator("#padTitle").inner_text() == "Firma del cliente", "el panel dice «Firma del cliente»")
    check(page.locator("#padSave").is_disabled(), "«Guardar firma» está deshabilitado sin trazo")
    page.screenshot(path=f"{SHOTS}/movil_1_panel_vacio.png")

    vp = page.evaluate("({w: innerWidth, h: innerHeight})")
    area = page.locator("#padArea").bounding_box()
    check(area["width"] > vp["w"] * 0.85 and area["height"] > vp["h"] * 0.55,
          f"el área de firma ocupa casi toda la pantalla ({area['width']:.0f}x{area['height']:.0f} de {vp['w']}x{vp['h']})")

    trazo(page, cdp, onda(area))
    # segundo trazo (una rúbrica) para ver que se acumulan trazos
    trazo(page, cdp, onda(area, n=12, x0=0.2, x1=0.6, y0=0.72, amp=0.03))
    page.wait_for_timeout(150)
    check(page.evaluate("window.pageYOffset") == scroll_antes or page.evaluate("document.body.style.top") != "",
          "la página no se movió detrás del panel")
    check(not page.locator("#padSave").is_disabled(), "«Guardar firma» se habilita al firmar")
    check(page.locator("#padHint").is_hidden(), "desaparece el cartel «Firmar acá»")
    page.screenshot(path=f"{SHOTS}/movil_2_panel_firmado.png")

    # Probar «Borrar» y volver a firmar
    page.tap("#padClear")
    check(page.locator("#padSave").is_disabled(), "«Borrar» limpia y deshabilita Guardar")
    trazo(page, cdp, onda(area))
    page.tap("#padSave")
    page.wait_for_selector("#padModal", state="hidden")
    check(page.locator("#firma_cli_data").input_value().startswith("data:image/png;base64,"),
          "la firma del cliente se guardó en el formulario")
    check(page.locator("#box_cli .sigimg").is_visible(), "se ve la vista previa de la firma del cliente")
    despues = page.evaluate("window.pageYOffset")
    check(abs(despues - scroll_antes) < 3, f"al cerrar vuelve exactamente a donde estaba ({scroll_antes:.0f} -> {despues:.0f})")

    # ---- Cancelar no guarda nada ---------------------------------------------
    page.locator("#box_tec .sigopen").scroll_into_view_if_needed()
    page.tap("#box_tec .sigopen")
    page.wait_for_selector("#padModal", state="visible")
    check(page.locator("#padTitle").inner_text() == "Firma del técnico", "el panel dice «Firma del técnico»")
    trazo(page, cdp, onda(page.locator("#padArea").bounding_box()))
    page.tap("#padCancel")
    page.wait_for_selector("#padModal", state="hidden")
    check(page.locator("#firma_tec_data").input_value() == "", "«Cancelar» no guarda la firma")

    # ---- Girar el celular a horizontal con el panel abierto ---------------------
    page.tap("#box_tec .sigopen")
    page.wait_for_selector("#padModal", state="visible")
    trazo(page, cdp, onda(page.locator("#padArea").bounding_box()))
    page.set_viewport_size({"width": 760, "height": 390})
    page.wait_for_timeout(300)
    area2 = page.locator("#padArea").bounding_box()
    check(area2["width"] > 600 and not page.locator("#padSave").is_disabled(),
          f"en horizontal el área se agranda ({area2['width']:.0f}x{area2['height']:.0f}) y conserva la firma")
    page.screenshot(path=f"{SHOTS}/movil_3_horizontal.png")
    page.tap("#padSave")
    page.wait_for_selector("#padModal", state="hidden")
    page.set_viewport_size({"width": 390, "height": 760})
    check(page.locator("#firma_tec_data").input_value().startswith("data:image/png"),
          "firma del técnico guardada")

    # ---- Enviar -----------------------------------------------------------------
    page.fill("input[name=firmante_nombre]", "María Gómez")
    page.locator("#enviar").scroll_into_view_if_needed()
    page.screenshot(path=f"{SHOTS}/movil_4_formulario.png", full_page=False)
    page.tap("#enviar")
    page.wait_for_url(BASE + "/")
    check("Parte firmado y adjuntado" in page.content(), "parte enviado y confirmado")
    check(not errores, f"sin errores de JavaScript ({errores})")
    browser.close()
print("\nTodo OK en celular emulado.")
