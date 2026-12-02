# Steed's design system

One set of design tokens and a few shared components make every Steed
surface look and behave alike: Settings, Style, the management pages, the
agent panel, New Tab, menus, dialogs and popovers. The tokens live in one
file, `ui/web/root.css`, which every Steed page loads first (New Tab,
Welcome and your own pages too); the components build on them.

Your own look still wins. The roles are made from the palette people and
agents already style (`--bg`, `--surface`, `--ink`, `--muted`,
`--border`, `--accent` and the rest, from Style's colours, the New Tab
photo or your own CSS), so changing one of those changes every role built
on it. Any token can also be set directly in Style's CSS, for example
`:root { --radius-card: 6px; --row-menu: 28px; }`.

## Type

| Token | Value | Use |
|---|---|---|
| `--font-ui` | Mona Sans (or the desktop's font: Style → Typeface) | All interface text |
| `--font-title` | Mona Sans SemiExpanded | Page and dialog titles |
| `--font-display` | Mona Sans Expanded | Display only: the New Tab name, the largest titles |
| `--font-serif` | Georgia, Iowan Old Style, Noto Serif | Reader view and long answers |
| `--font-mono` | the desktop's monospace | Code, technical details |
| `--text-xs` | 12px | Meta, captions, shortcuts: the smallest text anywhere |
| `--text-sm` | 13px | Body text of the interface |
| `--text-md` | 15px | Emphasis, card titles |
| `--text-lg` | 17px | Sub-sections |
| `--text-xl` | 20px | Sections, dialog titles |
| `--text-2xl` | 30px | Page titles |
| `--text-3xl` | 44px | Display |
| `--weight-text` | 450 | Text |
| `--weight-label` | 600 | Labels, buttons, headings |
| `--weight-display` | 700 | Titles and display |

Times, sizes, counts and zoom use tabular numerals
(`font-variant-numeric: tabular-nums`), so they don't jitter as they change.
Nothing is set below 12 px (a test checks every shared and page stylesheet).

## Colour roles

| Token | Built from | Use |
|---|---|---|
| `--canvas` | `--bg` | The page |
| `--raised` | `--surface` | Cards, fields |
| `--overlay` | `--surface` (dark: 6% lighter) | Menus, popovers, dialogs |
| `--line-subtle` | `--border` at 55% | Dividers inside a card |
| `--line-strong` | `--border` | Edges of fields and cards |
| `--text-primary` | `--ink` | What you read |
| `--text-secondary` | between `--ink` and `--muted` | Descriptions, help |
| `--text-tertiary` | `--muted` | Meta, shortcuts, placeholders |
| `--accent-fill` | `--accent` | Primary buttons, switches, selection (text on it: `--on-accent`) |
| `--accent-text` | `--accent`, clamped | Links and accent text |
| `--accent-soft` | `--accent` at 14% | Chosen rows, highlights |
| `--accent-glow` | `--accent` at 24% | Focus glow, the jump-to highlight |
| `--danger`, `--danger-soft` | `--error`, `--error-bg` | Destructive actions, errors |
| `--warning`, `--warning-soft` | `--warning`, `--warning-bg` | Warnings |
| `--success`, `--success-soft` | `--green`, `--green-soft` | Saved, connected |
| `--agent`, `--agent-soft` | a warm violet of its own | What an agent made or is doing |

Every text role (primary, secondary, tertiary and `--accent-text`) reads at
4.5:1 or more on canvas, raised and overlay, in light and dark, and on the
colours taken from any New Tab photo (`ui.chrome_style.page_colors` clamps
`--muted` and the photo's accent against all three). An accent the person
picks is kept as chosen for buttons, with `--on-accent` text that reads on
it; as text it is moved just far enough to read (`--accent-text`, written by
`services.page_style.PageStyle.css`). Never use OS blue: every highlight is
the accent.

Incognito is a theme built from the same roles: a plum canvas and a violet
accent (`services.page_style.incognito_style`).

## Shapes

| Token | Value | Use |
|---|---|---|
| `--radius-chip` | 6px | Chips, checkboxes, small tags |
| `--radius-control` | 10px | Inputs, buttons, menu rows, list items |
| `--radius-card` | 14px | Menus, popovers, cards |
| `--radius-sheet` | 20px | Dialogs, sheets, the page card |
| `--radius-full` | 999px | Pills, switches, avatars only |

Focus rings follow the element's own corners plus 2 px: `--focus-ring`
(2 px of `--accent-fill`) at `--focus-offset` (2px).

## Depth and materials

| Token | Value | Use |
|---|---|---|
| `--elevation-1` | 0 1px 2px, 8% | Cards at rest, the current tab |
| `--elevation-2` | 0 8px 24px, 16%, a 1px lit top edge | Menus, popovers |
| `--elevation-3` | 0 24px 64px, 28% | Modal dialogs |
| `--scrim` | black at 40% | Behind a modal dialog |
| `--scrim-blur` | 8px | The scrim's blur |
| `--glass-blur`, `--glass-saturate` | 24px, 1.4 | Glass: chrome, menus, popovers |
| `--glass-fill`, `--glass-edge` | the overlay at 88%, a 10% hairline | |

Dark mode deepens the three shadows (they are what separates layers there).

## Motion

| Token | Value | Use |
|---|---|---|
| `--motion-micro` | 120ms | Hover, focus, presses |
| `--motion-popover` | 190ms | Menus and popovers opening |
| `--motion-exit` | 160ms | Anything closing |
| `--motion-panel` | 260ms | Panels and sheets |
| `--motion-theme` | 400ms | Light/dark and colour changes cross-fade |
| `--ease-enter` | cubic-bezier(.2, .8, .2, 1) | Entering |
| `--ease-exit` | cubic-bezier(.4, 0, 1, 1) | Leaving |
| `--popover-scale` | .96 | Popovers grow from this, at their anchor |

With less motion (the desktop's reduce-motion setting, or Settings → View →
Motion: Minimal) the durations drop to 120 ms and `--popover-scale` to 1:
short fades, nothing moves.

## Density

| Token | Compact | Comfortable | Airy |
|---|---|---|---|
| `--row` | 28px | 34px | 42px |
| `--row-menu` | 28px | 32px | 38px |
| `--space` | 8px | 12px | 16px |
| `--space-card` | 12px | 20px | 28px |

The page's `data-density` attribute picks the column.
