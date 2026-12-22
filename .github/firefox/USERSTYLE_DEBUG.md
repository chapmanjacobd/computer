# Debugging `userContent.css`

The launcher runs from this directory. The stylesheet under test is
`userContent.css`. It is a Firefox `userContent.css` style: it applies to
web pages, not browser chrome.

Start a session with:

```sh
./opencode-userstyle 'URL' 'visible symptom'
```

Omit the arguments to have OpenCode ask for them.

## Reproduce it in Firefox

The reliable way is a temporary profile:

1. Create `<temp>/profile/chrome/userContent.css` from `userContent.css`.
2. Set `toolkit.legacyUserProfileCustomizations.stylesheets=true` in the
   profile's `user.js`.
3. Start Firefox with that profile, open the page, and inspect.

`./userstyle-browser.py` does all of this with Selenium:

```sh
./userstyle-browser.py 'URL'
./userstyle-browser.py --wait-for '.selector' --wait 3 'URL'
./userstyle-browser.py --wait-for '.selector' --wait 3 \
    --eval 'return getComputedStyle(document.querySelector(".selector")).backgroundColor' 'URL'
./userstyle-browser.py --screenshot /tmp/opencode/page.png 'URL'
./userstyle-browser.py --hover 'div[aria-label="Example"]' --screenshot /tmp/opencode/hover.png 'URL'
./userstyle-browser.py --profile default-release 'URL'
./userstyle-browser.py --headful 'URL'
./userstyle-browser.py --keep-profile 'URL'
```

It prints JSON (`final_url`, `title`, `result`, `screenshot`, `profile`) and
runs headless by default. Use `--keep-profile` if you want to inspect the
generated profile after the run.

## `~/bin/web.get`

`~/bin/web.get` is the cookie-aware Selenium fetcher. It reuses the default
Firefox profile's cookies, which helps with logged-in pages and consent
screens:

```sh
web.get 'URL'
web.get --format html 'URL'
web.get --eval 'return document.title' 'URL'
```

Important: `web.get` does **not** install `userContent.css`. It only
copies cookies into its temporary Selenium profile. For CSS bugs, use
`userstyle-browser.py`. If a page needs cookies and the stylesheet at the same
time, pass `--profile`: it copies `cookies.sqlite` (checkpointed first),
`cert9.db`, `key4.db`, `logins.json`, and `permissions.sqlite` from the named
profile before launch.

## Browser chrome (`userChrome.css`)

`userChrome.css` styles the Firefox window, not the page. To test it, use a
temporary profile with `chrome/userChrome.css` and
`toolkit.legacyUserProfileCustomizations.stylesheets=true`, then launch
Firefox non-headless under Xvfb and capture the window with `scrot` or
`import`. Selenium's `save_screenshot` captures page content only, so it
cannot verify chrome. The real profile already symlinks its `chrome/`
directory to this repository.

## Disabling the style on one page

`userstyle-toggle.bookmarklet.txt` toggles `html[data-userstyle-off]`, which
the stylesheet uses to reset its overrides to a neutral light page. Rebuild it
from `userstyle-toggle.js` with:

```sh
js.to.bookmarklet userstyle-toggle.js userstyle-toggle.bookmarklet.txt
```

Page JavaScript cannot override user-origin `!important` rules, so the
disabled state lives in the stylesheet; the bookmarklet only flips the
attribute and forces a same-document navigation so Firefox re-resolves anchor
colors.

## Debugging checklist

- Reproduce with the exact URL and note whether the bug happens on load,
  hover, scroll, or only after a specific interaction.
- Take a screenshot before and after the suspect rule, or compare with the
  stylesheet disabled, so the visual difference is measurable.
- To find what is on top at a point, use `document.elementsFromPoint(x, y)`;
  to find what receives the event, use `document.elementFromPoint(x, y)`.
- Canvas apps (Google Maps) often draw their own backdrop. A transparent DOM
  overlay above the canvas shows the canvas through it, which looks like
  flashing while the canvas repaints. Fix it by painting the common semantic
  container opaque, not by trying to recolor the canvas.
- Prefer stable hooks: `role`, `aria-label`, element structure, and `:has()`.
  Avoid generated class names such as `hCCjke`; they change.
- Rating-star widgets are identified by
  `[role="img"][aria-label*="star" i]`, not by Google's star classes.
- Check the page at a couple of viewport sizes. Sidebars and photo viewers
  change width and layout.
- Commit each related fix with a message that explains the visible symptom and
  the rule that fixes it.

## Current known fixes

- Web pages paint the canvas on `body`, with `html` transparent so the body
  background propagates to the canvas. Painting `:root` instead made Firefox
  162 Nova composite a page-colored plate over urlbar result favicons. A
  global `:root` paint cannot be turned off for web pages with a later rule;
  Nova still used it for the plate. A transparent root and body flashed the
  white canvas, but the propagated body paint prevents that.
- Documents outside the web-page block (`about:`, `view-source:`, `data:`,
  `resource:`, `blob:`, `moz-extension:`) keep the `:root` paint. `about:blank`
  matches both blocks; the web-page `html:not(#userstyle-off-never)` rule is
  more specific and keeps it transparent there.
- Urlbar result favicons are also lifted with
  `#urlbar-results img { position: relative; z-index: 1 }` in
  `userChrome.css`. Firefox 162 Nova composites the page canvas behind
  history, bookmark, and tab row favicons, so without the rule the site icon
  sits below the page-colored plate. This remains a fallback for documents
  that still paint `:root`.
- The dark Default theme's toolbars are painted beige in `userChrome.css`.
  The color goes on `#nav-bar::before` (and the bookmarks/menubar equivalents),
  not on the toolbar elements themselves: Nova samples the toolbar background
  for the urlbar result favicon plate, and painting the toolbar directly
  brings the beige plate back. Text and context-fill SVG icons are forced
  dark; `-moz-context-properties: fill, fill-opacity` is required for the SVG
  fill to take effect. The urlbar field uses `--bg-surface` with a dark
  border.
- Menus, popups, and the omnibox suggestion panel use the same beige:
  `#main-window menupopup, #main-window panel` override
  `--panel-background-color`, `--panel-text-color`, `--panel-border-color`,
  and the hover/active button tokens. Menu hover/active system colors are
  overridden directly. The urlbar panel uses `#urlbar .urlbarView-background`
  and the `--urlbarview-*` tokens. This is scoped to `#main-window` so
  DevTools and other chrome documents keep their own themes.
- The find bar is painted beige in `userChrome.css` by setting
  `--toolbar-background-color` on `findbar` and clearing `background-image`.
  Nova can draw that token as a background image under lightweight themes, so
  `background-color` alone is not enough. The current
  `.findbar-find-previous`, `.findbar-find-next`, and
  `.close-icon.findbar-closebutton` selectors replace the stale
  `.findbar-button` class.
- The app panes are opaque:
  `div[role=main]`, `div[role=feed]`, `div[role=search]`,
  `div[role=navigation]`, `div:has(> [role=search])`, and the common Maps left
  column `div:has(> div > ul[role="list"]):has([role="main"])`.
- Full-screen overlays added directly to `body` must stay transparent. A
  blanket `body > div { background-color: inherit }` rule is not safe: the OCI
  Console adds `position: fixed` viewstack and tour-spotlight divs directly to
  `body`, and inheriting the body color made them opaque beige over the
  Console. Transparent top-level shells already show the body canvas, so the
  shell paint was removed.
- Stylesheet custom properties carry the `--userstyle-` prefix. Author
  `:root` declarations outrank user-origin ones for the same name, so a site
  defining `--bg-page` or `--text` would otherwise recolor every rule that
  reads it, and generic names would leak our palette into the site's CSS.
- Link colors apply to `::before` and `::after` so generated content matches
  the link, but link rules must not paint pseudo-element backgrounds.
  LinkedIn's notification rows place a full-size `::after` click overlay
  inside each row's link. An opaque `background-color: var(--userstyle-bg-page)` on
  `a:link *::after` covered the row text; the hover rule then swapped it for a
  translucent color, so text appeared only while hovering. Backgrounds stay
  on elements, where the global transparent reset governs them.
- A sticky top menu band is painted opaque with
  `header > div:has(nav[aria-label])`. Twenty Seventeen pins
  `.navigation-top` with `position: fixed` once the page scrolls, and the
  transparent-background reset left article text visible through the menu.
- Rating widgets keep their author colors because the global black text rule
  excludes `[role="img"][aria-label*="star" i]` and its descendants.
- The Google gallery photo-viewer backdrop is a canvas, not a DOM sidebar.
  Its left column cannot be painted generically without a layout-dependent
  overlay that would cover photos with different aspect ratios.
- Google search product cards put a full-card click overlay
  (`div[role="button"][aria-label]`, absolutely positioned above the content)
  over each card. The Google aria-label surface rule excludes `role="img"` and
  `role="button"`; painting the button overlay opaque covers the card image,
  title, price, and rating in its non-hovered state.
- Highlighted terms (`mark`, e.g. Google's search-term highlighting) are
  black text (`--userstyle-text`) on `--userstyle-bg-mark`, including inside
  links and on descendant spans. The old white `mark` color lost to
  `a:link *` inside linked results, leaving blue text on the red highlight,
  and the span surface rule painted beige patches over the inner spans. The
  `mark:not(#userstyle-off-never)` selector outranks both rules.
- Amazon promotion badges (`[data-feature-name="promoPriceBlockMessage"] label`,
  such as "Save 50%") are inline-styled labels that toggle a promo checkbox.
  The global transparent reset flattened the green badge into plain text; the
  rule restores the author chip background and foreground colors from the
  `--aok-sfs-color-retail-promotion-*` tokens so it still reads as clickable.
