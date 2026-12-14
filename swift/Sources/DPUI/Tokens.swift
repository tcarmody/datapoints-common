import SwiftUI

// Tokens shared by DataPoints and Composer. Change a value here, tag a
// release, and bump the tag in both apps' Package.swift.

/// The spacing scale. Use these rather than literal paddings.
public enum Spacing {
    public static let tight: CGFloat = 2
    public static let xsmall: CGFloat = 4
    public static let small: CGFloat = 8
    public static let medium: CGFloat = 12
    public static let large: CGFloat = 16
    public static let xlarge: CGFloat = 20
    public static let xxlarge: CGFloat = 24
    public static let xxxlarge: CGFloat = 32
}

/// Semantic tones for badges, verdicts and banners. Views ask for a tone
/// rather than naming a color, because the wash behind one has to be tuned
/// per appearance: a wash that reads as a soft tint on white all but
/// disappears against a dark palette like Noir or Midnight.
public enum StatusTone: Sendable {
    case positive
    case caution
    case negative
    case neutral

    /// Full-strength color for glyphs and text.
    public var accent: Color {
        switch self {
        case .positive: return .green
        case .caution: return .orange
        case .negative: return .red
        case .neutral: return .secondary
        }
    }

    /// Background wash behind a badge or banner.
    public func fill(_ scheme: ColorScheme) -> Color {
        accent.opacity(scheme == .dark ? 0.30 : 0.18)
    }

    /// Hairline around a card or row.
    public func border(_ scheme: ColorScheme) -> Color {
        accent.opacity(scheme == .dark ? 0.55 : 0.38)
    }
}

/// How much each list row shows. Raw values are persisted by both apps.
public enum ListDensity: String, Codable, CaseIterable, Identifiable, Sendable {
    case compact
    case comfortable
    case spacious

    public var id: String { rawValue }

    public var label: String {
        switch self {
        case .compact: return "Compact"
        case .comfortable: return "Comfortable"
        case .spacious: return "Spacious"
        }
    }

    public var verticalPadding: CGFloat {
        switch self {
        case .compact: return Spacing.xsmall
        case .comfortable: return Spacing.small
        case .spacious: return Spacing.medium
        }
    }

    public var showSummaryPreview: Bool {
        self != .compact
    }
}
