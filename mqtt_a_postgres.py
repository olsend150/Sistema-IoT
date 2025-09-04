import paho.mqtt.client as mqtt
import psycopg2
import psycopg2.extras
from datetime import datetime
import time
import smtplib
import ssl
from email.message import EmailMessage

# --- 1. CONFIGURACIÓN GENERAL ---
MQTT_BROKER = "a0db1edd1dc34a5785913d3eb71dceae.s1.eu.hivemq.cloud"
MQTT_PORT = 8883
MQTT_USER = "iotproject"
MQTT_PASS = "RiegoIoT2024"
TOPICOS = [("granjas/#", 0)]

# PostgreSQL
DB_HOST = "localhost"
DB_NAME = "dbIoT"
DB_USER = "postgres"
DB_PASS = "123"

# Correo para enviar notificaciones
EMAIL_SENDER = "iotproyecto111@gmail.com"
EMAIL_PASSWORD = "vfxq wpbp tson eear"
EMAIL_RECEIVER = "olsendluna@gmail.com"

# --- 2. VARIABLES GLOBALES ---
latest_data_per_farm = {}
estado_alertas_per_farm = {}
REQUIRED_KEYS = {"humedadSuelo", "humedadAmbiente", "temperaturaAmbiente", "distancia", "luz", "riego", "ph"}

# --- 3. FUNCIONES DE BASE DE DATOS Y CONFIGURACIÓN ---
def get_db_connection():
    try:
        conn = psycopg2.connect(host=DB_HOST, database=DB_NAME, user=DB_USER, password=DB_PASS)
        return conn
    except psycopg2.OperationalError as e:
        print(f"Error al conectar a la base de datos: {e}")
        return None

def cargar_umbrales():
    print("Cargando umbrales desde la base de datos...")
    conn = get_db_connection()
    if not conn:
        print("❌ No se pudo conectar a la BD para cargar umbrales. Usando valores por defecto.")
        return {'UMBRAL_HUMEDAD_BAJA': 30, 'UMBRAL_DISTANCIA_MAX': 20, 'MAX_DURACION_RIEGO_SEGUNDOS': 180}
    
    try:
        cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
        cur.execute("SELECT key, value FROM settings")
        settings_db = cur.fetchall()
        settings = {row['key']: int(row['value']) for row in settings_db}
        print(f"✅ Umbrales cargados: {settings}")
        return settings
    except (Exception, psycopg2.DatabaseError) as error:
        print(f"❌ Error al cargar umbrales: {error}. Usando valores por defecto.")
        return {'UMBRAL_HUMEDAD_BAJA': 30, 'UMBRAL_DISTANCIA_MAX': 20, 'MAX_DURACION_RIEGO_SEGUNDOS': 180}
    finally:
        if conn:
            cur.close()
            conn.close()

umbrales = cargar_umbrales()
COOLDOWN_NOTIFICACION = 60 * 10

# --- 4. FUNCIONES DE LÓGICA PRINCIPAL ---
def insertar_datos_db(granja_id, data_to_insert):
    conn = get_db_connection()
    if conn is None: return

    try:
        cur = conn.cursor()
        cur.execute(
            """INSERT INTO lecturas_sensores 
               (granja_id, humedad_suelo, humedad_ambiente, temperatura_ambiente, distancia_cm, estado_riego, luz, ph_agua)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)""",
            (granja_id, data_to_insert.get("humedadSuelo"), data_to_insert.get("humedadAmbiente"),
             data_to_insert.get("temperaturaAmbiente"), data_to_insert.get("distancia"),
             data_to_insert.get("riego"), data_to_insert.get("luz"), data_to_insert.get("ph"))
        )
        conn.commit()
        print(f"✅ Datos de [{granja_id}] insertados en PostgreSQL.")
    except (Exception, psycopg2.DatabaseError) as error:
        print(f"❌ Error al insertar datos de [{granja_id}]: {error}")
        conn.rollback()
    finally:
        if conn:
            cur.close()
            conn.close()

def enviar_notificacion(asunto, cuerpo, granja_id):
    em = EmailMessage()
    em['From'] = EMAIL_SENDER
    em['To'] = EMAIL_RECEIVER
    em['Subject'] = f"[{granja_id.upper()}] {asunto}"
    em.set_content(cuerpo)
    
    try:
        context = ssl.create_default_context()
        with smtplib.SMTP_SSL('smtp.gmail.com', 465, context=context) as smtp:
            smtp.login(EMAIL_SENDER, EMAIL_PASSWORD)
            smtp.sendmail(EMAIL_SENDER, EMAIL_RECEIVER, em.as_string())
        print(f"✅ Notificación enviada para [{granja_id}]: '{asunto}'")

        conn = get_db_connection()
        if conn:
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO historial_alertas (granja_id, tipo_alerta, mensaje) VALUES (%s, %s, %s)",
                (granja_id, asunto, cuerpo)
            )
            conn.commit()
            cur.close()
            conn.close()
            print(f"💾 Alerta de [{granja_id}] guardada en la base de datos.")
    except Exception as e:
        print(f"❌ Error al enviar/guardar alerta de [{granja_id}]: {e}")

def revisar_alertas(granja_id, latest_data):
    ahora = time.time()
    
    if granja_id not in estado_alertas_per_farm:
        estado_alertas_per_farm[granja_id] = {
            "riego_largo": {"inicio_riego": None, "notificado": False, "ultimo_aviso": 0},
            "humedad_baja": {"notificado": False, "ultimo_aviso": 0},
            "distancia_alta": {"notificado": False, "ultimo_aviso": 0}
        }
    estado_alertas = estado_alertas_per_farm[granja_id]
    
    humedad = latest_data.get("humedadSuelo")
    if humedad is not None and humedad < umbrales['UMBRAL_HUMEDAD_BAJA']:
        if not estado_alertas["humedad_baja"]["notificado"] and (ahora - estado_alertas["humedad_baja"]["ultimo_aviso"] > COOLDOWN_NOTIFICACION):
            asunto = "⚠️ Alerta: Humedad del Suelo Baja"
            cuerpo = f"La humedad del suelo ha caído a {humedad}%, por debajo del umbral de {umbrales['UMBRAL_HUMEDAD_BAJA']}%."
            enviar_notificacion(asunto, cuerpo, granja_id)
            estado_alertas["humedad_baja"]["notificado"] = True
            estado_alertas["humedad_baja"]["ultimo_aviso"] = ahora
    elif humedad is not None and humedad >= umbrales['UMBRAL_HUMEDAD_BAJA']:
        estado_alertas["humedad_baja"]["notificado"] = False

    distancia = latest_data.get("distancia")
    if distancia is not None and distancia > umbrales['UMBRAL_DISTANCIA_MAX']:
        if not estado_alertas["distancia_alta"]["notificado"] and (ahora - estado_alertas["distancia_alta"]["ultimo_aviso"] > COOLDOWN_NOTIFICACION):
            asunto = "⚠️ Alerta: Nivel de Agua Bajo"
            cuerpo = f"La distancia al agua es de {distancia} cm, superando el umbral de {umbrales['UMBRAL_DISTANCIA_MAX']} cm."
            enviar_notificacion(asunto, cuerpo, granja_id)
            estado_alertas["distancia_alta"]["notificado"] = True
            estado_alertas["distancia_alta"]["ultimo_aviso"] = ahora
    elif distancia is not None and distancia <= umbrales['UMBRAL_DISTANCIA_MAX']:
        estado_alertas["distancia_alta"]["notificado"] = False

    estado_riego = latest_data.get("riego")
    if estado_riego == "ON":
        if estado_alertas["riego_largo"]["inicio_riego"] is None:
            estado_alertas["riego_largo"]["inicio_riego"] = ahora
        
        duracion = ahora - estado_alertas["riego_largo"]["inicio_riego"]
        if duracion > umbrales['MAX_DURACION_RIEGO_SEGUNDOS']:
            if not estado_alertas["riego_largo"]["notificado"] and (ahora - estado_alertas["riego_largo"]["ultimo_aviso"] > COOLDOWN_NOTIFICACION):
                minutos = int(duracion / 60)
                asunto = "⚠️ Alerta: Riego Prolongado"
                cuerpo = f"El sistema de riego ha estado encendido por más de {minutos} minutos."
                enviar_notificacion(asunto, cuerpo, granja_id)
                estado_alertas["riego_largo"]["notificado"] = True
                estado_alertas["riego_largo"]["ultimo_aviso"] = ahora
    elif estado_riego == "OFF":
        estado_alertas["riego_largo"]["inicio_riego"] = None
        estado_alertas["riego_largo"]["notificado"] = False

# --- 5. FUNCIONES DE CALLBACK DE MQTT ---
def on_connect(client, userdata, flags, rc, props=None):
    if rc == 0:
        print("✅ Conectado exitosamente al Broker MQTT!")
        client.subscribe(TOPICOS)
    else:
        print(f"❌ Fallo al conectar, código de error: {rc}")
    
def on_message(client, userdata, msg):
    topic = msg.topic
    payload = msg.payload.decode('utf-8')
    
    try:
        partes_topic = topic.split('/')
        if len(partes_topic) < 4 or partes_topic[0] != 'granjas':
            return

        granja_id = partes_topic[1]
        tipo_dato = partes_topic[2]
        sub_tipo = partes_topic[3]

        if granja_id not in latest_data_per_farm:
            latest_data_per_farm[granja_id] = {}
        
        if tipo_dato == 'sensores':
            valor = float(payload) if '.' in payload else int(payload)
            latest_data_per_farm[granja_id][sub_tipo] = valor
        elif tipo_dato == 'estado' and sub_tipo == 'riego':
            latest_data_per_farm[granja_id]['riego'] = payload

        current_keys = set(latest_data_per_farm[granja_id].keys())
        if REQUIRED_KEYS.issubset(current_keys):
            print(f"📦 Paquete de datos completo para [{granja_id}]. Procesando...")
            data_packet = latest_data_per_farm.pop(granja_id)
            
            insertar_datos_db(granja_id, data_packet)
            revisar_alertas(granja_id, data_packet)
            
    except Exception as e:
        print(f"🚨 Error procesando mensaje: {e} | Tópico: {topic} | Payload: {payload}")

# --- 6. PROGRAMA PRINCIPAL ---
if __name__ == "__main__":
    try:
        conn = get_db_connection()
        cur = conn.cursor()
        cur.execute("ALTER TABLE lecturas_sensores ADD COLUMN IF NOT EXISTS granja_id VARCHAR(50);")
        cur.execute("ALTER TABLE historial_alertas ADD COLUMN IF NOT EXISTS granja_id VARCHAR(50);")
        cur.execute("ALTER TABLE lecturas_sensores ADD COLUMN IF NOT EXISTS luz INTEGER;")
        cur.execute("ALTER TABLE lecturas_sensores ADD COLUMN IF NOT EXISTS ph_agua REAL;")
        conn.commit()
        cur.close()
        conn.close()
        print("Columnas de la base de datos verificadas/creadas.")
    except Exception as e:
        print(f"No se pudo verificar/crear columnas: {e}")

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.username_pw_set(MQTT_USER, MQTT_PASS)
    client.tls_set(tls_version=ssl.PROTOCOL_TLS)
    client.on_connect = on_connect
    client.on_message = on_message

    try:
        client.connect(MQTT_BROKER, MQTT_PORT, 60)
        print("Iniciando script de alertas y registro. Esperando mensajes MQTT...")
        client.loop_forever()
    except KeyboardInterrupt:
        print("Script detenido.")
        client.disconnect()
    except Exception as e:
        print(f"Ocurrió un error: {e}")