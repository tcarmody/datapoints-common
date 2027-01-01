import XCTest
import SwiftUI
#if os(macOS)
import AppKit
#else
import UIKit
#endif
@testable import DPUI

final class DPUITests: XCTestCase {
    func testPalettesKeepTheRawValuesBothAppsPersist() {
        XCTAssertEqual(ThemePalette.allCases.map(\.rawValue),
                       ["auto", "manuscript", "noir", "ember", "forest", "ocean", "midnight"])
    }

    func testDarkPalettesAskForDarkAppearance() {
        XCTAssertEqual(ThemePalette.noir.colorScheme, .dark)
        XCTAssertEqual(ThemePalette.manuscript.colorScheme, .light)
        XCTAssertNil(ThemePalette.auto.colorScheme)
    }

    func testAutoPaletteFollowsTheSystemInBothAppearances() {
        // Auto takes its colors from the system, which gives a light and a
        // dark version; a fixed palette is the same in both.
        let light = EnvironmentValues.with(.light), dark = EnvironmentValues.with(.dark)
        XCTAssertNotEqual(ThemePalette.auto.backgroundColor.resolve(in: light),
                          ThemePalette.auto.backgroundColor.resolve(in: dark))
        XCTAssertNotEqual(ThemePalette.auto.textColor.resolve(in: light),
                          ThemePalette.auto.textColor.resolve(in: dark))
        XCTAssertEqual(ThemePalette.ember.backgroundColor.resolve(in: light),
                       ThemePalette.ember.backgroundColor.resolve(in: dark))
    }

    func testDensityRawValuesAndPreview() {
        XCTAssertEqual(ListDensity.allCases.map(\.rawValue), ["compact", "comfortable", "spacious"])
        XCTAssertFalse(ListDensity.compact.showSummaryPreview)
        XCTAssertTrue(ListDensity.spacious.showSummaryPreview)
        XCTAssertEqual(ListDensity.comfortable.verticalPadding, Spacing.small)
    }
}

private extension EnvironmentValues {
    static func with(_ scheme: ColorScheme) -> EnvironmentValues {
        var values = EnvironmentValues()
        values.colorScheme = scheme
        return values
    }
}

final class FontScaleStepsTests: XCTestCase {
    func testStepsMoveOneAtATimeAndClamp() {
        XCTAssertEqual(FontScaleSteps.all, FontScaleSteps.all.sorted())
        XCTAssertEqual(FontScaleSteps.larger(than: 1.0), 1.15)
        XCTAssertEqual(FontScaleSteps.smaller(than: 1.0), 0.85)
        XCTAssertNil(FontScaleSteps.larger(than: FontScaleSteps.largest))
        XCTAssertEqual(FontScaleSteps.clamp(1.12), 1.15)
        XCTAssertEqual(FontScaleSteps.clamp(.infinity), 1.0)
    }

    func testSplitLayoutKeepsSidePanesAndGivesTheContentTheSlack() {
        // Sidebar 240, content 600, panel 400, 1pt dividers, in a wider window.
        let widths = SplitLayout.fitted([240, 600, 400], into: 1402, divider: 1)
        XCTAssertEqual(widths, [240, 760, 400])
        XCTAssertEqual(SplitLayout.dividerPositions(widths, divider: 1), [240, 1001])
    }

    func testSplitLayoutScalesWhenTheWindowIsTooNarrow() {
        let widths = SplitLayout.fitted([300, 600, 300], into: 601, divider: 0.5)
        XCTAssertEqual(widths.reduce(0, +), 600, accuracy: 2)
        XCTAssertEqual(widths[0], widths[2], accuracy: 1)
    }

    func testSplitLayoutKeyCarriesThePaneCount() {
        XCTAssertNotEqual(SplitLayout.defaultsKey(name: "main", paneCount: 2),
                          SplitLayout.defaultsKey(name: "main", paneCount: 3))
    }
}

final class BundledFontTests: XCTestCase {
    func testFontsAreFoundAndRegister() {
        XCTAssertNotNil(BundledFont.fontsDirectory, "DPUI's Fonts folder wasn't found")
        XCTAssertTrue(BundledFont.registerAll())
        XCTAssertTrue(BundledFont.registerAll(), "a second call must still succeed")
        #if os(macOS)
        for font in BundledFont.allCases {
            XCTAssertNotNil(NSFont(name: font.family, size: 14) ?? NSFont(descriptor: NSFontDescriptor(fontAttributes: [.family: font.family]), size: 14),
                            "\(font.family) isn't usable after registering")
        }
        let garamond = NSFontManager.shared.font(withFamily: "EB Garamond", traits: [], weight: 5, size: 14)
        XCTAssertEqual(garamond?.familyName, "EB Garamond")
        let courierBold = NSFontManager.shared.font(withFamily: "Courier Prime", traits: .boldFontMask, weight: 9, size: 14)
        XCTAssertEqual(courierBold?.familyName, "Courier Prime")
        XCTAssertTrue(courierBold.map { NSFontManager.shared.traits(of: $0).contains(.boldFontMask) } ?? false)
        #else
        for font in BundledFont.allCases {
            XCTAssertFalse(UIFont.fontNames(forFamilyName: font.family).isEmpty,
                           "\(font.family) isn't usable after registering")
        }
        #endif
    }

    func testFontFaceCSSOnlyForTheFacesNamed() {
        XCTAssertEqual(BundledFont.fontFaceCSS(for: "Avenir, sans-serif"), "")
        let css = BundledFont.fontFaceCSS(for: BundledFont.courierPrime.cssFontFamily)
        XCTAssertEqual(css.components(separatedBy: "@font-face").count - 1, 4)
        XCTAssertTrue(css.contains("font-family: 'Courier Prime'"))
        XCTAssertFalse(css.contains("EB Garamond"))
        XCTAssertTrue(BundledFont.fontFaceCSS(for: BundledFont.ebGaramond.cssFontFamily).contains("font-weight: 400 800"))
        XCTAssertTrue(BundledFont.fontFaceCSS(for: BundledFont.libreFranklin.cssFontFamily).contains("font-weight: 100 900"))
        let newsreader = BundledFont.fontFaceCSS(for: BundledFont.newsreader.cssFontFamily)
        XCTAssertEqual(newsreader.components(separatedBy: "@font-face").count - 1, 2)
        XCTAssertTrue(newsreader.contains("font-family: 'Newsreader'"))
        XCTAssertTrue(BundledFont.fontFaceCSS(for: BundledFont.schibstedGrotesk.cssFontFamily).contains("font-weight: 400 900"))
        // Literata's fallback list names Charter, a system face: no rule for it.
        XCTAssertEqual(BundledFont.fontFaceCSS(for: BundledFont.literata.cssFontFamily).components(separatedBy: "@font-face").count - 1, 2)
    }

    func testNamedMatchesFamilyOrCSSList() {
        XCTAssertEqual(BundledFont.named("EB Garamond"), .ebGaramond)
        XCTAssertEqual(BundledFont.named(BundledFont.courierPrime.cssFontFamily), .courierPrime)
        XCTAssertNil(BundledFont.named("Avenir Next"))
    }
}

final class TypeThemeTests: XCTestCase {
    func testDefaultAndStoredNames() {
        XCTAssertEqual(TypeTheme.default, .frontPage)
        XCTAssertEqual(TypeTheme(rawValue: "front_page"), .frontPage)
        XCTAssertEqual(Set(TypeTheme.allCases.map(\.rawValue)),
                       ["front_page", "bulletin", "wire", "standard", "metro", "paperback"])
        XCTAssertEqual(Set(TypeTheme.allCases.map(\.label)).count, TypeTheme.allCases.count)
    }

    func testFacesAndWeights() {
        XCTAssertEqual(TypeTheme.frontPage.headlineFace, .libreFranklin)
        XCTAssertEqual(TypeTheme.frontPage.textFace, .newsreader)
        XCTAssertEqual(TypeTheme.frontPage.headlineCSSWeight, 800)
        XCTAssertEqual(TypeTheme.bulletin.headlineCSSWeight, 600)
        XCTAssertEqual(TypeTheme.wire.headlineFace, .schibstedGrotesk)
        XCTAssertNil(TypeTheme.wire.textFace)
        XCTAssertTrue(TypeTheme.wire.textCSSFontFamily.hasPrefix("Charter"))
        XCTAssertNil(TypeTheme.standard.headlineFace)
        XCTAssertEqual(TypeTheme.standard.headlineDesign, .serif)
        XCTAssertNil(TypeTheme.metro.headlineFace)
        XCTAssertEqual(TypeTheme.metro.headlineDesign, .default)
        XCTAssertEqual(TypeTheme.metro.headlineCSSWeight, 800)
        XCTAssertTrue(TypeTheme.metro.textCSSFontFamily.contains("Avenir"))
        for theme in TypeTheme.allCases {
            XCTAssertGreaterThan(theme.headlineCSSWeight, theme.readHeadlineCSSWeight, theme.label)
        }
    }

    func testFontFaceCSSCoversOnlyBundledFaces() {
        XCTAssertEqual(TypeTheme.standard.fontFaceCSS, "")
        XCTAssertEqual(TypeTheme.metro.fontFaceCSS, "")
        let frontPage = TypeTheme.frontPage.fontFaceCSS
        XCTAssertTrue(frontPage.contains("font-family: 'Libre Franklin'"))
        XCTAssertTrue(frontPage.contains("font-family: 'Newsreader'"))
        let wire = TypeTheme.wire.fontFaceCSS
        XCTAssertTrue(wire.contains("font-family: 'Schibsted Grotesk'"))
        XCTAssertFalse(wire.contains("Charter"))
        // Paperback uses one face twice; its rules appear once.
        XCTAssertEqual(TypeTheme.paperback.fontFaceCSS.components(separatedBy: "@font-face").count - 1, 2)
    }
}
