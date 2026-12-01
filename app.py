import streamlit as st
import folium
from folium.plugins import Draw
from streamlit_folium import st_folium
import streamlit.components.v1 as components
import math
import json
import os
import io
import uuid
import pandas as pd
import geopandas as gpd
from datetime import datetime
import glob

st.set_page_config(page_title="Rutas Dinámicas", layout="wide")
st.title("Evaluación de Movilidad por Tramos")

DIR_DRIVE = "/content/drive/MyDrive/encuesta_espacial"
if os.path.isdir("/content/drive/MyDrive"):
    os.makedirs(DIR_DRIVE, exist_ok=True)
    DIR_SALIDA = DIR_DRIVE
else:
    DIR_SALIDA = "."

TEXTO_CONSENTIMIENTO = """
**Consentimiento Informado**

Estimado/a participante: Le invitamos a participar en el estudio sobre percepción de inseguridad en itinerarios peatonales habituales.
• Metodología: Evaluar tramos de su ruta cotidiana apoyándose en un visor de imágenes 360°.
• Voluntariedad: Su participación es voluntaria.
• Confidencialidad: No se registrarán nombres, correos electrónicos ni direcciones exactas.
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

# Configuraciones fijas
n = 3
archivo_shp = "barrio_norte.zip"

with st.sidebar:
    st.header("Configuración")
    clave = st.text_input("Clave Google Maps API", type="password")
    st.info(f"Número de tramos fijado en: {n}")
    st.info(f"Shapefile base: {archivo_shp}")

gdf_barrio, centro_mapa, zoom_mapa = None, [-36.815, -73.045], 15
if os.path.exists(archivo_shp):
    try:
        gdf_barrio = gpd.read_file(archivo_shp)
        if gdf_barrio.crs is not None and gdf_barrio.crs.to_epsg() != 4326:
            gdf_barrio = gdf_barrio.to_crs(epsg=4326)
        centro_geom = gdf_barrio.unary_union.centroid
        centro_mapa = [centro_geom.y, centro_geom.x]
    except Exception as e:
        st.sidebar.error(f"Error al cargar Shapefile fijo '{archivo_shp}': {e}")
else:
     st.sidebar.warning(f"El archivo {archivo_shp} no se encuentra en el directorio. Asegúrate de subirlo.")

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
            return [coords[j][0] + (coords[j + 1][0] - coords[j][0]) * t,
                    coords[j][1] + (coords[j + 1][1] - coords[j][1]) * t]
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
            "heading": rumbo(interpolar(coords, cum, dm - 3)[1], interpolar(coords, cum, dm - 3)[0], interpolar(coords, cum, dm + 3)[1], interpolar(coords, cum, dm + 3)[0]),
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
            st.session_state.update({"etapa": "perfil", "encuestado_id_interno": str(uuid.uuid4()), "inicio": datetime.now().isoformat(timespec="seconds")})
            st.rerun()
    st.stop()

if etapa == "perfil":
    st.header("Parte B · Perfil")
    st.text_input("Número de Encuestado", key="p_num_encuestado")
    st.text_input("Lugar de Estudio", key="p_lugar_estudio")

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
        if not st.session_state.p_num_encuestado or not st.session_state.p_lugar_estudio:
            st.error("Por favor ingrese el Número de Encuestado y el Lugar de Estudio.")
        else:
            st.session_state["perfil"] = {
                "num_encuestado": st.session_state.p_num_encuestado,
                "lugar_estudio": st.session_state.p_lugar_estudio,
                "edad": st.session_state.p_edad,
                "sexo": st.session_state.p_sexo,
                "educacion": st.session_state.p_educacion,
                "condicion": st.session_state.p_condicion,
                "usa_barrio": st.session_state.p_usa_barrio,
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
    st.session_state.update({"firma": firma, "resp": {}, "tramo": 1, "ruta_id": datetime.now().strftime("%Y%m%d_%H%M%S")})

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
    except:
        return None

OPC_COIN = ["Coincide totalmente", "Cambios menores", "No coincide (cambió mucho)"]
nuevo["coin"] = st.radio("1. ¿La imagen coincide con el tramo actual hoy?", OPC_COIN, index=safe_index(OPC_COIN, actual.get("coin")), key=f"co_{idx}")
c1, c2 = st.columns(2)
nuevo["exp_dia"] = c1.radio("2. Frecuencia de tránsito (DÍA):", OPC_FREQ, index=safe_index(OPC_FREQ, actual.get("exp_dia")), key=f"ed_{idx}")
nuevo["exp_noc"] = c2.radio("3. Frecuencia de tránsito (NOCHE):", OPC_FREQ, index=safe_index(OPC_FREQ, actual.get("exp_noc")), key=f"en_{idx}")

tab_dia, tab_noche = st.tabs(["☀️ DÍA", "🌙 NOCHE"])
with tab_dia:
    for k, txt, esc in ITEMS_DIA:
        nuevo[k] = st.radio(txt, [1, 2, 3, 4, 5], index=actual.get(k, 3)-1, horizontal=True, key=f"{k}_{idx}")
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
        nuevo[k] = st.radio(txt, [1, 2, 3, 4, 5], index=actual.get(k, 3)-1, horizontal=True, key=f"{k}_{idx}")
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

req = ["coin", "exp_dia", "exp_noc"] + [k for k,_,_ in ITEMS_DIA] + [k for k,_,_ in ITEMS_NOCHE]
completos = sum(all(r.get(k) is not None for k in req) for r in resp.values())
st.progress(completos / n, f"Evaluado: {completos} de {n} tramos")

def get_next_counter(dir_path):
    existing_files = glob.glob(os.path.join(dir_path, "*.xlsx"))
    if not existing_files:
        return 1
    max_counter = 0
    for f in existing_files:
        basename = os.path.basename(f)
        parts = basename.split("_")
        if parts[0].isdigit():
            max_counter = max(max_counter, int(parts[0]))
    return max_counter + 1

if completos == n:
    st.header("Parte C.5 · Conductas de Desvío")
    st.radio("1. ¿Regresa a su casa por el mismo camino?", ["Siempre el mismo", "A veces cambia", "Casi siempre cambia", "No realiza viaje de regreso"], index=None, key="c_regreso")
    if st.session_state.get("c_regreso") in ["A veces cambia", "Casi siempre cambia"]:
        st.multiselect("Motivos del desvío:", ["Oscuridad", "Poca afluencia de gente", "Temor a asaltos", "Mala iluminación", "Otra actividad", "Otro"], key="c_motivos")
    st.text_area("Comentarios finales o sugerencias (opcional):", key="c_comentarios")

    # Generar formato de nombre para archivos con contador consecutivo y fecha/hora
    counter = get_next_counter(DIR_SALIDA)
    fecha_hora_str = datetime.now().strftime("%Y%m%d_%H%M%S")

    num_encuestado = st.session_state["perfil"].get("num_encuestado", "SIN_NUMERO")
    lugar_estudio = st.session_state["perfil"].get("lugar_estudio", "SIN_LUGAR")

    nombre_base_archivo = f"{counter:02d}_{fecha_hora_str}_{num_encuestado}_{lugar_estudio}"

    def construir_geojson():
        feats = []
        for k, t in enumerate(tramos):
            r = resp.get(k, {})
            props = {
                "num_encuestado": num_encuestado,
                "lugar_estudio": lugar_estudio,
                "fecha_hora": fecha_hora_str,
                "encuestado_id_interno": st.session_state["encuestado_id_interno"],
                "ruta_id": st.session_state["ruta_id"],
                "tramo": k + 1,
                "largo_m": round(t["largo"], 1),
                "coincide": r.get("coin"),
                "frec_dia": r.get("exp_dia"),
                "frec_noc": r.get("exp_noc"),
                "seg_dia": r.get("seguridad_dia"),
                "seg_noc": r.get("seguridad_noche"),
                "ilu_noc": r.get("iluminacion_noche"),
                "cats_dia": ", ".join(r.get("cats_dia", [])),
                "cats_noc": ", ".join(r.get("cats_noche", []))
            }
            # Agregar datos de perfil general al shapefile/geojson
            for pk, pv in st.session_state["perfil"].items():
                if pk not in ["num_encuestado", "lugar_estudio"]:
                    props[f"perf_{pk}"] = str(pv)

            feats.append({"type": "Feature", "geometry": {"type": "LineString", "coordinates": t["pts"]}, "properties": props})
        return {"type": "FeatureCollection", "features": feats}

    geojson_out = construir_geojson()
    geojson_str = json.dumps(geojson_out, indent=2, ensure_ascii=False)

    def construir_excel():
        filas = []
        for k, t in enumerate(tramos):
            r = resp.get(k, {})
            fila = {
                "num_encuestado": num_encuestado,
                "lugar_estudio": lugar_estudio,
                "fecha_hora": fecha_hora_str,
                "encuestado_id_interno": st.session_state["encuestado_id_interno"],
                "ruta_id": st.session_state["ruta_id"],
                "tramo": k + 1,
                "largo_m": round(t["largo"], 1),
                "coincide": r.get("coin"),
                "frec_dia": r.get("exp_dia"),
                "frec_noc": r.get("exp_noc"),
                "seg_dia": r.get("seguridad_dia"),
                "seg_noc": r.get("seguridad_noche"),
                "ilu_noc": r.get("iluminacion_noche"),
                "cats_dia": ", ".join(r.get("cats_dia", [])),
                "cats_noc": ", ".join(r.get("cats_noche", []))
            }
            # Añadir perfil a cada fila de tramo
            for pk, pv in st.session_state["perfil"].items():
                if pk not in ["num_encuestado", "lugar_estudio"]:
                    fila[f"perf_{pk}"] = str(pv)
            filas.append(fila)
        return pd.DataFrame(filas)

    df_excel = construir_excel()
    output_excel = io.BytesIO()
    df_excel.to_excel(output_excel, index=False, engine='openpyxl')
    excel_data = output_excel.getvalue()

    col_dl1, col_dl2, col_dl3 = st.columns(3)
    col_dl1.download_button("⬇ Descargar GeoJSON", geojson_str, file_name=f"{nombre_base_archivo}.geojson", mime="application/geo+json")
    col_dl2.download_button("⬇ Descargar Excel", excel_data, file_name=f"{nombre_base_archivo}.xlsx", mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    if col_dl3.button("Guardar Respuestas en Servidor/Drive"):
        # Guardar en json local/drive
        path_geo = os.path.join(DIR_SALIDA, f"{nombre_base_archivo}.geojson")
        with open(path_geo, "w", encoding="utf-8") as f: json.dump(geojson_out, f, ensure_ascii=False, indent=2)

        # Guardar en excel local/drive
        path_excel = os.path.join(DIR_SALIDA, f"{nombre_base_archivo}.xlsx")
        df_excel.to_excel(path_excel, index=False, engine='openpyxl')

        st.success(f"¡Tus respuestas han sido guardadas con éxito en {DIR_SALIDA} como {nombre_base_archivo}!")
