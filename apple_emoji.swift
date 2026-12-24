import AppKit
import Foundation

// Render a single grapheme inside this process. No font files are exported.
let bytes = FileHandle.standardInput.readDataToEndOfFile()
guard let value = String(data: bytes, encoding: .utf8), value.count == 1,
      let font = NSFont(name: "AppleColorEmoji", size: 128),
      font.familyName == "Apple Color Emoji",
      let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: 224,
          pixelsHigh: 224, bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true,
          isPlanar: false, colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0),
      let context = NSGraphicsContext(bitmapImageRep: bitmap) else { exit(1) }

NSGraphicsContext.saveGraphicsState()
NSGraphicsContext.current = context
context.cgContext.clear(CGRect(x: 0, y: 0, width: 224, height: 224))
let text = NSAttributedString(string: value, attributes: [.font: font])
let size = text.size()
text.draw(at: NSPoint(x: (224 - size.width)/2, y: (224 - size.height)/2))
NSGraphicsContext.restoreGraphicsState()
guard let png = bitmap.representation(using: .png, properties: [:]) else { exit(2) }
FileHandle.standardOutput.write(png)
