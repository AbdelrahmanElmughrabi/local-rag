---
status: accepted
date: 2026-12-09
---
# Windows first, Linux later

The app is built and tested on Windows first and ported to Linux later. To keep the port cheap, we avoid Windows-only APIs where an equally simple portable option exists, and mark anything platform-specific so it can be found when porting.
