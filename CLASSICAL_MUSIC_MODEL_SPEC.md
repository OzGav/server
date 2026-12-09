# Classical Music Support — Model Specification

**Status:** Design specification, staged across 10 implementable PRs.
**Companion docs:** [`CLASSICAL_MUSIC_EXECUTIVE_SUMMARY.md`](CLASSICAL_MUSIC_EXECUTIVE_SUMMARY.md), [`CLASSICAL_MUSIC_STAGE_1_MODELS.md`](CLASSICAL_MUSIC_STAGE_1_MODELS.md), [`CLASSICAL_MUSIC_TAGGING_GUIDE.md`](CLASSICAL_MUSIC_TAGGING_GUIDE.md), [`CLASSICAL_MUSIC_WORKS_LITE.md`](CLASSICAL_MUSIC_WORKS_LITE.md).

## Executive summary

MA's flat artist model doesn't fit classical music. Composer, conductor, orchestra, and soloist all get squashed into `Track.artists`; there's no representation of a composition (Work) distinct from a recording; movements have no structural link back to their parent work. This spec adds first-class support for that missing structure — all additive, all non-breaking. Pop, rock, jazz and electronic users see no change to their existing views. Classical listeners get composer, work and performer-based browse, role-typed credits, and movement-aware playback, comparable to Roon or Apple Music Classical but working with MA's existing diverse library and provider stack.

## Background

Classical recordings carry credit information that doesn't fit MA's current flat artist model. Today the composer, the conductor, the orchestra or ensemble, and any soloists all get squashed into `Track.artists` (no role distinction) or into the unstructured `Track.metadata.performers: set[str]` field. The consequences ripple through the app: users can't browse or search by composer, conductor, orchestra, or soloist; multiple recordings of the same composition can't be grouped; movements can't be sequenced gaplessly; catalog numbers like Op. 67 or BWV 1041 aren't discoverable; and the same recording appearing on different albums has no rollup to a canonical composition.

Standard tags (the MusicBrainz Picard mapping) and MusicBrainz itself already model this richer structure. This spec brings the MA data model in line so the rest of the stack — server, frontend, integrations — can adopt incrementally.

## What classical listeners actually want

Synthesised from the MA Discord "Better Classical Music Support" threads, Roon's classical forum discussions, and Apple Music Classical / IDAGIO design choices:

1. **Browse by composer as the primary axis.** "Show me all my Bach" is the single most-cited ask.
2. **Work as a first-class browsable entity.** Multiple recordings of the same composition grouped under one entry; movements playable as a unit, gapless.
3. **Distinct conductor / orchestra / soloist credits.** Filterable to "all Karajan recordings", "all Berlin Philharmonic recordings", "all violin recordings" without fuzzy text matching.
4. **Catalog numbers (BWV, K., Op., HWV) parsed and searchable.** Often the canonical handle for a work.
5. **Roll-up across granularity.** The same recording / track / movement appears in many shapes: a single track, a movement of a full work on its source album, the same single track on a compilation, a transcription across instruments (Mussorgsky's *Pictures at an Exhibition* piano original ↔ Ravel's orchestration; Bach organ ↔ piano transcriptions). The data needs to detect each as distinct *and* roll it up to album / work / composer / performer where appropriate.

**Asks deliberately deferred or out of scope:** fuzzy matching across spelling variants without an MBID (resolved in the Matching policy via the MBID-canonical rule); curated classical playlists and commissioned composer artwork (content / sourcing concerns, not model). Period / era support: model field added (`Artist.period`, Decisions log #5 revised), filter-chip UI deferred to a future polish stage after Stage 7.

The mapping from each user need above to the implementing stage(s) appears in the Implementation stages table below.

## Goals

- Add first-class model support for the classical structure (Work, role-typed Credits, movements).
- Enable a dedicated Classical view without disturbing the existing Artists / Albums / Tracks views.
- Preserve every existing model field, name, and type — strictly additive.
- Land the changes in reviewable stages, each with independent value.
- Use MusicBrainz as the canonical enrichment source, aligning with Picard's tag conventions.

## Implementation stages

| # | Stage | Repo | Dep. | Notes |
|---|---|---|---|---|
| 1 | **Model changes** | `music-assistant-models` | — | New `Work` MediaItem and `WorkSummary`, `Recording` type, `ArtistRole` enum, `Credit` type, `Period` enum, additive fields on `Track`/`Album`/`Artist`. Fully non-breaking. *(See `CLASSICAL_MUSIC_STAGE_1_MODELS.md`.)* |
| 2 | **Database schema & migrations** | `music-assistant/server` | 1 | New `works` table (incl. `composition_year`, `language`, `musical_key`, `parent_work_id`), `work_artists` link table (composers, work-level arrangers), `work_arrangements` junction, role/instrument/position columns on `track_artists` and `album_artists`, `work_id` / `movement_*` columns on `tracks`, `is_classical` columns, `period` column. See Decisions log #49. |
| 3 | **Server controllers & API** | `music-assistant/server` | 2 | Split into four stacked parts (Decisions log #44): **3a** role-typed credits on tracks/albums; **3b** `WorksController`; **3c** `is_classical` classification; **3d** classical browse API for the frontend. |
| 4 | **Local file tag parsing** | `music-assistant/server` | 3 | Split into **4a** reading the tags (`helpers/tags.py`) and **4b** turning them into credits, works, movements, the classical tag and composer periods in the library (Decisions log #65). The [Picard tag map](https://picard-docs.musicbrainz.org/en/latest/_static/MusicBrainz_Picard_Tag_Map.html) is the reference for tag names, plus Roon / Classical Extras fallbacks. **4c CUE sheets deferred**: classical fields on `REM` lines are not a standard. |
| 5 | **Streaming provider mapping** | `music-assistant/server` | 3 | One provider at a time (5a Spotify, 5b Qobuz, 5c Tidal, then Apple Music and Deezer): each provider gives a classical album the Classical genre and fills the track's work and movement and composer credits from what its service gives; MusicBrainz enrichment (Stage 6) then fills roles, years and work details through the album's MusicBrainz link, or a track's ISRC. See #107 to #126 and #127 to #141. |
| 6 | **MusicBrainz enrichment** | `music-assistant/server` | 3 | Recording-Work links, composer/conductor/orchestra relationships, Work metadata, composer birth/death dates for Period inference. |
| 7 | **Frontend Classical view** | `music-assistant/frontend` | 3 | New top-level "Classical" entry with three internal tabs: Composers / Works / Performers (Performers carries role-filter chips). Composer detail page (works listed), Work detail page (recordings collapsed under one composition), OTHER VERSIONS reused for unmatched-Work suggestions. **Extended Track credits panel** (structured role-typed credits on Track detail) is **deferred to a future polish stage** — see Decisions log #31. **No search inside the Classical view** — search lives in the global search bar (Stages 8 & 9). |
| 8 | **Basic Classical search** | both | 3, 7 | *Classical* master chip in the global search bar; flat list of up to 50 mixed results (composers / works / performers / classical tracks); substring match. |
| 9 | **Refined classical search** | both | 8 | Nested chip hierarchy (Composers / Works / Performers, plus performer-role chips under Performers). |
| 10 | **Playback / queue behaviour** | both | 3 | Gapless within a Work, no shuffle across movements, movement-aware queue display. |

## Backwards compatibility

All additions have safe defaults (`None`, empty list, empty set). No existing field changes type or is removed. Old serialised data deserialises without error. Old code reading `Track.artists`, `Album.artists`, `Track.metadata.performers` sees no change in shape or content.

`Track.metadata.grouping` and `Track.metadata.performers` are not deprecated (Decisions log #50).

### Synchronisation rule for `artists` vs `credits[role=MAIN_ARTIST]`

The existing flat `artists` list stays canonical for the headline credit. Each artist in `Track.artists` is also expected to appear in `Track.credits` with `role=MAIN_ARTIST`. The server layer (Stage 3) keeps these in sync when either is written. Clients reading either see consistent data. This is the answer to Decisions log #1.

## New types

### `ArtistRole` (enum)

```python
class ArtistRole(StrEnum):
    MAIN_ARTIST = "main_artist"        # headline credit; equivalent to existing `artists` list
    COMPOSER = "composer"
    LYRICIST = "lyricist"
    ARRANGER = "arranger"
    CONDUCTOR = "conductor"
    ORCHESTRA = "orchestra"
    ENSEMBLE = "ensemble"
    CHOIR = "choir"
    SOLOIST = "soloist"
    PERFORMER = "performer"
```

### Populating `ORCHESTRA` / `ENSEMBLE` / `CHOIR` / `SOLOIST`

Two paths, applied in order.

**1. Tag parser heuristic (Stage 4).** For `PERFORMER` tags using Picard's parens convention (`Name (role-or-instrument)`), the parenthetical is matched against a small keyword table:

| Parens contains | Role |
|---|---|
| `orchestra`, `philharmonic`, `symphony orchestra` | `ORCHESTRA` |
| `choir`, `chorus`, `chorale`, `schola` | `CHOIR` |
| `ensemble`, `quartet`, `quintet`, `trio`, `consort` | `ENSEMBLE` |
| A specific instrument (`violin`, `piano`, `soprano`, `cello`, `harpsichord`, …) | `SOLOIST` with that instrument |
| Empty parens or unrecognised text | `PERFORMER` (with the parens text preserved) |

**2. MusicBrainz enrichment (Stage 6).** MusicBrainz models these as distinct Recording-Artist relationship types — `performing orchestra`, `chorus`, `instrument` (with instrument attribute), `performer` — and the enrichment provider maps them directly to the corresponding `ArtistRole`. Canonical when MB data is available; the tag heuristic only fills the gap when it isn't.

### `Credit` (dataclass)

```python
@dataclass(kw_only=True)
class Credit(DataClassDictMixin):
    artist: Artist | ItemMapping
    role: ArtistRole
    instrument: str | None = None      # only meaningful for SOLOIST / PERFORMER
    position: int = 0                  # ordering within a role group
```

### `Work` (MediaItem)

```python
@dataclass(kw_only=True)
class Work(MediaItem):
    __hash__ = _MediaItemBase.__hash__
    __eq__ = _MediaItemBase.__eq__

    media_type: MediaType = MediaType.WORK
    composers: UniqueList[Artist | ItemMapping] = field(default_factory=UniqueList)
    catalog_numbers: list[str] = field(default_factory=list)
    work_type: WorkType | None = None
    parent_work: ItemMapping | None = None
    arrangement_of: UniqueList[ItemMapping] = field(default_factory=UniqueList)
    composition_year: int | None = None
    language: str | None = None
    musical_key: str | None = None
```

```python
class WorkType(StrEnum):
    SYMPHONY = "symphony"
    CONCERTO = "concerto"
    SONATA = "sonata"
    SUITE = "suite"
    OPERA = "opera"
    ORATORIO = "oratorio"
    CANTATA = "cantata"
    MASS = "mass"
    SONG_CYCLE = "song_cycle"
    QUARTET = "quartet"
    OVERTURE = "overture"
    BALLET = "ballet"
    OTHER = "other"
```

Notes on Work fields:

- `Work` is a full MediaItem so it gets `external_ids` (Work MBID via `ExternalID.MB_WORK`), images, descriptions, sort_name, search_name for free.
- `composers` and `arrangement_of` use `UniqueList` (matching `Album.artists` codebase pattern).
- `catalog_numbers` is a plain `list[str]` because the same work can have multiple catalog references.
- `parent_work` is optional and self-referential. Default rule is parent Work only with `movement_*` fields on Track; movement-Works are created only when the source supplies a distinct MBID for them.
- `arrangement_of` captures transcriptions and orchestrations (Mussorgsky's *Pictures at an Exhibition* ↔ Ravel's orchestration). List form handles medleys.
- `composition_year` is the year the Work was composed. For an arrangement Work, this is the year the arrangement was made. Populated at enrichment time from the year the composer relationship on the MusicBrainz Work ends (completion), else the year it begins (#92); MusicBrainz Works carry no dates of their own.
- `language` for vocal works (opera / lieder / song cycles). Null for instrumental works.
- `musical_key` is the tonal key. Often embedded in a work's title, stored as a separate filterable field for cross-work browsing.
- Storage (Stage 2): `composers` live in a `work_artists` link table (work, artist, role, position) rather than a JSON column, and `parent_work` is stored as a `parent_work_id` column referencing `works`. The model keeps exposing both as mappings; see Decisions log #49.

### `WorkSummary`

Lightweight version of `Work` for list views, following the summary pattern every other MediaItem type has. Carries what a works list needs: composers, catalog numbers, work type and composition year.

### `Recording` (dataclass)

One performance of a Work, assembled by the server on request. Not a MediaItem and not stored: recordings are groupings of tracks (Decisions log #20, #46).

```python
@dataclass(kw_only=True)
class Recording(DataClassDictMixin):
    key: str                        # stable id of this grouping
    work: ItemMapping
    tracks: list[Track] = field(default_factory=list)    # movements, in movement order
    credits: list[Credit] = field(default_factory=list)  # performing credits (no composer)
    year: int | None = None         # recording year (album year until Stage 6 enrichment, see #16)
    albums: list[ItemMapping] = field(default_factory=list)  # every album it appears on
    duration: int = 0               # seconds, sum of movements
```

The movement tracks are full `Track` objects, so play, favourite and context-menu actions on a recording reuse the normal track handling. `albums` lists every album the recording appears on, the album its tracks come from first (Decisions log #76).

### Classical list rows

The classical list commands return small row types that carry the counts and roles a list needs next to the item (Decisions log #77).

```python
@dataclass(kw_only=True)
class ClassicalComposer(DataClassDictMixin):
    artist: ArtistSummary
    fanart: MediaItemImage | None = None  # wide artwork for the row (#84)
    work_count: int = 0
    recording_count: int = 0

@dataclass(kw_only=True)
class ClassicalPerformer(DataClassDictMixin):
    artist: ArtistSummary
    fanart: MediaItemImage | None = None  # wide artwork for the row (#84)
    main_role: ArtistRole           # the performing role with the most credits (#47)
    roles: list[ArtistRole] = field(default_factory=list)  # all performing roles
    work_count: int = 0
    recording_count: int = 0

@dataclass(kw_only=True)
class ClassicalWorkEntry(DataClassDictMixin):
    work: WorkSummary
    recording_count: int = 0        # scoped to the performer when the list is filtered by one (#32)
```

### `MediaType.WORK`

Added value to the existing `MediaType` enum. Old consumers that switch over `MediaType` will fall through to their default case.

### `Period` (enum)

```python
class Period(StrEnum):
    MEDIEVAL = "medieval"           # c. 500 – 1400
    RENAISSANCE = "renaissance"     # c. 1400 – 1600
    BAROQUE = "baroque"             # c. 1600 – 1750
    CLASSICAL = "classical"         # c. 1750 – 1820
    ROMANTIC = "romantic"           # c. 1820 – 1900
    MODERN = "modern"               # c. 1900 – 1975
    CONTEMPORARY = "contemporary"   # c. 1975 – present
```

Seven buckets matching Apple Music Classical / Roon / IMSLP / Wikipedia consensus. Date ranges are documentation only; inference rules live in Classification policy below. An unknown `Period` value deserialises to `None` on `Artist.period` instead of raising (Decisions log #51).

## Modified types

### `Track`

```python
@dataclass
class Track(MediaItem):
    # ... existing fields unchanged ...

    credits: list[Credit] = field(default_factory=list)
    work: ItemMapping | None = None
    movement_number: int | None = None
    movement_total: int | None = None
    movement_name: str | None = None

    @property
    def composers(self) -> list[Artist | ItemMapping]: ...
    @property
    def conductors(self) -> list[Artist | ItemMapping]: ...
    @property
    def performers_with_instruments(self) -> list[tuple[Artist | ItemMapping, str | None]]: ...
```

`movement_name` is kept separate from `Track.name` because in non-classical contexts the display name is usually the full string (`"Symphony No. 5: I. Allegro"`) while the movement name alone is `"I. Allegro"` — keeping them split lets the UI choose.

### `Album`

```python
@dataclass
class Album(MediaItem):
    # ... existing fields unchanged ...

    credits: list[Credit] = field(default_factory=list)
```

Same convenience properties as Track. For compilation albums, `Album.composers` may return long lists; frontend display can collapse to "Various composers" above some threshold. This is not the same as the existing `Album.artists = [Various Artists]` pattern.

### `Artist`

```python
@dataclass
class Artist(MediaItem):
    # ... existing fields unchanged ...

    period: Period | None = None
```

Set on composer Artists only (Artists with COMPOSER role on at least one track credit); null for performer-only artists.

## Field provenance

| Field | Primary source | Secondary | Notes |
|---|---|---|---|
| `Track.credits` | Local file tags (Stage 4) | Provider metadata (Stage 5), MB enrichment (Stage 6) | Merged: local first, provider augments, MB canonicalises |
| `Track.work` | `MUSICBRAINZ_WORKID` / `WORK` tag (movement titles split into parent work, #70 / #73) | MB Recording→Work relationship | Created for every work tag (#67); classical display is decided by the classical flags |
| `Track.movement_*` | `MOVEMENT` / `MOVEMENTTOTAL` / `MOVEMENTNAME` tags (Vorbis names; MP3 `MVIN` / `MVNM`, MP4 `©mvi` / `©mvc` / `©mvn`) | Inferred from MB Recording title patterns | Picard's iTunes movement tag option needed |
| `Work.composers` | Composer credit on any linked track | MB Work-Artist relationship | Deduplicated by MBID then normalised name |
| `Work.catalog_numbers` | Parsed from work title / disambiguation | MB Work catalog-number attribute | List; multiple catalogs common (Op. + K., BWV etc.) |
| `Work.work_type` | MB Work type field | Inferred from title keywords ("Symphony", "Concerto") as fallback | Maps to `WorkType` enum; unknowns → `OTHER` |
| `Work.parent_work` | MB Work "part of" relationship | — | Only set for movement-Works with own MBID |
| `Work.arrangement_of` | MB Work "arrangement of" relationship | — | Source Work(s) |
| `Work.composition_year` | MB Work composer relationship end year, else begin year (#92) | — | Year portion only |
| `Work.language` | MB Work language attribute | — | Vocal works only |
| `Work.musical_key` | MB Work key attribute | — | |
| `Artist.period` | GENRE-tag period name **(primary)** | MB Work composer floruit inference | See Populating `Artist.period` below |
| `Track.is_classical` | Computed | — | See Computed is_classical fields |

### Tag fallbacks for non-Picard taggers

MA reads a small set of well-known fallback tag names from other classical taggers, with inline code comments identifying the source:

- **Roon**: `PART`, `ENSEMBLE`, `SOLOIST`, `PERSONNEL`, `SECTION`.
- **Classical Extras**: `groupheading`, `top_work`, `is_classical`, `movement`, and its trailing-`::`-separator hierarchy convention (stripped during parse).

The parser is permissive (reads all these); the UI is opinionated. We don't *recommend* any of these tools to users (each has its own failure modes), but reading their outputs lets users switch tools going forward without re-tagging existing files. See Decisions log #7 and #13.

### CUE sheet source (Stage 4)

Single-file rips with an accompanying CUE sheet are a first-class source, not an afterthought. The Stage 4 parser handles them alongside individual file tags via the cue sheet parser (PR #3751). Classical fields surface from two places in a CUE-sheet setup:

- **`REM` lines in the cue file** — the parser reads Picard-convention `REM COMPOSER`, `REM CONDUCTOR`, `REM PERFORMER`, `REM WORK`, `REM MOVEMENTNAME`, `REM MOVEMENT`, `REM MOVEMENTTOTAL`, `REM MUSICBRAINZ_WORKID` and the other MB IDs. Follows the cue sheet's multi-value convention (repeat the line rather than delimiter-join, aligned by index with `PERFORMER`).
- **The underlying FLAC or WAV file's own tag block** — anything the audio file's Vorbis / ID3 tags carry is read the same way as a standard tagged file. Used for album-level fields the cue sheet doesn't override.

Track-level classical fields (per-movement composer, per-movement work info) belong in the CUE sheet's per-track `REM` lines, since the single audio file only carries one copy of its own tags and can't vary them per CUE track. Album-level classical fields (composer where an album has one, conductor of a full symphony cycle) can live in either the cue sheet's sheet-level directives or the audio file's tags — the cue sheet wins where both are present.

## Matching policy

### Canonical entity resolution via MBID

When a tag carries both an entity name and a MusicBrainz ID, the MBID determines the canonical entity. Two tracks tagged "Béla Bartók" and "Bela Bartok" with the same `MUSICBRAINZ_ARTISTID` merge to one Artist. Without an MBID, name matching is strict (no fuzzy / phonetic / token matching); spelling variants without MBIDs surface as separate entities and are exposed via OTHER VERSIONS rather than auto-merged.

### Work matching

Priority order:

1. `MUSICBRAINZ_WORKID` present → match or create the Work by MBID.
2. `WORK` tag present with composer → dedup by composer + normalised title.
3. `WORK` tag present without composer → dedup by normalised title, but only against other works without a composer (Decisions log #57). A composer-less work never merges into a work that has a composer; a later enrichment pass can merge it once the composer is known.

Multi-value WORKID: see below.

### Arrangements

Arrangements are modelled as distinct Works with `arrangement_of` linking to their source Works. MusicBrainz treats these as separate Works connected by an "arrangement of" relationship, and MA mirrors that. Ravel's orchestration of *Pictures at an Exhibition* is its own Work with `arrangement_of = [Mussorgsky's piano original]`, its own `composition_year=1922`, and its own recordings underneath.

Per MB convention, an arrangement Work keeps the **original composer** as its composer (Mussorgsky, not Ravel); the arranger is credited via a Work-level arranger relationship (rendered on Work detail, not as a composer). This is a MB convention MA inherits.

### Multi-value tag handling (semicolon-separated)

Picard writes multi-value tags as semicolon-space separated within a single tag (or via multiple entries where the format supports it). MA's parser splits on `; ` for any credit-bearing tag: `COMPOSER`, `CONDUCTOR`, `LYRICIST`, `ARRANGER`, `MUSICBRAINZ_ARTISTID`, `MUSICBRAINZ_WORKID`.

### Multi-value `MUSICBRAINZ_WORKID` and `WORK` tags

Picard writes semicolon-separated values when a Recording is linked to more than one Work in MusicBrainz — typically parent + movement (Beethoven's *Moonlight* Sonata + its first movement) or arrangement + source. Parser convention: last entry is the canonical primary (Picard's convention is most-general → most-specific). Earlier entries resolve via Stage 6 MB enrichment into `Work.parent_work` (parent+movement) or `Work.arrangement_of` (arrangement+source). Relationship type cannot be reliably distinguished at parse time. Without MBIDs, a multi-value `WORK` tag is ambiguous; parser falls back to last-value-as-primary. See Decisions log #27.

### Within-track artist name resolution

*Dropped (Decisions log #68).* Credits match artists the normal way, by MusicBrainz ID, else by exact name. No substring joining within a track.

### Partial recordings

A track containing only part of a Work (e.g. just *The Great Gate of Kiev* from *Pictures at an Exhibition*) is modelled in MusicBrainz as a Recording-Work relationship with a "partial" attribute. See open questions for whether to surface this as a Track flag.

### Performance grouping within an album

Real-world classical compilations sometimes contain multiple recordings of the *same* Work on a single album — e.g. an album with three different recordings of Beethoven's 5th, each contributing 4 movements. Without disambiguation, all 12 movements would collapse under one Work entry with confused movement numbering.

**Rule (heuristic, no new tag required):** within a single album, group movements that share `(Work + conductor + ensemble)` as one performance. Three Karajan/BPO movements + four Bernstein/VPO movements + four Solti/Chicago movements naturally split into three performance groups based on the differing credit pairs.

If a real-world album turns up where this heuristic fails (same conductor + same ensemble recording the same Work twice on one album), a Roon-style `performance_id` field would disambiguate; deferred to Open Questions.

### Scale considerations

Not a model concern but worth flagging: real classical libraries hit the tens of thousands of tracks per composer (8000+ Bach tracks is realistic). The composer-level browse view **must be Work-grouped, not a flat track list** — a composer page is a list of Works first, with recordings nested underneath.

## Classification policy

Two related runtime decisions: (1) when does a track get a `Work` entity attached, and (2) when does a track appear in the Classical view? The rules differ because the cost of getting them wrong differs.

### Classical view scope by MediaType

The Classical view sources exclusively from `Track`, `Album`, `Artist`, and `Work` entities. **`Radio`, `Podcast`, `PodcastEpisode`, `Audiobook`, `Genre`, `Folder`, and other non-music-library MediaTypes are excluded regardless of their genre tags.** Opt-in by MediaType, not opt-out by exclusion list.

### When to create a `Work` entity

*Revised by Decisions log #67.* A Work is created (or matched) whenever a track carries a `WORK` or `MUSICBRAINZ_WORKID` tag (or the `groupheading` / `top_work` fallbacks), classical or not. Whether a work and its recordings show in the Classical view is decided by the classical flags, not by whether the Work exists. No Work is inferred from a composer plus movement tags alone, as there is no title to give it.

The classical-context signals below still define what is classical (see When a track appears in the Classical view); they no longer gate Work creation.

**Classical-context signal — any one of:**

- A classical genre on the track, album, `artist.nfo`, or `album.nfo` (Classical, Baroque, Romantic, Symphony, Concerto, Opera, Sonata, Choral, Chamber music, …).
- `is_classical=1` tag set on the track or album.
- (Stage 6 enrichment only) The track's work, or the top-level work it is part of, has a classical type: any `WorkType` except `OTHER` (#90, #91). MusicBrainz sets the type on the top-level work only (movement works have no type, Lieder movements are "Song"), so the type is read from the top of the work's "parts" chain. "Song", no type and every other MusicBrainz type map to `OTHER`, which neither makes a track classical nor stops it being classical.

The reason for the gating: Picard with "Use track relationships" enabled writes `MUSICBRAINZ_WORKID` for rock, pop, and jazz tracks too — MB models rock songs as Works the same way it models symphonies. Without classical-context gating, every Beatles / Led Zeppelin / Coltrane track tagged through current Picard defaults would create a Work entity and trigger classical classification, polluting both the Works browse tab and the Classical view's track index. See Decisions log #34.

**Stage 6 re-evaluation pass.** Works already exist for every work tag (#67). When MB enrichment sets a classical type on a Work, the classification is recomputed for that work's tracks, and through them their albums and artists. This catches the thin-tagged classical compilation case: a `MUSICBRAINZ_WORKID` with no GENRE tag surfaces as classical once enrichment confirms it's a Symphony / Sonata / etc.

### When a track appears in the Classical view

**More liberal.** False negatives (classical track missing) feel broken; false positives (a soundtrack track appearing) feel mildly annoying. Default toward inclusion. A track appears in the Classical view if **any** of:

1. **`is_classical=1` tag is set** — explicit user signal, definitive.
2. **Genre tag matches a classical genre** (Classical, Baroque, Symphony, Concerto, Opera, Sonata, Choral, Chamber music, …; see #61).
3. **Track is on an album classified as classical** (see album-level rule below).

Having a Work attached is not a classical signal on its own (#67).

### Album-level classical classification

An album is classified as classical if a majority of its tracks satisfy any of the per-track rules above. Once an album is classical, **all** its tracks appear in the Classical view, even ones with thin metadata.

### Populating `Artist.period`

`Artist.period` is set on composer Artists only. Two tiered sources, applied in **priority order** — first non-null wins; existing values are not overwritten by lower-priority sources:

1. **Genre period from any source (Stage 4) — primary, user-controlled.** The Stage 4 parser inspects genre values from all sources MA already reads:
   - Multi-value `GENRE` tag on tracks where this Artist has a `COMPOSER` credit.
   - `<genre>` elements in `artist.nfo` for this composer.
   - `<genre>` elements in `album.nfo` for albums where this composer has track credits.

   If any period name appears in the combined genre set (case-insensitive match: `Baroque`, `Romantic`, `Medieval`, `Renaissance`, `Classical`, `Modern` / `20th Century`, `Contemporary` / `21st Century`), the corresponding `Period` value is stamped on the composer Artist. Source precedence within this tier when multiple sources name different periods: `artist.nfo` > `album.nfo` > track tags.

   **Tag-as-override deliberate inversion.** This sits *above* MB enrichment, not below, because period for boundary composers is genuinely subjective (Beethoven could reasonably be Classical or Romantic depending on which works the user listens to most). Giving genre priority makes period **user-overridable today without waiting for a manual-override UI**. Inversion is limited to this one field; the MBID-canonical rule still applies everywhere else.

2. **MusicBrainz enrichment (Stage 6) — secondary, automatic.** When the GENRE-tag path is silent and the Artist is a person with a composer credit and an MBID with a birth date, the period is inferred from the composer's **floruit** (productive peak), approximated as the midpoint of `(birth_year + 25, death_year − 5)`. A living composer's working life runs to the current year, so the end is the current year. Without a birth year there is no period (#93). Each bucket includes its start year:

   | Floruit midpoint | Period |
   |---|---|
   | before 1400 | `MEDIEVAL` |
   | 1400 – 1600 | `RENAISSANCE` |
   | 1600 – 1750 | `BAROQUE` |
   | 1750 – 1820 | `CLASSICAL` |
   | 1820 – 1900 | `ROMANTIC` |
   | 1900 – 1975 | `MODERN` |
   | 1975 and after | `CONTEMPORARY` |

   Worked examples:

   | Composer | Birth / death | Floruit midpoint | Bucket |
   |---|---|---|---|
   | Handel | 1685 – 1759 | 1720 | `BAROQUE` |
   | Bach | 1685 – 1750 | 1717 | `BAROQUE` |
   | Mozart | 1756 – 1791 | 1774 | `CLASSICAL` |
   | Haydn | 1732 – 1809 | 1769 | `CLASSICAL` |
   | Beethoven | 1770 – 1827 | 1808 | `CLASSICAL` |
   | Schubert | 1797 – 1828 | 1823 | `ROMANTIC` |
   | Brahms | 1833 – 1897 | 1875 | `ROMANTIC` |
   | Mahler | 1860 – 1911 | 1888 | `ROMANTIC` |
   | Schoenberg | 1874 – 1951 | 1923 | `MODERN` |
   | Pärt | 1935 – | 1993 (living, end is the current year, 2026) | `CONTEMPORARY` |

   Floruit-based rather than death-date based: a composer who lived long into the next stylistic period without producing significant new work there should still be bucketed by their primary output. Death-date would misplace Handel (d. 1759) into Classical despite being canonical Baroque.

3. **Manual override (future polish).** Out of scope for the initial implementation; the GENRE-tag path serves as the override mechanism for now.

`Artist.period` is null when neither source resolves. The Composers tab's period filter chip treats null as "unknown" and excludes those artists from period-specific filters but keeps them in the "All periods" view.

**Edge cases.** Composers spanning two periods (Beethoven, Schubert, Schoenberg, Mahler) get their closest-fit single period via the floruit rule; users disagreeing use the GENRE-tag path to override. Stylistic pastiches (a 1985 piece written in Baroque style) accept their composer's period; a future `Work.period` override addresses per-piece pinning if demand emerges.

### Expected outcomes

| Library content | Outcome |
|---|---|
| Bach box-set with full tags (Work + composer per track) | All tracks in Classical view, grouped under hundreds of Works |
| Pärt compilation with thin tags | All tracks in Classical view via album-level inheritance |
| Hans Zimmer film score (composer credits, "Soundtrack" genre, no Work info) | **Not** in Classical view; no Works created |
| Jazz album with composer credits ("Take Five" — Paul Desmond) | **Not** in Classical view; no Works |
| Singer-songwriter album where artist self-credits as composer | **Not** in Classical view; no Works |
| Rock / pop / jazz album tagged with Picard + "Use track relationships" ON (carries `COMPOSER`, `LYRICIST`, `PERFORMER`, `MUSICBRAINZ_WORKID` per MB's full song-level data) | **Not** in Classical view. Works are created for its songs (#67), so a future all-works view can show them, but neither the tracks nor the works count as classical. |
| Classical compilation tagged only with basic fields (`ARTIST` / `TITLE` / `GENRE=Classical`, no composer / conductor / performer / work info) | Appears in the Classical view via the genre rule. Contributes only to the Performers / All chip — absent from the Composers tab, Works tab, and role-specific Performer chips because the structured data isn't there. |
| Classical compilation with `MUSICBRAINZ_WORKID` but no genre tag (thin-tagged but MB-linked) | Its works are created straight away (#67). The tracks become classical once a classical signal arrives, for example when Stage 6 confirms a classical work type. |

### User overrides (future polish)

A per-track or per-album "treat as classical" / "exclude from classical" override for users whose libraries don't match these defaults. Out of scope for Phase 1; additive when added.

### Computed `is_classical` fields exposed to clients

Three derived boolean fields on the wire:

| Field | Definition | Use case |
|---|---|---|
| `Track.is_classical: bool` | True if the track satisfies any rule under "When a track appears in the Classical view". | Conditionally render classical-specific UI on Track detail. |
| `Album.is_classical: bool` | True per "Album-level classical classification". | Conditionally render classical-aware album views. |
| `Artist.is_classical: bool` | True if the artist has any credit on a track where `Track.is_classical=True`. | Cross-linking; conditionally render classical sections on Artist detail. |

All three are computed server-side, cached for performance, and recomputed when the underlying credits or classification inputs change. Clients treat them as read-only flags.

**The Classical view's tab indices filter by `Track.is_classical=True`.** The Composers tab is "artists with `role=COMPOSER` on at least one classical track", not "artists with any composer credit anywhere"; the Performers tab and its chip filters use the same scoping. Prevents non-classical composer credits from polluting the Classical view.

## Examples

A track from "Karajan conducts Beethoven Symphony No. 5", second movement:

```python
Track(
    name="Symphony No. 5 in C minor, Op. 67: II. Andante con moto",
    artists=[
        ItemMapping(name="Berlin Philharmonic Orchestra", ...),
        ItemMapping(name="Herbert von Karajan", ...),
    ],
    credits=[
        Credit(artist=ItemMapping(name="Ludwig van Beethoven", ...),
               role=ArtistRole.COMPOSER, position=0),
        Credit(artist=ItemMapping(name="Herbert von Karajan", ...),
               role=ArtistRole.CONDUCTOR, position=0),
        Credit(artist=ItemMapping(name="Berlin Philharmonic Orchestra", ...),
               role=ArtistRole.ORCHESTRA, position=0),
        Credit(artist=ItemMapping(name="Berlin Philharmonic Orchestra", ...),
               role=ArtistRole.MAIN_ARTIST, position=0),
        Credit(artist=ItemMapping(name="Herbert von Karajan", ...),
               role=ArtistRole.MAIN_ARTIST, position=1),
    ],
    work=ItemMapping(name="Symphony No. 5 in C minor, Op. 67", ...),
    movement_number=2,
    movement_total=4,
    movement_name="II. Andante con moto",
)
```

A triple concerto with multiple soloists:

```python
Track(
    credits=[
        Credit(artist=..., role=ArtistRole.COMPOSER),     # Beethoven
        Credit(artist=..., role=ArtistRole.SOLOIST,
               instrument="violin", position=0),
        Credit(artist=..., role=ArtistRole.SOLOIST,
               instrument="cello", position=1),
        Credit(artist=..., role=ArtistRole.SOLOIST,
               instrument="piano", position=2),
        Credit(artist=..., role=ArtistRole.CONDUCTOR),
        Credit(artist=..., role=ArtistRole.ORCHESTRA),
    ],
    ...
)
```

The corresponding Work:

```python
Work(
    name="Symphony No. 5 in C minor, Op. 67",
    composers=[ItemMapping(name="Ludwig van Beethoven", ...)],
    catalog_numbers=["Op. 67"],
    work_type=WorkType.SYMPHONY,
    composition_year=1808,
    musical_key="C minor",
    external_ids={(ExternalID.MB_WORK, "d03bff61-26fc-301b-98ac-4d8e85771cbc")},
)
```

## Migration notes for downstream consumers

- **Old clients** see no change. New fields are additive with safe defaults.
- **New clients** should treat `Track.credits` as authoritative for role-typed queries. `Track.artists` remains canonical for the headline credit; the two are kept in sync at the server layer.
- **`ArtistRole` enum** may gain new values in future versions. Consumers should fall through to `PERFORMER` for unknown roles.
- **`WorkType` and `Period`** enums may gain new values. Consumers should fall through to `OTHER` (WorkType) or ignore (Period) for unknowns.

## Classical API (Stage 3d)

The contract the frontend's Classical view is built against (Decisions log #79). Every command only considers classical tracks (`Track.is_classical`). Every list takes `search`, `limit`, `offset` and `order_by` (#48); each sort also has a `_desc` variant.

| Command | Returns | Filters | Sorts (`order_by`) |
|---|---|---|---|
| `music/classical/composers` | `ClassicalComposer` rows | `artist_id`: only that artist's row, or none (#85) | `sort_name` (default), `name`, `work_count` |
| `music/classical/performers` | `ClassicalPerformer` rows | `role`: performers holding that role among their roles (#47); `artist_id`: only that artist's row, or none (#85) | `name` (default), `recording_count` |
| `music/classical/works` | `ClassicalWorkEntry` rows | `composer_id`; `performer_id` (recording counts scoped to that performer, #32); `year_from` / `year_to` on composition year (#43) | `composer` (default, then catalogue number), `name`, `composition_year`, `recording_count` (#60) |
| `music/classical/recordings` | `Recording` list in the fixed order of #18 | `work_id`; `performer_id`; at least one of them (#81) | none |
| `music/classical/other_tracks` | `Track` list of classical tracks without a work (#33) | `artist_id` (required); `as_composer`: composer credits when true, other credits when false | `name` (default), `year`, `timestamp_added` |
| `music/has_classical_content` | `bool` (Stage 3c) | none | none |

Who appears where:

- **Composers** are artists with a composer credit on a classical track. `work_count` counts their classical works, `recording_count` the recordings of those works.
- **Performers** are artists with a performing role (conductor, orchestra, ensemble, choir, soloist, performer) on a classical track. Lyricists and arrangers are not performers (#29).
- **Works** are works with at least one classical track (#67). `recording_count` counts recordings as defined in #76.

Detail headers use the existing commands (`music/artists/get`, `music/works/get`). A composer's page lists `music/classical/works?composer_id=…`, a performer's page `music/classical/works?performer_id=…`. Favouriting a whole recording is done by the frontend favouriting each of its movement tracks with the existing favourite commands (#78).

## Frontend integration approach

### Coexistence with standard browse views

The existing Artists / Albums / Tracks views are unchanged. The Classical view is a parallel lens over the same data, not a replacement.

### Where it lives in the navigation

Single top-level "Classical" entry in the main navigation, greyed out for users with no classical content (same pattern as Audiobooks / Podcasts). See Decisions log #6.

### Tab layout inside the Classical view

Three tabs: **Composers / Works / Performers**. The Performers tab carries role-filter chips: *All / Conductors / Orchestras / Chamber groups / Choirs / Soloists / Other performers*. Considered five tabs (separate Conductors and Ensembles) and four tabs (with a Search tab) — both rejected. See Decisions log #8.

Creator roles (`LYRICIST`, `ARRANGER`) are **not surfaced in the Performers tab** — see Decisions log #29.

### View structure (low-fidelity)

**Composers tab.** Alphabetical grid of composers with sort options (Composer / Sort name), a text filter (essential at scale — real libraries have hundreds of composers), and period filter chips (future polish). Click a composer → composer detail page.

**Works tab.** List of works with columns: Composer / Title / Catalog number / Composition year / Recordings count. Text filter, date range filter (composition year), sort options (Composer / Title / Year composed / Recording count). Arrangements appear as separate rows alongside originals, distinguished by "(arr. X)" in the title. Click a work → Work detail page.

**Performers tab.** Grid of performers with role-filter chips (see above). Click a performer → performer detail page.

#### Sort defaults per view

- Composers: Sort name ascending (surname-first when SORT tag present, else display name).
- Works: Composer name, then Title, then Composition year (implicit tiebreakers).
- Performers: Sort name / display name.

#### Per-performer scoping of counts on Performer detail pages

Counts on a Performer detail page (header summary stats, per-Work `recording_count`, per-collaborator counts) are **scoped to this performer's contributions**, not library-wide totals. Karajan's page showing "Beethoven Symphony No. 5 · 8 rec." means 8 Karajan recordings of Beethoven 5. Same principle as Decisions log #15's contextual filter on Work detail. See Decisions log #32.

#### "Other tracks" sections on Composer and Performer detail pages

To prevent empty / partially-empty detail pages when an entity's library credits are all on Workless tracks, both Composer detail and Performer detail render a secondary section after the canonical Works list:

**Composer detail:**
1. **Works** (primary) — canonical compositions sorted by catalog number (default).
2. **Other tracks** (secondary) — tracks credited to this composer where `Track.work IS NULL`. Hidden when empty. Sort options: **Name** (default, alphabetical by track title), **Year** (release year), **Date added**. Album-grouping sort deliberately omitted.

**Performer detail** (Conductor / Soloist / Orchestra / Ensemble / Choir / Other performer):
1. **Works performed** (primary) — canonical compositions where this performer has a credit on at least one linked track. Per-Work `recording_count` scoped to this performer.
2. **Other tracks** (secondary) — tracks where this performer has any non-composer credit and `Track.work IS NULL`. Hidden when empty. Same sort options as Composer detail's Other tracks: **Name** (default), **Year**, **Date added**.

The "Other tracks" surface is **local to detail pages only** — the Classical view's Works tab stays Work-centric and free of synthetic Work entities. See Decisions log #33.

### Search integration

**Stage 8 — Basic Classical chip.** Add a *Classical* master chip to the existing global search alongside the current chips. When selected, returns up to 50 mixed classical results (composers, works, performers, classical-credited tracks) in a flat list. Single-term substring match against extended `search_name` fields and role-typed credits.

**Stage 9 — Nested chip hierarchy.** Extends the Classical chip with a second level of chips (Composers / Works / Performers) when activated, plus a third level inside Performers for role narrowing.

### Future polish: instrument filter

A Soloist chip with a further instrument filter (violin / piano / cello / etc.) is a natural future refinement once real usage justifies it. Deferred.

### Future polish: work-type filter on the Works tab

Symphonies / Concertos / Operas / Chamber Music as filter chips on the Works tab. Deferred.

### Detail pages

**Composer detail:** header (name, dates, image, sort name), Works list grouped by work_type (Symphonies / Concertos / etc.) then sorted by catalog number, "Other tracks" section for Workless credits.

**Work detail:** header (title, composer, catalog numbers, key, composition_year, work_type), Recordings list with filter box (see #15a) and date range filter for performance year, Related Works section for arrangement chain (bidirectional — "arrangement of..." and "arrangements of this work..."), OTHER VERSIONS reused for unmatched suggestions.

**Performer detail:** header (name, role — Conductor / Orchestra / etc., image, sort name, per-scoped counts), Works Performed list (per-Work recording counts scoped to this performer), "Other tracks" section.

### Navigation pattern: contextual filter on Work detail

All "list of works" views navigate to the same Work detail page. When arrival happens from a performer-filtered context (Conductor / Soloist / Orchestra / Ensemble / Choir detail), the Work detail page applies an implicit recording filter to that performer with a "Show all" escape hatch. From Composer detail, Works tab, Search, or OTHER VERSIONS, no filter is applied. See Decisions log #15 (with refinement #15a).

### Recordings link back to source albums

Each recording row on Work detail links back to the album it lives on, so users can navigate from a specific recording to its full album context.

### Context menu navigation

Right-click / long-press context menus on tracks, albums, artists, works and recordings expose classical-aware options (View in Classical view, Show all recordings of this Work, etc.) when the entity is `is_classical=True`.

## Decisions log

Records of the substantive design questions that came up during drafting and their resolutions, so reviewers don't have to re-litigate them.

1. **Duplication between `artists` and `credits[role=MAIN_ARTIST]`.** *Resolved:* `artists` canonical for headline; `credits` canonical for non-headline roles; server keeps `MAIN_ARTIST` entries in `credits` mirroring `artists`.
2. **Movements as Works vs. just movement fields.** *Resolved:* parent Work only with `movement_*` fields on Track is the default. Movement-Works only created when the source supplies a distinct MBID for them.
3. **`WorkType` granularity.** *Resolved:* 12 common types + `OTHER`. Easy to extend later; consumers should fall back to `OTHER` for unknown values.
4. **`Credit.position` semantics.** *Resolved:* per-role ordering, each role group starts at 0.
5. **Period / era field.** *Resolved (revised):* in scope as a new optional `Artist.period: Period | None` field with seven enum values (Medieval / Renaissance / Baroque / Classical / Romantic / Modern / Contemporary). Original concern about "no canonical source" addressed by tiered population with a deliberate inversion: **GENRE-tag period is primary (user-controlled override path)**, **MB enrichment is secondary (automatic fallback)**. Inverts the usual MBID-canonical rule for this one field because period for boundary composers is genuinely subjective. MB inference uses **floruit midpoint** (approximated as `(birth + 25 + death − 5) / 2`), not death-date — death-date misplaces Handel (d. 1759) into Classical despite being canonical Baroque; floruit handles long-lived composers correctly. Lives on Artist (not Work). Used as a **filter chip** on Composers and Works tabs, not as a sort axis.
6. **Promoting classical sub-views to main nav vs. internal tabs.** *Resolved:* single top-level "Classical" entry with internal tabs.
7. **Whether to recommend Classical Extras (Picard plugin) to users.** *Resolved:* **actively recommend against it for new tagging.** Plugin destructively rewrites `ARTIST`, produces wrong data when MB lacks Work info, encodes hierarchy with trailing `::` separators, configuration variance is enormous. Standard Picard with iTunes-style movement tags enabled gives the parser the same signal without the destructive ARTIST rewrite. MA's Stage 4 parser supports the plugin's common output tag names as fallbacks so existing Classical-Extras-tagged libraries work without re-tagging.
8. **Tab layout inside the Classical view.** *Resolved:* three tabs — Composers / Works / Performers — with role-filter chips inside Performers. Considered five tabs (separate Conductors and Ensembles) and four tabs (with a Search tab), both rejected.
9. **"Other performers" chip in the Performers tab.** *Resolved:* include it. Catches `role=PERFORMER` (the catch-all role for credits that couldn't be more specifically classified — missing instrument, generic MB relationship, session musicians, etc.).
10. **Where Classical search lives.** *Resolved:* in the existing global search bar via a *Classical* master chip, not as a tab inside the Classical view. Auto-activate the Classical chip when search is invoked from the Classical view for context-aware default scope.
11. **Staging Classical search across two PRs.** *Resolved:* Stage 8 ships the basic Classical chip returning a flat list of up to 50 mixed results. Stage 9 adds the nested chip hierarchy.
12. **Search backend upgrade (FTS5, multi-term token-AND, ranked results).** *Resolved:* out of scope for the classical project entirely. MA-wide search infrastructure needs its own RFC.
13. **Support for Roon and Classical Extras tag conventions.** *Resolved:* the parser reads a small set of well-known fallback tag names from each. We don't *recommend* either tagger to users, but alternative tag names are read as fallbacks so users coming from those tools work without retagging.
14. **Classical as an album-type filter.** *Rejected.* The existing album-type filter (Live / Soundtrack / Compilation / etc.) draws from MusicBrainz's release-type taxonomy and describes production context. Classical is a genre/classification that cuts *across* release types.
15. **Navigation: contextual filter on Work detail.** *Resolved.* All "list of works" views navigate to the same Work detail page. When arrival happens from a performer-filtered context, the Work detail page applies an implicit recording filter to that performer with a "Show all" escape hatch. From Composer detail / Works tab / Search / OTHER VERSIONS, no filter is applied.
15a. **Explicit filter input on Work detail (refines #15).** The contextual filter described in #15 is reached via an **explicit filter affordance** at the top of the recordings list. A free-text input field (placeholder *"Filter recordings…"*) is available on every Work detail page. On performer-context arrival the input is replaced by the existing "Showing N recordings by [name]" status banner with SHOW ALL. On manual typing, filter applies dynamically. On Enter, input transforms into the same banner. Clicking the banner returns to editable input with the term pre-filled. Filter matches against any visible metadata on recording rows — all performer names, album name, recording year. Side benefit: addresses the scale problem for heavily-recorded works (Beethoven 5 has hundreds of MB recordings; Bach BWV 1041, Vivaldi *Four Seasons*, Pachelbel Canon are similar).
16. **Recording year provenance on Work detail.** *Resolved:* sourced from MusicBrainz Recording's first-release-date when MB enrichment is available. Displays original-recording dates correctly for reissues — a 1962 Karajan recording released in a 2010 box set displays as 1962, not 2010. Falls back to album release date when MB data isn't available.
17. **Grouping recordings on Work detail.** *Superseded by #76.* *Originally resolved:* recordings are grouped by MusicBrainz Recording ID when MB enrichment is present, else by the heuristic `(Work + conductor + ensemble + recording_year)`. Each recording collapses its movements into a nested ordered list beneath the header row. The source album is **not** the grouping key — a single recording can be re-released on multiple albums; the expanded view shows the source album as a separate link (`→ Album Title (year)`) so the user can navigate to the album context, but the grouping is per-performance, not per-release. Two recordings by the same conductor and ensemble from different years appear as separate rows (e.g. Karajan/BPO 1962 and Karajan/BPO 1977 are distinct performances of Beethoven's 5th).
18. **Sort order on Work detail recordings.** *Resolved:* recordings are sorted by a fixed multi-key comparator with **no user-facing sort control**. Alternative sorts on a single Work's recordings are not useful enough to justify a control, so the page renders in one canonical order:

    1. `year` ascending (chronological interpretive history — 1962 Karajan before 1977 Karajan before 1979 Bernstein reads as an arc of interpretations over time).
    2. Conductor display name ascending (case-insensitive) for same-year ties.
    3. Ensemble display name ascending (case-insensitive) for same-year same-conductor ties.
    4. Recordings with null `year` sort at the end so they do not lead the page with an "undated" row before actual dates.

    Use `Intl.Collator(undefined, { numeric: true, sensitivity: "base" })` for the name comparisons to match the collator convention already used in the tab views (diacritic-blind, case-insensitive, natural-ordering in one shot). Applied in `getWorkRecordings` (or in the Work detail displayed-recordings pipeline) before rendering. Note the deliberate asymmetry with the Works tab and Composer detail works list, both of which do have user-facing sort controls: Works tab defaults to composer then catalog number; Composer detail sorts by catalog number so canonical Op. / BWV / K. order is preserved, empty catalogs last.
19. **Related Works section on Work detail.** *Resolved:* Work detail has a Related Works section below the recordings list that expresses the arrangement chain in both directions. On an arrangement Work, it shows "This is an arrangement of..." with a link back to the source Work (from `arrangement_of`). On a source Work that has arrangements, it shows "Arrangements of this Work..." with links out to the derivative Works (reverse lookup on `arrangement_of`). Renders nothing when a Work has no arrangement links either way, so most Works do not show the section. The arrangement paths exist in the design but are currently unexercised in the mock fixtures; will fire naturally once real Work data with `arrangement_of` populated flows in from MB enrichment.
20. **"More info" appears on movement menu but not recording menu.** *Resolved:* movements are first-class Track entities with a canonical detail page. Recordings are emergent groupings, not entities, so they have no canonical detail page; every "tell me more" path is already covered by other menu entries.
21. **Classical context menus reuse standard multi-artist suppression to make room for the performer submenu.** *Resolved:* the standard MA context-menu builder suppresses the "Go to artist" entry when a track has more than one artist. Rather than fighting that rule, the classical menu construction **deliberately triggers it**: the synthetic Track built for a classical row pushes composer + every performer into a single `artists[]` array, guaranteeing more-than-one so the generic "Go to artist" is suppressed. That clears a slot, into which classical entries are then spliced — Go to composer, Go to work (omitted if workless per #38), and a Go to performer submenu populated from the classical credits. So the pop-music rule is preserved unchanged; the classical view uses it as a mechanism rather than replacing it. There is a real coupling here between the credit-packing in `synthesiseTrack` and the menu builder's suppression rule: break that coupling and a redundant menu entry reappears.
22. **Where Composer detail lives in the URL scheme.** *Resolved:* `/classical/composer/{artist_id}`. Same Artist entity as the standard Artist detail but under a classical-aware route that triggers the composer-centric view.
23. **Favouriting a recording.** *Resolved:* favouriting a recording is a multi-write under one user action — favourites all movement tracks that make up the recording atomically. Un-favourite is the inverse. See implementation note for Stage 3.
24. **Handling a missing movement number (`MOVEMENT`, see #66) when `MOVEMENTNAME` is present.** *Resolved as intent for the Stage 4 parser:* when a track has `MOVEMENTNAME` but no explicit `MOVEMENTNUMBER`, the parser fills the gap in the following order.

    1. **Leading Roman numeral (I through XX, case-insensitive)** followed by a delimiter — a dot, colon, dash, or whitespace. Convert to integer. Matches "I. Allegro", "II. Andante con moto", "III. Scherzo", "IV. Allegro", up to "XX. …". Extremely common in Picard-derived MOVEMENTNAME values.
    2. **Leading Arabic numeral** followed by the same delimiter set. Matches "1. Allegro", "3. Scherzo", "10. Finale".
    3. **Range sanity check.** If the inferred number exceeds `MOVEMENTTOTAL` (when set), discard it as spurious (the leading numeral is probably part of the title rather than a movement index) and leave `movement_number` null.
    4. **Give up.** If none of the above resolves, leave `movement_number` null. Better a hole than a fabricated wrong number.

    Movement number is deliberately **not** inferred from `TRACKNUMBER`, `DISCNUMBER`, or file position on disk. A track's position on its source album can bear no relation to its movement position on the underlying Work (compilations, split-disc boundaries, prelude tracks, filler tracks around a work), and inferring from those sources risks silent wrong-number assignments that are worse than a null. When the tag path fails, the frontend falls back to natural name ordering rather than the parser guessing.
25. **Composer credits are per-track only.** *Resolved:* the Picard tag mapping defines `COMPOSER` as a per-track field and does not define an album-level composer tag (no `ALBUMCOMPOSER`, no album-level equivalent). So composer credits are read per-track and only per-track; there is no album-level composer to inherit from. Where `Album.credits` shows composer entries in the model, they are aggregated from the union of the album's tracks' composer credits at load time (a derived convenience, not a stored album-level tag). If a track has no `COMPOSER` tag, its composer credit stays empty regardless of what other tracks on the same album carry.
26. **`WORK` tag with unusual case / whitespace.** *Resolved (revised, see #59):* the parser trims the value (NFC, surrounding whitespace). Work titles are matched the way the library matches artist and album names, ignoring case, punctuation and accents. Storage preserves the original spelling.
27. **Multi-value `MUSICBRAINZ_WORKID` and `WORK` tags.** *Resolved:* Picard writes semicolon-separated values when a Recording is linked to more than one Work in MusicBrainz — typically parent + movement or arrangement + source. Parser splits on `; `; the **last entry is the canonical primary** (Picard's convention is most-general → most-specific). Earlier entries resolve via Stage 6 MB enrichment into `Work.parent_work` or `Work.arrangement_of`. Without MBIDs, a multi-value `WORK` tag is ambiguous; parser falls back to last-value-as-primary.
28. **Within-track artist name resolution (substring-only carve-out).** *Superseded by #68.* *Originally resolved:* the general rule (Matching policy: "Canonical entity resolution via MBID") is that fuzzy matching is not attempted. One **deliberate carve-out**: within a single track, when one credit is MBID-anchored and another credit on the same track has a text-only name that is a **substring** of the MBID-canonical name, the parser merges the text-only credit onto the canonical Artist entity. Catches the common honorific / formal-name variation case. The carve-out is intentionally narrow: within a single track only, substring-match only (no Levenshtein / token / phonetic), anchored by at least one MBID on the track.
29. **Creator roles (`LYRICIST`, `ARRANGER`) excluded from the Performers tab.** *Resolved:* the Performers tab surfaces **performing roles only** — `CONDUCTOR` / `ORCHESTRA` / `ENSEMBLE` / `CHOIR` / `SOLOIST` / `PERFORMER`. Creator roles are visible on Track detail's credits panel and on Recording rows but do **not** appear in any Classical-view browse tab. Considered putting them under the Performers / "Other performers" chip, rejected because it's a semantic mismatch (lyricists don't perform) and no major classical streaming service exposes librettist/lyricist as a browse axis.
30. **Per-entity `is_classical` computed fields.** *Resolved:* `Track.is_classical`, `Album.is_classical`, and `Artist.is_classical` are exposed as derived boolean fields on the wire, computed server-side per the Classification policy rules. Clients treat them as read-only. Fields are derived/cached, not stored canonical state, so recomputation on credit changes is Stage 3's implementation responsibility.
31. **Extended Track credits panel deferred to future polish.** *Resolved:* the structured role-typed credits panel on Track detail is **deferred**. Stage 7 ships without it. Track detail continues to use the existing `metadata.performers` flat-string display, with `Track.is_classical` gating any classical-specific UI. **Side effect:** `LYRICIST` and `ARRANGER` credits become **invisible in the UI** until the panel ships — the data exists in `track_artists`, available via the API, but no Track-detail surface currently renders it. Acceptable trade-off; the panel is fully additive when it lands.
32. **Per-performer scoping of counts on Performer detail pages.** *Resolved:* counts on a Performer detail page (header summary stats, per-Work `recording_count`, per-collaborator counts) are **scoped to this performer's contributions**, not library-wide totals. Same principle as Decisions log #15. Stage 3d API endpoints serving performer-scoped routes must compute counts with the performer filter applied.
33. **"Other tracks" sections on Composer and Performer detail pages.** *Resolved:* a composer or performer may have credits on tracks that lack `Work` linkage. To prevent empty / partially-empty detail pages, both Composer detail and Performer detail render a secondary **"Other tracks"** section below the canonical Works list. Both sections are hidden when empty. The "Other tracks" surface is **local to detail pages only** — the Classical view's Works tab stays Work-centric and free of synthetic Work entities. Considered creating synthetic `UNKNOWN` Work entities (rejected — pollutes the global Works tab). Considered tightening tab indices to exclude entities whose credits are all Workless (rejected — hides legitimately classical content). Sort options: Name (default), Year, Date added.
34. **Work-creation gated by classical-context signal.** *Superseded by #67.* *Originally resolved:* an early draft treated `MUSICBRAINZ_WORKID` or `WORK` as sufficient on its own. Real-world Picard behaviour breaks this: with "Use track relationships" enabled, Picard writes `MUSICBRAINZ_WORKID` for **rock / pop / jazz tracks** too — MB models a Beatles or Led Zeppelin song as a Work the same way it models a Beethoven symphony. Without gating, every Picard-tagged rock album would create Work entities and trigger classical classification, polluting both the Works browse tab and the Classical view's track index. **Fix:** Work creation now requires a `MUSICBRAINZ_WORKID` / `WORK` / composer-plus-movement signal **plus** a classical-context corroborator — classical genre on track / album / `artist.nfo` / `album.nfo`, `is_classical=1` tag, or (at Stage 6 enrichment) MB-confirmed classical Work type. Without classical context, the `MUSICBRAINZ_WORKID` is **preserved on the track row** for re-evaluation but no `Work` entity is created and no classification cascade fires.

35. **Serif typography reserved for classical identity text.** *Resolved:* the Classical section uses a scoped `--font-classical-serif` CSS custom property (Roboto Serif, ui-serif, Georgia fallback chain, `font-optical-sizing: auto`) applied to identity text only — the section title, tab labels, composer names, work titles, and movement titles. Movement titles are the only italic serif in the whole application ("I. Allegro con brio" set like a score marking). Ordinary UI text, chrome, and controls stay in the default sans-serif. Rationale: evokes a concert programme or liner notes without changing the app's overall visual identity. The custom property is scoped to `.classical-typography` on the shell so no non-classical view inherits it. Consumers rewriting the frontend should preserve the identity-only rule; applying serif to chrome breaks the effect.

36. **Nav entry conditionally disabled via `hasClassicalContent` probe.** *Resolved:* the "Classical" sidebar entry is disabled when `store.hasClassicalContent === false`. Same pattern as Audiobooks / Podcasts. The store field is tri-state: `undefined` (not yet probed), `true`, `false`. Nav is disabled only for explicit `false` — an undefined value keeps the entry enabled so the section isn't hidden while the probe is in flight. `hasClassicalContent()` is called once at app initialisation from `App.vue` after the API bootstraps, not per-render.

37. **URL is source of truth for tab and contextual filter; sort and search are local.** *Resolved:* filter state that identifies "what am I looking at" lives in the URL (active tab as path segment, performer-context filter as `?filterByArtistId=X`, role chip as `?role=conductor`). Filter state that is incidental or transient (typed search term, sort order) stays as local component state. The asymmetry is deliberate: a filtered performer-view is worth sharing via URL; a half-typed search term is not. Routing consequences: bare `/classical` redirects to the remembered tab (localStorage `frontend.classical.last_tab`); `router.replace` (not `push`) is used for chip changes so browser history doesn't pile up with chip clicks; "All" clears the query param entirely rather than encoding `role=all`.

38. **Menu absence over greyed-out entries.** *Resolved (UX principle for context menus):* when a classical menu entry has nothing to point at (a workless track's "Go to work", a composer submenu for a track with no composer credit, an empty performer submenu), the entry is **omitted entirely** rather than rendered greyed-out. Applies uniformly to `gotoComposer`, `gotoWork`, and the `Go to performer` submenu. Reasoning: greyed entries add visual noise and imply the user did something wrong; absence just presents what is available. Menu builders return `null` for these entries and the frame filters them out.

39. **Composer detail is a catalogue (navigation only); Performer detail is interactive.** *Resolved:* the Works list on Composer detail is a **catalogue view** — rows navigate but have no play, favourite, or context menu affordances. Reasoning: a composer's works page is for browsing what exists, not for immediate playback of specific recordings. The Works Performed list on Performer detail is the **inverse**: each row carries a right-click menu and a `ClassicalRowActions` cluster (library / favourite / play / overflow). Reasoning: a performer's page is about their recordings, so acting on those recordings from the list is the natural flow. Consequence: on Performer detail, the work row shows composer as a small muted caption *above* a bold work title — inverting the usual "Composer: Title" ordering — because the title is what the user is scanning for; the composer is context.

40. **Recording card credit hierarchy.** *Resolved:* recordings render two credit tiers with weight and size expressing importance. **Bold first line:** conductor / orchestra, followed by year in parentheses at normal weight, followed by duration in square brackets with `font-variant-numeric: tabular-nums`. **Lighter, smaller second line:** performer credits (soloists, ensembles, choirs). Rationale: conductor and orchestra are the recording's identity; soloists are subordinate detail. A missing name falls back to the raw ID rather than vanishing — an integration gap is made visible rather than silently swallowed.

41. **Primary click semantics vary by row type.** *Resolved:*

    | Row | Left click | Right click |
    |---|---|---|
    | Recording header | expand / collapse | recording menu |
    | Movement | play that movement (`.stop` on event) | movement menu (`.stop`) |
    | Other track | play the track | track menu |
    | Composer's work | navigate | (no menu) |
    | Performer's work | navigate | recording menu |

    Playing a whole recording is done from the explicit play button on the recording header, never from the header click. Movement-row events use `.stop` because they are nested inside the expanded recording body and would otherwise bubble to the recording's expand toggle.

42. **RecordingsFilter is one control in two states.** *Resolved (refines #15a):* the recordings filter and the "you are looking at a subset" banner are the same control in two states, not two components stacked. Editable state: plain search input with placeholder "Filter recordings…". Committed state: status banner (e.g. "Showing 3 recordings by Karajan") with a Show all button on the right. A commit is either user-driven (Enter, kind `"text"`) or arrives from context (navigating in from a performer, kind `"performer"`). Clicking the banner text returns to editable input pre-filled with the term. Matching is diacritic-blind substring via the shared `normalizeForFilter` helper, over a memoised haystack per recording (conductor / orchestra / performer names / credit names / source album / year as text). Empty-match state uses a `genericNoMatch` fallback message when other filters (date range) are also narrowing the list, so the message never wrongly blames the typed term.

43. **YearRangeFilter design.** *Resolved:* the date range filter on the Works tab (composition year) and Work detail (performance year) is a two-input year range with a shared "mat" (a rounded surface holding label + both boxes) so the pair reads as one control rather than two loose inputs beside a caption. Behaviour:

    - Placeholders are the real earliest and latest years present in the list, so the control advertises the span the library actually covers.
    - Part-typed years settle on blur AND on Enter, never while typing.
    - Left box pads with zeros, right box pads with nines: `19` becomes 1900 in the left box and 1999 in the right, so a part-typed year stands for the span it opens.
    - Bounds are read low-to-high regardless of which box they were typed into.
    - Items with no year on file drop out as soon as either bound is set (user's explicit choice).
    - Clear (×) is always laid out (hidden when inactive) so the mat never changes width as a range is typed.
    - Digits only, four characters max, sanitised on input.
    - Mat border takes accent colour when the range is active.
    - Accessibility: `role="group"` + `aria-labelledby` on the mat, generic per-box labels ("Earliest year", "Latest year") because the same control means composition year on one page and performance year on the other.
    - The range logic lives in a shared `useYearRange` composable so both pages behave identically.

    Which date each page filters on:
    - Works list: `Work.composition_year`.
    - Work detail: `recording.year` (performance year, per #16).
    - Show all on the filter banner and navigating to another work both clear the range.

44. **Stage 3 split into four stacked parts.** *Resolved:* **3a** credits foundation: read and write role-typed credits on tracks and albums, keep `artists` equal to the `MAIN_ARTIST` credits ordered by `position`, and make existing code role-aware (artist lists, merges, artist removal, search and sort joins, duplicate detection). **3b** `WorksController`: library-only like genres, `Track.work` / `movement_*` read and write, cleanup, favourites. **3c** `is_classical` classification per the Classification policy, recomputed when its inputs change, plus the "has classical content" probe. **3d** classical browse API: composers and performers lists with counts, composer works, work recordings, performer works with scoped counts, other tracks, favouriting a recording. Each part is its own branch stacked on the previous one.
45. **API returns real objects.** *Resolved:* the classical browse commands return the standard server objects (`Artist`, `Work` / `WorkSummary`, `Track` with credits and movement fields) plus the `Recording` type and counts. The frontend adapts its mock shapes to these rather than the server mirroring the mockup's flat summary types.
46. **Recordings are grouped server-side.** *Resolved (refines #17):* the server groups a Work's tracks into `Recording`s, by MusicBrainz Recording ID when known, else by Work + conductor + ensemble + recording year. Every client gets the same grouping, and playing or favouriting a whole recording uses it.
47. **Performer roles on the Performers tab.** *Resolved:* each performer carries one *main* role for display (the performing role with the most credits) and the list of all their performing roles. The role chips filter on the full list, so someone credited as both conductor and soloist shows under both chips while their card shows one role.
48. **Paging.** *Resolved:* the classical list commands accept the usual `limit` / `offset` / `search` / `sort` parameters like every other library listing. The frontend may keep loading everything for now.
49. **Work storage.** *Resolved:* `Work.composers` is stored in a `work_artists` link table (work, artist, role, position) instead of a JSON column, so "works by composer X" can use an index and artist merges and removals keep it correct; the role column also holds work-level arrangers. `Work.parent_work` is stored as a `parent_work_id` column referencing `works`, so names never go stale and "children of a work" is indexable. `composition_year`, `language` and `musical_key` get their own columns.
50. **`metadata.grouping` and `metadata.performers` are not deprecated.** *Resolved:* `grouping` is a general-purpose tag used outside classical, so `Track.work` does not replace it. `performers` becomes redundant once credits are populated; the intended end state is that the server derives it from credits so older clients keep working. That and any deprecation are decided after Stage 5, when providers fill credits.
51. **Unknown `Period` values.** *Resolved:* `ArtistRole` and `WorkType` fall back to `PERFORMER` / `OTHER`, but `Period` has no neutral member, so an unknown period deserialises to `None` on `Artist.period` instead of raising.
52. **List views carry no credits.** *Resolved:* the summary (list) versions of tracks and albums do not include credits, so long lists stay as light as before; credits come with the full item and with the classical commands. The models still serialise an empty `credits` list on summaries, which is accepted.
53. **Build order.** *Resolved:* 3a, 3b, 3c, then Stage 4, then 3d. The browse commands of 3d are built after tag parsing so they can be checked against a real tagged library; the 3d branch stacks on Stage 4.
54. **A refresh without credits keeps stored credits.** *Resolved:* when an item is fully refreshed (overwrite) from a source that sends no credits, the stored non-main credits stay, the same rule as an empty `artists` list. A source that does send credits replaces them.
55. **Works are full-text searchable.** *Resolved:* the `works` table joins the other media tables in the FTS5 search index, so the Works list supports the same search as other library lists (#48). Part of the Stage 2 schema.
56. **Works without tracks are removed.** *Resolved:* the library clean-up removes a work once no tracks link to it, unless another work still refers to it as its parent work or as the original of an arrangement.
57. **Composer-less works only match each other.** *Resolved (corrects the Work matching policy):* a work with a title but no composer is matched by normalised title only against other works that also have no composer. Common titles ("Symphony No. 5", "Requiem") would otherwise merge a badly tagged recording into another composer's work. Works without a composer come from incomplete tags, sources that name a work but no composer, and anonymous or traditional works.
58. **Work fields on a refresh.** *Resolved (extends #54):* on a full refresh, a work's year, key, language and type keep their stored value when the source sends none, the same as composers, catalog numbers, parent and arrangements. A source that sends a value replaces it.
59. **Work title matching.** *Resolved (revises #26):* titles are compared with the library's existing strict name check, which ignores case, punctuation and accents, so "Symphony No. 5" matches "Symphony No 5" and "Ma mère l'Oye" matches "Ma mere l'Oye". Composers must still match (or both be absent, #57).
60. **Work sort options.** *Resolved:* works sort by title (`name`), by composer (`composer`, the first composer's sort name, then catalogue number, then title) and by year composed (`composition_year`), each with a `_desc` variant; works without a composer, catalogue number or year sort last. Recording count is added with the Recording grouping in 3d. Works offer no separate `sort_name` sort: no tag or MusicBrainz field supplies a work sort name, so it would only be the title with some leading articles moved, which suits classical titles badly (*Le nozze di Figaro* belongs under L). Generic date added, date modified, random and favourite-date sorts are not offered either; unknown keys fall back to title. Titles and catalogue numbers sort in natural order ("Symphony No. 2" before "No. 10", "Op. 9" before "Op. 67") through `name_sort` and `catalog_sort` keys stored with each work, with zero-padded numbers.
61. **The classical genre test uses the library's curated genres.** *Resolved:* a track or album counts as having a classical genre when it is linked to the library's curated "classical" genre, which raw genre tags map onto through its alias list (Baroque, Opera, Symphony, Cantata, Lieder and many more). Users can tune it by editing the aliases, and no second keyword list is kept in code. Real libraries show crossover albums tagged "Classical" alongside rock or pop (string and cello covers of rock songs); those count as classical, in line with the inclusive Classical view rules.
62. **The classical tag is stored, yes only.** *Resolved:* tracks and albums carry a `classical_tag` (models and a column), set when the source marks the item as classical (the `is_classical=1` tag). It only adds: a tagged track is classical, a tagged album is classical along with all its tracks. There is no stored "exclude" value; the per-item exclude override stays future polish as described under User overrides. The computed `is_classical` flags remain server-side only (#30).
63. **An album's own genre counts.** *Resolved:* an album linked to the curated classical genre is classical, like an album with the classical tag, and so are all its tracks. Streaming services often set the genre on the album only. An album is otherwise classical when more than half of its tracks are classical by their own tag, work or genre.
64. **Accepted trade-offs of the classification.** *Resolved:* a classical tag removed from a file is not picked up (the yes-only tag never clears), list (summary) versions of tracks and albums do not carry the classical flag (full items and the classical commands do), and `has_classical_content` looks at the whole library. Wrong aliases in the default curated classical genre (Alternative, K-Pop, J-Pop, Japanese Music, Soundtracks and Musicals, Christian & Gospel, March) are an existing genre-mapping bug to be fixed separately, not worked around here.
65. **Stage 4 split.** *Resolved:* 4a reads the classical tags in the tag parser (all formats, with tests, no library changes); 4b maps them into the library (credits with roles from the performer text, works, movements, the classical tag, composer periods) and re-reads existing libraries once so unchanged files get their classical tags. CUE sheet support (4c) is deferred, because classical `REM` lines would be an invented convention.
66. **Tag names follow the Picard tag map.** *Resolved:* the reference is the Picard tag map, which corrects earlier text: the Vorbis movement number is `MOVEMENT`, not `MOVEMENTNUMBER`. MP3 work is read from `TXXX:WORK`; when that is absent, `TIT1` is the work if the file has a `GRP1` frame (Picard's iTunes compatible style) or a MusicBrainz work id (Picard's ID3v2.3 files, which always write the work to `TIT1`); otherwise `TIT1` stays the grouping, so a plain grouping in a non-Picard file never becomes a work. Found on a real Picard-tagged library where 98 MP3s carried their work title in `TIT1`. Roon and Classical Extras names stay as fallbacks (#7, #13); a non-numeric Classical Extras `movement` value is read as the movement name. Picard fields without a matching role (`WRITER`, `PRODUCER`, `ENGINEER`, `MIXER`, `REMIXER`, `DJMIXER`, `DIRECTOR`) are not read, nor are WMA files, whose tags the server does not read today.
67. **Works are created for every work tag.** *Resolved (reverses #34, closes open question #4):* any `WORK` / `MUSICBRAINZ_WORKID` tag creates or links a Work, classical or not, so a future view of all works (all the covers of a song) needs no backfill. The classical flags decide what the Classical view shows, so having a work is no longer a classical signal, and `has_classical_content` looks at classical tracks only. A work counts as classical when any of its tracks is classical; whether that is stored or computed is decided in 3d.
68. **No within-track substring name joining.** *Resolved (drops #28):* joining "Bach" onto "Johann Sebastian Bach" because one contains the other risks wrong joins on shared surnames (C.P.E. Bach, Johann and Richard Strauss), and properly tagged files never need it. Credits match by MusicBrainz ID, else exact name; MusicBrainz enrichment can resolve the rest later.
69. **Roon credit format and value separators.** *Resolved:* Roon's `PERSONNEL` and `SOLOIST` tags are written as "Name - Role" (for example "Wolfgang Schulz - Flute"), per Roon's file tag documentation, and are read that way, with "Name (role)" as a fallback. Multiple values are separated with a semicolon, as MA's documentation advises; names are never split on "/", including in ID3 v2.3 files (Picard users set the v2.3 separator to "; ").
70. **Movement work titles are split into work and movement.** *Resolved:* plain Picard writes the work the recording is linked to, which for classical is usually a movement work titled "Parent: I. Movement" (the MusicBrainz classical style; verified against MusicBrainz data, for example "Symphony no. 5 in C minor, op. 67: I. Allegro con brio"). When a track has no movement tags and its work title has that shape, with the part after the last ": " starting with a Roman numeral or number followed by a period, the track links to the parent work and gets the movement name and number from the rest. The movement work's MusicBrainz id is kept on the track for Stage 6. MusicBrainz's numbered-part form "No. 4." also counts as a movement number ("Five Mystical Songs: No. 4. The Call"). Unnumbered parts and opera or cantata sections ("Akt III, Szene I.", "Teil II, X. Choral") stay as tagged. When a track has movement tags and several work values, it links to the most general one.
71. **The plain "Classical" genre does not set a period.** *Resolved (corrects Populating `Artist.period`):* "Classical" is the everyday genre on almost every classical file, so it says nothing about the Classical period. Only unambiguous names set a composer's period (Medieval, Renaissance, Baroque, Romantic, Modern or 20th Century, Contemporary or 21st Century, and explicit forms such as "Classical Period" or "Classical Era"). Stage 6 fills the rest from composer dates.
72. **Performer roles from Picard's performer text.** *Resolved (refines Populating ORCHESTRA / ENSEMBLE / CHOIR / SOLOIST):* the instrument or role text is matched on whole words, case-insensitive: orchestra words (orchestra, philharmonic, sinfonia, symphoniker, philharmoniker) give ORCHESTRA, choir words (choir, chorus, chorale, chor, schola, singers) give CHOIR, ensemble words (ensemble, quartet, quintet, trio, consort, band) give ENSEMBLE, "conductor" merges into the CONDUCTOR credit, empty text or "performer" gives PERFORMER. Choir roles such as "chorus master" give PERFORMER with that text. Any other text is taken as an instrument or voice and gives SOLOIST with the text kept, so no instrument list has to be maintained (the earlier text sent unrecognised text to PERFORMER).
73. **Movement titles split whatever the movement tags say.** *Resolved (amends #70):* a work title with the "Parent: I. Movement" shape is split also when the track has movement tags, so all movements share one work. The movement name, number and total from the tags win; values parsed from the title only fill fields the tags leave empty. With movement tags and several work values, the track links to the most general value. A MusicBrainz work id is attached to the linked work only when work titles and ids pair up one to one; every other work id stays on the track for Stage 6.
74. **Stage 4 scope notes.** *Resolved:* credit artists are resolved lightly (MusicBrainz id, sort name, name) unless they are also the track or album artist, which keeps a scan fast; a composer's `artist.nfo` is therefore only read when the composer is also a track or album artist. A composer's period comes from `artist.nfo`, else `album.nfo`, else the track's own genres; agreeing on the most frequent period across all of a composer's tracks is left to Stage 6, which derives periods from composer dates.
75. **MusicBrainz placeholder artists give no credit.** *Resolved:* Picard writes MusicBrainz's special purpose artists as names, such as "[traditional]" as composer or "[anonymous]" as lyricist. A credit whose name is in square brackets is skipped, so these never become library artists (they would otherwise show up in the Composers tab). The track simply has no credit for that role, which is what the placeholder means. Seen on a real Picard-tagged library.
76. **What a Recording is.** *Resolved (corrects #17):* a MusicBrainz recording is a single track (one movement), so it cannot group a performance's movements. The server builds a Recording in two steps. Movements of a work group into one performance by their conductors, orchestras / ensembles / choirs and year. The same movement found on several albums (the same MusicBrainz recording id, else the same performers, movement and year) collapses to one track, so a reissue does not show as a second recording. A Recording lists every album it appears on (`albums`), as a small source details section in the frontend; the album holding most of its movements comes first (earliest on a tie), and the recording's tracks come from that album where possible. The year is the album year until Stage 6 (#16). A movement found on several albums takes the performers and year of its earliest release, so a reissue on a later box set joins the original performance when their MusicBrainz recording ids match; without those ids a reissue from a later year shows as its own recording until Stage 6. When a recording has no conductor, orchestra, ensemble or choir, its soloists and other performers tell performances apart, so two pianists' recordings of a sonata from the same year stay separate.
77. **List rows carry counts in small types.** *Resolved:* the classical lists return `ClassicalComposer`, `ClassicalPerformer` and `ClassicalWorkEntry` rows (see Classical list rows) instead of adding count fields to `Artist` and `Work`.
78. **Favouriting a recording is done by the frontend.** *Resolved (refines #23):* the recording's heart favourites all its movements by calling the existing favourite command per movement track; the heart shows as on when every movement is a favourite. No server command is added.
79. **The Stage 3d API contract.** *Resolved:* the commands, filters, sorts and row types in the Classical API section are the contract the frontend is built against.
80. **Classical lists follow the library visibility rules.** *Resolved:* every `music/classical/*` command and `music/has_classical_content` respect the calling user's allowed music sources and only consider tracks that are in the library, the same rules as the normal library lists, so the Classical view never shows a user something the Tracks or Albums views hide. The stored classical flags stay library-wide. `music/classical/recordings` takes no search or paging, as it returns one work's recordings in a fixed order.
81. **All of a performer's recordings in one call.** *Resolved:* `music/classical/recordings` accepts `performer_id` without `work_id` and returns every recording that performer performs on, per work in the order of the works listing and within a work in the #18 order. A performer page then needs one request instead of one per work. One of `work_id` and `performer_id` is required.
82. **Arrangement links carry their composers.** *Resolved, built in Stage 6:* on the full Work (`music/works/get`), `arrangement_of` lists the original works and a new `arrangements` field lists the works arranged from this one (decision #19's reverse direction), each as a slim work that includes its composers, so the page can show "Arrangement of Mussorgsky — Pictures at an Exhibition" and the reverse list from one call, following the #80 visibility rules. The links themselves come from MusicBrainz's "arrangement of" relationship in Stage 6; tags cannot supply them.
83. **Recordings without a conductor or orchestra lead with their performers.** *Resolved (refines #40):* when a recording has no conductor and no orchestra, its soloists, ensembles, choirs and other performers take the bold first line, each with their instrument when known ("Maurice André (trumpet), Jane Parker-Smith (organ) (1994)"), and the second line is left out. Solo, chamber and choral recordings otherwise show only a year on the first line and look as if nobody performs them.
84. **Composer and performer rows carry the artist's fanart.** *Resolved:* `ClassicalComposer` and `ClassicalPerformer` gain `fanart: MediaItemImage | None`, the artist's first fanart picked with the same hidden-source rules as the summary thumb (#80), so the wide list cards can show fanart instead of a cropped square thumb. `ArtistSummary` keeps its single thumb, so other lists stay light.
85. **Asking whether an artist is a classical composer or performer.** *Resolved:* `music/classical/composers` and `music/classical/performers` take an optional `artist_id` (a library artist id) and return only that artist's row, or an empty list, under the same rules as the lists (#29, #80). The normal artist page uses it to offer "Show composer" and "Show performer" links into the Classical view, and only calls it for library artists.
86. **A track without performer credits is performed by its track artists.** *Resolved:* in the Classical view, a classical track that holds no performing credit (#29) counts its main artists, except those that are also its composers, as performers with the general role `PERFORMER`. This applies everywhere performers are used: the Performers list and its counts, the `performer_id` filters, Recording grouping and `Recording.credits`. Nothing is stored, so it applies to every source without a rescan. Many files and most streaming tracks only name the performer as the track artist (a quarter of the classical tracks in the test library). A performer's main role (#47) is only the general `PERFORMER` role when they hold no more specific one, so a tenor with three soloist credits and many track-artist-only tracks stays a soloist. Stage 6 can replace the general role with the exact one from MusicBrainz recording relationships.
87. **A track without a work tag can take its work from a numbered movement title.** *Resolved (extends #70 / #73):* a track with no `WORK` tag (or its fallbacks) gets its work and movement from its track title, with the #70 rule unchanged: only a title whose part after the last ": " is a numbered movement is split ("Symphony No. 5 in C minor, Op. 67: I. Allegro con brio", "Work: 1. Movement", "Work: No. 4. Movement"). Any other title, such as "Adagio for Strings" or "Messiah: Hallelujah", gives no work and the track stays under Other tracks; an unnumbered split cannot tell "Messiah: Hallelujah" from "Beethoven: Für Elise". No composer is taken from the title or the track artist, as that would be a guess about how the user tags; the work's composer comes from a composer tag, else waits for Stage 6. The expected title format is documented for users. Like the work tag (#67), this applies to every track, classical or not: whether a track is classical is only settled later in the library and can change without a rescan, so the Classical view decides what it shows. Existing libraries read their files once more to pick this up. Stage 5 reuses the same parser for streaming track titles. Asked for by a tester whose files carry only title, artist, album and genre.
88. **The album artist is not a track performer.** *Resolved (confirms #86):* a track's performers come only from its own credits and, per #86, its track artists, as everywhere else in MA, where a track's artists come only from its artist tag and the album artist only belongs to the album. A track whose performer is only named as the album artist has no performer in the Classical view. Seen on a tester's library where an organist was the album artist on about 35 tracks but the track artist on 14.
89. **Stage 6 in three parts, MusicBrainz ids only.** *Resolved:* Stage 6 is built and verified as 6a (reading works from MusicBrainz, parent works, composers, composer periods, work type, composition year, language, catalogue numbers, the work type classical signal), 6b (merging works, duplicate works, arrangements in both directions with #82) and 6c (performer roles, recording years). Only items that already carry MusicBrainz ids are enriched; works and artists without one are not searched for by title or name, which keeps it reliable and in line with #87. Work descriptions and Wikipedia text for works are out of scope.
90. **The classical work type signal reads the top-level work.** *Resolved (corrects the Classical-context signal section):* MusicBrainz sets a work type only on the top-level work. Movement works have no type, and Lieder movements are typed "Song". The signal therefore follows the work's "parts" chain to the top and counts any `WorkType` except `OTHER`. "Song", no type and other MusicBrainz types map to `OTHER` and are neutral. Setting a classical type recomputes the classification of the work's tracks, albums and artists. The old "Stage 4 hold" is gone since #67.
91. **More work types.** *Resolved:* `WorkType` gains `ARIA`, `MOTET`, `MADRIGAL`, `PARTITA`, `SYMPHONIC_POEM`, `ETUDE`, `OPERETTA`, `ZARZUELA` and `INCIDENTAL_MUSIC`, which are classical in practice. They count for #90 and show their real type on the work. Models change only; the `work_type` column already stores the value.
92. **Composition year from the composer relationship.** *Resolved (corrects the `composition_year` notes):* MusicBrainz Works have no dates; the composer relationship carries the composition period (Beethoven's Fifth, 1804 to 1808). The composition year is its end year, the usual catalogue convention, else its begin year.
93. **Composer periods from life dates.** *Resolved (refines Populating `Artist.period`):* only persons holding a composer credit get a period from MusicBrainz, and only when no genre gave one. A living composer's working life ends at the current year. Without a birth year there is no period. Each period bucket includes its start year.
94. **Catalogue numbers.** *Resolved:* catalogue numbers (Op., BWV, K., D., Hob. and the like) are read from the work title for every work, without a network call, and, when the title gives none, from MusicBrainz for works with an id, so the composer then catalogue sort (#60) has data. MusicBrainz keeps catalogue numbers not as work attributes but as the work's "part of" links to series of type Catalogue, with the number written as a title writes it ("BWV 244", "op. 67"); other series, such as radio countdowns, are ignored. Its coverage is patchy (Winterreise only has D. 911), so titles stay the first source.
95. **Composer ids from MusicBrainz works.** *Resolved:* when a work has exactly one composer without an MBID and MusicBrainz lists exactly one composer for it, that composer gets the MBID, which merges spellings that share it ("Mahler" into "Gustav Mahler"). With several composers nothing is guessed. A work without a composer gets MusicBrainz's composer added (from the library, else on the music service MusicBrainz links them to, #119).
96. **Merged artists keep the oldest name.** *Resolved:* when artists merge on a shared MBID the oldest library artist and its spelling stay, as today. Using MusicBrainz's name (the main alias for MA's language, protected against later file reads) was considered and deferred, because it changes artist names across all of MA; a TODO in the merge code records it.
97. **How Stage 6 writes.** *Resolved:* MusicBrainz only fills empty fields; tags always win and nothing is renamed. A movement work's id is used only to find the parent work and attach the parent's id (and movement number) to the work the track links to, so tracks stay linked to the parent (#70, amends #2 and #27). Work language: MusicBrainz's "zxx" (no lyrics) gives none, and of several languages the first is used. Enrichment runs as a step of MA's hourly MusicBrainz link task at low priority and follows its on / off setting.
98. **Which MusicBrainz level a work is.** **Superseded by #167.** *Resolved (refines #97):* a track's MusicBrainz work is usually a movement. The library work is the level above it whose title matches the work's own title, else the movement's direct parent. Composers come from the lowest level that names any, since MusicBrainz often leaves them off parts.
99. **Surname-only composers.** *Resolved (limitation, extends #95):* a one-word composer name such as "Mahler" still gets a MusicBrainz id when its words are all in MusicBrainz's name. A surname shared by family members in the tags ("Strauss" for Johann and Richard) is linked to whichever composer MusicBrainz confirms first. This is documented for users as a limitation; full names in the tags avoid it.
100. **Tracks take their work's composers.** *Resolved (extends #95):* a track whose own credits name no composer gets its work's composers as composer credits whenever it is saved, and when its work gains composers. Composer credits from MusicBrainz therefore survive a file being read again, and a file added later to a known work gets the composer too. A track that names its own composer keeps only that one. A composer credit is not a classical signal, so this does not change which tracks are classical.
101. **Classical lists use MA's typed sorting.** *Resolved (replaces the sort keys of #60 and the Classical API section):* every list takes a sort field and a direction, and `music/sort_options` serves each list's choices. New sort fields are `composer` (first composer, then catalog number, then title), `recording_count` and `work_count`. New listings are `library_works`, `classical_composers`, `classical_performers`, `classical_works` and `classical_other_tracks`. Composition year uses the shared `year` field. Choices, defaults first: library works composer, name, year; composers sort name, name, work count; performers name, recording count; works composer, name, year, recording count; other tracks name, year (album year), date added. Year defaults to oldest first on these lists. Counts default to most first. A field a list does not offer is rejected, as on every other list. The old text keys are not accepted, since the classical lists were never released.
102. **Merging works (6b).** **Revised by #167.** *Resolved (extends #89; revised by #123):* two library works merge only when they lead to the same MusicBrainz work, found in the hourly MusicBrainz step; titles and composers are never compared. The oldest work with tracks of its own survives and keeps its name and fields (else the oldest); the other's tracks, composers, catalog numbers, external ids, parts, arrangement links, favourites and genres move over, self links are dropped, and works holding different MusicBrainz ids never merge.
103. **Arrangements (6b).** *Resolved (implements #82):* MusicBrainz "arrangement" and "orchestration" relationships link works in both directions, only when both works are in the library; no work is created for a link. `Work.arrangement_of` and the new `Work.arrangements` carry slim works with their composers.
104. **Parent works (6b).** **Revised by #167.** *Resolved (refines #97, replaces the multi-level parent notes):* a work's parent is the nearest MusicBrainz level above it that has a work type (opera, oratorio, ballet, mass, cantata, suite, soundtrack and so on); with no typed level above it has none, so complete pieces such as a sonata or a concerto from a numbered set stay on their own. A missing parent is created without tracks, its composers from MusicBrainz's library artists, else the part's. Parts keep their own names and tracks. Lists show the parent as the row, with its parts' recordings, filters and search rolled up; `Work.parts`, `Recording.parent_work` and `ClassicalWorkEntry.part_names` expose the relationship. Libraries enriched before 6b get one catch-up pass (temporary, removed before release).
105. **Performer links (6c).** *Resolved (refines the Stage 6 role mapping and #86, replaces "MB canonicalises" for credits):* classical tracks read their recording's performers from MusicBrainz, one release lookup per album (a recording lookup when the album has no release id), ids only. Performers are matched to existing credits by role family, then name (MusicBrainz name, sort name or credited name). A match gives the artist the MusicBrainz id. Tags win: roles and instruments are never changed and performers the tags do not credit are never added, except that a track whose only performer is its main artist gets exact performing credits when all its track artists match. Artists sharing a MusicBrainz id are joined (oldest survives, #96) only for reliable ids: tags, recording relationships (including confirming an id an artist already holds) and works (#95). Ids found by Music Assistant's own name search never join artists.
106. **Recording year (6c).** *Resolved (replaces #16):* a recording's year is the earliest session year MusicBrainz gives (performer relationships, the work performance relationship, recorded at), stored in the track's metadata, else the album year as before. The recording's first release date is not used: Music Assistant's MusicBrainz mirror leaves it out or holds outdated values.
107. **Streaming providers one at a time (Stage 5).** *Resolved:* Stage 5 is built and verified per provider as sub-stages (5a Spotify, then Qobuz, Tidal, Apple Music, Deezer), each starting with a check of what the service returns for real classical albums. A provider only fills fields that already exist (album classical tag, work, movement, credits); the library, classification, browse API and MusicBrainz steps are shared.
108. **Spotify titles (5a).** *Resolved:* Spotify gives classical tracks no genres or credits, and per-track ISRCs only on single-track lookups. Its titles follow "Work: Piece", with the composer as first artist (167 of 167 tracks on 12 albums, 0 of 100 pop tracks). An album is classical when more than half of its titles have that form; a title is split at its last colon outside brackets into work and movement (a leading numeral is the movement number); a leading composer name matching the first artist is left out of the work. The first artist gets a composer credit and stays a track artist; the order of the other artists is not reliable, so they stay performers (#86). Applies to any track whose title parses and to every track of an album that lists its composers first.
109. **Acts and parts are child works (5a).** **Superseded by #167.** *Resolved:* a work title ending in an act or part ("La bohème, Act II", "Messiah, HWV 56, Pt. 2") is a child work of the work before it, which is added without tracks. A source describes the work on the track (`Track.work` may be a full `Work` with its parent); the library adds it when the track is added. Excerpts from files still go under the opera (#104) unless the library holds a nearer level (#112).
110. **Titles that name the composer (5a).** *Resolved:* some labels (Gimell) title tracks "Composer: Work - 1. Movement" and list only performers. Such a title gives the work and movement and no composer credit; an album whose titles mostly name someone other than the first artist credits no first artist as composer. Verified on six labels, no other album uses the form.
111. **Streaming credits are added, not replaced (5a).** *Resolved:* an update from the only provider a track is known on replaces its credits only for a local source (files carry complete credits); a streaming service names only some credits, so its credits are added and MusicBrainz roles survive a refresh. Provider works are matched to library works through the composers' library artists, as a service may spell a composer differently.
112. **MusicBrainz for streaming albums (5a).** *Resolved (extends #95, #104, #105):* when Stage 6 reads a recording it keeps the works the recording performs on the track, so works from streaming titles get their details, composer id and period. A work with a parent never takes the top of its MusicBrainz hierarchy or its parent's level; a work without parts is recognised by its catalogue numbers when its title differs (another language). A performer whose name differs is matched when the library artist holds the same MusicBrainz id or is mapped to the provider artist MusicBrainz links to. A work's parent is the nearest MusicBrainz level above it the library already holds, else the nearest typed level; siblings move under a work that gains its id. Libraries enriched before 5a get one catch-up pass (temporary, removed before release).
113. **Known streaming limits (5a).** *Resolved, documented for users:* albums whose titles carry the composer and work (Gimell) get no MusicBrainz composer yet, because Spotify album track lists have no ISRCs and track linking requires a title match; to be revisited with ISRC + length as evidence (Stage 5b). Spotify data that is inconsistent within an album (the same Passion as "St. Matthew Passion" and "Matthäus-Passion", "Part 1" and "Part I") stays split. Albums MusicBrainz does not know keep only what the titles give.
114. **Composer periods shown (frontend).** *Resolved (revises #5's chip plan):* the Composers list and every Works row carry the composer's period, shown on the row and composer/work pages, with a period dropdown filter in the app (client-side, the lists load in full).

115. **Classical albums through the Classical genre (5a, 5b).** *Resolved (revises how #108 marks an album):* a streaming provider marks a classical album by giving it the curated Classical genre, not the classical tag. A mislabelled album (Qobuz files a pop compilation, "Space Experience", under Classical) is fixed with the existing per-item genre exclusion, which stays in force on every later read and library sync. The old Spotify classical tag is cleared once on albums only Spotify provides (temporary, removed before release).
116. **Qobuz (5b).** *Resolved:* an album is classical when its genre path holds Qobuz's Classical genre (id 10; the genre's name follows the account's language). The track's composer comes from its composer field, the work from its title first, else its work field, and the performers from its performers string ("Name, Role - Name, Role"): conductor, orchestra, choir, voices and instruments as soloists; "Director" is the conductor only when no conductor is named; production roles are left out. A performer named without a Qobuz artist page is added by name, as files and Apple Music do. Qobuz albums already in the library are read once more after the upgrade (temporary, removed before release).
117. **ISRCs as MusicBrainz evidence (5b).** *Resolved (extends #105, #112):* an ISRC together with a matching length is accepted as evidence that a library track is a MusicBrainz recording, when linking a release's tracks and when an ISRC names one recording by the same artist. A track refresh keeps the ISRCs of the provider's full track, which Spotify leaves out of its album track lists, so Spotify tracks gain them as they are refreshed.
118. **A work all of whose tracks perform one MusicBrainz work (5b).** **Superseded by #167.** *Resolved (extends #98, #112):* a MusicBrainz work without a parent is the library work itself when the library work has at least two tracks and every one of them performs that same MusicBrainz work ("Miserere", split over eleven tracks, is MusicBrainz's "Miserere mei, Deus"). A work MusicBrainz did not identify is looked up again on the next run once one of its tracks gains a MusicBrainz work, instead of after the 90-day refresh interval. Works identified before this got one catch-up lookup for their composers (temporary, removed before release).
119. **Composers the library lacks (5b).** *Resolved (clarifies #95, #104):* a composer MusicBrainz names that the library does not hold is added like a track's artist (not marked in library), from MusicBrainz's data, on the music service MusicBrainz links them to (Allegri on Spotify). Without such a link nobody is added, since an artist with no provider mapping is removed by the library clean-up. To revisit: keeping MusicBrainz-only composers through some placeholder source the clean-up leaves alone.
120. **"D.R." is no credit (5b).** *Resolved (extends #75):* "D.R." (droits réservés, written by labels where they name no composer or publisher) and its spellings ("DR", "D.R", "Droits réservés") are placeholders like MusicBrainz's bracketed names, so they give no credit, from Qobuz and from file tags alike.
121. **Known limits (5b).** *Resolved, documented for users (updates #113):* Gimell-style Spotify albums get their MusicBrainz composer once their tracks have ISRCs, which needs each track refreshed; albums neither MusicBrainz nor its ISRCs know (several Qobuz-only albums) keep only what the provider gives; the Spotify St Matthew Passion is joined by #123 except its tracks titled without a catalogue number. Follow-ups: try ISRCs also on albums MusicBrainz does not know; a smarter upgrade catch-up (stored data and the MusicBrainz mirror before the providers).
122. **Telling the user what MusicBrainz lacks (5b).** *Resolved:* when a lookup gives up because MusicBrainz lacks data, one debug line says what to add and where: an album not on MusicBrainz with a Harmony import link by its barcode, else by its streaming link; an ISRC no recording carries, with the album's MusicBrainz release when known; a composer MusicBrainz names without a link to a loaded music service, with their MusicBrainz page. Debug level only, written when the item is looked up.
123. **Joining works without MusicBrainz (5b).** **Superseded by #167.** *Resolved (revises #102, extends #109, #111):* two exact rules join works a service titles inconsistently, after the name and composer match and never between works holding different MusicBrainz ids. Acts and parts under the same parent match by their number, Roman and Arabic numerals equal ("Part 1" and "Part I"); an unnumbered part ("Anhang", "Appendix") matches by its label. A top-level work matches the one library work with the same composers and the same full, non-empty set of catalogue numbers; with more than one candidate, or only a partial overlap, nothing is joined, and a work titled as an act or part is never a candidate. Titles naming an act or part followed by catalogue numbers ("Swan Lake, Act II, Op. 20, TH 12") and an appendix are read as parts, and "TH" (Tchaikovsky) is a catalogue. Works already split are joined once (temporary, removed before release), the oldest work with tracks of its own surviving as in #102. Known limit: works whose composers are separate library artists (Tchaikovsky in two spellings) or whose catalogue numbers differ stay apart (Swan Lake); a manual join is a follow-up.
124. **Tidal (5c).** *Resolved:* Tidal albums carry no genres; tracks carry Tidal's genres and credits with roles, linked to Tidal artists. A track with Tidal's "Classical" genre gets the Classical genre, and so does an album when more than half of its tracks are Classical, or more than half have a Composer credit and a title that names a work (Gimell, which Tidal files under "Instrumental"); a wrong match is excluded per item (#115). Classical tracks are credited from Tidal's roles with the role mapping shared with Qobuz: composer, conductor (a director only without a conductor), orchestra, ensemble, choir, voices and instruments as soloists, lyricist, arranger; production roles are left out, and the linked artist's name is used (Tidal writes some credit names in capitals). The work and movement come from the title (#108); a track without credits takes its first artist as composer. The album request includes its first page of tracks with their genres and credits, and the track list includes them per page, so no request is added. Tidal albums already in the library are read once more after the upgrade (temporary, removed before release). Known limits: titles naming no work (the Jacobs St Matthew Passion) give no work; Tidal gives an album cover as the picture of artists without a photo (a general Tidal issue, fixed separately).
125. **Works take their tracks' composers (5c).** *Resolved (completes the Work.composers source row, mirrors #100):* a library work without composers takes the composers its tracks credit, in the order they are first credited, whenever a track is saved, unless MusicBrainz knows the work (the work or one of its tracks carries a MusicBrainz work id), whose composers take precedence (#95, #119). Works already without composers are filled once (temporary, removed before release).
126. **Link order stays as it is (5c).** *Resolved:* the MusicBrainz link run's classical steps keep their place after Music Assistant's own linking of the library to a newly added music service, so classical enrichment waits for that catch-up rather than being put ahead of it.

127. **Work type from a type label (3d).** *Resolved (extends the title work type):* when a work title names no type word, a label "(Opera)", "(Ballet)" or "(Operetta)" gives the type, and so does that word as the last word right after a closing bracket or quote ("Cavalleria Rusticana (Rustic Chivalry) Opera", 'Die Fledermaus "The Bat" Operetta'). A type word earlier in the title wins ("Carmen (Opera) Suite No. 1" is a suite), a quoted name after the bracket makes it an excerpt with no type ('Dance of the Hours (Ballet) "La Gioconda"'), and a name such as "The Phantom of the Opera" never counts. "Requiem" gives no type, because Brahms' and Britten's requiems are not masses; MusicBrainz's type still applies.
128. **Joining composers by their MusicBrainz names (5b).** *Resolved:* when MusicBrainz confirms a composer, a library composer without a MusicBrainz id is joined to it only when its whole name equals one of the composer's MusicBrainz names (main name or an alias that is not a search hint; case, accents and punctuation aside), no other confirmed composer in the library shares a word of it, and a MusicBrainz name search finds no other person carrying that exact name (bands, orchestras and choirs of that name don't count, so "Mahler" joins Gustav Mahler while "Johann Strauss", carried by father and son, never joins). Library artists already holding the same id are joined under the same rule. Leaning towards not joining: two entries are better than a wrong join. Composers already in the library are checked once (temporary, removed before release). Known limit: a spelling MusicBrainz does not list (Qobuz's "Pyotr Illitch Tchaïkovski") stays apart until a manual join exists.
129. **Joined Spotify credits (5a).** *Resolved:* a joined artist name such as "Ludwig van Beethoven & Conducted By William Bowles & Sarah Ainsworth" or "Frédéric Chopin & Sarah Ainsworth" is split when a track is saved, not when the title is read: the part before " & " must name exactly one confirmed composer of the library (credited as composer, with a MusicBrainz id), and the rest must carry credit wording ("Conducted By", "Performed By") or the title must start with that composer before a separator. The track's composer credit, its work's composer and its main artist then become that composer, and a re-read removes the old joined credits. Pop names with "&" are never touched.
130. **Performers from MusicBrainz for tracks naming none (6c).** *Resolved (revises #105, which only linked the performers a track names):* a classical track whose source names no artist but its composers gets the performers MusicBrainz lists for its recording on the identified release (orchestra, conductor, soloists with their instruments). A performer is matched to the library by MusicBrainz id or exact name, else added through their MusicBrainz link to a loaded music service, else left out. Tracks whose source names any performer stay as they are.
131. **ISRCs on an identified release (5b).** *Resolved (extends #117):* a track whose ISRC names a recording of the same length that is on the release its album is identified as is that recording, even when the recording credits other artists than the track (services often give the composer as the track's artist, MusicBrainz credits the performers). Every other ISRC match keeps the artist check. When the ISRC's recording exists but the album is not identified, a debug line (#122) names the recording and asks for the album's streaming link or barcode to be added to its release.
132. **The number within an opus (5b).** **Superseded by #167.** *Resolved (corrects #123):* a catalogue number keeps its "No." with or without a comma ("Op 15, No. 7"), so different pieces of one opus are never joined. A title with a composer's existing bare catalogue number plus "No. N" ("Piano Sonata No. 11 in A major, K 331, No. 3 Rondo Alla Turca") becomes movement N of that work; without such a work, or when the title already gives a movement number, it stays its own work. To decide with the duplicate works: a "Set, Op. N: No. M" track when the single piece "Op. N No. M" already exists as its own MusicBrainz work (Chopin's Étude Op. 10 No. 3).
133. **A namesake holding another id (6a).** *Resolved:* when MusicBrainz says a work's composer is a different person with the same name as the work's library composer (Tidal, Spotify and Qobuz put "Hansel and Gretel" on the pop singer Engelbert Humperdinck's pages), the work and its tracks are credited to MusicBrainz's composer, added through their own service link; the namesake's entry is left alone, and a debug line names both. This needs the recording linked to its work on MusicBrainz.
134. **Performers and composers of works (3d, 6b).** *Resolved:* the Performers tab lists only performers with at least one recording of a work, and the Composers tab only composers with at least one work, so lists and counts agree. Composers and performers whose tracks are not read as works (plain titles, #87) appear again as soon as one of their titles is.
135. **Shown roles (6b).** *Resolved:* wherever the Classical view shows a performer's role, a generic "Performer" takes the one specific role the performer has on other classical tracks of the library, else an ensemble role from the name (Orchestra, Philharmonic, Symphony, Sinfonia and words ending in "orchester"; Choir, Chor, Chœur, Coro, Singers, Chorus, Kammerchor, Domchor, Knabenchor, Rundfunkchor, Kinderchor, Opernchor, Konzertchor; Quartet, Quatuor, Trio, Quintet, Octet, Ensemble, Consort), and a stored "Orchestra" or "Ensemble" shows as the choir or chamber ensemble its name says. Conductors and soloists are never guessed from a name; names mixing groups, or saying "Soloists", get no name role. Stored data is unchanged.
136. **A placeholder composer with the composer as performer (5c).** *Resolved (extends #120):* when the source names a placeholder composer ("Dr, Composer", Qobuz label Armasi) and credits the real composer as a performer ("Antonio Vivaldi, Orchestra"), the listed artist that is exactly one confirmed composer of the library, by its provider artist first, else by name, becomes the composer. A track that simply names no composer is never changed, so composers who conduct stay conductors.
137. **Cut-off joined names (5b).** *Resolved:* Qobuz cuts a track's main artist at 150 characters; a main artist whose name starts a longer joined name in the performers string is that joined name, so it is not credited of its own.
138. **Composer country (5c).** *Resolved:* a composer's country is MusicBrainz's area for them (the country they are mainly associated with, as an ISO code; England counts as GB, MusicBrainz's "worldwide" and "Europe" as none), kept with the life dates from the same lookup, shown on the Composers rows and the composer page, and filterable in the app as "Country", never "Nationality". Composers already in the library get theirs once (temporary, removed before release).
139. **Genres when adding by hand (separate dev PR #7017).** *Resolved:* an album, track or artist added to the library by hand, or liked or disliked while not in it, has its genres linked as soon as it is added, instead of after the next genre scan. A classical album from Qobuz or Spotify (#115) therefore appears in the Classical view straight away.
140. **No more streaming calls.** *Resolved, standing rule:* no change may increase the calls Music Assistant makes to streaming services, not even with a cap. A faster MusicBrainz link run that counted cached lookups as free (PR #7016) was withdrawn because linking an item can also fetch from the services. The link pace (50 items an hour) is a known limit on large libraries; any change to it must keep service calls at today's level.
141. **Known limits and follow-ups (today's round).** *Resolved, documented:* performers spelled two ways by the services (Uzunov and Usunow, Wiener Philharmoniker and Wiener Philharmonic Orchestra) stay apart until a manual join; one label's stored roles stay where no rule applies ("Soloists of the Comic Opera Berlin" as orchestra); the composer of a track is whatever its service lists first on a composer-first album, mistakes included (Tchaikovsky on one Pictures at an Exhibition track). Planned next, in this order: the work's own movement list from MusicBrainz work parts with each recording's movement coverage and partial recordings labelled only from those parts, and comparing a movement across recordings; then an instrumentation filter together with work descriptions from Wikidata. Ideas to decide later: joining artists that share an id when one got it from its own service link; Latin-script composer names from MusicBrainz.
142. **MusicBrainz's parent wins over a title parent (6b, 2026-10-19).** **Revised by #167.** *Resolved (refines #104):* when MusicBrainz names a part's parent and the part's current parent has no MusicBrainz id of its own (it came from a track title, such as "La bohème, SC 67"), the part moves under MusicBrainz's parent; the old parent leaves the library once it holds no tracks, parts or arrangements. A parent with its own MusicBrainz id is never moved. After a move, parts of the new parent naming the same act or part join (#123).
143. **Joining works by a composer catalogue number (5b, 2026-10-19).** **Superseded by #167.** *Resolved (revises #123):* top-level works by the same composers join when they share a number from a composer catalogue (BWV, RV, K, D, HWV, TH, Hob, WoO and so on), in groups of any size, both when a work is added and when composers are joined; an opus number alone never joins ("Op. 8" holds twelve concertos). Titles naming different keys stay apart. A title that continues after its catalogue number ("Messiah, HWV 56: Part II, no. 44", MusicBrainz's part form) or names an act or scene ("The Nutcracker, Act II, Scene 3") is a part and never joins as the whole work. After two composers are joined, their same-named works join too.
144. **Reading "Work, catalogue: rest" titles (5a, 2026-10-20).** *Resolved:* in a streaming title a work ends at its catalogue number when a colon follows ("Swan Lake Ballet, Op. 20: Act 1, No. 2 Waltz"); an act or part opening the rest becomes the act child, the rest the movement. An act may carry a scene ("Act II, Scene 3").
145. **A namesake composer gives way completely (6a, 2026-10-19).** *Resolved (extends #133):* when MusicBrainz's composer replaces a same-named artist on a work, all of that artist's credits on the work's tracks move to the composer, and the artist loses its period when it no longer composes anything (the pop Engelbert Humperdinck on the Hansel and Gretel overture).
146. **Albums MusicBrainz shows are one release (2026-10-20).** *Resolved:* when the MusicBrainz link step finds that a music service album of an identified release is held by another library album that is not identified as a different release, the two albums merge. Joins no longer depend on the order the services sync.
147. **Tracks of one MusicBrainz recording (2026-10-20).** *Resolved:* when a library track gets a MusicBrainz recording id another library track holds, they merge, with the add-time checks and only when their durations are within 8 seconds (the ISRC tolerance) and neither holds a second recording id. Joining tracks by position alone was rejected: titles and disc layouts differ too often between services.
148. **Works from MusicBrainz work ids (6c, 2026-10-20).** **Revised by #167.** *Resolved:* a classical track without a work gets its work from its MusicBrainz work id, found in the library by id or added from MusicBrainz, when the id comes from the file's own tag or from a reliably found recording. Each track keeps how its recording was found (`recording_source`: tag, release track list, streaming link, ISRC, AcoustID or name search); a recording found by name search, or of unknown source (linked before this was kept), is not trusted. A track with several work ids gets none.
149. **Crossover albums are decided by their tags (2026-10-20).** *Resolved:* no rule tells a pop cover on a crossover album from a classical piece; the user's genre tags decide. A typed-work rule was tried and rejected because MusicBrainz leaves many classical pieces untyped (Träumerei, Nimrod). "Classical Crossover" maps to Pop, not Classical.
150. **The work with the most tracks survives a merge (2026-10-21).** *Resolved (revises #102):* when works merge, the one holding the most tracks survives and keeps its name, the oldest of them on a tie, so a joined act reads "Act I" rather than "SC 67 / Act 1".
151. **Movements join the part above them (2026-10-21).** **Superseded by #167.** *Resolved (refines #104, restates the movement works correction):* a track whose MusicBrainz work is a movement (it has a MusicBrainz parent) attaches as a movement to that movement's direct MusicBrainz parent, but only when the library already holds that parent, found by its MusicBrainz id or by its act or part under the same work ("Teil I" is "Part I"); the track keeps the movement's id, and the movement work leaves the library once empty. No parent is ever created and nothing climbs higher. This holds for arias too: an aria is a movement of its act. The movement number comes from the track title, else from the number in MusicBrainz's title, else from MusicBrainz's position. Act and part words are read in English, German, Italian and French (Act, Part, Teil, Atto, Acte, Akt, Aufzug). A broader version, following MusicBrainz's whole parts chain and creating missing levels, was tried and rejected: MusicBrainz also uses "part of" for published sets, cycles and collections (Vivaldi's Op. 8, the Ring, Il trittico), names levels in the original language, and orders parts differently from their numbers. Known limit: pieces of a set the library does not hold stay on their own (Chopin's Préludes, Schubert's Impromptus).
152. **What makes one recording (2026-10-21).** *Resolved (refines #40):* a recording is keyed by its conductor and orchestra plus year when a track credits either; choirs, ensembles and soloists are then detail, since they come and go across one performance. Without a conductor or orchestra the choir or ensemble plus year keys it, as before. When a track credits none of these (Spotify), the same work or part on the same album is one recording, with the singers as detail, except on compilation albums. Metadata is not pooled across services: a library holding an album on two services may show it as two recordings unless their tracks join (#147).
153. **ISRCs a later sync brings (separate dev PR, 2026-10-21).** *Resolved:* when a library sync reports an id a library track lacks, such as an ISRC from a service's saved tracks after its album track list gave none, the id is stored and the track merges into a library track it then matches, with the add-time checks.
154. **Schema step 70 (rebase, 2026-10-20).** *Resolved:* after the rebase onto dev the classical step runs for `prev_version <= 69`, safe to run again on a database that already has the classical tables, and repeats dev's Audiobookshelf token clean-up for databases from classical test builds that report 68 without having run it.
155. **Life dates for every linked artist (2026-10-21).** *Resolved (fixes a timing gap, converges with dev):* when an artist is linked to MusicBrainz, its life dates, type and country are stored whether or not it counts as classical yet; its period follows when it becomes a classical composer, through the classification step. A composer added from MusicBrainz gets them as it is added. The separate composer period pass and its scheduled refresh are gone.
156. **Movements counted only by structure (2026-10-21).** *Resolved:* a track of an act or part counts for that act or part; matching it against the names of arias kept as works of their own is gone, since arias are now movements of their act (#151) and the matching only covered late folding.
157. **Names in Latin script (2026-10-21).** *Resolved (settles the Latin-script idea in #141):* a classical composer takes MusicBrainz's English name when MusicBrainz has one that differs from its main name by more than accents ("Frédéric Chopin", but "Henryk Mikołaj Górecki" keeps his accents); other classical artists keep their own name and are only renamed when it is not in Latin script ("Vladimir Fedoseyev"), so orchestras and choirs keep their native names (Wiener Philharmoniker).
158. **Data arrives before decisions (2026-10-21, standing rule).** *Resolved:* when a rule misses items because the data it needs arrives later, the rule runs again when that data arrives rather than being loosened (recording phases before the works phase; the movement rule re-runs when a movement id arrives or an act is identified; the catalogue join re-runs when a work gains composers or catalogue numbers; composers are settled before a recording's performers). Data a service or MusicBrainz already holds is fetched at the moment it is needed; what nobody holds is a documented limit, fixed at the source.
159. **A recording found by name search gives nothing (2026-10-22).** *Resolved:* extends #148. A track's recording found only by the artist, album and track name search, or of unknown source, gives the track no work ids, no performers and no recording year; the read is still marked. A classical name search is often composer, album and track title, which many performances share (MusicBrainz has 35 releases called "Symphonies Nos. 40 & 41", each by another orchestra), so its first hit may be another recording. A track's stored work ids are then always trustworthy, so the "only before the first read" rule for them goes. The search itself (recording id, ISRCs, twin merge, links to other services) is dev behaviour and unchanged here.
160. **A single piece is not its set (2026-10-22, made overnight, for review).** **Superseded by #167.** *Resolved (refines the work identification of #97/#112):* a library work that is not an act or part, whose tracks name no movement and carry one MusicBrainz work id (from a trusted source, #159), is that MusicBrainz work, whatever catalogue number its title gives (budget compilations write "Op. 6" for op. 66). Before, it took the lowest level above that lists the id as a part, so "Prelude in E minor, Op. 28 No. 4" became all 24 Préludes and gathered the other preludes. The tracks of an act or part stay its movements even when they name none. The piece then gets its parent as before (#104, #151). Known limit: a title that names a set and a piece number after a colon ("Prelude In A Major, Op 28: No. 7") still makes the library work the set (#144), named after its first track.
161. **A track joins the work other tracks of its piece are in (2026-10-22, made overnight, for review).** **Superseded by #167.** *Resolved (refines #148, #151):* a classical track without a work, whose MusicBrainz work no library work carries, joins the one library work MusicBrainz has not identified that other tracks performing that MusicBrainz work are in, as the same movement when they hold it as one (number from the track title, else MusicBrainz's title, else its position, as #151). So a file "Nimrod" joins the Enigma Variations its other recordings sit in before MusicBrainz identifies the variations, instead of standing alone. An identified work is left to the path through MusicBrainz's parent.
162. **A composer is completed whichever step confirms it (2026-10-22, made overnight, for review).** *Resolved (refines #93, #128, #129):* the follow-up of a confirmed composer (joining its other spellings, splitting the credits that join it with others such as "Frédéric Chopin & Sarah Ainsworth", its MusicBrainz name and its period) runs when the artist link step or the artist refresh confirms a classical composer, and on the first lookup of a composer whose id came with it (file tags), not only in the composers phase. A composer its tags identified is read once by the composers phase, for its life dates and period.
163. **Hints (2026-10-22, made overnight, for review).** *Resolved:* the "recording names no performers" hint is logged for every classical track without a performing credit, also one naming only its composer (it showed no performer at all and got no hint). The barcode hint names the album's own streaming link to add to the release when the album has one, as the release lookup tries that link before the barcode.
164. **A work named after another takes MusicBrainz's name (2026-10-22).** **Revised by #167.** *Resolved (the user chose: only when the name is wrong):* a library work MusicBrainz identifies keeps its name, unless the name gives another number of the same catalogue than MusicBrainz ("Violin Concerto in E major, BWV 1041" identified as BWV 1042, "Op. 6" as op. 66; "K. 300i/331" counts as both numbers), another key, or the key of one of its parts while MusicBrainz's title names none (the 24 Préludes named "Prelude In A Major, Op 28" after one track). It then takes MusicBrainz's name: the primary alias in the user's language, else the English one, else MusicBrainz's title, and MusicBrainz's catalogue numbers (else those of the new name) replace those of the old name. Aliases are looked up only for a work being renamed, so the cached work lookups stay valid.
165. **Movements and the works above them (2026-10-22, refines #151, #142).** **Revised by #167.** *Resolved:* a work titled with a numbered movement ("…: II. Lento e largo") is never joined to its whole work by catalogue number. An act never takes the level its unidentified parent is titled after. A first act that is the only part of its work in the library, whose tracks MusicBrainz lists right under that work (a one-act opera such as Gianni Schicchi), is the work itself: its tracks move onto it with MusicBrainz's numbers and the act is removed. An unidentified work holding acts of its own, and not an act itself, is never an act: its tracks' act gives way to the work above it (Lohengrin holding "Act I" and the Act III prelude is Lohengrin, not Act III). A part of several works on MusicBrainz (a work and an edition of it, as Drigo's Swan Lake) follows the one the library holds, else the one without a disambiguation, else the first. A piece joins the work MusicBrainz has not identified yet that carries the set's catalogue number and whose tracks are all named movements of the piece's set, when it is identified, so the order of identification no longer matters.
166. **Acts and parts are shown one way (2026-10-22, user: Roman numerals).** **Revised by #169.** *Resolved:* an act or part of a work shows as "Act" or "Part" with a Roman number, keeping its scene ("Tosca, SC 69 / Act 3" and MusicBrainz's "Turandot: Atto III" both show "Act III"). A title whose movement opens with an act ("Lakmé (Opera): Act 1, Flower Duet") gives that act, after any work, not only after a catalogue number. MusicBrainz part names lose the start they share with their act also when it ends in a colon or in the full stop after a Roman number ("La bohème: Atto I. “Già…”"), never inside a catalogue number. An opera without parts in the library lists the movements its tracks name, never the acts MusicBrainz lists. A track holding several numbers counts for each of them, and shows as the one it is named after (else the first).
167. **Placement by MusicBrainz id only (2026-10-23, user).** *Resolved (replaces the work identification and joining rules of #97, #98, #109, #118, #123, #132, #143, #151, #160, #161 and the fold and set parts of #165; revises #102, #104, #142, #148):* the end state is one page per work, its parts and movements at the top and its recordings below. Every classical track is either placed exactly or goes to Other tracks; nothing is guessed. A track is placed only by its MusicBrainz work id, which wins over anything its title says. Every MusicBrainz level from the piece up to its top work is a library work, each under the level right above it: the chain stops at the topmost typed level, or climbs to the top when no level is typed, so groupings above a typed work (opus sets, Der Ring) are never created. Every work takes MusicBrainz's name in the user's language (primary alias, else English, else MusicBrainz's title) and the catalogue numbers that go with it when it is first looked up, as MusicBrainz's titles are standardised (user, 2026-10-23; replaces the "only when the name is wrong" choice of #164). A work is only ever added carrying its MusicBrainz id: a work a source names only by title or by a tag without an id is not created, unless the track carries one MusicBrainz work id of its own, which then is its work; otherwise the track has no work and shows under Other tracks. A track placed by id takes its movement number and name from MusicBrainz, never from its title. A local file's work id from its tags places it the same way, as soon as its work is linked. Kept: works with the same MusicBrainz id merge, movement tracks move onto the level above by id with MusicBrainz's number, a work and every level the chain adds take in the library works MusicBrainz lists as their parts, a work left empty leaves the library together with emptied levels above it, arrangements, renames of a wrongly named work (#164), composer joins. Removed: the set holder, the neighbour rule, catalogue and opus joining, the one-act fold, choosing a work's level by catalogue number or title, part matching by title and the same-name and same-act joins. A track whose recording performs several MusicBrainz works that all sit under one work, such as several numbers of an act, is a recording of that work, without a movement number, and counts for each number it holds; works under different works give it none. Known limits: pieces of a set MusicBrainz gives no type stay apart (Chopin's Études op. 10). Possible second pass, after the rebuild shows what lands in Other tracks: a track without an id placed into an identified work when its title gives both catalogue number and movement number.
168. **Matching an album's tracks to its release by order (2026-10-23, user; core change, own upstream PR later).** *Resolved (extends #117, #131, #146):* once an album is identified, each streaming service's tracks on it are checked against the release separately (local files keep their tag ids and the old check). When the library holds that service's whole album, numbered from 1 without gaps on each disc, with exactly as many tracks as the release (counted across discs, in medium order), its tracks take the release's recordings in that order, without matching titles, if the release links that service's album (MusicBrainz states it is this release; a wrong link is fixed there), or else if every track's length is known and agrees within 8 seconds with its length on the release (the recording's length when the release has none). A track that already holds another recording keeps it. Otherwise the old per-track title or ISRC check stays. When the counts agree but some lengths differ, one INFO hint names the album, the service, the release and the tracks, suggesting to remove a wrong link or compare with another service. Manual links a user makes are never undone by later re-reads.
169. **Every work page lists MusicBrainz's full list (2026-10-23, user).** **Known limits revised by #170.** *Resolved (revises #166):* a work page shows all the parts and movements MusicBrainz lists for the work at the top, operas and ballets included: an opera lists all its acts (or, without acts, its numbers), with the acts the library holds linked to their own pages, so a recording of every act counts as complete and a single number on an act counts as one of that act's numbers. An entry is shown as "Act I" or "Part II" only when it has parts of its own on MusicBrainz, so an "Atto III. Intermezzo" keeps its name. Movement names show no numbers of our own: the list shows MusicBrainz's names with the score's own numbers where MusicBrainz gives them, a recording's tracks show their labels' names without numbers, and recording rows read the act alone when complete, else "x of y". Names not in Latin script take a Latin alias when MusicBrainz has one. Known limits: operas whose acts hold scene works (Die Walküre, Die Meistersinger, Porgy and Bess) still list the parts the library holds; arias MusicBrainz links straight under an opera instead of under their act show as their own entries until fixed there.
170. **Acts with scenes, groups of pieces and excerpts (2026-10-24, user).** *Resolved (revises the known limit of #169):* a work whose acts hold scene or group works in the library (Die Walküre, Die Meistersinger, Porgy and Bess, Swan Lake, the St Matthew Passion) also lists MusicBrainz's full list. A recording of a scene or group counts as that one entry of its act ("Act III (1 of 3)", never the whole act) and its tracks join the act's recording when they are one performance. A whole act or part reads "Act II (Complete)". An act's list shows the pieces of a group under it ("IV" with "IVa" to "IVe"), taken only from data already read: the album read asks MusicBrainz for the relations of each recorded work (no extra requests), and groups that are library works give their own list. A group none of the user's recordings holds keeps MusicBrainz's name without pieces. A group's row reads just the score number its pieces share when MusicBrainz's name only joins its pieces' names, else MusicBrainz's name. Counting stays at the act's own entries. A track holding one piece plays from that piece's row; a track holding a whole group plays from the group's row. MusicBrainz marks an excerpt only by a title starting "Excerpt from"; it shows as a piece of its scene marked "(excerpt)". An act's rows list all its entries, the ones no recording holds greyed at (0). The frontend shortens a name with quoted words to the score number (a Roman or Arabic number, "no. N" or a scene label) followed by the quoted words, keeping "(excerpt)". Known limits: a flat MusicBrainz act (La bohème lists its sub-scenes beside its numbers) stays flat; an album refresh renames an album artist to its tag spelling until the artist's next refresh.
171. **Numbers, version notes and names after the rebuild check (2026-10-24, user).** *Resolved:* every entry of a work's list gets its own number: MusicBrainz's position when it has one and it is free, else the next number after the entry before it (a part without a position, or two parts sharing one, never share a number); groups' pieces stored before their act is looked up use the same numbering. A work stores MusicBrainz's disambiguation note as its version, and the app shows it only when another library work has the same title (the two Tchaikovsky Piano Concertos no. 1, the two Ave Marias). A track's movement name comes from its tags (a local file's WORK tag gives the part after its last colon, which Picard fills from MusicBrainz), else from MusicBrainz's name when the track moves onto the work above; a track holding several numbers shows its title. Flat MusicBrainz lists stay flat: pieces are grouped only where MusicBrainz nests them, never by a scene named in their titles (Thaïs, Lucia, Idomeneo, the Nutcracker); wrong or missing positions are fixed on MusicBrainz. A track moving up a level keeps the MusicBrainz id of the work it came from; when two artists merge, their classical tracks have their performers read again.
172. **Deezer (2026-12-08, user).** *Resolved:* Deezer's track contributors can be asked for by role. Four lists, one per role (composer, conductor, orchestra, author), ride on the album and track requests Music Assistant already makes, so Deezer gets no extra requests; one list holding several roles fails on Deezer's side, and the lists need a change to the deezer-python-gql library. An album is classical when more than half of its tracks look classical by title (the "Work: Piece" form, which a classical form word makes enough on an album, or a title naming a work by a catalogue number, an act or part, a Roman movement number or the credited composer's surname), because Deezer gives no reliable genre; such an album gets the Classical genre and all its tracks the credits. A track read on its own is classical only by the stricter title signs: a form word alone ("Suite: Judy Blue Eyes", "Exogenesis: Symphony Pt. 1 (Overture)") is not enough. Credits link to Deezer artist pages; the author is credited as lyricist, also when the author is the composer (Wagner); Deezer gives no author on instrumental works (none on 100 tracks of Haydn's symphonies). Soloists and choirs come as performers without their voice or instrument, which MusicBrainz adds. The work and movement come from the title. Known limits: liked and playlist tracks carry no credits; a classical track whose title names no work gets credits only when read with its album; Deezer gives no album barcode, so albums are found on MusicBrainz by their Deezer link or their tracks' ISRCs. Deezer albums already in the library are read again through a new parse cache version.
173. **Apple Music (2026-12-09, user).** *Resolved:* a song is classical when Apple Music attributes it to a composer, as Apple documents its attribution, work name and movement fields as given for classical music only. Its Classical genre is no sign on its own, as Apple also files jazz and pop albums such as Kind of Blue under it. An album is classical when more than half of the songs that come with it are attributed; such an album, and every attributed song, gets the Classical genre added. Apple's own genres are kept as given and never removed, because the library only ever adds stored genres and links them again after each sync; a mislabelled album is handled like a mislabelled Qobuz album, by excluding the genre on it (#115), and the user docs for Qobuz and Apple Music say so. Composers are credited as the Apple Music artists the song links to. The composers ride on the album, track, search, library, station and recommendation requests Music Assistant already makes, so Apple Music gets no extra requests. A song with no composer links is credited by its composer name, split on ", " and " & " only when every part has at least two words ("Bach, J.S." stays whole); a composer who is also a main artist is credited as that artist; placeholders add no credit. When MusicBrainz cannot find a credited composer through its Apple Music link, the existing info log line names it, so the user can add the link on MusicBrainz. The work and movement come from the title first, the way other services' titles are read; only a title naming no work falls back on Apple's work name, movement name and movement number (0 means no number). Apple gives no performer roles, so MusicBrainz adds them. Known limits are that a library song with no catalog song behind it, and an album read without its songs, get no classical details, and that the composer links on the library sync, station and playlist requests are untested until a subscription is available. Apple Music items already in the library are read again through a new parse cache version.
174. **Works from IDAGIO's own data, MusicBrainz first (2026-12-09, user).** *Resolved (extends #167, answers open question 6 in part):* a track's MusicBrainz work id still places it first. A track MusicBrainz gives no work takes the work, work part and piece IDAGIO gives it by id, so an IDAGIO album MusicBrainz lacks still gets full work pages. When MusicBrainz later gives the track a work, the MusicBrainz work takes over and the work built from IDAGIO moves onto it, as a title parent does under #142. IDAGIO differs from the other sources because its work tree comes from its own ids, not from titles. Known limit: until MusicBrainz knows the album, a work the library also holds from another source shows twice. Needs a place to keep IDAGIO's work ids (a models change). Built as its own IDAGIO classical stage after the provider. Composers from IDAGIO's data stay open.

## Correction to earlier entries

- **Decision #22 URL scheme.** The composer detail route is `/classical/composers/:id` (plural), matching the tab path segment. Same pluralisation for `/classical/works/:id` and `/classical/performers/:id`. Route `meta.hideTabs` is a misnomer — it does not hide the tab bar, only drops content padding so a detail page's InfoHeader banner can run full-bleed.
- **Sort defaults on Works tab.** Default sort is by composer, and within a composer by catalog number (canonical Op. / BWV / K. order), with empty catalogs sorting last. Options: Composer / Title / Year composed / Recording count.
- **Sort defaults on Composers tab.** Default is `sort_name` (surname-first when the SORT tag is present, else display name). Options: Sort name / Name / Work count.
- **Sort defaults on Performers tab.** Default is `name`; performers have no `sort_name` field. Options: Name / Recording count only.
- **Work fields in the code.** This spec always listed `composition_year`, `language` and `musical_key` on `Work`, but the Stage 1 models and Stage 2 table were built without them, along with a `WorkSummary`. Both stages were amended (unreleased, so no extra migration step). From now on each stage starts by comparing this spec against the code of the stages it builds on.
- **Movement works (#2, #27).** Under #70 / #73 tracks link to the parent work and keep a movement work's MusicBrainz id on the track. Movement works are not created as Works of their own; Stage 6 uses those ids to find the parent (#97). `parent_work` stays in use for sections that are not split, such as opera scenes, and for multi-level works.

## Open questions

1. **`Track.section` (Roon `SECTION` equivalent).** Roon supports a three-level hierarchy `WORK → SECTION → PART` for operas (e.g. "Le nozze di Figaro" → "Act 1" → "Cinque... dieci..."). Our model handles two levels. For Roon-style opera tagging, an additive `Track.section: str | None` field would capture the intermediate level cheaply. Defer until a concrete consumer needs it.
2. **`Track.performance_id` (Roon `WORKID` equivalent).** Would disambiguate multiple recordings of the same Work on a single album when the heuristic (Work + conductor + ensemble grouping) can't tell them apart. **No verified real-world example identified**; deferred until a user reports an album where the heuristic fails.
3. **Movements view on Work detail (group-by toggle).** A *Group by* toggle at the top of the recordings list — Recording (default) vs. Movement — would let users transpose the data to compare the same movement across recordings ("how does Furtwängler's Adagio compare to Karajan's?"). Frontend-only addition. Deferred to post-Stage 10 polish unless demand surfaces.
4. **Where a Work tag is kept without a Work.** *Closed by #67:* every work tag creates a Work, so nothing needs keeping.
5. **IDAGIO links to identify artists on MusicBrainz.** A composer or performer is identified by its own streaming links (Spotify, Deezer, Tidal, Apple Music, YouTube Music, Qobuz), and IDAGIO is not among them. MusicBrainz holds almost no IDAGIO artist links today. Puccini's page has 24 links and none of them is IDAGIO (checked 2026-12-09). Adding IDAGIO to the links looked up, and to the hint that asks the user to add a link to the artist's MusicBrainz page, would cost one lookup per artist like the other services. It would only pay off once people add IDAGIO links to MusicBrainz. Decide at the IDAGIO stage review.
6. **Works and composers from IDAGIO's own data.** A Work is only added with a MusicBrainz work id (#67 and the unambiguous data rule), and a composer is only identified through MusicBrainz. In an IDAGIO-only library whose albums MusicBrainz lacks, nothing reaches the Classical view. In the 2026-12-09 test none of 12 albums was on MusicBrainz and all 14 composers stayed unidentified. IDAGIO is a classical-only service with structured data of its own. Every track names its work, work part and piece, and every work and composer has an IDAGIO id. That data is not read from titles. The user's view (2026-12-09) is that if IDAGIO's data is solid there is no reason not to use it. Open points before deciding:
   - check IDAGIO's work data against MusicBrainz on albums both have, for wrong or merged works
   - how an IDAGIO work joins a MusicBrainz work later, so the library does not end up with two copies of one work
   - whether the same rule then applies to other sources with ids of their own, and if not, why IDAGIO is different
   - direction decided in #174 (works, MusicBrainz first); composers still open
   - the movement list for a work page (checked 2026-12-09 on the Mozart Requiem): every recording answer lists all of IDAGIO's pieces for the work, not only the ones recorded, so the full list is there. But it holds every way any recording split the work, such as "Dies irae – Tuba mirum – … – Lacrimosa" as one piece beside the six single ones, and even an audio documentary as a part (27 pieces for 14 recorded movements). Before building, check how common this is on more works and decide how combined pieces and extras are kept off the movement list
   - first check done (2026-12-09). On seven albums both services have (about 80 works, 360 tracks), no IDAGIO work merged two MusicBrainz works and none was split by IDAGIO. Two points matter for a join. IDAGIO's work can be the member of a set that MusicBrainz groups above it, and IDAGIO folds arrangements into the work with a suffix. One entry was imprecise (Les Préludes given as the orchestral S 97 for the two-piano version). Details in classical-tools/idagio-research.md

## References

### Tag standards and canonical mappings

- MusicBrainz Picard tag mapping documentation
- Vorbis comment recommendations
- iTunes movement tag conventions (`MVNM` / `MVIN` / `©mvn` / `©mvi`)
- MusicBrainz Work / Recording / Artist entity documentation

### Third-party tagging conventions and tools

- Roon classical tagging conventions
- Classical Extras (Picard plugin) — read for legacy compatibility, not recommended for new tagging
- Apple Music Classical tagging expectations

### Community discussions

- Music Assistant Discord "Better Classical Music Support" threads
- Roon classical community forum discussions

### UX precedent

- Roon Radio classical view
- Apple Music Classical navigation model
- IDAGIO composer / work / performer taxonomy

## Out of scope (future work)

- Streaming provider-specific classical enhancements beyond what their APIs expose.
- Curated classical playlists / commissioned composer artwork (content-sourcing concerns, not model).
- Score display / notation.
- Structured programme notes.
- Fuzzy cross-track artist name resolution.
- MA-wide search infrastructure improvements (FTS5, ranking) — separate initiative.
