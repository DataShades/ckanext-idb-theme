/* Watches the "Show metadata diff" button on the Changes summary page.
 * When the button is pressed, toggles the display of the metadata diff
 * for the chronologically most recent revision on and off.
 *
 * target - a button to watch for changes (default: button)
 *
 */

ckan.module('metadata-button', function(jQuery) {
  return {
    options: {
      target: 'button'
    },

    initialize: function () {
      this._showText = this.el.attr("data-show-text") || (this.el.is("input") ? this.el.val() : this.el.text());
      this._hideText = this.el.attr("data-hide-text") || this._showText;

      // Watch for our button to be clicked.
      this.el.on('click', jQuery.proxy(this._onClick, this));
    },

    _onClick: function(event) {
      var div = document.getElementById("metadata_diff");
      if (!div) {
        return;
      }
      var isHidden = div.hidden || div.style.display === "none";
      if (isHidden) {
        div.hidden = false;
        div.style.display = "block";
      }
      else {
        div.hidden = true;
        div.style.display = "none";
      }
      var label = isHidden ? this._hideText : this._showText;
      if (this.el.is("input")) {
        this.el.val(label);
      }
      else {
        this.el.text(label);
      }
      this.el.attr("aria-expanded", isHidden ? "true" : "false");
    }
  }
});
