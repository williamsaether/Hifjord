import AppKit
import CoreAudio

func outputName() -> String {
  var address = AudioObjectPropertyAddress(
    mSelector: kAudioHardwarePropertyDefaultOutputDevice,
    mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
  var id: AudioDeviceID = 0
  var size = UInt32(MemoryLayout.size(ofValue: id))
  guard
    AudioObjectGetPropertyData(
      AudioObjectID(kAudioObjectSystemObject), &address, 0, nil, &size, &id) == noErr
  else { return "" }
  address.mSelector = kAudioObjectPropertyName
  var name: Unmanaged<CFString>?
  size = UInt32(MemoryLayout.size(ofValue: name))
  guard AudioObjectGetPropertyData(id, &address, 0, nil, &size, &name) == noErr else { return "" }
  return name?.takeRetainedValue() as String? ?? ""
}

// Limit UI scripting to Control Center's Sound item and the exact receiver name.
func selectSound(_ target: String) async -> Bool {
  if outputName() == target { return true }
  guard AXIsProcessTrusted(), !target.isEmpty,
    let pid = NSRunningApplication.runningApplications(
      withBundleIdentifier: "com.apple.controlcenter"
    ).first?.processIdentifier
  else { return false }
  let app = AXUIElementCreateApplication(pid)
  func attr(_ e: AXUIElement, _ key: String) -> CFTypeRef? {
    var v: CFTypeRef?
    AXUIElementCopyAttributeValue(e, key as CFString, &v)
    return v
  }
  func labels(_ e: AXUIElement) -> [String] {
    ["AXIdentifier", "AXTitle", "AXDescription", "AXValue"].compactMap { attr(e, $0) as? String }
  }
  func find(_ node: AXUIElement, _ depth: Int, _ match: (AXUIElement) -> Bool) -> AXUIElement? {
    if match(node) { return node }
    if depth > 0 {
      for child in attr(node, "AXChildren") as? [AXUIElement] ?? [] {
        if let found = find(child, depth - 1, match) { return found }
      }
    }
    return nil
  }
  guard let bar = attr(app, "AXExtrasMenuBar"), CFGetTypeID(bar) == AXUIElementGetTypeID(),
    let sound = find(
      bar as! AXUIElement, 2,
      {
        labels($0).contains {
          $0 == "com.apple.menuextra.volume" || $0 == "com.apple.menuextra.sound" || $0 == "Sound"
            || $0 == "Lyd"
        }
      }),
    AXUIElementPerformAction(sound, kAXPressAction as CFString) == .success
  else { return false }
  for _ in 0..<8 {
    try? await Task.sleep(nanoseconds: 500_000_000)
    for window in attr(app, "AXWindows") as? [AXUIElement] ?? [] {
      if let row = find(window, 12, { labels($0).contains(target) }),
        let actions = [
          row,
          attr(row, "AXParent").flatMap {
            CFGetTypeID($0) == AXUIElementGetTypeID() ? ($0 as! AXUIElement) : nil
          },
        ].compactMap({ $0 }).first(where: {
          ["AXCheckBox", "AXButton", "AXRadioButton", "AXMenuItem"].contains(
            attr($0, "AXRole") as? String ?? "")
        }), AXUIElementPerformAction(actions, kAXPressAction as CFString) == .success
      {
        for _ in 0..<12 {
          try? await Task.sleep(nanoseconds: 500_000_000)
          if outputName() == target { return true }
        }
        return false
      }
    }
  }
  _ = AXUIElementPerformAction(sound, kAXPressAction as CFString)
  return false
}
