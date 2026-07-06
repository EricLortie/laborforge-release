# Discovery shell components

Small, **presentational** building blocks for public discovery cards. Prefer importing from the barrel:

```ts
import {
  DiscoveryCardShell,
  DiscoveryCardFooter,
  DiscoveryStatusRow,
  DiscoveryInsetPanel,
  DiscoveryMetricsPanel,
  buildDiscoveryGameCardGlossProps,
  discoveryCatalogTileContainerSx,
  type DiscoveryCardLayoutMode,
} from '../shell'
```

`buildDiscoveryGameCardGlossProps` + `discoveryCatalogTileContainerSx` pair with `getCardConfig()` for standard `GameCard` discover grid tiles (see main doc).

Full contract, layout modes, and migration notes: [docs/features/DISCOVERY_CARD_SHELL.md](../../../../../docs/features/DISCOVERY_CARD_SHELL.md)
