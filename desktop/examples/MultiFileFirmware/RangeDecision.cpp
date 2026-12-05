#include "RangeDecision.h"

int motorDuty(unsigned long echoUs) {
  return echoUs > 20UL * 58UL ? 160 : 0;
}
