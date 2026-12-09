---
tags: [project, hardware]
status: active
---
# Weather Station
## Hardware
A Raspberry Pi Zero 2 W with a BME280 sensor for temperature, humidity and pressure. Powered by a 10 W solar panel and an 18650 battery.
## Software
Readings are logged every 5 minutes to SQLite and plotted with a small Flask dashboard.
## Problems
The BME280 reads about 2 °C too warm when the Pi is enclosed; fixed by moving the sensor out of the case on a short cable.
#todo add a rain gauge
