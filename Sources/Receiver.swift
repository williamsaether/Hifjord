import Foundation

enum Problem: Error { case offline, identity, invalid, failed }
func privateAddress(_ ip: String) -> Bool {
  let parts = ip.split(separator: ".", omittingEmptySubsequences: false)
  let numbers = parts.compactMap { UInt8($0) }
  guard numbers.count == 4, numbers.map(String.init).joined(separator: ".") == ip else {
    return false
  }
  return numbers[0] == 10 || (numbers[0] == 192 && numbers[1] == 168)
    || (numbers[0] == 172 && (16...31).contains(numbers[1]))
}
struct Status {
  let on: Bool, volume: Double, muted: Bool, input: String
  init(_ xml: XMLDocument) throws {
    func value(_ field: String) throws -> String {
      guard let v = try xml.nodes(forXPath: "/item/\(field)/value").first?.stringValue,
        !v.isEmpty
      else { throw Problem.invalid }
      return v
    }
    let power = try value("Power")
    let mute = try value("Mute")
    guard ["ON", "STANDBY"].contains(power), ["on", "off"].contains(mute),
      let level = Double(try value("MasterVolume")), level.isFinite
    else { throw Problem.invalid }
    on = power == "ON"
    muted = mute == "on"
    volume = level
    input = try value("InputFuncSelect")
  }
}
enum Command: String {
  case on = "PWON"
  case off = "PWSTANDBY"
  case up = "MVUP"
  case down = "MVDOWN"
  case mute = "MUON"
  case unmute = "MUOFF"
}
final class LocalOnly: NSObject, URLSessionTaskDelegate {
  func urlSession(
    _ session: URLSession, task: URLSessionTask,
    willPerformHTTPRedirection response: HTTPURLResponse,
    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void
  ) {
    completionHandler(nil)
  }
}
struct Receiver {
  let ip: String
  static let session: URLSession = {
    let config = URLSessionConfiguration.ephemeral
    config.timeoutIntervalForResource = 4
    config.connectionProxyDictionary = [:]
    return URLSession(configuration: config, delegate: LocalOnly(), delegateQueue: nil)
  }()
  func fetch(_ path: String, root: String = "goform") async throws -> Data {
    guard privateAddress(ip), let url = URL(string: "http://\(ip)/\(root)/\(path)") else {
      throw Problem.invalid
    }
    let (data, response) = try await Self.session.data(from: url)
    guard (response as? HTTPURLResponse)?.statusCode == 200, data.count < 100000 else {
      throw Problem.offline
    }
    return data
  }
  func xml(_ path: String) async throws -> XMLDocument {
    let data = try await fetch(path)
    return try XMLDocument(data: data, options: [.nodeLoadExternalEntitiesNever])
  }
  func identity() async throws -> String {
    let doc = try await xml("formMainZone_MainZoneXml.xml")
    guard try doc.nodes(forXPath: "/item/ModelId/value").first?.stringValue == "24",
      let name = try doc.nodes(forXPath: "/item/FriendlyName/value").first?.stringValue,
      !name.isEmpty
    else { throw Problem.identity }
    return name
  }
  func status() async throws -> Status {
    try await Status(xml("formMainZone_MainZoneXmlStatus.xml"))
  }
  func airplay() async throws -> Bool {
    let doc = try await xml("formNetAudio_StatusXml.xml")
    return try doc.nodes(forXPath: "/item/szLine/value[2]").first?.stringValue == "AirPlay"
  }
  func send(_ command: Command) async throws {
    _ = try await identity()
    _ = try await fetch("formiPhoneAppDirect.xml?" + command.rawValue)
  }
  func wake() async throws -> Bool {
    if try await status().on { return false }
    for _ in 0..<2 {
      try await send(.on)
      for _ in 0..<7 {
        try await Task.sleep(nanoseconds: 1_000_000_000)
        if try await status().on { return true }
      }
    }
    throw Problem.failed
  }
}
struct Session {
  var owned = false
  var idleSince: TimeInterval?
  mutating func update(playing: Bool?, now: TimeInterval, stillOurs: Bool) -> Bool {
    guard owned, stillOurs, let playing else {
      self = Session()
      return false
    }
    if playing {
      idleSince = nil
      return false
    }
    if idleSince == nil { idleSince = now }
    return now - (idleSince ?? now) >= 900
  }
}
