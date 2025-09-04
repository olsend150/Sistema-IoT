# --- 1. IMPORTACIONES ---
from flask import Flask, render_template, jsonify, redirect, url_for, request, Response
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps
from datetime import datetime
import math
import io

# Librerías de terceros
import psycopg2
import psycopg2.extras
import paho.mqtt.client as mqtt
import pandas as pd
import ssl

# --- 2. CONFIGURACIÓN INICIAL ---
app = Flask(__name__)
app.config['SECRET_KEY'] = 'esta-es-una-clave-secreta-muy-importante'

# Configuración de la Base de Datos
DB_HOST = "localhost"
DB_NAME = "dbIoT"
DB_USER = "postgres"
DB_PASS = "123"

# Configuración de MQTT (para publicar comandos)
MQTT_BROKER = "a0db1edd1dc34a5785913d3eb71dceae.s1.eu.hivemq.cloud"
MQTT_PORT = 8883
MQTT_USER = "iotproject"
MQTT_PASS = "RiegoIoT2024"

# --- 3. CONFIGURACIÓN DE FLASK-LOGIN ---
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'

# --- 4. MODELO DE USUARIO Y FUNCIONES AUXILIARES ---
class User(UserMixin):
    def __init__(self, id, username, role):
        self.id = id
        self.username = username
        self.role = role

    @staticmethod
    def get(user_id):
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cur.execute("SELECT id, username, role FROM users WHERE id = %s", (user_id,))
        user_data = cur.fetchone()
        cur.close()
        conn.close()
        if user_data:
            return User(id=user_data['id'], username=user_data['username'], role=user_data['role'])
        return None

@login_manager.user_loader
def load_user(user_id):
    return User.get(user_id)

def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated or current_user.role != 'admin':
            return "<h1>Acceso Prohibido (403)</h1><p>No tienes permiso para ver esta página.</p>", 403
        return f(*args, **kwargs)
    return decorated_function

def get_db_connection():
    return psycopg2.connect(host=DB_HOST, database=DB_NAME, user=DB_USER, password=DB_PASS)

# --- 5. RUTAS DE AUTENTICACIÓN ---
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cur.execute("SELECT * FROM users WHERE username = %s", (username,))
        user_data = cur.fetchone()
        cur.close()
        conn.close()
        if user_data and check_password_hash(user_data['password_hash'], password):
            user = User(id=user_data['id'], username=user_data['username'], role=user_data['role'])
            login_user(user)
            return redirect(url_for('dashboard'))
        return "<h1>Login Fallido</h1><p>Usuario o contraseña incorrectos.</p>", 401
    return render_template('login.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('login'))

# --- 6. RUTAS PRINCIPALES 
@app.route('/')
@login_required
def dashboard():
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT granja_id FROM lecturas_sensores WHERE granja_id IS NOT NULL ORDER BY granja_id LIMIT 1")
    first_farm = cur.fetchone()
    cur.close()
    conn.close()
    
    if first_farm:
        return redirect(url_for('dashboard_farm', granja_id=first_farm[0]))
    else:
        return render_template('index.html', granjas=[], granja_seleccionada=None)

@app.route('/dashboard/<string:granja_id>')
@login_required
def dashboard_farm(granja_id):
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT DISTINCT granja_id FROM lecturas_sensores WHERE granja_id IS NOT NULL ORDER BY granja_id")
    granjas_raw = cur.fetchall()
    cur.close()
    conn.close()
    
    granjas = [row[0] for row in granjas_raw]
    
    if granja_id not in granjas and len(granjas) > 0:
        return "<h1>Error 404</h1><p>La granja solicitada no existe.</p>", 404
    
    return render_template('index.html', granjas=granjas, granja_seleccionada=granja_id)

# --- 7. RUTAS DE API ---
@app.route('/api/datos_actuales/<string:granja_id>')
@login_required
def get_datos_actuales(granja_id):
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) 
    cur.execute('SELECT * FROM lecturas_sensores WHERE granja_id = %s ORDER BY timestamp DESC LIMIT 1', (granja_id,))
    latest_data = cur.fetchone()
    cur.close()
    conn.close()
    if latest_data:
        latest_data['timestamp'] = latest_data['timestamp'].strftime('%Y-%m-%d %H:%M:%S')
    return jsonify(latest_data)

@app.route('/api/historico/<string:granja_id>')
@login_required
def get_historico(granja_id):
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute('SELECT * FROM lecturas_sensores WHERE granja_id = %s ORDER BY timestamp DESC LIMIT 50', (granja_id,))
    historico_data = cur.fetchall()
    cur.close()
    conn.close()
    
    labels = [row['timestamp'].strftime('%H:%M:%S') for row in reversed(historico_data)]
    temperaturas = [row.get('temperatura_ambiente') for row in reversed(historico_data)]
    humedad_suelo = [row.get('humedad_suelo') for row in reversed(historico_data)]
    humedad_ambiente = [row.get('humedad_ambiente') for row in reversed(historico_data)]
    luz = [row.get('luz') for row in reversed(historico_data)]
    ph_agua = [row.get('ph_agua') for row in reversed(historico_data)]
    
    chart_data = {
        'labels': labels, 'temperaturas': temperaturas,
        'humedadSuelo': humedad_suelo, 'humedadAmbiente': humedad_ambiente, 
        'luz': luz, 'ph_agua': ph_agua
    }
    return jsonify(chart_data)

@app.route('/api/alertas/<string:granja_id>')
@login_required
def get_alertas(granja_id):
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute('SELECT * FROM historial_alertas WHERE granja_id = %s ORDER BY timestamp DESC LIMIT 10', (granja_id,))
    alertas = cur.fetchall()
    cur.close()
    conn.close()
    for alerta in alertas:
        alerta['timestamp'] = alerta['timestamp'].strftime('%Y-%m-%d %H:%M')
    return jsonify(alertas)

import time # <-- Asegúrate de tener esta importación al principio de tu app.py

@app.route('/api/riego_manual/<string:granja_id>', methods=['POST'])
@login_required
def riego_manual(granja_id):
    topic = f"granjas/{granja_id}/comandos/riego"
    print("\n--- INTENTANDO RIEGO MANUAL ---")
    print(f"1. Tópico de destino: {topic}")

    try:
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        client.username_pw_set(MQTT_USER, MQTT_PASS)
        client.tls_set(tls_version=ssl.PROTOCOL_TLS)

        print("2. Estableciendo conexión...")
        client.connect(MQTT_BROKER, MQTT_PORT, 60)
        client.loop_start() # Inicia el bucle en segundo plano

        print("3. Publicando mensaje 'ON'...")
        client.publish(topic, "ON")

        time.sleep(1)
        # ---------------------------

        print("4. Mensaje enviado. Desconectando.")
        client.loop_stop() 
        client.disconnect()

        print("✅ --- PROCESO COMPLETADO EXITOSAMENTE ---")
        return jsonify({"status": "success", "message": f"Comando enviado a {granja_id}."})

    except Exception as e:
        print(f"❌ --- ERROR DURANTE EL PROCESO: {e} --- ❌")
        return jsonify({"status": "error", "message": str(e)}), 500

# --- 8. RUTAS DE GESTIÓN ---
@app.route('/gestion_sensores')
@login_required
@admin_required
def gestion_sensores():
    page = request.args.get('page', 1, type=int)
    per_page = 20
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute('SELECT COUNT(*) FROM lecturas_sensores')
    total_records = cur.fetchone()['count']
    total_pages = math.ceil(total_records / per_page)
    offset = (page - 1) * per_page
    cur.execute('SELECT * FROM lecturas_sensores ORDER BY timestamp DESC LIMIT %s OFFSET %s', (per_page, offset))
    lecturas = cur.fetchall()
    cur.close()
    conn.close()
    return render_template('gestion_sensores.html', lecturas=lecturas, total_pages=total_pages, current_page=page)

@app.route('/sensor/update/<int:id>', methods=['GET', 'POST'])
@login_required
@admin_required
def update_sensor(id):
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    if request.method == 'POST':
        humedad_suelo = request.form['humedad_suelo']
        humedad_ambiente = request.form['humedad_ambiente']
        temperatura_ambiente = request.form['temperatura_ambiente']
        distancia_cm = request.form['distancia_cm']
        luz = request.form['luz']
        ph_agua = request.form['ph_agua']
        cur.execute("""
            UPDATE lecturas_sensores
            SET humedad_suelo = %s, humedad_ambiente = %s, temperatura_ambiente = %s, distancia_cm = %s, luz = %s, ph_agua = %s
            WHERE id = %s
        """, (humedad_suelo, humedad_ambiente, temperatura_ambiente, distancia_cm, luz, ph_agua, id))
        conn.commit()
        cur.close()
        conn.close()
        return redirect(url_for('gestion_sensores'))
    cur.execute('SELECT * FROM lecturas_sensores WHERE id = %s', (id,))
    lectura = cur.fetchone()
    cur.close()
    conn.close()
    return render_template('update_sensor.html', lectura=lectura)

@app.route('/sensor/delete/<int:id>', methods=['POST'])
@login_required
@admin_required
def delete_sensor(id):
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute('DELETE FROM lecturas_sensores WHERE id = %s', (id,))
    conn.commit()
    cur.close()
    conn.close()
    return redirect(url_for('gestion_sensores'))

@app.route('/gestion')
@login_required
@admin_required
def gestion_alertas():
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute('SELECT * FROM historial_alertas ORDER BY timestamp DESC')
    alertas = cur.fetchall()
    cur.close()
    conn.close()
    return render_template('gestion.html', alertas=alertas)

@app.route('/alerta/delete/<int:id>', methods=['POST'])
@login_required
@admin_required
def delete_alerta(id):
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute('DELETE FROM historial_alertas WHERE id = %s', (id,))
    conn.commit()
    cur.close()
    conn.close()
    return redirect(url_for('gestion_alertas'))

@app.route('/gestion_usuarios')
@login_required
@admin_required
def gestion_usuarios():
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    cur.execute('SELECT id, username, role FROM users ORDER BY id ASC')
    users = cur.fetchall()
    cur.close()
    conn.close()
    return render_template('gestion_usuarios.html', users=users)

@app.route('/usuario/add', methods=['GET', 'POST'])
@login_required
@admin_required
def add_user():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        role = request.form['role']
        password_hash = generate_password_hash(password, method='pbkdf2:sha256')
        conn = get_db_connection()
        cur = conn.cursor()
        try:
            cur.execute("INSERT INTO users (username, password_hash, role) VALUES (%s, %s, %s)",
                        (username, password_hash, role))
            conn.commit()
        except psycopg2.IntegrityError:
            return "<h1>Error</h1><p>El nombre de usuario ya existe.</p>"
        finally:
            cur.close()
            conn.close()
        return redirect(url_for('gestion_usuarios'))
    return render_template('add_user.html')

@app.route('/usuario/update/<int:id>', methods=['GET', 'POST'])
@login_required
@admin_required
def update_user(id):
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    if request.method == 'POST':
        username = request.form['username']
        role = request.form['role']
        password = request.form['password']
        cur.execute("UPDATE users SET username = %s, role = %s WHERE id = %s", (username, role, id))
        if password:
            password_hash = generate_password_hash(password, method='pbkdf2:sha256')
            cur.execute("UPDATE users SET password_hash = %s WHERE id = %s", (password_hash, id))
        conn.commit()
        cur.close()
        conn.close()
        return redirect(url_for('gestion_usuarios'))
    cur.execute('SELECT id, username, role FROM users WHERE id = %s', (id,))
    user = cur.fetchone()
    cur.close()
    conn.close()
    return render_template('update_user.html', user=user)

@app.route('/usuario/delete/<int:id>', methods=['POST'])
@login_required
@admin_required
def delete_user(id):
    if id == current_user.id:
        return "<h1>Error</h1><p>No puedes eliminar tu propia cuenta de administrador.</p>", 400
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute('DELETE FROM users WHERE id = %s', (id,))
    conn.commit()
    cur.close()
    conn.close()
    return redirect(url_for('gestion_usuarios'))

@app.route('/gestion_umbrales', methods=['GET', 'POST'])
@login_required
@admin_required
def gestion_umbrales():
    conn = get_db_connection()
    cur = conn.cursor(cursor_factory=psycopg2.extras.DictCursor)
    if request.method == 'POST':
        umbrales_nuevos = {
            'UMBRAL_HUMEDAD_BAJA': request.form['UMBRAL_HUMEDAD_BAJA'],
            'UMBRAL_DISTANCIA_MAX': request.form['UMBRAL_DISTANCIA_MAX'],
            'MAX_DURACION_RIEGO_SEGUNDOS': request.form['MAX_DURACION_RIEGO_SEGUNDOS']
        }
        for key, value in umbrales_nuevos.items():
            cur.execute("UPDATE settings SET value = %s WHERE key = %s", (value, key))
        conn.commit()
        cur.close()
        conn.close()
        return redirect(url_for('gestion_umbrales'))
    cur.execute("SELECT key, value FROM settings")
    settings_db = cur.fetchall()
    cur.close()
    conn.close()
    umbrales = {row['key']: row['value'] for row in settings_db}
    return render_template('gestion_umbrales.html', umbrales=umbrales)

@app.route('/reportes', methods=['GET', 'POST'])
@login_required
@admin_required
def reportes():
    if request.method == 'POST':
        fecha_inicio = request.form['fecha_inicio']
        fecha_fin = request.form['fecha_fin']
        variables_seleccionadas = request.form.getlist('variables')
        if not variables_seleccionadas:
            return "<h1>Error</h1><p>Debes seleccionar al menos una variable para el reporte.</p>", 400
        columnas_sql = "timestamp, granja_id, " + ", ".join(variables_seleccionadas)
        sql_query = f"SELECT {columnas_sql} FROM lecturas_sensores WHERE timestamp BETWEEN %s AND (%s::date + '1 day'::interval) ORDER BY timestamp ASC"
        conn = get_db_connection()
        df = pd.read_sql_query(sql_query, conn, params=(fecha_inicio, fecha_fin))
        conn.close()
        if not df.empty:
            df['timestamp'] = pd.to_datetime(df['timestamp']).dt.tz_localize(None)
        output = io.BytesIO()
        with pd.ExcelWriter(output, engine='openpyxl') as writer:
            df.to_excel(writer, index=False, sheet_name='Reporte de Sensores')
        output.seek(0)
        timestamp_reporte = datetime.now().strftime("%Y-%m-%d")
        return Response(
            output,
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f"attachment;filename=reporte_sensores_{timestamp_reporte}.xlsx"}
        )
    return render_template('reportes.html')

# --- 9. INICIAR LA APLICACIÓN ---
if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)