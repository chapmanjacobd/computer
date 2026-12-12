/**
 * Toggle the global userstyle off/on for the current page.
 *
 * The stylesheet defines the disabled state under html[data-userstyle-off].
 * A page script cannot override user-origin !important declarations, so this
 * bookmarklet only flips that attribute. No reload is needed; click again to
 * restore the palette.
 *
 * Firefox does not restyle links when an ancestor attribute changes, so a
 * throwaway same-document navigation forces the user sheet to re-resolve.
 * The original hash is put back afterwards.
 *
 * Build the bookmarklet with:
 *   js.to.bookmarklet userstyle-toggle.js userstyle-toggle.bookmarklet.txt
 */
(function () {
  var root = document.documentElement;
  var badgeId = "userstyle-toggle-badge";
  var off = root.toggleAttribute("data-userstyle-off");

  var old = document.getElementById(badgeId);
  if (old) old.remove();

  if (off) {
    var badge = document.createElement("div");
    badge.id = badgeId;
    badge.textContent = "userstyle off — click again to restore";
    badge.style.cssText =
      "position:fixed!important;top:12px!important;right:12px!important;" +
      "z-index:2147483647!important;font:600 12px/1.3 sans-serif!important;" +
      "padding:6px 10px!important;border:1px solid currentColor!important;";
    root.appendChild(badge);
    window.setTimeout(function () {
      badge.remove();
    }, 2500);
  }

  var originalHash = location.hash;
  location.replace("#userstyle-" + (off ? "off" : "on") + "-" + Date.now());
  window.setTimeout(function () {
    try {
      history.replaceState(null, "", location.pathname + location.search + originalHash);
    } catch (e) {
      /* ignore: the throwaway hash is harmless if it cannot be restored */
    }
  }, 200);

  console.info("userstyle " + (off ? "off" : "on"));
})();
