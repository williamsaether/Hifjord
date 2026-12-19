#include "page.h"
#include <Arduino.h>
#include <ESPmDNS.h>
#include <HTTPClient.h>
#include <Preferences.h>
#include <WebServer.h>
#include <WiFi.h>

WebServer web(80);
Preferences prefs;
String ssid, password, host, driver, key, serialLine, hostname;
bool online = false;
uint32_t deadline = 0, lastCheck = 0;
String feedback = "Ready", details = "Checking receiver…";

bool localIP(const String &s) {
  IPAddress a;
  return a.fromString(s) && a.toString() == s &&
         (a[0] == 10 || (a[0] == 192 && a[1] == 168) ||
          (a[0] == 172 && a[1] >= 16 && a[1] < 32));
}
String decodeHex(const String &s) {
  String out;
  if (s.length() % 2)
    return "";
  for (size_t i = 0; i < s.length(); i += 2) {
    if (!isxdigit(s[i]) || !isxdigit(s[i + 1]))
      return "";
    int byte = strtol(s.substring(i, i + 2).c_str(), nullptr, 16);
    if (!byte)
      return "";
    out += (char)byte;
  }
  return out;
}
bool valid() {
  if (!ssid.length() || ssid.length() > 32 || password.length() < 8 ||
      password.length() > 63 || !localIP(host) || key.length() != 48)
    return false;
  for (size_t i = 0; i < key.length(); i++)
    if (!isxdigit(key[i]))
      return false;
  return driver == "marantz" || driver == "denon" || driver == "yamaha" ||
         driver == "onkyo";
}
void readSetup(const String &line) {
  if (line == "HIFJORD?") {
    Serial.println("HIFJORD-REMOTE 1");
    if (WiFi.status() == WL_CONNECTED)
      Serial.println("IP " + WiFi.localIP().toString());
    return;
  }
  if (line == "HIFJORD-CLEAR") {
    prefs.clear();
    WiFi.disconnect(true, true);
    Serial.println("CLEARED");
    delay(250);
    ESP.restart();
    return;
  }
  if (!line.startsWith("HIFJORD-SET "))
    return;
  String fields[5];
  int start = 12; // After "HIFJORD-SET "
  for (int i = 0; i < 5; i++) {
    int end = i == 4 ? (int)line.length() : line.indexOf(' ', start);
    if (end <= start) {
      Serial.println("INVALID");
      return;
    }
    fields[i] = line.substring(start, end);
    start = end + 1;
  }
  ssid = decodeHex(fields[0]);
  password = decodeHex(fields[1]);
  host = fields[2];
  driver = fields[3];
  key = fields[4];
  if (!valid()) {
    Serial.println("INVALID");
    delay(200);
    ESP.restart();
    return;
  }
  if (!prefs.putString("network", ssid) ||
      !prefs.putString("password", password) ||
      !prefs.putString("receiver", host) ||
      !prefs.putString("driver", driver) || !prefs.putString("key", key)) {
    prefs.clear();
    Serial.println("INVALID");
    delay(300);
    ESP.restart();
    return;
  }
  Serial.println("SAVED");
  delay(300);
  ESP.restart();
}

String request(const String &path) {
  WiFiClient sock;
  HTTPClient http;
  http.setConnectTimeout(1500);
  http.setTimeout(1900);
  String result = "";
  if (http.begin(sock, "http://" + host + "/" + path)) {
    if (http.GET() == 200 && http.getSize() <= 16384) {
      result = http.getString();
      if (!result.length())
        result = "OK";
    }
    http.end();
  }
  return result;
}
String iscp(const char *code) {
  WiFiClient sock;
  if (!sock.connect(host.c_str(), 60128, 1600))
    return "";
  sock.setTimeout(2);
  String payload = String("!1") + code + "\r";
  uint8_t header[16] = {'I', 'S', 'C', 'P', 0, 0,
                        0,   16,  0,   0,   0, (uint8_t)payload.length(),
                        1,   0,   0,   0};
  sock.write(header, 16);
  sock.print(payload);
  if (sock.readBytes(header, 16) != 16 || memcmp(header, "ISCP", 4) != 0 ||
      header[7] != 16)
    return "";
  char reply[10] = {};
  if (sock.readBytes(reply, 7) != 7 || strncmp(reply, "!1", 2) != 0 ||
      strncmp(reply + 2, code, 3) != 0)
    return "";
  return String(reply + 5);
}
String statusText() {
  if (driver == "onkyo") {
    String v = iscp("PWRQSTN");
    return v == "01" ? "Power on" : v == "00" ? "Standby" : "No response";
  }
  if (driver == "yamaha") {
    String v = request("YamahaExtendedControl/v1/main/getStatus");
    v.replace(" ", "");
    if (v.indexOf("\"power\":\"standby\"") >= 0)
      return "Standby";
    if (v.indexOf("\"power\":\"on\"") >= 0)
      return v.indexOf("\"mute\":true") >= 0 ? "Muted" : "Power on";
    return "No response";
  }
  String v = request("goform/formMainZone_MainZoneXmlStatus.xml");
  if (v.indexOf("<value>STANDBY</value>") >= 0)
    return "Standby";
  if (v.indexOf("<value>ON</value>") < 0)
    return "No response";
  if (v.indexOf("<Mute><value>on</value>") >= 0)
    return "Muted";
  String tag = "<MasterVolume><value>";
  int pos = v.indexOf(tag);
  if (pos < 0)
    return "Power on";
  pos += tag.length();
  String db = v.substring(pos, v.indexOf('<', pos));
  if (db.length() > 0 && db.length() < 9 && (isDigit(db[0]) || db[0] == '-'))
    return String("Power on · ") + String(db.toFloat(), 1) + " dB";
  return "Power on";
}
struct Control {
  const char *button, *direct, *musiccast, *iscpCode;
};
const Control controls[] = {
    {"on", "PWON", "setPower?power=on", "PWR01"},
    {"off", "PWSTANDBY", "setPower?power=standby", "PWR00"},
    {"up", "MVUP", "setVolume?volume=up&step=1", "MVLUP"},
    {"down", "MVDOWN", "setVolume?volume=down&step=1", "MVLDOWN"},
    {"mute", "MUON", "setMute?enable=true", "AMT01"},
    {"unmute", "MUOFF", "setMute?enable=false", "AMT00"}};
void command(const Control &c) {
  bool ok = false;
  if (driver == "onkyo")
    ok = iscp(c.iscpCode).length() > 0;
  else if (driver == "yamaha") {
    String v = request(String("YamahaExtendedControl/v1/main/") + c.musiccast);
    v.replace(" ", "");
    ok = v.indexOf("\"response_code\":0") >= 0;
  } else
    ok =
        request(String("goform/formiPhoneAppDirect.xml?") + c.direct).length() >
        0;
  feedback = ok ? "Command sent" : "No confirmation · check receiver";
  lastCheck = millis() - 3500;
}
void api() {
  String origin = web.header("Origin");
  if (web.method() != HTTP_POST ||
      web.header("Authorization") != "Bearer " + key ||
      (origin.length() && origin != "http://" + web.hostHeader())) {
    web.send(403, "text/plain", "Forbidden");
    return;
  }
  String path = web.uri();
  if (path == "/api/status") {
    if (millis() - lastCheck >= 4000 || !lastCheck) {
      details = statusText();
      lastCheck = millis();
    }
  } else if (path == "/api/sleep") {
    deadline = millis() + 1800000UL;
    feedback = "Standby in 30 minutes";
  } else if (path == "/api/cancel") {
    deadline = 0;
    feedback = "Timer cancelled";
  } else {
    bool found = false;
    for (const auto &c : controls)
      if (path == String("/api/") + c.button) {
        if (path == "/api/off")
          deadline = 0;
        command(c);
        found = true;
        break;
      }
    if (!found) {
      web.send(404, "text/plain", "Unknown command");
      return;
    }
  }
  web.sendHeader("Cache-Control", "no-store");
  web.send(200, "application/json",
           String("{\"details\":\"") + details + "\",\"driver\":\"" + driver +
               "\",\"feedback\":\"" + feedback +
               "\",\"timer\":" + (deadline ? "true" : "false") + "}");
}
void setup() {
  Serial.begin(115200);
  prefs.begin("hifjord", false);
  ssid = prefs.getString("network", "");
  password = prefs.getString("password", "");
  host = prefs.getString("receiver", "");
  driver = prefs.getString("driver", "");
  key = prefs.getString("key", "");
  Serial.println("HIFJORD-REMOTE 1");
  if (!valid())
    return;
  hostname = String("hifjord-") +
             String((uint32_t)(ESP.getEfuseMac() >> 24) & 0xffffff, HEX);
  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  WiFi.setHostname(hostname.c_str());
  WiFi.setAutoReconnect(true);
  WiFi.begin(ssid.c_str(), password.c_str());
  const char *headers[] = {"Authorization", "Origin"};
  web.collectHeaders(headers, 2);
  web.on("/", HTTP_GET, [] {
    web.sendHeader("Referrer-Policy", "no-referrer");
    web.sendHeader("X-Frame-Options", "DENY");
    web.sendHeader("Cache-Control", "no-store");
    web.send_P(200, "text/html; charset=utf-8", PAGE);
  });
  web.onNotFound(api);
}
void loop() {
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n') {
      readSetup(serialLine);
      serialLine = "";
    } else if (c != '\r' && serialLine.length() < 400)
      serialLine += c;
  }
  bool connected = WiFi.status() == WL_CONNECTED;
  static uint32_t lastRetry = 0;
  if (!connected && key.length() == 48 && millis() - lastRetry > 30000) {
    lastRetry = millis();
    WiFi.reconnect();
  }
  if (connected && !online) {
    web.begin();
    MDNS.begin(hostname.c_str());
    MDNS.addService("http", "tcp", 80);
    Serial.println("IP " + WiFi.localIP().toString());
    online = true;
  }
  if (!connected && online) {
    web.stop();
    MDNS.end();
    online = false;
  }
  if (online)
    web.handleClient();
  if (deadline && (int32_t)(millis() - deadline) >= 0) {
    deadline = 0;
    if (online)
      command(controls[1]);
    else
      feedback = "Offline · timer skipped";
  }
  delay(3);
}
