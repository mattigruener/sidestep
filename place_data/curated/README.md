# Curated dataset

`cambridge_local_first_locations.csv`: one row per physical location (177) of the businesses listed in Cambridge
Local First's printed *Small Business Shopping Guide* (Summer 2026, Issue 02), which CLF gave to the team. The
guide's own descriptions are not included.

| column | meaning |
|---|---|
| `name`, `category`, `neighborhood`, `address` | as printed in the guide |
| `in_cambridge` | False for online-only businesses and addresses in other towns |
| `website`, `instagram`, `phone` | as printed |
| `black_business_network` | marked as a Cambridge-Somerville Black Business Network member |
| `family_owned_stated` | the guide says the business is family-owned or names the generations |
| `source_page` | page in the guide |
| `location_address`, `lat`, `lon` | this location, geocoded against the city's address points (`scripts/geocode.py`) |
| `geocode_match` | `exact`, `nearest_number`, `not_found` or `no_address` |

Listings are self-identified independent, locally owned businesses that chose to appear in the guide, so a business
that isn't listed tells you nothing.
