# Factor supplier automation assessment

Checked: 20 October 2026.

The Excel-led collector and copying workflow has since been implemented; see
[factor-workflow.md](factor-workflow.md) for usage and the verified ONE scope.

Factor is a good candidate for a supplier workflow. Catalogue discovery,
descriptions, published photographs, geometry, frame specifications, selected
build specifications and manuals can be collected. Reliable matching to Pimbo
and interpretation of configuration-dependent components need dedicated logic.

## What was checked

All 18 entries in the current [All Bikes catalogue](https://factorbikes.com/bikes)
were opened, including the four special-edition pages. Their European storefront
counterparts were inspected in a live browser. Geometry sections were expanded
across the 14 regular model pages. Complete-bike builders were inspected for ONE,
ELARA, LANDO XC FOX, SLiCK, MONZA Rapha and HANZO Track Paris; representative
groupset/wheel tables and colour/size changes were exercised.

This document records the feasibility assessment. Public page content and
rendered controls were inspected; a supplier API, dealer inventory
feed and correspondence with actual Pimbo Factor SKUs have not been verified.

## Model-by-model coverage

Sizes below are the published geometry-table headings observed during the visit,
not a statement that every combination is in stock. A dash means the model page
did not expose a geometry table; it does not establish that geometry is unavailable
elsewhere. Links point to the corresponding public model pages; the live checks
used `eu.factorbikes.com`.

| Category | Model | Geometry sizes observed | Collection considerations |
| --- | --- | --- | --- |
| Road | [ONE](https://factorbikes.com/bikes/one) | 47, 52, 54, 56, 58 | Geometry and colour presentation on model page; frame/build data in builder. |
| Road | [OSTRO VAM](https://factorbikes.com/bikes/ostro-vam) | 45, 49, 52, 54, 56, 58, 61 | Expandable frame specs and geometry; gallery contains different colours and views. |
| Road | [MONZA](https://factorbikes.com/bikes/monza) | 45, 49, 52, 54, 56, 58, 61 | Expandable specs/geometry and separate package/complete-bike builders. |
| Road | [O2 VAM](https://factorbikes.com/bikes/o2-vam) | 45, 49, 52, 54, 56, 58, 61 | Geometry has additional fit-related rows; preserve the complete published table. |
| Gravel | [ELARA](https://factorbikes.com/bikes/elara) | 49, 52, 54, 56, 58, 61 | Newer page layout; selected build has separate frame and groupset sections. |
| Gravel | [SARANA](https://factorbikes.com/bikes/sarana) | 49, 52, 54, 56, 58 | Account for rigid/suspension compatibility and selected equipment rather than assuming one configuration. |
| Gravel | [ALUTO](https://factorbikes.com/bikes/aluto) | 49, 52, 54, 56, 58, 61 | Expandable specs/geometry; distinguish front/rear tyre clearance and actual fitted tyre size. |
| Mountain | [LANDO XC FOX](https://factorbikes.com/bikes/lando-xc-fox) | S, M, L, XL | Geometry header identifies 120 mm travel. Builder exposes seatpost, crank and MTB cockpit choices. |
| Mountain | [LANDO HT](https://factorbikes.com/bikes/lando-ht) | XS, S, M, L | Geometry header identifies 110 mm travel. Rigid-fork and suspension configurations must remain distinct. |
| TT / triathlon | [ONE SP](https://factorbikes.com/bikes/one-sp) | 47, 52, 54, 56, 58 | Newer layout; treat TT cockpit and extension equipment separately from ONE road builds. |
| TT / triathlon | [SLiCK](https://factorbikes.com/bikes/slick) | 48, 52, 54, 56, 58 | Sample complete-bike builder has Specs, Groupset Specs, Wheelset Specs and Geometry. |
| TT / triathlon | [HANZO](https://factorbikes.com/bikes/hanzo) | S, M, L, XL | Geometry includes pad stack/reach and other fit rows; first row lacks the usual SIZE label. |
| Track | [HANZO Track](https://factorbikes.com/bikes/hanzo-track) | S/M, M/L | Preserve compound size labels; do not split them into separate sizes. |
| Track | [RAIDEN](https://factorbikes.com/bikes/raiden-track) | XS, S, M, L | Separate track-specific specifications from road/TT conventions. |
| Special edition | [MONZA Rapha 2026](https://factorbikes.com/bikes/factor-monza-rapha-edition-2026) | — on model page | Complete-bike builder exposes all four specification/geometry sections. Size changes alter configuration notes. |
| Special edition | [ONE SpongeBob / Patrick Star](https://factorbikes.com/bikes/factor-one-spongebob-edition-2026) | — on model page | Descriptions and distinct character-specific studio photographs are accessible. No builder link was exposed on the inspected model page. |
| Special edition | [Bugatti Factor ONE](https://factorbikes.com/bikes/bugatti-factor-one) | — on model page | Expandable specification table and gallery; unique fork, wheels and components prohibit blind inheritance from standard ONE. |
| Special edition | [HANZO Track Paris](https://factorbikes.com/bikes/hanzo-track-paris-edition) | — on model page | Dedicated builder offers size selection and a 15-row frame/equipment table; no separate geometry/groupset section was exposed there. |

## What can be automated

| Output | Feasibility | Required handling |
| --- | --- | --- |
| Model/build catalogue and URLs | High | Discover model links from All Bikes and build links from each model. Deduplicate repeated carousel links. Keep frameset packages, packages with wheels and complete bikes distinct. |
| Descriptions and feature sections | High | Collect relevant model/edition headings and paragraphs as source HTML. Exclude menus, reviews, newsletter forms and related-product cards. Feed the existing description/translation workflow. |
| Product photographs | High, with matching checks | Collect existing studio/gallery images and the selected builder image. Associate them with edition, colour and build; deduplicate repeated slides. Retain available view names/order. Do not use action photographs as default catalogue images. |
| Geometry data and table images | High for regular models | Open Geometry, wait for actual table content, retain diagram, headers, units and every row. Save structured data plus a full table capture. Table formats differ across road, MTB and TT. |
| Frame/platform attributes | High where published | Read the Specs table on the model page or builder. Map material, fork, axles, brake standard, wheel size, clearances and other explicit fields. Preserve source context and missing values. |
| Selected-build components | High for published fields | Read Groupset Specs, Wheelset Specs and Configuration Notes after selecting the required configuration. These tables are useful but are not necessarily a complete bill of materials. |
| Colour, size, wheelset and fitting options | High for discovery | Enumerate the rendered controls, retaining labels and values. Record selections and derived defaults, not just all available options. Different builders expose different controls. |
| Manuals and measurement guide | High | Associate official linked documents with the correct model/generation. Some manuals are direct asset files, others use Google Docs links. |
| Pimbo preparation/upload | Good reuse opportunity | Add a Factor-specific collector/package adapter to the shared supplier workflow. Reuse verified SKU lookup, Draft checks, selected stages, browser ownership, saved progress and save verification. |
| Public prices | Possible, optional | Record storefront, currency, selected build/options and observation time. Do not substitute a family-level starting price for a specific build price. |
| Automatic Pimbo SKU matching | Unverified | The builders inspected did not display a SKU field. Do not assume an Orbea-like code system or that website variants equal distributor/Pimbo SKUs. |
| Exact inventory or delivery dates | Not established | The observed generic delivery message is not a per-SKU inventory feed or guaranteed delivery date. |
| Universal rider-height/CM chart | Not established | Factor's Size Guide requests measurements for a personalised recommendation. Geometry is available, but it is not a published universal rider-height chart. |

## Important findings from live configuration checks

1. **Components can depend on size.** On the European MONZA Rapha Shimano
   Ultegra builder, size 45 displayed 165 mm cranks and a 360 mm / 80 mm cockpit.
   Selecting size 56 changed the notes to 170 mm cranks and 400 mm / 110 mm.
   Cache these values by configuration, not just model or groupset.
2. **A groupset name alone is not enough.** The sampled ONE Ultegra builder
   published 52/36T chainrings and an 11–34T cassette; MONZA Rapha Ultegra
   published 52/36T and 11–30T. Do not apply one Shimano Ultegra template globally.
3. **Labels need interpretation.** A Groupset Specs row labelled CRANK may
   contain chainring tooth counts, while Configuration Notes supplies the crank
   arm length in millimetres. These belong to different Pimbo fields.
4. **Weight and dimensions have scope.** A frame weight, wheelset weight,
   maximum tyre clearance, recommended tyre size and fitted tyre size are
   different facts. Keep each attached to its actual source component.
5. **The rendered page matters.** Some expandable sections and their contents
   were available in the live browser even when the text-only page extraction
   omitted them. Wait for content/selection hydration and accordion transitions;
   a heading or successful click alone is insufficient.
6. **Special editions need explicit mapping.** A dedicated paint edition may
   share some platform data, but Bugatti also changes hardware. Inherit only
   validated fields; retain edition-specific images, descriptions and equipment.

Representative build sources:

- [ONE Shimano Ultegra](https://eu.factorbikes.com/bike-builder/one-shimano-ultegra)
- [ELARA SRAM Force XPLR](https://eu.factorbikes.com/bike-builder/elara-sram-force-xplr-w-power-meter)
- [LANDO XC FOX SRAM XX SL](https://eu.factorbikes.com/bike-builder/lando-xc-fox-sram-xx-sl)
- [SLiCK SRAM Force](https://eu.factorbikes.com/bike-builder/slick-sram-force-w-power-meter)
- [MONZA Rapha Shimano Ultegra](https://eu.factorbikes.com/bike-builder/monza-rapha-edition-2026-shimano-ultegra)
- [HANZO Track Paris complete bike](https://eu.factorbikes.com/bike-builder/hanzo-track-paris-edition-complete-bike)
- [Official product manuals](https://factorbikes.com/product-manuals)
- [Official size guide](https://factorbikes.com/size-guide)

## Recommended application workflow

Start with an explicit product mapping, allowing manual entry and Excel import:

`Pimbo SKU | Factor build URL | colour | size | optional wheelset | optional crank/cockpit/seatpost selections`

A model URL can initiate discovery, but a complete-bike upload needs its exact
build. The app should suggest model/build matches from Pimbo names, then require
ambiguous suggestions to be resolved in the review list. An exact, validated SKU
crosswalk can automate that step later if one becomes available.

For each checked product:

1. Resolve and verify its saved model/build/configuration mapping.
2. Select colour, size and any recorded options; reread size-dependent defaults.
3. Collect model description, matching photographs, published specifications,
   geometry and available manuals. Keep source URLs and capture versions.
4. Show missing fields, unavailable sections and ambiguous mappings explicitly.
5. Upload selected stages through the shared Pimbo workflow, retaining existing
   identity, unsaved-change and verified-save protections.

Fetch model descriptions and geometry once per applicable platform/generation.
Fetch components and configuration notes per build/size/options, and associate
photographs per edition/colour/build as supported by their actual source.

The first useful release should cover manual/Excel mappings, descriptions,
photographs, geometry and published frame/groupset/wheel fields for regular
models. Add validated matching suggestions and special-edition rules next.
Keep inventory synchronisation and rider-height recommendations out of the
initial scope until suitable authoritative data is established.

## Implementation fit

The existing `tools/supplier_upload.py` already provides common supplier upload
sequencing, target-identity validation, protection for unsaved edits and batch
recovery. A Factor service can adapt collected packages to that infrastructure.
Factor source discovery, configuration selection and specification interpretation
belong in a separate supplier module; Orbea's TTCC assumptions should not be
carried into Factor matching.

Observed media URLs use `images.ctfassets.net`, Contentful asset hosts and
`cdn.shopify.com`. Direct extraction of public structured payloads could improve
performance, but those endpoint contracts were not tested in this assessment.
The rendered public pages already provide a practical collection path using the
application's existing browser tooling.
