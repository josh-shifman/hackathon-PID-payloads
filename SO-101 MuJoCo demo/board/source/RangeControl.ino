// Demo adapter contract: D9 duty 0..255 maps to the named actuator's ctrlrange.
const byte triggerPin = 7;
const byte echoPin = 8;
const byte commandPin = 9;

void setup() {
  pinMode(triggerPin, OUTPUT);
  pinMode(echoPin, INPUT);
  pinMode(commandPin, OUTPUT);
}

void loop() {
  digitalWrite(triggerPin, LOW);
  delayMicroseconds(2);
  digitalWrite(triggerPin, HIGH);
  delayMicroseconds(10);
  digitalWrite(triggerPin, LOW);
  unsigned long echoUs = pulseIn(echoPin, HIGH, 25000UL);
  bool clear = echoUs > 20UL * 58UL;
  analogWrite(commandPin, clear ? 160 : 0);
  delay(60);
}
