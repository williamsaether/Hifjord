import CoreAudio
import Foundation

struct Endpoint: Equatable {
  let id: String
  let label: String
  var device: AudioDeviceID? = nil
  static func airName(_ name: String, type: String) -> String {
    guard type.hasPrefix("_raop."), let at = name.firstIndex(of: "@"),
      name[..<at].count == 12, name[..<at].allSatisfy({ $0.isHexDigit })
    else { return name }
    return String(name[name.index(after: at)...])
  }
  static func list(local: [Endpoint], names: [String], favorites: Set<String>) -> [Endpoint] {
    let other = Set(names).subtracting(local.map(\.label)).filter { !$0.isEmpty }
    return (local + other.map { Endpoint(id: "air:" + $0, label: $0) }).sorted { a, b in
      if favorites.contains(a.id) != favorites.contains(b.id) { return favorites.contains(a.id) }
      return a.label.localizedStandardCompare(b.label) == .orderedAscending
    }
  }
}
final class Discovery: NSObject, NetServiceBrowserDelegate {
  private var browsers = [NetServiceBrowser]()
  private var found = [String: String]()
  var names: [String] { Array(found.values) }
  func start() {
    for type in ["_airplay._tcp.", "_raop._tcp."] {
      let b = NetServiceBrowser()
      b.delegate = self
      browsers.append(b)
      b.searchForServices(ofType: type, inDomain: "local.")
    }
  }
  func netServiceBrowser(
    _ browser: NetServiceBrowser, didFind service: NetService, moreComing: Bool
  ) {
    found[service.type + service.name] = Endpoint.airName(service.name, type: service.type)
  }
  func netServiceBrowser(
    _ browser: NetServiceBrowser, didRemove service: NetService, moreComing: Bool
  ) {
    found.removeValue(forKey: service.type + service.name)
  }
}
private let systemAudio = AudioObjectID(kAudioObjectSystemObject)
private func property(_ selector: AudioObjectPropertySelector) -> AudioObjectPropertyAddress {
  AudioObjectPropertyAddress(
    mSelector: selector, mScope: kAudioObjectPropertyScopeGlobal,
    mElement: kAudioObjectPropertyElementMain)
}
func outputs() -> [Endpoint] {
  var addr = property(kAudioHardwarePropertyDevices)
  var bytes: UInt32 = 0
  guard AudioObjectGetPropertyDataSize(systemAudio, &addr, 0, nil, &bytes) == noErr, bytes > 0
  else { return [] }
  var ids = [AudioDeviceID](repeating: 0, count: Int(bytes) / MemoryLayout<AudioDeviceID>.stride)
  guard AudioObjectGetPropertyData(systemAudio, &addr, 0, nil, &bytes, &ids) == noErr else {
    return []
  }
  return ids.compactMap { id in
    func text(_ field: AudioObjectPropertySelector) -> String? {
      var name: Unmanaged<CFString>?
      var size = UInt32(MemoryLayout.size(ofValue: name))
      var a = property(field)
      guard AudioObjectGetPropertyData(id, &a, 0, nil, &size, &name) == noErr else { return nil }
      return name?.takeRetainedValue() as String?
    }
    var streams = property(kAudioDevicePropertyStreams)
    streams.mScope = kAudioDevicePropertyScopeOutput
    var count: UInt32 = 0
    guard AudioObjectGetPropertyDataSize(id, &streams, 0, nil, &count) == noErr, count > 0,
      let uid = text(kAudioDevicePropertyDeviceUID), !uid.hasPrefix("SoundJetty."), let name = text(kAudioObjectPropertyName)
    else { return nil }
    return Endpoint(id: "mac:" + uid, label: name, device: id)
  }
}
func choose(_ endpoint: Endpoint) async -> Bool {
  guard endpoint.device != nil else { return await selectSound(endpoint.label) }
  guard var id = outputs().first(where: { $0.id == endpoint.id })?.device else { return false }
  var addr = property(kAudioHardwarePropertyDefaultOutputDevice)
  guard
    AudioObjectSetPropertyData(
      systemAudio, &addr, 0, nil, UInt32(MemoryLayout<AudioDeviceID>.size), &id) == noErr
  else { return false }
  try? await Task.sleep(nanoseconds: 250_000_000)
  return outputName() == endpoint.label
}
enum Player: String, CaseIterable {
  case spotify = "Spotify"
  case music = "Music"
  var bundle: String { self == .spotify ? "com.spotify.client" : "com.apple.Music" }
}
struct SleepTimer {
  var deadline: Date?
  mutating func consume(at now: Date) -> Bool {
    guard let deadline, now >= deadline else { return false }
    self.deadline = nil
    return true
  }
}

// Arm only after the destination was confirmed. A route change ends this watch.
struct RouteWatch {
  var expected: String?
  mutating func lost(_ actual: String) -> Bool {
    guard let expected, !expected.isEmpty, actual != expected else { return false }
    self.expected = nil
    return true
  }
}
