# data/

* `demo_models/` - the platform's demo 3D models, one or more per category: `SUN-DEMO-01/02` (sunglasses),
  `CAP-DEMO-01`, `HAT-DEMO-01` (headwear), `EAR-DEMO-01/02` (earrings), `DRS-DEMO-01`, `TOP-DEMO-01/02` (clothing), and
  `manifest.json` (category, size, default placement). Merchants can copy them onto their products from the dashboard.
  `python -m tryon models3d demo-categories` rebuilds the hats, earrings and garments (the sunglasses are kept as they are).
