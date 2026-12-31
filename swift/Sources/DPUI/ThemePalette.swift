import SwiftUI
#if os(macOS)
import AppKit
#else
import UIKit
#endif

/// The system colors the Auto palette follows, named once for both platforms.
private enum SystemColor {
    #if os(macOS)
    static let background = Color(NSColor.textBackgroundColor)
    static let text = Color(NSColor.textColor)
    static let secondaryText = Color(NSColor.secondaryLabelColor)
    static let chrome = Color(NSColor.controlBackgroundColor)
    #else
    static let background = Color(UIColor.systemBackground)
    static let text = Color(UIColor.label)
    static let secondaryText = Color(UIColor.secondaryLabel)
    static let chrome = Color(UIColor.secondarySystemBackground)
    #endif
}

/// The seven reading palettes both apps offer. Each app keeps its own theme
/// type (DataPoints' ArticleTheme adds reader CSS; Composer's AppTheme adds
/// surface roles) and takes its colors from here, so the palettes can't
/// drift. Raw values match both apps' persisted settings.
public enum ThemePalette: String, CaseIterable, Identifiable, Sendable {
    case auto
    case manuscript
    case noir
    case ember
    case forest
    case ocean
    case midnight

    public var id: String { rawValue }

    public var label: String {
        switch self {
        case .auto: return "Auto"
        case .manuscript: return "Manuscript"
        case .noir: return "Noir"
        case .ember: return "Ember"
        case .forest: return "Forest"
        case .ocean: return "Ocean"
        case .midnight: return "Midnight"
        }
    }

    public var description: String {
        switch self {
        case .auto: return "Follows system appearance"
        case .manuscript: return "Warm cream with rich brown ink"
        case .noir: return "High contrast black and white"
        case .ember: return "Deep charcoal with warm orange accents"
        case .forest: return "Soft sage with deep green tones"
        case .ocean: return "Cool slate with teal highlights"
        case .midnight: return "Deep navy with golden accents"
        }
    }

    /// The appearance the palette is drawn for; nil follows the system.
    public var colorScheme: ColorScheme? {
        switch self {
        case .auto: return nil
        case .manuscript, .forest, .ocean: return .light
        case .noir, .ember, .midnight: return .dark
        }
    }

    public var backgroundColor: Color {
        switch self {
        case .auto: return SystemColor.background
        case .manuscript: return Color(red: 0.973, green: 0.957, blue: 0.914)
        case .noir: return .black
        case .ember: return Color(red: 0.110, green: 0.098, blue: 0.090)
        case .forest: return Color(red: 0.941, green: 0.957, blue: 0.945)
        case .ocean: return Color(red: 0.957, green: 0.969, blue: 0.980)
        case .midnight: return Color(red: 0.047, green: 0.071, blue: 0.133)
        }
    }

    public var textColor: Color {
        switch self {
        case .auto: return SystemColor.text
        case .manuscript: return Color(red: 0.173, green: 0.141, blue: 0.086)
        case .noir: return .white
        case .ember: return Color(red: 0.980, green: 0.961, blue: 0.941)
        case .forest: return Color(red: 0.102, green: 0.180, blue: 0.102)
        case .ocean: return Color(red: 0.059, green: 0.090, blue: 0.165)
        case .midnight: return Color(red: 0.886, green: 0.910, blue: 0.941)
        }
    }

    public var secondaryTextColor: Color {
        switch self {
        case .auto: return SystemColor.secondaryText
        case .manuscript: return Color(red: 0.361, green: 0.314, blue: 0.251)
        case .noir: return Color(red: 0.533, green: 0.533, blue: 0.533)
        case .ember: return Color(red: 0.659, green: 0.635, blue: 0.620)
        case .forest: return Color(red: 0.290, green: 0.373, blue: 0.290)
        case .ocean: return Color(red: 0.278, green: 0.333, blue: 0.416)
        case .midnight: return Color(red: 0.580, green: 0.639, blue: 0.722)
        }
    }

    public var accentColor: Color {
        switch self {
        case .auto: return .accentColor
        case .manuscript: return Color(red: 0.545, green: 0.251, blue: 0.0)
        case .noir: return .white
        case .ember: return Color(red: 0.976, green: 0.451, blue: 0.086)
        case .forest: return Color(red: 0.176, green: 0.416, blue: 0.310)
        case .ocean: return Color(red: 0.031, green: 0.569, blue: 0.698)
        case .midnight: return Color(red: 0.984, green: 0.749, blue: 0.141)
        }
    }

    /// Subtly distinct from `backgroundColor`, for bars and title strips so
    /// they read as chrome rather than body.
    public var chromeBackground: Color {
        switch self {
        case .auto: return SystemColor.chrome
        case .manuscript: return Color(red: 0.937, green: 0.918, blue: 0.871)
        case .noir: return Color(red: 0.094, green: 0.094, blue: 0.094)
        case .ember: return Color(red: 0.149, green: 0.133, blue: 0.122)
        case .forest: return Color(red: 0.902, green: 0.925, blue: 0.910)
        case .ocean: return Color(red: 0.918, green: 0.937, blue: 0.957)
        case .midnight: return Color(red: 0.071, green: 0.098, blue: 0.169)
        }
    }
}
