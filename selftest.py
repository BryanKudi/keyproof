"""Checks keyproof against nine tiny forms: four that work, and five that each have one known problem."""
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from keyproof import Keyproof

ZIP = "<label>Zip code <input id=zip></label>"
CONTINUE = "<button>Continue</button>"
SHOW = "error.textContent = 'Please enter a valid zip code';"
ANNOUNCE = "error.setAttribute('role', 'alert');" + SHOW

RADIOS = """
<div role=radiogroup aria-label="Do you work?">
  <button type=button role=radio aria-checked=false tabindex=0>Yes</button>
  <button type=button role=radio aria-checked=false tabindex=-1>No</button>
</div>
<script>
  const radios = [...document.querySelectorAll('[role=radio]')];
  const pick = (index) => {
    radios.forEach((radio, i) => {
      radio.setAttribute('aria-checked', i === index);
      radio.tabIndex = i === index ? 0 : -1;
    });
    MOVE_FOCUS
  };
  radios.forEach((radio) => {
    radio.onkeydown = (event) => {
      if (!event.key.startsWith('Arrow')) return;
      event.preventDefault();
      pick(radios[0].getAttribute('aria-checked') === 'true' ? 1 : 0);
    };
  });
</script>
"""
NATIVE_RADIOS = """
<fieldset><legend>Do you work?</legend>
  <label><input type=radio name=work>Yes</label>
  <label><input type=radio name=work>No</label>
</fieldset>
"""


def form(extra="", on_error=ANNOUNCE, field=ZIP, button=CONTINUE):
    return f"""<!doctype html><meta charset=utf-8><title>Form</title><h1>Form</h1>
<form onsubmit="event.preventDefault(); go()">{field}{extra}<p id=error></p>{button}</form>
<script>
  const zip = document.getElementById('zip'), error = document.getElementById('error');
  function go() {{
    if (zip.value.length === 5) location = '/done';
    else {{ {on_error} }}
  }}
</script>"""


# Names starting with "ok" must give no findings. The others must give exactly the finding they're named after.
FORMS = {
    "ok-alert": form(),
    "ok-focus": form(on_error=SHOW + "zip.setAttribute('aria-describedby', 'error'); zip.focus();"),
    "ok-radio": form(RADIOS.replace("MOVE_FOCUS", "radios[index].focus();")),
    "ok-native-radio": form(NATIVE_RADIOS),
    "silent-error": form(on_error=SHOW),
    "lost-focus": form(RADIOS.replace("MOVE_FOCUS", "")),
    "unnamed": form("<button type=button>\u200b</button>"),
    "broken-label": form(
        '<div id=me tabindex=0 role=button aria-haspopup=listbox aria-labelledby="nope me">Pick</div>'
    ),
    "stuck": form(
        field="<label>Zip code <textarea id=zip></textarea></label>",
        button='<div onclick="go()">Continue</div>',
    ),
}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = FORMS.get(self.path.strip("/"), "<h1>Done</h1>").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def main():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    passed = 0
    for name in FORMS:
        url = f"http://127.0.0.1:{server.server_port}/{name}"
        result = Keyproof(url, {"zip": "07103"}, "done").run()
        found = sorted({finding["kind"] for finding in result["findings"]})
        ok = found == ([] if name.startswith("ok") else [name])
        passed += ok
        print("PASS" if ok else "FAIL", name, found)
    print(f"{passed}/{len(FORMS)} correct")
    sys.exit(passed != len(FORMS))


if __name__ == "__main__":
    main()
