import streamlit as st
import pandas as pd
from supabase import create_client, Client
from datetime import datetime, timedelta
import pytz
import json

# --- 1. CONFIGURACIÓN DE CONEXIÓN ---
ZONA_LOCAL = pytz.timezone('America/Mexico_City')
SUPABASE_URL = "https://gfileauwnaarqvsndlby.supabase.co"
SUPABASE_KEY = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6ImdmaWxlYXV3bmFhcnF2c25kbGJ5Iiwicm9sZSI6ImFub24iLCJpYXQiOjE3NzY5MDk2MTAsImV4cCI6MjA5MjQ4NTYxMH0.vVeNljQC_yyfmP1MEnSyRdtqq59yZg1sm8SgrroQBcs"
supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)

st.set_page_config(page_title="TUMULTOFLOW", layout="wide", page_icon="⚖️")

# --- 2. FUNCIONES DE APOYO ---
def obtener_config(tipo):
    try:
        res = supabase.table("configuracion").select("id, valor").eq("tipo", tipo).execute()
        return res.data if res.data else []
    except: return []

def generar_sku(cat, sub):
    prefijo = f"{cat[:3]}-{sub[:3]}".upper()
    try:
        res = supabase.table("productos").select("codigo").like("codigo", f"{prefijo}%").execute()
        secuencias = [int(r['codigo'].split('-')[-1]) for r in res.data if '-' in r['codigo'] and r['codigo'].split('-')[-1].isdigit()]
        proximo = max(secuencias) + 1 if secuencias else 1
        return f"{prefijo}-{proximo:04d}"
    except: return f"{prefijo}-0001"

def cargar_json_seguro(campo):
    try:
        if campo and str(campo).strip().startswith('{'):
            return json.loads(campo)
        return {"_info_extra": str(campo) if campo else ""}
    except: return {"_info_extra": ""}

def subir_imagen_supabase(archivo, sku):
    if archivo is None: return None
    try:
        extension = archivo.name.split(".")[-1]
        nombre_archivo = f"{sku}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.{extension}"
        supabase.storage.from_('fotos').upload(nombre_archivo, archivo.getvalue())
        return supabase.storage.from_('fotos').get_public_url(nombre_archivo)
    except: return None

def calcular_horas(fecha_str, hora_ini, hora_fin):
    if not hora_ini or not hora_fin:
        return 0.0
    base = datetime.fromisoformat(str(fecha_str))
    t_ini = datetime.strptime(str(hora_ini)[:8], "%H:%M:%S").time()
    t_fin = datetime.strptime(str(hora_fin)[:8], "%H:%M:%S").time()
    dt_ini = datetime.combine(base.date(), t_ini)
    dt_fin = datetime.combine(base.date(), t_fin)
    if dt_fin < dt_ini:
        dt_fin += timedelta(days=1)
    return round((dt_fin - dt_ini).total_seconds() / 3600, 2)

def calcular_comisiones_df(df_ventas, pct_comision, base="ganancia"):
    if df_ventas.empty:
        return pd.DataFrame(columns=["Vendedor", "Ventas ($)", "Ganancia ($)", "Comisión ($)"])
    df = df_ventas.copy()
    df["vendedor_norm"] = df["vendedor"].fillna("SIN ASIGNAR").astype(str).str.strip().str.upper()
    df["precio_total"] = pd.to_numeric(df["precio_total"], errors="coerce").fillna(0.0)
    df["ganancia"] = pd.to_numeric(df["ganancia"], errors="coerce").fillna(0.0)

    resumen = (
        df.groupby("vendedor_norm", as_index=False)[["precio_total", "ganancia"]]
        .sum()
        .rename(columns={
            "vendedor_norm": "Vendedor",
            "precio_total": "Ventas ($)",
            "ganancia": "Ganancia ($)",
        })
    )
    columna_base = "Ganancia ($)" if base == "ganancia" else "Ventas ($)"
    resumen["Comisión ($)"] = (resumen[columna_base] * (pct_comision / 100.0)).round(2)
    return resumen.sort_values("Ventas ($)", ascending=False)

# --- 3. MANEJO DE ESTADO DE SESIÓN ---
if "auth" not in st.session_state: st.session_state.auth = False
if "carrito" not in st.session_state: st.session_state.carrito = []
if "edit_id" not in st.session_state: st.session_state.edit_id = None
if "temp_matriz" not in st.session_state: st.session_state.temp_matriz = {}

# --- 4. LOGIN ---
if not st.session_state.auth:
    st.title("⚖️ Acceso TumultoFlow")
    u, p = st.text_input("Usuario"), st.text_input("Contraseña", type="password")
    if st.button("Entrar", use_container_width=True):
        if (u == "admin" and p == "admin1") or (u == "equipo" and p == "equipo1"):
            st.session_state.auth, st.session_state.role = True, u
            st.rerun()
        else: st.error("Credenciales incorrectas")
    st.stop()

# --- 5. NAVEGACIÓN ---
with st.sidebar:
    st.title(f"🚀 {st.session_state.role.upper()}")
    if st.session_state.edit_id:
        st.warning("⚠️ Modo Edición Activo")
        if st.button("❌ Cancelar Edición", use_container_width=True):
            st.session_state.edit_id = None
            st.session_state.temp_matriz = {}
            st.rerun()
        menu = "Inventario"
    else:
        opc = ["Ventas", "Inventario", "Asistencia"]
        if st.session_state.role == "admin": opc += ["Configuración", "Reportes"]
        menu = st.radio("Sección", opc)
        if st.button("🚪 Cerrar Sesión", use_container_width=True):
            st.session_state.auth = False
            st.rerun()

# --- SECCIÓN: VENTAS ---
if menu == "Ventas":
    st.header("💰 Punto de Venta")
    metodos = [m['valor'] for m in obtener_config("metodo_pago")] or ["EFECTIVO"]
    vendedores = [v['valor'] for v in obtener_config("vendedor")] or ["TIENDA"]

    tab_venta, tab_cobrar, tab_cambio = st.tabs(["🛒 Nueva Venta", "💳 Cuentas por Cobrar", "🔄 Cambios"])

    with tab_venta:
        res = supabase.table("productos").select("*").gt("stock", 0).execute()
        if res.data:
            df_p = pd.DataFrame(res.data)
            if "tipo" not in df_p.columns:
                df_p["tipo"] = "producto"
            else:
                df_p["tipo"] = df_p["tipo"].fillna("producto")

            busq_v = st.text_input("🔍 Buscar producto o servicio...", key="v_busq")
            if busq_v:
                df_p = df_p[
                    df_p['nombre'].str.contains(busq_v, case=False, na=False)
                    | df_p['codigo'].str.contains(busq_v, case=False, na=False)
                ]

            if not df_p.empty:
                sel_list = [
                    f"{'✨ ' if r.get('tipo') == 'servicio' else ''}{r['codigo']} - {r['nombre']}"
                    for _, r in df_p.iterrows()
                ]
                sel = st.selectbox("Seleccionar Producto o Servicio", sel_list, key="v_sel_prod")
                codigo_sel = sel.replace("✨ ", "").split(" - ")[0]
                item = df_p[df_p['codigo'] == codigo_sel].iloc[0]
                es_servicio = item.get("tipo") == "servicio"

                c1, c2 = st.columns([1, 2])
                with c1:
                    f_url = item.get('foto_path')
                    if f_url and str(f_url).startswith("http"):
                        st.image(f_url, width=250)
                    else:
                        st.info("✨ Servicio sin imagen" if es_servicio else "Sin imagen")
                with c2:
                    data_desc = cargar_json_seguro(item['descripcion'])
                    matriz = {k: v for k, v in data_desc.items() if k != "_info_extra"}
                    nota_pers = ""

                    if es_servicio:
                        st.info("✨ **Servicio / Personalización** (no descuenta stock)")
                        v_col, v_tal = "SERVICIO", "N/A"
                        v_cant = st.number_input("Cantidad", min_value=1, value=1, step=1, key="v_cant_srv")
                        nota_pers = st.text_input(
                            "Detalles de personalización (opcional)",
                            placeholder="Ej. Vinil dorado frente, nombre en espalda...",
                            key="v_nota_pers",
                        ).strip()
                    elif matriz:
                        v_col = st.selectbox("Color", list(matriz.keys()), key="v_col")
                        v_tal = st.selectbox("Talla", list(matriz[v_col].keys()), key="v_tal")
                        stock_v = matriz[v_col][v_tal]
                        st.metric("Stock disponible", stock_v)
                        v_cant = st.number_input("Cantidad", 1, max(1, int(stock_v)), key="v_cant_m")
                    else:
                        v_col, v_tal, v_cant = "N/A", "N/A", st.number_input("Cantidad", 1, max(1, int(item['stock'])), key="v_cant_s")

                    v_pre = st.number_input("Precio ($)", value=float(item['precio_pub'] or 0), key="v_pre")
                    sel_vendedor = st.selectbox("Vendedor", vendedores, key="v_vend")

                    if st.button("➕ Añadir al carrito", use_container_width=True, key="v_add"):
                        st.session_state.carrito.append({
                            "temp_id": datetime.now().timestamp(),
                            "id": item['id'],
                            "Producto": item['nombre'],
                            "Cantidad": v_cant,
                            "Precio": v_pre,
                            "Color": v_col,
                            "Talla": v_tal,
                            "Vendedor": sel_vendedor,
                            "es_matriz": bool(matriz) and not es_servicio,
                            "es_servicio": es_servicio,
                            "nota_pers": nota_pers,
                            "codigo": item['codigo'],
                            "precio_inv": float(item['precio_inv'] or 0),
                        })
                        st.success("Añadido")

        if st.session_state.carrito:
            st.divider()
            st.subheader("🛒 Resumen")
            total_vta = sum(p['Precio'] * p['Cantidad'] for p in st.session_state.carrito)

            for i, p in enumerate(st.session_state.carrito):
                col_t, col_b = st.columns([5, 1])
                if p.get("es_servicio"):
                    detalle = f"✨ Servicio{': ' + p['nota_pers'] if p.get('nota_pers') else ''}"
                else:
                    detalle = f"{p['Color']}/{p['Talla']}"
                col_t.write(f"**{p['Cantidad']}x {p['Producto']}** ({detalle}) — `${p['Precio']*p['Cantidad']:,.2f}`")
                if col_b.button("❌", key=f"del_v_{p['temp_id']}"):
                    st.session_state.carrito.pop(i)
                    st.rerun()

            st.write(f"### Total: ${total_vta:,.2f}")

            cp1, cp2 = st.columns(2)
            with cp1:
                estado_pago = st.selectbox(
                    "Estado de pago",
                    ["pagado", "parcial", "pendiente"],
                    format_func=lambda x: {
                        "pagado": "✅ Pagado completo",
                        "parcial": "🟡 Pago parcial / Anticipo",
                        "pendiente": "🔴 Fiado (paga después)",
                    }[x],
                    key="v_estado_pago",
                )
                cliente_nombre = st.text_input(
                    "Nombre del cliente" + (" *" if estado_pago != "pagado" else " (opcional)"),
                    key="v_cliente_nombre",
                ).strip()
            with cp2:
                sel_metodo = st.selectbox("Pago", metodos, key="v_metodo_pago")
                if estado_pago == "pagado":
                    monto_pagado = float(total_vta)
                    saldo_pendiente = 0.0
                    st.caption(f"Cobro completo: **${total_vta:,.2f}**")
                elif estado_pago == "parcial":
                    monto_pagado = st.number_input(
                        "¿Cuánto dejó hoy? ($)",
                        min_value=0.0,
                        max_value=float(total_vta),
                        value=0.0,
                        step=50.0,
                        key="v_anticipo",
                    )
                    saldo_pendiente = round(float(total_vta) - float(monto_pagado), 2)
                    st.warning(f"Queda a deber: **${saldo_pendiente:,.2f}**")
                else:
                    monto_pagado = 0.0
                    saldo_pendiente = float(total_vta)
                    st.error(f"Saldo pendiente total: **${saldo_pendiente:,.2f}**")

            if st.button("🚀 FINALIZAR VENTA", type="primary", use_container_width=True, key="v_finalizar"):
                if estado_pago != "pagado" and not cliente_nombre:
                    st.error("Escribe el nombre del cliente para ventas parciales o fiadas.")
                    st.stop()

                ahora_iso = datetime.now(ZONA_LOCAL).isoformat()
                hoy_str = datetime.now(ZONA_LOCAL).date().isoformat()
                ids_ventas_creadas = []

                for p in st.session_state.carrito:
                    if p.get("es_servicio"):
                        nombre_rep = f"[SERVICIO] {p['Producto']}"
                        if p.get("nota_pers"):
                            nombre_rep += f" — {p['nota_pers']}"
                    else:
                        prod_db = supabase.table("productos").select("*").eq("id", p['id']).execute().data[0]
                        full_desc = cargar_json_seguro(prod_db['descripcion'])
                        if p['es_matriz']:
                            full_desc[p['Color']][p['Talla']] = max(0, int(full_desc[p['Color']][p['Talla']]) - int(p['Cantidad']))
                            supabase.table("productos").update({
                                "stock": max(0, int(prod_db['stock']) - int(p['Cantidad'])),
                                "descripcion": json.dumps(full_desc),
                            }).eq("id", p['id']).execute()
                            nombre_rep = f"{p['Producto']} ({p['Color']}-{p['Talla']})"
                        else:
                            supabase.table("productos").update({
                                "stock": max(0, int(prod_db['stock']) - int(p['Cantidad'])),
                            }).eq("id", p['id']).execute()
                            nombre_rep = p['Producto']

                    subtotal = round(float(p['Precio']) * int(p['Cantidad']), 2)
                    proporcion = (subtotal / float(total_vta)) if total_vta > 0 else 1.0
                    pagado_item = round(float(monto_pagado) * proporcion, 2)
                    saldo_item = round(subtotal - pagado_item, 2)
                    estado_item = "pagado" if saldo_item <= 0 else ("parcial" if pagado_item > 0 else "pendiente")

                    res_v = supabase.table("ventas").insert({
                        "producto": nombre_rep,
                        "codigo_prod": p['codigo'],
                        "cantidad": p['Cantidad'],
                        "precio_total": subtotal,
                        "ganancia": (p['Precio'] - p['precio_inv']) * p['Cantidad'],
                        "vendedor": p['Vendedor'],
                        "metodo_pago": sel_metodo,
                        "fecha_venta": ahora_iso,
                        "cliente": cliente_nombre or None,
                        "estado_pago": estado_item,
                        "monto_pagado": pagado_item,
                        "saldo_pendiente": saldo_item,
                    }).execute()

                    if res_v.data:
                        ids_ventas_creadas.append((res_v.data[0]["id"], pagado_item))

                if estado_pago == "parcial" and float(monto_pagado) > 0:
                    for vid_creado, pagado_item in ids_ventas_creadas:
                        if pagado_item > 0:
                            supabase.table("abonos").insert({
                                "venta_id": vid_creado,
                                "monto": pagado_item,
                                "metodo_pago": sel_metodo,
                                "fecha": hoy_str,
                                "notas": "Anticipo inicial al momento de la venta",
                            }).execute()

                st.session_state.carrito = []
                st.success("Venta Exitosa")
                st.rerun()

    with tab_cobrar:
        st.subheader("💳 Cuentas por Cobrar")
        res_deb = (
            supabase.table("ventas")
            .select("*")
            .gt("saldo_pendiente", 0)
            .order("id", desc=True)
            .execute()
        )

        if not res_deb.data:
            st.success("🎉 No hay saldos pendientes por cobrar.")
        else:
            df_deb = pd.DataFrame(res_deb.data)
            df_deb["saldo_pendiente"] = pd.to_numeric(df_deb["saldo_pendiente"], errors="coerce").fillna(0.0)
            df_deb["monto_pagado"] = pd.to_numeric(df_deb["monto_pagado"], errors="coerce").fillna(0.0)

            st.metric("Total por cobrar en la calle", f"${df_deb['saldo_pendiente'].sum():,.2f}")
            st.divider()

            for _, v in df_deb.iterrows():
                vid = int(v["id"])
                cliente_lbl = v.get("cliente") or "Sin nombre"
                pagado_act = float(v["monto_pagado"])
                saldo_act = float(v["saldo_pendiente"])
                total_v = round(pagado_act + saldo_act, 2)

                with st.expander(f"👤 {cliente_lbl}  |  Debe: ${saldo_act:,.2f}  |  {v.get('producto', 'Venta')} (#{vid})"):
                    ca, cb, cc = st.columns(3)
                    ca.metric("Total venta", f"${total_v:,.2f}")
                    cb.metric("Abonado", f"${pagado_act:,.2f}")
                    cc.metric("Resta", f"${saldo_act:,.2f}")

                    st.write("**Registrar abono**")
                    ab1, ab2, ab3 = st.columns([2, 2, 1.5])
                    monto_ab = ab1.number_input(
                        "Monto ($)",
                        min_value=0.0,
                        max_value=saldo_act,
                        value=saldo_act,
                        step=50.0,
                        key=f"ab_monto_{vid}",
                    )
                    met_ab = ab2.selectbox("Método", metodos, key=f"ab_met_{vid}")
                    nota_ab = st.text_input("Nota (opcional)", key=f"ab_nota_{vid}")

                    if ab3.button("💵 Abonar", type="primary", use_container_width=True, key=f"ab_btn_{vid}"):
                        if monto_ab <= 0:
                            st.warning("El abono debe ser mayor a $0.")
                        else:
                            hoy_ab = datetime.now(ZONA_LOCAL).date().isoformat()
                            nuevo_pagado = round(pagado_act + float(monto_ab), 2)
                            nuevo_saldo = max(0.0, round(saldo_act - float(monto_ab), 2))
                            nuevo_estado = "pagado" if nuevo_saldo <= 0 else "parcial"

                            supabase.table("abonos").insert({
                                "venta_id": vid,
                                "monto": round(float(monto_ab), 2),
                                "metodo_pago": met_ab,
                                "fecha": hoy_ab,
                                "notas": nota_ab.strip() or None,
                            }).execute()

                            supabase.table("ventas").update({
                                "monto_pagado": nuevo_pagado,
                                "saldo_pendiente": nuevo_saldo,
                                "estado_pago": nuevo_estado,
                            }).eq("id", vid).execute()

                            st.success(f"Abono de ${monto_ab:,.2f} registrado. Saldo restante: ${nuevo_saldo:,.2f}")
                            st.rerun()

                    hist = (
                        supabase.table("abonos")
                        .select("fecha, monto, metodo_pago, notas")
                        .eq("venta_id", vid)
                        .order("id", desc=True)
                        .execute()
                    )
                    if hist.data:
                        st.caption("Historial de abonos:")
                        st.dataframe(pd.DataFrame(hist.data), use_container_width=True, hide_index=True)

    with tab_cambio:
        st.subheader("🔄 Cambio de Producto")
        res_hist_v = (
            supabase.table("ventas")
            .select("*")
            .order("id", desc=True)
            .limit(50)
            .execute()
        )
        res_prods_c = supabase.table("productos").select("*").order("codigo").execute()

        if not res_hist_v.data:
            st.info("Aún no hay ventas registradas para hacer cambios.")
        elif not res_prods_c.data:
            st.warning("No hay productos en inventario.")
        else:
            opciones_v = {
                f"#{v['id']} | {v.get('fecha_venta', '')[:10]} | {v.get('producto')} | ${float(v.get('precio_total') or 0):,.2f} ({v.get('cliente') or 'Público'})": v
                for v in res_hist_v.data
            }
            lbl_v_sel = st.selectbox("1. Selecciona la venta a modificar", list(opciones_v.keys()), key="chg_v_sel")
            v_orig = opciones_v[lbl_v_sel]

            precio_orig_total = float(v_orig.get("precio_total") or 0)
            cant_orig = int(v_orig.get("cantidad") or 1)
            st.caption(
                f"Venta actual: **{cant_orig}x {v_orig.get('producto')}** — "
                f"Total: **${precio_orig_total:,.2f}** | "
                f"Pagado: **${float(v_orig.get('monto_pagado') or 0):,.2f}** | "
                f"Saldo: **${float(v_orig.get('saldo_pendiente') or 0):,.2f}**"
            )

            st.divider()

            df_pc = pd.DataFrame(res_prods_c.data)
            if "tipo" not in df_pc.columns:
                df_pc["tipo"] = "producto"
            else:
                df_pc["tipo"] = df_pc["tipo"].fillna("producto")

            busq_c = st.text_input("2. Buscar producto nuevo", key="chg_busq")
            if busq_c:
                df_pc = df_pc[
                    df_pc["nombre"].str.contains(busq_c, case=False, na=False)
                    | df_pc["codigo"].str.contains(busq_c, case=False, na=False)
                ]

            if not df_pc.empty:
                sel_c_list = [f"{r['codigo']} - {r['nombre']}" for _, r in df_pc.iterrows()]
                sel_c = st.selectbox("Producto nuevo", sel_c_list, key="chg_prod_nuevo")
                cod_c_sel = sel_c.split(" - ")[0]
                item_nuevo = df_pc[df_pc["codigo"] == cod_c_sel].iloc[0]
                es_srv_nuevo = item_nuevo.get("tipo") == "servicio"

                data_desc_n = cargar_json_seguro(item_nuevo["descripcion"])
                matriz_n = {k: v for k, v in data_desc_n.items() if k != "_info_extra"}

                cc1, cc2 = st.columns(2)
                with cc1:
                    if not es_srv_nuevo and matriz_n:
                        n_col = st.selectbox("Color nuevo", list(matriz_n.keys()), key="chg_col")
                        n_tal = st.selectbox("Talla nueva", list(matriz_n[n_col].keys()), key="chg_tal")
                        stock_n = int(matriz_n[n_col][n_tal])
                        st.caption(f"Stock disponible: **{stock_n}**")
                        n_cant = st.number_input("Cantidad nueva", min_value=1, max_value=max(1, stock_n), value=min(cant_orig, max(1, stock_n)), key="chg_cant")
                    else:
                        n_col, n_tal = "N/A", "N/A"
                        n_cant = st.number_input("Cantidad nueva", min_value=1, value=cant_orig, key="chg_cant_s")

                with cc2:
                    n_pre = st.number_input("Precio unitario nuevo ($)", value=float(item_nuevo["precio_pub"] or 0), key="chg_pre")
                    met_dif = st.selectbox("Método de pago (si hay diferencia)", metodos, key="chg_met")
                    nota_chg = st.text_input("Motivo del cambio (opcional)", placeholder="Ej. Cambio de talla M a G", key="chg_nota").strip()

                nuevo_total = round(float(n_pre) * int(n_cant), 2)
                diferencia = round(nuevo_total - precio_orig_total, 2)

                if diferencia > 0:
                    st.warning(f"Diferencia a **cobrar** al cliente: **+${diferencia:,.2f}**")
                    cobrando_hoy = st.checkbox("El cliente paga la diferencia ahora mismo", value=True, key="chg_paga_dif")
                elif diferencia < 0:
                    st.info(f"Saldo **a favor** del cliente: **${abs(diferencia):,.2f}** (reembolso o descuento)")
                    cobrando_hoy = False
                else:
                    st.success("Sin diferencia de precio (**$0.00**)")
                    cobrando_hoy = False

                devolver_stock_orig = st.checkbox("Regresar al inventario la prenda devuelta", value=True, key="chg_dev_stk")

                if st.button("🔄 APLICAR CAMBIO", type="primary", use_container_width=True, key="chg_btn"):
                    if devolver_stock_orig and v_orig.get("codigo_prod"):
                        res_orig_p = supabase.table("productos").select("*").eq("codigo", v_orig["codigo_prod"]).limit(1).execute()
                        if res_orig_p.data:
                            po = res_orig_p.data[0]
                            if po.get("tipo") != "servicio":
                                desc_o = cargar_json_seguro(po["descripcion"])
                                prod_txt = str(v_orig.get("producto") or "")
                                if "(" in prod_txt and "-" in prod_txt and ")" in prod_txt:
                                    dentro = prod_txt.rsplit("(", 1)[1].split(")", 1)[0]
                                    if "-" in dentro:
                                        col_o, tal_o = dentro.split("-", 1)
                                        if col_o in desc_o and tal_o in desc_o[col_o]:
                                            desc_o[col_o][tal_o] = int(desc_o[col_o][tal_o]) + cant_orig
                                supabase.table("productos").update({
                                    "stock": int(po["stock"]) + cant_orig,
                                    "descripcion": json.dumps(desc_o),
                                }).eq("id", po["id"]).execute()

                    if not es_srv_nuevo:
                        pn_db = supabase.table("productos").select("*").eq("id", int(item_nuevo["id"])).execute().data[0]
                        desc_n = cargar_json_seguro(pn_db["descripcion"])
                        if matriz_n:
                            desc_n[n_col][n_tal] = max(0, int(desc_n[n_col][n_tal]) - int(n_cant))
                            supabase.table("productos").update({
                                "stock": max(0, int(pn_db["stock"]) - int(n_cant)),
                                "descripcion": json.dumps(desc_n),
                            }).eq("id", pn_db["id"]).execute()
                            nombre_nuevo_rep = f"{item_nuevo['nombre']} ({n_col}-{n_tal})"
                        else:
                            supabase.table("productos").update({
                                "stock": max(0, int(pn_db["stock"]) - int(n_cant)),
                            }).eq("id", pn_db["id"]).execute()
                            nombre_nuevo_rep = item_nuevo["nombre"]
                    else:
                        nombre_nuevo_rep = f"[SERVICIO] {item_nuevo['nombre']}"

                    pagado_prev = float(v_orig.get("monto_pagado") or precio_orig_total)
                    if diferencia > 0 and cobrando_hoy:
                        nuevo_pagado = round(pagado_prev + diferencia, 2)
                    elif diferencia < 0:
                        nuevo_pagado = min(pagado_prev, nuevo_total)
                    else:
                        nuevo_pagado = pagado_prev

                    nuevo_saldo = max(0.0, round(nuevo_total - nuevo_pagado, 2))
                    nuevo_estado = "pagado" if nuevo_saldo <= 0 else ("parcial" if nuevo_pagado > 0 else "pendiente")
                    nueva_ganancia = round((float(n_pre) - float(item_nuevo.get("precio_inv") or 0)) * int(n_cant), 2)

                    supabase.table("ventas").update({
                        "producto": f"{nombre_nuevo_rep} [CAMBIO]",
                        "codigo_prod": item_nuevo["codigo"],
                        "cantidad": int(n_cant),
                        "precio_total": nuevo_total,
                        "ganancia": nueva_ganancia,
                        "monto_pagado": nuevo_pagado,
                        "saldo_pendiente": nuevo_saldo,
                        "estado_pago": nuevo_estado,
                    }).eq("id", int(v_orig["id"])).execute()

                    if diferencia > 0 and cobrando_hoy:
                        supabase.table("abonos").insert({
                            "venta_id": int(v_orig["id"]),
                            "monto": diferencia,
                            "metodo_pago": met_dif,
                            "fecha": datetime.now(ZONA_LOCAL).date().isoformat(),
                            "notas": f"Diferencia por cambio. {nota_chg}".strip(),
                        }).execute()

                    st.success(f"✅ Cambio aplicado en la venta #{v_orig['id']}.")
                    st.rerun()

# --- SECCIÓN: INVENTARIO ---
elif menu == "Inventario":
    if st.session_state.edit_id:
        st.header("✏️ Editor Maestro")
        p = supabase.table("productos").select("*").eq("id", st.session_state.edit_id).execute().data[0]
        es_servicio_ed = p.get("tipo") == "servicio"

        cats_opc = [c['valor'] for c in obtener_config("categoria")] or ["GENERAL"]
        subs_opc = [s['valor'] for s in obtener_config("subcategoria")] or ["GENERAL"]

        ce1, ce2 = st.columns(2)
        with ce1:
            e_tipo = st.selectbox(
                "Tipo",
                ["producto", "servicio"],
                index=1 if es_servicio_ed else 0,
                format_func=lambda x: "📦 Producto físico" if x == "producto" else "✨ Servicio / Personalización",
                key="ed_tipo",
            )
            e_cat = st.selectbox("Categoría", cats_opc, index=cats_opc.index(p['categoria']) if p['categoria'] in cats_opc else 0, key="ed_cat")
            e_sub = st.selectbox("Subcategoría", subs_opc, index=subs_opc.index(p['subcategoria']) if p['subcategoria'] in subs_opc else 0, key="ed_sub")
            e_sku = st.text_input("Código", p['codigo'], key="ed_sku")
            e_nom = st.text_input("Nombre", p['nombre'], key="ed_nom")
            e_pub = st.number_input("Precio Venta", value=float(p['precio_pub'] or 0), key="ed_pub")
            e_inv = st.number_input("Precio Costo", value=float(p['precio_inv'] or 0), key="ed_inv")
            e_desc = st.text_area("Notas / Detalles del servicio o producto", value=st.session_state.temp_matriz.get("_info_extra", ""), key="ed_desc")
            e_foto = st.file_uploader("Cambiar Foto", type=["jpg","png","jpeg"], key="ed_foto")

        with ce2:
            if e_tipo == "producto":
                st.write("**Variantes Existentes (Edita la cantidad directo)**")
                for cn, tallas in list(st.session_state.temp_matriz.items()):
                    if cn != "_info_extra":
                        for tn, qs in list(tallas.items()):
                            r1, r2, r3 = st.columns([2.5, 1.5, 0.7])
                            r1.write(f"🔹 **{cn}** | {tn}")
                            nuevo_stock = r2.number_input(
                                "Stock",
                                min_value=0,
                                value=int(qs),
                                step=1,
                                key=f"stk_{st.session_state.edit_id}_{cn}_{tn}",
                                label_visibility="collapsed"
                            )
                            st.session_state.temp_matriz[cn][tn] = int(nuevo_stock)
                            if r3.button("🗑️", key=f"del_{cn}_{tn}"):
                                del st.session_state.temp_matriz[cn][tn]
                                if not st.session_state.temp_matriz[cn]:
                                    del st.session_state.temp_matriz[cn]
                                st.rerun()

                st.divider()
                st.write("**➕ Agregar nueva variante**")
                ex_c = st.text_input("Color", key="v_c_ed").upper().strip()
                ex_t = st.text_input("Talla", key="v_t_ed").upper().strip()
                ex_s = st.number_input("Stock", 0, key="v_s_ed")
                if st.button("➕ Añadir / Sobrescribir Variante", key="btn_v_ed"):
                    if ex_c and ex_t:
                        st.session_state.temp_matriz.setdefault(ex_c, {})[ex_t] = int(ex_s)
                        st.rerun()
            else:
                st.info("✨ **Modo Servicio:** No requiere stock, colores ni tallas. Siempre estará disponible en Punto de Venta.")

        if st.button("💾 GUARDAR CAMBIOS", type="primary", use_container_width=True):
            url = subir_imagen_supabase(e_foto, e_sku) or p['foto_path']
            if e_tipo == "servicio":
                matriz_guardar = {"_info_extra": e_desc}
                total_e = 999999
            else:
                st.session_state.temp_matriz["_info_extra"] = e_desc
                matriz_guardar = st.session_state.temp_matriz
                v_val = {k: v for k, v in matriz_guardar.items() if k != "_info_extra"}
                total_e = sum(int(q) for c, t in v_val.items() for q in t.values())

            supabase.table("productos").update({
                "tipo": e_tipo,
                "codigo": e_sku, "nombre": e_nom, "categoria": e_cat, "subcategoria": e_sub,
                "precio_pub": e_pub, "precio_inv": e_inv, "stock": total_e,
                "descripcion": json.dumps(matriz_guardar), "foto_path": url
            }).eq("id", st.session_state.edit_id).execute()

            st.session_state.edit_id, st.session_state.temp_matriz = None, {}
            st.success("✅ Cambios aplicados")
            st.rerun()

    else:
        st.header("📦 Inventario y Servicios")
        es_admin = st.session_state.role == "admin"
        columnas_inv = (
            "id, tipo, codigo, nombre, categoria, subcategoria, stock, precio_pub, precio_inv, descripcion, foto_path"
            if es_admin
            else "id, tipo, codigo, nombre, categoria, subcategoria, stock, precio_pub, descripcion, foto_path"
        )
        res_i = supabase.table("productos").select(columnas_inv).order("codigo").execute()
        df_all = pd.DataFrame(res_i.data) if res_i.data else pd.DataFrame()
        if not df_all.empty and "tipo" not in df_all.columns:
            df_all["tipo"] = "producto"
        elif not df_all.empty:
            df_all["tipo"] = df_all["tipo"].fillna("producto")

        tab_prod, tab_serv, tab_nuevo = st.tabs(["📋 Productos", "✨ Servicios", "🆕 Nuevo"])

        def mostrar_tarjetas(df_sub, es_servicio=False):
            if df_sub.empty:
                st.info("No hay registros en esta sección.")
                return
            for _, r in df_sub.iterrows():
                c1, c2, c3, c4 = st.columns([1.4, 3.8, 0.55, 0.55])
                img_path = r.get('foto_path')
                if img_path and str(img_path).startswith("http"):
                    c1.image(img_path, width=120)
                else:
                    c1.write("✨" if es_servicio else "🚫")

                precio_venta = float(r.get('precio_pub') or 0)
                c2.markdown(
                    f"<div style='font-size:1.25rem; font-weight:700; line-height:1.25; margin-bottom:2px;'>"
                    f"{r['codigo']} - {r['nombre']}</div>",
                    unsafe_allow_html=True,
                )
                sub_txt = f"Servicio | {r['categoria']} > {r['subcategoria']}" if es_servicio else f"Stock: {r['stock']} | {r['categoria']} > {r['subcategoria']}"
                c2.caption(sub_txt)

                if es_admin:
                    precio_costo = float(r.get('precio_inv') or 0)
                    margen = precio_venta - precio_costo
                    c2.markdown(
                        f"<div style='display:flex; flex-wrap:wrap; gap:12px; margin-top:4px; align-items:baseline;'>"
                        f"<span style='font-size:1.18rem; font-weight:700;'>💵 Venta: ${precio_venta:,.2f}</span>"
                        f"<span style='font-size:1.12rem; font-weight:600; opacity:0.92;'>🏷️ Costo: ${precio_costo:,.2f}</span>"
                        f"<span style='font-size:1.05rem; font-weight:600; opacity:0.85;'>📈 Margen: ${margen:,.2f}</span>"
                        f"</div>",
                        unsafe_allow_html=True,
                    )
                else:
                    c2.markdown(
                        f"<div style='font-size:1.2rem; font-weight:700; margin-top:4px;'>"
                        f"💵 Venta: ${precio_venta:,.2f}</div>",
                        unsafe_allow_html=True,
                    )

                if es_admin:
                    if c3.button("✏️", key=f"e_{r['id']}"):
                        st.session_state.temp_matriz = cargar_json_seguro(r['descripcion'])
                        st.session_state.edit_id = r['id']
                        st.rerun()
                    if c4.button("🗑️", key=f"d_{r['id']}"):
                        supabase.table("productos").delete().eq("id", r['id']).execute()
                        st.rerun()
                st.divider()

        with tab_prod:
            busq_i = st.text_input("🔍 Filtrar productos...", key="busq_inv_prod")
            df_prod = df_all[df_all["tipo"] != "servicio"] if not df_all.empty else pd.DataFrame()
            if not df_prod.empty and busq_i:
                df_prod = df_prod[
                    df_prod['nombre'].str.contains(busq_i, case=False, na=False)
                    | df_prod['codigo'].str.contains(busq_i, case=False, na=False)
                ]
            mostrar_tarjetas(df_prod, es_servicio=False)

        with tab_serv:
            busq_s = st.text_input("🔍 Filtrar servicios...", key="busq_inv_serv")
            df_serv = df_all[df_all["tipo"] == "servicio"] if not df_all.empty else pd.DataFrame()
            if not df_serv.empty and busq_s:
                df_serv = df_serv[
                    df_serv['nombre'].str.contains(busq_s, case=False, na=False)
                    | df_serv['codigo'].str.contains(busq_s, case=False, na=False)
                ]
            mostrar_tarjetas(df_serv, es_servicio=True)

        with tab_nuevo:
            cats = [c['valor'] for c in obtener_config("categoria")] or ["GENERAL"]
            subs = [s['valor'] for s in obtener_config("subcategoria")] or ["GENERAL"]

            n_tipo = st.radio(
                "¿Qué vas a registrar?",
                ["producto", "servicio"],
                format_func=lambda x: "📦 Producto físico (con stock)" if x == "producto" else "✨ Servicio / Personalización (sin stock)",
                horizontal=True,
                key="n_tipo",
            )
            c_n1, c_n2 = st.columns(2)
            with c_n1:
                n_cat = st.selectbox("Categoría", cats, key="n_cat")
                n_sub = st.selectbox("Subcategoría", subs, key="n_sub")

                sku_auto = f"SRV-{generar_sku(n_cat, n_sub)}" if n_tipo == "servicio" else generar_sku(n_cat, n_sub)
                firma_auto = f"{n_tipo}|{n_cat}|{n_sub}"

                if (
                    "n_sku" not in st.session_state
                    or st.session_state.get("n_sku_firma") != firma_auto
                ):
                    st.session_state["n_sku"] = sku_auto
                    st.session_state["n_sku_firma"] = firma_auto

                col_sku, col_btn_sku = st.columns([4, 1])
                with col_sku:
                    n_sku = st.text_input("Código (SKU)", key="n_sku")
                with col_btn_sku:
                    st.write("")
                    if st.button("🔄", help="Regenerar SKU", key="btn_regen_sku"):
                        st.session_state["n_sku"] = sku_auto
                        st.rerun()

                n_nom = st.text_input("Nombre (ej. Estampado vinil frente)" if n_tipo == "servicio" else "Nombre", key="n_nom")
                n_pub = st.number_input("Precio Venta ($)", 0.0, key="n_pub")
                n_inv = st.number_input("Costo estimado insumos/mano de obra ($)" if n_tipo == "servicio" else "Costo ($)", 0.0, key="n_inv")
                n_desc = st.text_area("Notas / Detalles", key="n_desc")
                n_foto = st.file_uploader("Foto (opcional)", type=["jpg","png","jpeg"], key="n_foto")
            with c_n2:
                if n_tipo == "producto":
                    st.write("**Variantes**")
                    v_c = st.text_input("Color ", key="n_vc")
                    v_t = st.text_input("Talla ", key="n_vt")
                    v_s = st.number_input("Stock Inicial", 0, key="n_vs")
                    if st.button("➕ Añadir", key="n_add_var"):
                        if v_c and v_t:
                            st.session_state.temp_matriz.setdefault(v_c.upper().strip(), {})[v_t.upper().strip()] = int(v_s)
                    for cn, tallas in list(st.session_state.temp_matriz.items()):
                        if cn != "_info_extra":
                            for tn, qs in list(tallas.items()):
                                st.caption(f"📍 {cn} - {tn}: {qs}")
                else:
                    st.info("✨ Los servicios no descuentan inventario ni piden tallas/colores.")

            if st.button("💾 REGISTRAR", type="primary", use_container_width=True, key="n_btn_reg"):
                url = subir_imagen_supabase(n_foto, n_sku)
                if n_tipo == "servicio":
                    matriz_ins = {"_info_extra": n_desc}
                    total_s = 999999
                else:
                    st.session_state.temp_matriz["_info_extra"] = n_desc
                    matriz_ins = st.session_state.temp_matriz
                    v_solo = {k: v for k, v in matriz_ins.items() if k != "_info_extra"}
                    total_s = sum(int(q) for c, t in v_solo.items() for q in t.values())

                supabase.table("productos").insert({
                    "tipo": n_tipo,
                    "codigo": n_sku, "nombre": n_nom, "precio_pub": n_pub, "precio_inv": n_inv,
                    "stock": total_s, "descripcion": json.dumps(matriz_ins),
                    "categoria": n_cat, "subcategoria": n_sub, "foto_path": url
                }).execute()

                st.session_state.temp_matriz = {}
                st.session_state.pop("n_sku_firma", None)
                st.session_state.pop("n_sku", None)
                st.success("Registrado")
                st.rerun()
                
# --- SECCIÓN: CONFIGURACIÓN ---
elif menu == "Configuración" and st.session_state.role == "admin":
    st.header("⚙️ Configuración")
    opc_cfg = {"CATEGORÍAS": "categoria", "SUBCATEGORÍAS": "subcategoria", "VENDEDORES": "vendedor", "MÉTODOS DE PAGO": "metodo_pago"}
    tab_n = st.selectbox("Elemento:", list(opc_cfg.keys()))
    tipo_db = opc_cfg[tab_n]
    nv = st.text_input(f"Nuevo {tab_n}:").upper().strip()
    if st.button("➕ Añadir"):
        if nv: supabase.table("configuracion").insert({"tipo": tipo_db, "valor": nv}).execute(); st.rerun()
    for item in obtener_config(tipo_db):
        cv, cb = st.columns([4, 1])
        cv.write(f"• {item['valor']}")
        if cb.button("🗑️", key=f"cfg_{item['id']}"): 
            supabase.table("configuracion").delete().eq("id", item['id']).execute(); st.rerun()

# --- SECCIÓN: REPORTES ---
elif menu == "Reportes" and st.session_state.role == "admin":
    st.header("📊 Reportes Semanales")
    f1, f2 = st.columns(2)
    ini = f1.date_input("Inicio", datetime.now() - timedelta(days=7))
    fin = f2.date_input("Fin", datetime.now())
    res = supabase.table("ventas").select("*").gte("fecha_venta", ini.isoformat()).lte("fecha_venta", (fin + timedelta(days=1)).isoformat()).execute()
    if res.data:
        df = pd.DataFrame(res.data)
        st.metric("Venta Bruta", f"${df['precio_total'].sum():,.2f}")
        st.metric("Ganancia Neta", f"${df['ganancia'].sum():,.2f}")
        st.dataframe(df[["fecha_venta", "producto", "cantidad", "precio_total", "vendedor", "metodo_pago"]])
    else: st.warning("Sin ventas.")
    
    if res.data:
        df = pd.DataFrame(res.data)
        st.metric("Venta Bruta", f"${pd.to_numeric(df['precio_total'], errors='coerce').sum():,.2f}")
        st.metric("Ganancia Neta", f"${pd.to_numeric(df['ganancia'], errors='coerce').sum():,.2f}")
        st.dataframe(df[["fecha_venta", "producto", "cantidad", "precio_total", "vendedor", "metodo_pago"]], use_container_width=True, hide_index=True)

        st.divider()
        st.subheader("💸 Comisiones por Vendedor")
        c1, c2 = st.columns(2)
        base_com = c1.selectbox("Calcular comisión sobre", ["ganancia", "precio_total"], format_func=lambda x: "Ganancia neta" if x == "ganancia" else "Venta bruta", key="com_base")
        pct_com = c2.number_input("Porcentaje de comisión (%)", min_value=0.0, max_value=100.0, value=5.0, step=0.5, key="com_pct")

        df_com = calcular_comisiones_df(df, pct_com, base=base_com)
        st.metric("Total Comisiones del Periodo", f"${df_com['Comisión ($)'].sum():,.2f}")
        st.dataframe(df_com, use_container_width=True, hide_index=True)    

# --- SECCION: ASISTENCIA ---
elif menu == "Asistencia":
    st.header("🕒 Control de Asistencia")
    hoy_local = datetime.now(ZONA_LOCAL).date()
    ahora_local = datetime.now(ZONA_LOCAL).time().replace(microsecond=0)

    vendedores_cfg = [v["valor"] for v in obtener_config("vendedor")]
    lista_trabajadores = vendedores_cfg or ["equipo", "admin"]

    tab_reg, tab_calc = st.tabs(["⏱️ Entrada / Salida", "💵 Horas y Pago"]) if st.session_state.role == "admin" else (st.container(), None)

    with tab_reg:
        c1, c2 = st.columns(2)
        with c1:
            trabajador = st.selectbox("Trabajador", lista_trabajadores, key="asist_trab")
            fecha_reg = st.date_input("Fecha", value=hoy_local, key="asist_fecha")
        with c2:
            hora_ent = st.time_input("Horario de inicio", value=ahora_local, key="asist_ini")
            marcar_salida = st.checkbox("Registrar horario de término ahora", value=False, key="asist_chk_fin")
            hora_sal = st.time_input("Horario de término", value=ahora_local, key="asist_fin", disabled=not marcar_salida)

        notas_asist = st.text_input("Notas (opcional)", key="asist_notas")

        # Buscar si ya existe un registro abierto hoy para ese trabajador
        abierto = (
            supabase.table("asistencia")
            .select("*")
            .eq("trabajador", trabajador.strip().upper())
            .eq("fecha", fecha_reg.isoformat())
            .is_("hora_salida", "null")
            .order("id", desc=True)
            .limit(1)
            .execute()
            .data
        )

        col_b1, col_b2 = st.columns(2)
        if col_b1.button("✅ Registrar Entrada", type="primary", use_container_width=True):
            horas_calc = calcular_horas(fecha_reg, hora_ent, hora_sal) if marcar_salida else 0
            payload = {
                "trabajador": trabajador.strip().upper(),
                "rol": st.session_state.role,
                "fecha": fecha_reg.isoformat(),
                "hora_entrada": hora_ent.strftime("%H:%M:%S"),
                "hora_salida": hora_sal.strftime("%H:%M:%S") if marcar_salida else None,
                "horas_trabajadas": horas_calc,
                "notas": notas_asist.strip() or None,
            }
            supabase.table("asistencia").insert(payload).execute()
            st.success("Entrada registrada.")
            st.rerun()

        if abierto and col_b2.button("🏁 Cerrar Turno (Salida)", use_container_width=True):
            reg_id = abierto[0]["id"]
            horas_calc = calcular_horas(abierto[0]["fecha"], abierto[0]["hora_entrada"], hora_sal)
            supabase.table("asistencia").update({
                "hora_salida": hora_sal.strftime("%H:%M:%S"),
                "horas_trabajadas": horas_calc,
            }).eq("id", reg_id).execute()
            st.success(f"Salida registrada ({horas_calc:.2f} hrs).")
            st.rerun()

        st.divider()
        st.subheader("Registros del día")
        res_dia = (
            supabase.table("asistencia")
            .select("*")
            .eq("fecha", fecha_reg.isoformat())
            .order("id", desc=True)
            .execute()
        )
        if res_dia.data:
            df_dia = pd.DataFrame(res_dia.data)
            if st.session_state.role != "admin":
                df_dia = df_dia[df_dia["trabajador"] == trabajador.strip().upper()]
            st.dataframe(
                df_dia[["id", "trabajador", "fecha", "hora_entrada", "hora_salida", "horas_trabajadas", "notas"]],
                use_container_width=True,
                hide_index=True,
            )

            if st.session_state.role == "admin":
                st.caption("Administración: eliminar registro de asistencia")
                opciones_borrar = {
                    f"#{r['id']} | {r['trabajador']} | {r['fecha']} ({r['hora_entrada']} - {r.get('hora_salida') or 'abierto'})": r["id"]
                    for r in res_dia.data
                }
                col_sel, col_btn = st.columns([3, 1])
                etiqueta_sel = col_sel.selectbox("Registro a eliminar", list(opciones_borrar.keys()), key="del_asist_sel")
                confirmar_del = st.checkbox("Confirmar eliminación permanente", key="del_asist_chk")

                if col_btn.button("🗑️ Eliminar", use_container_width=True, disabled=not confirmar_del):
                    reg_borrar_id = opciones_borrar[etiqueta_sel]
                    supabase.table("asistencia").delete().eq("id", reg_borrar_id).execute()
                    st.success(f"Registro #{reg_borrar_id} eliminado.")
                    st.rerun()
        else:
            st.info("Sin registros para la fecha seleccionada.")

    if st.session_state.role == "admin" and tab_calc is not None:
        with tab_calc:
            f1, f2, f3 = st.columns(3)
            ini_p = f1.date_input("Desde", value=hoy_local - timedelta(days=7), key="pay_ini")
            fin_p = f2.date_input("Hasta", value=hoy_local, key="pay_fin")
            tarifa_hora = f3.number_input("Pago por hora ($)", min_value=0.0, value=60.0, step=5.0, key="pay_rate")

            res_p = (
                supabase.table("asistencia")
                .select("*")
                .gte("fecha", ini_p.isoformat())
                .lte("fecha", fin_p.isoformat())
                .order("fecha", desc=True)
                .execute()
            )
            if res_p.data:
                df_p = pd.DataFrame(res_p.data)
                df_p["horas_trabajadas"] = pd.to_numeric(df_p["horas_trabajadas"], errors="coerce").fillna(0.0)
                resumen = (
                    df_p.groupby("trabajador", as_index=False)["horas_trabajadas"]
                    .sum()
                    .rename(columns={"horas_trabajadas": "Horas Totales"})
                )
                resumen["Pago Estimado ($)"] = (resumen["Horas Totales"] * tarifa_hora).round(2)

                st.metric("Total Horas del Periodo", f"{resumen['Horas Totales'].sum():.2f} hrs")
                st.metric("Nómina Estimada", f"${resumen['Pago Estimado ($)'].sum():,.2f}")
                st.dataframe(resumen, use_container_width=True, hide_index=True)

                st.caption("Detalle de jornadas (si algún registro quedó sin hora de salida, marca 0.00 hrs hasta cerrarlo):")
                st.dataframe(
                    df_p[["fecha", "trabajador", "hora_entrada", "hora_salida", "horas_trabajadas", "notas"]],
                    use_container_width=True,
                    hide_index=True,
                )
            else:
                st.warning("No hay asistencias en ese rango de fechas.")
