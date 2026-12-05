/*
  Monochromator controller: 28BYJ-48 + ULN2003 + analog photodiode.

  Previously tested wiring:
    Arduino D13 -> ULN2003 IN1
    Arduino D12 -> ULN2003 IN2
    Arduino D11 -> ULN2003 IN3
    Arduino D10 -> ULN2003 IN4
    Photodiode OUT -> A0, module power/ground as wired and checked
    External regulated 5 V -> ULN2003 motor power; common GND with Arduino

  USB serial protocol, 115200 baud, one command per line:
    PING            -> PONG
    POS             -> POS,<relative_steps>
    ZERO            -> POS,0 (software origin, no motion)
    MOVE <n>        -> POS,<relative_steps>  (n in [-128, 128])
    READ <n>        -> DATA,<relative_steps>,<mean_adc>,<sd_adc>
    RELEASE         -> RELEASED (switch motor coils off)
    RAW <n>         -> RAW_BEGIN,<n>,2000 then RAW,<index>,<ADC> lines, RAW_END
                       (1..200 consecutive samples, fixed 2000-us spacing)

  Note: No home/limit sensor. Position is relative and resets on boot.
*/

#include <Stepper.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

const int MOTOR_IN1 = 13;
const int MOTOR_IN2 = 12;
const int MOTOR_IN3 = 11;
const int MOTOR_IN4 = 10;
const int PHOTODIODE_PIN = A0;
const int MAX_MOVE_STEPS = 128;
const int MAX_AVERAGES = 100;
const int MAX_RAW_SAMPLES = 200;
const unsigned long RAW_INTERVAL_US = 2000;
uint16_t rawSamples[MAX_RAW_SAMPLES];  // 400 bytes on an Arduino Uno


// Keep the exact constructor order used by the successful earlier motor test.
Stepper motor(2048, MOTOR_IN1, MOTOR_IN3, MOTOR_IN2, MOTOR_IN4);

long relativePosition = 0;
char commandBuffer[48];
byte commandLength = 0;

bool parseInteger(const char *value, long *output) {
  if (*value == '\0') return false;
  char *endptr;
  long parsed = strtol(value, &endptr, 10);
  if (endptr == value || *endptr != '\0') return false;
  *output = parsed;
  return true;
}

void reportPosition() {
  Serial.print(F("POS,"));
  Serial.println(relativePosition);
}

void releaseMotor() {
  digitalWrite(MOTOR_IN1, LOW);
  digitalWrite(MOTOR_IN2, LOW);
  digitalWrite(MOTOR_IN3, LOW);
  digitalWrite(MOTOR_IN4, LOW);
}

void readPhotodiode(int sampleCount) {
  // Population SD quantifies short-term reading variation during acquisition.
  double sum = 0.0;
  double sumSquares = 0.0;
  for (int i = 0; i < sampleCount; ++i) {
    int measurement = analogRead(PHOTODIODE_PIN);
    sum += measurement;
    sumSquares += (double)measurement * measurement;
    delay(2);
  }
  double mean = sum / sampleCount;
  double variance = sumSquares / sampleCount - mean * mean;
  if (variance < 0) variance = 0;

  Serial.print(F("DATA,"));
  Serial.print(relativePosition);
  Serial.print(',');
  Serial.print(mean, 3);
  Serial.print(',');
  Serial.println(sqrt(variance), 3);
}


void readRawSamples(int sampleCount) {
  // Capture into RAM first so Serial.print timing cannot distort sampling.
  // At a 2000-us interval, this spans about 0.4 seconds for 200 samples.
  unsigned long nextSampleTime = micros();
  for (int i = 0; i < sampleCount; ++i) {
    while ((long)(micros() - nextSampleTime) < 0) {
      // Wait for the next sampling instant; no motor commands are issued.
    }
    rawSamples[i] = analogRead(PHOTODIODE_PIN);
    nextSampleTime += RAW_INTERVAL_US;
  }

  Serial.print(F("RAW_BEGIN,"));
  Serial.print(sampleCount);
  Serial.print(',');
  Serial.println(RAW_INTERVAL_US);
  for (int i = 0; i < sampleCount; ++i) {
    Serial.print(F("RAW,"));
    Serial.print(i);
    Serial.print(',');
    Serial.println(rawSamples[i]);
  }
  Serial.println(F("RAW_END"));
}

void processCommand(char *command) {
  if (strcmp(command, "PING") == 0) {
    Serial.println(F("PONG"));
  } else if (strcmp(command, "POS") == 0) {
    reportPosition();
  } else if (strcmp(command, "ZERO") == 0) {
    relativePosition = 0;
    reportPosition();
  } else if (strcmp(command, "RELEASE") == 0) {
    releaseMotor();
    Serial.println(F("RELEASED"));
  } else if (strncmp(command, "MOVE ", 5) == 0) {
    long steps = 0;
    if (!parseInteger(command + 5, &steps) || steps < -MAX_MOVE_STEPS || steps > MAX_MOVE_STEPS) {
      Serial.println(F("ERR,MOVE must be -128 to 128 steps"));
      return;
    }
    motor.step((int)steps);
    relativePosition += steps;
    reportPosition();
  } else if (strncmp(command, "READ ", 5) == 0) {
    long count = 0;
    if (!parseInteger(command + 5, &count) || count < 1 || count > MAX_AVERAGES) {
      Serial.println(F("ERR,READ must be 1 to 100 samples"));
      return;
    }
    readPhotodiode((int)count);
  } else if (strncmp(command, "RAW ", 4) == 0) {
    long count = 0;
    if (!parseInteger(command + 4, &count) || count < 1 || count > MAX_RAW_SAMPLES) {
      Serial.println(F("ERR,RAW must be 1 to 200 samples"));
      return;
    }
    readRawSamples((int)count);
  } else {
    Serial.println(F("ERR,Unknown command"));
  }
}

void setup() {
  Serial.begin(115200);
  pinMode(PHOTODIODE_PIN, INPUT);
  motor.setSpeed(8);  // Preserve previously tested 8 RPM setting.
  releaseMotor();
  Serial.println(F("READY"));
}

void loop() {
  while (Serial.available() > 0) {
    char character = (char)Serial.read();
    if (character == '\r') continue;
    if (character == '\n') {
      commandBuffer[commandLength] = '\0';
      if (commandLength > 0) processCommand(commandBuffer);
      commandLength = 0;
    } else if (commandLength < sizeof(commandBuffer) - 1) {
      commandBuffer[commandLength++] = character;
    } else {
      commandLength = 0;
      Serial.println(F("ERR,Command too long"));
    }
  }
}
