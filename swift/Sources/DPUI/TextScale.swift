import SwiftUI

// The pieces of per-pane text size both apps share. Each app keeps its own
// FontPane list and the object that stores scales; the steps, the
// environment value and the point sizes live here so the two behave alike.

/// The scale steps offered, like a browser's zoom levels: even steps near
/// 100%, wider ones further out.
public enum FontScaleSteps {
    public static let all: [Double] = [0.75, 0.85, 1.0, 1.15, 1.3, 1.5, 1.75, 2.0, 2.5]
    public static let actual: Double = 1.0

    public static var smallest: Double { all.first! }
    public static var largest: Double { all.last! }

    /// The next step above `scale`, or nil at the top.
    public static func larger(than scale: Double) -> Double? {
        all.first { $0 > scale + 0.001 }
    }

    /// The next step below `scale`, or nil at the bottom.
    public static func smaller(than scale: Double) -> Double? {
        all.last { $0 < scale - 0.001 }
    }

    /// The nearest step, so a stray stored value can't wedge the menu.
    public static func clamp(_ scale: Double) -> Double {
        guard scale.isFinite else { return actual }
        return all.min { abs($0 - scale) < abs($1 - scale) }!
    }
}

private struct PaneFontScaleKey: EnvironmentKey {
    static let defaultValue: CGFloat = 1
}

extension EnvironmentValues {
    /// The text scale of the pane this view sits in. 1 outside any pane.
    public var paneFontScale: CGFloat {
        get { self[PaneFontScaleKey.self] }
        set { self[PaneFontScaleKey.self] = newValue }
    }
}

extension Font.TextStyle {
    /// The point size macOS gives each text style. macOS ignores Dynamic
    /// Type, so scaled text multiplies these.
    public var macPointSize: CGFloat {
        switch self {
        case .largeTitle: return 26
        case .title: return 22
        case .title2: return 17
        case .title3: return 15
        case .headline: return 13
        case .subheadline: return 11
        case .body: return 13
        case .callout: return 12
        case .footnote: return 10
        case .caption: return 10
        case .caption2: return 10
        @unknown default: return 13
        }
    }
}
