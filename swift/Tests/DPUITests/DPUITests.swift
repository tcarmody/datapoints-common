import XCTest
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

    func testDensityRawValuesAndPreview() {
        XCTAssertEqual(ListDensity.allCases.map(\.rawValue), ["compact", "comfortable", "spacious"])
        XCTAssertFalse(ListDensity.compact.showSummaryPreview)
        XCTAssertTrue(ListDensity.spacious.showSummaryPreview)
        XCTAssertEqual(ListDensity.comfortable.verticalPadding, Spacing.small)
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
}
