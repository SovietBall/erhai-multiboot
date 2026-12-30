// SPDX-License-Identifier: BSD-2-Clause-Patent
// Generates a clean 1024x1024 PNG icon for SHNGDATA Wizard using CoreGraphics.
import AppKit
import CoreGraphics
import Foundation

guard CommandLine.arguments.count == 2 else {
    fputs("Usage: make_icon <out.png>\n", stderr)
    exit(2)
}

let size = 1024
let cs = CGColorSpaceCreateDeviceRGB()
guard let ctx = CGContext(data: nil, width: size, height: size, bitsPerComponent: 8, bytesPerRow: 0,
                          space: cs, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else {
    exit(1)
}

// Rounded squircle background with deep slate gradient
let rect = CGRect(x: 64, y: 64, width: 896, height: 896)
let path = CGPath(roundedRect: rect, cornerWidth: 200, cornerHeight: 200, transform: nil)
ctx.saveGState()
ctx.addPath(path)
ctx.clip()

let colors = [
    CGColor(red: 0.08, green: 0.10, blue: 0.15, alpha: 1.0),
    CGColor(red: 0.04, green: 0.05, blue: 0.08, alpha: 1.0),
] as CFArray
if let grad = CGGradient(colorsSpace: cs, colors: colors, locations: [0, 1]) {
    ctx.drawLinearGradient(grad, start: CGPoint(x: 512, y: 960), end: CGPoint(x: 512, y: 64), options: [])
}
ctx.restoreGState()

// Subtle border
ctx.addPath(path)
ctx.setStrokeColor(CGColor(red: 0.55, green: 0.72, blue: 1.0, alpha: 0.35))
ctx.setLineWidth(14)
ctx.strokePath()

// Partition bar inside icon (blue APFS + amber tail + emerald free)
let barY: CGFloat = 310
let barH: CGFloat = 120
func drawSeg(_ x: CGFloat, _ w: CGFloat, _ r: CGFloat, _ g: CGFloat, _ b: CGFloat) {
    let p = CGPath(roundedRect: CGRect(x: x, y: barY, width: w, height: barH), cornerWidth: 24, cornerHeight: 24, transform: nil)
    ctx.addPath(p)
    ctx.setFillColor(CGColor(red: r, green: g, blue: b, alpha: 1.0))
    ctx.fillPath()
}
drawSeg(176, 360, 0.38, 0.62, 1.0)
drawSeg(556, 150, 0.96, 0.72, 0.44)
drawSeg(726, 122, 0.35, 0.80, 0.55)

// Bidirectional resize arrows above the bar
ctx.setStrokeColor(CGColor(red: 0.95, green: 0.96, blue: 0.98, alpha: 0.95))
ctx.setLineWidth(38)
ctx.setLineCap(.round)
ctx.setLineJoin(.round)

let arrowY: CGFloat = 620
ctx.move(to: CGPoint(x: 260, y: arrowY))
ctx.addLine(to: CGPoint(x: 764, y: arrowY))
// Left arrowhead
ctx.move(to: CGPoint(x: 345, y: arrowY + 85))
ctx.addLine(to: CGPoint(x: 255, y: arrowY))
ctx.addLine(to: CGPoint(x: 345, y: arrowY - 85))
// Right arrowhead
ctx.move(to: CGPoint(x: 679, y: arrowY + 85))
ctx.addLine(to: CGPoint(x: 769, y: arrowY))
ctx.addLine(to: CGPoint(x: 679, y: arrowY - 85))
ctx.strokePath()

guard let cgImg = ctx.makeImage() else { exit(1) }
let rep = NSBitmapImageRep(cgImage: cgImg)
guard let png = rep.representation(using: .png, properties: [:]) else { exit(1) }
try png.write(to: URL(fileURLWithPath: CommandLine.arguments[1]))
