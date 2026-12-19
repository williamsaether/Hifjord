import Foundation

@main struct Check {
  static func main() async throws {
    if let address = CommandLine.arguments.dropFirst().first {
      let receiver = Receiver(ip: address)
      print(
        try await receiver.identity(), try await receiver.status(), try await receiver.airplay())
      return
    }
    for x in ["192.168.1.2", "10.1.1.1", "172.31.1.1"] { precondition(privateAddress(x)) }
    for x in ["172.32.0.1", "127.0.0.1", "10.1.1.1:80", "10.0.0.1/", "10.01.1.1", "::1", ""] {
      precondition(!privateAddress(x))
    }
    let sample =
      "<item><Power><value>ON</value></Power><MasterVolume><value>-50.0</value></MasterVolume><Mute><value>off</value></Mute><InputFuncSelect><value>NET</value></InputFuncSelect></item>"
    let state = try Status(XMLDocument(xmlString: sample))
    precondition(state.on && !state.muted && state.volume == -50 && state.input == "NET")
    let bad = try XMLDocument(xmlString: "<item/>")
    precondition((try? Status(bad)) == nil)
    var s = Session(owned: true)
    precondition(!s.update(playing: false, now: 10, stillOurs: true))
    precondition(!s.update(playing: false, now: 909, stillOurs: true))
    precondition(s.update(playing: false, now: 910, stillOurs: true))
    precondition(!s.update(playing: true, now: 912, stillOurs: true))
    precondition(s.idleSince == nil)
    precondition(!s.update(playing: false, now: 913, stillOurs: false) && !s.owned)
    s = Session(owned: true, idleSince: 0)
    precondition(!s.update(playing: nil, now: 901, stillOurs: true) && !s.owned)
    print("Address, status and idle policy checks passed")
  }
}
