import AppKit

guard let image = NSImage(contentsOfFile: "Brand/mark.svg"),
  let data = image.tiffRepresentation,
  let bitmap = NSBitmapImageRep(data: data),
  let png = bitmap.representation(using: .png, properties: [:])
else { exit(1) }
try png.write(to: URL(fileURLWithPath: "Mac/.build/mark.png"))

func chunk(_ type: String, _ payload: Data) -> Data {
  var length = UInt32(payload.count + 8).bigEndian
  return Data(type.utf8) + withUnsafeBytes(of: &length) { Data($0) } + payload
}
var chunks = Data()
for (size, kind) in [
  (16, "icp4"), (32, "icp5"), (64, "icp6"), (128, "ic07"), (256, "ic08"), (512, "ic09"),
] {
  let rep = NSBitmapImageRep(
    bitmapDataPlanes: nil, pixelsWide: size, pixelsHigh: size, bitsPerSample: 8, samplesPerPixel: 4,
    hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
  NSGraphicsContext.saveGraphicsState()
  NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
  image.draw(in: NSRect(x: 0, y: 0, width: size, height: size))
  NSGraphicsContext.restoreGraphicsState()
  chunks.append(chunk(kind, rep.representation(using: .png, properties: [:])!))
}
try chunk("icns", chunks).write(
  to: URL(fileURLWithPath: "Mac/.build/Hifjord.app/Contents/Resources/Hifjord.icns"))
