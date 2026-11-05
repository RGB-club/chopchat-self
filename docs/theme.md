# Chat theme

The stack styles Open WebUI in ChopChat colors: the website's dark neutrals and
its accent on the send button, toggles, links and focus rings. It is a plain
stylesheet, [branding/custom.css](../branding/custom.css), mounted into the
Open WebUI container. Open WebUI loads it on every page; nothing else in
Open WebUI is changed.

## Dark by default

Open WebUI keeps the theme in the browser (`localStorage.theme`) and has no
server-side default — `DEFAULT_INTERFACE_SETTINGS` does not cover Theme — so
the stack cannot choose the starting theme. On a fresh browser Open WebUI
falls back to the system appearance, which on a light desktop is light.

The **plugin window** seeds dark for you: the ChopChat companion (the chat in
TouchDesigner) sets `localStorage.theme = 'dark'` on the chat origin before
Open WebUI's own head script runs, so the chat opens in the website's dark look
whether it loads the hosted chat or this stack. A theme picked in
Settings → Interface still wins.

In a plain browser, pick **Dark** (or **OLED Dark**) once in
Settings → Interface; Open WebUI remembers it on that browser.


## Use your own

Point `OWUI_CUSTOM_CSS` in `.env` at your own file and recreate the
container:

```bash
# .env
OWUI_CUSTOM_CSS=./my-theme.css

docker compose up -d open-webui
```

Start from a copy of `branding/custom.css` rather than editing it in place,
because `git pull` would conflict with your edits. The quickest change is
the `--brand-accent` variables at the top. The `--color-gray-*` ramp
recolors the whole interface.

To get Open WebUI's stock look, point `OWUI_CUSTOM_CSS` at an empty file.

Keep the Open WebUI name and logo as they are. The
[Open WebUI license](https://docs.openwebui.com/license) limits removing or
replacing its branding. Colors and layout are yours to change.

## After an Open WebUI upgrade

The gray ramp uses Open WebUI's own variables and survives upgrades. The
accent rules target a few elements by id and role. If the send button or
toggles lose the accent after an upgrade, update those selectors.
