import AppKit

// Draw the cable, handset and confirmation mark at each Finder icon size.
let dir = URL(fileURLWithPath: CommandLine.arguments[1])
for points in [16, 32, 128, 256, 512] {
    for scale in [1,2] {
        let pixels = points * scale
        let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: pixels, pixelsHigh: pixels,
            bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
            colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: bitmap)
        let transform = NSAffineTransform()
        transform.scale(by: CGFloat(pixels) / 512)
        transform.concat()
        let bg = NSBezierPath(roundedRect: NSRect(x: 39, y: 39, width: 434, height: 434), xRadius: 99, yRadius: 99)
        NSGradient(starting: NSColor(srgbRed: 0.02, green: 0.23, blue: 0.70, alpha: 1),
                   ending: NSColor(srgbRed: 0.05, green: 0.80, blue: 0.74, alpha: 1))!
            .draw(in: bg, angle: 65)
        NSColor.white.setStroke()
        NSColor.white.setFill()
        let phone = NSBezierPath(roundedRect: NSRect(x: 159, y: 111, width: 194, height: 298),
                                 xRadius: 36, yRadius: 36)
        phone.lineWidth = 20
        phone.stroke()
        NSBezierPath(roundedRect: NSRect(x: 226,y: 369,width: 60,height: 15), xRadius: 8,yRadius: 8).fill()
        NSBezierPath(roundedRect: NSRect(x: 230,y: 74,width: 52,height: 31), xRadius: 8,yRadius: 8).fill()
        NSBezierPath(rect: NSRect(x: 246,y: 39,width: 20,height: 41)).fill()
        let check = NSBezierPath()
        check.lineCapStyle = .round
        check.lineJoinStyle = .round
        check.lineWidth = 24
        check.move(to: NSPoint(x: 207, y: 258))
        check.line(to: NSPoint(x: 242, y: 223))
        check.line(to: NSPoint(x: 307, y: 293))
        check.stroke()
        NSGraphicsContext.restoreGraphicsState()
        let name = "icon_\(points)x\(points)" + (scale == 2 ? "@2x" : "") + ".png"
        try bitmap.representation(using: .png, properties: [:])!.write(to: dir.appendingPathComponent(name))
    }
}
