from pathlib import Path
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

st.set_page_config(page_title="Control de andenes", page_icon="🚛", layout="wide")
DB_PATH = Path("data/andenes.db")
TZ = ZoneInfo("America/Mexico_City")

st.markdown("""
<style>
.block-container {padding-top: 1.4rem;}
[data-testid="stMetric"] {background:#f7f9fc; border:1px solid #e6eaf0; padding:12px; border-radius:12px;}
.dock {padding:14px; border-radius:14px; color:white; min-height:145px; margin-bottom:8px; box-shadow:0 3px 10px rgba(0,0,0,.12)}
.free {background:linear-gradient(135deg,#168a55,#27ae60)}
.busy {background:linear-gradient(135deg,#b54708,#f79009)}
.dock-title {font-size:1.2rem; font-weight:800; margin-bottom:8px}
.dock-line {font-size:.88rem; margin:2px 0}
</style>
""", unsafe_allow_html=True)


def ahora():
    return datetime.now(TZ).replace(microsecond=0).isoformat()


def conectar():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA journal_mode = WAL")
    return con


def inicializar_bd():
    with conectar() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS andenes (
            anden_id INTEGER PRIMARY KEY,
            nombre TEXT NOT NULL UNIQUE,
            activo INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS asignaciones (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            anden_id INTEGER NOT NULL,
            embarque TEXT NOT NULL,
            checador TEXT NOT NULL,
            transportista TEXT,
            placas TEXT,
            notas TEXT,
            asignado_por TEXT NOT NULL,
            fecha_asignacion TEXT NOT NULL,
            fecha_liberacion TEXT,
            liberado_por TEXT,
            estado TEXT NOT NULL DEFAULT 'OCUPADO',
            FOREIGN KEY (anden_id) REFERENCES andenes(anden_id)
        );
        CREATE UNIQUE INDEX IF NOT EXISTS idx_asignacion_activa_por_anden
        ON asignaciones(anden_id) WHERE estado = 'OCUPADO';
        """)
        con.executemany(
            "INSERT OR IGNORE INTO andenes(anden_id, nombre) VALUES (?, ?)",
            [(i, f"Andén {i:02d}") for i in range(1, 28)],
        )


def obtener_andenes():
    consulta = """
    SELECT d.anden_id, d.nombre,
           CASE WHEN a.id IS NULL THEN 'LIBRE' ELSE 'OCUPADO' END AS estado,
           a.id AS asignacion_id, a.embarque, a.checador, a.transportista,
           a.placas, a.notas, a.asignado_por, a.fecha_asignacion
    FROM andenes d
    LEFT JOIN asignaciones a
      ON a.anden_id = d.anden_id AND a.estado = 'OCUPADO'
    WHERE d.activo = 1
    ORDER BY d.anden_id
    """
    with conectar() as con:
        return pd.read_sql_query(consulta, con)


def obtener_log():
    consulta = """
    SELECT a.id, d.nombre AS anden, a.embarque, a.checador,
           a.transportista, a.placas, a.notas, a.estado,
           a.asignado_por, a.fecha_asignacion,
           a.liberado_por, a.fecha_liberacion,
           CASE
             WHEN a.fecha_liberacion IS NULL THEN NULL
             ELSE ROUND((julianday(a.fecha_liberacion) - julianday(a.fecha_asignacion)) * 24, 2)
           END AS horas_ocupacion
    FROM asignaciones a
    JOIN andenes d ON d.anden_id = a.anden_id
    ORDER BY a.id DESC
    """
    with conectar() as con:
        return pd.read_sql_query(consulta, con)


def asignar(anden_id, embarque, checador, transportista, placas, notas, usuario):
    with conectar() as con:
        ocupado = con.execute(
            "SELECT 1 FROM asignaciones WHERE anden_id=? AND estado='OCUPADO'",
            (anden_id,),
        ).fetchone()
        if ocupado:
            raise ValueError("El andén ya está ocupado. Actualiza la pantalla.")
        con.execute("""
            INSERT INTO asignaciones(
                anden_id, embarque, checador, transportista, placas,
                notas, asignado_por, fecha_asignacion, estado
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'OCUPADO')
        """, (anden_id, embarque.strip(), checador.strip(), transportista.strip(),
              placas.strip().upper(), notas.strip(), usuario.strip(), ahora()))


def liberar(asignacion_id, usuario):
    with conectar() as con:
        cursor = con.execute("""
            UPDATE asignaciones
               SET estado='LIBERADO', fecha_liberacion=?, liberado_por=?
             WHERE id=? AND estado='OCUPADO'
        """, (ahora(), usuario.strip(), asignacion_id))
        if cursor.rowcount == 0:
            raise ValueError("La asignación ya fue liberada o no existe.")


inicializar_bd()
andenes = obtener_andenes()

st.title("🚛 Centro de control de andenes")
st.markdown("### Asignación operativa de embarques y checadores en tiempo real")
st.caption("27 andenes · Registro automático de fecha y hora · Historial exportable")

libres = int((andenes["estado"] == "LIBRE").sum())
ocupados = int((andenes["estado"] == "OCUPADO").sum())
porcentaje = ocupados / len(andenes) * 100
m1, m2, m3, m4 = st.columns(4)
m1.metric("Andenes totales", len(andenes))
m2.metric("🟢 Libres", libres)
m3.metric("🟠 Ocupados", ocupados)
m4.metric("Ocupación", f"{porcentaje:.1f}%")
st.progress(porcentaje / 100, text=f"Ocupación actual: {ocupados} de {len(andenes)}")

usuario = st.sidebar.text_input("👤 Usuario que realiza el movimiento", placeholder="Ej. Francisco")
filtro_estado = st.sidebar.radio("Ver andenes", ["Todos", "Libres", "Ocupados"], horizontal=False)
st.sidebar.caption("El usuario se guarda en cada movimiento del log.")

vista = andenes.copy()
if filtro_estado == "Libres":
    vista = vista[vista["estado"] == "LIBRE"]
elif filtro_estado == "Ocupados":
    vista = vista[vista["estado"] == "OCUPADO"]

pestana_operacion, pestana_log = st.tabs(["🏭 Operación", "🧾 Log de movimientos"])

with pestana_operacion:
    st.subheader("Mapa de andenes")
    columnas = st.columns(3)
    for pos, fila in enumerate(vista.itertuples(index=False)):
        with columnas[pos % 3]:
            clase = "free" if fila.estado == "LIBRE" else "busy"
            detalle = (
                "Disponible para asignación"
                if fila.estado == "LIBRE"
                else f"Embarque: {fila.embarque}<br>Checador: {fila.checador}<br>Desde: {fila.fecha_asignacion}"
            )
            st.markdown(
                f'<div class="dock {clase}"><div class="dock-title">{fila.nombre} · {fila.estado}</div>'
                f'<div class="dock-line">{detalle}</div></div>',
                unsafe_allow_html=True,
            )
            if fila.estado == "LIBRE":
                with st.expander(f"➕ Asignar {fila.nombre}"):
                    with st.form(f"asignar_{fila.anden_id}", clear_on_submit=True):
                        embarque = st.text_input("Embarque / folio *")
                        checador = st.text_input("Checador responsable *")
                        transportista = st.text_input("Transportista")
                        placas = st.text_input("Placas")
                        notas = st.text_area("Notas")
                        enviar = st.form_submit_button("Asignar andén", type="primary", use_container_width=True)
                    if enviar:
                        if not usuario.strip() or not embarque.strip() or not checador.strip():
                            st.error("Captura usuario, embarque y checador.")
                        else:
                            try:
                                asignar(fila.anden_id, embarque, checador, transportista, placas, notas, usuario)
                                st.success("Asignación registrada.")
                                st.rerun()
                            except (ValueError, sqlite3.IntegrityError) as error:
                                st.error(str(error))
            else:
                with st.expander(f"✅ Liberar {fila.nombre}"):
                    st.write(f"**Embarque:** {fila.embarque}")
                    st.write(f"**Checador:** {fila.checador}")
                    st.write(f"**Asignado por:** {fila.asignado_por}")
                    if st.button("Confirmar liberación", key=f"liberar_{fila.asignacion_id}", type="primary", use_container_width=True):
                        if not usuario.strip():
                            st.error("Captura el usuario que libera el andén.")
                        else:
                            try:
                                liberar(int(fila.asignacion_id), usuario)
                                st.success("Andén liberado y movimiento registrado.")
                                st.rerun()
                            except ValueError as error:
                                st.error(str(error))

with pestana_log:
    st.subheader("Historial de asignaciones y liberaciones")
    log = obtener_log()
    if log.empty:
        st.info("Todavía no existen movimientos.")
    else:
        c1, c2, c3 = st.columns(3)
        estados_log = c1.multiselect("Estado", sorted(log["estado"].unique()), default=sorted(log["estado"].unique()))
        andenes_log = c2.multiselect("Andén", sorted(log["anden"].unique()), default=sorted(log["anden"].unique()))
        texto = c3.text_input("Buscar embarque o checador")
        filtrado = log[log["estado"].isin(estados_log) & log["anden"].isin(andenes_log)].copy()
        if texto.strip():
            patron = texto.strip()
            filtrado = filtrado[
                filtrado["embarque"].astype(str).str.contains(patron, case=False, na=False)
                | filtrado["checador"].astype(str).str.contains(patron, case=False, na=False)
            ]
        st.dataframe(filtrado, use_container_width=True, hide_index=True)
        st.download_button(
            "⬇️ Descargar log filtrado en CSV",
            data=filtrado.to_csv(index=False).encode("utf-8-sig"),
            file_name=f"log_andenes_{datetime.now(TZ):%Y%m%d_%H%M}.csv",
            mime="text/csv",
            use_container_width=True,
        )
