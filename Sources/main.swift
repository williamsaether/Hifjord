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
  let discovery = Discovery()
  var remote:Remote?
  var qrWindow:NSWindow?
  var recovery=Recovery()
  var musicTarget:String?
  var priorMusic=[String]()
  let isolation=IsolatedOutput()
  var target: Endpoint?
  var sleepTimer = SleepTimer()
  var player = Player(rawValue: UserDefaults.standard.string(forKey: "player") ?? "") ?? .spotify
  var favorites: Set<String> { Set(prefs.stringArray(forKey: "favorites") ?? []) }
  var selected: String { target?.label ?? name }
  var choices: [Endpoint] {
    Endpoint.list(local: outputs(), names: discovery.names, favorites: favorites)
  }
  var watch = RouteWatch()
  var track = ""

  func applicationDidFinishLaunching(_ notification: Notification) {
    bar.button?.image = NSImage(
      systemSymbolName: "waveform.circle.fill", accessibilityDescription: "SoundJetty")
    bar.button?.title = " SJ"
    menu.delegate = self
    bar.menu = menu
    monitorOutput()
    discovery.start()
    if let id = prefs.string(forKey: "destination"), let label = prefs.string(forKey: "label") {
      target = Endpoint(id: id, label: label, device: id.hasPrefix("mac:") ? 0 : nil)
    } else if !receiver.ip.isEmpty {
      refresh()
    }
    if profile.start {
      Task {
        try? await Task.sleep(nanoseconds:4_000_000_000)
        if self.profile.start && !self.busy && !self.selected.isEmpty {self.route()}
      }
    }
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
    if let target, let current = choices.first(where: { $0.id == target.id }) {
      self.target = current
    }
    item("SoundJetty    ·    " + (selected.isEmpty ? "Choose an output" : selected))
    item("Mac output   ·   " + outputName())
    if target == nil && !name.isEmpty { item(info) }
    if busy { item("Connecting…") } else if !message.isEmpty { item(message) }
    if session.idleSince != nil { item("Idle standby pending") }
    menu.addItem(.separator())
    let outputMenu = submenu("Choose output", "hifispeaker.2")
    if !receiver.ip.isEmpty {
      option(
        outputMenu, "Marantz with hardware controls", #selector(pick(_:)), "receiver", target == nil
      )
      outputMenu.addItem(.separator())
    }
    for e in choices {
      let title = (favorites.contains(e.id) ? "★  " : "") + e.label
      option(outputMenu, title, #selector(pick(_:)), e.id, target?.id == e.id)
      outputMenu.items.last?.image = NSImage(
        systemSymbolName: e.device == nil ? "airplayaudio" : "speaker.wave.2",
        accessibilityDescription: nil)
    }
    let privateMenu=submenu("Route only "+player.rawValue+" to","music.note.list")
    for e in choices where e.device != nil || player == .music {
      option(privateMenu,e.label,#selector(pickPlayerOnly(_:)),e.id,profile.isolated && target?.id==e.id)
    }
    if profile.isolated {item("Player route · "+(isolation.label ?? musicTarget ?? "Disconnected"))}
    if !selected.isEmpty { profileMenu() }
    if recovery.pending != nil {item("Cancel reconnect · attempt "+String(recovery.attempt),#selector(cancelRetries))}
    if let target {
      item(
        favorites.contains(target.id) ? "Remove from favorites" : "Pin this output", #selector(pin))
    }
    if !selected.isEmpty {
      item(target == nil ? "Wake and connect" : "Connect to " + selected, #selector(route))
    }
    if !previousOutput.isEmpty && previousOutput != outputName() {
      item("Return to " + previousOutput, #selector(restore))
    }
    if !selected.isEmpty {
      item("Pause on output change", #selector(protectOutput))
      menu.items.last?.state = prefs.bool(forKey: "guardOutput") ? .on : .off
    }
    phoneMenu()
    item("Check connection…", #selector(checkConnection))
    item("Sound settings…", #selector(sound))
    menu.addItem(.separator())
    let players = submenu("Player · " + player.rawValue, "music.note")
    for p in Player.allCases {
      option(players, p.rawValue, #selector(changePlayer(_:)), p.rawValue, player == p)
    }
    if !track.isEmpty { item(String(track.prefix(55))) }
    item("Open " + player.rawValue, #selector(openPlayer))
    for (title, cmd, symbol) in [
      ("Previous", "previous track", "backward.fill"),
      ("Play / Pause", "playpause", "playpause.fill"), ("Next", "next track", "forward.fill"),
    ] {
      item(title, #selector(transport(_:)))
      menu.items.last?.representedObject = cmd
      menu.items.last?.image = NSImage(systemSymbolName: symbol, accessibilityDescription: nil)
    }
    let volume = submenu("Player volume", "speaker.wave.2")
    option(volume, "Lower by 5%", #selector(level(_:)), "-5", false)
    option(volume, "Raise by 5%", #selector(level(_:)), "5", false)
    let timer = submenu(
      sleepTimer.deadline.map { "Pause at " + $0.formatted(date: .omitted, time: .shortened) }
        ?? "Sleep timer", "moon")
    for mins in [15, 30, 45, 60, 90] {
      option(timer, "\(mins) minutes", #selector(schedule(_:)), String(mins), false)
    }
    if sleepTimer.deadline != nil {
      option(timer, "Cancel timer", #selector(schedule(_:)), "0", false)
    }
    if !selected.isEmpty {
      item(enabled ? "Disable automatic routing" : "Follow " + player.rawValue, #selector(toggle))
    }
    menu.addItem(.separator())
    if hardware != nil {
      let controls = submenu("Receiver controls", "power")
      for (key, title) in [
        ("on", "Power on"), ("off", "Standby"), ("down", "Volume −"), ("up", "Volume +"),
        ("mute", "Mute"), ("unmute", "Unmute"),
      ] {
        option(controls, title, #selector(control(_:)), key, false)
      }
      if target==nil {item("Refresh status", #selector(refresh))}else{item("Check receiver power",#selector(probeHardware))}
    }
    item("Set up Marantz controls…", #selector(configure))
    item("Quit SoundJetty", #selector(quit))
  }
  func submenu(_ title: String, _ symbol: String) -> NSMenu {
    item(title)
    let m = NSMenu(title: title)
    menu.items.last?.submenu = m
    menu.items.last?.image = NSImage(systemSymbolName: symbol, accessibilityDescription: nil)
    return m
  }
  func option(_ m: NSMenu, _ title: String, _ action: Selector, _ value: String, _ checked: Bool) {
    let i = m.addItem(withTitle: title, action: action, keyEquivalent: "")
    i.target = self
    i.representedObject = value
    i.state = checked ? .on : .off
  }
  func clearTarget() {
    resetRouting()
    disable()
    target = nil
    previousOutput = ""
    message = ""
    prefs.removeObject(forKey: "destination")
    prefs.removeObject(forKey: "label")
  }
  @objc func pick(_ sender: NSMenuItem) {
    guard !busy, let id = sender.representedObject as? String else { return }
    if id == "receiver" {
      clearTarget()
      refresh()
      return
    }
    guard let e = choices.first(where: { $0.id == id }) else {
      message = "Output no longer available"
      return
    }
    clearTarget()
    target = e
    prefs.set(e.id, forKey: "destination")
    prefs.set(e.label, forKey: "label")
    route()
  }
  @objc func pin() {
    guard let target else { return }
    var ids = favorites
    if !ids.insert(target.id).inserted { ids.remove(target.id) }
    prefs.set(Array(ids), forKey: "favorites")
  }
  @objc func restore() {
    guard !busy, !previousOutput.isEmpty else { return }
    let old = previousOutput
    if let e = choices.first(where: { $0.label == old }) {
      clearTarget()
      target = e
      prefs.set(e.id, forKey: "destination")
      prefs.set(e.label, forKey: "label")
      route()
    } else {
      message = "Previous output unavailable"
    }
  }
  @objc func changePlayer(_ sender: NSMenuItem) {
    guard !busy, let key = sender.representedObject as? String, let next = Player(rawValue: key),
      next != player
    else { return }
    resetRouting()
    disable()
    sleepTimer = SleepTimer()
    player = next
    track = ""
    message = ""
    prefs.set(key, forKey: "player")
  }
  @objc func schedule(_ sender: NSMenuItem) {
    guard let key = sender.representedObject as? String, let minutes = Int(key) else { return }
    if minutes > 0 && playing() == nil {
      message = "Open the player and allow Automation first"
      return
    }
    sleepTimer.deadline = minutes > 0 ? Date().addingTimeInterval(Double(minutes) * 60) : nil
    message = ""
  }
  @objc func level(_ sender: NSMenuItem) {
    guard let delta = Int(sender.representedObject as? String ?? ""),
      let old = execute("return sound volume")?.int32Value
    else { return }
    let next = min(100, max(0, Int(old) + delta))
    execute("set sound volume to \(next)")
    if let now = execute("return sound volume")?.int32Value {
      message = "\(player.rawValue) volume · \(now)%"
    }
  }
  @objc func transport(_ sender: NSMenuItem) {
    guard let cmd = sender.representedObject as? String else { return }
    _ = execute(cmd)
  }
  @discardableResult func execute(_ cmd: String) -> NSAppleEventDescriptor? {
    guard !NSRunningApplication.runningApplications(withBundleIdentifier: player.bundle).isEmpty
    else {
      message = "Open " + player.rawValue + " first"
      return nil
    }
    var error: NSDictionary?
    let script = NSAppleScript(source: "tell application id \"\(player.bundle)\" to \(cmd)")
    let result = script?.executeAndReturnError(&error)
    if error != nil {
      message = "Check " + player.rawValue + " access in Privacy & Security → Automation"
      return nil
    }
    return result
  }
  func applicationWillTerminate(_ notification:Notification){stopSharing();resetRouting()}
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
    clearTarget()
    name = ""
    receiver = Receiver(ip: ip)
    prefs.set(ip, forKey: "host")
    refresh()
  }
  func disable() {
    watch = RouteWatch()
    track = ""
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
    guard !selected.isEmpty else {
      configure()
      return
    }
    let alert = NSAlert()
    alert.messageText = "Follow " + player.rawValue + " on this Mac?"
    alert.informativeText =
      target != nil
      ? "Playback will switch all Mac audio to " + selected + ". Keep your Mac awake."
      : "Playback can wake the receiver and route all Mac sound to it. After 15 minutes paused, SoundJetty can put a receiver it woke into standby. Keep the lid open. Only enable this on a shared speaker you intend to use."
    if profile.isolated {alert.informativeText="Route only the selected player when playback starts. Keep the Mac awake."}
    alert.addButton(withTitle: "Enable")
    alert.addButton(withTitle: "Cancel")
    NSApp.activate(ignoringOtherApps: true)
    guard alert.runModal() == .alertFirstButtonReturn else { return }
    enabled = true
    bar.button?.title = " SJ •"
    activity = ProcessInfo.processInfo.beginActivity(
      options: [.idleSystemSleepDisabled], reason: "Follow playback")
    message = "Waiting for " + player.rawValue + " on this Mac"
    openPlayer()
  }
  @objc func openPlayer() {
    if let u = NSWorkspace.shared.urlForApplication(withBundleIdentifier: player.bundle) {
      NSWorkspace.shared.open(u)
    } else {
      message = "Install " + player.rawValue
    }
  }
  @objc func sound() {
    NSWorkspace.shared.open(
      URL(string: "x-apple.systempreferences:com.apple.Sound-Settings.extension")!)
  }
  func playing() -> Bool? {
    guard !NSRunningApplication.runningApplications(withBundleIdentifier: player.bundle).isEmpty
    else { return nil }
    return execute("return player state is playing")?.booleanValue
  }
  func display(_ s: Status) {
    info = s.on ? "\(s.input)   ·   \(s.volume) dB" + (s.muted ? "   ·   muted" : "") : "Standby"
  }
  func perform(routing:Bool=false,_ task: @escaping @MainActor () async throws -> Void) {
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
        if routing {failedRoute()}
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
    if cmd == .off {disable();resetRouting()}
    if target != nil { sendHardware(cmd);return }
    perform {
      self.message = ""
      if cmd == .off { self.watch = RouteWatch() }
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
    guard !busy else{return}
    recovery=Recovery()
    retryRoute()
  }
  func switchOutput(_ e:Endpoint) {
    guard !busy else{return}
    busy=true
    Task {
      defer {busy=false}
      if let hardware,profile.wake {
        do {try await hardware.wake()} catch {message="Wake failed";failedRoute();return}
      }
      await finishConnection(e)
    }
  }
  func finishConnection(_ e:Endpoint) async {
    let old=outputName()
    let isolated=profile.isolated
    let success = isolated ? await playerRoute(e.label) : await choose(e)
    if success {
      if !isolated && old != e.label {previousOutput=old}
      message=isolated ? "Player route started":"Connected"
      confirmRoute()
    } else {
      if !isolated {
        message="Select "+e.label+" in Control Center → Sound"
        if e.device==nil && !enabled && !AXIsProcessTrusted() && recovery.attempt==0 {
          _=AXIsProcessTrustedWithOptions(["AXTrustedCheckOptionPrompt":true] as CFDictionary)
        }
      }
      failedRoute()
    }
  }
  func connect(automatic:Bool) async throws {
    message="Waiting for receiver…"
    let woke=try await receiver.wake()
    if automatic && woke {session.owned=true}
    if automatic && playing() != true {message="Playback stopped";return}
    await finishConnection(Endpoint(id:"air:"+name,label:name))
  }
  func tick() async {
    guard !configuring else { return }
    maintainRoute()
    handleChange()
    if !busy && watch.expected == nil { armIfConnected() }
    if sleepTimer.consume(at: Date()) {
      if playing() == true { execute("pause") }
    }
    guard enabled, !busy else { return }
    let active = playing()
    guard let active else {
      track = ""
      session = Session()
      lastPlaying = false
      return
    }
    if !active {
      track = ""
    } else if let title = execute(
      "return name of current track & \"  ·  \" & artist of current track")?.stringValue
    {
      track = title
    }
    let start = active && !lastPlaying
    lastPlaying = active
    if start {
      if let target {
        switchOutput(target)
      } else {
        perform(routing:true) { try await self.connect(automatic: true) }
      }
      return
    }
    guard session.owned else { return }
    busy = true
    defer { busy = false }
    do {
      let state = try await receiver.status()
      display(state)
      var ours = state.on && state.input == "NET" && routeName == name
      if ours { ours = try await receiver.airplay() }
      if session.update(
        playing: active, now: ProcessInfo.processInfo.systemUptime, stillOurs: ours),
        playing() == false, routeName == name
      {
        session = Session()
        watch = RouteWatch()
        resetRouting()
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
