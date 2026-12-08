"""
Move the reader to a new step: scroll its heading into view and focus it.

Streamlit keeps the scroll position across reruns, which is right for ordinary widget
edits but leaves the user at the bottom of the old step after "Next →" or a page
handoff. Call ``focus_heading`` only on the run where the step (or page) changes; the
script is not emitted on other runs, so widget edits keep their scroll position.
"""
from __future__ import annotations

import json

import streamlit as st

FOCUS_MARKER = "vrd-focus-script"


def focus_heading(selector: str, nonce: str = "") -> None:
    """Scroll the first element matching ``selector`` to the top of the page and give it
    keyboard focus (it needs tabindex="-1"). Waits up to ~3 s for Streamlit to render it."""
    st.html(
        f'<script data-marker="{FOCUS_MARKER}" data-nonce="{nonce}">(function () {{'
        f'  var sel = {json.dumps(selector)}, n = 0;'
        '  (function go() {'
        '    var el = document.querySelector(sel);'
        '    if (el) { el.scrollIntoView({block: "start"}); el.focus({preventScroll: true}); return; }'
        '    if (n++ < 60) setTimeout(go, 50);'
        '  })();'
        '})();</script>',
        unsafe_allow_javascript=True,
    )
