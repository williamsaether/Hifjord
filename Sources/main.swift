import AppKit

@MainActor final class Jetty: NSObject, NSApplicationDelegate, NSMenuDelegate {
  let bar = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
  let menu = NSMenu()
  let prefs = UserDefaults.standard
  var receiver = Receiver(ip: UserDefaults.standard.string(forKey: "host") ?? "")
  var name = "", info = "Set receiver address to begin", message = ""
  var enabled = false, busy = false, lastPlaying = false, configuring = false
  var session = Session()
  var activity: NSObjectProtocol?
  var previousOutput = ""
  func applicationDidFinishLaunching(_ notification: Notification) {
    bar.button?.image = NSImage(
      systemSymbolName: "waveform.circle.fill", accessibilityDescription: "SoundJetty")
    bar.button?.title = " SJ"
    menu.delegate = self
    bar.menu = menu
    if receiver.ip.isEmpty { configure() } else { refresh() }
    Timer.scheduledTimer(withTimeInterval: 3, repeats: true) { _ in
      Task { @MainActor in await self.tick() }
    }
  }
  func item(_ title: String, _ action: Selector? = nil) {
    let it = menu.addItem(withTitle: title, action: action, keyEquivalent: "")
    it.target = self
  }
  func menuNeedsUpdate(_ menu: NSMenu) {
    menu.removeAllItems()
    item("SoundJetty   •   " + (name.isEmpty ? "Setup" : name))
    item(info)
    item("Mac output   ·   " + outputName())
    if !message.isEmpty { item(message) }
    if session.idleSince != nil { item("Standby timer active · 15 min") }
    menu.addItem(.separator())
    item(enabled ? "Disable Spotify automation" : "Enable Spotify automation", #selector(toggle))
    item("Open Spotify", #selector(spotify))
    item("Wake and route Mac audio", #selector(route))
    item("Sound settings…", #selector(sound))
    menu.addItem(.separator())
    for (key, title) in [
      ("on", "Power on"), ("off", "Standby"), ("down", "Volume −"), ("up", "Volume +"),
      ("mute", "Mute"), ("unmute", "Unmute"),
    ] {
      item(title, #selector(control(_:)))
      menu.items.last?.representedObject = key
    }
    menu.addItem(.separator())
    item("Refresh status", #selector(refresh))
    item("Receiver address…", #selector(configure))
    item("Quit SoundJetty", #selector(quit))
  }
  @objc func quit() { NSApp.terminate(nil) }
  @objc func configure() {
    guard !busy else { return }
    configuring = true
    defer { configuring = false }
    NSApp.activate(ignoringOtherApps: true)
    let alert = NSAlert()
    alert.messageText = "Connect your Marantz M-CR610"
    alert.informativeText = "Find its local IPv4 address in Setup → Network → Network Information."
    let field = NSTextField(frame: NSRect(x: 0, y: 0, width: 280, height: 26))
    field.stringValue = receiver.ip
    alert.accessoryView = field
    alert.addButton(withTitle: "Connect")
    alert.addButton(withTitle: "Cancel")
    guard alert.runModal() == .alertFirstButtonReturn else { return }
    let ip = field.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
    guard privateAddress(ip) else {
      message = "Enter a private IPv4 address"
      return
    }
    disable()
    name = ""
    receiver = Receiver(ip: ip)
    prefs.set(ip, forKey: "host")
    refresh()
  }
  func disable() {
    enabled = false
    session = Session()
    lastPlaying = false
    bar.button?.title = " SJ"
    if let activity {
      ProcessInfo.processInfo.endActivity(activity)
      self.activity = nil
    }
  }
  @objc func toggle() {
    guard !busy else { return }
    if enabled {
      disable()
      message = "Automation off"
      return
    }
    guard !name.isEmpty else {
      configure()
      return
    }
    let alert = NSAlert()
    alert.messageText = "Follow Spotify on this Mac?"
    alert.informativeText =
      "Playback can wake the receiver and route all Mac sound to it. After 15 minutes paused, SoundJetty can put a receiver it woke into standby. Keep the lid open. Only enable this on a shared speaker you intend to use."
    alert.addButton(withTitle: "Enable")
    alert.addButton(withTitle: "Cancel")
    NSApp.activate(ignoringOtherApps: true)
    guard alert.runModal() == .alertFirstButtonReturn else { return }
    enabled = true
    bar.button?.title = " SJ •"
    activity = ProcessInfo.processInfo.beginActivity(
      options: [.idleSystemSleepDisabled], reason: "Listen for Spotify playback")
    message = "Waiting for Spotify on this Mac"
    spotify()
  }
  @objc func spotify() {
    if let u = NSWorkspace.shared.urlForApplication(withBundleIdentifier: "com.spotify.client") {
      NSWorkspace.shared.open(u)
    } else {
      message = "Install Spotify for Mac"
    }
  }
  @objc func sound() {
    NSWorkspace.shared.open(
      URL(string: "x-apple.systempreferences:com.apple.Sound-Settings.extension")!)
  }
  func playing() -> Bool? {
    guard
      !NSRunningApplication.runningApplications(withBundleIdentifier: "com.spotify.client").isEmpty
    else { return nil }
    var error: NSDictionary?
    let script = NSAppleScript(
      source: "tell application id \"com.spotify.client\" to return player state is playing")
    let result = script?.executeAndReturnError(&error)
    if error != nil {
      message = "Allow Spotify in Privacy & Security → Automation"
      return nil
    }
    return result?.booleanValue
  }
  func display(_ s: Status) {
    info = s.on ? "\(s.input)   ·   \(s.volume) dB" + (s.muted ? "   ·   muted" : "") : "Standby"
  }
  func perform(_ task: @escaping @MainActor () async throws -> Void) {
    guard !busy else { return }
    busy = true
    Task {
      defer { busy = false }
      do {
        name = try await receiver.identity()
        try await task()
        display(try await receiver.status())
      } catch {
        session = Session()
        info = "Check IP, power and local network access"
        message = "Receiver did not confirm request"
      }
    }
  }
  @objc func refresh() { perform { self.message = "" } }
  @objc func control(_ sender: NSMenuItem) {
    guard let key = sender.representedObject as? String,
      let cmd = [
        "on": Command.on, "off": .off, "up": .up, "down": .down, "mute": .mute, "unmute": .unmute,
      ][key]
    else { return }
    perform {
      self.message = ""
      if cmd == .off || cmd == .on { self.session = Session() }
      if cmd == .on {
        _ = try await self.receiver.wake()
        return
      }
      let before = try await self.receiver.status()
      try await self.receiver.send(cmd)
      try await Task.sleep(nanoseconds: 900_000_000)
      let after = try await self.receiver.status()
      if (cmd == .up || cmd == .down) && before.volume == after.volume {
        self.message = "Volume change unconfirmed"
      }
      if cmd == .off && after.on { self.message = "Standby unconfirmed" }
    }
  }
  @objc func route() {
    perform { try await self.connect(automatic: false) }
  }
  func connect(automatic: Bool) async throws {
    message = "Waiting for receiver…"
    let woke = try await receiver.wake()
    if automatic && woke { session.owned = true }
    if automatic && playing() != true {
      message = "Playback stopped"
      return
    }
    if outputName() != name { previousOutput = outputName() }
    if await selectSound(name) {
      message = "Mac audio routed to receiver"
    } else {
      message = "Select \(name) in Control Center → Sound"
      if !automatic && !AXIsProcessTrusted() {
        let opt = ["AXTrustedCheckOptionPrompt": true] as CFDictionary
        _ = AXIsProcessTrustedWithOptions(opt)
      }
    }
  }
  func tick() async {
    guard enabled, !busy, !configuring else { return }
    let active = playing()
    guard let active else {
      session = Session()
      lastPlaying = false
      return
    }
    let start = active && !lastPlaying
    lastPlaying = active
    if start {
      perform { try await self.connect(automatic: true) }
      return
    }
    guard session.owned else { return }
    busy = true
    defer { busy = false }
    do {
      let state = try await receiver.status()
      display(state)
      var ours = state.on && state.input == "NET" && outputName() == name
      if ours { ours = try await receiver.airplay() }
      if session.update(
        playing: active, now: ProcessInfo.processInfo.systemUptime, stillOurs: ours),
        playing() == false, outputName() == name
      {
        session = Session()
        try await receiver.send(.off)
        message = "Idle standby requested"
        if outputName() == name && !previousOutput.isEmpty { _ = await selectSound(previousOutput) }
      }
    } catch {
      session = Session()
      message = "Standby cancelled · status unavailable"
    }
  }
}
MainActor.assumeIsolated {
  let app = NSApplication.shared
  let controller = Jetty()
  app.delegate = controller
  app.setActivationPolicy(.accessory)
  withExtendedLifetime(controller) { app.run() }
}
