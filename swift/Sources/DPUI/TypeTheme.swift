import SwiftUI

/// A named pairing of a headline face and an article-text face. Reader
/// offers these in its appearance settings; Front Page is the default.
/// Labels, summaries and controls keep the system font in every theme.
///
/// Distinct from `ThemePalette`, which is colour: the two are chosen
/// independently. Raw values are what the apps persist; the web app uses
/// the same ones (`web/src/lib/type-themes.ts` in macreader).
public enum TypeTheme: String, CaseIterable, Identifiable, Sendable {
    /// Libre Franklin extra bold over Newsreader.
    case frontPage = "front_page"
    /// Schibsted Grotesk semibold over Literata.
    case bulletin
    /// Schibsted Grotesk extra bold over Charter.
    case wire
    /// New York for headlines and text: the system pair, nothing bundled.
    case standard
    /// San Francisco heavy over Avenir: all sans, nothing bundled.
    case metro
    /// EB Garamond throughout.
    case paperback

    public static let `default`: TypeTheme = .frontPage

    public var id: String { rawValue }

    public var label: String {
        switch self {
        case .frontPage: return "Front Page"
        case .bulletin: return "Bulletin"
        case .wire: return "Wire"
        case .standard: return "Standard"
        case .metro: return "Metro"
        case .paperback: return "Paperback"
        }
    }

    public var description: String {
        switch self {
        case .frontPage: return "Libre Franklin headlines, Newsreader text"
        case .bulletin: return "Quieter Schibsted Grotesk headlines, Literata text"
        case .wire: return "Bold Schibsted Grotesk headlines, Charter text"
        case .standard: return "New York headlines and text, as the system sets them"
        case .metro: return "Heavy San Francisco headlines, Avenir text"
        case .paperback: return "EB Garamond headlines and text"
        }
    }

    // MARK: Faces

    /// The bundled face headlines use, or nil for a system face
    /// (`headlineDesign` says which).
    public var headlineFace: BundledFont? {
        switch self {
        case .frontPage: return .libreFranklin
        case .bulletin, .wire: return .schibstedGrotesk
        case .standard, .metro: return nil
        case .paperback: return .ebGaramond
        }
    }

    /// The system design headlines use when `headlineFace` is nil: New York
    /// for Standard, San Francisco for Metro.
    public var headlineDesign: Font.Design {
        self == .standard ? .serif : .default
    }

    /// The bundled face article text uses, or nil for a face the system
    /// ships (Charter, New York, Avenir).
    public var textFace: BundledFont? {
        switch self {
        case .frontPage: return .newsreader
        case .bulletin: return .literata
        case .wire, .standard, .metro: return nil
        case .paperback: return .ebGaramond
        }
    }

    /// Headline weight for an unread article, as a CSS number.
    public var headlineCSSWeight: Int {
        switch self {
        case .frontPage, .wire, .metro: return 800
        case .bulletin, .paperback: return 600
        case .standard: return 700
        }
    }

    /// Headline weight once the article is read.
    public var readHeadlineCSSWeight: Int {
        switch self {
        case .frontPage, .wire, .metro: return 600
        case .bulletin, .paperback, .standard: return 400
        }
    }

    public var headlineWeight: Font.Weight { TypeTheme.weight(headlineCSSWeight) }
    public var readHeadlineWeight: Font.Weight { TypeTheme.weight(readHeadlineCSSWeight) }

    /// Serif faces read smaller than the grotesques at the same point size.
    /// Multiply a headline's size by this so the themes look the same size.
    public var headlineScale: CGFloat {
        switch self {
        case .paperback: return 1.16
        case .standard: return 1.03
        default: return 1
        }
    }

    /// The same for article text, against the system serif.
    public var textScale: CGFloat {
        switch self {
        case .frontPage: return 1.08
        case .paperback: return 1.14
        default: return 1
        }
    }

    // MARK: SwiftUI

    /// A headline font at `size` points (before `headlineScale`).
    public func headlineFont(size: CGFloat, read: Bool = false) -> Font {
        let weight = read ? readHeadlineWeight : headlineWeight
        let scaled = size * headlineScale
        if let face = headlineFace {
            // Bundled faces are variable: ask by family and weight, never
            // by a PostScript name (Libre Franklin's default instance is Thin).
            return Font.custom(face.family, size: scaled).weight(weight)
        }
        return Font.system(size: scaled, weight: weight, design: headlineDesign)
    }

    // MARK: CSS (the reader's web view)

    public var headlineCSSFontFamily: String {
        if let face = headlineFace { return face.cssFontFamily }
        return self == .metro ? TypeTheme.systemSansCSS : TypeTheme.systemSerifCSS
    }

    public var textCSSFontFamily: String {
        if let face = textFace { return face.cssFontFamily }
        switch self {
        case .wire: return "Charter, 'Bitstream Charter', Georgia, serif"
        case .metro: return "'Avenir Next', Avenir, -apple-system, 'Helvetica Neue', sans-serif"
        default: return TypeTheme.systemSerifCSS
        }
    }

    /// `@font-face` rules for the bundled faces this theme uses, for a
    /// WKWebView. Empty for Standard and Metro, which bundle nothing.
    public var fontFaceCSS: String {
        var seen: [BundledFont] = []
        for face in [headlineFace, textFace].compactMap({ $0 }) where !seen.contains(face) {
            seen.append(face)
        }
        return seen.map { BundledFont.fontFaceCSS(for: $0.cssFontFamily) }.joined(separator: "\n")
    }

    static let systemSansCSS = "-apple-system, BlinkMacSystemFont, 'Helvetica Neue', sans-serif"
    static let systemSerifCSS = "ui-serif, 'New York', 'Iowan Old Style', Georgia, serif"

    static func weight(_ css: Int) -> Font.Weight {
        switch css {
        case ..<350: return .light
        case ..<450: return .regular
        case ..<550: return .medium
        case ..<650: return .semibold
        case ..<750: return .bold
        case ..<850: return .heavy
        default: return .black
        }
    }
}
