/** A loading bar or a spinner goes on after an htmx swap, instead of starting again. */
(function () {
  const started = new Map();

  document.addEventListener("htmx:beforeSwap", function (event) {
    started.clear();
    event.target.getAnimations({ subtree: true }).forEach(function (animation) {
      if (animation.animationName && animation.startTime !== null) {
        started.set(animation.animationName, animation.startTime);
      }
    });
  });

  document.addEventListener("htmx:afterSwap", function (event) {
    event.target.getAnimations({ subtree: true }).forEach(function (animation) {
      if (started.has(animation.animationName)) {
        animation.startTime = started.get(animation.animationName);
      }
    });
  });
})();
