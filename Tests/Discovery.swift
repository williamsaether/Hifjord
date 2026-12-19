import Foundation

@main struct Probe {
  static func main() {
    let discovery = Discovery()
    discovery.start()
    RunLoop.current.run(until: Date().addingTimeInterval(5))
    print(
      "Outputs", outputs().count, "AirPlay names", Set(discovery.names).count, "current",
      outputName())
    if let name = CommandLine.arguments.dropFirst().first {
      print("Found target", discovery.names.contains(name))
    }
  }
}
