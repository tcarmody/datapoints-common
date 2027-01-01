import SwiftUI
#if os(macOS)
import AppKit
import ObjectiveC
#endif

// Remembered pane widths for both apps.
//
// SwiftUI forgets where you dragged a split view's dividers: neither
// `NavigationSplitView` nor `HSplitView` saves them, and `idealWidth` only
// seeds the first layout. Feeding a measured width back into `idealWidth`
// through @AppStorage (what Composer did) re-renders the window on every
// pixel of a drag and makes the divider fight the layout, so resizing
// stutters.
//
// This works below SwiftUI instead. A pane marked with
// `rememberSplitLayout(_:)` finds the AppKit split view that holds it, saves
// the pane widths when you drag a divider, and puts them back when the split
// view appears or its set of panes changes. None of that touches SwiftUI
// state, so dragging stays as smooth as AppKit's own.
//
// iOS has no dividers to drag: a split view there sizes its own columns. The
// modifier does nothing on iOS, so a view shared with the Mac can keep it.

extension View {
    /// Remembers the widths of the panes in the split view this view sits in.
    ///
    /// Mark one pane of each split view, with a name unique to that split. If
    /// the split shows different panes at different times (a sidebar you can
    /// hide), fold that into the name so each arrangement keeps its own
    /// widths: `"main.sidebar-\(showSidebar)"`.
    public func rememberSplitLayout(_ name: String, defaults: UserDefaults = .standard) -> some View {
        #if os(macOS)
        return background(SplitLayoutAnchor(name: name, defaults: defaults).accessibilityHidden(true))
        #else
        return self
        #endif
    }
}

/// The arithmetic, kept apart from AppKit so it can be tested.
public enum SplitLayout {
    /// Fits stored pane widths into the split's current length. The widest
    /// stored pane (the content) takes up the difference, so side panes keep
    /// their width when the window is larger or smaller than last time. If
    /// the content can't absorb it, every pane scales instead.
    public static func fitted(_ stored: [CGFloat], into total: CGFloat, divider: CGFloat) -> [CGFloat] {
        guard !stored.isEmpty, total > 0 else { return stored }
        let available = total - divider * CGFloat(stored.count - 1)
        let flexible = stored.indices.max { stored[$0] < stored[$1] }!
        let others = stored.enumerated().filter { $0.offset != flexible }.map(\.element).reduce(0, +)
        var widths = stored
        let remainder = available - others
        if remainder >= stored[flexible] * 0.5 || remainder >= 200 {
            widths[flexible] = remainder
        } else {
            let sum = stored.reduce(0, +)
            guard sum > 0 else { return stored }
            widths = stored.map { $0 * available / sum }
        }
        return widths.map { $0.rounded() }
    }

    /// Where each divider goes for these pane widths.
    public static func dividerPositions(_ widths: [CGFloat], divider: CGFloat) -> [CGFloat] {
        var positions: [CGFloat] = []
        var edge: CGFloat = 0
        for width in widths.dropLast() {
            edge += width
            positions.append(edge)
            edge += divider
        }
        return positions
    }

    /// The defaults key for a split's widths. The pane count is part of it,
    /// so a stored layout never lands on a different set of panes.
    public static func defaultsKey(name: String, paneCount: Int) -> String {
        "DPUI.splitLayout.\(name).\(paneCount)"
    }
}

#if os(macOS)

// MARK: - AppKit

private struct SplitLayoutAnchor: NSViewRepresentable {
    let name: String
    let defaults: UserDefaults

    func makeNSView(context: Context) -> SplitLayoutAnchorView {
        let view = SplitLayoutAnchorView()
        view.name = name
        view.defaults = defaults
        return view
    }

    func updateNSView(_ view: SplitLayoutAnchorView, context: Context) {
        view.defaults = defaults
        view.name = name
    }
}

final class SplitLayoutAnchorView: NSView {
    var defaults: UserDefaults = .standard
    var name: String = "" {
        didSet { if name != oldValue { keeper?.name = name } }
    }
    private weak var keeper: SplitLayoutKeeper?

    override func hitTest(_ point: NSPoint) -> NSView? { nil }

    override func viewDidMoveToWindow() {
        super.viewDidMoveToWindow()
        guard window != nil else { return }
        // SwiftUI may finish assembling the split around this pane after it
        // lands in the window, so look for it on the next turn.
        DispatchQueue.main.async { [weak self] in self?.attach() }
    }

    private func attach() {
        guard window != nil, let split = enclosingSplitView() else { return }
        keeper = SplitLayoutKeeper.keeper(for: split, name: name, defaults: defaults)
    }

    private func enclosingSplitView() -> NSSplitView? {
        var view = superview
        while let current = view {
            if let split = current as? NSSplitView { return split }
            view = current.superview
        }
        return nil
    }
}

private var keeperAssociationKey: UInt8 = 0

/// One per split view, owned by it. Saves on divider drags, restores when the
/// split appears or its panes change.
final class SplitLayoutKeeper: NSObject {
    private weak var splitView: NSSplitView?
    private let defaults: UserDefaults
    private var paneCount: Int
    private var isRestoring = false
    private var restoreScheduled = false

    var name: String {
        didSet { if name != oldValue { scheduleRestore() } }
    }

    static func keeper(for split: NSSplitView, name: String, defaults: UserDefaults) -> SplitLayoutKeeper {
        if let existing = objc_getAssociatedObject(split, &keeperAssociationKey) as? SplitLayoutKeeper {
            existing.name = name
            return existing
        }
        let keeper = SplitLayoutKeeper(splitView: split, name: name, defaults: defaults)
        objc_setAssociatedObject(split, &keeperAssociationKey, keeper, .OBJC_ASSOCIATION_RETAIN_NONATOMIC)
        return keeper
    }

    private init(splitView: NSSplitView, name: String, defaults: UserDefaults) {
        self.splitView = splitView
        self.name = name
        self.defaults = defaults
        self.paneCount = splitView.arrangedSubviews.count
        super.init()
        NotificationCenter.default.addObserver(
            self, selector: #selector(didResize(_:)),
            name: NSSplitView.didResizeSubviewsNotification, object: splitView
        )
        scheduleRestore()
    }

    deinit {
        NotificationCenter.default.removeObserver(self)
    }

    private var key: String {
        SplitLayout.defaultsKey(name: name, paneCount: paneCount)
    }

    @objc private func didResize(_ note: Notification) {
        guard let split = splitView, !isRestoring else { return }
        let count = split.arrangedSubviews.count
        if count != paneCount {
            // A pane came or went: put back what this arrangement had.
            paneCount = count
            scheduleRestore()
            return
        }
        guard isDividerDrag(in: split), let widths = currentWidths(of: split) else { return }
        defaults.set(widths.map(Double.init), forKey: key)
    }

    /// Only a drag on a divider is the user choosing a width. Window resizes,
    /// pane toggles and their animations move dividers too, and saving those
    /// would overwrite the choice with whatever the layout fell into.
    private func isDividerDrag(in split: NSSplitView) -> Bool {
        if split.inLiveResize || split.window?.inLiveResize == true { return false }
        return NSApp.currentEvent?.type == .leftMouseDragged
    }

    /// Pane widths (heights for a vertical stack), or nil while any pane is
    /// collapsed or hidden.
    private func currentWidths(of split: NSSplitView) -> [CGFloat]? {
        let panes = split.arrangedSubviews
        guard panes.count >= 2,
              !panes.contains(where: { $0.isHidden || split.isSubviewCollapsed($0) })
        else { return nil }
        let sizes = panes.map { split.isVertical ? $0.frame.width : $0.frame.height }
        return sizes.contains(where: { $0 <= 1 }) ? nil : sizes
    }

    private func scheduleRestore() {
        guard !restoreScheduled else { return }
        restoreScheduled = true
        DispatchQueue.main.async { [weak self] in
            guard let self else { return }
            self.restoreScheduled = false
            self.restore()
        }
    }

    private func restore() {
        guard let split = splitView, split.window != nil,
              currentWidths(of: split) != nil,
              let stored = defaults.array(forKey: key) as? [Double],
              stored.count == split.arrangedSubviews.count
        else { return }
        let total = split.isVertical ? split.bounds.width : split.bounds.height
        let widths = SplitLayout.fitted(stored.map { CGFloat($0) }, into: total, divider: split.dividerThickness)
        isRestoring = true
        defer { isRestoring = false }
        for (index, position) in SplitLayout.dividerPositions(widths, divider: split.dividerThickness).enumerated() {
            split.setPosition(position, ofDividerAt: index)
        }
    }
}

#endif
