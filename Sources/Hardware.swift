import Foundation
import Network

enum Driver: String, Codable, CaseIterable {
  case none = "No hardware controls"
  case marantz = "Marantz M-CR610"
  case denon = "Denon / Marantz · legacy HTTP"
  case yamaha = "Yamaha MusicCast"
  case onkyo = "Onkyo eISCP"
}

extension Command {
  var yamaha: String {
    switch self {
      case .on: return "setPower?power=on"
      case .off: return "setPower?power=standby"
      case .up: return "setVolume?volume=up&step=1"
      case .down: return "setVolume?volume=down&step=1"
      case .mute: return "setMute?enable=true"
      case .unmute: return "setMute?enable=false"
    }
  }
  var onkyo: String {
    switch self {
      case .on: return "PWR01"
      case .off: return "PWR00"
      case .up: return "MVLUP"
      case .down: return "MVLDOWN"
      case .mute: return "AMT01"
      case .unmute: return "AMT00"
    }
  }
}

// One command per TCP connection. Read full frames, including unsolicited updates.
enum ISCP {
  static func packet(_ command: String) -> Data {
    let message = Data(("!1" + command + "\r").utf8)
    let header = [UInt32(16).bigEndian,UInt32(message.count).bigEndian,UInt32(0x01000000).bigEndian]
    return Data("ISCP".utf8) + header.withUnsafeBytes {Data($0)} + message
  }

  static func extract(_ data: inout Data, prefix: String) throws -> String? {
    while data.count >= 16 {
      let header = [UInt8](data.prefix(16))
      func number(_ offset:Int)->Int {header[offset..<offset+4].reduce(0){($0 << 8) | Int($1)}}
      let count=number(8)
      guard header.starts(with:"ISCP".utf8),number(4)==16,header[12]==1,(1...65536).contains(count) else {throw Problem.invalid}
      guard data.count>=16+count else{return nil}
      let text=String(decoding:data.dropFirst(16).prefix(count),as:UTF8.self)
      data.removeFirst(16+count)
      if text.hasPrefix("!1"+prefix) {
        return String(text.dropFirst(5).prefix(while:{$0.isLetter || $0.isNumber}))
      }
    }
    return nil
  }

  static func request(_ ip:String,_ command:String) async throws -> String {
    guard privateAddress(ip) else {throw Problem.invalid}
    return try await withCheckedThrowingContinuation { continuation in
      let conn=NWConnection(host:NWEndpoint.Host(ip),port:60128,using:.tcp)
      let queue=DispatchQueue(label:"SoundJetty.eISCP")
      var completed=false, data=Data()
      func end(_ result:Result<String,Error>) {
        guard !completed else{return}
        completed=true
        conn.cancel()
        continuation.resume(with:result)
      }
      func read() {
        conn.receive(minimumIncompleteLength:1,maximumLength:8192){part,_,done,error in
          if let part {data.append(part)}
          do {
            if let reply=try extract(&data,prefix:String(command.prefix(3))) {
              end(.success(reply))
            } else if done || error != nil {end(.failure(Problem.offline))}
            else if !completed {read()}
          } catch {end(.failure(error))}
        }
      }
      conn.start(queue:queue)
      conn.send(content:packet(command),completion:.contentProcessed{err in
        if let err {end(.failure(err))} else if !completed {read()}
      })
      queue.asyncAfter(deadline:.now()+4){end(.failure(Problem.offline))}
    }
  }
}

struct Hardware {
  let driver: Driver
  let ip: String
  func musicCast(_ path:String) async throws -> [String:Any] {
    let data=try await Receiver(ip:ip).fetch(path,root:"YamahaExtendedControl/v1/main")
    guard let json=try JSONSerialization.jsonObject(with:data) as? [String:Any],json["response_code"] as? Int == 0 else {throw Problem.invalid}
    return json
  }
  func power() async throws -> Bool {
    switch driver {
    case .none: throw Problem.invalid
    case .marantz:
      _ = try await Receiver(ip:ip).identity()
      return try await Receiver(ip:ip).status().on
    case .denon:
      let doc=try await Receiver(ip:ip).xml("formMainZone_MainZoneXmlStatus.xml")
      let value=try doc.nodes(forXPath:"/item/Power/value | /item/ZonePower/value").first?.stringValue
      guard value=="ON" || value=="STANDBY" || value=="OFF" else {throw Problem.identity}
      return value=="ON"
    case .yamaha:
      let value=try await musicCast("getStatus")["power"] as? String
      guard value=="on" || value=="standby" else {throw Problem.identity}
      return value=="on"
    case .onkyo:
      let value=try await ISCP.request(ip,"PWRQSTN")
      guard value=="01" || value=="00" else {throw Problem.identity}
      return value=="01"
    }
  }
  func send(_ command:Command) async throws {
    _ = try await power()
    switch driver {
    case .none: throw Problem.invalid
    case .marantz,.denon: _ = try await Receiver(ip:ip).fetch("formiPhoneAppDirect.xml?"+command.rawValue)
    case .yamaha: _ = try await musicCast(command.yamaha)
    case .onkyo: _ = try await ISCP.request(ip,command.onkyo)
    }
  }
  func wake() async throws {
    if try await power() {return}
    try await send(.on)
    for _ in 0..<10 {
      try await Task.sleep(nanoseconds:1_000_000_000)
      if (try? await power())==true {return}
    }
    throw Problem.failed
  }
}
