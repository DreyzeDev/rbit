import SwiftUI

/// Bit, the rbit mascot, drawn from the same 30 × 22 pixel grid as `rbit/mascot.py`,
/// as flat squares (the "Bit v5" look from Figma). The grid code is a direct port
/// so the terminal and the phone always show the same character.
enum BitEmotion: String, CaseIterable, Codable, Hashable {
    case idle, hello, thinking, working, success, error, surprised, confused, sleepy
}

struct BitGrid {
    static let width = 30
    static let height = 22
    static let ox = 5
    static let oy = 6

    private(set) var cells: [[Character]]

    init() {
        cells = Array(repeating: Array(repeating: ".", count: BitGrid.width), count: BitGrid.height)
    }

    func at(_ x: Int, _ y: Int) -> Character {
        guard x >= 0, x < BitGrid.width, y >= 0, y < BitGrid.height else { return "." }
        return cells[y][x]
    }

    mutating func put(_ x: Int, _ y: Int, _ c: Character) {
        guard x >= 0, x < BitGrid.width, y >= 0, y < BitGrid.height else { return }
        cells[y][x] = c
    }

    mutating func box(_ x: Int, _ y: Int, _ w: Int, _ h: Int, _ c: Character) {
        for yy in y..<(y + h) {
            for xx in x..<(x + w) {
                put(xx, yy, c)
            }
        }
    }

    mutating func sprite(_ x: Int, _ y: Int, _ rows: [String], _ c: Character) {
        for (dy, row) in rows.enumerated() {
            for (dx, ch) in row.enumerated() where ch != "." {
                put(x + dx, y + dy, c)
            }
        }
    }

    // MARK: body

    private static let bodyRows: [Int: (Int, Int)] = [
        0: (4, 11), 1: (3, 12), 2: (2, 13), 3: (2, 13), 4: (2, 13), 5: (2, 13),
        6: (2, 13), 7: (2, 13), 8: (2, 13), 9: (3, 12), 10: (4, 11),
    ]

    enum Arms { case down, up, type }

    mutating func body(arms: Arms = .down, bob: Int = 0, hello: Bool = false) {
        let ox = BitGrid.ox
        let oy = BitGrid.oy + bob
        box(ox + 7, oy - 2, 2, 2, "D")
        box(ox + 7, oy - 4, 2, 2, "Y")
        put(ox + 7, oy - 4, "W")
        for (y, range) in BitGrid.bodyRows {
            for x in range.0...range.1 {
                put(ox + x, oy + y, "O")
            }
        }
        for x in 4..<9 { put(ox + x, oy, "L") }
        for x in 3..<6 { put(ox + x, oy + 1, "L") }
        for y in 2..<5 { put(ox + 2, oy + y, "L") }
        for y in 3..<9 { put(ox + 13, oy + y, "D") }
        for x in 4..<12 { put(ox + x, oy + 10, "D") }
        put(ox + 11, oy + 9, "D")
        put(ox + 12, oy + 9, "D")
        put(ox + 12, oy + 2, "D")
        put(ox + 12, oy + 1, "D")
        box(ox + 4, oy + 11, 3, 2, "S")
        box(ox + 9, oy + 11, 3, 2, "S")
        put(ox + 4, oy + 11, "D")
        put(ox + 9, oy + 11, "D")
        switch arms {
        case .down:
            box(ox, oy + 5, 2, 3, "D")
            box(ox + 14, oy + 5, 2, 3, "D")
            put(ox, oy + 5, "O")
            put(ox + 15, oy + 5, "O")
        case .up:
            box(ox, oy + 1, 2, 3, "D")
            box(ox + 14, oy + 1, 2, 3, "D")
            put(ox, oy + 1, "O")
            put(ox + 15, oy + 1, "O")
            put(ox + 1, oy + 4, "D")
            put(ox + 14, oy + 4, "D")
        case .type:
            box(ox, oy + 7, 3, 2, "D")
            box(ox + 13, oy + 7, 3, 2, "D")
        }
        if hello {
            box(ox + 14, oy + 5, 2, 3, "O")
            box(ox + 14, oy + 1, 2, 4, "D")
            put(ox + 14, oy + 1, "O")
            put(ox + 15, oy + 1, "L")
            put(ox + 13, oy + 4, "D")
        }
    }

    // MARK: face (body-local coordinates)

    typealias Face = [Character: [(Int, Int)]]

    mutating func face(_ parts: Face, bob: Int = 0) {
        for (colour, points) in parts {
            for (x, y) in points {
                put(BitGrid.ox + x, BitGrid.oy + bob + y, colour)
            }
        }
    }

    static func rect(_ x: Int, _ y: Int, _ w: Int, _ h: Int) -> [(Int, Int)] {
        var out: [(Int, Int)] = []
        for yy in y..<(y + h) {
            for xx in x..<(x + w) {
                out.append((xx, yy))
            }
        }
        return out
    }

    static func merge(_ parts: Face...) -> Face {
        var out: Face = [:]
        for part in parts {
            for (colour, points) in part {
                out[colour, default: []].append(contentsOf: points)
            }
        }
        return out
    }

    static func eyesOpen(_ dx: Int = 0, _ dy: Int = 0) -> Face {
        ["K": rect(4 + dx, 4 + dy, 2, 3) + rect(10 + dx, 4 + dy, 2, 3),
         "W": [(4 + dx, 4 + dy), (10 + dx, 4 + dy)]]
    }

    static let happyEyes: Face = ["K": [(3, 6), (4, 5), (5, 5), (6, 6), (9, 6), (10, 5), (11, 5), (12, 6)]]
    static let blush: Face = ["P": [(3, 7), (4, 7), (11, 7), (12, 7)]]
    static let mouthNeutral: Face = ["K": [(7, 8), (8, 8)]]
    static let mouthGrin: Face = ["K": rect(6, 8, 4, 1), "P": [(7, 9), (8, 9)]]
    static let mouthFlat: Face = ["K": rect(6, 8, 4, 1)]
    static let mouthWave: Face = ["K": [(6, 8), (7, 8), (8, 9), (9, 9)]]
    static let mouthO: Face = ["K": rect(7, 7, 2, 2)]
    static let mouthTiny: Face = ["K": [(7, 8)]]
    static let mouthSide: Face = ["K": [(9, 8), (10, 8)]]

    // MARK: accessories

    mutating func bubbles(_ n: Int) {
        let ox = BitGrid.ox, oy = BitGrid.oy
        put(ox + 15, oy + 4, "Q")
        box(ox + 16, oy + 2, 2, 2, "Q")
        sprite(ox + 17, oy - 3, [".XXXXXX.", "XXXXXXXX", "XXXXXXXX", ".XXXXXX."], "Q")
        for (index, dx) in [2, 4, 6].enumerated() where index + 1 <= n {
            put(ox + 17 + dx - 1, oy - 2, "M")
        }
    }

    mutating func terminalPanel(blink: Bool) {
        let x = BitGrid.ox + 17, y = BitGrid.oy + 3
        box(x, y, 8, 8, "C")
        for d in 0..<8 {
            put(x + d, y, "M")
            put(x + d, y + 7, "M")
            put(x, y + d, "M")
            put(x + 7, y + d, "M")
        }
        sprite(x + 2, y + 2, ["X..", ".X.", "X.."], "G")
        if blink { box(x + 4, y + 4, 2, 1, "G") }
    }

    mutating func sparkle(_ x: Int, _ y: Int) {
        sprite(x, y, [".X.", "XXX", ".X."], "Y")
    }

    // MARK: emotions

    static func render(_ emotion: BitEmotion, frame: Int = 0) -> BitGrid {
        var g = BitGrid()
        let bounce: Set<BitEmotion> = [.idle, .hello, .success]
        let bob = (frame % 4 == 2 || frame % 4 == 3) && bounce.contains(emotion) ? 1 : 0
        let ox = BitGrid.ox, oy = BitGrid.oy
        switch emotion {
        case .idle:
            g.body(bob: bob)
            let eyes: Face = frame % 8 == 5 ? ["K": rect(4, 6, 2, 1) + rect(10, 6, 2, 1)] : eyesOpen()
            g.face(merge(eyes, mouthNeutral), bob: bob)
        case .hello:
            g.body(bob: bob, hello: true)
            g.face(merge(happyEyes, mouthGrin, blush), bob: bob)
            if frame % 2 == 1 {
                g.put(ox + 17, oy + bob, "Y"); g.put(ox + 18, oy + 1 + bob, "Y"); g.put(ox + 17, oy + 2 + bob, "Y")
            } else {
                g.put(ox + 17, oy + 1 + bob, "Y"); g.put(ox + 18, oy + bob, "Y"); g.put(ox + 18, oy + 2 + bob, "Y")
            }
        case .thinking:
            g.body()
            g.face(merge(eyesOpen(1, -1), mouthSide, ["D": [(3, 2), (4, 2), (5, 2)]]))
            g.bubbles(1 + frame % 3)
        case .working:
            g.body(arms: .type)
            let shift = (frame % 4 == 1 || frame % 4 == 2) ? 1 : 0
            let eyes: Face = ["K": rect(4 + shift, 5, 2, 2) + rect(10 + shift, 5, 2, 2),
                              "W": [(4 + shift, 5), (10 + shift, 5)]]
            let brow: Face = ["D": [(3, 3), (4, 3), (5, 3), (10, 3), (11, 3), (12, 3)]]
            g.face(merge(eyes, brow, mouthFlat))
            g.terminalPanel(blink: frame % 2 == 0)
        case .success:
            g.body(arms: .up, bob: bob)
            g.face(merge(happyEyes, mouthGrin, blush), bob: bob)
            g.sparkle(1, 3 + frame % 2)
            g.sparkle(ox + 17, 2 - frame % 2)
            g.put(3, 12, "R"); g.put(ox + 19, oy + 9, "G"); g.put(2, 9, "B"); g.put(ox + 21, oy + 5, "P")
        case .error:
            g.body()
            let xl = [(3, 4), (5, 4), (4, 5), (3, 6), (5, 6)]
            let xr = [(10, 4), (12, 4), (11, 5), (10, 6), (12, 6)]
            g.face(merge(["K": xl + xr], mouthWave))
            let b = frame % 2
            g.sprite(ox + 17, oy + b, [".X", "XX", "XX"], "B")
            g.put(ox + 17, oy + 1 + b, "W")
        case .surprised:
            let b = frame % 2 == 1 ? -1 : 0
            g.body(bob: b)
            g.face(merge(["K": rect(3, 3, 3, 3) + rect(10, 3, 3, 3), "W": [(3, 3), (10, 3)]],
                         mouthO, ["D": rect(3, 1, 3, 1) + rect(10, 1, 3, 1)]), bob: b)
            g.box(ox + 17, oy + b, 2, 3, "Y")
            g.box(ox + 17, oy + 4 + b, 2, 1, "Y")
        case .confused:
            g.body()
            let brows: Face = ["D": [(3, 3), (4, 3), (5, 3), (10, 2), (11, 2), (12, 3)]]
            g.face(merge(["K": rect(4, 4, 2, 3) + rect(10, 5, 2, 2), "W": [(4, 4), (10, 5)]], mouthWave, brows))
            g.sprite(ox + 17, oy, ["XXX", "..X", ".XX", "...", ".X."], "Y")
        case .sleepy:
            let b = frame % 4 >= 2 ? 1 : 0
            g.body(bob: b)
            g.face(merge(["K": rect(3, 6, 3, 1) + rect(10, 6, 3, 1)], mouthTiny), bob: b)
            g.sprite(ox + 17, oy + 4 + b, ["XXX", "..X", ".X.", "XXX"], "M")
            g.sprite(ox + 20, oy - 2 + b, ["XXXX", "...X", "..X.", ".X..", "XXXX"], "M")
        }
        return g
    }
}

enum BitPalette {
    static func color(_ c: Character, light: Bool) -> Color? {
        if light, let strong = lightParts[c] { return Color(rgb: strong) }
        guard let value = dark[c] else { return nil }
        return Color(rgb: value)
    }

    private static let dark: [Character: UInt32] = [
        "O": 0xFAB283, "L": 0xFFD3B0, "D": 0xD98A5A, "S": 0xB4673C, "K": 0x1B1B1F,
        "W": 0xFFFFFF, "P": 0xF4817F, "R": 0xFF5D73, "Y": 0xFFE27A, "G": 0x7FD88F,
        "B": 0x7CC4FF, "M": 0x9AA3B2, "C": 0x2C2C33, "Q": 0xE8E8EE,
    ]

    private static let lightParts: [Character: UInt32] = [
        "Q": 0xC6CBD8, "C": 0xDFE3EA, "M": 0x6F7787, "Y": 0xE6A800, "G": 0x1A7F37, "B": 0x2A7FD0,
    ]
}

/// Draws one frame of Bit. `crop` limits the drawing to part of the 30 × 22 canvas.
struct BitCanvas: View {
    var emotion: BitEmotion
    var frame: Int = 0
    var crop: CGRect = CGRect(x: 0, y: 0, width: BitGrid.width, height: BitGrid.height)
    @Environment(\.colorScheme) private var scheme

    var body: some View {
        let grid = BitGrid.render(emotion, frame: frame)
        let light = scheme == .light
        Canvas { context, size in
            let unit = min(size.width / crop.width, size.height / crop.height)
            let offsetX = (size.width - unit * crop.width) / 2
            let offsetY = (size.height - unit * crop.height) / 2
            let x0 = Int(crop.minX), y0 = Int(crop.minY)
            for y in y0..<Int(crop.maxY) {
                for x in x0..<Int(crop.maxX) {
                    let c = grid.at(x, y)
                    guard c != ".", let color = BitPalette.color(c, light: light) else { continue }
                    // Overlap by a hair so no seams show between squares.
                    let rect = CGRect(
                        x: offsetX + CGFloat(x - x0) * unit,
                        y: offsetY + CGFloat(y - y0) * unit,
                        width: unit + 0.35,
                        height: unit + 0.35
                    )
                    context.fill(Path(rect), with: .color(color))
                }
            }
        }
        .aspectRatio(crop.width / crop.height, contentMode: .fit)
        .accessibilityHidden(true)
    }
}

/// The whole character, animated when `animated` is true.
struct BitView: View {
    var emotion: BitEmotion
    var animated: Bool = true
    /// Only the body without accessories (bubble, panel, z z z).
    var bodyOnly: Bool = false

    var body: some View {
        let crop = bodyOnly
            ? CGRect(x: 4, y: 1, width: 18, height: 19)
            : CGRect(x: 0, y: 0, width: BitGrid.width, height: BitGrid.height)
        if animated {
            TimelineView(.periodic(from: .now, by: 0.35)) { context in
                let frame = Int(context.date.timeIntervalSinceReferenceDate / 0.35) % 8
                BitCanvas(emotion: emotion, frame: frame, crop: crop)
            }
        } else {
            BitCanvas(emotion: emotion, frame: 0, crop: crop)
        }
    }
}

/// Head-only glyph on a rounded tile ("BitGlyph v5"): avatars 16–48 pt.
struct BitGlyph: View {
    var emotion: BitEmotion = .idle
    var size: CGFloat = 24
    var animated: Bool = false
    var tile: Color = RB.fill2

    private var crop: CGRect { CGRect(x: 5, y: 2, width: 16, height: 15) }

    var body: some View {
        ZStack {
            RoundedRectangle(cornerRadius: size * 0.3, style: .continuous)
                .fill(tile)
            Group {
                if animated {
                    TimelineView(.periodic(from: .now, by: 0.35)) { context in
                        let frame = Int(context.date.timeIntervalSinceReferenceDate / 0.35) % 8
                        BitCanvas(emotion: emotion, frame: frame, crop: crop)
                    }
                } else {
                    BitCanvas(emotion: emotion, frame: 0, crop: crop)
                }
            }
            .padding(size * 0.12)
        }
        .frame(width: size, height: size)
    }
}
