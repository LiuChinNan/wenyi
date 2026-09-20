# Research: iPad Safari compact review UI

- **Query**: iPadOS Safari 2025–2026 practices for fitting desktop-first React + Tailwind two-panel review UI at ~820px portrait / ~1194px landscape.
- **Scope**: mixed
- **Date**: 2026-09-20

## Actionable checklist

1. At iPad portrait width, replace persistent toolbar with compact top navigation; make inspector an on-demand drawer. At landscape, retain two-column feed/inspector only when content minimums fit.
2. Keep one scroll owner for segment feed. Size app shell using `100vh` fallback then `100dvh`; reserve bottom safe area on sticky save controls.
3. Preserve native `<select>` for chapter and native controls for bounded choices; give controls 44pt-equivalent hit areas and text-entry controls `font-size: 16px` minimum.
4. Treat hover as enhancement only: gate hover decoration with `(hover: hover)`; use `(pointer: coarse)` for spacious hit targets. iPad can have both touch and trackpad, so do not use a width breakpoint as input-type detection.
5. Keep filter and bulk controls in normal flow/wrapping rows. Keep save controls sticky to their intended scroll ancestor, with bottom inset padding. Test while keyboard is open.
6. Test Safari in portrait 820px and landscape 1194px with address bar expanded/collapsed, hardware keyboard absent, text field focused, and inspector open. PWA installation is outside this scope.

## Findings

### Files Found

| File Path | Description |
|---|---|
| `frontend/index.html:5` | Existing device-width viewport with initial scale; no `viewport-fit` or theme-color. |
| `frontend/src/App.tsx:307-331` | Persistent 14rem left toolbar constrains portrait content. |
| `frontend/src/App.tsx:337-365` | Chapter select and batch-confirm header. |
| `frontend/src/App.tsx:373-436` | Filter/bulk controls and `lg:` feed-inspector grid. |
| `frontend/src/App.tsx:404-405` | Desktop grid activates at Tailwind `lg` (1024px); feed cap uses `calc(100vh - 12rem)`. |
| `frontend/src/App.tsx:441-452` | Save bar mount point; its positioning is component-defined. |
| `frontend/src/index.css:5-18` | Global CSS owns root/body behavior and focus style; no safe-area/viewport rules. |

### Viewport, safe area, and Safari chrome

- `viewport-fit=cover` lets layout fill display; WebKit requires safe-area padding for controls after opting in. Default `auto` instead provides automatic inset behavior. Relevant head: `frontend/index.html:5`.
- Safe-area values are `env(safe-area-inset-top/right/bottom/left)`. They resolve to `0` on rectangular/no-occlusion viewports. Use explicit fallback (`env(..., 0px)`) where no preceding declaration exists. WebKit documents `max(base, env(...))` to retain ordinary padding.
- Safari 15.4 / iPadOS 15.4 shipped `svh`, `lvh`, and `dvh`. `dvh` follows browser chrome as it expands/retracts; `vh` is currently equivalent to large viewport (`lvh`) and can leave controls under expanded browser UI. Dynamic units can resize during scrolling, so restrict them to shell/scroll-height constraints.
- CSS fallback shape: declare `min-height: 100vh`, then override in `@supports (min-height: 100dvh) { min-height: 100dvh; }`. This applies to `frontend/src/App.tsx:307` (`min-h-screen`) and `:405` (`100vh` calculation) through CSS/Tailwind utilities.
- `theme-color` is a user-agent suggestion for surrounding browser UI, not safe-area handling. If used, it belongs beside viewport metadata in `frontend/index.html:5`.

### Touch, controls, and input modes

- Apple HIG uses 44pt as minimum standard control target. For web CSS, provide at least a 44px hit box for primary/touch controls; visual label may remain smaller with padding. Review targets include route buttons `App.tsx:314-329`, batch confirm `:354-363`, chapter select `:340-352`, and controls rendered by filter/bulk/save components.
- iOS Safari focus-zoom behavior for text inputs below 16px is long-established WebKit behavior; this finding lacks a current Apple/WebKit primary source in retrieved material. Keep text-entry `font-size: 16px` rather than disabling user scaling. Existing `text-sm` controls in `App.tsx:339,358` are 14px Tailwind text; inspect actual text inputs in child components separately.
- Native `<select>` is appropriate for chapter selection (`App.tsx:340-352`): iPad supplies platform picker interaction and keyboard/assistive support. Use custom combobox only when native single-choice selection cannot represent required search/preview behavior; then preserve keyboard and aria-combobox semantics.
- `(hover: none)` means primary input cannot conveniently hover; `(pointer: coarse)` means primary pointer has limited accuracy (finger). iPad with trackpad can report hover/fine, so hover styling must never conceal a needed action.

### Responsive layout mapping

- Current `lg:grid-cols-[1fr_20rem]` at `App.tsx:404` already uses 1024px. It covers 1194px landscape but not 820px portrait. Reuse `lg:` for two-panel restoration; add base/smaller layout rules only for semantic collapse (toolbar topbar, inspector drawer), not a custom breakpoint merely to name iPad.
- Feed and inspector are siblings at `App.tsx:404-435`; this boundary supports changing visual placement without changing review state/data ownership. Header, filter bar, bulk bar, feed, inspector, save bar mount in order at `:337-452`.
- Sticky save behavior needs a non-`auto` bottom inset. `position: sticky` binds to nearest ancestor having `overflow: hidden|auto|scroll|overlay`, including one not actually scrolling. Segment panel itself is `overflow-y-auto` at `App.tsx:405`; scope sticky save bar outside it if it must follow page scroll rather than feed scroll.

### Keyboard, scrolling, iframe constraints

- Mobile on-screen keyboard can shrink visual viewport without changing layout viewport. `VisualViewport` exposes resize/scroll events if keyboard-aware overlay geometry becomes necessary; CSS `interactive-widget=resizes-content` asks browser to resize layout viewport and viewport units. No JS workaround is inherently required for normal-flow controls.
- Fixed/sticky controls must not obscure zoomed content. Test save bar when select/text inputs focus; a fixed element relates to viewport, while sticky relates to its scroll ancestor. `frontend/src/App.tsx:405` creates nested scroll context.
- `overscroll-behavior-y: contain` on a genuinely scrollable feed blocks parent scroll chaining but also disables native navigation gestures for that axis. Apply only when preserving page position during end-of-feed overscroll is intended. MDN notes it has no effect on an `<iframe>` element itself; set it on iframe document `html` and `body` instead.
- `100vh` within an iframe is tied to that document's viewport. `VisualViewport` metrics in an iframe correspond to layout metrics, unlike top-level mobile viewport. Do not infer top-level Safari chrome behavior from embedded preview/iframe testing.

### Production examples

- [Primer React Overlay](https://github.com/primer/react/blob/main/packages/react/src/Overlay/Overlay.module.css#L104-L117) — production component uses `100vh` then `@supports (height: 100dvh)` override for overlay caps.
- [Civitai globals](https://github.com/civitai/civitai/blob/main/src/styles/globals.css#L22-L45) — production stylesheet centralizes `env(safe-area-inset-*, 0px)` fallbacks before sticky consumers.
- [Puter dashboard](https://github.com/HeyPuter/puter/blob/main/src/gui/src/css/dashboard.css#L481-L490) — production UI confines hover decoration to `@media (hover: hover)`.

### External References

- [Apple HIG: Layout](https://developer.apple.com/design/human-interface-guidelines/layout) — adaptation across display sizes, orientation, and multitasking; Apple page source also declares `viewport-fit=cover`.
- [Apple HIG: Buttons](https://developer.apple.com/design/human-interface-guidelines/buttons) — platform control guidance; 44pt target convention.
- [WebKit: Designing Websites for iPhone X](https://webkit.org/blog/7929/designing-websites-for-iphone-x/) — `viewport-fit=cover`, safe area `env()`, fallback/base padding pattern.
- [WebKit: Safari 15.4 features](https://webkit.org/blog/12445/new-webkit-features-in-safari-15-4/) — Safari/iPadOS release support for small/large/dynamic viewport units.
- [MDN: viewport meta](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/meta/name/viewport) — viewport-fit and `interactive-widget` values.
- [MDN: viewport length units](https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/Values/length) — `vh` = `lvh`; dynamic browser UI behavior and `dvh` tradeoff.
- [MDN: env()](https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/Values/env) — safe-area fallback and sticky-footer example.
- [MDN: hover](https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/At-rules/@media/hover) / [pointer](https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/At-rules/@media/pointer) — primary-input media-feature semantics.
- [MDN: position](https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/Properties/position) — sticky scrolling-ancestor rule and fixed/sticky accessibility concern.
- [MDN: overscroll-behavior](https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/Properties/overscroll-behavior) — scroll chaining and iframe limitation.
- [MDN: VisualViewport](https://developer.mozilla.org/en-US/docs/Web/API/VisualViewport) — keyboard vs layout/visual viewport and iframe metrics.
- [MDN: theme-color](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/meta/name/theme-color) — browser UI color metadata.

## Caveats / Not Found

- Apple HIG pages render article text client-side; retrieved HTML verified canonical URLs and metadata, but did not expose detailed body guidance. WebKit/MDN provide retrievable primary web-platform details.
- iPad CSS viewport varies with Split View/Stage Manager; 820px/1194px are target test widths, not device-class guarantees. Width plus input-capability media queries is more reliable than iPad UA detection.
- No repository code beyond requested three anchors was inspected. SaveBar and child control internals remain unverified.
