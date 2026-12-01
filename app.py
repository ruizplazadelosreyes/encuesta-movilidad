import streamlit as st
import folium
from folium.plugins import Draw
from streamlit_folium import st_folium
import streamlit.components.v1 as components
import math
import json
import io
import uuid
import pandas as pd
import geopandas as gpd
from datetime import datetime
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseUpload

st.set_page_config(page_title="Rutas Dinámicas", layout="wide")
st.title("Evaluación de Movilidad por Tramos")

def subir_excel_a_drive(df_tramos, nombre_archivo):
    info = st.secrets["google_drive_oauth"]
    creds = Credentials(
        token=None,
        refresh_token=info["refresh_token"],
        token_uri=info["token_uri"],
        client_id=info["client_id"],
        client_secret=info["client_secret"],
        scopes=["https://www.googleapis.com/auth/drive.file"]
    )
    service = build("drive", "v3", credentials=creds)

    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        df_tramos.to_excel(writer, index=False, sheet_name="Tramos_Evaluados")
    buffer.seek(0)

    metadata = {
        "name": nombre_archivo,
        "parents": [info["folder_id"]]
    }
    media = MediaIoBaseUpload(
        buffer,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        resumable=True
    )
    return service.files().create(
        body=metadata,
        media_body=media,
        fields="id, name"
    ).execute()

TEXTO_CONSENTIMIENTO = """
**Consentimiento Informado**

Estimado/a participante: Le invitamos a participar en el estudio sobre percepción de inseguridad en itinerarios peatonales habituales.
- Metodología: Evaluar tramos de su ruta cotidiana apoyándose en un visor de imágenes 360°.
- Voluntariedad: Su participación es voluntaria.
- Confidencialidad: No se registrarán nombres, correos electrónicos ni direcciones exactas.
"""

ESCALA_SEGURIDAD = ["Muy seguro", "Seguro", "Ni seguro ni inseguro", "Inseguro", "Muy inseguro"]
ESCALA_ILUMINACION = ["Ninguna inseguridad", "Poca", "Algo", "Bastante", "Mucha inseguridad"]

ITEMS_DIA = [("seguridad_dia", "¿Qué tan seguro/a se siente al caminar por este tramo de DÍA?", ESCALA_SEGURIDAD)]
ITEMS_NOCHE = [
    ("seguridad_noche", "¿Qué tan seguro/a se siente al caminar por este tramo de NOCHE?", ESCALA_SEGURIDAD),
    ("iluminacion_noche", "¿Cuánta inseguridad le genera la iluminación de este tramo de noche?", ESCALA_ILUMINACION)
]

CATEGORIAS_INSEGURIDAD = {
    "Calle (Vereda y Calzada)": ["Vereda en mal estado", "Vereda estrecha u obstruida", "Pendiente alta", "Pocas salidas o calles de escape"],
    "Plazas y Espacios Públicos": ["Poco uso o abandono nocturno", "Mobiliario en mal estado", "Áreas verdes descuidadas"],
    "Paraderos de Transporte": ["Aislado o con poco uso de noche", "Infraestructura en mal estado", "Poca circulación de vehículos"],
    "Basura y Rayados": ["Acumulación de basura", "Presencia de perros callejeros", "Malos olores", "Grafitis o vandalismo"],
    "Arboleda y Vegetación": ["Escondites o poca visibilidad", "Mala mantención", "Sombra que oscurece", "Ramas que tapan luminarias"],
    "Sitios Eriazos o Abandonados": ["Escondites o puntos ciegos", "Uso indebido del terreno", "Sin cierre perimetral"],
    "Comercio Informal o Ilegal": ["Comercio informal nocturno", "Venta de drogas"],
    "Consumo y Reuniones en Calle": ["Consumo de alcohol", "Consumo de drogas", "Grupos numerosos", "Ruido o altercados"],
    "Presencia de Personas": ["Muy poca gente / soledad", "Aglomeración molesta", "Grupos que generan incomodidad"],
    "Situaciones delictivas": ["Me ha ocurrido a mí", "Le ocurrió a alguien cercano", "Comentarios del barrio", "Redes sociales", "Prefiero no decir"],
    "Acoso": ["Me ha ocurrido a mí", "Le ocurrió a alguien cercano", "Comentarios del barrio", "Redes sociales", "Prefiero no decir"]
}

OPC_SEXO, OPC_EDUCACION = ["Mujer", "Hombre", "Otro", "Prefiero no decir"], ["Básica", "Media", "Técnica", "Universitaria"]
OPC_MOV_COND, OPC_MEDIOS = ["Sí", "No", "Prefiero no decir"], ["Caminata", "Transporte público", "Bicicleta", "Vehículo particular", "Taxi"]
OPC_DIAS, OPC_HORA = ["Entre semana", "Fin de semana", "Toda la semana"], ["Mañana (08-12)", "Tarde (12-18)", "Madrugada (<08)", "Noche (>=18)"]
OPC_MOTIVO, OPC_RAZON = ["Empleo", "Estudios", "Ocio", "Deporte", "Compras", "Otro"], ["Comodidad", "Seguridad", "Rapidez", "Economía"]
OPC_FREQ = ["Diariamente", "Varias veces por semana", "Ocasionalmente", "Nunca de día/noche"]

with st.sidebar:
    st.header("Configuración")
    n = st.slider("Número de tramos", 5, 20, 7)
    archivo_shp = st.file_uploader("Sube el Shapefile (.zip comprimido)", type=["zip"])
    clave_secret = st.secrets.get("google_maps_api_key", "")
    clave = st.text_input("Clave Google Maps API", value=clave_secret, type="password")

gdf_barrio, centro_mapa, zoom_mapa = None, [-36.815, -73.045], 15
if archivo_shp is not None:
    try:
        gdf_barrio = gpd.read_file(archivo_shp)
        if gdf_barrio.crs is not None and gdf_barrio.crs.to_epsg() != 4326:
            gdf_barrio = gdf_barrio.to_crs(epsg=4326)
        geom_union = gdf_barrio.union_all() if hasattr(gdf_barrio, "union_all") else gdf_barrio.unary_union
        centro_geom = geom_union.centroid
        centro_mapa = [centro_geom.y, centro_geom.x]
    except Exception as e:
        st.sidebar.error(f"Error al cargar Shapefile: {e}")

def distancia_m(lat1, lon1, lat2, lon2):
    dx = (lon2 - lon1) * 111320 * math.cos(math.radians(lat1))
    dy = (lat2 - lat1) * 110540
    return math.hypot(dx, dy)

def rumbo(lat1, lon1, lat2, lon2):
    return (math.degrees(math.atan2((lon2 - lon1) * math.cos(math.radians(lat1)), lat2 - lat1)) + 360) % 360

def acumuladas(coords):
    cum = [0.0]
    for a, b in zip(coords[:-1], coords[1:]):
        cum.append(cum[-1] + distancia_m(a[1], a[0], b[1], b[0]))
    return cum

def interpolar(coords, cum, d):
    d = min(max(d, 0), cum[-1])
    for j in range(len(coords) - 1):
        if cum[j] <= d <= cum[j + 1]:
            seg = cum[j + 1] - cum[j]
            t = 0 if seg == 0 else (d - cum[j]) / seg
            return [
                coords[j][0] + (coords[j + 1][0] - coords[j][0]) * t,
                coords[j][1] + (coords[j + 1][1] - coords[j][1]) * t
            ]
    return list(coords[-1])

def dividir_ruta(coords, n):
    cum = acumuladas(coords)
    total, tramos = cum[-1], []
    for k in range(n):
        d0, d1 = k * total / n, (k + 1) * total / n
        pts = [interpolar(coords, cum, d0)] + [coords[j] for j in range(len(coords)) if d0 < cum[j] < d1] + [interpolar(coords, cum, d1)]
        dm = (d0 + d1) / 2
        tramos.append({
            "pts": pts,
            "mid": interpolar(coords, cum, dm),
            "heading": rumbo(
                interpolar(coords, cum, dm - 3)[1], interpolar(coords, cum, dm - 3)[0],
                interpolar(coords, cum, dm + 3)[1], interpolar(coords, cum, dm + 3)[0]
            ),
            "largo": d1 - d0
        })
    return tramos, total

def html_streetview(lat, lon, heading, key):
    return f"""<div id='pano' style='width:100%;height:420px; border-radius: 8px;'></div>
<script>
function initPano() {{
  const sv = new google.maps.StreetViewService();
  sv.getPanorama({{location: {{lat: {lat}, lng: {lon}}}, radius: 30, source: google.maps.StreetViewSource.OUTDOOR}}, (data, status) => {{
    if (status !== 'OK') {{
      document.getElementById('pano').innerHTML = '<div style="padding:20px;">Street View no disponible en este tramo.</div>';
      return;
    }}
    const pano = new google.maps.StreetViewPanorama(document.getElementById('pano'), {{
      pano: data.location.pano, pov: {{heading: {heading:.0f}, pitch: 0}}, zoom: 1,
      gestureHandling: 'auto', clickToGo: false, disableDefaultUI: true, showRoadLabels: false
    }});
  }});
}}
</script><script async src='https://maps.googleapis.com/maps/api/js?key={key}&callback=initPano'></script>"""

def visor_360(tramo):
    lon, lat = tramo["mid"]
    hdg = tramo["heading"]
    if clave:
        components.html(html_streetview(lat, lon, hdg, clave), height=430)
    else:
        st.warning("⚠️ Usando visor básico (sin bloqueo de navegación). Ingresa la Clave API de Google para bloquearlo.")
        components.iframe(f"https://maps.google.com/maps?layer=c&cbll={lat},{lon}&cbp=12,{hdg:.0f},0,0,0&source=embed&output=svembed", height=430)

etapa = st.session_state.get("etapa", "consentimiento")
if etapa == "consentimiento":
    st.header("Parte A · Consentimiento")
    st.markdown(TEXTO_CONSENTIMIENTO)
    if st.checkbox("Acepto participar voluntariamente"):
        if st.button("Comenzar", type="primary"):
            st.session_state.update({
                "etapa": "perfil",
                "encuestado_id": str(uuid.uuid4()),
                "inicio": datetime.now().isoformat(timespec="seconds")
            })
            st.rerun()
    st.stop()

if etapa == "perfil":
    st.header("Parte B · Perfil")
    st.number_input("Edad", 18, 120, value=None, step=1, key="p_edad")
    st.selectbox("Sexo", OPC_SEXO, index=None, key="p_sexo")
    st.selectbox("Educación", OPC_EDUCACION, index=None, key="p_educacion")
    st.radio("Dificultad de movilidad a pie", OPC_MOV_COND, index=None, key="p_condicion", horizontal=True)
    st.radio("¿Se desplaza a pie de manera habitual por su barrio?", ["Sí", "No"], index=None, key="p_usa_barrio", horizontal=True)

    if st.session_state.get("p_usa_barrio") == "Sí":
        st.multiselect("Medio de transporte:", OPC_MEDIOS, key="p_medios")
        st.radio("Días de recorrido:", OPC_DIAS, index=None, key="p_dias")
        st.multiselect("Franja horaria:", OPC_HORA, key="p_horario")
        st.multiselect("Motivo:", OPC_MOTIVO, key="p_motivo")
        st.radio("Razón de elección:", OPC_RAZON, index=None, key="p_razon")

    st.radio("¿Ha sido víctima de delito en su barrio en los últimos 12 meses?", ["Sí", "No", "Prefiero no decir"], index=None, key="p_vict")
    if st.button("Continuar", type="primary"):
        st.session_state["perfil"] = {
            "edad": st.session_state.p_edad,
            "sexo": st.session_state.p_sexo,
            "educacion": st.session_state.p_educacion,
            "condicion": st.session_state.p_condicion,
            "usa_barrio": st.session_state.p_usa_barrio,
            "medios": ", ".join(st.session_state.get("p_medios", [])),
            "dias": st.session_state.get("p_dias"),
            "horario": ", ".join(st.session_state.get("p_horario", [])),
            "motivo": ", ".join(st.session_state.get("p_motivo", [])),
            "razon": st.session_state.get("p_razon"),
            "victima": st.session_state.p_vict
        }
        st.session_state["etapa"] = "ruta"
        st.rerun()
    st.stop()

st.markdown("### C.1 Dibuja tu ruta en el mapa")
m = folium.Map(location=centro_mapa, zoom_start=zoom_mapa, tiles="OpenStreetMap")
if gdf_barrio is not None:
    folium.GeoJson(gdf_barrio, style_function=lambda x: {'fillColor': '#3388ff', 'color': '#3388ff', 'weight': 2, 'fillOpacity': 0.1}).add_to(m)
Draw(export=False, draw_options={'polyline': True, 'polygon': False, 'circle': False, 'rectangle': False, 'marker': False}).add_to(m)
datos_mapa = st_folium(m, height=420, use_container_width=True, returned_objects=["all_drawings"], key="map_dibujo")

if datos_mapa and datos_mapa.get("all_drawings"):
    st.session_state["ruta"] = datos_mapa["all_drawings"][-1]["geometry"]["coordinates"]

ruta = st.session_state.get("ruta")
if not ruta or len(ruta) < 2:
    st.warning("Dibuja una ruta de al menos 2 puntos para comenzar.")
    st.stop()

firma = (tuple((round(c[0], 5), round(c[1], 5)) for c in ruta), n)
if st.session_state.get("firma") != firma:
    st.session_state.update({
        "firma": firma,
        "resp": {},
        "tramo": 1,
        "ruta_id": datetime.now().strftime("%Y%m%d_%H%M%S")
    })

tramos, total = dividir_ruta(ruta, n)
resp = st.session_state["resp"]

idx = st.session_state.get("tramo", 1) - 1
tramo = tramos[idx]

col_visor, col_mini = st.columns([3, 2])
with col_visor:
    st.subheader(f"Tramo {idx + 1} de {n}")
    if st.button("🔄 Reiniciar este tramo", use_container_width=True):
        st.session_state["reset_key"] = st.session_state.get("reset_key", 0) + 1
        st.rerun()
    visor_360(tramo)

with col_mini:
    mini = folium.Map(location=[tramo["mid"][1], tramo["mid"][0]], zoom_start=17, tiles="OpenStreetMap")
    if gdf_barrio is not None:
        folium.GeoJson(gdf_barrio, style_function=lambda x: {'fillColor': '#3388ff', 'color': '#3388ff', 'weight': 1, 'fillOpacity': 0.05}).add_to(mini)
    for k, t in enumerate(tramos):
        folium.PolyLine([(p[1], p[0]) for p in t["pts"]], color="red" if k == idx else "#3388ff", weight=7 if k == idx else 4).add_to(mini)
    st_folium(mini, height=420, use_container_width=True, returned_objects=[], key="mini_map")

st.divider()
actual = resp.get(idx, {})
nuevo = {}

def safe_index(lst, val):
    try:
        return lst.index(val)
    except ValueError:
        return None

OPC_COIN = ["Coincide totalmente", "Cambios menores", "No coincide (cambió mucho)"]
nuevo["coin"] = st.radio("1. ¿La imagen coincide con el tramo actual hoy?", OPC_COIN, index=safe_index(OPC_COIN, actual.get("coin")), key=f"co_{idx}")
c1, c2 = st.columns(2)
nuevo["exp_dia"] = c1.radio("2. Frecuencia de tránsito (DÍA):", OPC_FREQ, index=safe_index(OPC_FREQ, actual.get("exp_dia")), key=f"ed_{idx}")
nuevo["exp_noc"] = c2.radio("3. Frecuencia de tránsito (NOCHE):", OPC_FREQ, index=safe_index(OPC_FREQ, actual.get("exp_noc")), key=f"en_{idx}")

tab_dia, tab_noche = st.tabs(["☀️ DÍA", "🌙 NOCHE"])
with tab_dia:
    for k, txt, esc in ITEMS_DIA:
        nuevo[k] = st.radio(txt, [1, 2, 3, 4, 5], index=actual.get(k, 3) - 1, horizontal=True, key=f"{k}_{idx}")
    cats_dia = st.multiselect("Factores de inseguridad (Día) - Máx 3:", list(CATEGORIAS_INSEGURIDAD.keys()), default=actual.get("cats_dia", []), max_selections=3, key=f"cd_{idx}")
    nuevo["cats_dia"] = cats_dia
    det_dia = {}
    for c in cats_dia:
        with st.expander(f"{c} (Día)"):
            det_dia[c] = {
                "int": st.slider("Intensidad", 1, 5, value=actual.get("det_dia", {}).get(c, {}).get("int", 3), key=f"id_{c}_{idx}"),
                "ele": st.multiselect("Detalle:", CATEGORIAS_INSEGURIDAD[c] + ["Otro"], default=actual.get("det_dia", {}).get(c, {}).get("ele", []), key=f"eld_{c}_{idx}")
            }
    nuevo["det_dia"] = det_dia

with tab_noche:
    for k, txt, esc in ITEMS_NOCHE:
        nuevo[k] = st.radio(txt, [1, 2, 3, 4, 5], index=actual.get(k, 3) - 1, horizontal=True, key=f"{k}_{idx}")
    cats_disp_noc = list(CATEGORIAS_INSEGURIDAD.keys()) + ["Iluminación (Solo Noche)"]
    cats_noc = st.multiselect("Factores de inseguridad (Noche) - Máx 3:", cats_disp_noc, default=actual.get("cats_noche", []), max_selections=3, key=f"cn_{idx}")
    nuevo["cats_noche"] = cats_noc
    det_noc = {}
    for c in cats_noc:
        with st.expander(f"{c} (Noche)"):
            opc = CATEGORIAS_INSEGURIDAD[c] if c in CATEGORIAS_INSEGURIDAD else ["Luminaria rota", "Luz tenue", "Mala cobertura", "Oscuridad absoluta"]
            det_noc[c] = {
                "int": st.slider("Intensidad", 1, 5, value=actual.get("det_noche", {}).get(c, {}).get("int", 3), key=f"in_{c}_{idx}"),
                "ele": st.multiselect("Detalle:", opc + ["Otro"], default=actual.get("det_noche", {}).get(c, {}).get("ele", []), key=f"eln_{c}_{idx}")
            }
    nuevo["det_noche"] = det_noc

resp[idx] = nuevo
st.session_state["resp"] = resp

st.divider()
col_nav_izq, col_nav_cen, col_nav_der = st.columns([1, 4, 1])
if col_nav_izq.button("◀ Anterior"):
    st.session_state["tramo"] = max(st.session_state.get("tramo", 1) - 1, 1)
    st.rerun()
if col_nav_der.button("Siguiente ▶"):
    st.session_state["tramo"] = min(st.session_state.get("tramo", 1) + 1, n)
    st.rerun()

req = ["coin", "exp_dia", "exp_noc"] + [k for k, _, _ in ITEMS_DIA] + [k for k, _, _ in ITEMS_NOCHE]
completos = sum(all(r.get(k) is not None for k in req) for r in resp.values())
st.progress(completos / n, f"Evaluado: {completos} de {n} tramos")

if completos == n:
    st.header("Parte C.5 · Conductas de Desvío")
    st.radio("1. ¿Regresa a su casa por el mismo camino?", ["Siempre el mismo", "A veces cambia", "Casi siempre cambia", "No realiza viaje de regreso"], index=None, key="c_regreso")
    if st.session_state.get("c_regreso") in ["A veces cambia", "Casi siempre cambia"]:
        st.multiselect("Motivos del desvío:", ["Oscuridad", "Poca afluencia de gente", "Temor a asaltos", "Mala iluminación", "Otra actividad", "Otro"], key="c_motivos")
    st.text_area("Comentarios finales o sugerencias (opcional):", key="c_comentarios")

    perfil = st.session_state.get("perfil", {})
    fecha_envio = datetime.now().isoformat(timespec="seconds")

    ENCABEZADOS = [
        "fecha_envio", "encuestado_id", "ruta_id",
        "edad", "sexo", "educacion", "condicion_movilidad", "usa_barrio",
        "medios", "dias", "horario", "motivo", "razon", "victima",
        "tramo", "largo_m", "coincide", "frec_dia", "frec_noc",
        "seg_dia", "seg_noc", "ilu_noc",
        "cats_dia", "detalle_dia_json", "cats_noc", "detalle_noc_json",
        "regreso_mismo_camino", "motivos_desvio", "comentarios", "coordenadas_tramo_json"
    ]

    filas_excel = []
    feats = []
    for k, t in enumerate(tramos):
        r = resp.get(k, {})
        fila = [
            fecha_envio,
            st.session_state.get("encuestado_id", ""),
            st.session_state.get("ruta_id", ""),
            perfil.get("edad"),
            perfil.get("sexo"),
            perfil.get("educacion"),
            perfil.get("condicion"),
            perfil.get("usa_barrio"),
            perfil.get("medios"),
            perfil.get("dias"),
            perfil.get("horario"),
            perfil.get("motivo"),
            perfil.get("razon"),
            perfil.get("victima"),
            k + 1,
            round(t["largo"], 1),
            r.get("coin"),
            r.get("exp_dia"),
            r.get("exp_noc"),
            r.get("seguridad_dia"),
            r.get("seguridad_noche"),
            r.get("iluminacion_noche"),
            ", ".join(r.get("cats_dia", [])),
            json.dumps(r.get("det_dia", {}), ensure_ascii=False),
            ", ".join(r.get("cats_noche", [])),
            json.dumps(r.get("det_noche", {}), ensure_ascii=False),
            st.session_state.get("c_regreso"),
            ", ".join(st.session_state.get("c_motivos", [])),
            st.session_state.get("c_comentarios"),
            json.dumps(t["pts"])
        ]
        filas_excel.append(fila)
        props = dict(zip(ENCABEZADOS, fila))
        feats.append({"type": "Feature", "geometry": {"type": "LineString", "coordinates": t["pts"]}, "properties": props})

    df_resultado = pd.DataFrame(filas_excel, columns=ENCABEZADOS)
    nombre_xlsx = f"encuesta_{st.session_state['ruta_id']}_{st.session_state['encuestado_id'][:8]}.xlsx"
    geojson_str = json.dumps({"type": "FeatureCollection", "features": feats}, indent=2, ensure_ascii=False)

    col_dl1, col_dl2 = st.columns(2)
    col_dl1.download_button("⬇ Descargar respaldo GeoJSON", geojson_str, file_name=f"ruta_{st.session_state['ruta_id']}.geojson", mime="application/geo+json")

    if col_dl2.button("Enviar Excel a Google Drive", type="primary"):
        try:
            subir_excel_a_drive(df_resultado, nombre_xlsx)
            st.success(f"¡Archivo '{nombre_xlsx}' guardado en tu carpeta de Google Drive!")
        except Exception as e:
            st.error(f"Error al subir el Excel a Google Drive: {e}")
