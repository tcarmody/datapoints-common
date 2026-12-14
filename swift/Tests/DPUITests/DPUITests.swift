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
