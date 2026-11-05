"""Tests for reading the work and movement a classical track title names."""

from __future__ import annotations

import pytest
from music_assistant_models.enums import WorkType
from music_assistant_models.media_items import Artist, ProviderMapping, Track

from music_assistant.helpers.work_titles import (
    TrackWork,
    composers_listed_first,
    is_work_title,
    joined_composer_name,
    parent_work_name,
    parse_catalog_numbers,
    parse_work_title,
    part_key,
    part_label,
    set_listed_composer_work,
    title_work_type,
    without_movement_number,
    word_and_number,
)

# real Spotify titles, with the first artist Spotify lists for them
BEETHOVEN = "Ludwig van Beethoven"
PUCCINI = "Giacomo Puccini"


@pytest.mark.parametrize(
    ("title", "composer", "expected"),
    [
        (
            "Symphony No. 5 in C Minor, Op. 67: I. Allegro con brio",
            BEETHOVEN,
            TrackWork("Symphony No. 5 in C Minor, Op. 67", None, "I. Allegro con brio", 1),
        ),
        (
            'Symphony No. 9 in D Minor, Op. 125 "Choral": IV. (a) Presto - Allegro assai',
            BEETHOVEN,
            TrackWork(
                'Symphony No. 9 in D Minor, Op. 125 "Choral"',
                None,
                "IV. (a) Presto - Allegro assai",
                4,
            ),
        ),
        (
            "Symphony No. 7 in C Major, Op. 105: Vivacissimo - Adagio",
            "Jean Sibelius",
            TrackWork("Symphony No. 7 in C Major, Op. 105", None, "Vivacissimo - Adagio"),
        ),
        (
            "21 Hungarian Dances, WoO 1: No. 5 in F-Sharp Minor",
            "Johannes Brahms",
            TrackWork("21 Hungarian Dances, WoO 1", None, "No. 5 in F-Sharp Minor"),
        ),
        (
            'Symphony No. 94 in G Major, Hob. I:94 "Surprise": II. Andante',
            "Joseph Haydn",
            TrackWork('Symphony No. 94 in G Major, Hob. I:94 "Surprise"', None, "II. Andante", 2),
        ),
    ],
)
def test_work_and_movement(title: str, composer: str, expected: TrackWork) -> None:
    """The text before the last colon is the work, the text after it the movement."""
    assert parse_work_title(title, composer) == expected


@pytest.mark.parametrize(
    ("title", "composer", "expected"),
    [
        (
            "La bohème, Act II: Viva Parpignol!",
            PUCCINI,
            TrackWork("La bohème, Act II", None, "Viva Parpignol!"),
        ),
        (
            "The Nutcracker, Op. 71, Act II: No. 13, Waltz of the Flowers",
            "Pyotr Ilyich Tchaikovsky",
            TrackWork("The Nutcracker, Op. 71, Act II", None, "No. 13, Waltz of the Flowers"),
        ),
        (
            'Messiah, HWV 56, Pt. 2: "Hallelujah" (Chorus)',
            "Georg Friedrich Händel",
            TrackWork("Messiah, HWV 56, Pt. 2", None, '"Hallelujah" (Chorus)'),
        ),
        (
            "Swan Lake, Act II, Op. 20, TH 12: No. 10, Scene",
            "Pyotr Ilyich Tchaikovsky",
            TrackWork("Swan Lake, Act II, Op. 20, TH 12", None, "No. 10, Scene"),
        ),
        (
            "La bohème, SC 67 / Act 1: Che gelida manina",
            PUCCINI,
            TrackWork("La bohème, SC 67 / Act 1", None, "Che gelida manina"),
        ),
        (
            "St. Matthew Passion, BWV 244, Anhang: Aria",
            "Johann Sebastian Bach",
            TrackWork("St. Matthew Passion, BWV 244, Anhang", None, "Aria"),
        ),
        (
            "Symphony No. 3 Part 2: I. Lento",
            None,
            TrackWork("Symphony No. 3 Part 2", None, "I. Lento", 1),
        ),
        (
            "La bohème, Act II, Scene 1: Viva Parpignol!",
            PUCCINI,
            TrackWork("La bohème, Act II, Scene 1", None, "Viva Parpignol!"),
        ),
    ],
)
def test_act_or_part_comes_with_its_work(
    title: str, composer: str | None, expected: TrackWork
) -> None:
    """A work that is an act or part, after a comma or slash, comes with the work it is part of."""
    assert parse_work_title(title, composer) == expected


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        (
            "Tchaikovsky: Swan Lake Ballet, Op. 20: Act 1, No. 2 Waltz: Tempo di valse",
            TrackWork("Swan Lake Ballet, Op. 20, Act 1", None, "No. 2 Waltz: Tempo di valse"),
        ),
        (
            "Swan Lake, Op. 20: Act 2: No. 10 Scene",
            TrackWork("Swan Lake, Op. 20, Act 2", None, "No. 10 Scene"),
        ),
        (
            "Symphony No. 5 in C minor, Op. 67: I. Allegro con brio: Coda",
            TrackWork("Symphony No. 5 in C minor, Op. 67", None, "I. Allegro con brio: Coda", 1),
        ),
    ],
)
def test_work_ends_at_its_catalog_number(title: str, expected: TrackWork) -> None:
    """A work ends at a catalog number followed by a colon, taking in an act opening the rest."""
    assert parse_work_title(title, "Pyotr Ilyich Tchaikovsky") == expected


def test_aria_quoted_straight_after_the_colon() -> None:
    """A quoted aria straight after the colon is the movement, as with a space in between."""
    assert parse_work_title('La Bohème, Act I:"Che gelida manina"', PUCCINI) == TrackWork(
        "La Bohème, Act I", None, '"Che gelida manina"'
    )


@pytest.mark.parametrize(
    ("title", "composer", "expected"),
    [
        (
            "Beethoven: Trio for Oboe, Clarinet and Bassoon C Major, Op. 87: I. Allegro",
            BEETHOVEN,
            TrackWork("Trio for Oboe, Clarinet and Bassoon C Major, Op. 87", None, "I. Allegro", 1),
        ),
        (
            "J.S. Bach: Keyboard Concerto No. 1 in D Major, BWV 972: II. Larghetto",
            "Johann Sebastian Bach",
            TrackWork("Keyboard Concerto No. 1 in D Major, BWV 972", None, "II. Larghetto", 2),
        ),
        (
            "Beethoven: Für Elise",
            BEETHOVEN,
            TrackWork("Für Elise"),
        ),
        (
            "Strauss: The Blue Danube Waltz, Op. 314",
            "Johann Strauss II",
            TrackWork("The Blue Danube Waltz, Op. 314"),
        ),
        (
            'Vaughan-Williams: Fantasia on "Greensleeves"',
            "Ralph Vaughan Williams",
            TrackWork('Fantasia on "Greensleeves"'),
        ),
        (
            'Beethoven: Piano Concerto No. 5 in E-flat major, Op. 73 "Emperor": Mvt. III-Rondo: '
            "Allegro",
            BEETHOVEN,
            TrackWork(
                'Piano Concerto No. 5 in E-flat major, Op. 73 "Emperor"',
                None,
                "Mvt. III-Rondo: Allegro",
                3,
            ),
        ),
        (
            "Rimsky-Korsakov: Scheherazade Symphonic Suite, Op. 35, Mvt. 3 The Young Prince And "
            "The Princess (Andantino quasi allegretto)",
            "Nikolai Rimsky-Korsakov",
            TrackWork(
                "Scheherazade Symphonic Suite, Op. 35",
                None,
                "Mvt. 3 The Young Prince And The Princess (Andantino quasi allegretto)",
                3,
            ),
        ),
        (
            'Mozart: Symphony No. 41 in C major, K. 551 "Jupiter" Allegro vivace (excerpt)',
            "Wolfgang Amadeus Mozart",
            TrackWork('Symphony No. 41 in C major, K. 551 "Jupiter" Allegro vivace (excerpt)'),
        ),
        (
            "Haydn: Concerto in D major, No. 11, Rondo all Ungarese (Allegro assai)",
            "Joseph Haydn",
            TrackWork("Concerto in D major, No. 11, Rondo all Ungarese (Allegro assai)"),
        ),
        (
            "J. Strauss II: Die Fledermaus, Op. 362: Overture",
            "Johann Strauss II",
            TrackWork("Die Fledermaus, Op. 362", None, "Overture"),
        ),
    ],
)
def test_composer_prefix_is_left_out(title: str, composer: str, expected: TrackWork) -> None:
    """A leading segment naming the composer is no part of the work."""
    assert parse_work_title(title, composer) == expected


@pytest.mark.parametrize(
    ("title", "composer", "expected"),
    [
        (
            "Richard Strauss: Also sprach Zarathustra, Op. 30",
            "Johann Strauss II",
            TrackWork("Richard Strauss", None, "Also sprach Zarathustra, Op. 30"),
        ),
        (
            "Chopin Nocturnes: No. 1 in B-flat minor",
            "Frédéric Chopin",
            TrackWork("Chopin Nocturnes", None, "No. 1 in B-flat minor"),
        ),
        (
            "Die Fledermaus, Act II: Mein Herr Marquis",
            "Johann Strauss II",
            TrackWork("Die Fledermaus, Act II", None, "Mein Herr Marquis"),
        ),
    ],
)
def test_prefix_with_words_outside_the_composer_name_stays(
    title: str, composer: str, expected: TrackWork
) -> None:
    """A leading segment with a word that is not in the composer's name stays."""
    assert parse_work_title(title, composer, classical=True) == expected


def test_prefix_naming_another_artist_stays() -> None:
    """A leading segment that does not name the composer stays part of the work."""
    assert parse_work_title(
        "Beethoven: Trio for Oboe, Clarinet and Bassoon C Major, Op. 87: I. Allegro",
        "Les Vents Français",
    ) == TrackWork(
        "Beethoven: Trio for Oboe, Clarinet and Bassoon C Major, Op. 87", None, "I. Allegro", 1
    )


@pytest.mark.parametrize(
    "title",
    [
        "Boléro, M. 81",
        "The Lark Ascending (Excerpt: Opening)",
        "Rhapsody in Blue",
        "Hob. I:94",
        "Intro:",
    ],
)
def test_title_without_a_work(title: str) -> None:
    """A title without a colon between two parts, outside brackets, names no work."""
    assert parse_work_title(title, "Some Artist") is None


@pytest.mark.parametrize(
    ("title", "composer"),
    [
        ("Taylor Swift: The Eras Tour", "Taylor Swift"),
        ("Drake: Tiny Desk Concert", "Drake"),
        ("Interlude: 1. Intro", "Some Artist"),
        ("Concerto: 1. Allegro", "Some Artist"),
    ],
)
def test_pop_title_names_no_work(title: str, composer: str) -> None:
    """A title leading with its artist's full name or numbering its piece in digits names no work."""
    assert parse_work_title(title, composer) is None


@pytest.mark.parametrize(
    ("title", "composer", "expected"),
    [
        ("Verdi: Aida (Opera): Triumphal March", "Giuseppe Verdi", "Aida (Opera)"),
        (
            'Strauss: Die Fledermaus "The Bat" Operetta: Overture',
            "Johann Strauss II",
            'Die Fledermaus "The Bat" Operetta',
        ),
        ("Allegri: Miserere - 01. Miserere Mei, Deus", "The Tallis Scholars", "Miserere"),
        ("Children's Corner: IV. The Snow Is Dancing", "Some Artist", "Children's Corner"),
    ],
)
def test_title_names_a_work_outside_a_classical_album(
    title: str, composer: str, expected: str
) -> None:
    """A composer's surname, a numbered piece or a Roman-numeral movement names a work."""
    work = parse_work_title(title, composer)

    assert work is not None
    assert work.name == expected


@pytest.mark.parametrize(
    ("title", "composer", "expected"),
    [
        (
            "Allegri: Miserere - 01. Miserere Mei, Deus",
            "The Tallis Scholars",
            TrackWork("Miserere", None, "01. Miserere Mei, Deus", 1, other_composer="Allegri"),
        ),
        (
            "Palestrina: Missa Papae Marcelli - 2a. Gloria in Excelsis Deo",
            "The Tallis Scholars",
            TrackWork(
                "Missa Papae Marcelli",
                None,
                "2a. Gloria in Excelsis Deo",
                other_composer="Palestrina",
            ),
        ),
        (
            "Allegri: Miserere - 01. Miserere Mei, Deus",
            "Gregorio Allegri",
            TrackWork("Miserere", None, "01. Miserere Mei, Deus", 1),
        ),
    ],
)
def test_composer_work_and_dashed_movement(title: str, composer: str, expected: TrackWork) -> None:
    """A "Composer: Work - 1. Movement" title names its composer, the given one or another."""
    assert parse_work_title(title, composer) == expected


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        (
            "Matthäus-Passion, BWV 244: Teil II",
            TrackWork("Matthäus-Passion, BWV 244", None, "Teil II"),
        ),
        (
            "Matthäus-Passion, BWV 244: 1. Teil",
            TrackWork("Matthäus-Passion, BWV 244", None, "1. Teil", 1),
        ),
        ("Peer Gynt: II. Ases Tod", TrackWork("Peer Gynt", None, "II. Ases Tod", 2)),
        (
            "5. Sinfonie c-Moll, op. 67: I. Allegro con brio",
            TrackWork("5. Sinfonie c-Moll, op. 67", None, "I. Allegro con brio", 1),
        ),
    ],
)
def test_classical_sign_names_a_work(title: str, expected: TrackWork) -> None:
    """A title with a catalog number, act or numbered movement names a work on its own."""
    assert parse_work_title(title) == expected


@pytest.mark.parametrize(
    ("title", "composer"),
    [
        ("Interlude: Reprise", "Billy Joel"),
        ("Suite: Judy Blue Eyes", "Crosby, Stills & Nash"),
        ("Trout Quintet: Andante", "Clifford Curzon"),
    ],
)
def test_colon_alone_names_no_work(title: str, composer: str) -> None:
    """A title with only a colon or a classical form names no work, unless known classical."""
    assert parse_work_title(title, composer) is None


@pytest.mark.parametrize(
    ("title", "composer", "expected"),
    [
        (
            "Gianni Schicchi: O mio babbino caro",
            PUCCINI,
            TrackWork("Gianni Schicchi", None, "O mio babbino caro"),
        ),
        ("Swan Lake: Act II", "Pyotr Ilyich Tchaikovsky", TrackWork("Swan Lake", None, "Act II")),
        ("Trout Quintet: Andante", "Franz Schubert", TrackWork("Trout Quintet", None, "Andante")),
    ],
)
def test_classical_track_needs_no_other_sign(
    title: str, composer: str, expected: TrackWork
) -> None:
    """A title with only a colon names a work on a track known to be classical, else none."""
    assert parse_work_title(title, composer) is None
    assert parse_work_title(title, composer, classical=True) == expected


@pytest.mark.parametrize(
    "title",
    [
        "Kapitel 1: Der Anfang",
        "Chapter 12: The Boy Who Lived",
        "Episode No. 4: A New Hope",
        "Kapitel 12.3: Op. 1",
        "Der Hobbit: Nr. IV. Kapitel - Eine Sonate",
    ],
)
@pytest.mark.parametrize("classical", [False, True])
def test_chapter_names_no_work(title: str, classical: bool) -> None:
    """A title starting or ending with a chapter or episode names no work, whatever it has."""
    assert parse_work_title(title, "Rufus Beck", classical) is None


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Trout Quintet: Andante", True),
        ("Peer Gynt: II. Ases Tod", True),
        ("Interlude: Reprise", False),
        ("Rhapsody in Blue", False),
        ("Der Hobbit: Nr. IV. Kapitel - Eine Sonate", False),
    ],
)
def test_work_title_form_counts_a_classical_form(title: str, expected: bool) -> None:
    """A "Work: Piece" title with a classical form has the form of a work title."""
    assert is_work_title(title) is expected


def test_colon_within_a_numbered_piece_names_no_work() -> None:
    """A colon within the text of a numbered piece leaves the piece whole."""
    assert (
        parse_work_title(
            "Erster Teil, 9a. Evangelista, Jesus: Er sprach: Gehet hin in die Stadt",
            "Johann Sebastian Bach",
            classical=True,
        )
        is None
    )
    assert parse_work_title(
        "Matthäus-Passion, BWV 244: Erster Teil, 9a. Evangelista, Jesus: Er sprach"
    ) == TrackWork(
        "Matthäus-Passion, BWV 244", None, "Erster Teil, 9a. Evangelista, Jesus: Er sprach"
    )


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Symphony No. 5 in C minor, Op. 67", ["Op. 67"]),
        ("Nocturne Op. 9 No. 2", ["Op. 9 No. 2"]),
        ("Nocturne In F Sharp Major, Op 15, No. 2", ["Op 15, No. 2"]),
        ('Concerto in E major, op. 8 no. 1, RV 269 "La primavera"', ["op. 8 no. 1", "RV 269"]),
        ("Concerto in C major for Flute, Harp & Orchestra, K. 297c/299", ["K. 297c/299"]),
        ("Concerto for Violin & Oboe in C minor, BWV 1060R", ["BWV 1060R"]),
        ("Excerpt from Die Walküre, WWV 86B: Akt III, Scene I, Walkürenritt", ["WWV 86B"]),
        ("Romeo and Juliet: Suite no. 2, op. 64ter", ["op. 64ter"]),
        ("Symphonie pour orgue n° 5 en fa mineur, op. 42 n° 1", ["op. 42 n° 1"]),
        ('Bagatelle for Piano in A minor, WoO 59 "Für Elise": Poco moto', ["WoO 59"]),
        ('Kantate, BWV 147 "Herz und Mund und Tat und Leben": Teil II', ["BWV 147"]),
        ('Symfonie č. 9 e moll, op. 95 "Z Nového světa"', ["op. 95"]),
        ('Symphony no. 1 in D major "Titan"', []),
        ("Five Mystical Songs", []),
        ("Messe solennelle en la majeur, op. 12 ", ["op. 12"]),
        ("Winterreise, op. 89, D. 911", ["op. 89", "D. 911"]),
        ("Piano Sonata in E-flat major, Hob. XVI:52", ["Hob. XVI:52"]),
        ("Overture in D major, TWV 55:D18", ["TWV 55:D18"]),
        ("Années de pèlerinage, S. 160", ["S. 160"]),
        ("Dido and Aeneas, Z. 626", ["Z. 626"]),
        ("Swan Lake, Op. 20, TH 12", ["Op. 20", "TH 12"]),
        ("Carmen, WD 31", ["WD 31"]),
    ],
)
def test_parse_catalog_numbers(title: str, expected: list[str]) -> None:
    """
    Catalog numbers are read off a work title as written, with the number within an opus.

    Single letter catalogs count only after a comma.
    """
    assert parse_catalog_numbers(title) == expected


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("Matthäus-Passion, BWV 244, Part 1", "St. Matthew Passion, BWV 244, Part I"),
        ("Messiah, HWV 56, Pt. 2", "Messiah, HWV 56, Part II"),
        ("La bohème, SC 67 / Act 1", "La bohème, SC 67, Act I"),
        ("The Nutcracker, Act II, Scene 3, Op. 71, TH 14", "The Nutcracker, Op. 71, Act II"),
        ("Matthäus-Passion, BWV 244, Anhang", "St. Matthew Passion, BWV 244, Anhang"),
        ("Matthäus-Passion, BWV 244: Teil I", "St. Matthew Passion, BWV 244, Part I"),
        ("Turandot: Atto III, scena 1", "Turandot, Act III"),
        ("Die Meistersinger von Nürnberg: Zweiter Aufzug / Aufzug 2", "Meistersinger, Act II"),
    ],
)
def test_same_part_written_differently(first: str, second: str) -> None:
    """The same act or part written differently has one key."""
    assert part_key(first) is not None
    assert part_key(first) == part_key(second)


def test_act_is_part_of_the_work_before_it() -> None:
    """An act after a comma, a slash or a colon is part of the work named before it."""
    assert parent_work_name("La bohème, SC 67 / Act 1") == "La bohème, SC 67"
    assert parent_work_name("La bohème, SC 67, Act I") == "La bohème, SC 67"
    assert parent_work_name("Turandot: Atto III") == "Turandot"


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("Matthäus-Passion, BWV 244, Part 1", "Matthäus-Passion, BWV 244, Part 2"),
        ("Opera, Act 1", "Opera, Part 1"),
        ("Passion, Anhang", "Passion, Appendix"),
        ("Passion, Anhang", "Passion, Part 1"),
    ],
)
def test_different_parts_have_different_keys(first: str, second: str) -> None:
    """Different acts or parts never share a key."""
    assert part_key(first) != part_key(second)


@pytest.mark.parametrize(
    "work",
    [
        "Symphony No. 5, Op. 67",
        "Symphony No. 3 Part 2",
        "La bohème, Scene 1",
        "Rigoletto: Atto III. “La donna è mobile” (Duca)",
        "Matthäus-Passion, BWV 244: Teil II, XXXVIa. Rezitativ",
        "La bohème: Atto I. In soffitta",
    ],
)
def test_whole_work_has_no_part_key(work: str) -> None:
    """A work that is not an act or part, or a piece within one, has no part key."""
    assert part_key(work) is None


@pytest.mark.parametrize(
    ("name", "title", "expected"),
    [
        (
            "Ludwig van Beethoven & Conducted By William Bowles & Sarah Ainsworth",
            "Für Elise",
            "Ludwig van Beethoven",
        ),
        ("Chopin & Sarah Ainsworth", "Chopin: Nocturne No. 2: Andante", "Chopin"),
        ("Frédéric Chopin & Sarah Ainsworth", "Chopin: Nocturne No. 2", "Frédéric Chopin"),
        ("Simon & Garfunkel", "The Sound of Silence", None),
        ("Simon & Garfunkel", "Bridge over Troubled Water: Live", None),
        ("Chopin & Sarah Ainsworth", "Chopin", None),
        ("Ludwig van Beethoven", "Beethoven: Für Elise", None),
    ],
)
def test_joined_composer_name(name: str, title: str, expected: str | None) -> None:
    """A joined name starts with its composer only when its credits or the title show so."""
    assert joined_composer_name(name, title) == expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Variation No. 1", ("variation", 1)),
        ("Variatio 1. a 1 Clav.", ("variatio", 1)),
        ("Var. 1", ("var", 1)),
        ("Variation nr. 12", ("variation", 12)),
        ("Variation IV", ("variation", 4)),
        ("Étude 3", ("etude", 3)),
        ("No. 1 Kommt", None),
        ("I. Allegro con brio", None),
        ("Aria", None),
        ("Andante vivace", None),
    ],
)
def test_word_and_number(name: str, expected: tuple[str, int] | None) -> None:
    """A name starting with a word and a number becomes the word, lowercase, and the number."""
    assert word_and_number(name) == expected


@pytest.mark.parametrize(
    ("work", "expected"),
    [
        ("Tosca, SC 69 / Act 3", "Act III"),
        ("Rigoletto, Act III", "Act III"),
        ("Turandot: Atto III", "Act III"),
        ("Swan Lake, Act II, Scene 1, Op. 20", "Act II, Scene 1"),
        ("Messiah, HWV 56, Pt. 2", "Part II"),
        ("La bohème: Atto I. In soffitta", "Act I"),
        ("Don Carlo: Atto I (II)", "Act I"),
        # a scene of an act with its own name is no act
        ('Die Meistersinger, WWV 96: Akt III, Scene V. "Sankt Krispin"', None),
        ("La Damnation de Faust: Quatrième Partie", None),
        ("Symphony No. 5", None),
    ],
)
def test_act_or_part_is_shown_in_english_with_a_roman_number(
    work: str, expected: str | None
) -> None:
    """An act or part closing a work name, or before its subtitle, shows with a Roman number."""
    assert part_label(work) == expected


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        (
            "Lakmé (Opera): Act 1, Flower Duet",
            TrackWork("Lakmé (Opera), Act 1", None, "Flower Duet"),
        ),
        (
            "Rigoletto: Act 3, La donna è mobile",
            TrackWork("Rigoletto, Act 3", None, "La donna è mobile"),
        ),
        ("Rigoletto: Act 3", TrackWork("Rigoletto", None, "Act 3")),
    ],
)
def test_act_opening_the_movement_is_part_of_the_work(title: str, expected: TrackWork) -> None:
    """An act opening the text after the work is the act the movement belongs to."""
    assert parse_work_title(title, classical=True) == expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("02. Christe", "Christe"),
        ("No. 3, O mio babbino caro", "O mio babbino caro"),
        ("IV. In the Hall of the Mountain King", "In the Hall of the Mountain King"),
        (
            "No. 5 Habanera « L'amour est un oiseau rebelle »",
            "Habanera « L'amour est un oiseau rebelle »",
        ),
        ('N°13b Aria "Ah, la paterna mano"', 'Aria "Ah, la paterna mano"'),
        ("Scena 2. no. 15. “Tu che a Dio spiegasti l'ali”", "“Tu che a Dio spiegasti l'ali”"),
        ("Картина III, no. 14a. Па-де-де", "Па-де-де"),
        ("Mvt. I Allegro con brio", "Allegro con brio"),
        ("Mvt. II-Andante", "Andante"),
        ("Mvt. 3 Andantino", "Andantino"),
        ("Mvt. III-Rondo: Allegro", "Rondo: Allegro"),
        ("O soave fanciulla", "O soave fanciulla"),
        ("No. 1 in A major", "No. 1 in A major"),
        ("Notturno. Andante", "Notturno. Andante"),
        ("I Dovregubbens hall", "I Dovregubbens hall"),
        ("Scene I. Recitativo", "Scene I. Recitativo"),
    ],
)
def test_movement_name_loses_the_number_it_opens_with(name: str, expected: str) -> None:
    """A movement name without its opening number reads as the movement's own name."""
    assert without_movement_number(name) == expected


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Piano Concerto No. 21 in C Major, K. 467", WorkType.CONCERTO),
        (
            'The Four Seasons, Violin Concerto No. 2 in G Minor, RV 315 "L\'estate"',
            WorkType.CONCERTO,
        ),
        (
            'Grand Sonata No. 3 in F Minor, Op. 14 "Concert sans orchestre"',
            WorkType.SONATA,
        ),
        ("Missa Papae Marcelli", WorkType.MASS),
        ("Symphonie fantastique in C Minor, Op. 14", WorkType.SYMPHONY),
        ("The Sorcerer's Apprentice (symphonic poem)", WorkType.SYMPHONIC_POEM),
        ("String Quartet in D Minor, Op. 103", WorkType.QUARTET),
        ("3 Études, Op. 65", WorkType.ETUDE),
        ("Carmen (Opera) Suite No. 1", WorkType.SUITE),
        ("La scala di seta Opera: Overture", WorkType.OVERTURE),
        ("Madama Butterfly", None),
        ("Adagio for Strings, Op. 11", None),
        ('Prelude "Symphony"', None),
        ("Swan Lake (Ballet)", WorkType.BALLET),
        ('Dance of the Hours (Ballet) "La Gioconda"', None),
        ("Requiem in D minor, K. 626", None),
        ("Aida (Opera)", WorkType.OPERA),
        ('Die Fledermaus "The Bat" Operetta', WorkType.OPERETTA),
        ("The Phantom of the Opera", None),
        ("La gazza ladra (The Thieving Magpie) Opera.", WorkType.OPERA),
        ("Opera Overture", WorkType.OVERTURE),
        ("Opera Arias", None),
    ],
)
def test_title_work_type(title: str, expected: WorkType | None) -> None:
    """A work title names its type as a whole word or bracket label, outside a quoted nickname."""
    assert title_work_type(title) == expected


@pytest.mark.parametrize(
    ("tracks", "expected"),
    [
        ([("Symphony No. 5, Op. 67: I. Allegro", BEETHOVEN), ("Encore", None)], True),
        ([("Allegri: Miserere - 01. Miserere Mei, Deus", "The Tallis Scholars")], False),
        # an album without work titles names no composer in them
        ([("Clair de lune", "Claude Debussy")], True),
    ],
)
def test_composers_listed_first(tracks: list[tuple[str, str | None]], expected: bool) -> None:
    """An album lists its composers first unless most of its titles name them instead."""
    assert composers_listed_first(tracks) is expected


@pytest.mark.parametrize(
    ("title", "composer_first", "work", "composed"),
    [
        ("Symphony No. 5, Op. 67: I. Allegro", None, "Symphony No. 5, Op. 67", True),
        ("Symphony No. 5, Op. 67: I. Allegro", False, "Symphony No. 5, Op. 67", False),
        ("Allegri: Miserere - 01. Miserere Mei, Deus", None, "Miserere", False),
        # a title without a work only has a composer on an album that lists it first
        ("Clair de lune", True, None, True),
        ("Clair de lune", None, None, False),
    ],
)
def test_set_listed_composer_work(
    title: str, composer_first: bool | None, work: str | None, composed: bool
) -> None:
    """The first artist is the composer of a work title, unless the titles name the composers."""
    mapping = ProviderMapping(item_id="1", provider_domain="test", provider_instance="test")
    artist = Artist(item_id="1", provider="test", name="First Artist", provider_mappings={mapping})
    track = Track(item_id="1", provider="test", name=title, provider_mappings={mapping})

    set_listed_composer_work(track, title, artist, composer_first, classical=True)

    assert (track.work.name if track.work else None) == work
    assert [x.artist.name for x in track.credits] == (["First Artist"] if composed else [])
