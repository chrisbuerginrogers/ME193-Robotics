// Robot Dog: microcontroller side (the "spinal cord").
//
// Python on the Linux side (python/main.py) does MQTT, planning and the dog's
// personality. This sketch handles everything that has to be fast or safe:
//   - the two TT drive motors through the Cytron Maker Drive (soft start,
//     PWM floor/ceiling, per-side direction flips and trim)
//   - the MPU6050 at 100 Hz: gyro bias calibration, yaw / pitch / roll
//   - closed-loop moves: drive straight (heading hold on yaw), turn by an
//     angle (PD on yaw), raw wheel speeds for wiggles and arcs
//   - reflexes that stop the motors WITHOUT asking Linux: lifted / tipped,
//     free-fall, bump, stuck turn, and a watchdog if Linux goes quiet
//   - the tail servo (MG995 on D3, pulses generated here, no Servo library)
//   - the 8x13 LED matrix (Python sends finished frames)
//
// Wiring (see README.md):
//   Maker Drive M1A -> D5, M1B -> D6   (left motor)
//   Maker Drive M2A -> D9, M2B -> D10  (right motor)
//   Maker Drive GND -> UNO Q GND
//   MPU6050 VCC -> 3.3V, GND -> GND, SDA -> SDA, SCL -> SCL (by AREF)
//   Tail servo: yellow -> D3, red -> Maker Drive 5VO, brown -> Maker Drive GND
//
// Conventions: speeds are percent (-100..100, + = forward). Yaw is in
// degrees, + = counter-clockwise (turning left) seen from above, and is NOT
// wrapped (it keeps counting past 360) so turns are easy to close.

#include <Arduino_RouterBridge.h>
#include <Arduino_LED_Matrix.h>
#include <Wire.h>
#include <Adafruit_MPU6050.h>
#include <Adafruit_Sensor.h>
#include <vector>
#include <math.h>

// ------------------------------------------------------------------ pins ---
const int L_A = 5, L_B = 6;     // left motor  (Maker Drive M1A / M1B)
const int R_A = 9, R_B = 10;    // right motor (Maker Drive M2A / M2B)
const int TAIL_PIN = 3;

// ---------------------------------------------------------------- params ---
// Tunable at run time from Python (Bridge "set_param"), so calibration on
// the floor doesn't need a re-flash. Keep this order in sync with
// python/robot.py PARAMS.
enum Param {
  P_MAX_PWM,      // PWM at 100% speed (0-255)
  P_MIN_PWM,      // PWM at the smallest non-zero speed (TT motors stall below ~80-100)
  P_TURN_KP,      // x100: % motor per degree of turn error
  P_TURN_KD,      // x100: % motor per deg/s of yaw rate (damping)
  P_HEAD_KP,      // x100: heading hold while driving, % per degree
  P_HEAD_KD,      // x100: heading hold damping, % per deg/s
  P_BUMP,         // x10 m/s^2: horizontal jolt that counts as a bump
  P_REFLEX,       // bits: 1 lift/tip, 2 bump, 4 stuck, 8 watchdog
  P_WATCHDOG,     // ms without hearing from Linux before motors stop
  P_RAMP,         // ms to ramp 0 -> 100% (soft start)
  P_TURN_TOL,     // x10 degrees: close enough to finish a turn
  P_TAIL_CENTER,  // us: servo pulse for a straight tail
  P_RIGHT_TRIM,   // %: right motor scale, to match a stronger/weaker left
  P_DIR,          // bits: 1 flip left, 2 flip right, 4 swap left/right outputs
  P_LIFT_TILT,    // degrees of tilt that count as picked up / tipped over
  P_COUNT
};
int param[P_COUNT] = {
  220,   // MAX_PWM
  60,    // MIN_PWM: both wheels move the robot on the floor at 50 (bring-up 2026-12-07)
  200,   // TURN_KP  = 2.00 %/deg
  15,    // TURN_KD  = 0.15 %/(deg/s)
  150,   // HEAD_KP  = 1.50 %/deg
  8,     // HEAD_KD  = 0.08 %/(deg/s)
  80,    // BUMP     = 8.0 m/s^2
  15,    // REFLEX   = all on
  800,   // WATCHDOG ms
  150,   // RAMP ms
  15,    // TURN_TOL = 1.5 deg (3.0 stopped ~1.75 deg short every time)
  1500,  // TAIL_CENTER us
  100,   // RIGHT_TRIM %
  4,     // DIR: 4 = left/right outputs swapped (found in bring-up 2026-12-07)
  70,    // LIFT_TILT deg: tilt it ~90 deg (like flipping a drone) to cut the motors
};

// --------------------------------------------------------------- events ----
// Sent to Python as Bridge.notify("event", code, value)
enum Event {
  EV_TIPPED = 1,    // tilted past LIFT_TILT (picked up, or fell over)
  EV_FREEFALL = 2,  // |a| near zero (dropped / tossed)
  EV_JOLT = 3,      // sharp upward jolt while idle (being picked up)
  EV_BUMP = 4,      // hit something while driving
  EV_STUCK = 5,     // told to turn but not rotating
  EV_WATCHDOG = 6,  // Linux went quiet while the motors were on
  EV_TAP = 7,       // small tap while idle (a pat on the head)
  EV_TWISTED = 8,   // heading forced >75 deg off while driving straight (turned by hand)
};
// Result codes for Bridge.notify("done", id, code, yaw)
enum Result { R_OK = 0, R_TIMEOUT = 1, R_STUCK = 2, R_REFLEX = 3, R_CANCELLED = 4 };

// ------------------------------------------------------------- hardware ----
Adafruit_MPU6050 mpu;
bool imuOk = false;
Arduino_LED_Matrix matrix;
const uint8_t FRAME_SIZE = 8 * 13;
uint8_t frame[FRAME_SIZE] = {0};
volatile bool frameDirty = true;

const float RAD2DEG = 57.29578f;
const float G = 9.80665f;

// ----------------------------------------------------------- IMU state -----
float ax, ay, az;           // m/s^2, robot frame (z up)
float gxd, gyd, gzd;        // deg/s, bias removed, robot frame
float bx = 0, by = 0, bz = 0;   // gyro bias, rad/s, raw sensor frame
float zsign = 1;            // -1 if the chip is mounted upside down (auto-detected)
// "Level" as measured at calibration: the chip (or its mount) is a few
// degrees off and cheap MPU6050s have accel offsets, so pitch/roll and the
// tip reflex are measured relative to how the robot sat when calibrated.
float pitch0 = 0, roll0 = 0;
float g0x = 0, g0y = 0, g0z = 1;   // unit gravity direction at calibration
float yaw = 0, pitch = 0, roll = 0;   // degrees
float lpx = 0, lpy = 0, lpz = G;      // low-passed accel, for bump / tap detection
unsigned long tiltSinceMs = 0, fallSinceMs = 0;
int joltCount = 0;

// --------------------------------------------------------- motor state -----
float tgtL = 0, tgtR = 0;   // requested %, after control
float curL = 0, curR = 0;   // actually applied % (after soft-start slew)
unsigned long lastTargetChangeMs = 0;
unsigned long idleSinceMs = 0;   // when the motors last went to zero

// ------------------------------------------------------------ actions ------
enum Kind { K_NONE = 0, K_DRIVE = 1, K_TURN = 2, K_RAW = 3 };
int actKind = K_NONE, actId = 0;
int actSpeed = 0, actMs = 0, actL = 0, actR = 0;
float actTarget = 0;        // turn: target yaw; drive: heading to hold
unsigned long actStartMs = 0, settleSinceMs = 0, stuckSinceMs = 0;

// A request from Python, handed from the Bridge callback to loop().
struct Request { int kind, id, a, b, c; };
volatile bool reqPending = false;
Request req;
volatile bool stopRequested = false;
volatile bool calibrateRequested = false;
volatile bool zeroYawRequested = false;
volatile unsigned long lastHeardMs = 0;

// -------------------------------------------------------------- tail -------
int tailMode = 0;           // 0 off, 1 hold an angle, 2 wag
float tailAngle = 90;       // degrees, 90 = straight back
int tailCount = 0, tailAmp = 0, tailPeriod = 400;
unsigned long tailStartMs = 0, lastPulseUs = 0;
volatile bool tailReqPending = false;
int tailReq[4];

// ============================================================ motors =======
int pctToPwm(float p) {
  if (fabsf(p) < 0.5f) return 0;
  float a = fminf(fabsf(p), 100.0f);
  int mn = param[P_MIN_PWM], mx = param[P_MAX_PWM];
  int pwm = mn + (int)((mx - mn) * a / 100.0f);
  return p > 0 ? pwm : -pwm;
}

void writeMotor(int pinA, int pinB, int pwm) {
  pwm = constrain(pwm, -255, 255);
  analogWrite(pinA, pwm > 0 ? pwm : 0);
  analogWrite(pinB, pwm < 0 ? -pwm : 0);
}

void outputMotors() {
  int l = pctToPwm(curL);
  int r = pctToPwm(curR * param[P_RIGHT_TRIM] / 100.0f);
  if (param[P_DIR] & 1) l = -l;
  if (param[P_DIR] & 2) r = -r;
  if (param[P_DIR] & 4) { int t = l; l = r; r = t; }
  writeMotor(L_A, L_B, l);
  writeMotor(R_A, R_B, r);
}

void setTargets(float l, float r) {
  l = constrain(l, -100.0f, 100.0f);
  r = constrain(r, -100.0f, 100.0f);
  if ((l == 0) != (tgtL == 0) || (r == 0) != (tgtR == 0)) lastTargetChangeMs = millis();
  tgtL = l;
  tgtR = r;
}

float slew(float cur, float tgt, float step) {
  if (tgt > cur) return fminf(tgt, cur + step);
  return fmaxf(tgt, cur - step);
}

// Soft start: never jump the PWM, it browns out the board / webcam.
void updateMotors(float dtMs) {
  float step = 100.0f * dtMs / max(1, param[P_RAMP]);
  curL = slew(curL, tgtL, step);
  curR = slew(curR, tgtR, step);
  bool idle = (curL == 0 && curR == 0);
  if (!idle) idleSinceMs = 0;
  else if (idleSinceMs == 0) idleSinceMs = millis();
  outputMotors();
}

void hardStop() {
  tgtL = tgtR = curL = curR = 0;
  outputMotors();
  if (idleSinceMs == 0) idleSinceMs = millis();
}

bool motorsOn() { return tgtL != 0 || tgtR != 0 || curL != 0 || curR != 0; }

void finishAction(int code) {
  if (actKind != K_NONE) Bridge.notify("done", actId, code, yaw);
  actKind = K_NONE;
  setTargets(0, 0);
}

// ============================================================== IMU ========
void calibrate() {
  // Robot must sit still: averages 1.5 s of gyro to find its zero offset.
  hardStop();
  const int N = 150;
  double sx = 0, sy = 0, sz = 0, sax = 0, say = 0, saz = 0, sq = 0;
  for (int i = 0; i < N; i++) {
    sensors_event_t a, g, t;
    mpu.getEvent(&a, &g, &t);
    sx += g.gyro.x; sy += g.gyro.y; sz += g.gyro.z;
    sq += g.gyro.z * g.gyro.z;
    sax += a.acceleration.x; say += a.acceleration.y; saz += a.acceleration.z;
    lastHeardMs = millis();   // calibration isn't Linux going quiet
    delay(10);
  }
  bx = sx / N; by = sy / N; bz = sz / N;
  zsign = (saz / N) < 0 ? -1 : 1;   // chip upside down -> flip z (and y)
  float stdz = sqrtf(fmaxf(0, sq / N - bz * bz));
  float mx = sax / N, my = say / N * zsign, mz = saz / N * zsign;
  float mag = sqrtf(mx * mx + my * my + mz * mz);
  if (mag > 1) { g0x = mx / mag; g0y = my / mag; g0z = mz / mag; }
  pitch0 = atan2f(-mx, sqrtf(my * my + mz * mz)) * RAD2DEG;
  roll0 = atan2f(my, mz) * RAD2DEG;
  yaw = pitch = roll = 0;
  lpx = lpy = 0; lpz = G;
  // moved = 1 means it was bumped during calibration: Python should retry.
  Bridge.notify("calibrated", bz * RAD2DEG, stdz * RAD2DEG, zsign, stdz > 0.02f ? 1 : 0);
}

void readImu(float dt) {
  sensors_event_t a, g, t;
  mpu.getEvent(&a, &g, &t);
  float rgx = g.gyro.x, rgy = g.gyro.y, rgz = g.gyro.z;

  // Re-learn the gyro bias whenever the dog sits still (motors off > 1 s and
  // barely rotating). This is what keeps yaw from drifting between tricks.
  bool idleLong = idleSinceMs != 0 && millis() - idleSinceMs > 1000;
  bool still = idleLong && fabsf(rgz - bz) < 0.03f && fabsf(rgx - bx) < 0.05f &&
               fabsf(rgy - by) < 0.05f;
  if (still) {
    bx += 0.005f * (rgx - bx);
    by += 0.005f * (rgy - by);
    bz += 0.005f * (rgz - bz);
  }

  ax = a.acceleration.x;
  ay = a.acceleration.y * zsign;
  az = a.acceleration.z * zsign;
  gxd = (rgx - bx) * RAD2DEG;
  gyd = (rgy - by) * zsign * RAD2DEG;
  gzd = (rgz - bz) * zsign * RAD2DEG;

  // Yaw: integrate the z gyro, but not while sitting still (zero-velocity
  // update): the leftover noise would otherwise slowly add up.
  if (!(still && fabsf(gzd) < 0.6f)) yaw += gzd * dt;

  // Pitch / roll: complementary filter (gyro short-term, gravity long-term).
  float accPitch = atan2f(-ax, sqrtf(ay * ay + az * az)) * RAD2DEG - pitch0;
  float accRoll = atan2f(ay, az) * RAD2DEG - roll0;
  pitch = 0.98f * (pitch + gyd * dt) + 0.02f * accPitch;
  roll = 0.98f * (roll + gxd * dt) + 0.02f * accRoll;

  lpx += 0.05f * (ax - lpx);
  lpy += 0.05f * (ay - lpy);
  lpz += 0.05f * (az - lpz);
}

// ========================================================== reflexes =======
void reflex(int ev, float value) {
  Bridge.notify("event", ev, value);
  bool stops = (ev == EV_TIPPED || ev == EV_FREEFALL || ev == EV_BUMP ||
                ev == EV_STUCK || ev == EV_WATCHDOG || ev == EV_TWISTED);
  if (stops && (actKind != K_NONE || motorsOn())) {
    hardStop();
    finishAction(ev == EV_STUCK ? R_STUCK : R_REFLEX);
  }
}

bool tipped() {
  // angle between gravity now and gravity at calibration
  float amag = fmaxf(sqrtf(ax * ax + ay * ay + az * az), 0.1f);
  float c = (ax * g0x + ay * g0y + az * g0z) / amag;
  float tilt = acosf(constrain(c, -1.0f, 1.0f)) * RAD2DEG;
  return tilt > param[P_LIFT_TILT];
}

void checkReflexes() {
  unsigned long now = millis();
  int bits = param[P_REFLEX];
  float amag = sqrtf(ax * ax + ay * ay + az * az);

  if (bits & 1) {
    // tipped / held at an angle for 150 ms
    if (tipped()) {
      if (tiltSinceMs == 0) tiltSinceMs = now;
      else if (now - tiltSinceMs > 150 && tiltSinceMs != 1) {
        reflex(EV_TIPPED, 0);
        tiltSinceMs = 1;   // report once until it's level again
      }
    } else tiltSinceMs = 0;
    // free-fall for 60 ms
    if (amag < 0.35f * G) {
      if (fallSinceMs == 0) fallSinceMs = now;
      else if (now - fallSinceMs > 60 && fallSinceMs != 1) {
        reflex(EV_FREEFALL, amag);
        fallSinceMs = 1;
      }
    } else fallSinceMs = 0;
    // upward jolt while idle = someone picking it up
    if (!motorsOn() && az > 1.5f * G) {
      if (++joltCount == 3) reflex(EV_JOLT, az);
    } else joltCount = 0;
  }

  float hx = ax - lpx, hy = ay - lpy;
  float jolt = sqrtf(hx * hx + hy * hy);
  bool settled = now - lastTargetChangeMs > 300;   // ignore start/stop lurch
  if ((bits & 2) && motorsOn() && settled) {
    float thresh = param[P_BUMP] / 10.0f * (tailMode == 2 ? 1.5f : 1.0f);
    if (jolt > thresh) reflex(EV_BUMP, jolt);
  }
  // a gentle pat while idle (for the personality, doesn't stop anything)
  static unsigned long lastTapMs = 0;
  if (!motorsOn() && tailMode == 0 && fabsf(az - lpz) > 2.0f && now - lastTapMs > 500) {
    lastTapMs = now;
    reflex(EV_TAP, az - lpz);
  }

  if ((bits & 8) && motorsOn() && now - lastHeardMs > (unsigned long)param[P_WATCHDOG]) {
    reflex(EV_WATCHDOG, now - lastHeardMs);
  }
}

// =========================================================== actions =======
void startAction(const Request &r) {
  if (actKind != K_NONE) finishAction(R_CANCELLED);
  if ((param[P_REFLEX] & 1) && tipped()) {   // no driving while held / tipped
    Bridge.notify("done", r.id, (int)R_REFLEX, yaw);   // msgpack can't send enums
    return;
  }
  actKind = r.kind;
  actId = r.id;
  actStartMs = millis();
  settleSinceMs = stuckSinceMs = 0;
  switch (r.kind) {
    case K_DRIVE:
      actSpeed = constrain(r.a, -100, 100);
      actMs = constrain(r.b, 0, 10000);
      actTarget = yaw;
      break;
    case K_TURN:
      actTarget = yaw + constrain(r.a, -1080, 1080);
      actSpeed = constrain(abs(r.b), 20, 100);
      actMs = 1500 + abs(r.a) * 20;   // timeout
      break;
    case K_RAW:
      actL = constrain(r.a, -100, 100);
      actR = constrain(r.b, -100, 100);
      actMs = constrain(r.c, 0, 5000);
      break;
  }
}

void updateAction() {
  if (actKind == K_NONE) return;
  unsigned long now = millis();
  unsigned long t = now - actStartMs;

  if (actKind == K_DRIVE) {
    if (t >= (unsigned long)actMs) { finishAction(R_OK); return; }
    float e = actTarget - yaw;
    // the heading hold can fix a few degrees of drift; 75+ means someone
    // picked it up and turned it (lift + turn 90 deg = motors off)
    if ((param[P_REFLEX] & 1) && fabsf(e) > 75) { reflex(EV_TWISTED, e); return; }
    float corr = param[P_HEAD_KP] / 100.0f * e - param[P_HEAD_KD] / 100.0f * gzd;
    corr = constrain(corr, -30.0f, 30.0f);
    setTargets(actSpeed - corr, actSpeed + corr);   // + corr turns left
  } else if (actKind == K_TURN) {
    float e = actTarget - yaw;
    float tol = param[P_TURN_TOL] / 10.0f;
    float out = param[P_TURN_KP] / 100.0f * e - param[P_TURN_KD] / 100.0f * gzd;
    out = constrain(out, -(float)actSpeed, (float)actSpeed);
    if (fabsf(e) < tol) {
      out = 0;
      if (settleSinceMs == 0) settleSinceMs = now;
      if (now - settleSinceMs > 150 && fabsf(gzd) < 15) { finishAction(R_OK); return; }
    } else settleSinceMs = 0;
    setTargets(-out, out);
    // stuck: pushing hard but not rotating
    if ((param[P_REFLEX] & 4) && fabsf(out) >= 50 && fabsf(gzd) < 8) {
      if (stuckSinceMs == 0) stuckSinceMs = now;
      else if (now - stuckSinceMs > 800) { reflex(EV_STUCK, e); return; }
    } else stuckSinceMs = 0;
    if (t >= (unsigned long)actMs) { finishAction(R_TIMEOUT); return; }
  } else if (actKind == K_RAW) {
    if (t >= (unsigned long)actMs) { finishAction(R_OK); return; }
    setTargets(actL, actR);
  }
}

// ============================================================== tail =======
void serviceTail() {
  if (tailReqPending) {
    tailMode = tailReq[0];
    tailStartMs = millis();
    if (tailMode == 1) tailAngle = constrain(tailReq[1], 30, 150);
    if (tailMode == 2) {
      tailCount = constrain(tailReq[1], 1, 20);
      tailAmp = constrain(tailReq[2], 5, 30);   // keep it gentle on the 5VO supply
      tailPeriod = constrain(tailReq[3], 200, 2000);
    }
    tailReqPending = false;
  }
  if (tailMode == 0) return;
  unsigned long t = millis() - tailStartMs;
  if (tailMode == 2) {
    unsigned long wagMs = (unsigned long)tailCount * tailPeriod;
    if (t < wagMs) tailAngle = 90 + tailAmp * sinf(2 * PI * t / tailPeriod);
    else tailAngle = 90;
    if (t > wagMs + 400) { tailMode = 0; return; }   // re-centred, now let it rest
  } else if (tailMode == 1 && t > 800) {
    tailMode = 0;   // stop pulsing: the servo stops humming and drawing current
    return;
  }
  if (micros() - lastPulseUs >= 20000) {   // 50 Hz servo frame
    lastPulseUs = micros();
    int us = param[P_TAIL_CENTER] + (int)((tailAngle - 90) * 11.1f);
    us = constrain(us, 600, 2400);
    digitalWrite(TAIL_PIN, HIGH);
    delayMicroseconds(us);
    digitalWrite(TAIL_PIN, LOW);
  }
}

// ==================================================== Bridge handlers ======
// These run outside loop(), so they only hand the request over.
void queueRequest(int kind, int id, int a, int b, int c) {
  lastHeardMs = millis();
  req.kind = kind; req.id = id; req.a = a; req.b = b; req.c = c;
  reqPending = true;
}
void bDrive(int id, int speed, int ms) { queueRequest(K_DRIVE, id, speed, ms, 0); }
void bTurn(int id, int deg, int speed) { queueRequest(K_TURN, id, deg, speed, 0); }
void bRaw(int id, int l, int r, int ms) { queueRequest(K_RAW, id, l, r, ms); }
void bStop() { lastHeardMs = millis(); stopRequested = true; }
void bHeartbeat() { lastHeardMs = millis(); }
void bCalibrate() { lastHeardMs = millis(); calibrateRequested = true; }
void bZeroYaw() { lastHeardMs = millis(); zeroYawRequested = true; }
void bSetParam(int idx, int value) {
  if (idx >= 0 && idx < P_COUNT) param[idx] = value;
}
void bTail(int mode, int a, int b, int c) {
  tailReq[0] = mode; tailReq[1] = a; tailReq[2] = b; tailReq[3] = c;
  tailReqPending = true;
}
void bDraw(std::vector<uint8_t> newFrame) {
  size_t len = min(newFrame.size(), (size_t)FRAME_SIZE);
  memcpy(frame, newFrame.data(), len);
  frameDirty = true;
}

// ====================================================== setup / loop =======
uint8_t BOOT_FACE[FRAME_SIZE] = {   // two dim eyes: "waking up"
  0,0,0,0,0,0,0,0,0,0,0,0,0,
  0,0,0,0,0,0,0,0,0,0,0,0,0,
  0,0,2,2,0,0,0,0,0,2,2,0,0,
  0,0,2,2,0,0,0,0,0,2,2,0,0,
  0,0,0,0,0,0,0,0,0,0,0,0,0,
  0,0,0,0,0,0,0,0,0,0,0,0,0,
  0,0,0,0,0,0,0,0,0,0,0,0,0,
  0,0,0,0,0,0,0,0,0,0,0,0,0,
};

void setup() {
  pinMode(L_A, OUTPUT); pinMode(L_B, OUTPUT);
  pinMode(R_A, OUTPUT); pinMode(R_B, OUTPUT);
  pinMode(TAIL_PIN, OUTPUT);
  digitalWrite(TAIL_PIN, LOW);
  hardStop();

  matrix.begin();
  matrix.setGrayscaleBits(3);
  memcpy(frame, BOOT_FACE, FRAME_SIZE);
  matrix.draw(frame);

  Monitor.begin(115200);
  Bridge.begin();
  Bridge.provide("drive", bDrive);
  Bridge.provide("turn_by", bTurn);
  Bridge.provide("raw", bRaw);
  Bridge.provide("stop", bStop);
  Bridge.provide("heartbeat", bHeartbeat);
  Bridge.provide("calibrate", bCalibrate);
  Bridge.provide("zero_yaw", bZeroYaw);
  Bridge.provide("set_param", bSetParam);
  Bridge.provide("tail", bTail);
  Bridge.provide("draw", bDraw);

  Wire.begin();
  // Header SDA/SCL is Wire; also try Wire1 (Qwiic) and both addresses.
  TwoWire *buses[] = { &Wire, &Wire1 };
  uint8_t addrs[] = { 0x68, 0x69 };
  Wire1.begin();
  for (int attempt = 0; attempt < 20 && !imuOk; attempt++) {
    for (int b = 0; b < 2 && !imuOk; b++)
      for (int a = 0; a < 2 && !imuOk; a++)
        imuOk = mpu.begin(addrs[a], buses[b]);
    if (!imuOk) {
      Monitor.println("MPU6050 not found, retrying...");
      delay(500);
    }
  }
  if (imuOk) {
    mpu.setAccelerometerRange(MPU6050_RANGE_4_G);
    mpu.setGyroRange(MPU6050_RANGE_500_DEG);
    mpu.setFilterBandwidth(MPU6050_BAND_44_HZ);
    delay(200);
    calibrate();
  } else {
    Monitor.println("MPU6050 missing: turns and reflexes are disabled");
  }
  lastHeardMs = millis();
}

unsigned long lastImuUs = 0, lastStateMs = 0;

void loop() {
  if (stopRequested) {
    stopRequested = false;
    hardStop();
    finishAction(R_CANCELLED);
  }
  if (calibrateRequested && imuOk) {
    calibrateRequested = false;
    finishAction(R_CANCELLED);
    calibrate();
  }
  if (zeroYawRequested) { zeroYawRequested = false; yaw = 0; }
  if (reqPending) {
    Request r = req;
    reqPending = false;
    // turns need the IMU; without it only timed moves are allowed
    if (imuOk || r.kind != K_TURN) startAction(r);
    else Bridge.notify("done", r.id, (int)R_REFLEX, 0.0f);
  }

  unsigned long nowUs = micros();
  if (nowUs - lastImuUs >= 10000) {   // 100 Hz control loop
    float dt = (nowUs - lastImuUs) / 1e6f;
    if (dt > 0.05f) dt = 0.01f;       // first pass / after calibration
    lastImuUs = nowUs;
    if (imuOk) {
      readImu(dt);
      checkReflexes();
    } else if (motorsOn() && millis() - lastHeardMs > (unsigned long)param[P_WATCHDOG]) {
      hardStop();
      finishAction(R_REFLEX);
    }
    updateAction();
    updateMotors(dt * 1000);
  }

  serviceTail();

  if (frameDirty) {
    frameDirty = false;
    matrix.draw(frame);
  }

  if (millis() - lastStateMs >= 50) {   // 20 Hz state to Python
    lastStateMs = millis();
    Bridge.notify("state", yaw, pitch, roll, gzd, ax, ay, az, curL, curR,
                  actKind, imuOk ? 1 : 0);
  }
}
