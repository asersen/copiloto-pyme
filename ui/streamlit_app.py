"""Demo de Copiloto Pyme. Solo habla con la API: no contiene lógica de negocio."""

import os
from decimal import Decimal

import httpx
import pandas as pd
import streamlit as st

API_URL = os.environ.get("API_URL", "http://localhost:8000")
EJEMPLOS = [
    "¿Cuánto hemos facturado este trimestre? ¿Y comparado con el mismo trimestre del año pasado?",
    "¿Cuáles son los 5 productos más vendidos en 2026?",
    "¿Cuántos días tiene un cliente para devolver un producto?",
    "¿Qué clientes tienen facturas vencidas y qué penalización se les aplica?",
]
NOMBRES = {
    "consultar_base_datos": "Base de datos",
    "consultar_documentos": "Documentos",
    "extraer_factura": "Factura",
}


def llamar(metodo: str, ruta: str, **opciones):
    """Devuelve el JSON de la API, o None si hay un error (y lo muestra)."""
    try:
        r = httpx.request(metodo, f"{API_URL}{ruta}", timeout=180, **opciones)
    except httpx.TransportError:
        st.error("No se puede conectar con la API. Comprueba que está en marcha.")
        return None
    if r.is_success:
        return r.json()
    detalle = r.json().get("detail") if "json" in r.headers.get("content-type", "") else None
    st.error(detalle if isinstance(detalle, str) else f"La API ha respondido {r.status_code}.")
    return None


def elegir_modelo() -> str | None:
    """Selector en la barra lateral con los modelos que tienen clave."""
    modelos = llamar("GET", "/modelos")
    if modelos == []:
        st.warning(
            "No hay ningún modelo configurado. Consigue una clave gratuita en "
            "[Google AI Studio](https://aistudio.google.com/apikey), escríbela en `.env` como "
            "`GEMINI_API_KEY` y ejecuta `docker compose up -d`."
        )
    if not modelos:
        return None
    nombres = {m["id"]: m["nombre"] + (" · gratis" if m["gratis"] else "") for m in modelos}

    def reiniciar():  # cada modelo tiene su propia memoria
        st.session_state.mensajes, st.session_state.thread_id = [], None

    with st.sidebar:
        return st.selectbox(
            "Modelo", nombres, format_func=nombres.get, on_change=reiniciar,
            help="Al cambiar de modelo empieza una conversación nueva.",
        )  # fmt: skip


def texto_seguro(texto: str) -> str:
    return texto.replace("$", r"\$")  # Streamlit interpreta $...$ como una fórmula


def euros(valor) -> str:
    return f"{Decimal(str(valor)):,.2f} €".replace(",", "_").replace(".", ",").replace("_", ".")


def pintar_respuesta(r: dict) -> None:
    st.markdown(texto_seguro(r["respuesta"]))
    for consulta in r["consultas_sql"]:
        with st.expander("Ver el SQL y los datos"):
            if consulta["sql"]:
                st.code(consulta["sql"], language="sql", wrap_lines=True)
            if consulta["ok"]:
                tabla = pd.DataFrame(consulta["filas"], columns=consulta["columnas"])
                st.dataframe(tabla, hide_index=True)
            else:
                st.warning(consulta["error"])
    if r["citas"]:
        with st.expander("Ver las citas"):
            for c in r["citas"]:
                st.markdown(f"**{c['documento']}, pág. {c['pagina']}**")
                st.markdown(f"> {texto_seguro(c['fragmento'])}")
    for factura in r["facturas"]:
        with st.expander("Ver la factura"):
            pintar_factura(factura)
    herramientas = ", ".join(NOMBRES[h] for h in dict.fromkeys(r["herramientas"])) or "ninguna"
    segundos = sum(p["segundos"] for p in r["pasos"])
    tokens = r["tokens_entrada"] + r["tokens_salida"]
    coste = rf"{r['coste_usd']:.5f} \$" if r["coste_usd"] else "gratis"
    st.caption(f"Herramientas: {herramientas} · {segundos:.1f} s · {tokens} tokens · {coste}")


def pintar_factura(r: dict) -> None:
    if r["estado"] == "ok":
        st.success("Todas las comprobaciones son correctas.")
    else:
        st.warning("Esta factura necesita una revisión.")
    f = r["factura"]
    if not f:
        for error in r["errores"]:
            st.error(error)
        return
    st.markdown(f"**{f['proveedor_nombre']}** · {f['proveedor_nif']} · n.º {f['numero_factura']}")
    base, iva, total = st.columns(3)
    base.metric("Base imponible", euros(f["base_imponible"]))
    iva.metric("IVA", euros(f["cuota_iva"]))
    total.metric("Total", euros(f["total"]))
    for c in r["comprobaciones"]:
        color, icono = ("green", "check_circle") if c["ok"] else ("red", "cancel")
        st.markdown(f":{color}[:material/{icono}: {c['nombre']}] — {c['detalle']}")
    st.dataframe(pd.DataFrame(f["lineas"]), hide_index=True)
    st.markdown("**JSON**")
    st.json(f, expanded=False)


def pestana_chat(modelo: str | None) -> None:
    estado = st.session_state
    estado.setdefault("mensajes", [])
    estado.setdefault("thread_id", None)

    pregunta = None
    if estado.mensajes:
        if st.button("Nueva conversación", icon=":material/add:"):
            estado.mensajes, estado.thread_id = [], None
            st.rerun()
    else:
        st.markdown("Prueba con una de estas preguntas o escribe la tuya:")
        for ejemplo in EJEMPLOS:
            if st.button(ejemplo, width="stretch"):
                pregunta = ejemplo

    conversacion = st.container()
    pregunta = st.chat_input("Pregunta sobre ventas, clientes o documentos") or pregunta
    with conversacion:
        for m in estado.mensajes:
            with st.chat_message(m["rol"]):
                if m["rol"] == "user":
                    st.markdown(texto_seguro(m["contenido"]))
                else:
                    pintar_respuesta(m["contenido"])
        if pregunta:
            with st.chat_message("user"):
                st.markdown(texto_seguro(pregunta))
            with st.chat_message("assistant"):
                with st.spinner("Buscando la respuesta..."):
                    peticion = {
                        "pregunta": pregunta, "thread_id": estado.thread_id, "modelo": modelo,
                    }  # fmt: skip
                    r = llamar("POST", "/chat", json=peticion)
                if r:
                    pintar_respuesta(r)
                    estado.thread_id = r["thread_id"]
                    estado.mensajes += [
                        {"rol": "user", "contenido": pregunta},
                        {"rol": "assistant", "contenido": r},
                    ]


def pestana_facturas(modelo: str | None) -> None:
    st.markdown("Sube una factura en PDF. En `data/invoices` hay 40 para probar.")
    archivo = st.file_uploader("Factura en PDF", type="pdf")
    if archivo and st.button("Extraer datos", type="primary"):
        with st.spinner("Leyendo la factura..."):
            pdf = {"archivo": (archivo.name, archivo.getvalue(), "application/pdf")}
            r = llamar("POST", "/facturas/extraer", files=pdf, data={"modelo": modelo or ""})
        if r:
            pintar_factura(r)


def pestana_documentos() -> None:
    if st.button("Volver a indexar", icon=":material/refresh:"):
        with st.spinner("Indexando..."):
            r = llamar("POST", "/documentos/indexar")
        if r:
            st.success(f"{r['documentos']} documentos, {r['fragmentos']} fragmentos.")
    documentos = llamar("GET", "/documentos")
    if documentos:
        tabla = pd.DataFrame(documentos).rename(
            columns={"documento": "Documento", "paginas": "Páginas", "fragmentos": "Fragmentos"}
        )
        st.dataframe(tabla, hide_index=True)
    elif documentos == []:
        st.info("Todavía no hay documentos indexados.")


st.set_page_config(page_title="Copiloto Pyme", page_icon=":material/hardware:")
st.title("Copiloto Pyme")
st.caption(
    "Asistente de Ferretería Ter, S.L., una empresa ficticia. Todos los datos son inventados."
)
modelo = elegir_modelo()
chat, facturas, documentos = st.tabs(["Chat", "Facturas", "Documentos"])
with chat:
    pestana_chat(modelo)
with facturas:
    pestana_facturas(modelo)
with documentos:
    pestana_documentos()
