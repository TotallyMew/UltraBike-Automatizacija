# Factor workflow

Open **Factor** under Operations after restarting the app. **Copy products**
supports saved manual SKU groups without Excel, supplier URLs or collection
packages. **Apply shared content** uses local geometry, pasted HTML and a chosen
Product Family for any explicit code list. **Collect and prepare** keeps the
Excel-based supplier workflow. **Product photos** accepts pasted names and SKUs
and one supplier URL per build. For
collection, start with
[Factor-ONE-template.xlsx](Factor-ONE-template.xlsx): it contains the operator's
27 names and the six verified ONE build URLs. SKU cells are deliberately blank.
Fill in real Pimbo variant SKUs and import the workbook.

## Excel

Required columns are **SKU**, **Name**, and **Factor URL**. Headerless A/B/C
workbooks and URL hyperlinks are also accepted. ONE and current OSTRO VAM build
URLs can be suggested from an unambiguous name if the URL is blank. Other builds require their exact
`https://eu.factorbikes.com/bike-builder/…` URL.

Names follow the existing Pimbo format:

```
Factor ONE / Silverstone / plento dviračio surinkimo komplektas (28")
Factor ONE / Black Inc 62 / Silverstone / plento dviračio surinkimo komplektas su ratais (28")
Factor ONE / SRAM Red AXS + PM 2x12 / Black Inc 62 / Silverstone / plento dviratis (28")
```

Optional columns: **Model URL**, **Size**, **Tyres**, **Crank**, **Cockpit**,
**Seatpost**, **Source**. Explicit component choices must match Factor's published
options. Blank choices stay unspecified. Tyres must be confirmed in published
specifications; tyre clearance does not establish the fitted tyre. Source can be
`Yes` / `TAIP`, or selected in the app. Invalid rows are reported with Excel row
numbers before the workbook is imported. The source workbook is never rewritten.

## Collect and review

Choose an output folder and product checkboxes, then collect descriptions,
specifications, geometry and/or photos. Each SKU/configuration gets a separate
folder containing readable HTML/text, a geometry PNG with the original diagram,
all published sizes and notes, structured geometry, verified photos and a source
manifest. **Open selected product / files** opens the collected folder, or the
Factor page if collection has not run yet.

Successful stages resume from disk. Failed stages and missing files are retried;
**Refresh** deliberately recollects selected stages. Stop takes effect between
requests/stages and keeps progress. Changing a product mapping creates a separate
package so old photos cannot silently become another configuration's photos.

The collector parses the JSON embedded in Factor's public pages. It has no private
API or dealer account dependency. A changed/unsupported page format or an
unconfirmed colour/build produces a visible error. It does not fall back to the
website's default colour or first frame size.

## Pimbo

Log into Pimbo, return to Products, and run the selected preparation stages.
Factor reuses the shared supplier workflow: verified variant-SKU resolution,
Draft-only edits, product-photo replacement, geometry replacement, description,
MagicAI, family, brand, translations, specification prefill and verified saves.
Results are saved in `factor-upload-result.json` beside the package.

Before editing, the live Pimbo title/configuration must match the Excel mapping.
Source stages must have completed and their files must still exist. Geometry
absence on a recognised Factor build is recorded explicitly. Factor's fitting
request form is not converted into an invented rider-height chart.

## Copy products without Excel

Open **Copy products → Manual copy groups · no Excel**. Click **New group**,
enter an optional group name, the main/source SKU, and target SKUs (one per line,
or separated by commas, spaces or semicolons). Click **Save group**. Multiple
groups can be created and edited independently. Tick several groups in the table
or use **Select all**, then **Read selected sources → Copy selected groups** to
process them in one run. The edit dropdown changes the group being edited;
the table's checkboxes decide which groups run. Group definitions are
saved automatically in the current output folder, or in the app's local data
folder when no output folder is selected. The app remembers the saved location.

Choose **Names**, **Descriptions**, **Categories**, **Attributes**, and/or
**Specifications** for each manual group and save it. Each selected manual group
keeps its own saved choices; in Excel mode, the current choices apply to all
selected groups. Changing the copy choices requires reading the source again.
For manual groups, **Apply these fields to checked groups** saves the current
checkbox choices to every checked group in one action. Unchecked groups retain
their own choices. The table's **Saved copy fields** column explicitly shows
whether Categories is enabled for each group. Changing fields invalidates only
the affected source templates and completed results, so reading those sources
and copying again also processes previously completed targets with the new
fields. Applying unchanged choices retains completed progress.
Stopping a batch preserves saved targets; resuming continues through the selected
groups without repeating those targets. Manual groups use
the exact SKUs entered and do not require Excel name parsing or Factor URLs;
source and target identities must resolve to Factor products in Pimbo.
SKUs may include parentheses and slashes, such as `FS-D158NC(N)` and
`CB-D147BH(N)/RED`. Manual groups, Excel imports and Pimbo searches preserve
them as part of the exact SKU.

- Names stay off by default. Enabling them copies the source name exactly.
- Specifications copy **all source fields**, including empty values, except
  **Spalva** and **Lako užbaigimas**. This includes size/fit, weight and any
  additional specification groups; the old stable-field allowlist is removed.
- Attributes copy all source values except **Spalva**, which always stays with
  the target. Empty source attribute values clear that target attribute.
- **Include source translations** copies available EN/LV/EE source names and/or
  descriptions only when that text field is selected. With it off, only LT text
  is copied. Missing source translations keep the target's existing text.
- Excluded fields remain untouched. Photos and geometry are never copied by this
  operation. No automatic translation runs behind the selected field choices.

The source can already be Published. Targets must be Draft. Copying checks source
versions and product IDs, protects sources and duplicate targets, and verifies
the selected fields plus protected colour/finish values after reloading the
saved product. Stop/resume keeps completed targets. Changed source versions,
group membership or copy choices require a fresh source read.

The manual file is `factor-copy-groups.json`; its progress is stored in
`factor-copy-groups_factor_copy/factor-copy-checkpoint.json`. Copies from Excel
remain available under **Groups from imported Excel** and keep automatic
model/package/groupset/wheelset grouping and live name/configuration checks.
The 27 supplied ONE rows still form six Excel groups. Excel copy progress stays
in `<workbook>_factor_copy/factor-copy-checkpoint.json`. Both modes support
**Export copy results to Excel**.

Copying compares the initial target snapshot with the source and writes only
changed attributes and specifications. Each updated section uses one tab visit;
the scoped copy audit does not wait for descriptions or other excluded content.
Draft, identity and version checks, protected colour/finish checks, and full
selected-field verification before Save and after reload remain in place.
Completely finished groups are skipped before opening their source on resume.
The activity log includes elapsed time by step for each attempted target; the
same timings are saved beside the checkpoint in `factor-copy-timings.jsonl`.
These timing records include the exact saved copy choices; source-read logs
include the selected category paths when category copying is enabled. Factor
and Orbea both use the same `PimboChoiceMixin.set_categories` implementation.

## Shared geometry, descriptions and Product Family

Open **Apply shared content**, paste the Factor variant SKUs, and tick the fields
to apply. No Excel or supplier scan is required. **Use targets from checked copy
groups** fills the list from the copy workflow's checked groups, excluding their
sources. Parentheses and slash suffixes are preserved.

- **Geometry:** choose an image on the PC. The same original file replaces the
  Geometry gallery of every code; product photos and Size Tables are separate.
- **Description:** paste the common Lithuanian description as HTML. The first
  eligible product forces LT → EN/LV/EE translation with overwrite enabled. The
  resulting descriptions are reused and overwrite those four locale fields on
  every target. Each product keeps its own names, including translated names.
- **Product Family:** enter the exact existing Pimbo family name. It is selected
  and verified before applying the other content. The family is a user choice,
  including when a previous family is already set.

Click **Apply selected content and save all codes**. Only the checked fields are
applied. Each product must resolve to a Factor variant and be Draft; the workflow
verifies the selected content after Save and reload. Failures appear per code in
the results table. Stop completes the current product and preserves progress.
Running the same content again skips completed products and reuses translations.
**Reapply to completed products** explicitly overwrites them again.

The original geometry is copied into the saved run before processing so edits to
the chosen PC file cannot change later targets within the batch. Changed image
content, HTML or family creates a new input scope. Inputs are remembered; results,
the geometry snapshot and translated descriptions are stored under the app data
folder in `factor-shared-content/<input fingerprint>/factor-shared-data.json`.
Additional codes using the same content can reuse that saved scope.

Shared descriptions are entered as one textarea update through HugeRTE's Source
Code dialog, rather than typing every character. A single language pass applies
the text and captures the original variant names; each verification checks both
together. Automatic Save waits for the request to finish, then uses one reload
for the new version, geometry and saved descriptions. The version must still
increase and every selected field must survive read-back.

The shared-content folder also contains `run.log` and
`factor-shared-timings.jsonl`, with per-product totals and time by stage. The
checkpoint records the active SKU, stage and stage start time during processing,
so a stalled run can be diagnosed before the current product finishes. Completed
products remain compatible with existing checkpoints and are skipped on resume.

## Colour-specific product photos without Excel

Open **Product photos**. Paste two tab-separated columns copied from a sheet or
load a `.txt`/`.tsv` file: Name and SKU, in either order. An optional third column
can supply the exact build URL. Click **Read product list**. Products are grouped
by model, package, groupset and wheels; enter or edit one bike-builder URL for
each group. Known ONE and OSTRO VAM URLs are suggested and remain editable.

Click **Check build colours and photos**. Exact colour matches are checked;
missing colours remain unchecked. Select the website colour explicitly when
its label differs. If Factor offers several wheel options for the wheelset,
choose one per group. For example, a name containing `Black Inc 48//58` does not
specify Factor's Black versus Silver decal option, so neither is assumed.
Double slashes remain part of the wheelset name. The local model name
`OSTRO V.A.M. 2.0` maps to Factor's current `ostro-vam` model; 1.0 is not treated
as the same model.

**Download selected photos** reads each build page once and selects its published
variant image by colour and wheel option, across unspecified frame sizes. It
downloads identical image URLs once and reuses them across SKU packages. This
operation does not collect descriptions, geometry or specifications. Each SKU's
verified files and source image URLs are stored in the usual `factor-product.json`
package; explicit website choices are part of its fingerprint. Changing a choice
cannot reuse the previous choice's package. Review the thumbnails and open a
selected photo folder for the full images. Only published variant images are
collected, rather than unrelated model-page galleries.

**Upload selected photos to Pimbo** reuses exact-SKU resolution and checks the
live Lithuanian name/configuration before replacing its product-photo gallery.
Only Draft products are edited. Geometry, descriptions, translations, names,
families, specifications and attributes are outside this operation. It uses a
scoped preparation check so excluded descriptions do not need to load. Saves and
photo attachments use the existing verified Pimbo workflow. No Pimbo connection
is needed to inspect or download public photos.

The default output is the app data `factor-photos` folder; another folder can be
chosen. Inputs and choices are remembered. Stop completes the current product;
downloads and successful uploads resume from disk. `factor-photo-upload.json`
records saved SKU/configuration fingerprints and photo hashes, and `run.log`
records progress and upload durations. **Re-download and re-upload completed
products** refreshes cached public pages/media and explicitly replaces successful
targets again.

On 21 October 2026, the supplied 44 OSTRO products formed six builds. Their
current official pages exposed one variant image for 38 colour/build combinations.
The six IPT 2024 entries were absent and remain unresolved. They can be processed
in a separate batch if an appropriate supplier build page becomes available.
Factor sometimes assigns the same illustration to different groupset builds;
the selected variant image is supplier evidence, not independent confirmation of
every component pictured. Review its preview before uploading.

## Verified scope

On 20 October 2026, all 27 supplied ONE mappings were checked against the six live
Factor build pages. Each exposed one verified product image for its exact
colour/build. One full public sample package, including the geometry diagram and
photo, was collected successfully. Public build specifications are not a complete
bill of fitted components: frame-kit wheelset rows and drivetrain sections are
filtered where they would imply equipment absent from the mapped package.

The broader catalogue research is in
[factor-automation-audit.md](factor-automation-audit.md). Other models use the same
public-page adapter where they expose its recognised build schema; special
editions, missing geometry and unavailable build choices may require manual
review. Live Pimbo products were not changed during development. Offline tests
cover the Factor adapter, copying, resumability, configuration checks and UI, plus
the shared upload and existing Orbea copy workflows.
