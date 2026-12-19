import AppKit
import CoreAudio

extension Jetty {
  func monitorOutput() {
    var addr = AudioObjectPropertyAddress(
      mSelector: kAudioHardwarePropertyDefaultOutputDevice,
      mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
    AudioObjectAddPropertyListenerBlock(AudioObjectID(kAudioObjectSystemObject), &addr, .main) {
      [weak self] _, _ in
      Task { @MainActor in self?.handleChange() }
    }
  }
  func handleChange() {
    guard watch.lost(routeName) else { return }
    recovery=Recovery()
    disable()
    if playing() == true {
      execute("pause")
      message =
        playing() == false ? "Output changed · paused" : "Output changed · pause unconfirmed"
    } else {
      message = "Output changed · routing stopped"
    }
  }
  func armIfConnected() {
    if prefs.bool(forKey: "guardOutput"), !selected.isEmpty, routeName == selected {
      watch.expected = selected
    }
  }
  @objc func protectOutput() {
    let shouldEnable = !prefs.bool(forKey: "guardOutput")
    if shouldEnable && playing() == nil {
      message = "Open the player and allow Automation first"
      return
    }
    prefs.set(shouldEnable, forKey: "guardOutput")
    watch = RouteWatch()
    armIfConnected()
    message =
      shouldEnable
      ? (watch.expected == nil ? "Will watch after connection" : "Watching current output")
      : "Output watch off"
  }
  @objc func checkConnection() {
    guard !busy else { return }
    busy = true
    Task {
      defer { busy = false }
      var lines = [String]()
      let running = !NSRunningApplication.runningApplications(withBundleIdentifier: player.bundle)
        .isEmpty
      if !running {
        lines.append("Open " + player.rawValue + " on this Mac.")
      } else if let active = playing() {
        lines.append(player.rawValue + (active ? " reports playing." : " is paused or stopped."))
        if let volume = execute("return sound volume")?.int32Value {
          lines.append("Player volume · " + String(volume) + "%" + (volume == 0 ? " (silent)" : ""))
        }
      } else {
        lines.append("Check Automation permission for " + player.rawValue + ".")
      }
      let actual = routeName
      lines.append("Audio route · " + (actual.isEmpty ? "Unavailable" : actual))
      if selected.isEmpty {
        lines.append("Choose an output in SoundJetty.")
      } else if actual != selected {
        lines.append("Target · " + selected)
        if !choices.contains(where: { $0.label == selected }) {
          lines.append("Target not listed. Check power, pairing or Wi-Fi.")
        } else if target?.device == nil {
          lines.append(
            AXIsProcessTrusted()
              ? "Try Control Center → Sound."
              : "Choose it manually or grant Accessibility for automatic selection.")
        } else {
          lines.append("Use Connect to switch the Mac output.")
        }
      } else {
        lines.append("The Mac output matches your selection.")
      }
      if target == nil && !receiver.ip.isEmpty {
        do {
          let id = try await receiver.identity()
          let state = try await receiver.status()
          display(state)
          lines.append(id + " · " + info)
          if state.on {
            if state.muted { lines.append("Unmute in Receiver controls.") }
            if state.input != "NET" {
              lines.append("Receiver is on another input.")
            } else if try await !receiver.airplay() {
              lines.append("Receiver display does not show AirPlay.")
            }
          } else {
            lines.append("Use Wake and connect first.")
          }
        } catch { lines.append("Receiver unavailable. Check its address and Network Control.") }
      }
      let panel = NSAlert()
      panel.messageText = "Connection check"
      panel.informativeText =
        lines.joined(separator: "\n")
        + "\n\nThis checks reported state. It cannot confirm audible sound."
      panel.addButton(withTitle: "Done")
      panel.addButton(withTitle: "Sound settings…")
      NSApp.activate(ignoringOtherApps: true)
      if panel.runModal() == .alertSecondButtonReturn { sound() }
    }
  }
}
