import Foundation

@main struct Check {
  static func main() async throws {
    if let address = CommandLine.arguments.dropFirst().first {
      let receiver = Receiver(ip: address)
      print(
        try await receiver.identity(), try await receiver.status(), try await receiver.airplay())
      return
    }
    try features()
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
    let local = Endpoint(id: "mac:fake", label: "Desk", device: 1)
    let results = Endpoint.list(
      local: [local], names: ["Office", "Desk", "Office", "", "Attic"], favorites: ["air:Office"])
    precondition(results.map(\.label) == ["Office", "Attic", "Desk"])
    precondition(results.last == local)
    precondition(Endpoint.airName("112233AABBCC@Loft", type: "_raop._tcp.") == "Loft")
    precondition(Endpoint.airName("Live@Home", type: "_raop._tcp.") == "Live@Home")
    let now = Date()
    var watch = RouteWatch()
    precondition(!watch.lost("Speakers"))
    watch.expected = "Study"
    precondition(!watch.lost("Study"))
    precondition(watch.lost("Speakers"))
    precondition(!watch.lost("Speakers"))
    var timer = SleepTimer(deadline: now)
    precondition(!timer.consume(at: now.addingTimeInterval(-1)))
    precondition(timer.consume(at: now))
    precondition(!timer.consume(at: now.addingTimeInterval(1)))
    timer.deadline = now
    timer.deadline = nil
    precondition(!timer.consume(at: now))
    print("Address, status, idle policy, discovery, favorites and timer checks passed")
  }
}
