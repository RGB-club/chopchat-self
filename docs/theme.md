# Chat theme

The stack runs Open WebUI with its **stock identity** — default name, colours,
logo, favicon and splash. `branding/custom.css` is intentionally empty, so the
chat looks like upstream Open WebUI.

## Optional brand skin

`branding/custom-brand.css.example` holds the ChopChat palette (the website's
dark neutrals plus its accent on the send button, toggles, links and focus
rings). It is **not applied**. Open WebUI's licence and published guidelines
treat a deployment-level colour scheme and the app name as branding; above 50
end users in any rolling 30-day period that needs an enterprise licence or
written permission — see [THIRD-PARTY-NOTICES.md](../THIRD-PARTY-NOTICES.md).

To opt in, copy it to a file of your own and point `OWUI_CUSTOM_CSS` at it
(a copy, not the tracked file, so `git pull` cannot conflict):

```bash
cp branding/custom-brand.css.example my-theme.css
# .env
OWUI_CUSTOM_CSS=./my-theme.css

docker compose up -d open-webui
```

The quickest change is the `--brand-accent` variables at the top; the
`--color-gray-*` ramp recolors the whole interface.

## Use your own stylesheet

Point `OWUI_CUSTOM_CSS` in `.env` at your own file and recreate the container
(a copy, not an in-place edit, so `git pull` cannot conflict):

```bash
# .env
OWUI_CUSTOM_CSS=./my-theme.css

docker compose up -d open-webui
```

To get Open WebUI's stock look, point `OWUI_CUSTOM_CSS` at an empty file (or
leave the default `branding/custom.css`).

Layout is yours to change. **Colour, name and logo** are treated as Open WebUI
branding: its [guidance](https://docs.openwebui.com/brand) prohibits rebranding
or co-branding once a deployment exceeds 50 end users in a rolling 30-day
period, absent an enterprise licence or written permission. That covers
`WEBUI_NAME` and the optional accent palette.

## After an Open WebUI upgrade

The optional skin's gray ramp uses Open WebUI's own variables and survives
upgrades. Its accent rules target a few elements by id and role. If you opt in
and the send button or toggles lose the accent after an upgrade, update those
selectors.