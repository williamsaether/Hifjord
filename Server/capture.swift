// Hifjord audio helper for macOS: captures one process, mutes it on this Mac, and writes
// 32-bit float 44.1 kHz stereo to a pipe. Usage: capture PID PIPE
import AVFoundation
import CoreAudio

func fail(_ text: String) -> Never {
  FileHandle.standardError.write(Data(("Hifjord audio: " + text + "\n").utf8))
  exit(1)
}

func check(_ status: OSStatus, _ what: String) {
  if status != noErr { fail("\(what) failed (\(status))") }
}

func processObject(_ pid: pid_t) -> AudioObjectID {
  var pid = pid, object = AudioObjectID(0), size = UInt32(4)
  var address = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyTranslatePIDToProcessObject,
    mScope: kAudioObjectPropertyScopeGlobal, mElement: 0)
  AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &address, 4, &pid, &size, &object)
  return object
}

let arguments = CommandLine.arguments
guard arguments.count == 3, let pid = pid_t(arguments[1]), pid > 0 else { fail("usage: capture PID PIPE") }
signal(SIGPIPE, SIG_IGN)
// Non-blocking: when the reader is behind, drop sound instead of stalling the audio system.
let pipe = open(arguments[2], O_WRONLY | O_NONBLOCK)
guard pipe >= 0 else { fail("cannot open the pipe") }

func alive() -> Bool { kill(pid, 0) == 0 }
// The player only becomes an audio process once it opens its output.
while processObject(pid) == 0 {
  if !alive() { exit(0) }
  usleep(50_000)
}

// Without an answer macOS can deliver silence and never ask. It has no public call for asking, so use the system's own.
func askPermission() {
  typealias Check = @convention(c) (CFString, CFDictionary?) -> Int32
  typealias Request = @convention(c) (CFString, CFDictionary?, @escaping @convention(block) (Bool) -> Void) -> Void
  let service = "kTCCServiceAudioCapture" as CFString
  guard let library = dlopen("/System/Library/PrivateFrameworks/TCC.framework/TCC", RTLD_NOW),
    let check = dlsym(library, "TCCAccessPreflight"), let request = dlsym(library, "TCCAccessRequest") else { return }
  if unsafeBitCast(check, to: Check.self)(service, nil) == 0 { return }
  FileHandle.standardError.write(Data("Hifjord audio: waiting for permission\n".utf8))
  let answered = DispatchSemaphore(value: 0)
  var allowed = false
  unsafeBitCast(request, to: Request.self)(service, nil) { allowed = $0; answered.signal() }
  while answered.wait(timeout: .now() + 1) == .timedOut { if !alive() { exit(0) } }
  if !allowed {
    FileHandle.standardError.write(Data("Hifjord audio: permission denied\n".utf8))
    sleep(30)  // Hifjord starts this again, which picks up a change in System Settings.
    exit(1)
  }
  FileHandle.standardError.write(Data("Hifjord audio: permission granted\n".utf8))
}
askPermission()

let description = CATapDescription(stereoMixdownOfProcesses: [processObject(pid)])
description.isPrivate = true
description.name = "Hifjord"
description.muteBehavior = .muted
var tap = AudioObjectID(0), device = AudioObjectID(0), proc: AudioDeviceIOProcID?
check(AudioHardwareCreateProcessTap(description, &tap), "Audio capture")
var format = AudioStreamBasicDescription(), size = UInt32(MemoryLayout<AudioStreamBasicDescription>.size)
var address = AudioObjectPropertyAddress(mSelector: kAudioTapPropertyFormat,
  mScope: kAudioObjectPropertyScopeGlobal, mElement: 0)
check(AudioObjectGetPropertyData(tap, &address, 0, nil, &size, &format), "Reading the format")

// A tap has no clock of its own and never starts without a real device. Nothing is played on it.
var clock = AudioObjectID(0), uid = "" as CFString
address.mSelector = kAudioHardwarePropertyDefaultOutputDevice
size = 4
check(AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &address, 0, nil, &size, &clock), "Finding a sound device")
address.mSelector = kAudioDevicePropertyDeviceUID
size = UInt32(MemoryLayout<CFString>.size)
check(withUnsafeMutablePointer(to: &uid) { AudioObjectGetPropertyData(clock, &address, 0, nil, &size, $0) }, "Finding a sound device")

check(AudioHardwareCreateAggregateDevice([
  kAudioAggregateDeviceNameKey: "Hifjord capture",
  kAudioAggregateDeviceUIDKey: "Hifjord." + UUID().uuidString,
  kAudioAggregateDeviceIsPrivateKey: true,
  kAudioAggregateDeviceMainSubDeviceKey: uid,
  kAudioAggregateDeviceSubDeviceListKey: [[kAudioSubDeviceUIDKey: uid, kAudioSubDeviceInputChannelsKey: 0]],
  kAudioAggregateDeviceTapListKey: [[kAudioSubTapUIDKey: description.uuid.uuidString, kAudioSubTapDriftCompensationKey: true]],
  kAudioAggregateDeviceTapAutoStartKey: false,
] as CFDictionary, &device), "Opening the capture")

guard let input = AVAudioFormat(streamDescription: &format),
  let output = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: 44100, channels: 2, interleaved: true),
  let converter = AVAudioConverter(from: input, to: output) else { fail("unsupported audio format") }

let queue = DispatchQueue(label: "capture", qos: .userInteractive)
check(AudioDeviceCreateIOProcIDWithBlock(&proc, device, queue) { _, data, _, _, _ in
  guard let source = AVAudioPCMBuffer(pcmFormat: input, bufferListNoCopy: data),
    let target = AVAudioPCMBuffer(pcmFormat: output,
      frameCapacity: AVAudioFrameCount(Double(source.frameLength) * 44100 / input.sampleRate) + 64) else { return }
  var given = false
  converter.convert(to: target, error: nil) { _, status in
    status.pointee = given ? .noDataNow : .haveData
    given = true
    return source
  }
  let bytes = Int(target.frameLength) * 8
  // Writes up to PIPE_BUF (512 bytes) are all or nothing, so left and right never swap.
  guard let samples = target.floatChannelData?[0] else { return }
  samples.withMemoryRebound(to: UInt8.self, capacity: bytes) { start in
    var at = 0
    while at < bytes {
      let count = min(512, bytes - at)
      if write(pipe, start + at, count) != count { return }
      at += count
    }
  }
}, "Starting the capture")
// Fails after 30 seconds while macOS still waits for an answer to its permission question. Stay, so the answer counts.
while AudioDeviceStart(device, proc) != noErr {
  if !alive() { exit(0) }
  sleep(1)
}
FileHandle.standardError.write(Data("Hifjord audio: capturing \(Int(input.sampleRate)) Hz\n".utf8))
// Hifjord starts this again if the sound device disappears.
address.mSelector = kAudioDevicePropertyDeviceIsRunning
var running = UInt32(1)
while alive() && running != 0 {
  sleep(1)
  size = 4
  if AudioObjectGetPropertyData(device, &address, 0, nil, &size, &running) != noErr { running = 0 }
}
AudioDeviceStop(device, proc)
AudioHardwareDestroyAggregateDevice(device)
AudioHardwareDestroyProcessTap(tap)
