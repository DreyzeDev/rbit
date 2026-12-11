import SwiftUI
import UIKit

// Design tokens from the Figma file "rbit — iPhone app concept", sections v7 and v8
// (variable collections "rbit v4 Dark" / "rbit v4 Light"). Figma uses Inter because
// SF Pro can't be loaded there; on the device we use the system font with the same
// sizes and weights.

extension UIColor {
    convenience init(rgb: UInt32, alpha: CGFloat = 1) {
        self.init(
            red: CGFloat((rgb >> 16) & 0xFF) / 255,
            green: CGFloat((rgb >> 8) & 0xFF) / 255,
            blue: CGFloat(rgb & 0xFF) / 255,
            alpha: alpha
        )
    }

    static func rbit(dark: UInt32, light: UInt32, darkAlpha: CGFloat = 1, lightAlpha: CGFloat = 1) -> UIColor {
        UIColor { traits in
            traits.userInterfaceStyle == .light
                ? UIColor(rgb: light, alpha: lightAlpha)
                : UIColor(rgb: dark, alpha: darkAlpha)
        }
    }
}

extension Color {
    init(rgb: UInt32, opacity: Double = 1) {
        self.init(uiColor: UIColor(rgb: rgb, alpha: CGFloat(opacity)))
    }
}

enum RB {
    // Surfaces
    static let bg = Color(uiColor: .rbit(dark: 0x0A0A0C, light: 0xF6F5F2))
    static let raised = Color(uiColor: .rbit(dark: 0x131316, light: 0xFFFFFF))
    static let fill = Color(uiColor: .rbit(dark: 0x1B1B20, light: 0xEEEDEA))
    static let fill2 = Color(uiColor: .rbit(dark: 0x26262C, light: 0xE4E3DF))

    // Text
    static let text = Color(uiColor: .rbit(dark: 0xF5F5F7, light: 0x121214))
    static let text2 = Color(uiColor: .rbit(dark: 0x9B9BA4, light: 0x6E6E76))
    static let text3 = Color(uiColor: .rbit(dark: 0x5C5C65, light: 0xA4A4AC))

    // Status colour is the only colour in the UI.
    static let accent = Color(uiColor: .rbit(dark: 0xF4B183, light: 0xD2733A))
    static let accentSoft = Color(uiColor: .rbit(dark: 0xF4B183, light: 0xD2733A, darkAlpha: 0.12, lightAlpha: 0.10))
    static let green = Color(uiColor: .rbit(dark: 0x6DD58C, light: 0x2E9C59))
    static let red = Color(uiColor: .rbit(dark: 0xF07167, light: 0xD64541))

    // Lines
    static let hairline = Color(uiColor: .rbit(dark: 0xFFFFFF, light: 0x000000, darkAlpha: 0.07, lightAlpha: 0.07))
    static let hairlineStrong = Color(uiColor: .rbit(dark: 0xFFFFFF, light: 0x000000, darkAlpha: 0.12, lightAlpha: 0.12))

    // Primary button: a pill in the text colour with the background colour on top.
    static let primary = text
    static let onPrimary = bg

    // Lock screen / Dynamic Island (v8): system-strength status colours on a dark glass.
    static let laWaiting = Color(rgb: 0xFF9F0A)
    static let laRunning = Color(rgb: 0xF4B183)
    static let laDone = Color(rgb: 0x30D158)
    static let laFailed = Color(rgb: 0xFF453A)

    // Spacing scale 4/8/12/16/24/32, text edge 32 on large titles.
    static let edge: CGFloat = 20
    static let titleEdge: CGFloat = 32
}

extension Font {
    static let rbLargeTitle = Font.system(size: 34, weight: .semibold)
    static let rbTitle = Font.system(size: 22, weight: .semibold)
    static let rbHeadline = Font.system(size: 17, weight: .semibold)
    static let rbBody = Font.system(size: 16, weight: .regular)
    static let rbBodyLarge = Font.system(size: 17, weight: .regular)
    static let rbSubhead = Font.system(size: 15, weight: .medium)
    static let rbCallout = Font.system(size: 15, weight: .regular)
    static let rbFootnote = Font.system(size: 13, weight: .regular)
    static let rbFootnoteMedium = Font.system(size: 13, weight: .medium)
    static let rbCaption = Font.system(size: 11, weight: .semibold)
    static let rbMono = Font.system(size: 14, weight: .regular, design: .monospaced)
    static let rbMonoSmall = Font.system(size: 12, weight: .regular, design: .monospaced)
}
