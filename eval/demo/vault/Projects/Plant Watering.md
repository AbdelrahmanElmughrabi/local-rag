---
tags: [project, hardware]
status: done
---
# Plant Watering
## Hardware
A Raspberry Pi Pico W reads a capacitive soil-moisture sensor and switches a 5 V pump through a relay.
## Software
MicroPython script; it waters when moisture drops below 35 % and logs each watering to a CSV file on the Pico.
## Lessons
The first resistive sensor corroded within a month; the capacitive one has lasted a year.
