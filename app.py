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
    
    res = supabase.table("productos").select("*").gt("stock", 0).execute()
    if res.data:
        df_p = pd.DataFrame(res.data)
        busq_v = st.text_input("🔍 Buscar producto...")
        if busq_v: 
            df_p = df_p[df_p['nombre'].str.contains(busq_v, case=False) | df_p['codigo'].str.contains(busq_v, case=False)]
        
        if not df_p.empty:
            sel_list = [f"{r['codigo']} - {r['nombre']}" for _, r in df_p.iterrows()]
            sel = st.selectbox("Seleccionar Producto", sel_list)
            item = df_p[df_p['codigo'] == sel.split(" - ")[0]].iloc[0]
            
            c1, c2 = st.columns([1, 2])
            with c1:
                f_url = item.get('foto_path')
                if f_url and str(f_url).startswith("http"):
                    st.image(f_url, width=250)
                else: st.info("Sin imagen")
            with c2:
                data_desc = cargar_json_seguro(item['descripcion'])
                matriz = {k: v for k, v in data_desc.items() if k != "_info_extra"}
                
                if matriz:
                    v_col = st.selectbox("Color", list(matriz.keys()))
                    v_tal = st.selectbox("Talla", list(matriz[v_col].keys()))
                    stock_v = matriz[v_col][v_tal]
                    st.metric("Stock disponible", stock_v)
                    v_cant = st.number_input("Cantidad", 1, max(1, int(stock_v)))
                else:
                    v_col, v_tal, v_cant = "N/A", "N/A", st.number_input("Cantidad", 1, int(item['stock']))

                v_pre = st.number_input("Precio ($)", value=float(item['precio_pub']))
                sel_vendedor = st.selectbox("Vendedor", vendedores)
                
                if st.button("➕ Añadir al carrito", use_container_width=True):
                    st.session_state.carrito.append({
                        "temp_id": datetime.now().timestamp(), "id": item['id'], "Producto": item['nombre'], 
                        "Cantidad": v_cant, "Precio": v_pre, "Color": v_col, "Talla": v_tal,
                        "Vendedor": sel_vendedor, "es_matriz": bool(matriz), "codigo": item['codigo'],
                        "precio_inv": float(item['precio_inv'])
                    })
                    st.success("Añadido")

    if st.session_state.carrito:
        st.divider()
        st.subheader("🛒 Resumen")
        sel_metodo = st.selectbox("Pago", metodos)
        total_vta = sum(p['Precio'] * p['Cantidad'] for p in st.session_state.carrito)
        
        for i, p in enumerate(st.session_state.carrito):
            col_t, col_b = st.columns([5, 1])
            col_t.write(f"**{p['Cantidad']}x {p['Producto']}** ({p['Color']}/{p['Talla']}) — `${p['Precio']*p['Cantidad']:,.2f}`")
            if col_b.button("❌", key=f"del_v_{p['temp_id']}"):
                st.session_state.carrito.pop(i); st.rerun()
        
        st.write(f"### Total: ${total_vta:,.2f}")
        if st.button("🚀 FINALIZAR VENTA", type="primary", use_container_width=True):
            for p in st.session_state.carrito:
                prod_db = supabase.table("productos").select("*").eq("id", p['id']).execute().data[0]
                full_desc = cargar_json_seguro(prod_db['descripcion'])
                if p['es_matriz']:
                    full_desc[p['Color']][p['Talla']] -= p['Cantidad']
                    supabase.table("productos").update({"stock": prod_db['stock']-p['Cantidad'], "descripcion": json.dumps(full_desc)}).eq("id", p['id']).execute()
                    nombre_rep = f"{p['Producto']} ({p['Color']}-{p['Talla']})"
                else:
                    supabase.table("productos").update({"stock": prod_db['stock']-p['Cantidad']}).eq("id", p['id']).execute()
                    nombre_rep = p['Producto']
                
                supabase.table("ventas").insert({
                    "producto": nombre_rep, "codigo_prod": p['codigo'], "cantidad": p['Cantidad'],
                    "precio_total": p['Precio']*p['Cantidad'], "ganancia": (p['Precio']-p['precio_inv'])*p['Cantidad'],
                    "vendedor": p['Vendedor'], "metodo_pago": sel_metodo, "fecha_venta": datetime.now(ZONA_LOCAL).isoformat()
                }).execute()
            st.session_state.carrito = []; st.success("Venta Exitosa"); st.rerun()

# --- SECCIÓN: INVENTARIO ---
elif menu == "Inventario":
    if st.session_state.edit_id:
        st.header("✏️ Editor Maestro")
        p = supabase.table("productos").select("*").eq("id", st.session_state.edit_id).execute().data[0]
        
        cats_opc = [c['valor'] for c in obtener_config("categoria")] or ["GENERAL"]
        subs_opc = [s['valor'] for s in obtener_config("subcategoria")] or ["GENERAL"]
        
        ce1, ce2 = st.columns(2)
        with ce1:
            e_cat = st.selectbox("Categoría", cats_opc, index=cats_opc.index(p['categoria']) if p['categoria'] in cats_opc else 0, key="ed_cat")
            e_sub = st.selectbox("Subcategoría", subs_opc, index=subs_opc.index(p['subcategoria']) if p['subcategoria'] in subs_opc else 0, key="ed_sub")
            e_sku = st.text_input("Código", p['codigo'], key="ed_sku")
            e_nom = st.text_input("Nombre", p['nombre'], key="ed_nom")
            e_pub = st.number_input("Precio Venta", value=float(p['precio_pub']), key="ed_pub")
            e_inv = st.number_input("Precio Costo", value=float(p['precio_inv']), key="ed_inv")
            e_desc = st.text_area("Notas", value=st.session_state.temp_matriz.get("_info_extra", ""), key="ed_desc")
            e_foto = st.file_uploader("Cambiar Foto", type=["jpg","png","jpeg"], key="ed_foto")
        
        with ce2:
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

        if st.button("💾 GUARDAR CAMBIOS", type="primary", use_container_width=True):
            url = subir_imagen_supabase(e_foto, e_sku) or p['foto_path']
            st.session_state.temp_matriz["_info_extra"] = e_desc
            v_val = {k: v for k, v in st.session_state.temp_matriz.items() if k != "_info_extra"}
            total_e = sum(int(q) for c, t in v_val.items() for q in t.values())
            
            supabase.table("productos").update({
                "codigo": e_sku, "nombre": e_nom, "categoria": e_cat, "subcategoria": e_sub,
                "precio_pub": e_pub, "precio_inv": e_inv, "stock": total_e, 
                "descripcion": json.dumps(st.session_state.temp_matriz), "foto_path": url
            }).eq("id", st.session_state.edit_id).execute()
            
            st.session_state.edit_id, st.session_state.temp_matriz = None, {}
            st.success("✅ Cambios aplicados")
            st.rerun()

    else:
        st.header("📦 Inventario")
        t_opc = ["📋 Lista", "🆕 Nuevo"]
        tabs = st.tabs(t_opc)

        with tabs[0]:
            busq_i = st.text_input("🔍 Filtrar...")
            es_admin = st.session_state.role == "admin"
            columnas_inv = (
                "id, codigo, nombre, categoria, subcategoria, stock, precio_pub, precio_inv, descripcion, foto_path"
                if es_admin
                else "id, codigo, nombre, categoria, subcategoria, stock, precio_pub, descripcion, foto_path"
            )
            res_i = supabase.table("productos").select(columnas_inv).order("codigo").execute()
            if res_i.data:
                df_i = pd.DataFrame(res_i.data)
                if busq_i:
                    df_i = df_i[
                        df_i['nombre'].str.contains(busq_i, case=False, na=False)
                        | df_i['codigo'].str.contains(busq_i, case=False, na=False)
                    ]
                for _, r in df_i.iterrows():
                    c1, c2, c3, c4 = st.columns([1.1, 4.2, 0.55, 0.55])
                    
                    # --- FIX: VALIDACIÓN DE IMAGEN REFORZADA ---
                    img_path = r.get('foto_path')
                    if img_path and str(img_path).startswith("http"):
                        c1.image(img_path, width=88)
                    else:
                        c1.write("🚫")
                    
                    precio_venta = float(r.get('precio_pub') or 0)
                    c2.markdown(
                        f"<div style='font-size:1.25rem; font-weight:700; line-height:1.25; margin-bottom:2px;'>"
                        f"{r['codigo']} - {r['nombre']}</div>",
                        unsafe_allow_html=True,
                    )
                    c2.caption(f"Stock: {r['stock']} | {r['categoria']} > {r['subcategoria']}")
                    if es_admin:
                        precio_costo = float(r.get('precio_inv') or 0)
                        margen = precio_venta - precio_costo
                        c2.markdown(
                            f"<div style='display:flex; flex-wrap:wrap; gap:12px; margin-top:4px; align-items:baseline;'>"
                            f"<span style='font-size:2.00rem; font-weight:700;'>💵 Venta: ${precio_venta:,.2f}</span>"
                            f"<span style='font-size:1.12rem; font-weight:600; opacity:0.92;'>🏷️ Costo: ${precio_costo:,.2f}</span>"
                            f"<span style='font-size:1.05rem; font-weight:600; opacity:0.85;'>📈 Margen: ${margen:,.2f}</span>"
                            f"</div>",
                            unsafe_allow_html=True,
                        )
                    else:
                        c2.markdown(
                            f"<div style='font-size:2.00rem; font-weight:700; margin-top:4px;'>"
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

        with tabs[1]:
            cats = [c['valor'] for c in obtener_config("categoria")] or ["GENERAL"]
            subs = [s['valor'] for s in obtener_config("subcategoria")] or ["GENERAL"]
            c_n1, c_n2 = st.columns(2)
            with c_n1:
                n_cat = st.selectbox("Categoría", cats)
                n_sub = st.selectbox("Subcategoría", subs)
                n_sku = st.text_input("Código (SKU)", value=generar_sku(n_cat, n_sub))
                n_nom = st.text_input("Nombre")
                n_pub = st.number_input("Venta", 0.0)
                n_inv = st.number_input("Costo", 0.0)
                n_desc = st.text_area("Notas")
                n_foto = st.file_uploader("Foto", type=["jpg","png","jpeg"])
            with c_n2:
                st.write("**Variantes**")
                v_c, v_t, v_s = st.text_input("Color "), st.text_input("Talla "), st.number_input("Stock Inicial", 0)
                if st.button("➕ Añadir"):
                    if v_c and v_t:
                        st.session_state.temp_matriz.setdefault(v_c.upper().strip(), {})[v_t.upper().strip()] = int(v_s)
                for cn, tallas in list(st.session_state.temp_matriz.items()):
                    if cn != "_info_extra":
                        for tn, qs in list(tallas.items()):
                            st.caption(f"📍 {cn} - {tn}: {qs}")
            
            if st.button("💾 REGISTRAR", type="primary", use_container_width=True):
                url = subir_imagen_supabase(n_foto, n_sku)
                st.session_state.temp_matriz["_info_extra"] = n_desc
                v_solo = {k: v for k, v in st.session_state.temp_matriz.items() if k != "_info_extra"}
                total_s = sum(int(q) for c, t in v_solo.items() for q in t.values())
                supabase.table("productos").insert({
                    "codigo": n_sku, "nombre": n_nom, "precio_pub": n_pub, "precio_inv": n_inv, 
                    "stock": total_s, "descripcion": json.dumps(st.session_state.temp_matriz), 
                    "categoria": n_cat, "subcategoria": n_sub, "foto_path": url
                }).execute()
                st.session_state.temp_matriz = {}; st.success("Registrado"); st.rerun()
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
