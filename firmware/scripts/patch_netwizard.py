"""
PlatformIO pre-build script: patch NetWizard 1.2.2 for QBIT / ESP32-C3.

Patches applied:
1. Clear pending /netwizard/exit at the start of _stopPortal()
   The /netwizard/exit handler arms a delayed stop (NETWIZARD_EXIT_TIMEOUT).
   If QBIT already stopped the portal after provisioning SUCCESS, the stale
   exit flag would run _stopPortal() a second time a few seconds later.

2. Keep an established STA link when stopping the portal
   _stopPortal() always calls WiFi.begin() after tearing down the Soft AP,
   even when STA is already connected, which drops the link and forces a
   full reconnect. Only reconnect when STA is actually down.

3. True AP-only Soft AP when STA is not connected
   Upstream 1.2.2 claims "AP only" but always sets WIFI_AP_STA and only calls
   _disconnect(). On ESP32-C3 that leaves Soft AP invisible / WiFi scan broken
   after erase (no creds) or when the saved router is gone (NW#34, esp#8916).
   Use WIFI_AP until the user selects a network (CONNECTING_WIFI still switches
   to AP_STA before WiFi.begin).

4. Skip boot-time WiFi scan after Soft AP start
   Scanning right after softAP blanks Soft AP beacons on ESP32-C3; iPhones
   often never list SSID "QBIT". Portal /netwizard/scan starts scanning after
   the phone has joined.

5. Soft AP on channel 6 + enableSTA(false) when AP-only
   Fixed channel improves phone visibility; prevent softAP from leaving STA on.

6. Passive/short Soft AP-friendly scan when the portal does scan
   Reduces beacon blanking while a phone is connected to QBIT.
"""

Import("env")
import os

libdeps = env.subst("$PROJECT_LIBDEPS_DIR")
pioenv  = env.subst("$PIOENV")
nw_cpp  = os.path.join(libdeps, pioenv, "NetWizard", "src", "NetWizard.cpp")

if os.path.exists(nw_cpp):
    with open(nw_cpp, "r") as f:
        content = f.read()
    changed = False

    # -- Patch 1: Clear pending exit flag --
    marker1 = "// [patch] QBIT: clear pending /netwizard/exit"
    if marker1 not in content:
        old = '''void NetWizard::_stopPortal() {
  // Stop HTTP'''
        new = '''void NetWizard::_stopPortal() {
  // [patch] QBIT: clear pending /netwizard/exit so it cannot re-run _stopPortal() later
  _nw.portal.exit.flag = false;
  _nw.portal.exit.millis = 0;

  // Stop HTTP'''
        if old in content:
            content = content.replace(old, new)
            changed = True
            print("[patch] NetWizard.cpp: clear exit flag in _stopPortal()")
        else:
            print("[patch] NetWizard.cpp: _stopPortal() header not found, skipping exit flag patch")
    else:
        print("[patch] NetWizard.cpp: exit flag already patched")

    # -- Patch 2: Do not force WiFi.begin() when STA is already connected --
    marker2 = "// [patch] QBIT: keep established STA link"
    if marker2 not in content:
        old = '''    WiFi.mode(WIFI_STA);
    WiFi.persistent(false);
    _connect(_nw.sta.ssid.c_str(), _nw.sta.password.c_str(), true);
  } else {
    NETWIZARD_DEBUG_MSG("Switching off wifi as the device is not configured\\n");'''
        new = '''    WiFi.mode(WIFI_STA);
    WiFi.persistent(false);
    // [patch] QBIT: keep established STA link instead of forcing WiFi.begin()
    if (WiFi.status() == WL_CONNECTED) {
      #if defined(ESP8266) || defined(ESP32)
        WiFi.setAutoReconnect(true);
      #endif
      _nw.status = NetWizardConnectionStatus::CONNECTED;
    } else {
      _connect(_nw.sta.ssid.c_str(), _nw.sta.password.c_str(), true);
    }
  } else {
    NETWIZARD_DEBUG_MSG("Switching off wifi as the device is not configured\\n");'''
        if old in content:
            content = content.replace(old, new)
            changed = True
            print("[patch] NetWizard.cpp: keep STA link in _stopPortal()")
        else:
            print("[patch] NetWizard.cpp: _stopPortal() reconnect block not found, skipping")
    else:
        print("[patch] NetWizard.cpp: STA reconnect already patched")

    # -- Patch 3: True WIFI_AP when STA is not connected --
    marker3 = "// [patch] QBIT: true AP-only Soft AP"
    if marker3 not in content:
        old = '''void NetWizard::_startPortal(bool check_autoconnect_result) {
  // Set hostname
  if (_nw.hostname != "") {
    WiFi.setHostname(_nw.hostname.c_str());
  }

  if (WiFi.getMode() != WIFI_AP_STA) {
    NETWIZARD_DEBUG_MSG("Setting WiFi mode to AP+STA\\n");
    WiFi.mode(WIFI_AP_STA);
  }

  WiFi.persistent(false);

  // If configured -> WIFI_AP_STA otherwise WIFI_AP
  if (this->isConfigured()) {
    // If connection status is not CONNECTED, disconnect and start portal in AP only mode till timeout.
    // This is to prevent the portal from getting stuck in SCANNING or CONNECT state if the configured network is not available.
    if (check_autoconnect_result && _nw.autoconnect_connection_result != NetWizardConnectionStatus::CONNECTED) {
      NETWIZARD_DEBUG_MSG("Configured connection not found. Starting portal with AP only (STA unconfigured).\\n");
      _disconnect();
    } else if (!check_autoconnect_result && _nw.status != NetWizardConnectionStatus::CONNECTED) {
      NETWIZARD_DEBUG_MSG("Current connection status is not connected. Starting portal with AP only (STA unconfigured).\\n");
      _disconnect();
    } else {
      NETWIZARD_DEBUG_MSG("Starting portal in AP+STA mode\\n");
      _connect(_nw.sta.ssid.c_str(), _nw.sta.password.c_str(), true);
    }
  }'''
        new = '''void NetWizard::_startPortal(bool check_autoconnect_result) {
  // Set hostname
  if (_nw.hostname != "") {
    WiFi.setHostname(_nw.hostname.c_str());
  }

  WiFi.persistent(false);

  // [patch] QBIT: true AP-only Soft AP when STA is not connected (ESP32-C3 Soft AP /
  // scan reliability). Upstream only called _disconnect() while staying in AP_STA.
  bool want_sta = false;
  if (this->isConfigured()) {
    if (check_autoconnect_result && _nw.autoconnect_connection_result != NetWizardConnectionStatus::CONNECTED) {
      NETWIZARD_DEBUG_MSG("Configured connection not found. Starting portal with AP only.\\n");
      _disconnect();
      want_sta = false;
    } else if (!check_autoconnect_result && _nw.status != NetWizardConnectionStatus::CONNECTED) {
      NETWIZARD_DEBUG_MSG("Current connection status is not connected. Starting portal with AP only.\\n");
      _disconnect();
      want_sta = false;
    } else {
      NETWIZARD_DEBUG_MSG("Starting portal in AP+STA mode\\n");
      want_sta = true;
    }
  }

  if (want_sta || WiFi.status() == WL_CONNECTED) {
    if (WiFi.getMode() != WIFI_AP_STA) {
      NETWIZARD_DEBUG_MSG("Setting WiFi mode to AP+STA\\n");
      WiFi.mode(WIFI_AP_STA);
    }
    if (want_sta && WiFi.status() != WL_CONNECTED) {
      _connect(_nw.sta.ssid.c_str(), _nw.sta.password.c_str(), true);
    }
  } else {
    if (WiFi.getMode() != WIFI_AP) {
      NETWIZARD_DEBUG_MSG("Setting WiFi mode to AP only\\n");
      WiFi.mode(WIFI_AP);
    }
  }'''
        if old in content:
            content = content.replace(old, new)
            changed = True
            print("[patch] NetWizard.cpp: true AP-only Soft AP in _startPortal()")
        else:
            print("[patch] NetWizard.cpp: _startPortal() block not found, skipping AP-only patch")
    else:
        print("[patch] NetWizard.cpp: AP-only Soft AP already patched")

    # -- Patch 4: Do not scan at Soft AP boot (beacons stay visible to iPhone) --
    marker4 = "// [patch] QBIT: no boot-time WiFi scan"
    if marker4 not in content:
        # Prefer replacing our earlier settle-delay patch, else upstream 50ms version.
        old_variants = [
            '''    // [patch] QBIT: settle Soft AP before first scan (beacons + DNS on ESP32-C3)
    delay(500);

    // Start Scan
    _restartScan();''',
            '''    // A small delay to stabilize WiFi
    delay(50);

    // Start Scan
    _restartScan();''',
        ]
        new = '''    // [patch] QBIT: no boot-time WiFi scan — scanning blanks Soft AP beacons on
    // ESP32-C3 so iPhones often never list SSID "QBIT". /netwizard/scan starts
    // the scan after the phone has joined the Soft AP.
    delay(200);'''
        replaced = False
        for old in old_variants:
            if old in content:
                content = content.replace(old, new)
                changed = True
                replaced = True
                print("[patch] NetWizard.cpp: skip boot-time WiFi scan (iPhone Soft AP visibility)")
                break
        if not replaced:
            print("[patch] NetWizard.cpp: boot scan block not found, skipping")
    else:
        print("[patch] NetWizard.cpp: boot-time scan skip already patched")

    # -- Patch 5: Fixed Soft AP channel + keep AP-only after softAP() --
    marker5 = "// [patch] QBIT: Soft AP channel 6 + enableSTA(false)"
    if marker5 not in content:
        old = '''#if defined(TARGET_PICO)
  WiFi.softAP(_nw.portal.ap.ssid.c_str(), _nw.portal.ap.password == "" ? nullptr : _nw.portal.ap.password.c_str());
#else
  WiFi.softAP(_nw.portal.ap.ssid.c_str(), _nw.portal.ap.password.c_str());
#endif'''
        new = '''#if defined(TARGET_PICO)
  WiFi.softAP(_nw.portal.ap.ssid.c_str(), _nw.portal.ap.password == "" ? nullptr : _nw.portal.ap.password.c_str());
#else
  // [patch] QBIT: Soft AP channel 1 + enableSTA(false) when AP-only.
  // softAP()/scan can flip mode to AP_STA; channel 1 is widely visible to phones.
  WiFi.softAP(_nw.portal.ap.ssid.c_str(), _nw.portal.ap.password.c_str(), 1, 0, 4);
  if (!want_sta) {
#if defined(ESP32)
    WiFi.enableSTA(false);
#endif
  }
#endif'''
        if old in content:
            content = content.replace(old, new)
            changed = True
            print("[patch] NetWizard.cpp: Soft AP ch6 + keep AP-only")
        else:
            print("[patch] NetWizard.cpp: softAP() block not found, skipping ch6 patch")
    else:
        print("[patch] NetWizard.cpp: Soft AP ch6 already patched")

    # -- Patch 6: Gentler scan while Soft AP is up (less beacon blanking) --
    marker6 = "// [patch] QBIT: passive short Soft AP-friendly scan"
    if marker6 not in content:
        old = '''void NetWizard::_restartScan() {
  WiFi.scanDelete();
  #if defined(ESP32)
    WiFi.setScanMethod(WIFI_ALL_CHANNEL_SCAN);
    WiFi.setSortMethod(WIFI_CONNECT_AP_BY_SIGNAL);
  #endif
  WiFi.scanNetworks(true);
  _nw.portal.scan.start_millis = millis();
  _nw.portal.scan.active = true;
}'''
        new = '''void NetWizard::_restartScan() {
  WiFi.scanDelete();
  #if defined(ESP32)
    WiFi.setScanMethod(WIFI_ALL_CHANNEL_SCAN);
    WiFi.setSortMethod(WIFI_CONNECT_AP_BY_SIGNAL);
    // [patch] QBIT: passive short Soft AP-friendly scan (async, ~120ms/chan)
    // Active all-channel scans blank Soft AP beacons; iPhone often drops/misses QBIT.
    WiFi.scanNetworks(true, false, true, 120);
  #else
    WiFi.scanNetworks(true);
  #endif
  _nw.portal.scan.start_millis = millis();
  _nw.portal.scan.active = true;
}'''
        if old in content:
            content = content.replace(old, new)
            changed = True
            print("[patch] NetWizard.cpp: Soft AP-friendly WiFi scan")
        else:
            print("[patch] NetWizard.cpp: _restartScan() not found, skipping scan patch")
    else:
        print("[patch] NetWizard.cpp: Soft AP-friendly scan already patched")

    if changed:
        with open(nw_cpp, "w") as f:
            f.write(content)
else:
    print("[patch] NetWizard.cpp: not found, skipping")
