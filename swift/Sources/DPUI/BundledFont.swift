import CoreText
import Foundation

// The faces macOS and iOS don't ship, bundled with DPUI so both apps
// offer the same ones (docs/BLUESKY.md, item 14). The type themes
// (TypeTheme.swift) draw on them: Libre Franklin and Schibsted Grotesk for
// headlines, Newsreader and Literata for article text. All are free under
// the SIL Open Font License; the licence files sit beside the fonts.
//
// The app registers them once at launch with `BundledFont.registerAll()`.
// That makes them usable by name in AppKit and SwiftUI. A WKWebView renders
// in another process, which can't see fonts registered here, so HTML gets
// them through `fontFaceCSS(for:)`.

public enum BundledFont: String, CaseIterable, Sendable {
    case ebGaramond
    case courierPrime
    case libreFranklin
    case newsreader
    case schibstedGrotesk
    case literata

    /// The family name AppKit, SwiftUI and CSS know it by.
    public var family: String {
        switch self {
        case .ebGaramond: return "EB Garamond"
        case .courierPrime: return "Courier Prime"
        case .libreFranklin: return "Libre Franklin"
        case .newsreader: return "Newsreader"
        case .schibstedGrotesk: return "Schibsted Grotesk"
        case .literata: return "Literata"
        }
    }

    /// A CSS font-family list: the face, then system faces close to it.
    public var cssFontFamily: String {
        switch self {
        case .ebGaramond: return "'EB Garamond', 'Iowan Old Style', Georgia, serif"
        case .courierPrime: return "'Courier Prime', 'Courier New', Courier, monospace"
        case .libreFranklin: return "'Libre Franklin', 'Helvetica Neue', -apple-system, sans-serif"
        case .newsreader: return "Newsreader, 'New York', 'Iowan Old Style', Georgia, serif"
        case .schibstedGrotesk: return "'Schibsted Grotesk', 'Helvetica Neue', -apple-system, sans-serif"
        case .literata: return "Literata, Charter, Georgia, serif"
        }
    }

    struct Face {
        let file: String
        let italic: Bool
        /// A single weight, or a range for a variable font.
        let weight: String
    }

    var faces: [Face] {
        switch self {
        case .ebGaramond:
            return [
                Face(file: "EBGaramond-VF.ttf", italic: false, weight: "400 800"),
                Face(file: "EBGaramond-Italic-VF.ttf", italic: true, weight: "400 800"),
            ]
        case .courierPrime:
            return [
                Face(file: "CourierPrime-Regular.ttf", italic: false, weight: "400"),
                Face(file: "CourierPrime-Bold.ttf", italic: false, weight: "700"),
                Face(file: "CourierPrime-Italic.ttf", italic: true, weight: "400"),
                Face(file: "CourierPrime-BoldItalic.ttf", italic: true, weight: "700"),
            ]
        case .libreFranklin:
            return [
                Face(file: "LibreFranklin-VF.ttf", italic: false, weight: "100 900"),
                Face(file: "LibreFranklin-Italic-VF.ttf", italic: true, weight: "100 900"),
            ]
        case .newsreader:
            return [
                Face(file: "Newsreader-VF.ttf", italic: false, weight: "200 800"),
                Face(file: "Newsreader-Italic-VF.ttf", italic: true, weight: "200 800"),
            ]
        case .schibstedGrotesk:
            return [
                Face(file: "SchibstedGrotesk-VF.ttf", italic: false, weight: "400 900"),
                Face(file: "SchibstedGrotesk-Italic-VF.ttf", italic: true, weight: "400 900"),
            ]
        case .literata:
            return [
                Face(file: "Literata-VF.ttf", italic: false, weight: "200 900"),
                Face(file: "Literata-Italic-VF.ttf", italic: true, weight: "200 900"),
            ]
        }
    }

    /// The font files, or empty when the fonts folder can't be found.
    var fileURLs: [URL] {
        guard let dir = BundledFont.fontsDirectory else { return [] }
        return faces.map { dir.appendingPathComponent($0.file) }
    }

    // MARK: Registration

    private static let registration: Bool = {
        let urls = allCases.flatMap(\.fileURLs)
        guard !urls.isEmpty else { return false }
        var ok = true
        for url in urls {
            var error: Unmanaged<CFError>?
            if !CTFontManagerRegisterFontsForURL(url as CFURL, .process, &error) {
                // Already registered counts as success.
                let code = error.map { CFErrorGetCode($0.takeRetainedValue()) } ?? 0
                if code != CTFontManagerError.alreadyRegistered.rawValue { ok = false }
            }
        }
        return ok
    }()

    /// Registers every bundled face for this process. Safe to call more
    /// than once. False when a font couldn't be found or registered; the
    /// app then falls back to the faces in `cssFontFamily`.
    @discardableResult
    public static func registerAll() -> Bool { registration }

    /// The bundled face a family name or CSS list starts with, if any.
    public static func named(_ familyOrCSS: String) -> BundledFont? {
        allCases.first { familyOrCSS.contains($0.family) }
    }

    // MARK: HTML

    private static let cssLock = NSLock()
    nonisolated(unsafe) private static var cssCache: [BundledFont: String] = [:]

    /// `@font-face` rules for the bundled faces a CSS font-family list
    /// names, with the fonts inlined, so a WKWebView can draw them. Empty
    /// when the list names none, or the files are missing.
    public static func fontFaceCSS(for cssFontFamily: String) -> String {
        allCases
            .filter { cssFontFamily.contains($0.family) }
            .map(\.fontFaceCSS)
            .joined(separator: "\n")
    }

    var fontFaceCSS: String {
        BundledFont.cssLock.lock()
        defer { BundledFont.cssLock.unlock() }
        if let cached = BundledFont.cssCache[self] { return cached }
        guard let dir = BundledFont.fontsDirectory else { return "" }
        let rules = faces.compactMap { face -> String? in
            guard let data = try? Data(contentsOf: dir.appendingPathComponent(face.file)) else { return nil }
            return """
            @font-face {
                font-family: '\(family)';
                src: url(data:font/ttf;base64,\(data.base64EncodedString())) format('truetype');
                font-style: \(face.italic ? "italic" : "normal");
                font-weight: \(face.weight);
            }
            """
        }
        let css = rules.joined(separator: "\n")
        BundledFont.cssCache[self] = css
        return css
    }

    // MARK: Finding the fonts

    /// DPUI's resource bundle holds a Fonts folder. SwiftPM puts the bundle
    /// beside the binary (and beside an .xctest bundle in tests); the Mac
    /// build tool copies it into the app's Contents/Resources. Found by
    /// looking rather than through `Bundle.module`, which stops the app when
    /// the bundle is missing.
    static let fontsDirectory: URL? = {
        var places: [URL] = []
        if let resources = Bundle.main.resourceURL { places.append(resources) }
        places.append(Bundle.main.bundleURL)
        if let executable = Bundle.main.executableURL {
            places.append(executable.deletingLastPathComponent())
        }
        let own = Bundle(for: BundleToken.self).bundleURL
        places += [own, own.deletingLastPathComponent()]
        places += Bundle.allBundles.map { $0.bundleURL.deletingLastPathComponent() }

        let files = FileManager.default
        for place in places {
            guard let names = try? files.contentsOfDirectory(atPath: place.path) else { continue }
            for name in names.sorted() where name.hasSuffix("_DPUI.bundle") {
                let bundle = place.appendingPathComponent(name)
                for sub in ["Fonts", "Contents/Resources/Fonts"] {
                    let fonts = bundle.appendingPathComponent(sub)
                    if files.fileExists(atPath: fonts.appendingPathComponent("EBGaramond-VF.ttf").path) {
                        return fonts
                    }
                }
            }
        }
        return nil
    }()
}

private final class BundleToken {}
