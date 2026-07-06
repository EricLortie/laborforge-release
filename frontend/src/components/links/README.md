# `components/links` — reusable link rendering

GameTheme-based primitives for rendering a set of links anywhere — profiles,
agents, ecosystems, the donate page. Backed by the `entity_links` /
`link_platforms` system; see [docs/architecture/ENTITY_LINKS.md](../../../../docs/architecture/ENTITY_LINKS.md)
for the full data flow.

## Usage

```tsx
import { LinkList } from '../components/links'

// Compact icon strip (profile header):
<LinkList links={profile.links} mode="icons" pinnedOnly />

// Full cards with unfurl previews (default):
<LinkList links={ecosystem.links} mode="cards" />

// Labelled buttons (CTAs / donate "support via"):
<LinkList links={supportLinks} mode="buttons" />
```

A single link:

```tsx
import { LinkCard } from '../components/links'
<LinkCard link={link} />
```

## What's here

| export | purpose |
|---|---|
| `LinkList` | renders a set of links in a `mode`: `icons` \| `cards` \| `list` \| `buttons` |
| `LinkCard` | one link as a `GameCard` (favicon/icon + label + handle, + unfurl thumbnail/description when present) |
| `DisplayLink`, `LinkMetadata`, `LinkPlatformInfo`, `LinkDisplayMode` | types |
| `getLinkIcon` / `getLinkLabel` / `getLinkHandle` / `getLinkTooltip` / `sortLinks` | presentation helpers |

## `DisplayLink`

The renderable shape. The backend `PublicEntityLink` payload is structurally
assignable, so API data flows straight in. `metadata` (Open Graph unfurl) and
`color` (accent) are optional; when `metadata.image_url` / `favicon_url` are
present, `LinkCard` shows the rich preview, otherwise it falls back to the
platform icon + label.

## Icons

`presentation.tsx` resolves an icon by platform **slug** first, then by
**category**, then a generic link icon — so an unmapped platform always renders.
To improve a platform's icon, add it to `slugToIcon` / `categoryToIcon` there.

## Note

`components/public/profile/EntityLinks.tsx` is a thin back-compat wrapper over
`LinkList` (preserves the older `variant` API for existing profile call sites).
New surfaces should use `LinkList` / `LinkCard` directly.
