from werkzeug.security import generate_password_hash
import psycopg2

# --- Configuración de tu Base de Datos ---
DB_HOST = "localhost"
DB_NAME = "dbIoT"
DB_USER = "postgres"
DB_PASS = "123"

# Conectarse a la base de datos
conn = psycopg2.connect(host=DB_HOST, database=DB_NAME, user=DB_USER, password=DB_PASS)
cur = conn.cursor()

# --- Crear Usuarios ---
# 1. Administrador
admin_pass_hash = generate_password_hash("admin123", method='pbkdf2:sha256')
cur.execute("INSERT INTO users (username, password_hash, role) VALUES (%s, %s, %s)",
            ('admin', admin_pass_hash, 'admin'))

# 2. Agricultor
agri_pass_hash = generate_password_hash("agricultor123", method='pbkdf2:sha256')
cur.execute("INSERT INTO users (username, password_hash, role) VALUES (%s, %s, %s)",
            ('agricultor', agri_pass_hash, 'agricultor'))

conn.commit()
cur.close()
conn.close()

print("Usuarios creados exitosamente!")
print("Admin: username='admin', password='admin123'")
print("Agricultor: username='agricultor', password='agricultor123'")