// swift-tools-version: 6.0
import PackageDescription

// DPUI: the shared UI language for the DataPoints and Composer Mac apps
// (docs/UI-LANGUAGE.md), and for Reader on iOS. The apps depend on this
// package by tag, the way their Python side pins dpcommon. The Python package
// ignores this file.
let package = Package(
    name: "DPUI",
    platforms: [.macOS(.v14), .iOS(.v17)],
    products: [
        .library(name: "DPUI", targets: ["DPUI"]),
    ],
    targets: [
        .target(
            name: "DPUI",
            path: "swift/Sources/DPUI",
            // The bundled reading faces (BundledFont.swift), with their
            // OFL licence files.
            resources: [.copy("Fonts")],
            swiftSettings: [.swiftLanguageMode(.v5)]
        ),
        .testTarget(
            name: "DPUITests",
            dependencies: ["DPUI"],
            path: "swift/Tests/DPUITests",
            swiftSettings: [.swiftLanguageMode(.v5)]
        ),
    ]
)
