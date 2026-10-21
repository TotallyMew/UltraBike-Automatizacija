# Orbea hidden model discovery

Verified on 20 October 2026 against the nine product pages supplied by the
operator. All 33 supplied SKUs belong to alternate configurations exposed by
the product page, rather than its default autocomplete code.

| Product page | Default code | Alternate code | Required frame selection |
| --- | --- | --- | --- |
| [ONNA 50](https://www.orbea.com/en-za/onna-50) | U201TTCC | U205TTCC | 29-inch wheels |
| [ONNA 40](https://www.orbea.com/en-lb/onna-40) | U202TTCC | U206TTCC | 29-inch wheels |
| [ONNA 20](https://www.orbea.com/en-si/onna-20) | U203TTCC | U207TTCC | 29-inch wheels |
| [RALLON E10](https://www.orbea.com/en-ie/rallon-e10) | U250TTCC | U253TTCC | 450 mm chainstay |
| [RALLON E-TEAM](https://www.orbea.com/en-nl/rallon-e-team) | U251TTCC | U254TTCC | 450 mm chainstay |
| [RALLON E-LTD](https://www.orbea.com/en-gb/rallon-e-ltd) | U252TTCC | U255TTCC | 450 mm chainstay |
| [RALLON D-LTD](https://www.orbea.com/en-au/rallon-d-ltd) | U257TTCC | U258TTCC | 450 mm chainstay |
| [RALLON ENDURO](https://www.orbea.com/en-us/rallon-enduro) | U911TTCC | U912TTCC | 450 mm chainstay |
| [RALLON DH](https://www.orbea.com/en-us/rallon-dh) | U913TTCC | U914TTCC | 450 mm chainstay |

The E-TEAM and E10 remain distinct builds. U251's selectable sibling is U254;
U253 is the selectable sibling of U250. Matching uses those exact published
codes, rather than assuming two similar Rallon names are interchangeable.

## What changed

Exact TTCC autocomplete results remain the first route to a match. A missing
code now triggers bounded model-name candidate discovery. Known matching pages
for the same complete build are also inspected for their explicitly selectable
related models. An ONNA 50 does not trigger visits to ONNA 40/20 pages, and a
RALLON E10 does not trigger visits to E-TEAM or other RALLON builds.
The title locates a candidate; the page's product metadata and model selector
must publish the exact requested code before it becomes a match. Frame
compatibility lists and unrelated recommendations are excluded.

The 21 October performance correction keeps direct code hits free of product-page
visits. Name fallback runs in at most three countries, with at most three candidate
page attempts per complete build/year during a run. Successful pages, failed page
attempts and completed/failed name queries are reused. Exact TTCC searches retain
their original full country/language coverage and still stop at the first hit.
The fallback limit is included in an unmatched row's note; a known additional
product URL can be supplied using Add product.

Each country search, name fallback and candidate-page visit is reported before
it starts. These messages appear in the collection log and are immediately flushed
to `website-lookup.log` inside the saved run directory. This fixes the previous
silence while a single TTCC spent a long time inside the regional loop. The
correction keeps lookup version 3, so restarting and resuming retains already
completed lookups from the interrupted run.

The Orbea browser count now also controls matching. With 2–4 selected, independent
complete builds are checked in parallel; a TTCC's colour/size variants and its
related wheel-size/chainstay configurations stay in one browser. Pimbo scanning
remains in the connected browser. Completed matches are merged and saved as they
arrive, and a final review shares discovered configuration codes across workers.
Full country code coverage and bounded name fallback remain unchanged. Progress
counts unique TTCC queries, and worker log lines identify their browser.

After the initial pass, earlier misses are revisited against later verified
matches. This also works when rechecking a selected subset of a saved scan:
other saved and manually added matches can supply candidate pages. Lookup version
3 stops older negative search results from being reused as final conclusions.

Each collected product is bound to its own TTCC. Component specifications and
photo metadata come from that selected model's published payload. Photos and
component caches separate distinct codes sharing a URL. Geometry and size-guide
captures explicitly select the correct model and use separate checkpoint keys.
This is necessary for ONNA: the 27.5-inch and 29-inch models publish different
geometry data. The external product URL remains the real Orbea URL.

The workbook includes a **Configurator Matches** sheet recording the SKU, model
code, frame selection and source URL. The usual five-column Matches sheet keeps
its existing format for imports and model copying.

## Existing scans and the supplied products

Load the saved collection and recheck the unmatched products with the existing
lookup/download action. A completed old scan is not rewritten automatically just
because the app starts. Alternatively, import
[Orbea-hidden-configurations.xlsx](Orbea-hidden-configurations.xlsx) through
**Add product → Import Excel** to add the 33 verified mappings immediately. This
file contains the exact supplied SKU/name combinations; column D records the
frame selection, and column F records source limitations. No Pimbo products were
modified during investigation or testing.

## Published source gap

U258TTCC is a confirmed, selectable 450 mm RALLON D-LTD, with published sizes,
colours and a standard image template. On the inspected Australian page, its
related-product payload contains no component list, component groups or sidebar
component metadata. The 442 mm U257 payload is populated. The app retains U258 as
a confirmed match, reports missing source specifications as a collection error,
and does not substitute U257 components. Photos that require missing component
layers can likewise need review. Other enabled collection stages can proceed.

## Validation

All nine default-to-alternate mappings and all 33 supplied size/colour SKUs were
checked against the live public page data. Model-name search was also exercised
live: “Rallon E10” returned the default U250 page, which publishes U253 as its
450 mm alternative. The generated recovery workbook was read by the app's actual
manual Excel importer: 33 valid rows and no issues.

Offline coverage checks exact-code proof, false positives from recommendations
and compatibility lists, candidate reuse, late recovery, separate caches,
configuration selection, variant-specific specs and image metadata, incomplete
source handling, legacy photo downloads, JSON containing component HTML entities,
report output and saved-run retries. The broader GUI suite still has the existing
QFluentWidgets theme/FlowLayout lifetime failure; this change does not alter that
layout code.

Performance regression coverage simulates 94 countries and large name-search
result lists, enforces the three-query/three-page bounds, excludes other trims,
checks failure reuse and verifies log messages reach both the UI callback and
the saved file before a country search starts. These are operation-count checks,
not a live estimate of a full scan's duration.
