#include <WiFi.h>
#include <PubSubClient.h>
#include <DHT.h>
#include <WiFiClientSecure.h>

// -------------------- Parámetros de Configuración --------------------
const char* ssid = "Flip5";
const char* password = "teamobbb";
const char* mqtt_server = "a0db1edd1dc34a5785913d3eb71dceae.s1.eu.hivemq.cloud";
const int mqtt_port = 8883;
const char* mqtt_user = "iotproject";
const char* mqtt_pass = "RiegoIoT2024";

// -------------------- Definición de Pines --------------------
#define DHTPIN 4
#define DHTTYPE DHT11
#define RELAY_PIN 21
#define SOIL_MOISTURE_PIN 34
#define TRIG_PIN 23
#define ECHO_PIN 13
const int ldrPin = 35;

// -------------------- Constantes de Calibración y Control --------------------
const int DRY_SOIL_VALUE = 4095;
const int WET_SOIL_VALUE = 1600;
const int SOIL_MOISTURE_THRESHOLD = 50;
const int VALOR_MINIMO_LUZ = 200;
const int VALOR_MAXIMO_LUZ = 3000;

// -------------------- Inicialización de Objetos --------------------
WiFiClientSecure espClient;
PubSubClient client(espClient);
DHT dht(DHTPIN, DHTTYPE);

// -------------------- Variables Globales --------------------
long lastMsg = 0;
unsigned long manualRiegoStartTime = 0;
bool manualRiegoActive = false;
const int manualRiegoDuration = 4000; // 4 segundos

// --- Declaración de la función para publicar (ahora con pH) ---
void publicarDatosGranja(const char* granja_id, int soilMoisture, float h, float t, int distance, long luz, float ph);


// -------------------- Funciones de Conectividad --------------------
void setup_wifi() {
  delay(10);
  Serial.print("Conectando a ");
  Serial.println(ssid);
  WiFi.begin(ssid, password);
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
  }
  Serial.println("\nWiFi conectado");
  Serial.print("Dirección IP: ");
  Serial.println(WiFi.localIP());
}

void reconnect() {
  while (!client.connected()) {
    Serial.print("Intentando conexión a MQTT...");
    String clientId = "ESP32_";
    clientId += String(random(0xffff), HEX);
    if (client.connect(clientId.c_str(), mqtt_user, mqtt_pass)) {
      Serial.println("conectado a HiveMQ!");
      client.subscribe("granjas/+/comandos/riego");
    } else {
      Serial.print("falló, rc=");
      Serial.print(client.state());
      Serial.println(" Intentando de nuevo en 5 segundos");
      delay(5000);
    }
  }
}

// -------------------- Función de Callback MQTT --------------------
void callback(char* topic, byte* payload, unsigned int length) {
  Serial.print("Mensaje recibido en el tópico: ");
  Serial.println(topic);

  String message = "";
  for (int i = 0; i < length; i++) {
    message += (char)payload[i];
  }

  if (String(topic).endsWith("/comandos/riego")) {
    if (message == "ON" && !manualRiegoActive) {
      Serial.println("Riego manual de 4 segundos activado por comando remoto.");
      manualRiegoActive = true;
      manualRiegoStartTime = millis();
      digitalWrite(RELAY_PIN, LOW);
    }
  }
}

// -------------------- Configuración Inicial (SETUP) --------------------
void setup() {
  Serial.begin(115200);

  pinMode(RELAY_PIN, OUTPUT);
  pinMode(TRIG_PIN, OUTPUT);
  pinMode(ECHO_PIN, INPUT);
  digitalWrite(RELAY_PIN, HIGH);

  dht.begin();
  setup_wifi();

  espClient.setInsecure();
  client.setServer(mqtt_server, mqtt_port);
  client.setCallback(callback);
}

// -------------------- Bucle Principal (LOOP) --------------------
void loop() {
  if (!client.connected()) {
    reconnect();
  }
  client.loop();

  // ------ Lectura de sensores ------
  float h = dht.readHumidity();
  float t = dht.readTemperature();
  int rawMoisture = analogRead(SOIL_MOISTURE_PIN);
  int soilMoisture = map(rawMoisture, DRY_SOIL_VALUE, WET_SOIL_VALUE, 0, 100);
  soilMoisture = constrain(soilMoisture, 0, 100);
  
  digitalWrite(TRIG_PIN, LOW);
  delayMicroseconds(2);
  digitalWrite(TRIG_PIN, HIGH);
  delayMicroseconds(10);
  digitalWrite(TRIG_PIN, LOW);
  long duration = pulseIn(ECHO_PIN, HIGH);
  int distance = duration * 0.034 / 2;
  
  int ldrValue = analogRead(ldrPin);
  long porcentajeLuz = map(ldrValue, VALOR_MINIMO_LUZ, VALOR_MAXIMO_LUZ, 0, 100);
  porcentajeLuz = constrain(porcentajeLuz, 0, 100);


  const float ph_agua = 7.0;

  // ------ Lógica de control del relé ------
  if (manualRiegoActive && (millis() - manualRiegoStartTime >= manualRiegoDuration)) {
    Serial.println("Fin del riego manual temporizado.");
    digitalWrite(RELAY_PIN, HIGH);
    manualRiegoActive = false;
  }

  if (!manualRiegoActive) {
    if (soilMoisture < SOIL_MOISTURE_THRESHOLD) {
      digitalWrite(RELAY_PIN, LOW);
    } else {
      digitalWrite(RELAY_PIN, HIGH);
    }
  }

  // ------ Publicación de datos en MQTT (cada 10 segundos) ------
  long now = millis();
  if (now - lastMsg > 10000) {
    lastMsg = now;
    
    Serial.println("------------------------------------");
    Serial.println("Enviando datos para ambas granjas...");


    publicarDatosGranja("granja_01", soilMoisture, h, t, distance, porcentajeLuz, ph_agua);
    publicarDatosGranja("granja_02", soilMoisture, h, t, distance, porcentajeLuz, ph_agua);

    // Impresión en el monitor serial para depuración
    Serial.print("Humedad del suelo: "); Serial.print(soilMoisture); Serial.println("%");
    Serial.print("Humedad del ambiente: "); Serial.print(h); Serial.println("%");
    Serial.print("Temperatura: "); Serial.print(t); Serial.println(" °C");
    Serial.print("Distancia: "); Serial.print(distance); Serial.println(" cm");
    Serial.print("Nivel de luz: "); Serial.print(porcentajeLuz); Serial.println("%");
    Serial.print("pH del agua: "); Serial.println(ph_agua);
    String relayState = (digitalRead(RELAY_PIN) == LOW) ? "ON" : "OFF";
    Serial.print("Estado del riego: "); Serial.println(relayState);
  }
}


void publicarDatosGranja(const char* granja_id, int soilMoisture, float h, float t, int distance, long luz, float ph) {
  String topic_base = String("granjas/") + granja_id;

  client.publish((topic_base + "/sensores/humedadSuelo").c_str(), String(soilMoisture).c_str());
  if (!isnan(h)) client.publish((topic_base + "/sensores/humedadAmbiente").c_str(), String(h).c_str());
  if (!isnan(t)) client.publish((topic_base + "/sensores/temperaturaAmbiente").c_str(), String(t).c_str());
  client.publish((topic_base + "/sensores/distancia").c_str(), String(distance).c_str());
  client.publish((topic_base + "/sensores/luz").c_str(), String(luz).c_str());
  

  client.publish((topic_base + "/sensores/ph").c_str(), String(ph).c_str());
  
  String relayState = (digitalRead(RELAY_PIN) == LOW) ? "ON" : "OFF";
  client.publish((topic_base + "/estado/riego").c_str(), relayState.c_str());
}