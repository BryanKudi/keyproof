#!/usr/bin/env python3
"""keyproof: tries to finish a web form using only key presses, and reports what gets in the way.

    python3 keyproof.py START_URL answers.json --done results [--out report.json]

Run it only against a copy of the app on your own machine, with made-up answers.

What it reports (nothing here is specific to the app being tested):
  unnamed       a control with no name a screen reader could say
  broken-label  a control whose label or description points at an element that doesn't exist
  silent-error  an error shown on screen that is never announced
  lost-focus    an arrow key selected one radio button, but focus stayed on another
  stuck         the form could not be finished by keyboard
"""
import argparse
import json
import os
import re

from playwright.sync_api import sync_playwright

NEXT_BUTTON = r"^(continue|next|submit|get started)"
ERROR_WORDS = re.compile(r"\b(please|required|invalid|must|error|can't|cannot|missing)\b", re.I)
CONTROL_ROLES = {
    "button", "textbox", "combobox", "checkbox", "radio", "link", "listbox", "tab", "spinbutton",
}

# Runs in the page: describes the focused element.
DESCRIBE_FOCUS = r"""
() => {
  const el = document.activeElement;
  if (!el || el === document.body) return null;
  if (!el.dataset.kp) el.dataset.kp = String(Math.random());

  const missingIds = (attr) =>
    (el.getAttribute(attr) || '').split(/\s+/)
      .filter((id) => id && !document.getElementById(id))
      .map((id) => attr + '=' + id);

  let radio = null;
  const group = el.closest('[role=radiogroup]');
  if (group && el.getAttribute('role') === 'radio') {
    const selected = [...group.querySelectorAll('[role=radio]')]
      .find((r) => r.getAttribute('aria-checked') === 'true');
    radio = {
      group: group.getAttribute('aria-label') || '',
      selected: selected ? selected.innerText.trim() : null,
      onSelected: selected ? selected === el : null,
    };
  }
  return {
    key: el.dataset.kp,
    popup: el.getAttribute('aria-haspopup'),
    value: el.value || '',
    missing: [...missingIds('aria-labelledby'), ...missingIds('aria-describedby')],
    radio,
  };
}
"""

# Runs in the page before it loads: records text a screen reader would announce by itself.
RECORD_ANNOUNCEMENTS = r"""
() => {
  window.__said = [];
  const LIVE = '[role=alert],[role=status],[aria-live=polite],[aria-live=assertive]';
  const hear = (node) => {
    const el = node.nodeType === 1 ? node : node.parentElement;
    if (!el) return;
    for (const region of [el.closest(LIVE), ...el.querySelectorAll(LIVE)]) {
      if (region && region.innerText.trim()) window.__said.push(region.innerText.trim());
    }
  };
  const start = () => new MutationObserver((changes) => changes.forEach((change) => {
    change.addedNodes.forEach(hear);
    if (change.type === 'characterData') hear(change.target);
  })).observe(document.documentElement, { childList: true, subtree: true, characterData: true });
  if (document.documentElement) start();
  else addEventListener('DOMContentLoaded', start);
}
"""


def clean(text):
    """Collapse whitespace and drop invisible characters, which can make an empty name look filled."""
    return re.sub(r"[\u200b-\u200f\u2060\ufeff\s]+", " ", text or "").strip()


class Keyproof:
    def __init__(self, url, answers, done, max_pages=30):
        self.answers = answers
        self.done = re.compile(done)
        self.max_pages = max_pages
        self.findings = {}
        self.key_presses = 0
        self.path = []

        # Chrome refuses to start as root (for example in a container) with its sandbox on.
        as_root = hasattr(os, "geteuid") and os.geteuid() == 0
        self.playwright = sync_playwright().start()
        self.browser = self.playwright.chromium.launch(
            channel="chrome", args=["--no-sandbox"] if as_root else []
        )
        self.page = self.browser.new_page(viewport={"width": 1280, "height": 900})
        self.page.add_init_script(f"({RECORD_ANNOUNCEMENTS})()")
        self.page.goto(url)
        self.page.wait_for_timeout(2500)
        self.cdp = self.page.context.new_cdp_session(self.page)

    # Input: key presses are the only thing ever sent to the page.

    def press(self, key, wait=120):
        self.page.keyboard.press(key)
        self.key_presses += 1
        self.page.wait_for_timeout(wait)
        control = self.focused()
        if control:
            self.inspect(control, key)
        return control

    def type(self, text):
        self.page.keyboard.type(text)
        self.key_presses += len(text)
        self.page.wait_for_timeout(200)

    # Reading the page: names and roles come from Chrome's accessibility tree.

    def focused(self):
        try:
            control = self.page.evaluate(DESCRIBE_FOCUS)
        except Exception:  # the page was changing; try once more
            self.page.wait_for_timeout(500)
            control = self.page.evaluate(DESCRIBE_FOCUS)
        if not control:
            return None

        handle = self.cdp.send("Runtime.evaluate", {"expression": "document.activeElement"})
        nodes = self.cdp.send(
            "Accessibility.getPartialAXTree",
            {"objectId": handle["result"].get("objectId"), "fetchRelatives": False},
        )["nodes"]
        node = nodes[0] if nodes else {}
        state = {p["name"]: p["value"].get("value") for p in node.get("properties", [])}
        control.update(
            name=clean(node.get("name", {}).get("value")),
            description=clean(node.get("description", {}).get("value")),
            role=node.get("role", {}).get("value", ""),
            pressed=state.get("pressed"),
            checked=state.get("checked"),
        )
        return control

    def lines(self):
        text = self.page.evaluate("() => document.body.innerText")
        return [line.strip() for line in text.split("\n") if line.strip()]

    def heading(self):
        return self.page.evaluate(
            "() => [...document.querySelectorAll('h1,h2')].map((h) => h.innerText).join(' ')"
        )

    def location(self):
        path = re.sub(r"^https?://[^/]+", "", self.page.url)
        return re.sub(r"[0-9a-f]{8}-[0-9a-f-]{27}", ":id", path)

    # Checks

    def report(self, kind, what, detail):
        self.findings.setdefault((kind, self.location(), what), detail)

    def inspect(self, control, key):
        name, radio = control["name"], control["radio"]
        if control["role"] in CONTROL_ROLES and not name:
            what = control["role"] + (" (dropdown)" if control["popup"] else "")
            self.report("unnamed", what, "a screen reader can only say the control type")
        if control["missing"] and control["popup"]:
            missing = ", ".join(control["missing"])
            self.report("broken-label", name or "unnamed dropdown", f"{missing} does not exist")
        if key.startswith("Arrow") and radio and radio["selected"] and not radio["onSelected"]:
            self.report(
                "lost-focus",
                radio["group"],
                f"selected {radio['selected']!r} but focus stayed on {name!r}",
            )

    def submit(self):
        """Press the page's next button. Returns True if the page moved on."""
        if not self.tab_to(NEXT_BUTTON):
            return False
        url, before = self.page.url, self.lines()
        self.page.evaluate("() => { window.__said = []; }")
        self.press("Enter", 1800)
        if self.page.url != url:
            return True

        said = " ".join(self.page.evaluate("() => window.__said || []"))
        control = self.focused() or {}
        for line in self.lines():
            is_new_error = line not in before and len(line) < 140 and ERROR_WORDS.search(line)
            if is_new_error and line not in said and line not in control.get("description", ""):
                where = control.get("name") or "the page body"
                self.report("silent-error", line, f"nothing announced, focus on {where!r}")
        return False

    # Filling in the form

    def tab_to(self, pattern, limit=150):
        for _ in range(limit):
            control = self.focused()
            if control and re.search(pattern, control["name"], re.I):
                return control
            self.press("Tab")
        return None

    def answer(self, question, default=None):
        for pattern, value in self.answers.items():
            if re.search(pattern, question, re.I):
                return value
        return default

    def fill(self):
        """Tab through the page once, answering each control by its role."""
        seen, answered_groups, used = set(), set(), {}
        picked_tile = False
        gaps = 0

        def next_value(name, value):
            """A list holds one answer per person, in order."""
            if not isinstance(value, list):
                return value
            index = used.get(name, 0)
            used[name] = index + 1
            return value[min(index, len(value) - 1)]

        self.page.evaluate("() => window.scrollTo(0, 0)")
        for _ in range(170):
            control = self.press("Tab")
            if not control:  # focus left the page
                gaps += 1
                if gaps > 2:
                    break
                continue
            if control["key"] in seen:
                if gaps:
                    break
                continue
            seen.add(control["key"])
            name, role, radio = control["name"], control["role"], control["radio"]

            if role == "textbox" and not control["value"]:
                value = next_value(name, self.answer(name))
                if value is not None:
                    self.type(str(value))
            elif control["popup"] == "listbox":
                fallback = self.answer(self.heading())
                value = next_value(name, self.answer(name or self.heading(), fallback))
                if value is None:
                    continue
                self.press("Enter", 400)
                if value:
                    self.type(value)
                else:
                    self.press("ArrowDown")
                self.press("Enter", 400)
            elif role == "checkbox" and control["checked"] != "true":
                if self.answer(name) is not False:
                    self.press("Space")
            elif radio and radio["selected"] is None and radio["group"] not in answered_groups:
                answered_groups.add(radio["group"])
                wanted = self.answer(radio["group"], "No")
                for _ in range(4):
                    now = self.press("ArrowRight", 300)
                    if now and now["radio"] and now["radio"]["selected"] == wanted:
                        break
            elif control["pressed"] == "false" and not picked_tile:
                picked_tile = True
                self.press("Enter")

    def run(self):
        for _ in range(self.max_pages):
            self.path.append(self.location())
            if self.done.search(self.page.url):
                break
            if self.submit():  # try it empty first, to see whether errors are announced
                continue
            self.fill()
            if not self.submit():
                self.report("stuck", "form not finished", "could not get past this page by keyboard")
                break

        finished = bool(self.done.search(self.page.url))
        self.browser.close()
        self.playwright.stop()
        return {
            "finished": finished,
            "pages": len(self.path),
            "key_presses": self.key_presses,
            "path": self.path,
            "findings": [
                {"kind": kind, "page": page, "what": what, "detail": detail}
                for (kind, page, what), detail in self.findings.items()
            ],
        }


def main():
    parser = argparse.ArgumentParser(description="Try to finish a web form using only the keyboard.")
    parser.add_argument("url")
    parser.add_argument("answers", help="JSON file of made-up answers")
    parser.add_argument("--done", required=True, help="pattern found in the last page's address")
    parser.add_argument("--out", help="write the full report to this file")
    args = parser.parse_args()

    with open(args.answers) as file:
        answers = json.load(file)
    result = Keyproof(args.url, answers, args.done).run()

    status = "FINISHED" if result["finished"] else "NOT FINISHED"
    print(f"{status} by keyboard: {result['pages']} pages, {result['key_presses']} key presses, "
          f"{len(result['findings'])} findings")
    for finding in result["findings"]:
        print(f"  [{finding['kind']}] {finding['page']}: {finding['what']}\n      {finding['detail']}")
    if args.out:
        with open(args.out, "w") as file:
            json.dump(result, file, indent=2)


if __name__ == "__main__":
    main()
