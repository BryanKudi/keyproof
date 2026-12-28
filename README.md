# keyproof

A Python tool that tries to finish a web form using only the keyboard, and reports what gets in the way for people who use a keyboard or a screen reader.

I built it for public-benefit applications, where a form you can't finish can mean help you never get.

## What it reports

| Finding | Meaning |
|---|---|
| `unnamed` | A control with no name a screen reader could say |
| `broken-label` | A control whose label points at an element that doesn't exist |
| `silent-error` | An error shown on screen that is never announced |
| `lost-focus` | An arrow key selected one radio button, but focus stayed on another |
| `stuck` | The form can't be finished by keyboard |

## First result

I ran it on a local copy of [MyFriendBen](https://github.com/MyFriendBen/benefits-calculator), an open-source benefits screener. It finished the form and reported 24 findings, which came down to three problems:

1. The State, County and Referral Source dropdowns weren't connected to their labels. I confirmed the State one on the live site with VoiceOver and opened a [pull request](https://github.com/MyFriendBen/benefits-calculator/pull/2261).
2. Form errors appear on screen but aren't announced.
3. On the income Yes/No questions, changing the answer with an arrow key leaves focus on the old answer.

## Run it

Needs Python 3 and Google Chrome.

```
pip install playwright
python3 selftest.py
python3 keyproof.py http://localhost:3000/ answers_nc.json --done results
```

Run it only against a copy of an app on your own machine, with made-up answers. Never use it on a live benefits site, because it fills in and submits the form.

`answers_nc.json` matches questions to answers. A list holds one answer per household member, in order. `--done` is a word in the address of the form's last page.

## How it works

It presses Tab, reads the focused control's name and role from Chrome's accessibility tree, and answers it from the file. On each page it presses Continue before filling anything in, to see whether the errors are announced.

`selftest.py` checks it against nine small forms: four that work, and five that each have one known problem.

## Limits

- Tested on one real app so far.
- It reads Chrome's accessibility tree, which is not the same as testing with a screen reader. Confirm findings with a real one.
- It doesn't check color contrast, reading order, or whether focus is visible.
- It follows fixed rules. Next, I want to try letting an AI model choose each key press and compare it with the rules.
